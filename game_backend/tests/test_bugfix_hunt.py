"""
버그 사냥 회귀 테스트 (2026-11-22, feat_bugfix)
  1) 잃어버린 갱신 — 잠금 전에 읽은 재판 기록을 고쳐 저장하면, 그사이 끝난 다른 요청(신문)의 결과가 사라졌다
  2) LLM 이 JSON 객체가 아닌 것(배열 · null)을 돌려주면 raw.get 에서 AttributeError → 변론 · 신문 전체가 오류
  3) 판결이 난 뒤에도 '이의 반박' 이 받아져 저장된 심증이 바뀌었다
  4) 검증에서 거절된 요청이 잠금을 남기지 않는다 (다음 요청이 busy 로 막히지 않음)
"""
import asyncio

from app.core.config import Settings
from app.catalog.factory import create_catalog
from app.llm.base import LLMProvider
from app.modes.single.judge.judge import Judge
from app.modes.single.models import TrialStatus
from app.modes.single.service import SingleTrialService
from app.modes.single.store_memory import MemorySingleStore
from app.platform.auth import Identity
from app.platform.errors import GameError

from tests.test_game import GOOD_DEFENSE, PLAYER, argue, make_client, parse_sse, start


def run(coro):
    return asyncio.run(coro)


def service(llm=None):
    settings = Settings()
    store = MemorySingleStore(3600)
    return SingleTrialService(store, create_catalog(settings.catalog), Judge(llm, typing_delay=0), settings.game), store


# ----------------------------------------------------------------------------- 1) 잃어버린 갱신
def test_interrogation_is_not_lost_when_another_request_read_the_trial_before_it_saved():
    async def scenario():
        svc, store = service()
        await svc.cases.init()
        ctx = await svc.create(case_id="pudding", role="defense", who=Identity(PLAYER, "n", False))
        tid = ctx.trial.id
        stale = await store.get_trial(tid)                   # 두 번째 요청이 먼저 읽어 둔 기록
        await svc.interrogate(tid, PLAYER, "w-seojin", "그날 밤 어디에 계셨습니까?")
        real_get = store.get_trial
        reads = [stale]

        async def get(trial_id):
            return reads.pop(0) if reads else await real_get(trial_id)
        store.get_trial = get
        await svc.interrogate(tid, PLAYER, "w-doyun", "몇 시에 주무셨나요?")
        saved = await real_get(tid)
        assert [q.witness_id for q in saved.interrogations] == ["w-seojin", "w-doyun"]
    run(scenario())


def test_rejected_request_releases_the_lock():
    async def scenario():
        svc, store = service()
        await svc.cases.init()
        ctx = await svc.create(case_id="pudding", role="defense", who=Identity(PLAYER, "n", False))
        tid = ctx.trial.id
        for bad in (lambda: svc.interrogate(tid, PLAYER, "nobody", "누구세요?"),
                    lambda: svc.open_verdict(tid, PLAYER),                       # 변론 전 판결
                    lambda: svc.reply_objection(tid, PLAYER, 1, "E1"),
                    lambda: svc.object_round(tid, PLAYER, 1, "E1")):
            try:
                await bad()
                raise AssertionError("거절돼야 한다")
            except GameError:
                pass
            assert await store.acquire_lock(tid, 5), "거절된 요청이 잠금을 남겼다"
            await store.release_lock(tid)
    run(scenario())


# ----------------------------------------------------------------------------- 2) JSON 이 객체가 아님
class ListLLM(LLMProvider):
    """구조화 응답으로 배열을 돌려주는 LLM (스키마를 어긴 응답)"""
    name, model = "fake", "fake-1"

    async def generate_json(self, *, system, prompt, schema):
        return [{"logic": 90}]

    async def stream_text(self, *, system, prompt):
        yield "반론입니다."


def test_non_object_json_falls_back_to_rules_instead_of_crashing_the_round():
    client = make_client(llm=ListLLM())
    tid = start(client)
    events = parse_sse(argue(client, tid, GOOD_DEFENSE).text)
    names = [n for n, _ in events]
    assert "error" not in names and names[-1] == "done"
    ev = next(d for n, d in events if n == "evaluation")["evaluation"]
    assert ev["source"] == "rule"
    res = client.post(f"/api/trials/{tid}/interrogate",
                      json={"playerId": PLAYER, "witnessId": "w-seojin", "question": "그날 밤 어디에 계셨습니까?"})
    assert res.status_code == 200 and res.json()["answer"]


def test_derive_testimony_ignores_malformed_statements():
    from makgan_contract.seeds import seed_case

    class Weird(ListLLM):
        async def generate_json(self, *, system, prompt, schema):
            return {"statements": ["문자열", None, {"text": "그날은 집에 있었습니다.", "secret": ""},
                                   {"text": "주방엔 가지 않았습니다.", "secret": ""}]}
    case = seed_case("pudding")
    out = run(Judge(Weird(), typing_delay=0).derive_testimony(case, case.witnesses[0]))
    assert out and [s["text"] for s in out] == ["그날은 집에 있었습니다.", "주방엔 가지 않았습니다."]


def test_witness_reveal_as_single_string_is_not_split_into_letters():
    from makgan_contract.seeds import seed_case
    case = seed_case("pudding")
    w = next(w for w in case.witnesses if w.secrets)
    sid = w.secrets[0].id

    class One(ListLLM):
        async def generate_json(self, *, system, prompt, schema):
            return {"answer": "…사실대로 말할게요.", "reveal": sid, "pressure": 3, "demeanor": "breaking"}
    from app.modes.single.models import Trial
    t = Trial(id="t_x", case_id="pudding", player_id="p", nickname="n", role="defense", max_rounds=3)
    _, revealed, source, _ = run(Judge(One(), typing_delay=0).interrogate(case, t, w, "정말입니까?"))
    assert source == "llm" and revealed == [sid]


# ----------------------------------------------------------------------------- 3) 판결 뒤 이의 반박
def test_objection_reply_refused_after_verdict():
    async def scenario():
        svc, store = service()
        await svc.cases.init()
        ctx = await svc.create(case_id="pudding", role="defense", who=Identity(PLAYER, "n", False))
        t = ctx.trial
        from app.modes.single.models import Evaluation, Round
        t.rounds.append(Round(number=1, argument="짧은 변론", rebuttal="반론",
                              evaluation=Evaluation(logic=20, evidence=20, persuasion=20, comment="부족"),
                              objection="no_evidence", ruling="sustained"))
        t.status = TrialStatus.FINISHED
        await store.save_trial(t)
        mine = next(e.id for e in ctx.case.evidence if e.favors == "defense" and not e.hidden)
        try:
            await svc.reply_objection(t.id, PLAYER, 1, mine)
            raise AssertionError("판결 뒤에는 거절돼야 한다")
        except GameError as e:
            assert e.status == 409
        assert (await store.get_trial(t.id)).rounds[0].reply is None
    run(scenario())


def _finished_trial(case_id="pudding", score=20):
    from app.modes.single.models import Evaluation, Round, Trial, Verdict
    ev = Evaluation(logic=score, evidence=score, persuasion=score, comment="c")
    v = Verdict(outcome="guilty", result="loss", player_won=False, player_average=score, opponent_power=55,
                final_score=0, grade="D", sentence="s", text="판결문")
    return Trial(id="t_bugfix_fin01", case_id=case_id, player_id=PLAYER, nickname="n", role="defense", max_rounds=1,
                 status=TrialStatus.FINISHED, verdict=v,
                 rounds=[Round(number=1, argument="짧다", evaluation=ev, rebuttal="반론")])


class _CountingLLM(LLMProvider):
    name, model = "fake", "count-1"

    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    async def generate_json(self, *, system, prompt, schema):
        self.calls += 1
        return self.reply

    async def stream_text(self, *, system, prompt):
        self.calls += 1
        yield "반론입니다."


def test_investigation_timeline_hides_links_to_unfound_clue_evidence():
    """조사 중 경위(timeline)에 아직 못 찾은 조사 증거가 이어져 있었다 — 사건 공개 화면은 떼는데 재판 화면만 그대로"""
    from tests.test_cataclysm import CASE_ID, make_client as cata_client
    client = cata_client()
    public = client.get(f"/api/cases/{CASE_ID}").json()
    view = client.post("/api/trials", json={"caseId": CASE_ID, "role": "defense", "playerId": PLAYER}).json()
    tid = view["trial"]["id"]
    links = lambda v: {t.get("evidenceId") for t in v["timeline"]}   # noqa: E731
    assert "E5" not in links(public) and "E5" not in links(view)
    act = lambda **b: client.post(f"/api/trials/{tid}/investigate", json={"playerId": PLAYER, **b}).json()   # noqa: E731
    act(action="ask", witnessId="W1", topicId="Q2")                       # L3 열림
    act(action="visit", locationId="L3")
    found = act(action="search", locationId="L3", x=50, y=50, aspect=4 / 3, tool="search")
    assert "E5" in found["trial"]["investigation"]["evidence"]
    assert "E5" in links(found), "찾은 증거의 경위는 다시 이어진다"


def test_testify_after_verdict_does_not_call_ai():
    """판결 · 포기 뒤에 증인석을 부르면 쓸 데 없는 AI 증언을 새로 만들었다 (비용)"""
    llm = _CountingLLM({"statements": [{"text": "그날 집에 있었습니다.", "secret": "", "press": "", "motive": ""}] * 3})
    client = make_client(llm=llm)
    svc = client.app.state.modes["single"].service
    run(svc.store.save_trial(_finished_trial()))
    res = client.post("/api/trials/t_bugfix_fin01/testify", json={"playerId": PLAYER, "witnessId": "w-seojin"})
    assert res.status_code == 200 and llm.calls == 0


def test_verdict_retry_after_disconnect_counts_once():
    """판결문 첫 조각 전에 나갔다가 다시 판결을 요청하면 판결 수(mg:verdicts) 가 두 번 올라갔다"""
    client = make_client()
    svc = client.app.state.modes["single"].service

    class Counter:
        def __init__(self):
            self.n = {}

        async def incr(self, key):
            self.n[key] = self.n.get(key, 0) + 1
            return self.n[key]
    tid = start(client)
    argue(client, tid, GOOD_DEFENSE)
    svc.store.redis = Counter()

    async def leave_after_result():
        ctx = await svc.open_verdict(tid, PLAYER)
        gen = svc.verdict_stream(ctx)
        async for chunk in gen:
            if chunk.startswith("event: result"):
                break
        await gen.aclose()                       # 클라이언트가 나감 — 판결문은 비어 있는 채로 저장
    run(leave_after_result())
    saved = run(svc.store.get_trial(tid))
    assert saved.status == TrialStatus.FINISHED and saved.verdict and not saved.verdict.text
    again = client.post(f"/api/trials/{tid}/verdict", json={"playerId": PLAYER})
    assert again.status_code == 200 and "event: verdict" in again.text
    assert svc.store.redis.n.get("mg:verdicts:pudding") == 1


def test_hall_submit_twice_at_once_posts_once():
    """명변론 전당 — 두 요청이 동시에 와도 전당에는 한 번만 (잠금 안에서 '이미 올림' 을 확인)"""
    svc, store = service()
    t = _finished_trial(score=90)
    calls = []

    class FakeAuth:
        from types import SimpleNamespace as _NS
        cfg = _NS(early_access=())

        async def hall_submit(self, **kw):
            calls.append(kw)
            await asyncio.sleep(0)            # 인증 서비스 왕복 — 그동안 다른 요청이 끼어든다
            return {"id": len(calls)}
    svc.auth = FakeAuth()
    who = Identity(id=PLAYER, nickname="n", verified=True)

    async def both():
        await svc.cases.init()
        await store.save_trial(t)
        return await asyncio.gather(svc.submit_hall(t.id, who, 1), svc.submit_hall(t.id, who, 1), return_exceptions=True)
    results = run(both())
    assert len(calls) == 1 and sum(1 for r in results if isinstance(r, dict)) == 1, results


def test_validation_reports_broken_hotspots_instead_of_crashing():
    """조사 포인트 좌표가 글자('왼쪽 위') · id 가 목록이면 float() · set 에서 예외 → 검증 자체가 죽었다"""
    import json as _json

    from makgan_contract.models import Case
    from makgan_contract.validation import validate_case
    from tests.test_cataclysm import FIXTURE
    raw = _json.loads(FIXTURE.read_text(encoding="utf-8"))
    spots = raw["investigation"]["locations"][0]["photo"]["hotspots"]
    spots[0]["x"] = "왼쪽 위"
    spots.append({"id": ["C1"], "x": 10, "y": 10, "r": 5, "label": "l", "note": "n"})
    errors = validate_case(Case.model_validate(raw)).errors
    assert any("좌표" in e for e in errors) and any("형식이 아님" in e for e in errors)


def test_search_rejects_nan_probe():
    """NaN 좌표는 모든 거리 비교가 거짓 → '헛짚음' 판정을 건너뛰어 단서를 공짜로 찾을 수 있었다"""
    from tests.test_cataclysm import load_case
    from app.modes.single import investigation as inv
    case = load_case()
    st = inv.start(case)
    loc = case.investigation.locations[0]
    inv.visit(case, st, loc.id)
    try:
        inv.search(case, st, loc.id, float("nan"), 50, 4 / 3)
        raise AssertionError("NaN 은 거절돼야 한다")
    except GameError as e:
        assert e.code == "bad_probe"


# ----------------------------------------------------------------------------- 잠금 토큰
def test_late_request_does_not_release_someone_elses_lock():
    """TTL 이 지나 다른 요청이 새로 잡은 잠금을, 늦게 끝난 앞 요청이 풀어 버렸다 (값 비교 후 삭제)"""
    from app.platform.backend import MemoryBackend
    from app.modes.single.store_memory import MemorySingleStore as _S

    async def scenario():
        b = MemoryBackend()
        assert await b.acquire_lock("t", 60, "old")
        b._locks["t"] = (0, "old")                         # 앞 요청의 잠금이 TTL 로 만료
        assert await b.acquire_lock("t", 60, "new")       # 다음 요청이 새로 잡음
        await b.release_lock("t", "old")                  # 늦게 끝난 앞 요청
        assert await b.is_locked("t"), "남의 잠금을 풀면 안 된다"
        await b.release_lock("t", "new")
        assert not await b.is_locked("t")
        s = _S(60)
        assert await s.acquire_lock("x", 60, "a") and not await s.acquire_lock("x", 60, "b")
        await s.release_lock("x", "b")
        assert await s.is_locked("x")
        await s.release_lock("x")                         # 토큰 없이 — 예전 방식 (시험 · 관리)
        assert not await s.is_locked("x")
    run(scenario())


def test_service_releases_only_its_own_lock():
    async def scenario():
        svc, store = service()
        await svc.cases.init()
        ctx = await svc.create(case_id="pudding", role="defense", who=Identity(PLAYER, "n", False))
        tid = ctx.trial.id
        real = store.acquire_lock
        seen = []

        async def spy(key, ttl, token="1"):
            seen.append(token)
            return await real(key, ttl, token)
        store.acquire_lock = spy
        await svc.interrogate(tid, PLAYER, "w-seojin", "그날 밤 어디에 계셨습니까?")
        assert seen and seen[-1] != "1" and len(seen[-1]) == 32      # 요청마다 새 토큰
        assert not await store.is_locked(tid)
    run(scenario())
# ----------------------------------------------------------------------------- 5) 한국어 조사
def test_counter_and_event_lines_use_correct_particles():
    from makgan_contract.seeds import seed_case
    from app.modes.single.advocacy import judge_counter
    from app.modes.single.models import Evaluation, Round, Trial
    case = seed_case("pudding")
    t = Trial(id="t_j", case_id="pudding", player_id="p", nickname="n", role="defense", max_rounds=3)
    t.rounds.append(Round(number=1, argument="a", evaluation=Evaluation(logic=50, evidence=50, persuasion=50, comment="c")))
    c = judge_counter(case, t, None, "검사", "misuse")                    # 상대가 증거를 인용하지 않음
    assert "검사는 방금" in c.remark and "검사은" not in c.remark
    e = case.evidence[0]
    t.rounds[-1].raised = e.id
    c = judge_counter(case, t, e, "검사", "contradiction")              # 같은 증거로 반박
    assert "검사가 방금 든" in c.remark and "검사이" not in c.remark


def test_fabrication_comment_particles():
    from makgan_contract.seeds import seed_case
    from app.modes.single.models import Trial
    case = seed_case("pudding")
    t = Trial(id="t_f", case_id="pudding", player_id="p", nickname="n", role="defense", max_rounds=3)
    ev = run(Judge(None, typing_delay=0).evaluate(case, t, "[E11] 경비실 출입 기록을 보면 피고인은 그날 밤 외출했습니다. 그러니 무죄입니다."))
    assert ev.penalty == "증거 날조" and ev.comment.startswith("E11이라는 증거는")
