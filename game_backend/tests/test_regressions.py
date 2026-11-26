"""이번에 시뮬레이션 · 성질 시험으로 찾아 고친 문제들의 회귀 시험 (하나에 하나씩, 외부 호출 없음)"""
import asyncio

from tests.fastclient import FastClient as TestClient   # TestClient 와 같은 모양 · 요청당 수십 ms → 몇 ms

from app.catalog.memory import MemoryCaseCatalog
from app.core.config import Settings
from app.llm.base import LLMProvider
from app.main import create_app
from app.modes.single.judge.judge import Judge
from app.modes.single.models import Evaluation, Round, Trial, TrialStatus, Verdict
from app.modes.single.store_memory import MemorySingleStore

from tests.sim_cases import CASES

PLAYER = "player_regress_01"


def client_and_service(llm=None):
    app = create_app(Settings(), single_store=MemorySingleStore(3600), llm=llm, typing_delay=0,
                     cases=MemoryCaseCatalog(seeds=list(CASES.values())))
    return TestClient(app), app.state.modes["single"].service


def finished_trial(**kw) -> Trial:
    ev = Evaluation(logic=20, evidence=20, persuasion=20, comment="c")
    v = Verdict(outcome="guilty", result="loss", player_won=False, player_average=20, opponent_power=55,
                final_score=0, grade="D", sentence="s", text="판결문")
    return Trial(id="t_regress_0001", case_id="pudding", player_id=PLAYER, nickname="n", role="defense", max_rounds=1,
                 status=TrialStatus.FINISHED, verdict=v,
                 rounds=[Round(number=1, argument="짧다", evaluation=ev, objection="no_evidence", ruling="sustained",
                               rebuttal="반론")], **kw)


def test_objection_reply_refused_after_verdict():
    """예전엔 판결이 난 재판에서도 마지막 라운드의 이의 판정을 뒤집을 수 있었다 (복기 · 기록이 바뀜)"""
    client, svc = client_and_service()
    asyncio.run(svc.store.save_trial(finished_trial()))
    res = client.post("/api/trials/t_regress_0001/objection-reply", json={"playerId": PLAYER, "round": 1, "evidenceId": "E2"})
    assert res.status_code == 409 and res.json()["detail"]["code"] == "trial_closed"
    view = client.get("/api/trials/t_regress_0001", params={"playerId": PLAYER}).json()
    assert view["trial"]["rounds"][0]["ruling"] == "sustained" and view["trial"]["rounds"][0]["reply"] is None


def test_investigation_timeline_hides_links_to_unfound_clue_evidence():
    """조사 중 경위(timeline)에 아직 못 찾은 조사 증거가 이어져 있었다 — 사건 공개 화면은 떼는데 재판 화면만 그대로"""
    client, _ = client_and_service()
    public = client.get("/api/cases/dawn-store-test").json()
    view = client.post("/api/trials", json={"caseId": "dawn-store-test", "role": "defense", "playerId": PLAYER}).json()
    tid = view["trial"]["id"]
    links = lambda v: {t.get("evidenceId") for t in v["timeline"]}   # noqa: E731
    assert "E5" not in links(public) and "E5" not in links(view)
    act = lambda **b: client.post(f"/api/trials/{tid}/investigate", json={"playerId": PLAYER, **b}).json()   # noqa: E731
    act(action="ask", witnessId="W1", topicId="Q2")                       # L3 열림
    act(action="visit", locationId="L3")
    found = act(action="search", locationId="L3", x=50, y=50, aspect=4 / 3, tool="search")
    assert "E5" in found["trial"]["investigation"]["evidence"]
    assert "E5" in links(found), "찾은 증거의 경위는 다시 이어진다"


class CountingLLM(LLMProvider):
    name, model = "fake", "count-1"

    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    async def generate_json(self, *, system, prompt, schema):
        self.calls += 1
        return self.reply

    async def stream_text(self, *, system, prompt):
        self.calls += 1
        yield "반론입니다."


def test_testify_after_verdict_does_not_call_ai():
    """판결 뒤에 증인석을 부르면 쓸 데 없는 AI 증언을 새로 만들었다 (비용)"""
    llm = CountingLLM({"statements": [{"text": "그날 집에 있었습니다.", "secret": "", "press": "", "motive": ""}] * 3})
    client, svc = client_and_service(llm)
    asyncio.run(svc.store.save_trial(finished_trial().model_copy(update={"case_id": "sim-horror"})))
    res = client.post("/api/trials/t_regress_0001/testify", json={"playerId": PLAYER, "witnessId": CASES["sim-horror"].witnesses[0].id})
    assert res.status_code == 200 and llm.calls == 0


def test_non_object_llm_json_falls_back_to_rules():
    """공급자는 json.loads 결과를 그대로 준다 — 'null' · 배열이면 예전엔 raw.get 에서 AttributeError (500)"""
    case = CASES["pudding"]
    t = Trial(id="t_x", case_id="pudding", player_id="p", nickname="n", role="defense", max_rounds=3)
    for junk in (None, [], ["a"], "문자열", 3):
        judge = Judge(CountingLLM(junk), typing_delay=0)
        ev = asyncio.run(judge.evaluate(case, t, "재판장님, [E2] 유통기한 표시를 보면 피고인은 날짜를 착각했습니다."))
        assert ev.source == "rule"
        w = case.witnesses[0]
        answer, revealed, source, mood = asyncio.run(judge.interrogate(case, t, w, "그날 밤 어디 계셨죠?"))
        assert source == "rule" and answer
        assert asyncio.run(judge.derive_testimony(case, w)) is None


def test_derived_testimony_skips_malformed_items():
    """AI 증언 목록에 문자열 · 빈 항목이 섞이면 예전엔 증인석 500 — 이제 그 항목만 건너뛴다"""
    case = CASES["sim-horror"]
    w = next(w for w in case.witnesses if any(s.present for s in w.secrets))
    sec = next(s for s in w.secrets if s.present)
    llm = CountingLLM({"statements": ["문자열 하나", None, {"text": ""},
                                      {"text": "그날 밤 주방엔 안 갔습니다.", "secret": sec.id, "press": "…", "motive": "무서워서"},
                                      {"text": "열한 시쯤 잤습니다.", "secret": "", "press": "", "motive": ""}]})
    out = asyncio.run(Judge(llm, typing_delay=0).derive_testimony(case, w))
    assert [s["id"] for s in out] == ["T1", "T2"] and out[0]["lie"] and not out[1]["lie"]
    assert asyncio.run(Judge(CountingLLM({"statements": "엉뚱"}), typing_delay=0).derive_testimony(case, w)) is None


def test_verdict_retry_after_disconnect_counts_once():
    """판결문 첫 조각 전에 나갔다가 다시 판결을 요청하면 판결 수(mg:verdicts) · 지표가 두 번 올라갔다"""
    client, svc = client_and_service()

    class Counter:
        def __init__(self):
            self.n = {}

        async def incr(self, key):
            self.n[key] = self.n.get(key, 0) + 1
            return self.n[key]
    svc.store.redis = Counter()
    tid = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "playerId": PLAYER}).json()["trial"]["id"]
    client.post(f"/api/trials/{tid}/arguments", json={"playerId": PLAYER, "text": "재판장님, [E2] 유통기한을 보십시오. 피고인은 착각했습니다."})

    async def leave_after_result():
        ctx = await svc.open_verdict(tid, PLAYER)
        gen = svc.verdict_stream(ctx)
        async for chunk in gen:
            if chunk.startswith("event: result"):
                break
        await gen.aclose()                       # 클라이언트가 나감 — 판결문은 비어 있는 채로 저장
    asyncio.run(leave_after_result())
    saved = asyncio.run(svc.store.get_trial(tid))
    assert saved.status == TrialStatus.FINISHED and saved.verdict and not saved.verdict.text
    again = client.post(f"/api/trials/{tid}/verdict", json={"playerId": PLAYER})
    assert again.status_code == 200 and "event: verdict" in again.text
    assert svc.store.redis.n.get("mg:verdicts:pudding") == 1


def test_hall_submit_waits_for_trial_lock():
    """명변론 전당 — 잠금 없이 두 요청이 동시에 오면 둘 다 '아직 안 올림' 검사를 지나 두 번 올라갔다"""
    from app.platform.auth import Identity
    _, svc = client_and_service()
    t = finished_trial()
    t.rounds[0].evaluation = Evaluation(logic=90, evidence=90, persuasion=90, comment="c")
    calls = []

    async def hall_submit(**kw):
        calls.append(kw)
        await asyncio.sleep(0)            # 인증 서비스 왕복 — 그동안 다른 요청이 끼어든다
        return {"id": len(calls)}
    svc.auth.hall_submit = hall_submit
    who = Identity(id=PLAYER, nickname="n", verified=True)

    async def both():
        await svc.store.save_trial(t)
        return await asyncio.gather(svc.submit_hall(t.id, who, 1), svc.submit_hall(t.id, who, 1), return_exceptions=True)
    results = asyncio.run(both())
    assert len(calls) == 1, "전당에는 한 번만"
    assert sum(1 for r in results if isinstance(r, dict)) == 1
