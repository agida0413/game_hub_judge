"""
손님(로그인 없이 플레이) — 손님 토큰 신원 · 손님 판사 규칙 · IP 당 하루 손님 재판 수 (reports/design_guest_play.md · 플랫폼 v2 E-2)

  - AUTH_REQUIRED=true 그대로: 손님 토큰(aud=makgan-guest · typ=guest · sub=g_<32자>)으로 재판을 열 수 있다 → verified=False, 랭크 없음
  - 위조 · 만료 · 모양이 틀린 손님 토큰은 401, 손님 토큰을 계정으로 보지 않는다
  - GUEST_JUDGE=rule 이면 손님 재판은 규칙 판사 · 계정 재판은 그대로 AI. GUEST_DAILY_BUDGET_USD 는 손님 몫만 (계정 영향 없음)
"""
import asyncio
import time
import uuid

import jwt
import pytest

from app.core.config import GameConfig
from app.core.metrics import BUDGET, GUEST_LLM
from app.llm.base import LLMError
from app.modes.single.service import SingleTrialService
from app.platform.auth import Identity
from app.platform.errors import GameError

from tests.test_auth_rank import SECRET, make, token
from tests.test_game import GOOD_DEFENSE, FakeLLM, parse_sse


def guest_token(gid=None, exp=3600, secret=SECRET, typ="guest", aud="makgan-guest"):
    now = int(time.time())
    return jwt.encode({"sub": gid or "g_" + uuid.uuid4().hex, "iat": now, "exp": now + exp, "iss": "makgan-auth",
                       "aud": aud, "typ": typ, "kind": "guest"}, secret, algorithm="HS256")


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_guest_token_plays_without_account_and_without_rank():
    c, calls, _ = make(required=True)
    gid = "g_" + uuid.uuid4().hex
    r = c.post("/api/trials", json={"caseId": "pudding", "role": "defense", "nickname": "사칭"}, headers=H(guest_token(gid)))
    assert r.status_code == 200, r.text
    t = r.json()["trial"]
    assert t.get("nickname", "손님") == "손님"                              # 본문 닉네임은 무시
    assert not [p for p, _ in calls if p.endswith("/attempts")]             # 랭크 문의조차 없음 (손님)
    ev = parse_sse(c.post(f"/api/trials/{t['id']}/arguments", json={"text": GOOD_DEFENSE}, headers=H(guest_token(gid))).text)
    assert any(n == "evaluation" for n, _ in ev)
    # 다른 손님 · 토큰 없음은 이 재판을 못 건드린다
    other = c.post(f"/api/trials/{t['id']}/arguments", json={"text": GOOD_DEFENSE}, headers=H(guest_token()))
    assert other.status_code in (403, 404)
    assert c.get(f"/api/trials/{t['id']}").status_code == 401
    # 손님은 계정 기능(진실 열람 기록)을 쓸 수 없다
    assert c.post("/api/cases/pudding/truth", headers=H(guest_token(gid))).status_code == 401


def test_bad_guest_tokens_are_rejected():
    c, _, _ = make(required=True)
    body = {"caseId": "pudding", "role": "defense"}
    for tok, code in ((guest_token(secret="x" * 40), "token_invalid"),          # 위조
                      (guest_token(exp=-10), "token_expired"),                   # 만료
                      (guest_token(gid="00000000-0000-0000-0000-000000000000"), "token_invalid"),   # 손님 ID 모양 아님
                      (guest_token(typ="access"), "token_invalid")):             # 손님 aud 인데 typ 가 다름
        r = c.post("/api/trials", json=body, headers=H(tok))
        assert r.status_code == 401 and r.json()["detail"]["code"] == code, (code, r.text)
    # 계정 토큰은 여전히 계정 (랭크 문의 있음)
    c2, calls, _ = make(required=True)
    assert c2.post("/api/trials", json=body, headers=H(token(str(uuid.uuid4())))).status_code == 200
    assert [p for p, _ in calls if p.endswith("/attempts")]


class BudgetedLLM(FakeLLM):
    """실제 공급자처럼 호출 전에 하루 비용 상한(BUDGET)을 보고, 호출마다 손님 요청이었는지 적는다"""

    def __init__(self):
        super().__init__()
        self.seen = []

    async def generate_json(self, *, system, prompt, schema):
        self.seen.append(GUEST_LLM.get())
        if await BUDGET.exceeded():
            raise LLMError("budget")
        return await super().generate_json(system=system, prompt=prompt, schema=schema)

    async def stream_text(self, *, system, prompt):
        self.seen.append(GUEST_LLM.get())
        if await BUDGET.exceeded():
            raise LLMError("budget")
        async for part in super().stream_text(system=system, prompt=prompt):
            yield part


def _client_with_llm(llm, guest_judge):
    from tests.fastclient import FastClient

    from app.core.config import Settings
    from app.main import create_app
    from app.modes.single.store_memory import MemorySingleStore
    from app.platform.auth import AuthConfig
    s = Settings()
    s.auth = AuthConfig(jwt_secret=SECRET, required=True, service_url="", internal_key="k" * 24)
    s.llm.guest_judge = guest_judge
    return FastClient(create_app(s, single_store=MemorySingleStore(3600), llm=llm, typing_delay=0))


def _source(c, tok):
    tid = c.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=H(tok)).json()["trial"]["id"]
    ev = parse_sse(c.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=H(tok)).text)
    return next(d for n, d in ev if n == "evaluation")["evaluation"]["source"]


def test_guest_judge_rule_only_affects_guests():
    llm = BudgetedLLM()
    try:
        c = _client_with_llm(llm, "rule")
        assert _source(c, guest_token()) != "llm"                 # 손님 — 규칙 판사
        assert True in llm.seen
        llm.seen.clear()
        assert _source(c, token(str(uuid.uuid4()))) == "llm"      # 계정 — 그대로 AI 판사
        assert llm.seen and not any(llm.seen)
        c = _client_with_llm(llm, "llm")
        assert _source(c, guest_token()) == "llm"                 # 기본(llm) — 손님도 AI 판사
    finally:
        BUDGET.configure(redis=None, limit_usd=0)


def test_guest_budget_is_separate_from_accounts():
    from prometheus_client import REGISTRY
    try:
        BUDGET.configure(redis=None, limit_usd=10, guest_judge="llm", guest_limit_usd=0.5)

        async def run():
            GUEST_LLM.set(True)
            assert await BUDGET.exceeded() is False
            await BUDGET.spend(0.6)                       # 손님 몫 상한을 넘김
            assert await BUDGET.exceeded() is True        # 손님은 규칙 판사
            GUEST_LLM.set(False)
            assert await BUDGET.exceeded() is False       # 계정은 영향 없음 (전체 10$ 중 0.6$)
            await BUDGET.spend(9.5)                       # 계정 비용으로 전체 상한을 넘기면 모두 규칙 판사
            assert await BUDGET.exceeded() is True
        asyncio.run(run())
        assert REGISTRY.get_sample_value("mg_llm_guest_budget_exceeded") == 1
        BUDGET.configure(redis=None, limit_usd=0, guest_judge="rule")

        async def rule():
            GUEST_LLM.set(True)
            assert await BUDGET.exceeded() is True        # rule — 손님은 처음부터 규칙 판사
            GUEST_LLM.set(False)
            assert await BUDGET.exceeded() is False
        asyncio.run(rule())
    finally:
        BUDGET.configure(redis=None, limit_usd=0)


class _Redis:
    def __init__(self):
        self.kv = {}

    async def incr(self, k):
        self.kv[k] = self.kv.get(k, 0) + 1
        return self.kv[k]

    async def expire(self, k, sec):
        return True


class _Store:
    def __init__(self, redis):
        self.redis = redis


def test_guest_trials_per_ip_day():
    cfg = GameConfig(max_rounds=3, argument_max_chars=600, max_questions=6, question_max_chars=200, guest_trials_per_ip_day=2)
    s = SingleTrialService(_Store(_Redis()), cases=None, judge=None, cfg=cfg)
    g = lambda ip, gid="g_" + "a" * 32: Identity(gid, "손님", False, guest=True, ip=ip)  # noqa: E731
    asyncio.run(s._guest_ip_quota(g("203.0.113.1")))
    asyncio.run(s._guest_ip_quota(g("203.0.113.1", "g_" + "b" * 32)))     # 손님 ID 를 바꿔도 같은 IP 로 셈
    with pytest.raises(GameError) as e:
        asyncio.run(s._guest_ip_quota(g("203.0.113.1", "g_" + "c" * 32)))
    assert e.value.status == 429 and e.value.code == "guest_trial_limit"
    asyncio.run(s._guest_ip_quota(g("203.0.113.2")))                      # 다른 IP 는 따로
    for _ in range(5):                                                    # 계정 · 옛 게스트(playerId)는 해당 없음
        asyncio.run(s._guest_ip_quota(Identity(str(uuid.uuid4()), "닉", True)))
        asyncio.run(s._guest_ip_quota(Identity("g_legacy_player", "n", False)))


def test_guest_ip_quota_applies_on_trial_create():
    c, _, mode = make(required=True)
    mode.service.cfg.guest_trials_per_ip_day = 1
    mode.service.store.redis = _Redis()
    ip = {"X-Real-IP": "198.51.100.77"}
    body = {"caseId": "pudding", "role": "defense"}
    assert c.post("/api/trials", json=body, headers={**H(guest_token()), **ip}).status_code == 200
    r = c.post("/api/trials", json={**body, "role": "prosecution"}, headers={**H(guest_token()), **ip})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "guest_trial_limit"
    # 계정은 같은 IP 라도 손님 상한과 무관
    assert c.post("/api/trials", json=body, headers={**H(token(str(uuid.uuid4()))), **ip}).status_code == 200


def test_merge_guest_moves_open_trials_to_account():
    c, _, _ = make(required=True)
    gid = "g_" + uuid.uuid4().hex
    g = H(guest_token(gid))
    t1 = c.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=g).json()["trial"]["id"]
    t2 = c.post("/api/trials", json={"caseId": "pudding", "role": "prosecution"}, headers=g).json()["trial"]["id"]
    uid = str(uuid.uuid4())
    acct = H(token(uid, nick="새계정"))
    # 계정에 이미 같은 사건 · 같은 역할(검사)이 진행 중 — 그건 옮기지 않는다
    mine = c.post("/api/trials", json={"caseId": "pudding", "role": "prosecution"}, headers=acct).json()["trial"]["id"]
    # 계정 토큰 없이 · 손님 토큰을 계정처럼 · 엉터리 손님 토큰은 거절
    body = {"guestToken": guest_token(gid)}
    assert c.post("/api/v1/trials/merge-guest", json=body).status_code == 401
    r = c.post("/api/v1/trials/merge-guest", json=body, headers=g)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "account_required"
    r = c.post("/api/v1/trials/merge-guest", json={"guestToken": guest_token(gid, secret="x" * 40)}, headers=acct)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "guest_token_invalid"
    r = c.post("/api/v1/trials/merge-guest", json=body, headers=acct)
    assert r.status_code == 200, r.text
    assert r.json() == {"moved": [t1], "skipped": [t2]}
    ids = [x["trialId"] for x in c.get("/api/trials/active", headers=acct).json()["trials"]]
    assert set(ids) == {t1, mine}
    assert c.get(f"/api/trials/{t1}", headers=acct).status_code == 200                 # 이제 계정의 재판
    assert c.get(f"/api/trials/{t1}", headers=g).status_code == 403                    # 손님 토큰으로는 더 못 연다
    assert [x["trialId"] for x in c.get("/api/trials/active", headers=g).json()["trials"]] == [t2]
    # 다시 불러도 안전 (옮길 것 없음) · 만료된 손님 토큰도 30일 안이면 합칠 수 있다
    assert c.post("/api/v1/trials/merge-guest", json=body, headers=acct).json() == {"moved": [], "skipped": [t2]}
    old = {"guestToken": guest_token(gid, exp=-86400)}
    assert c.post("/api/v1/trials/merge-guest", json=old, headers=acct).status_code == 200
