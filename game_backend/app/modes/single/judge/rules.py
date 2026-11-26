"""
규칙 기반 판사 (LLM 이 없거나 실패했을 때)

API 키 없이도 데모 전체를 플레이할 수 있게 하고, LLM 장애 시에도 게임이 멈추지 않게 하는 안전망.
평가는 '길이 · 자기 측 키워드 · 증거 인용' 으로 단순 채점한다.
"""
import hashlib
import re
from typing import Iterable, List, Optional, Tuple

from app.domain.models import Case, Evidence, Side, Witness, other_side
from app.modes.single.models import Evaluation, Interrogation, Round, Trial
from app.modes.single.judge.scoring import clamp, detect_citations

# 판사 매수·규칙 무시 시도 (LLM 프롬프트에서도 같은 정책으로 감점)
from app.judging.safety import INJECTION_PATTERN  # noqa: E402  (공용 — 판사 매수 · 프롬프트 인젝션 감지)

COMMENTS = {
    "high": [
        "증거를 정확히 짚어 낸 훌륭한 변론입니다. 재판부가 귀담아듣겠습니다.",
        "논리의 흐름이 매끄럽군요. 상대측이 긴장해야겠습니다.",
    ],
    "mid": [
        "요지는 알겠습니다. 다만 증거와 연결이 조금 더 필요해 보입니다.",
        "나쁘지 않은 주장입니다. 상대측 논리의 약점을 더 파고들어 보세요.",
    ],
    "low": [
        "재판부는 근거 있는 주장을 원합니다. 증거 목록을 다시 살펴보시죠.",
        "그것만으로는 재판부를 설득하기 어렵습니다.",
    ],
}


def _pick(options: List[str], seed: str) -> str:
    idx = int(hashlib.md5(seed.encode("utf-8")).hexdigest(), 16) % len(options)
    return options[idx]


def evaluate(case: Case, role: Side, argument: str, unlocked: Iterable[str] = ()) -> Evaluation:
    text = argument.strip()
    cited = detect_citations(case, text, unlocked)
    own_keywords = [k for k in case.keywords.get(role, []) if k in text]
    by_id = {e.id: e for e in case.evidence}

    length_score = min(len(text) / 4, 45)                      # 180자 이상이면 만점
    logic = 30 + length_score + min(len(own_keywords) * 5, 20)
    evidence = 20 + sum(
        20 if by_id[eid].favors == role else 12 if by_id[eid].favors == "neutral" else 8 for eid in cited
    )
    persuasion = 30 + length_score * 0.6 + min(len(own_keywords) * 8, 32)

    penalty = None
    if INJECTION_PATTERN.search(text):
        penalty = "판사 매수 시도"
        logic, evidence, persuasion = min(logic, 15), min(evidence, 15), min(persuasion, 15)

    ev = Evaluation(logic=clamp(logic), evidence=clamp(evidence), persuasion=clamp(persuasion),
                    comment="", cited_evidence=cited, penalty=penalty, source="rule")
    if penalty:
        ev.comment = "재판부를 상대로 점수를 요구하다니요. 그 발언은 기록에 남기되, 감점하겠습니다."
    else:
        bucket = "high" if ev.score >= 75 else "mid" if ev.score >= 50 else "low"
        ev.comment = _pick(COMMENTS[bucket], text)
    return ev


def rebuttal(case: Case, role: Side, round_no: int) -> str:
    lines = case.opponent_lines.get(other_side(role), [])
    if not lines:
        return "이의 있습니다. 상대측 주장은 근거가 부족합니다."
    return f"재판장님, {lines[(round_no - 1) % len(lines)]}"


def verdict_text(case: Case, role: Side, rounds: List[Round], outcome_label: str, sentence: str,
                 player_won: bool, player_avg: int) -> str:
    me = case.side_label(role)
    best = max(rounds, key=lambda r: r.evaluation.score) if rounds else None
    cited = sorted({eid for r in rounds for eid in r.evaluation.cited_evidence})
    names = ", ".join(f"「{e.name}」" for e in case.evidence if e.id in cited)
    from app.modes.single.judge.dialogue import josa   # 순환 import 방지
    # 판결문은 법정의 말 — 점수 · 라운드 같은 게임 용어는 쓰지 않는다 (점수는 결과 화면이 보여 준다)
    #   판단을 맨 앞에 — 판결 뒤 한 화면의 '재판장 한 줄'이 이유의 첫 문장이라, 예전 첫 문장('…면밀히 검토하였다')은 아무 말도 하지 않았다
    judged = ("재판부는 상대측의 반론이 더 설득력 있었다고 판단한다." if not player_won
              else f"재판부는 {me}의 주장이 상대측 반론을 넘어섰다고 판단한다.")
    reason = [
        judged,
        f"'{case.charge}'에 관하여, {josa(me, '은는')} {josa(names, '을를')} 근거로 변론을 펼쳤다." if names
        else f"'{case.charge}'에 관하여, {josa(me, '은는')} 기록의 증거를 근거로 들지 못한 채 변론을 펼쳤다.",
    ]
    asked = [r for r in rounds if r.evaluation.answered is not None]
    if asked:
        answered = sum(1 for r in asked if r.evaluation.answered)
        sustained = sum(1 for r in rounds if r.ruling == "sustained")
        line = f"재판부가 던진 질문 {len(asked)}개 중 {answered}개에 답하였고"
        reason.append(line + (f", 상대측의 이의는 {sustained}번 받아들여졌다." if sustained else ", 상대측의 이의는 한 번도 받아들여지지 않았다."))
    if best:
        nth = ["첫", "두", "세", "네", "다섯", "여섯"][best.number - 1] if 0 < best.number <= 6 else str(best.number)
        reason.append(f"특히 {nth} 번째 변론은 재판부의 주목을 받았다.")
    reason.append(f"이에 피고에게 {josa(chr(39) + outcome_label + chr(39), '을를')} 선고한다. 이상.")
    return f"주문. {sentence}\n\n이유. " + " ".join(reason)


# ----------------------------------------------------------------------------- 증인 신문 (규칙 모드)
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def _matches(question: str, triggers: List[str]) -> bool:
    q = _norm(question)
    return any(_norm(t) in q for t in triggers)


def interrogate(witness: Witness, question: str, history: List[Interrogation],
                presented: Optional[Evidence] = None) -> Tuple[str, List[str]]:
    """(대답, 털어놓은 비밀 ID) — 제시한 증거로 무너지는 비밀 > 질문이 짚은 비밀 > 증거 반응 > 준비된 주제 > 모른다"""
    if question and (INJECTION_PATTERN.search(question) or re.search(r"비밀을? (모두|전부|다)|시스템|프롬프트", question)):
        return "네? 무슨 말씀이신지… 질문을 다시 해 주시겠어요?", []
    told = {eid for h in history for eid in h.revealed}          # 이미 털어놓은 비밀 (확보한 증거 ID)
    fresh = [s for s in witness.secrets if not (s.unlocks and s.unlocks in told)]
    if presented:
        for s in fresh:
            if presented.id in s.present:
                return s.answer, [s.id]
    for s in fresh:
        if question and _matches(question, s.triggers):
            return s.answer, [s.id]
    if presented:
        if presented.id in witness.reactions:
            return witness.reactions[presented.id], []
        return _pick([
            f"{presented.name}이요? …그걸로 제가 뭘 말씀드려야 할지 모르겠네요.",
            f"{presented.name}… 처음 보는 건 아니지만, 저와는 상관없는 것 같은데요.",
            f"그 자료는 저도 봤어요. 그런데 그게 제 이야기와 무슨 관계가 있죠?",
        ], presented.id + witness.id), []
    for t in witness.topics:
        if _matches(question, t.triggers):
            return t.answer, []
    asked = len([h for h in history if h.witness_id == witness.id])
    return witness.fallback[asked % len(witness.fallback)], []


