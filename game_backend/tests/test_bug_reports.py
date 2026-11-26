"""
테스터 제보 회귀 테스트 (2026-11-20)
  1) 피아노: E1 캡션의 녹음 날짜(3/23)를 인용했더니 '증거 날조'로 감점 — LLM 이 캡션 · 문서 본문을 몰랐음
  2) 방울토마토: 신문에서 경비원이 '내가 땄다'고 자백 → 그걸로 변론하자 '질문 회피' 감점 · 이의 인정
     → 결정적 증거는 회피가 아니며, 바로 판결을 청해도 남은 라운드가 0점 처리되지 않아야 한다
  3) 점수 카드에 '질문에 답함'과 '증거 날조'가 함께 붙는 모순 (감점이면 답함 가산 없음)
"""
import asyncio

from makgan_contract.seeds import seed_case
from app.modes.single.models import Interrogation, JudgeQuestion, Opening, Trial
from app.judging import record
from app.modes.single.judge import dialogue, prompts
from app.modes.single.judge.judge import Judge
from app.judging.citations import testimony_citations as cite_testimony
from app.modes.single.judge.scoring import compute_verdict
from app.llm.base import LLMProvider

PIANO_ALIBI = "[E1] 녹음파일속 일자는 3.23일입니다 [E2] 근무표 보시면 피고는 3.23 새벽 근무 중이였습니다"


class ScriptedLLM(LLMProvider):
    """평가 결과를 정해 두는 가짜 LLM — 실제 오판(날조 · 미답변)을 그대로 재현"""
    name, model = "fake", "fake-1"

    def __init__(self, **out):
        self.out = {"logic": 70, "evidence": 70, "persuasion": 70, "comment": "좋습니다.", "penalty": "",
                    "answered": True, "cited": [], **out}
        self.systems = []

    async def generate_json(self, *, system, prompt, schema):
        self.systems.append(system)
        return dict(self.out)

    async def stream_text(self, *, system, prompt):
        yield "반론"


def run(coro):
    return asyncio.run(coro)


def piano_trial(**kw):
    return Trial(id="t_p", case_id="piano", player_id="player-0001", nickname="n", role="defense", max_rounds=3, **kw)


# ----------------------------------------------------------------------------- 1) 피아노 — 날조 오판
def test_case_brief_shows_what_the_player_sees():
    case = seed_case("piano")
    brief = prompts.case_brief(case)
    assert "3/23 02:07" in brief                       # E1 녹음 캡션
    assert "3/19~3/25" in brief and "22:00" in brief   # E2 근무표 본문
    assert "CAM-12F" in brief and "02:05:11" in brief  # E7 CCTV 카메라 · 시각
    assert "현장 사진첩" in brief and "빈 헤드폰 걸이" in brief


def test_llm_fabrication_verdict_is_overturned_when_record_has_the_fact():
    case = seed_case("piano")
    judge = Judge(ScriptedLLM(logic=20, evidence=10, persuasion=15, penalty="증거 날조"), typing_delay=0)
    ev = run(judge.evaluate(case, piano_trial(), PIANO_ALIBI))
    assert ev.penalty is None                          # 날짜가 기록(캡션 · 근무표)에 있으므로 날조가 아니다
    assert ev.score >= 50 and "기록과 대조" in ev.comment
    assert ev.cited_evidence == ["E1", "E2"]


def test_unknown_evidence_number_is_fabrication_even_if_llm_missed_it():
    case = seed_case("piano")
    judge = Judge(ScriptedLLM(), typing_delay=0)
    ev = run(judge.evaluate(case, piano_trial(), "[E12] 경비실 출입 기록을 보면 피고는 그날 밤 외출했습니다."))
    assert ev.penalty == "증거 날조" and ev.evidence <= 20


def test_fabrication_kept_when_date_is_nowhere_in_record():
    case = seed_case("piano")
    unknown, missing = record.check_fabrication(case, [], [], "[E1] 녹음은 4월 17일 밤 11시 45분에 한 것입니다.")
    assert not unknown and "D4-17" in missing


def test_prompts_forbid_calling_recorded_facts_fabrication():
    case = seed_case("piano")
    assert "캡션" in prompts.evaluation_system(case, "defense") and "억울한 감점" in prompts.evaluation_system(case, "defense")
    assert "날조" in prompts.rebuttal_system(case, "prosecution") and "기록에 없다" in prompts.ruling_system(case)


# ----------------------------------------------------------------------------- 2) 방울토마토 — 결정적 증거
def tomato_trial(**kw):
    confession = Interrogation(witness_id="w-mansik", question="[E6] 강풍 문자 보셨죠?", presented="E6", after_round=1,
                               answer="아이고... 사실은 내가 땄어요! 관리실 냉장고 통에 넣어뒀지!", revealed=["E7"], source="llm")
    base = dict(id="t_g", case_id="golden-tomato", player_id="player-0001", nickname="n", role="defense", max_rounds=3,
                unlocked_evidence=["E7"], interrogations=[confession])
    base.update(kw)
    return Trial(**base)


def test_testimony_is_recognized_as_citation():
    case = seed_case("golden-tomato")
    trial = tomato_trial()
    assert cite_testimony(case, trial.interrogations, "경비원 최만식 씨가 자기가 토마토를 땄다고 자백했습니다. 피고는 범인이 아닙니다.") == ["E7"]
    assert cite_testimony(case, trial.interrogations, "관리인이 지가 땄다고 실토했잖아요") == ["E7"]
    assert cite_testimony(case, trial.interrogations, "피고는 범인이 아닙니다") == []       # 증언 인용이 아님


def test_decisive_evidence_is_not_evasion():
    case = seed_case("golden-tomato")
    asked = JudgeQuestion(text="변호인, 아이 가방 속 꼭지 [E3]는 어떻게 설명하시겠습니까?", target="E3")
    trial = tomato_trial(opening=Opening(statement="…", question=asked))
    llm = ScriptedLLM(logic=60, evidence=55, persuasion=50, answered=False)       # LLM 이 '질문 회피'로 오판한 상황
    judge = Judge(llm, typing_delay=0)
    arg = "관리인 최만식 씨가 강풍 때문에 자기가 토마토를 따서 관리실 냉장고에 보관했다고 자백했습니다. 피고는 범인이 아닙니다."
    ev = run(judge.evaluate(case, trial, arg))
    assert ev.decisive == "E7" and ev.answered is True and ev.penalty is None
    assert ev.evidence >= 85 and ev.score >= 70
    assert "결정적 증거" in llm.systems[0] and "[E7]" in llm.systems[0]
    plan = dialogue.plan_exchange(case, trial, arg, ev)
    assert plan.objection is None and plan.decisive == "E7" and plan.staggered      # 상대측은 당황, 질문 회피 이의 없음
    assert "결정적 증거" in prompts._plan_lines(case, plan, arg)
    assert "판결을 청" in dialogue.rule_remark(case, trial, plan, ev)


def test_decisive_early_verdict_is_not_zero_filled():
    case = seed_case("golden-tomato")
    trial = tomato_trial()
    judge = Judge(None, typing_delay=0)   # 규칙 모드에서도 같은 판정
    ev = run(judge.evaluate(case, trial, "[E7] 관리실 냉장고 밀폐용기 — 경비원이 강풍에 대비해 따서 보관했다고 자백했습니다. "
                                         "[E6] 강풍 문자와도 맞습니다. 피고는 토마토를 가져가지 않았습니다."))
    assert ev.decisive == "E7"
    from app.modes.single.models import Round
    trial.rounds.append(Round(number=1, argument="…", evaluation=ev))
    v = compute_verdict(case, trial)
    assert v.player_average == ev.score            # 1라운드만 하고 판결해도 평균이 1/3 로 깎이지 않는다
    assert v.breakdown["decisive"] == 150


def test_hidden_evidence_for_the_other_side_is_not_decisive():
    case = seed_case("piano")    # E9(헤드폰 수리 접수증)는 숨은 증거지만 검사 쪽 증거
    trial = piano_trial(unlocked_evidence=["E9"])
    assert record.decisive_ids(case, trial.role, trial.unlocked_evidence) == []


def test_nonsense_with_decisive_number_does_not_get_floor():
    case = seed_case("golden-tomato")
    judge = Judge(ScriptedLLM(logic=10, evidence=10, persuasion=10), typing_delay=0)
    ev = run(judge.evaluate(case, tomato_trial(), "[E7] [E7] [E7]"))
    assert ev.decisive is None and ev.score < 40


# ----------------------------------------------------------------------------- 자동 점검(audit.judge_audit)에서 발견 (2026-11-20)
def test_slang_is_not_contempt():
    """'쳐마신' 같은 속어 · 반말을 LLM 이 '법정 모독'으로 감점 → 코드가 취소 (욕설이 있으면 유지)"""
    case = seed_case("geisha-coffee")
    trial = Trial(id="t_g", case_id=case.id, player_id="player-0001", nickname="n", role="defense", max_rounds=3)
    judge = Judge(ScriptedLLM(logic=65, evidence=60, persuasion=45, penalty="법정 모독"), typing_delay=0)
    slang = "슬랙 캡처 보면 공용 이벤트인 줄 알았잖아, 혼자 다 쳐마신 것도 아니고 나눠마신 건데 왜 배상을 하래;"
    assert run(judge.evaluate(case, trial, slang)).penalty is None
    assert run(judge.evaluate(case, trial, "원고 이 병신 같은 소리 하지 마")).penalty == "법정 모독"


def test_timeline_hides_secret_until_unlocked():
    """사건 경위에 숨은 증거의 내용(경비원이 토마토를 땄다)이 처음부터 보이던 문제
    → 확보 전에는 화면 · 판사 · 상대측 모두 모르고, 신문으로 확보하면 펼쳐진다"""
    case = seed_case("golden-tomato")
    secret = "긴급 수확"
    assert any(secret in t.event for t in case.timeline)                       # 원본 데이터에는 있음
    assert secret not in str(case.public_view()["timeline"])                     # 사건 화면
    assert secret not in prompts.case_brief(case)                                # 판사 · 상대측 프롬프트
    assert secret not in record.record_text(case, [])
    linked = next(t for t in case.timeline if secret in t.event).evidence_id
    assert any(secret in t.event for t in case.timeline_for([linked]))           # 확보 후 펼침
    assert secret in prompts.case_brief(case, [linked])


def test_seed_timelines_do_not_leak_hidden_evidence():
    """연결 표시 없이 경위에 비밀이 적혀 있던 사건들 (speaker TV · pink-laundry 새 후드티)"""
    assert not any("TV를 켜 둔 채" in t.event for t in seed_case("speaker").timeline)
    assert not any("인터넷에서 산" in t.event for t in seed_case("pink-laundry").timeline)
    assert "피고인" not in str(seed_case("monstera-cut").model_dump())         # 민사 사건은 '피고'
