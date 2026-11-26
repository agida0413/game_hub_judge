"""
성장 지표 (app/core/growth.py)

  - 재방문 D1 · D7: 처음 온 날의 동기 → 정확히 1일 · 7일 뒤 돌아오면 센다 (같은 날 여러 번 와도 한 번)
  - 링크 전환: 초대 · 도전장 링크 → 가입 → 첫 재판 → 첫 판결 (방문자 · 단계마다 한 번, 모르는 값은 422)
  - 재판 단계: 시작 → 출두 → 첫 변론 → 판결 (첫 판 / 그 뒤), 판결까지 활동 시간
  - 내부 계정(INTERNAL_VISITORS · 운영자 로그인 ID)은 어디에도 세지 않는다 · 운영자 토큰으로 온 방문자 ID 는 기억해 이후 토큰 없이도 뺀다
  - /internal/growth 는 내부 키가 있어야
"""
import asyncio
import uuid
from datetime import date, timedelta

from app.core import growth as g
from app.platform import internal
from tests.test_auth_rank import make, token
from tests.test_game import GOOD_DEFENSE, parse_sse


def _val(metric, *labels):
    m = metric.labels(*labels) if labels else metric
    return m._value.get()


class Clock:
    def __init__(self, tracker, day):
        self.t, self.day = tracker, day
        tracker.today = lambda: self.day


def test_retention_counts_exact_day_once():
    t = g.GrowthTracker()
    c = Clock(t, date(2026, 11, 1))
    run = asyncio.run
    cohort, d1, d7 = _val(g.COHORT), _val(g.RETURNS, "d1"), _val(g.RETURNS, "d7")
    run(t.visit("a", new_ever=True, internal=False, bot=False))
    run(t.visit("b", new_ever=True, internal=False, bot=False))
    run(t.visit("ops", new_ever=True, internal=True, bot=False))       # 운영자 — 안 셈
    run(t.visit("bot", new_ever=True, internal=False, bot=True))       # 봇 — 안 셈
    assert _val(g.COHORT) == cohort + 2
    c.day = date(2026, 11, 2)
    run(t.visit("a", new_ever=False, internal=False, bot=False))
    run(t.visit("a", new_ever=False, internal=False, bot=False))       # 같은 날 두 번 — 한 번
    assert _val(g.RETURNS, "d1") == d1 + 1
    c.day = date(2026, 11, 8)
    run(t.visit("b", new_ever=False, internal=False, bot=False))
    assert _val(g.RETURNS, "d7") == d7 + 1
    c.day = date(2026, 11, 9)
    run(t.visit("a", new_ever=False, internal=False, bot=False))       # 8일째 — D7 아님
    assert _val(g.RETURNS, "d7") == d7 + 1
    rep = run(t.report(10))
    first = next(r for r in rep["days"] if r["date"] == "2026-11-01")
    assert first["new"] == 2 and first["d1"] == 1 and first["d7"] == 1
    assert next(r for r in rep["days"] if r["date"] == "2026-11-09")["d7"] is None   # 아직 안 온 날
    c.day = date(2026, 11, 2)
    assert run(t.retention(1)) == 0.5
    c.day = date(2026, 11, 8)
    assert run(t.retention(7)) == 0.5


def _h(uid=None, nick="외부"):
    uid = uid or str(uuid.uuid4())
    return uid, {"Authorization": f"Bearer {token(uid, nick)}"}


def test_funnel_endpoint_dedups_and_excludes_internal(monkeypatch):
    client, _, _ = make()
    before = _val(g.FUNNEL, "challenge", "signup")
    for _ in range(3):
        r = client.post("/api/funnel", json={"visitorId": "p_visitor_1", "kind": "challenge", "step": "signup"})
        assert r.status_code == 204
    assert _val(g.FUNNEL, "challenge", "signup") == before + 1
    assert client.post("/api/funnel", json={"visitorId": "p_visitor_1", "kind": "x", "step": "signup"}).status_code == 422
    # 운영자 — 방문자 ID 목록 · 로그인 계정
    ops_uid, ops_h = _h()
    monkeypatch.setattr(internal, "INTERNAL_IDS", frozenset({"p_ops", ops_uid}))
    client.post("/api/funnel", json={"visitorId": "p_ops", "kind": "challenge", "step": "signup"})
    client.post("/api/funnel", json={"visitorId": "p_ops_phone", "kind": "challenge", "step": "signup"}, headers=ops_h)
    assert _val(g.FUNNEL, "challenge", "signup") == before + 1
    # 운영자 토큰으로 한 번 온 방문자 ID 는 이후 토큰 없이 와도 뺀다
    cohort = _val(g.COHORT)
    client.post("/api/visit", json={"visitorId": "p_ops_phone", "screen": "title"}, headers={"user-agent": "Mozilla/5.0 (iPhone)"})
    assert _val(g.COHORT) == cohort
    client.post("/api/visit", json={"visitorId": "p_new_person", "screen": "title"}, headers={"user-agent": "Mozilla/5.0 (iPhone)"})
    assert _val(g.COHORT) == cohort + 1


def test_funnel_visitor_sets_are_per_day_and_dedup_within_60_days():
    """링크 전환 — 거친 방문자는 날짜별 집합(60일 만료)에만. 60일 안에는 다시 세지 않고, 지나면 새로 센다
    (예전 한 덩어리 집합은 새 방문자마다 만료가 늘어 기한이 없었다 — 2026-11-24 처리방침 확정)"""
    t = g.GrowthTracker()
    d0 = date(2026, 11, 1)
    run = asyncio.run
    assert run(t.funnel("v1", "invite", "open", internal=False, day=d0)) is True
    assert run(t.funnel("v1", "invite", "open", internal=False, day=d0 + timedelta(days=59))) is False
    assert run(t.funnel("v1", "invite", "open", internal=False, day=d0 + timedelta(days=60))) is True
    assert run(t.funnel("v1", "invite", "signup", internal=False, day=d0)) is True          # 단계가 다르면 따로
    keys = set(t.kv.sets)
    assert "mg:fun:invite:open" not in keys and f"mg:fun:invite:open:{d0.isoformat()}" in keys


def test_trial_stages_first_play_and_active_time(monkeypatch):
    client, _, _ = make()
    snap = {s: (_val(g.STAGE, s, "true"), _val(g.STAGE, s, "false")) for s in g.STAGES}
    _, h = _h()
    for k in range(2):
        tid = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h).json()["trial"]["id"]
        client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
        parse_sse(client.post(f"/api/trials/{tid}/verdict", json={}, headers=h).text)
    for s in g.STAGES:      # pudding 은 조사 단계가 없다 → 시작과 함께 출두
        assert _val(g.STAGE, s, "true") == snap[s][0] + 1, s
        assert _val(g.STAGE, s, "false") == snap[s][1] + 1, s
    # 운영자 재판은 세지 않는다
    ops_uid, ops_h = _h()
    monkeypatch.setattr(internal, "INTERNAL_IDS", frozenset({ops_uid}))
    client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution"}, headers=ops_h)
    assert _val(g.STAGE, "start", "true") == snap["start"][0] + 1
    assert _val(g.STAGE, "start", "false") == snap["start"][1] + 1


def test_internal_growth_report_needs_key():
    client, _, _ = make()
    assert client.get("/internal/growth").status_code == 403
    assert client.get("/internal/growth", headers={"X-Internal-Key": "wrong"}).status_code == 403
    r = client.get("/internal/growth", params={"days": 3}, headers={"X-Internal-Key": "k" * 24})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["days"]) == 3 and set(body["retention"]) == {"d1", "d7"}
    assert body["days"][0]["date"] == (g.GROWTH.today()).isoformat()
    assert (date.fromisoformat(body["days"][0]["date"]) - date.fromisoformat(body["days"][2]["date"])) == timedelta(days=2)
