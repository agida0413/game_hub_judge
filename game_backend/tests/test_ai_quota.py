"""
하루 AI 재판 횟수 (core/ai_quota.py · 2026-11-23 사용자: "하루 제한 횟수를 두도록 · 사용자도 알 수 있어야 함")

  단위  AI 재판장이 붙는 재판 1판 (그 판 안의 신문 · 평가 · 판결 호출은 더 세지 않는다)
  한도  로그인 5 · 손님 3 (AI_DAILY_TRIALS_USER · AI_DAILY_TRIALS_GUEST), 한국 시간 0시에 다시 채움 · 운영자는 세지 않음
  넘으면 막지 않고 규칙 재판장(AI 없음) — view.judgeMode 'rule' · judgeReason 'quota' (하루 비용 상한이면 'budget')
"""
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.core.ai_quota import AI_QUOTA, AiQuota
from app.core.metrics import BUDGET
from app.llm.base import LLMError
from tests.test_auth_rank import make, token
from tests.test_game import GOOD_DEFENSE, FakeLLM, parse_sse
from tests.test_guest import guest_token

KST = ZoneInfo("Asia/Seoul")
CASES = [("pudding", "defense"), ("pudding", "prosecution"), ("piano", "defense"), ("piano", "prosecution"),
         ("speaker", "defense"), ("speaker", "prosecution"), ("pink-laundry", "defense")]


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    monkeypatch.delenv("AI_DAILY_TRIALS_USER", raising=False)
    monkeypatch.delenv("AI_DAILY_TRIALS_GUEST", raising=False)


class BudgetLLM(FakeLLM):
    """운영 공급자처럼 호출 전에 하루 상한(BUDGET.exceeded — 규칙 재판장 재판이면 늘 넘음)을 본다"""

    async def generate_json(self, **kw):
        if await BUDGET.exceeded():
            raise LLMError("budget")
        return await super().generate_json(**kw)

    async def stream_text(self, **kw):
        if await BUDGET.exceeded():
            raise LLMError("budget")
        async for x in super().stream_text(**kw):
            yield x


def client_with_llm():
    from app.core.config import Settings
    from app.main import create_app
    from app.modes.single.store_memory import MemorySingleStore
    from app.platform.auth import AuthConfig
    from tests.test_auth_rank import SECRET, FakeRedis
    settings = Settings()
    settings.auth = AuthConfig(jwt_secret=SECRET, required=True, service_url="", internal_key="k" * 24)
    app = create_app(settings, single_store=MemorySingleStore(3600), llm=BudgetLLM(), typing_delay=0)
    mode = app.state.modes["single"]
    mode.auth.redis = FakeRedis()
    from tests.fastclient import FastClient
    return FastClient(app), mode


# ----------------------------------------------------------------------------- 공용 모듈
def test_limits_defaults_and_env(monkeypatch):
    assert AiQuota.limit("judge", guest=False) == 5 and AiQuota.limit("judge", guest=True) == 3
    monkeypatch.setenv("AI_DAILY_TRIALS_USER", "7")
    monkeypatch.setenv("AI_DAILY_TRIALS_GUEST", "1")
    assert AiQuota.limit("judge", guest=False) == 7 and AiQuota.limit("judge", guest=True) == 1
    assert AiQuota.limit("모르는게임", guest=False) == 0


def test_take_counts_units_once_and_stops_at_limit():
    from tests.fastclient import loop
    q = AiQuota()
    now = datetime(2026, 11, 23, 15, 0, tzinfo=KST)
    run = loop().run_until_complete
    for i in range(3):
        ok, st = run(q.take("judge", "g_1", True, f"t{i}", now=now))
        assert ok and st["used"] == i + 1
    ok, st = run(q.take("judge", "g_1", True, "t0", now=now))           # 같은 재판 — 다시 세지 않는다
    assert ok and st["used"] == 3
    ok, st = run(q.take("judge", "g_1", True, "t9", now=now))           # 넘음
    assert not ok and st == {"used": 3, "limit": 3, "left": 0, "resetAt": "2026-11-24T00:00:00+09:00"}
    assert run(q.take("judge", "g_2", True, "t9", now=now))[0]          # 다른 손님은 따로


def test_resets_at_korean_midnight():
    from tests.fastclient import loop
    q = AiQuota()
    run = loop().run_until_complete
    late = datetime(2026, 11, 23, 23, 59, 30, tzinfo=KST)
    early = datetime(2026, 11, 24, 0, 0, 5, tzinfo=KST)
    utc_late = datetime(2026, 11, 23, 14, 59, 30, tzinfo=ZoneInfo("UTC"))  # 같은 순간 (UTC) — 한국 날짜로 센다
    for i in range(5):
        run(q.take("judge", "u1", False, f"a{i}", now=late))
    assert not run(q.take("judge", "u1", False, "a5", now=utc_late))[0]
    ok, st = run(q.take("judge", "u1", False, "b0", now=early))
    assert ok and st["used"] == 1 and st["resetAt"] == "2026-11-25T00:00:00+09:00"


# ----------------------------------------------------------------------------- 재판
def _open(c, h, case_id, role):
    r = c.post("/api/trials", json={"caseId": case_id, "role": role}, headers=h)
    assert r.status_code == 200, r.text
    v = r.json()
    c.post(f"/api/trials/{v['trial']['id']}/forfeit", json={}, headers=h)    # 동시 재판 한도에 걸리지 않게 바로 정리
    return v


def test_account_gets_five_ai_trials_then_rule_judge_not_blocked():
    c, mode = client_with_llm()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()), '변호인')}"}
    for i in range(5):
        v = _open(c, h, *CASES[i])
        assert v["judgeMode"] == "ai" and v["judgeReason"] is None and v["aiQuota"]["used"] == i + 1
    q = c.get("/api/v1/ai-quota", headers=h).json()
    assert q["left"] == 0 and q["limit"] == 5 and not q["unlimited"] and q["resetAt"].endswith("+09:00")
    r = c.post("/api/trials", json={"caseId": CASES[5][0], "role": CASES[5][1]}, headers=h)
    assert r.status_code == 200                                         # 막지 않는다
    v = r.json()
    assert v["judgeMode"] == "rule" and v["judgeReason"] == "quota" and v["aiQuota"]["left"] == 0
    tid = v["trial"]["id"]
    # 새로고침 · 다시 읽기는 세지 않는다
    assert c.get(f"/api/trials/{tid}", headers=h).json()["judgeMode"] == "rule"
    assert c.get("/api/v1/ai-quota", headers=h).json()["used"] == 5
    # 규칙 재판장 재판의 변론은 AI 를 부르지 않는다 (평가 source=rule)
    c.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    t = c.get(f"/api/trials/{tid}", headers=h).json()["trial"]
    assert t["rounds"][0]["evaluation"]["source"] == "rule"


def test_ai_trial_still_uses_ai_after_quota_is_used_up():
    """한도는 시작할 때만 — 이미 AI 재판장으로 시작한 판은 끝까지 AI"""
    c, mode = client_with_llm()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    r = c.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h).json()
    for i in range(1, 5):
        _open(c, h, *CASES[i])
    _open(c, h, *CASES[5])                                              # 6번째 — 규칙
    tid = r["trial"]["id"]
    c.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    t = c.get(f"/api/trials/{tid}", headers=h).json()
    assert t["judgeMode"] == "ai" and t["trial"]["rounds"][0]["evaluation"]["source"] == "llm"


def test_guest_gets_three():
    c, mode = client_with_llm()
    h = {"Authorization": f"Bearer {guest_token()}"}
    for i in range(3):
        assert _open(c, h, *CASES[i])["judgeMode"] == "ai"
    v = _open(c, h, *CASES[3])
    assert v["judgeMode"] == "rule" and v["aiQuota"] == {**v["aiQuota"], "used": 3, "limit": 3, "left": 0}
    assert c.get("/api/v1/ai-quota", headers=h).json()["guest"] is True


def test_operator_is_not_counted():
    c, mode = client_with_llm()
    boss = str(uuid.uuid4())
    mode.auth.cfg.early_access = frozenset({boss})
    h = {"Authorization": f"Bearer {token(boss, '운영자')}", "X-MG-Preview": "1"}
    for i in range(7):
        v = _open(c, h, *CASES[i])
        assert v["judgeMode"] == "ai" and v["aiQuota"] is None
    assert c.get("/api/v1/ai-quota", headers=h).json()["unlimited"] is True


def test_budget_cap_makes_rule_judge_without_spending_quota(monkeypatch):
    c, mode = client_with_llm()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}

    async def over():
        return True

    monkeypatch.setattr(BUDGET, "exceeded", over)
    v = _open(c, h, "pudding", "defense")
    assert v["judgeMode"] == "rule" and v["judgeReason"] == "budget" and v["aiQuota"]["used"] == 0
    assert c.get("/api/v1/ai-quota", headers=h).json()["budget"] is True


def test_quota_store_is_reset_per_app():
    """앱을 새로 만들면(시험 · 파드) 메모리 집계는 새로 — 운영은 Redis 집합을 공유"""
    client_with_llm()
    assert AI_QUOTA._mem == {}
