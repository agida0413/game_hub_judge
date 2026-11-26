"""
법정 대사 검사기 확장 (judge/guard_more.py) — 증인 신문 답변 · 변론 평가 한마디 (2026-11-24 2라운드)

가짜 LLM 이 나쁜 출력을 그대로 내는 경우를 하나씩 고정한다 (실제 LLM 호출 없음)
  증인 답변: speech(말투 섞임) · role(대본 꼴 · 판정) · knowledge(증거 번호 · 결론 · 안 보이는 증거) · leak(밝히지 않은 비밀) · repeat · meta
  평가 한마디: speech · role · meta(점수 숫자) · misread(증거를 댔는데 '안 댔다') · tone(점수와 반대) · repeat · order · knowledge
"""
import asyncio

from makgan_contract.seeds import seed_case
from app.llm.base import LLMProvider
from app.modes.single.judge import guard_more
from app.modes.single.judge.judge import Judge
from app.modes.single.models import Evaluation, Interrogation, Round, Trial

GEISHA = "geisha-coffee"


def run(coro):
    return asyncio.run(coro)


class FakeLLM(LLMProvider):
    name, model = "fake", "fake-1"

    def __init__(self, witness=None, evaluation=None):
        self.w, self.e = witness or {}, evaluation or {}

    async def generate_json(self, *, system, prompt, schema):
        props = schema.get("properties", {})
        if "answer" in props:
            return {"reveal": [], "pressure": 0, "demeanor": "calm", **self.w}
        return {"logic": 60, "evidence": 60, "persuasion": 60, "comment": "좋습니다.", "penalty": "", "answered": True,
                "cited": [], **self.e}

    async def stream_text(self, *, system, prompt):
        yield ""


def mk_trial(rounds=(), interrogations=(), **kw):
    return Trial(id="t_more", case_id=GEISHA, player_id="player-0001", nickname="n", role="defense", max_rounds=3,
                 rounds=list(rounds), interrogations=list(interrogations), **kw)


def ask(llm_answer, witness_id="w-taeho", question="그날 탕비실에서 무엇을 하셨습니까?", history=(), **extra):
    case = seed_case(GEISHA)
    trial = mk_trial(interrogations=[Interrogation(witness_id=witness_id, question="앞 질문", answer=a, after_round=0)
                                     for a in history])
    judge = Judge(FakeLLM(witness={"answer": llm_answer, **extra}), typing_delay=0)
    answer, revealed, source, _ = run(judge.interrogate(case, trial, case.witness(witness_id), question, None))
    return answer, revealed, source


# ----------------------------------------------------------------------------- 증인 답변
def test_good_witness_answer_passes_untouched():
    text = "그날은 야근이라 탕비실에서 커피를 내렸습니다. 병에 든 원두가 향이 좋아서 조금 놀랐어요."
    answer, revealed, source = ask(text)
    assert answer == text and source == "llm" and revealed == []


def test_witness_mixed_register_drops_the_odd_sentence():
    answer, _, _ = ask("그날은 야근이라 탕비실에 갔습니다. 거기서 커피 내려 마셨지. 그게 전부입니다.")
    assert "마셨지" not in answer and answer.startswith("그날은 야근이라") and answer.endswith("그게 전부입니다.")


def test_witness_register_switch_against_history_is_caught():
    hist = ["저는 야근을 했습니다. 탕비실에는 잠깐 들렀습니다.", "원두는 병에 들어 있었습니다. 그게 전부입니다."]
    answer, _, _ = ask("그 얘기는 이미 했잖아. 병에 든 원두를 그냥 내렸어.", history=hist)
    # 전부 반말이라 남는 말이 없다 → 규칙 답변 (준비된 말)
    assert "내렸어" not in answer and answer


def test_witness_script_label_and_judge_voice_are_removed():
    answer, _, _ = ask("증인 윤태호: 저는 원두가 공용인 줄 알았습니다. 재판부는 피고에게 유죄를 선고합니다.")
    assert answer == "저는 원두가 공용인 줄 알았습니다."      # 자기 이름표는 떼고, 판정 문장은 뺀다


def test_witness_does_not_know_evidence_numbers_or_the_verdict():
    answer, _, _ = ask("그건 [E3] 사진에 다 나와 있습니다. 저는 그냥 병을 봤습니다. 아무래도 피고는 무죄입니다.")
    assert "[E3]" not in answer and "무죄" not in answer and answer == "저는 그냥 병을 봤습니다."


def test_witness_cannot_name_evidence_not_yet_secured():
    answer, _, _ = ask("제가 올린 개발자 커뮤니티 게시글 캡처가 문제가 되었군요. 저는 병을 봤을 뿐입니다.")
    assert "게시글 캡처" not in answer and answer == "저는 병을 봤을 뿐입니다."


def test_witness_leaking_an_unrevealed_secret_is_cut():
    case = seed_case(GEISHA)
    secret = case.witness("w-yisol").secrets[0].answer
    answer, revealed, _ = ask(f"저는 커피를 좋아합니다. {secret}", witness_id="w-yisol", question="커피를 좋아하세요?")
    assert answer == "저는 커피를 좋아합니다." and revealed == []


def test_witness_revealed_secret_is_allowed_to_speak():
    case = seed_case(GEISHA)
    secret = case.witness("w-yisol").secrets[0]
    answer, revealed, _ = ask(f"…아, 네. {secret.answer}", witness_id="w-yisol", question="소분 하셨죠?", reveal=[secret.id])
    assert secret.answer in answer and revealed == [secret.id]


def test_witness_repeating_the_previous_answer_falls_back_to_the_rule_answer():
    prev = "저는 그날 야근이라 탕비실에서 커피를 내렸습니다."
    answer, _, source = ask(prev, history=[prev])
    assert source == "llm" and answer and answer != prev


def test_witness_meta_talk_is_removed():
    answer, _, _ = ask("저는 AI 라서 모릅니다. 병은 비어 있었습니다. 플레이어님의 질문이 어렵군요.")
    assert answer == "병은 비어 있었습니다."


def test_witness_issue_kinds_are_reported():
    case = seed_case(GEISHA)
    w = case.witness("w-taeho")
    ws = guard_more.witness_scene(case, mk_trial(), w, "무엇을 하셨나요?", set())
    kinds = guard_more.kinds_of(guard_more.check_witness("재판장: 병을 봤다. 그건 [E1] 입니다.", ws))
    assert {"role", "knowledge", "speech"} <= set(kinds)


# ----------------------------------------------------------------------------- 평가 한마디
def evaluate(comment, argument="[E1] 병에는 이름표가 없었습니다. 공용인 줄 알 수밖에 없었습니다.", rounds=(), **scores):
    case = seed_case(GEISHA)
    trial = mk_trial(rounds)
    llm = FakeLLM(evaluation={"comment": comment, "cited": ["E1"], **scores})
    return run(Judge(llm, typing_delay=0).evaluate(case, trial, argument))


def test_good_comment_passes_untouched_and_scores_are_not_changed():
    ev = evaluate("[E1] 선반 위 빈 병을 짚은 점이 좋았습니다. 다만 상대측 영수증과의 연결이 더 필요합니다.")
    assert ev.comment.startswith("[E1] 선반 위 빈 병을") and ev.logic == 60


def test_comment_with_score_numbers_and_game_words_is_cut():
    ev = evaluate("논리 70점, 증거 85점을 드립니다. 증거를 정확히 짚으셨습니다. 플레이어님 수고하셨습니다.")
    assert ev.comment == "증거를 정확히 짚으셨습니다."
    assert ev.logic == 60                                                  # 점수는 그대로 (코드 계산)


def test_comment_banmal_and_script_label():
    ev = evaluate("재판장: 이 변론은 요지가 분명합니다. 증거도 잘 썼다.")
    assert ev.comment == "이 변론은 요지가 분명합니다."


def test_comment_that_says_no_evidence_when_evidence_was_cited_is_a_misread():
    ev = evaluate("증거를 하나도 제시하지 않았습니다. 그래도 열의는 느껴집니다.")
    assert "하나도" not in ev.comment and ev.comment == "그래도 열의는 느껴집니다."


def test_praise_for_a_very_low_score_and_scolding_for_a_high_score_are_tone_errors():
    low = evaluate("정말 훌륭한 변론이었습니다. 재판부가 감탄했습니다.", logic=20, evidence=20, persuasion=20)
    assert "훌륭" not in low.comment and low.comment
    high = evaluate("근거가 없고 허술합니다.", logic=90, evidence=90, persuasion=90)
    assert "허술" not in high.comment and high.comment


def test_comment_repeating_the_last_rounds_comment_or_the_argument_is_cut():
    prev = Round(number=1, argument="x", evaluation=Evaluation(logic=50, evidence=50, persuasion=50,
                 comment="요지는 알겠지만 증거와의 연결이 부족합니다."))
    ev = evaluate("요지는 알겠지만 증거와의 연결이 부족합니다. 이번에는 영수증을 짚은 점이 눈에 띕니다.", rounds=[prev])
    assert ev.comment == "이번에는 영수증을 짚은 점이 눈에 띕니다."
    arg = "병에는 이름표가 없었고 공용 선반에 놓여 있었으므로 공용품으로 알 수밖에 없었습니다."
    ev = evaluate(f"{arg} 설득력이 있었습니다.", argument=arg)
    assert ev.comment == "설득력이 있었습니다."


def test_comment_before_the_last_round_must_not_close_the_trial():
    ev = evaluate("변론 잘 들었습니다. 이제 판결을 선고하겠습니다.")
    assert "선고" not in ev.comment and ev.comment == "변론 잘 들었습니다."


def test_comment_naming_an_unsecured_evidence_is_cut():
    ev = evaluate("[E1] 선반 위 빈 병은 좋은 근거입니다. 그리고 이솔의 다이어리 메모가 결정적이었습니다.")
    assert "다이어리" not in ev.comment and ev.comment == "[E1] 선반 위 빈 병은 좋은 근거입니다."


def test_comment_that_is_all_bad_falls_back_to_a_rule_comment():
    ev = evaluate("논리 70점입니다. 플레이어님 고생하셨습니다.")
    assert ev.comment and "점" not in ev.comment and "플레이어" not in ev.comment


def test_comment_guard_counts_in_metrics():
    from app.modes.single import metrics
    before = metrics.GUARD_LINES.labels("comment", "llm")._value.get()
    evaluate("논리 70점입니다. 잘하셨습니다.")
    assert metrics.GUARD_LINES.labels("comment", "llm")._value.get() == before + 1
    assert "comment" in metrics.GUARD_LINE_KINDS and "witness" in metrics.GUARD_LINE_KINDS


def test_rule_comments_pass_the_guard():
    """규칙 한마디는 검사기를 거치지 않는다 — 대신 규칙 문구 전부가 검사를 통과해야 한다 (어조는 점수대가 정한다)"""
    from app.modes.single.judge import rules
    case = seed_case(GEISHA)
    cs = guard_more.comment_scene(case, mk_trial(), "x", 50, None, [])
    cs.last = True
    for options in rules.COMMENTS.values():
        for text in options:
            assert not [i for i in guard_more.check_comment(text, cs) if i.kind != "tone"], text


# ----------------------------------------------------------------------------- 오탐 점검 · 재판 기록 형식
def test_authored_witness_lines_are_almost_never_flagged():
    """사건에 미리 쓰인 증인 대사(주제 답 · 반응 · 비밀 · 첫마디)를 LLM 답변처럼 검사해 본다 — 오탐이 2% 를 넘으면 검사기가 과하다"""
    from makgan_contract import seeds
    cases = seeds.load_seed_cases()
    cases = list(cases.values()) if isinstance(cases, dict) else list(cases)
    flagged = total = 0
    for case in cases:
        trial = mk_trial()
        for w in case.witnesses:
            texts = [x.answer for x in w.topics] + list(w.fallback) + list((w.reactions or {}).values()) + [w.opening]
            texts += [s.answer for s in w.secrets]
            ws = guard_more.witness_scene(case, trial, w, "질문", {s.id for s in w.secrets})
            for text in texts:
                total += 1
                flagged += bool(guard_more.check_witness(text, ws))
    assert total > 100 and flagged / total <= 0.02, (flagged, total)


def test_transcript_has_no_name_tag_to_imitate():
    """재판 기록 형식 — '[1라운드] 원고측 변호사(AI): …' 처럼 이름표 바로 뒤에 대사가 이어지는 꼴이 없어야 한다
    (LLM 이 그 꼴을 따라 이름표 · 자기소개를 붙이던 원인으로 진단된 형식)"""
    import re
    from app.modes.single.judge import dialogue, prompts
    case = seed_case(GEISHA)
    opening = dialogue.opening(case, "defense")
    ev = Evaluation(logic=60, evidence=60, persuasion=60, comment="c", cited_evidence=["E1"])
    rnd = Round(number=1, argument="[E1] 이름표가 없었습니다.", evaluation=ev, rebuttal="이의 있습니다! 기록과 다릅니다.",
                remark="이의를 기각합니다.", ruling="overruled", objection="weak")
    text = prompts.transcript(case, "defense", [rnd], [], opening, submitted=["영수증은 7만 원입니다."])
    assert "(AI)" not in text and "(플레이어)" not in text
    assert not re.search(r"(변호사|검사|재판장|플레이어)[^\n:]{0,12}:\s*\S", text)       # '이름표: 대사' 꼴 없음
    assert "[1라운드 · 상대측의 반론 (이의 제기)]\n  이의 있습니다! 기록과 다릅니다." in text
    assert "[1라운드 · 플레이어(피고 대리인)의 변론]\n  [E1] 이름표가 없었습니다." in text


def test_rebuttal_and_verdict_prompts_ask_for_the_line_only():
    from app.modes.single.judge import dialogue, prompts
    case = seed_case(GEISHA)
    opening = dialogue.opening(case, "defense")
    p = prompts.rebuttal_prompt(case, "defense", [], [], "[E1] 이름표가 없었습니다.", 1, None, opening)
    assert "대사 본문만" in p and "자기소개로 시작하지 마세요" in p
    v = prompts.verdict_prompt(case, "defense", [], [], "무죄", "원고의 청구를 기각한다.", True, 70, opening)
    assert "판결문 본문만" in v


def test_LLM_구조화_응답_스키마에_숫자_범위_키워드가_없다():
    """실제 LLM(claude-haiku-5-5) 이 integer 의 minimum · maximum 을 거부해 증인 신문이 늘 규칙 답변으로 떨어졌다 (11/24 실측) — 범위는 코드가 자른다"""
    import json
    from app.modes.single.judge import prompts
    for name in ("WITNESS_SCHEMA", "RULING_SCHEMA", "EVALUATION_SCHEMA"):
        schema = getattr(prompts, name, None)
        if schema is not None:
            text = json.dumps(schema)
            assert '"minimum"' not in text and '"maximum"' not in text, name
