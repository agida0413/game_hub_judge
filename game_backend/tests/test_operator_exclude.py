"""운영자 IP · 기기 제외 (2026-11-24 사용자 지시 '어드민 · 모니터링 통계에서 운영자 IP 는 아예 제거')
판정(계정 · 고정 IP · 시험 대역 · 휴대폰 허용 IP · 배운 기기) · 자동 학습 · 집계 제외 · 게임 동작은 그대로"""
import asyncio
import logging

import pytest
from prometheus_client import REGISTRY

from app.api import ops_knock
from app.core.game_stats import GAME_STATS, GameStats, TAINTED_KEY
from app.core.growth import GROWTH
from app.platform import internal
from tests.test_game import GOOD_DEFENSE, PLAYER, argue, make_client, parse_sse

HOME = "192.0.2.10"
PHONE = "192.0.2.20"
OUTSIDE = "198.51.100.27"
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"


def v(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0.0


def run(c):
    return asyncio.run(c)


@pytest.fixture
def rules(monkeypatch):
    monkeypatch.setattr(internal, "RULES", internal.Rules(ips=f"{HOME},203.0.113.10/32", direct_nets="10.42.0.0/16"))
    monkeypatch.setattr(internal, "INTERNAL_IDS", frozenset({"acct-operator-0001"}))


def h(ip=None, ua=UA):
    out = {"user-agent": ua}
    if ip:
        out["x-real-ip"] = ip
    return out


# ------------------------------------------------------------------ 판정 규칙 (입출력 없음)
def test_static_rules(rules):
    assert internal.static_reason(HOME, False, UA) == "ip"
    assert internal.static_reason("203.0.113.10", False, UA) == "ip"
    assert internal.static_reason(OUTSIDE, False, UA) is None
    assert internal.static_reason("198.18.3.4", False, UA) == "test"                  # 부하 시험 대역 (기본값)
    assert internal.static_reason(OUTSIDE, False, "k6/0.54 mg-loadtest") == "test"    # 시험 도구 표시
    assert internal.static_reason(OUTSIDE, False, "k6/0.54 aij-loadtest") == "test"    # 옛 이름 시험 도구도
    # 클러스터 안 대역은 게이트웨이를 거치지 않은 요청일 때만 — 실제 IP 풀기가 깨져 모두 10.42.x.x 여도 사용자를 빼지 않게
    assert internal.static_reason("10.42.0.1", True, UA) == "test"
    assert internal.static_reason("10.42.0.30", False, UA) is None
    assert internal.static_reason("::ffff:192.0.2.10", False, UA) == "ip"
    assert internal.static_reason("not-an-ip", False, UA) is None and internal.static_reason(None, True, "") is None


def test_bad_config_entries_are_skipped():
    r = internal.Rules(ips="1.2.3.4, nope, 10.0.0.0/8 ,", test_nets="", test_ua="")
    assert r.counts() == {"ips": 2, "testNets": 0, "directNets": 0, "testUa": 0}


def test_ops_key_matches_knock_rules():
    for raw in (PHONE, "2001:db8::1", "2406:5900:1:2:3:4:5:6", "10.42.0.1", "127.0.0.1", "::ffff:192.0.2.20", "x"):
        assert internal.ops_key(raw) == ops_knock.ip_key(raw), raw


def test_client_ip_prefers_gateway_header():
    assert internal.client_of({"x-real-ip": HOME}, "10.42.0.30") == (HOME, False)
    assert internal.client_of({}, "10.42.0.1") == ("10.42.0.1", True)


# ------------------------------------------------------------------ 방문 · 접속 · 게임 이벤트
def test_visit_from_operator_ip_is_not_counted_and_device_is_learned(rules):
    client = make_client()
    daily, views = v("mg_visitors_daily_total", device="mobile"), v("mg_visits_total", screen="title", device="mobile")
    lines = []
    hd = logging.Handler(level=logging.INFO)
    hd.emit = lambda r: lines.append(r.getMessage())
    lg = logging.getLogger("app.api.common")
    lg.addHandler(hd)
    try:
        assert client.post("/api/visit", json={"visitorId": "g_ops_phone_0001", "screen": "title"}, headers=h(HOME)).status_code == 204
        # 집에서 한 번 온 기기 — 이제 LTE(다른 IP)에서 와도 운영자
        client.post("/api/visit", json={"visitorId": "g_ops_phone_0001", "screen": "title"}, headers=h(OUTSIDE))
    finally:
        lg.removeHandler(hd)
    assert v("mg_visitors_daily_total", device="mobile") == daily and v("mg_visits_total", screen="title", device="mobile") == views
    assert run(internal.OPERATORS.kv.sismember(internal.LEARNED_KEY, "g_ops_phone_0001"))
    assert sum(1 for m in lines if m.startswith("방문") and m.endswith("internal=1")) == 2
    # 바깥 사람은 그대로 센다
    client.post("/api/visit", json={"visitorId": "g_real_person_01", "screen": "title"}, headers=h(OUTSIDE))
    assert v("mg_visitors_daily_total", device="mobile") == daily + 1


def test_game_events_and_online_exclude_operator(rules):
    client = make_client()
    GAME_STATS.configure()                                   # 깨끗한 메모리
    body = {"visitorId": "g_ops_pc_000001", "game": "judge", "event": "open"}
    assert client.post("/api/v1/events", json=body, headers=h(HOME)).status_code == 204
    assert client.post("/api/v1/events", json={**body, "event": "start"}, headers=h(OUTSIDE)).status_code == 204   # 배운 기기
    assert client.post("/api/v1/events", json={**body, "visitorId": "g_loadtest_0001"}, headers=h("198.18.0.9")).status_code == 204
    r = run(GAME_STATS.stats.report(1))
    assert r["games"]["all"]["dau"] == 0 and r["games"]["judge"]["days"][0]["open"] == 0
    assert not run(internal.OPERATORS.kv.sismember(internal.LEARNED_KEY, "g_loadtest_0001"))   # 시험 대역 ID 는 배우지 않는다
    client.post("/api/v1/events", json={**body, "visitorId": "g_real_person_02"}, headers=h(OUTSIDE))
    assert run(GAME_STATS.stats.report(1))["games"]["all"]["dau"] == 1
    # 접속 수 — 운영자는 넣지 않고 지금 수만 돌려준다
    n0 = client.post("/api/online", json={"visitorId": "g_real_person_02"}, headers=h(OUTSIDE)).json()["online"]
    assert client.post("/api/online", json={"visitorId": "g_ops_pc_000001"}, headers=h(OUTSIDE)).json()["online"] == n0


def test_headless_capture_from_home_is_excluded_but_not_learned(rules):
    client = make_client()
    GAME_STATS.configure()
    hd = h(HOME, ua="Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/140.0 Safari/537.36")
    client.post("/api/v1/events", json={"visitorId": "g_capture_run_01", "game": "hub", "event": "open"}, headers=hd)
    assert run(GAME_STATS.stats.report(1))["games"]["all"]["dau"] == 0                        # 집 IP — 뺀다
    assert not run(internal.OPERATORS.kv.sismember(internal.LEARNED_KEY, "g_capture_run_01"))   # 배우지는 않는다


def test_operator_account_token_teaches_device(rules, monkeypatch):
    async def go():
        ops = internal.Operators()
        assert await ops.reason("g_laptop_0000001", account="acct-operator-0001") == "account"
        assert await ops.reason("g_laptop_0000001") == "learned"
        assert await ops.reason("g_someone_else_01") is None
    run(go())


def test_learning_stops_at_cap(rules, monkeypatch):
    monkeypatch.setattr(internal, "LEARN_CAP", 2)

    async def go():
        ops = internal.Operators()
        for i in range(4):
            await ops.reason(f"g_device_{i:07d}", account="acct-operator-0001")
        assert await ops.kv.scard(internal.LEARNED_KEY) == 2
    run(go())


def test_store_failure_falls_back_to_static_rules(rules):
    class Broken:
        async def sismember(self, *a):
            raise ConnectionError("redis down")

    async def go():
        ops = internal.Operators()
        ops.configure(redis=Broken())
        assert await ops.reason("g_anyone_000001") is None                       # 게임은 막지 않는다
        assert await ops.reason("g_anyone_000001", account="acct-operator-0001") == "account"
    run(go())


# ------------------------------------------------------------------ 재판
def test_trial_from_operator_ip_is_marked_and_never_counted(rules):
    client = make_client()
    started = sum(v("mg_trials_started_total", case="pudding", role=r) for r in ("defense", "prosecution"))
    stage = v("mg_trial_stage_total", stage="start", first="true") + v("mg_trial_stage_total", stage="start", first="false")
    verdicts = sum(v("mg_verdicts_total", case="pudding", won=w, grade=g) for w in ("true", "false") for g in "SABCD")
    args = v("mg_arguments_total")
    res = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "playerId": PLAYER, "nickname": "운영자"},
                      headers=h(HOME))
    assert res.status_code == 200, res.text
    view = res.json()["trial"]
    assert "internal" not in view                                              # 화면에는 보내지 않는다
    tid = view["id"]
    trial = run(client.app.state.modes["single"].service.store.get_trial(tid))
    assert trial.internal is True
    # 이어서는 바깥 IP(휴대폰 LTE)에서 — 시작할 때 정한 표시로 끝까지 뺀다
    for _ in range(3):
        assert argue(client, tid, GOOD_DEFENSE).status_code == 200
    events = parse_sse(client.post(f"/api/trials/{tid}/verdict", json={"playerId": PLAYER}, headers=h(OUTSIDE)).text)
    assert events[-1][1]["trial"]["status"] == "finished"                     # 게임 동작은 그대로
    assert sum(v("mg_trials_started_total", case="pudding", role=r) for r in ("defense", "prosecution")) == started
    assert v("mg_trial_stage_total", stage="start", first="true") + v("mg_trial_stage_total", stage="start", first="false") == stage
    assert sum(v("mg_verdicts_total", case="pudding", won=w, grade=g) for w in ("true", "false") for g in "SABCD") == verdicts
    assert v("mg_arguments_total") == args
    assert run(GROWTH.kv.scard("mg:stage:players")) == 0
    # 같은 기기(플레이어 ID)는 배웠다 — 다음 판은 바깥 IP 에서 시작해도 운영자
    res2 = client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution", "playerId": PLAYER, "nickname": "운영자"},
                       headers=h(OUTSIDE))
    trial2 = run(client.app.state.modes["single"].service.store.get_trial(res2.json()["trial"]["id"]))
    assert trial2.internal is True


def test_outside_trial_is_counted(rules):
    client = make_client()
    before = v("mg_trials_started_total", case="pudding", role="defense")
    res = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "playerId": "g_real_player_01", "nickname": "손님"},
                      headers=h(OUTSIDE))
    assert res.status_code == 200
    trial = run(client.app.state.modes["single"].service.store.get_trial(res.json()["trial"]["id"]))
    assert trial.internal is None
    assert v("mg_trials_started_total", case="pudding", role="defense") == before + 1


# ------------------------------------------------------------------ API 요청 지표 · 어드민 요약 · 운영자 포함 날짜
def test_http_metrics_label_operator_requests(rules):
    client = make_client()
    key = dict(method="GET", route="/api/cases/{case_id}", status="200")
    a, b = v("mg_http_requests_total", internal="1", **key), v("mg_http_requests_total", internal="0", **key)
    client.get("/api/cases/pudding", headers=h(HOME))
    client.get("/api/cases/pudding", headers=h("198.18.1.1"))
    client.get("/api/cases/pudding", headers=h(OUTSIDE))
    assert v("mg_http_requests_total", internal="1", **key) == a + 2
    assert v("mg_http_requests_total", internal="0", **key) == b + 1


def test_internal_ops_shows_counts_only(rules, monkeypatch):
    from tests.test_auth_rank import make
    client, _, _ = make()
    client.post("/api/visit", json={"visitorId": "g_ops_device_01", "screen": "title"}, headers=h(HOME))
    r = client.get("/internal/ops", headers={"X-Internal-Key": "k" * 24})
    assert r.status_code == 200
    ops = r.json()["operators"]
    assert ops["ips"] == 2 and ops["learned"] == 1 and ops["accounts"] >= 0
    assert HOME not in r.text and "g_ops_device_01" not in r.text                  # 값은 내보내지 않는다


def test_report_marks_operator_included_days():
    async def go():
        from datetime import date
        s = GameStats()
        d0 = date(2026, 11, 24)
        await s.kv.sadd(TAINTED_KEY, "2026-11-23")
        await s.kv.sadd(TAINTED_KEY, "2026-10-01")                           # 기간 밖은 빼고 보여 준다
        r = await s.report(3, end=d0)
        assert r["operatorIncluded"] == ["2026-11-23"]
    run(go())


def test_growth_report_marks_operator_included_days():
    from app.core.growth import GrowthTracker

    async def go():
        t = GrowthTracker()
        today = t.today().isoformat()
        await t.kv.sadd("mg:gs:tainted", today)
        r = await t.report(2)
        assert r["operatorIncluded"] == [today]
    run(go())
