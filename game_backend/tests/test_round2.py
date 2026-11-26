"""
2차 시험 — master 에 새로 들어온 것 (외부 호출 없음, 가짜 LLM · 가짜 인증 서비스)

  미리 보기 계정   예약 · 점검 중 · 보관 · 지옥(해금 우회) · 종결 우회 사건을 끝까지 플레이해도
                   랭크 시작 · 결과 · 사건 종결 호출이 하나도 없고 trial.ranked 는 None (불변식). 다른 계정은 전처럼 막힘
  잠금 · busy      요청이 취소돼도(anyio 취소 범위 — 새로고침 · 연결 끊김과 같은 방식) 잠금이 풀린다 · 처리 중엔 조회에 busy
                   잠금 해제는 한 번만 (두 번 지우면 그사이 다음 요청이 잡은 잠금까지 지운다)
  _lock_load 경쟁  같은 재판에 요청 둘이 동시에 — 하나만 처리, 나머지는 busy · 횟수 · 기록이 겹치지 않음
  보충 변론        접전이면 라운드 4 · 다섯 번째는 거절 · 판결은 저장된 기록으로 다시 계산한 것과 같음 ·
                   보충 변론을 쓰지 않고 판결하면 원래 3라운드로 평균 (안 쓴 덤이 0점이 되지 않게)
"""
import asyncio
import random
import uuid
from datetime import datetime, timedelta, timezone

import anyio
import pytest

from makgan_contract.models import CaseUnlock
from app.catalog.memory import MemoryCaseCatalog
from app.core.config import Settings
from app.llm.base import LLMProvider
from app.main import create_app
from app.modes.single.judge.scoring import compute_verdict
from app.modes.single.models import TrialStatus
from app.modes.single.store_memory import MemorySingleStore
from app.platform.auth import AuthConfig, Identity
from app.platform.backend import MemoryBackend
from app.platform.errors import GameError

from tests.sim_cases import CASES
from tests.test_auth_rank import SECRET, token
from tests.test_game import parse_sse
from tests.test_simulation import Bot, LoopClient


# ----------------------------------------------------------------------------- 미리 보기 계정
def preview_app():
    settings = Settings()
    boss = str(uuid.uuid4())
    settings.auth = AuthConfig(jwt_secret=SECRET, required=False, service_url="http://auth", internal_key="k" * 24,
                               early_access=frozenset({boss}))
    store = MemorySingleStore(3600)
    catalog = MemoryCaseCatalog(seeds=list(CASES.values()))
    now = datetime.now(timezone.utc)
    catalog._cases["piano"].status, catalog._cases["piano"].published_at = "scheduled", now + timedelta(hours=3)
    catalog._cases["speaker"].status = "archived"
    catalog._cases["golden-tomato"].status = "scheduled"
    catalog._cases["golden-tomato"].published_at = datetime(9999, 12, 31, tzinfo=timezone.utc)     # 점검 중
    hell = catalog._cases["sim-testimony"]
    hell.case = hell.case.model_copy(update={"unlock": CaseUnlock.model_validate({"requires": [{"caseId": "speaker"}]})})
    app = create_app(settings, single_store=store, llm=None, typing_delay=0, cases=catalog)
    mode = app.state.modes["single"]
    calls = []

    async def fake_post(path, body):
        calls.append((path, body))
        if path.endswith("/attempts"):
            return {"ranked": True}
        return {"ranked": True, "delta": 10, "points": 10}

    async def closure(case_id):
        return {"nickname": "선배", "role": "defense"} if case_id == "pudding" else None

    async def wins(uid):
        return []
    mode.auth._post, mode.auth.closure, mode.auth.wins = fake_post, closure, wins
    return app, store, calls, boss


BYPASS = {"piano": 404, "speaker": 404, "golden-tomato": 404, "sim-testimony": 200, "pudding": 200}   # 종결 기록(pudding) · 해금 조건(sim-testimony)은 폐기 — 막지 않는다


@pytest.mark.parametrize("case_id", sorted(BYPASS))
def test_preview_account_sees_same_blocks_as_everyone(case_id):
    """운영자(미리보기 헤더)도 다른 계정과 같은 응답 — 예약 · 보관 · 점검 그대로, 종결 기록 · 해금 조건은 막지 않음 (2026-11-24)"""
    app, store, calls, boss = preview_app()
    client = LoopClient(app)
    try:
        other = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
        res = client.post("/api/trials", json={"caseId": case_id, "role": "defense"}, headers=other)
        assert res.status_code == BYPASS[case_id], f"{case_id} {res.status_code}"
        op = {"Authorization": f"Bearer {token(boss, '운영자')}", "X-MG-Preview": "1"}
        res = client.post("/api/trials", json={"caseId": case_id, "role": "defense"}, headers=op)
        assert res.status_code == BYPASS[case_id], f"운영자도 같아야 함 {case_id} {res.status_code}"
    finally:
        client.close()


def test_preview_account_on_public_case_is_ranked_normally():
    app, store, calls, boss = preview_app()
    client = LoopClient(app, {"Authorization": f"Bearer {token(boss, '운영자')}", "X-MG-Preview": "1"})
    try:
        res = client.post("/api/trials", json={"caseId": "geisha-coffee", "role": "defense"})
        assert res.status_code == 200 and res.json()["trial"]["ranked"] is True
        assert any(p.endswith("/attempts") for p, _ in calls)
    finally:
        client.close()


# ----------------------------------------------------------------------------- 잠금 · busy · 취소
class SlowBackend(MemoryBackend):
    """Redis 처럼 잠금 해제에도 왕복이 있는 기반 (해제 도중에 끼어들거나 취소될 수 있게)"""

    async def release_lock(self, key, token=None):
        await asyncio.sleep(0.005)
        await super().release_lock(key, token)   # 토큰 소유 잠금 (master) — 내 토큰일 때만 푼다


class SlowLLM(LLMProvider):
    """대답이 오래 걸리는 가짜 모델 — 그동안 다른 요청 · 취소가 끼어든다"""
    name, model = "fake", "slow-1"

    def __init__(self, delay=0.2):
        self.delay = delay

    async def generate_json(self, *, system, prompt, schema):
        await asyncio.sleep(self.delay)
        if "answer" in (schema or {}).get("properties", {}):
            return {"answer": "음… 그건요.", "reveal": [], "pressure": 1, "demeanor": "calm"}
        if "remark" in (schema or {}).get("properties", {}):
            return {"remark": "잘 들었습니다.", "question": "다음은요?"}
        return {"logic": 60, "evidence": 60, "persuasion": 60, "comment": "좋습니다.", "penalty": "", "answered": True}

    async def stream_text(self, *, system, prompt):
        for part in ("이의 ", "있습니다."):
            await asyncio.sleep(self.delay)
            yield part


def slow_service(delay=0.2):
    store = MemorySingleStore(3600, SlowBackend())
    app = create_app(Settings(), single_store=store, llm=SlowLLM(delay), typing_delay=0,
                     cases=MemoryCaseCatalog(seeds=list(CASES.values())))
    return app.state.modes["single"].service, store


async def _new_trial(svc, case_id="pudding"):
    await svc.cases.init()
    ctx = await svc.create(case_id=case_id, role="defense", who=Identity("p_lock_01", "n", False))
    return ctx.trial.id


def test_lock_is_released_once():
    """해제를 두 번 하면 — 첫 해제 뒤 바로 잠금을 잡은 다음 요청의 잠금까지 두 번째 해제가 지운다 (동시 요청 보호가 깨짐)"""
    async def scenario():
        store = MemorySingleStore(3600, SlowBackend())
        assert await store.acquire_lock("t1", 60)
        got = asyncio.Event()

        async def next_request():
            while not await store.acquire_lock("t1", 60):
                await asyncio.sleep(0)
            got.set()
        waiter = asyncio.create_task(next_request())
        await store.release_lock("t1")
        await asyncio.wait_for(got.wait(), 1)
        await asyncio.sleep(0.02)
        assert await store.is_locked("t1"), "다음 요청의 잠금이 앞 요청의 해제에 지워짐"
        await waiter
    asyncio.run(scenario())


@pytest.mark.parametrize("action", ["interrogate", "argue", "verdict"])
def test_cancelled_request_still_releases_lock(action):
    """새로고침 · 연결 끊김 — Starlette 는 anyio 취소 범위로 요청을 끊는다 (finally 안의 await 까지 다시 취소됨).
    그래도 잠금은 풀려야 한다 (예전엔 3분 동안 '이전 요청을 처리하고 있어요')"""
    async def scenario():
        svc, store = slow_service(0.3)
        tid = await _new_trial(svc)
        if action == "verdict":
            ctx = await svc.open_argument(tid, "p_lock_01", "재판장님, [E2] 를 보십시오. 피고인은 착각했습니다.")
            async for _ in svc.argue_stream(ctx, "재판장님, [E2] 를 보십시오. 피고인은 착각했습니다."):
                pass

        async def run():
            if action == "interrogate":
                await svc.interrogate(tid, "p_lock_01", "w-seojin", "그날 밤 어디 계셨죠?")
            elif action == "argue":
                ctx = await svc.open_argument(tid, "p_lock_01", "재판장님, [E2] 를 보십시오. 피고인은 착각했습니다.")
                async for _ in svc.argue_stream(ctx, "재판장님, [E2] 를 보십시오. 피고인은 착각했습니다."):
                    pass
            else:
                ctx = await svc.open_verdict(tid, "p_lock_01")
                async for _ in svc.verdict_stream(ctx):
                    pass

        with anyio.move_on_after(0.1) as scope:
            async with anyio.create_task_group() as tg:
                tg.start_soon(run)
                await asyncio.sleep(0.05)
                assert await store.is_locked(tid), "처리 중엔 잠겨 있어야"
                view_busy = await store.is_locked(tid)
                assert view_busy
        assert scope.cancelled_caught
        for _ in range(50):                    # 보호된 해제가 끝나기를 잠깐 기다린다
            if not await store.is_locked(tid):
                break
            await asyncio.sleep(0.01)
        assert not await store.is_locked(tid), "취소된 요청이 잠금을 남김"
        saved = await store.get_trial(tid)
        assert saved is not None                       # 기록은 깨지지 않는다
    asyncio.run(scenario())


def test_trial_view_busy_during_slow_request_then_free():
    async def scenario():
        svc, store = slow_service(0.15)
        tid = await _new_trial(svc)
        task = asyncio.create_task(svc.interrogate(tid, "p_lock_01", "w-seojin", "그날 밤 어디 계셨죠?"))
        await asyncio.sleep(0.05)
        assert await store.is_locked(tid)
        await task
        assert not await store.is_locked(tid)
    asyncio.run(scenario())


# ----------------------------------------------------------------------------- _lock_load 경쟁
@pytest.mark.parametrize("pair", [("interrogate", "interrogate"), ("interrogate", "testimony"), ("dilemma", "interrogate"),
                                  ("objection", "objection"), ("forfeit", "interrogate")])
def test_two_concurrent_requests_one_wins(pair):
    async def scenario():
        svc, store = slow_service(0.05)
        tid = await _new_trial(svc, "sim-testimony")
        ctx = await svc.open_argument(tid, "p_lock_01", "재판장님, [E2] 를 보십시오. 피고인은 착각했습니다.")
        async for _ in svc.argue_stream(ctx, "재판장님, [E2] 를 보십시오. 피고인은 착각했습니다."):
            pass
        before = await store.get_trial(tid)
        calls = {
            "interrogate": lambda: svc.interrogate(tid, "p_lock_01", "w-seojin", "그날 밤 어디 계셨죠?"),
            "testimony": lambda: svc.testimony_action(tid, "p_lock_01", "w-seojin", "T2", "present", "E2"),
            "dilemma": lambda: svc.choose_dilemma(tid, "p_lock_01", "x"),
            "objection": lambda: svc.object_round(tid, "p_lock_01", 1, None, "speculation"),
            "forfeit": lambda: svc.forfeit(tid, "p_lock_01"),
        }
        results = await asyncio.gather(*(calls[a]() for a in pair), return_exceptions=True)
        for r in results:
            assert not isinstance(r, Exception) or isinstance(r, GameError), f"예상 밖 예외 {r!r}"
        if pair == ("interrogate", "interrogate"):
            assert sorted(type(r).__name__ for r in results) == ["GameError", "dict"], results
            assert next(r for r in results if isinstance(r, GameError)).code == "busy"
        after = await store.get_trial(tid)
        asked = len(after.interrogations) - len(before.interrogations)
        assert asked == sum(1 for a, r in zip(pair, results) if a in ("interrogate", "testimony") and isinstance(r, dict))
        assert sum(1 for r in after.rounds if r.counter) <= 1, "이의는 라운드당 한 번"
        assert after.questions_left >= 0 and not await store.is_locked(tid)
    asyncio.run(scenario())


# ----------------------------------------------------------------------------- 보충 변론
class EvenLLM(LLMProvider):
    """늘 같은 점수 — 상대측 실력과 비슷하게 맞춰 접전을 만든다"""
    name, model = "fake", "even-1"

    def __init__(self, score):
        self.score = score

    async def generate_json(self, *, system, prompt, schema):
        if "remark" in (schema or {}).get("properties", {}):
            return {"remark": "잘 들었습니다.", "question": ""}
        s = self.score
        return {"logic": s, "evidence": s, "persuasion": s, "comment": "네.", "penalty": "", "answered": True, "cited": []}

    async def stream_text(self, *, system, prompt):
        yield "반론입니다."


def _extra_round_trial(skip_last: bool):
    store = MemorySingleStore(3600)
    app = create_app(Settings(), single_store=store, llm=EvenLLM(50), typing_delay=0,
                     cases=MemoryCaseCatalog(seeds=list(CASES.values())))
    client = LoopClient(app)
    p = {"playerId": "p_extra_01"}
    tid = client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution", **p}).json()["trial"]["id"]   # 푸딩 검사측 쉬움(55) — 접전
    text = "재판장님, 피고인은 그날 냉장고를 열지 않았고 검사측은 직접 증거가 없습니다. 의심만으로는 유죄가 될 수 없습니다."
    for _ in range(3):
        assert client.post(f"/api/trials/{tid}/arguments", json={"text": text, **p}).status_code == 200
    view = client.get(f"/api/trials/{tid}", params=p).json()
    return client, store, tid, p, text, view


def test_extra_round_counts_and_verdict_matches_record():
    client, store, tid, p, text, view = _extra_round_trial(False)
    try:
        t = view["trial"]
        assert t["extraRound"] and t["maxRounds"] == 4 and t["status"] == "in_progress", (t["extraRound"], t["maxRounds"])
        assert any(e["kind"] == "extra_round" for e in t["events"])
        assert client.post(f"/api/trials/{tid}/arguments", json={"text": text, **p}).status_code == 200
        t = client.get(f"/api/trials/{tid}", params=p).json()["trial"]
        assert t["status"] == "awaiting_verdict" and len(t["rounds"]) == 4 and t["maxRounds"] == 4, "보충 변론은 한 번만"
        late = client.post(f"/api/trials/{tid}/arguments", json={"text": text, **p})
        assert late.status_code == 409 and late.json()["detail"]["code"] == "rounds_over"
        res = next(d for n, d in parse_sse(client.post(f"/api/trials/{tid}/verdict", json=p).text) if n == "result")
        stored = asyncio.run(store.get_trial(tid))
        recomputed = compute_verdict(CASES["pudding"], stored.model_copy(update={"verdict": None}))
        assert res["verdict"]["playerAverage"] == recomputed.player_average == round(
            sum(r.evaluation.score for r in stored.rounds) / 4)
        assert res["verdict"]["result"] == recomputed.result and res["verdict"]["outcome"] == recomputed.outcome
    finally:
        client.close()


def test_skipping_extra_round_averages_original_rounds():
    """보충 변론을 쓰지 않고 판결을 청하면 — 예전엔 안 쓴 넷째 라운드가 0점으로 들어가 평균이 3/4 로 떨어졌다"""
    client, store, tid, p, text, view = _extra_round_trial(True)
    try:
        assert view["trial"]["extraRound"]
        res = next(d for n, d in parse_sse(client.post(f"/api/trials/{tid}/verdict", json=p).text) if n == "result")
        stored = asyncio.run(store.get_trial(tid))
        three = round(sum(r.evaluation.score for r in stored.rounds) / 3)
        assert len(stored.rounds) == 3 and res["verdict"]["playerAverage"] == three
    finally:
        client.close()
