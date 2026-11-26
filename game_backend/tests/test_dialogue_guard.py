"""
법정 대사 검사기 (judge/guard.py) · 대사 조립 고침 — 2026-11-24 공개판 품질 점검

실제 LLM(Haiku 5.5) 재판 10판을 돌려 찾은 오류 유형을 하나씩 고정한다 (가짜 LLM 이 그 나쁜 출력을 그대로 낸다)
  repeat     같은 말 되풀이 (증거 제출 때 한 주장을 모두진술 · 반론이 또, 반론 첫마디를 매번 같게, 재판장이 정리에서 묻고 또 물음)
  final_ask  최후 변론 뒤 반론이 '왜 …습니까?' · '설명하셔야 합니다' — 플레이어는 더 말할 차례가 없다 · 판결문이 플레이어에게 물음
  role       '검사:' · '원고측 변호사:' 이름표, '원고측 변호사입니다' 자기소개, 상대측이 '답해 주십시오'(질문은 재판장 몫)
  order      '…판결 선고로 넘어가겠습니다' 뒤에 선제 반박 칭찬이 붙음
  stale      이미 꺼낸 증거(재판장 질문 대상)를 '꺼내려던' 증거라 함 · 이미 나온 증거를 '새 증거'라 함
  misread    답한 질문을 '끝내 답이 없었다' · 짚은 증거를 '한마디도 안 했다'
  ruling · objection · speech · meta · unknown · misquote · ungrounded
"""
import asyncio

from makgan_contract.seeds import seed_case
from app.llm.base import LLMProvider
from app.modes.single.judge import dialogue, guard
from app.modes.single.judge.judge import Judge
from app.modes.single.models import Evaluation, JudgeQuestion, Opening, Round, Trial, Verdict


def run(coro):
    return asyncio.run(coro)


EV = {"E1": "스페셜티 원두 구매 영수증", "E2": "개발자 커뮤니티 게시글 캡처", "E3": "사내 솔챗 채널 인증 사진",
      "E4": "탕비실 선반 위 빈 유리병"}


def scene(speaker="opponent", **kw) -> guard.Scene:
    base = dict(speaker=speaker, me="피고측 변호사", them="원고측 변호사", evidence=dict(EV))
    base.update(kw)
    return guard.Scene(**base)


def kinds(text, sc):
    return guard.kinds_of(guard.check(text, sc))


# ----------------------------------------------------------------------------- repeat
def test_repeat_of_submitted_claim_is_caught_and_dropped():
    said = "피고는 고가 원두임을 알았고, 그래서 자랑 글까지 썼습니다."
    sc = scene(history=[said])
    text = f"피고측 변호사가 피해 간 [E2] 개발자 커뮤니티 게시글 캡처를 보십시오. {said}"
    assert "repeat" in kinds(text, sc)
    fixed, _ = guard.repair(text, sc)
    assert said not in fixed and fixed.startswith("피고측 변호사가 피해 간")


def test_same_frame_with_other_evidence_or_other_quote_is_not_a_repeat():
    sc = scene(speaker="judge", history=["재판부가 물은 「개발자 커뮤니티 게시글 캡처」에 대해서는 답을 들었습니다."])
    assert "repeat" not in kinds("재판부가 물은 「사내 솔챗 채널 인증 사진」에 대해서는 답을 들었습니다.", sc)
    sc = scene(history=["피고측 변호사는 「공용인 줄 알았습니다」라고 하셨습니다."])
    assert "repeat" not in kinds("피고측 변호사는 「이름표가 없었습니다」라고 하셨습니다. 그러나 기록은 다릅니다.", sc)


def test_same_opener_every_round_is_a_repeat_but_objection_is_not():
    sc = scene(openers=["검사 반론하겠습니다."], history=["검사 반론하겠습니다. 배트는 마운드에 있었습니다."])
    assert "repeat" in kinds("검사 반론하겠습니다. 진단서를 보십시오.", sc)
    sc = scene(openers=["이의 있습니다!"], objection="weak", history=["이의 있습니다! 기록과 맞지 않습니다."])
    assert "repeat" not in kinds("이의 있습니다! 영수증을 보십시오.", sc)


def test_judge_asking_in_remark_and_again_in_question_is_a_repeat():
    sc = scene(speaker="judge")
    assert "repeat" in kinds("그렇다면 그 문장은 어떻게 설명하시겠습니까. 해명이 맞닿지 않습니다.", sc)
    assert "repeat" not in kinds("그 문장의 무게는 가볍지 않습니다.", sc)


# ----------------------------------------------------------------------------- final_ask
def test_last_round_rebuttal_must_not_ask_the_player():
    sc = scene(last=True)
    text = ("그러나 배트는 마운드 앞에 있었습니다. 그 배트가 왜 투수의 마운드 앞에 떨어져 있었습니까? "
            "그 돈이 왜 피고 계좌로 들어갔는지부터 설명하셔야 합니다.")
    assert "final_ask" in kinds(text, sc)
    fixed, _ = guard.repair(text, sc)
    assert "?" not in fixed and "설명하셔야" not in fixed
    assert fixed.endswith(guard.OPP_CLOSING) and fixed.count(guard.OPP_CLOSING) == 1


def test_question_mark_is_fine_before_the_last_round():
    assert "final_ask" not in kinds("그 배트가 왜 마운드 앞에 떨어져 있었습니까?", scene(last=False))


def test_final_call_must_be_a_request_not_a_question():
    sc = scene(speaker="question", final_call=True)
    assert "final_ask" in kinds("피고측 변호사, 이 증거를 어떻게 생각하십니까?", sc)
    assert "final_ask" not in kinds("피고측 변호사, 이제 최후 변론입니다. 결론을 말씀하십시오.", sc)


def test_verdict_must_not_ask_the_player():
    sc = scene(speaker="verdict", last=True)
    assert "final_ask" in kinds("주문. 피고인은 무죄. 이유. 근거가 부족했다. 변호인, 다음에는 배트의 행방부터 설명해 보시겠습니까?", sc)


# ----------------------------------------------------------------------------- role
def test_script_label_is_stripped_when_it_is_the_speakers_own():
    sc = scene()
    text = "원고측 변호사: 피고측 변호사께서 「이름표가 없었습니다」라고 하셨는데, 기록은 다릅니다."
    assert "role" in kinds(text, sc)
    fixed, _ = guard.repair(text, sc, )
    assert fixed.startswith("피고측 변호사께서")


def test_someone_elses_label_drops_the_line():
    fixed, issues = guard.repair("재판장: 이의를 기각합니다. 기록은 다릅니다.", scene())
    assert "재판장" not in fixed and "role" in guard.kinds_of(issues)


def test_self_intro_and_demands_are_the_judges_job():
    sc = scene()
    text = "원고측 변호사입니다. 영수증은 7만 원입니다. 이 숫자부터 설명해 주시기 바랍니다."
    assert "role" in kinds(text, sc)
    fixed, _ = guard.repair(text, sc)
    assert fixed == "영수증은 7만 원입니다."


def test_time_with_colon_is_not_a_speaker_label():
    assert "role" not in kinds("원고는 05:10부터 06:40까지 의식이 명료했습니다.", scene())


def test_opponent_ruling_or_judge_objecting_is_role_confusion():
    assert "role" in kinds("이의를 기각합니다. 기록은 다릅니다.", scene())
    assert "role" in kinds("이의 있습니다! 그 말은 틀렸습니다.", scene(speaker="judge"))


# ----------------------------------------------------------------------------- order
def test_closing_must_be_the_last_sentence():
    sc = scene(speaker="judge", last=True)
    text = "근거가 부족합니다. 이로써 판결 선고로 넘어가겠습니다. 원고측 변호사가 꺼내려던 「사내 솔챗 채널 인증 사진」을 먼저 짚었군요."
    assert "order" in kinds(text, sc)
    fixed, _ = guard.repair(text, sc)
    assert fixed.endswith("이로써 판결 선고로 넘어가겠습니다.")


def test_before_closing_inserts_ahead_of_the_closing():
    remark = "근거가 부족합니다. " + dialogue.CLOSING_REMARK
    out = dialogue.before_closing(remark, "선제 반박이 좋았습니다.")
    assert out.index("선제 반박") < out.index("이상으로 양측의 변론을")
    assert dialogue.before_closing("근거가 부족합니다.", "좋았습니다.") == "근거가 부족합니다. 좋았습니다."


# ----------------------------------------------------------------------------- objection · ruling
def test_objection_line_must_match_the_plan():
    fixed, issues = guard.repair("영수증은 7만 원입니다.", scene(objection="no_evidence"))
    assert fixed.startswith("이의 있습니다!") and "objection" in guard.kinds_of(issues)
    fixed, issues = guard.repair("이의 있습니다! 영수증은 7만 원입니다.", scene())
    assert fixed == "영수증은 7만 원입니다." and "objection" in guard.kinds_of(issues)


def test_judge_ruling_opposite_to_the_plan_is_corrected():
    sc = scene(speaker="judge", objection="weak", ruling="sustained")
    fixed, issues = guard.repair("이의를 기각합니다. 영수증은 결정적이지 않습니다.", sc)
    assert fixed.startswith("이의를 인정합니다.") and "ruling" in guard.kinds_of(issues)
    fixed, _ = guard.repair("이의를 인정합니다. 영수증은 결정적이지 않습니다.", scene(speaker="judge"))
    assert "이의" not in fixed            # 이의가 없었는데 판정을 말하지 않는다


# ----------------------------------------------------------------------------- misread · stale
def test_answered_question_reported_as_unanswered_is_a_misread():
    sc = scene(speaker="judge", answered=True, pending_target="E2")
    assert "misread" in kinds("재판부가 물은 질문에 끝내 답하지 않았습니다.", sc)
    sc = scene(speaker="judge", answered_ids={"E2"}, last=True)
    assert "misread" in kinds("「개발자 커뮤니티 게시글 캡처」의 문장에 대한 답은 끝내 없었습니다.", sc)
    # 답은 했지만 약했다는 평가는 오독이 아니다
    assert "misread" not in kinds("「개발자 커뮤니티 게시글 캡처」를 짚었으나 설명하지 못했습니다.", sc)


def test_saying_the_player_ignored_evidence_they_cited_is_a_misread():
    sc = scene(cited={"E4"})
    assert "misread" in kinds("피고측 변호사는 [E4] 탕비실 선반 위 빈 유리병에 대해서는 한마디도 하지 않았습니다.", sc)


def test_stale_new_evidence_and_about_to_raise():
    sc = scene(seen={"E1"})
    assert "stale" in kinds("새로운 증거, 「스페셜티 원두 구매 영수증」을 보십시오.", sc)
    sc = scene(speaker="judge", raised_before={"E3"})
    assert "stale" in kinds("원고측 변호사가 꺼내려던 「사내 솔챗 채널 인증 사진」을 피고측 변호사가 먼저 짚었군요.", sc)
    assert "stale" not in kinds("신문에서 새로 드러난 「개발자 커뮤니티 게시글 캡처」를 주목합니다.", scene(speaker="judge", seen={"E1"}))


# ----------------------------------------------------------------------------- speech · meta · unknown · misquote
def test_banmal_sentence_in_formal_line_is_caught_but_quotes_are_not():
    sc = scene()
    assert "speech" in kinds("기록은 분명합니다. 이건 말이 안 된다.", sc)
    assert "speech" not in kinds("피고는 「누가 잘못 둔 거 같은데」라고 썼습니다.", sc)


def test_verdict_register_mix_and_order_part():
    sc = scene(speaker="verdict", last=True, discussed={"E1"})
    text = "주문.\n피고는 원고에게 70,000원을 지급하라.\n\n이유.\n「스페셜티 원두 구매 영수증」은 가치를 보여 준다. 재판부는 이를 무겁게 봅니다."
    ks = kinds(text, sc)
    assert "speech" in ks
    clean = "주문.\n피고는 원고에게 70,000원을 지급하라.\n\n이유.\n「스페셜티 원두 구매 영수증」은 가치를 보여 준다. 재판부는 이를 무겁게 보았다."
    assert kinds(clean, sc) == []


def test_meta_and_unknown_evidence():
    assert "meta" in kinds("3라운드 변론은 좋았습니다.", scene(speaker="judge"))
    assert "unknown" in kinds("[E9] 출입 기록을 보십시오.", scene())
    assert "unknown" not in kinds("[E9] 같은 증거는 없습니다.", scene(argument="[E9] 출입 기록을 보면"))


def test_misquote_is_replaced_with_the_real_quote_but_near_verbatim_passes():
    arg = "문을 열어 둔 것과 벨 고장은 사고와 무관하게 견주가 목줄을 지켰어야 할 의무를 줄이지 않습니다."
    sc = scene(argument=arg, quote="견주가 목줄을 지켰어야 할 의무")
    assert "misquote" not in kinds("「문을 열어 둔 것과 벨 고장은 사고와 무관하게 견주가 목줄을 지켜야 할 의무를 줄이지 않습니다」라고 하셨습니다.", sc)
    assert "misquote" not in kinds("「탕비실 선반 위 빈 유리병」을 보십시오.", sc)       # 증거 이름
    text = "피고측 변호사는 「원두는 원래 공짜였습니다」라고 하셨습니다."
    assert "misquote" in kinds(text, sc)
    fixed, _ = guard.repair(text, sc)
    assert "「견주가 목줄을 지켰어야 할 의무」" in fixed


# ----------------------------------------------------------------------------- 스트리밍 (문장 단위)
def gate_run(sc, chunks):
    g = guard.SentenceGate(sc)
    out = []
    for c in chunks:
        out += g.feed(c)
    out += g.close()
    return "".join(out), g


def test_gate_streams_sentence_by_sentence_and_drops_bad_ones():
    sc = scene(last=True)
    text = "원고측 변호사: 기록은 분명합니다. 영수증은 7만 원입니다. 그 원두가 왜 비었습니까?"
    out, g = gate_run(sc, [text[i:i + 4] for i in range(0, len(text), 4)])
    assert out == "기록은 분명합니다. 영수증은 7만 원입니다. " + guard.OPP_CLOSING
    assert {"role", "final_ask"} <= set(guard.kinds_of(g.issues))


def test_gate_keeps_verdict_paragraphs_and_grounds_the_reason():
    sc = scene(speaker="verdict", last=True, discussed={"E2"})
    text = "주문.\n피고는 원고에게 70,000원을 지급하라.\n\n이유.\n재판부는 기록을 검토하였다. 피고의 착오는 인정하기 어렵다."
    out, g = gate_run(sc, [text[i:i + 5] for i in range(0, len(text), 5)])
    assert out.startswith("주문.\n피고는 원고에게 70,000원을 지급하라.\n\n이유.\n재판부는")
    assert out.endswith("「개발자 커뮤니티 게시글 캡처」을 판단의 중요한 근거로 삼았다.")
    assert "ungrounded" in guard.kinds_of(g.issues)


def test_gate_adds_objection_when_planned():
    out, g = gate_run(scene(objection="no_evidence"), ["증거가 ", "없습니다. 추측", "뿐입니다."])
    assert out == "이의 있습니다! 증거가 없습니다. 추측뿐입니다."


# ----------------------------------------------------------------------------- 규칙 대사 (LLM 없을 때 · 손님 하루 횟수 넘김)
GEISHA = "geisha-coffee"


def g_trial(rounds=(), **kw):
    return Trial(id="t_guard", case_id=GEISHA, player_id="player-0001", nickname="n", role="defense", max_rounds=3,
                 rounds=list(rounds), **kw)


def ev(cited=(), score=40, answered=None):
    e = Evaluation(logic=score, evidence=score, persuasion=score, comment="c", cited_evidence=list(cited))
    e.answered = answered
    return e


def test_rule_last_round_rebuttal_never_asks_and_never_repeats_claims():
    case = seed_case(GEISHA)
    opening = dialogue.opening(case, "defense")
    r1 = Round(number=1, argument="[E1] 병은 이름표가 없었습니다.", evaluation=ev(["E1"]), rebuttal="", raised="E3",
               question=JudgeQuestion(text="q", target="E3"))
    r2 = Round(number=2, argument="[E4] 수칙상 공용입니다.", evaluation=ev(["E4"]), rebuttal="", raised="E5",
               question=JudgeQuestion(text="q", target="E5"))
    for seed in range(12):        # 대사 고르기는 재판 ID 로 정해진다 — 여러 재판에서 모두
        trial = g_trial([r1, r2], opening=opening).model_copy(update={"id": f"t_guard{seed}"})
        plan = dialogue.plan_exchange(case, trial, "재판장님, 억울합니다. 다시 봐 주십시오.", ev([], 30, answered=False))
        assert plan.last
        text = dialogue.rule_rebuttal(case, trial, plan)
        assert "?" not in text, text
        sc = guard.scene_for("rebuttal", case, trial, 3, argument="재판장님, 억울합니다.", plan=plan)
        assert not {"final_ask", "repeat"} & set(kinds(text, sc)), text


def test_rule_remark_wording_by_round():
    case = seed_case(GEISHA)
    trial = g_trial(opening=dialogue.opening(case, "defense"))
    plan = dialogue.plan_exchange(case, trial, "그냥 억울합니다.", ev([], 30, answered=False))
    remark = dialogue.rule_remark(case, trial, plan, ev([], 30))
    assert "끝내" not in remark and "아직 듣지 못했습니다" in remark      # 첫 라운드부터 '끝내' 는 어색하다
    assert dialogue.their("피고측 변호사") == "피고측 변호사의" and dialogue.their("검사") == "검사측"
    assert dialogue.side_of("원고 대리인") == "원고측"


def test_weak_remark_does_not_repeat_across_rounds():
    case = seed_case(GEISHA)
    trial = g_trial(opening=dialogue.opening(case, "defense"))
    seen = []
    for n in range(3):
        rounds = [Round(number=i + 1, argument="a", evaluation=ev(["E1"], 40), remark=seen[i]) for i in range(n)]
        t = trial.model_copy(update={"rounds": rounds})
        plan = dialogue.plan_exchange(case, t, "[E1] 억울합니다.", ev(["E1"], 40))
        remark = dialogue.rule_remark(case, t, plan, ev(["E1"], 40))
        seen.append(remark)
    weak = [w for w in dialogue.WEAK_REMARKS if any(w in r for r in seen)]
    assert len(weak) == len([r for r in seen if any(w in r for w in dialogue.WEAK_REMARKS)])


def test_opening_does_not_repeat_the_claim_just_made_when_submitting():
    case = seed_case(GEISHA)
    first = next(e for e in case.evidence if not e.hidden and e.favors == "prosecution")
    said = dialogue.claim(case, "prosecution", first.id)
    plain = dialogue.opening(case, "defense", brief=True)
    assert said in plain.statement
    brief = dialogue.opening(case, "defense", brief=True, spoken=[said])
    assert said not in brief.statement and "방금 제출한" in brief.statement
    assert brief.question.target == first.id


def test_final_call_text_for_extra_round():
    case = seed_case(GEISHA)
    trial = g_trial(opening=dialogue.opening(case, "defense"))
    plan = dialogue.plan_exchange(case, trial, "[E1] 억울합니다.", ev(["E1"]))
    plan.extra = True
    assert "보충 변론" in dialogue.final_call_text(case, plan, "E3")
    plan.extra = False
    assert "최후 변론" in dialogue.final_call_text(case, plan, None)


# ----------------------------------------------------------------------------- 가짜 LLM 이 나쁜 대사를 낼 때 (판사 전체 흐름)
class BadLLM(LLMProvider):
    """실제 LLM 시험에서 나온 나쁜 대사를 그대로 내는 가짜 공급자"""
    name, model = "fake", "fake-1"

    def __init__(self, rebuttal="", ruling=None, verdict=""):
        self.reb, self.rul, self.ver = rebuttal, ruling or {}, verdict

    async def generate_json(self, *, system, prompt, schema):
        if "<ruling>" in prompt:
            return dict(self.rul)
        return {"logic": 60, "evidence": 60, "persuasion": 60, "comment": "좋습니다.", "penalty": "", "answered": True, "cited": []}

    async def stream_text(self, *, system, prompt):
        text = self.ver if "판결문" in prompt else self.reb
        for i in range(0, len(text), 7):
            yield text[i:i + 7]


async def collect(gen):
    return "".join([c async for c in gen])


def _last_round_trial(case):
    opening = dialogue.opening(case, "defense")
    rounds = [Round(number=1, argument="[E1] 이름표가 없었습니다.", evaluation=ev(["E1"], 60, True), raised="E3",
                    question=JudgeQuestion(text="피고측 변호사, [E3]는요?", target="E3")),
              Round(number=2, argument="[E3] 공용인 줄 알았습니다.", evaluation=ev(["E3"], 60, True), raised="E5",
                    question=JudgeQuestion(text="피고측 변호사, 이제 최후 변론입니다.", target="E5"))]
    return g_trial(rounds, opening=opening)


def test_fake_llm_bad_last_rebuttal_is_cleaned():
    case = seed_case(GEISHA)
    trial = _last_round_trial(case)
    argument = "[E5] 영수증은 구입량만 보여 줄 뿐입니다. 재판부의 현명한 판단을 바랍니다."
    e = ev(["E5"], 60, True)
    plan = dialogue.plan_exchange(case, trial, argument, e)
    assert plan.last
    bad = ("원고측 변호사: 피고측 변호사께서 「영수증은 구입량만 보여 줄 뿐입니다」라고 하셨는데, 그렇지 않습니다. "
           "원고측 변호사입니다. 그 원두가 왜 탕비실에 있었는지부터 설명하셔야 합니다. 피고는 왜 확인하지 않았습니까?")
    judge = Judge(BadLLM(rebuttal=bad), typing_delay=0)
    history = list(trial.rounds)
    trial.rounds.append(Round(number=3, argument=argument, evaluation=e))
    out = run(collect(judge.rebuttal(case, trial, history, argument, plan)))
    assert out.startswith("피고측 변호사께서 「영수증은 구입량만 보여 줄 뿐입니다」")
    assert "?" not in out and "설명하셔야" not in out and "원고측 변호사입니다" not in out
    assert out.endswith(guard.OPP_CLOSING)


def test_fake_llm_bad_ruling_is_cleaned_and_final_call_kept():
    case = seed_case(GEISHA)
    opening = dialogue.opening(case, "defense")
    r1 = Round(number=1, argument="[E1] 이름표가 없었습니다.", evaluation=ev(["E1"], 60, True), raised="E3",
               question=JudgeQuestion(text="피고측 변호사, [E3]는요?", target="E3"))
    trial = g_trial([r1], opening=opening)
    argument = "그냥 억울합니다."
    e = ev([], 30, False)
    plan = dialogue.plan_exchange(case, trial, argument, e)
    assert plan.next_final and plan.objection == "no_evidence" and plan.ruling == "sustained"
    llm = BadLLM(ruling={"remark": "이의를 기각합니다. 재판장: 그 사진은 어떻게 설명하시겠습니까? 주장이 약합니다.",
                         "question": "피고측 변호사, 이 증거를 어떻게 생각하십니까?"})
    rnd = Round(number=2, argument=argument, evaluation=e, rebuttal="이의 있습니다! 증거가 없습니다.")
    history = list(trial.rounds)
    trial.rounds.append(rnd)
    remark, question, source = run(Judge(llm, typing_delay=0).ruling(case, trial, history, rnd, plan))
    assert source == "llm"
    assert remark.startswith("이의를 인정합니다.") and "기각" not in remark and "?" not in remark and "재판장:" not in remark
    assert question.text.startswith(f"{plan.me}, 이제 최후 변론입니다.") and not question.text.endswith("?")


def test_fake_llm_verdict_asking_player_is_cleaned():
    case = seed_case(GEISHA)
    trial = _last_round_trial(case)
    trial.rounds.append(Round(number=3, argument="[E5] 결론입니다.", evaluation=ev(["E5"], 60, True), raised="E2"))
    verdict = Verdict(outcome="not_guilty", sentence="원고의 청구를 기각한다.", player_won=True, player_average=60,
                      opponent_power=50, grade="B", result="win", final_score=60, perfect=False)
    text = ("주문.\n원고의 청구를 기각한다.\n\n이유.\n「사내 솔챗 채널 인증 사진」은 나눔의 정황이다. 재판부는 피고의 착오를 인정합니다. "
            "변호인, 다음에는 이름표부터 확인해 보시겠습니까?")
    out = run(collect(Judge(BadLLM(verdict=text), typing_delay=0).verdict_text(case, trial, verdict)))
    assert out.startswith("주문.\n원고의 청구를 기각한다.\n\n이유.\n")
    assert "?" not in out and "인정합니다" not in out


def test_question_must_address_the_player():
    sc = scene(speaker="question")
    assert "role" in kinds("원고측 변호사, 영수증은 어떻게 보십니까?", sc)
    assert "role" not in kinds("피고측 변호사, 원고측 변호사의 말대로라면 영수증은 어떻게 됩니까?", sc)


def test_raised_ids_are_what_the_opponent_already_pressed():
    """'꺼내려던' 칭찬을 막는 기준 — 반론에서 들이밀었거나 재판장이 물은 증거 (증거조사 일괄 제출만 한 것은 아직 아니다)"""
    case = seed_case(GEISHA)
    trial = _last_round_trial(case)
    ids = guard.raised_ids(case, trial, 2)
    assert {"E3", "E5"} <= ids
    assert "E2" not in guard.raised_ids(case, trial, 0) or "E2" in trial.opening.statement


def test_civil_case_judge_title_is_civil_division():
    """민사 사건(손해배상) 법정에 '형사부 부장판사' 가 앉아 있던 것 — 명단 직함은 그대로 두고 민사면 민사부로"""
    from app.modes.single import judges
    from app.modes.single.judge import prompts
    jid = judges.roster()[0]["id"]
    raw = judges.get(jid)["title"]
    assert "형사" in raw
    assert judges.public(jid)["title"] == raw
    assert "민사" in judges.public(jid, civil=True)["title"] and "형사" not in judges.public(jid, civil=True)["title"]
    assert "민사" in judges.voice(jid, True)
    assert prompts.is_civil(seed_case(GEISHA))


def test_dropped_sentence_does_not_leave_a_dangling_connective():
    sc = scene(history=["피고는 고가 원두임을 알았습니다."])
    fixed, _ = guard.repair("피고는 고가 원두임을 알았습니다. 그러나 영수증은 7만 원입니다.", sc)
    assert fixed == "영수증은 7만 원입니다."
    out, _ = gate_run(sc, ["피고는 고가 원두임을 알았습니다. 그러나 ", "영수증은 7만 원입니다."])
    assert out == "영수증은 7만 원입니다."


def test_rule_verdict_opens_with_the_judgement():
    """판결 뒤 한 화면의 '재판장 한 줄' = 이유의 첫 문장 — 규칙 판결문도 판단부터 (게임 용어 없이)"""
    from app.modes.single.judge import rules
    case = seed_case(GEISHA)
    rounds = [Round(number=1, argument="a", evaluation=ev(["E1"], 70, True)),
              Round(number=2, argument="b", evaluation=ev(["E3"], 50, False))]
    text = rules.verdict_text(case, "defense", rounds, "청구 기각", "원고의 청구를 기각한다.", True, 60)
    reason = text.split("이유.", 1)[1].strip()
    assert reason.startswith("재판부는") and "판단한다" in reason.split(".")[0]
    assert "점의 변론" not in text and "라운드" not in text
    assert guard.kinds_of(guard.check(text, scene(speaker="verdict", last=True, discussed={"E1"},
                                                    evidence={e.id: e.name for e in case.evidence}))) == []


def test_closing_line_before_the_last_round_is_out_of_order():
    """실제 LLM 시험: 1라운드 정리 끝에 '판결 선고로 넘어가겠습니다' — 재판은 아직 이어진다"""
    sc = scene(speaker="judge", last=False)
    text = "원고측 변호사, 영수증만으로는 부족합니다. 판결 선고로 넘어가겠습니다."
    assert "order" in kinds(text, sc)
    fixed, _ = guard.repair(text, sc)
    assert fixed == "원고측 변호사, 영수증만으로는 부족합니다."
    assert "order" not in kinds(text, scene(speaker="judge", last=True))


def test_ruling_prompt_says_not_to_close_before_the_last_round():
    from app.modes.single.judge import prompts
    case = seed_case(GEISHA)
    trial = g_trial(opening=dialogue.opening(case, "defense"))
    plan = dialogue.plan_exchange(case, trial, "[E1] 억울합니다.", ev(["E1"]))
    p = prompts.ruling_prompt(case, "defense", [], [], "[E1] 억울합니다.", "반론", 1, plan, "무난함", trial.opening)
    assert "마지막 라운드가 아닙니다" in p and "판결 선고로 넘어간다고 말하세요" not in p
    assert "판결 선고로 넘어가겠다'는 마무리는 remark 의 맨 끝 문장으로만" not in prompts.ruling_system(case)


def test_ascii_double_quotes_keep_a_sentence_whole():
    s = '[E6] 이솔의 다이어리 메모에는 "50g은 팀 나눔용 유리병에. 이름표 붙이기는 내일" 이라고 적혀 있습니다. 그다음 문장입니다.'
    assert guard.split_sentences(s) == ['[E6] 이솔의 다이어리 메모에는 "50g은 팀 나눔용 유리병에. 이름표 붙이기는 내일" 이라고 적혀 있습니다.',
                                        '그다음 문장입니다.']


def test_unknown_evidence_name_in_brackets_is_dropped_not_rewritten():
    """실제 시험: 프롬프트 예시의 없는 증거 이름을 베낀 문장 — 플레이어 구절로 바꿔 넣으면 엉킨다, 뺀다"""
    sc = scene(argument="이름표가 없었습니다.", quote="이름표가 없었습니다")
    text = "벌레는 실제로 나왔습니다. 또 「편의점 카운터 CCTV 캡처」가 아닌 박스 사진이 말해 주듯 부정하기 어렵습니다."
    fixed, issues = guard.repair(text, sc)
    assert "misquote" in guard.kinds_of(issues) and fixed == "벌레는 실제로 나왔습니다."
    # 말을 옮기는 꼴이면 실제 구절로 바꾼다
    fixed, _ = guard.repair("피고측 변호사는 「원두는 공짜였습니다」라고 하셨습니다.", sc)
    assert fixed == "피고측 변호사는 「이름표가 없었습니다」라고 하셨습니다."


def test_meta_word_player_is_removed_from_opponent_line():
    fixed, issues = guard.repair("플레이어 주장은 기록과 맞지 않습니다. 영수증은 7만 원입니다.", scene())
    assert "meta" in guard.kinds_of(issues) and fixed == "영수증은 7만 원입니다."


def test_prompts_have_no_copyable_evidence_placeholder():
    """상대측이 예시 글자 「(증거 목록의 이름)」 를 그대로 옮겨 쓰던 것(실제 LLM 14판 중 misquote 6.2%) — 프롬프트에 복사할 글자를 두지 않는다"""
    from app.modes.single.judge import prompts
    case = seed_case(GEISHA)
    texts = [prompts.rebuttal_system(case, "prosecution"), prompts.ruling_system(case), prompts.verdict_system(case), prompts.EVIDENCE_NAMING]
    for t in texts:
        assert "증거 목록의 이름)" not in t and "(E1 대신" not in t
        assert "「(" not in t
        assert "자리표시" in t                      # 규칙만 말한다
    reb = prompts.rebuttal_system(case, "prosecution")
    first = reb.split("말하는 순서")[0]
    assert "이름표" in first and "자기소개" in first      # 이름표 · 자기소개 금지는 첫머리에서 먼저
