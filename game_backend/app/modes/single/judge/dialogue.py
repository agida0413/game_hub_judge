"""
법정 대화의 흐름 — 플레이어 · 상대측 · 재판장이 서로의 말을 받아 이어 가도록 짠다

  개정        상대측 모두진술 → 재판장의 첫 질문 ("변호인, [E1]부터 설명해 보시죠")
  매 라운드   플레이어 변론 (재판장 질문에 답했나?)
              → 상대측: (이의 있습니다!) 플레이어 말 한 구절을 「」로 받아 반박 + 아직 답 안 한 증거를 들이민다
              → 재판장: 이의 판정 · 질문에 답했는지 · 양측 핵심 짚기 → 상대측이 들이민 증거로 다음 질문

누가 무엇을 반박하고 무엇을 들이밀지(plan)는 항상 코드가 정한다.
  - 규칙 모드: 이 모듈이 그대로 대사를 만든다 (증거별 claims 대사 + 조사 처리)
  - LLM 모드: 같은 plan 을 프롬프트로 넘겨 LLM 이 말만 다듬는다 → 어느 쪽이든 대화의 연결 구조는 같다
"""
import hashlib
import re
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from app.domain.models import Case, Evidence, Side, other_side
from app.modes.single.models import Evaluation, JudgeQuestion, Opening, Trial

OBJECTION_SCORE = 48        # 이 점수 미만이면 상대측이 이의를 건다
SUSTAIN_SCORE = 50          # 이 점수 미만이면 재판장이 이의를 인정한다
STAGGER_SCORE = 80          # 이 점수 이상(이의 없음)이면 상대측이 휘청인다 — 결정타 연출 (프론트도 같은 기준)


STAGGER_LINES = [            # 결정타를 맞은 상대측의 첫마디 — 라운드마다 다르게
    "크윽… 그, 그렇다 해도!",
    "으윽…! 재, 재판장님, 아직 끝나지 않았습니다.",
    "…흥, 제법이군요. 하지만!",
    "그, 그건…! 아니, 그래도 말입니다.",
    "…예상 밖이군요. 그러나 그것만으로는 부족합니다.",
    "잠, 잠깐! 그 해석에는 구멍이 있습니다.",
]


# ----------------------------------------------------------------------------- 한국어 조사
def _has_batchim(word: str) -> Optional[bool]:
    for ch in reversed(word.strip()):
        if "가" <= ch <= "힣":
            return (ord(ch) - 0xAC00) % 28 != 0
        if ch.isdigit():
            return ch in "0136780"   # 영·일·삼·육·칠·팔·십
        if ch.isalpha():
            return ch.lower() in "lmnr"
    return None


def josa(word: str, pair: str) -> str:
    """josa('변호인', '은는') → '변호인은' / josa('검사', '이가') → '검사가' (모르면 '은(는)')"""
    b = _has_batchim(word)
    if b is None:
        return f"{word}{pair[0]}({pair[1]})"
    return word + (pair[0] if b else pair[1])


def side_of(label: str) -> str:
    """'검사' → '검사측', '피고측 변호사' → '피고측 변호사', '원고 대리인' → '원고측' ('원고 대리인측' 은 어색하다)"""
    if "측" in label:
        return label
    m = re.match(r"^(.+?)\s+(대리인|변호사)$", label)
    return f"{m.group(1)}측" if m else f"{label}측"


def their(label: str) -> str:
    """'검사측' → '검사측' (검사측 이의) · '피고측 변호사' → '피고측 변호사의' (… 변호사 이의 → 조사가 빠진 꼴)"""
    s = side_of(label)
    return s if s.endswith("측") else f"{s}의"


def _pick(options: List[str], seed: str) -> str:
    return options[int(hashlib.md5(seed.encode("utf-8")).hexdigest(), 16) % len(options)]


# ----------------------------------------------------------------------------- 인용 구절 추출
_SENT = re.compile(r"[^.!?。\n]+[.!?。]?")
_LEAD = re.compile(r"^\s*(재판장님|존경하는 재판장님|판사님)\s*[,.!]?\s*")
_META = re.compile(r"(답하겠습니다|말씀드리겠습니다|변론하겠습니다|시작하겠습니다|설명하겠습니다)$")


def quote_of(argument: str, prefer: Optional[str] = None, limit: int = 40) -> str:
    """플레이어 변론에서 상대측이 받아칠 한 구절 — 증거를 인용한 문장 우선, 없으면 가장 긴 문장"""
    sents = [_LEAD.sub("", s).strip(" ,") for s in _SENT.findall(argument)]
    sents = [s for s in sents if len(s) >= 6]
    if not sents:
        return ""
    # '답하겠습니다' 같은 말머리 문장은 받아칠 거리가 없다 → 내용 있는 문장 중에서 고른다
    body = [s for s in sents if not _META.search(s.rstrip(".!?。 "))] or sents
    chosen = None
    if prefer:
        hits = [s for s in body if f"[{prefer}]" in s.upper() or prefer in s.upper()]
        chosen = max(hits, key=len) if hits else None
    if not chosen or len(chosen) < 16:
        chosen = max(body, key=len)
    chosen = chosen.rstrip(".!?。 ")
    if len(chosen) > limit:
        cut = chosen[:limit]
        space = cut.rfind(" ")
        chosen = (cut[:space] if space > limit * 0.55 else cut).rstrip(" ,") + "…"
    return chosen


# ----------------------------------------------------------------------------- 공방 계획
@dataclass
class Plan:
    me: str                                   # 플레이어 호칭 ('변호인')
    them: str                                 # 상대측 호칭 ('검사')
    cited: List[str]
    pending: Optional[JudgeQuestion]
    answered: Optional[bool]
    objection: Optional[str]                  # no_evidence | evaded | weak | penalty
    ruling: Optional[str]                     # sustained | overruled
    attacked: Optional[str]
    raised: Optional[str]
    quote: str
    last: bool
    fresh: List[str] = field(default_factory=list)   # 지난 라운드 이후 신문으로 확보해 이번에 인용한 증거
    staggered: Optional[str] = None           # 결정타를 맞은 상대측의 당황한 첫마디 (그래도 반박은 한다)
    penalty: Optional[str] = None             # 감점 사유 (판사 매수 시도 · 법정 모독 · 증거 날조 …)
    decisive: Optional[str] = None            # 플레이어가 짚은 결정적 증거 → 상대측은 크게 당황, 재판장은 조기 판결을 권함
    next_final: bool = False                  # 다음 라운드가 최후 변론(또는 보충 변론) — 재판장은 질문 대신 '결론을 종합하라' 는 당부
    extra: bool = False                       # 다음 라운드가 보충 변론 (최후 변론 뒤 접전이라 한 번 더) — 당부를 '보충 변론' 으로
    spoken: List[str] = field(default_factory=list)   # 이 재판에서 이미 나온 상대측 · 재판장 대사 (증거 제출 주장 포함) — 같은 주장 되풀이 방지


def answered_question(case: Case, pending: Optional[JudgeQuestion], cited: List[str]) -> Optional[bool]:
    if not pending:
        return None
    if pending.target:
        return pending.target in cited
    return bool(cited)


def pick_raise(trial: Trial, available: List[Evidence], cited: List[str], attacked: Optional[str]) -> Optional[str]:
    """상대측이 이번 반론에서 들이밀 증거 — 상대측에 유리한데 플레이어가 아직 다루지 않은 것 (이미 들이민 건 뒤로)"""
    opp = trial.opponent
    ever_cited = {eid for r in trial.rounds for eid in r.evaluation.cited_evidence} | set(cited)
    ever_raised = [r.raised for r in trial.rounds if r.raised]
    if trial.opening and trial.opening.question.target:
        ever_raised.insert(0, trial.opening.question.target)
    candidates = [e for e in available if e.favors == opp and e.id != attacked] + \
                 [e for e in available if e.favors == "neutral" and e.id != attacked]

    def raise_rank(e: Evidence):
        return (e.id in cited, e.id in ever_cited, ever_raised.count(e.id), not e.hidden)
    raised = min(candidates, key=raise_rank).id if candidates else None
    if raised and raised in cited and len(candidates) > 1:
        raised = min([e for e in candidates if e.id not in cited] or candidates, key=raise_rank).id
    return raised


def forecast(case: Case, trial: Trial) -> Optional[str]:
    """다음 수 예고 — 플레이어가 이 증거를 다루지 않으면 상대측이 다음 반론에서 들이밀 증거.
    플레이어가 변론에서 미리 짚으면(선제 반박) 상대측은 다른 증거로 넘어간다 (pick_raise 가 인용한 증거를 뒤로 미룸)"""
    return pick_raise(trial, case.available_evidence(trial.unlocked_evidence), [], None)


def plan_exchange(case: Case, trial: Trial, argument: str, ev: Evaluation) -> Plan:
    role, opp = trial.role, trial.opponent
    pending = trial.pending_question
    cited = list(ev.cited_evidence)
    answered = ev.answered if ev.answered is not None else answered_question(case, pending, cited)
    available = case.available_evidence(trial.unlocked_evidence)
    by_id = {e.id: e for e in available}

    # 이의: 매수 시도(늘) > 증거 없음 > 약한 변론(공격형만) — 상대측 성향의 '이의 예산' 안에서만
    #   예전엔 질문 회피 · 약한 변론마다 이의를 걸어 변론 50번 중 29번이 "이의 있습니다! … / 이의를 인정합니다" 로 시작했다
    #   (운영 재판 집계 2026-11-22). 질문 회피는 이의 대신 재판장이 짚는다 (rule_remark · ruling 프롬프트)
    from app.modes.single.court import objection_budget
    used = sum(1 for r in trial.rounds if r.objection and r.objection != "penalty")
    budget_left = used < objection_budget(trial.opponent_style)
    objection = None
    if ev.penalty:
        objection = "penalty"
    elif ev.decisive:
        objection = None   # 결정적 증거 앞에서 '질문 회피' · '근거 부족' 이의는 억지다
        answered = True if pending else answered
    elif not cited and budget_left:
        objection = "no_evidence"
    elif ev.score < OBJECTION_SCORE - 10 and budget_left and trial.opponent_style == "aggressive":
        objection = "weak"
    ruling = None
    if objection:
        ruling = "sustained" if (ev.penalty or ev.score < SUSTAIN_SCORE
                                 or (objection == "evaded" and ev.score < SUSTAIN_SCORE + 12)) else "overruled"

    # 반박 대상: 재판장 질문에 답한 증거 > 플레이어 쪽 증거 > 중립 > 상대 쪽 증거를 해명하려 한 것
    def rank(eid):
        e = by_id.get(eid)
        if pending and pending.target == eid:
            return 0
        return {role: 1, "neutral": 2, opp: 3}.get(e.favors if e else "neutral", 4)
    attacked = min(cited, key=rank) if cited else None

    raised = pick_raise(trial, available, cited, attacked)

    since = len(trial.rounds)
    fresh = [eid for q in trial.interrogations if q.after_round == since for eid in q.revealed if eid in cited]
    from app.modes.single.judge.guard import court_history   # 순환 import 방지 (guard 는 이 모듈을 함수 안에서만 쓴다)
    return Plan(me=case.side_label(role), them=case.side_label(opp), cited=cited, pending=pending, penalty=ev.penalty,
                spoken=court_history(case, trial, len(trial.rounds)),
                extra=bool(trial.extra_round) and trial.next_round + 1 == trial.max_rounds,
                staggered=_pick(STAGGER_LINES, f"{trial.id}s{len(trial.rounds)}")
                if objection is None and (ev.score >= STAGGER_SCORE or ev.decisive) else None,
                decisive=ev.decisive if not ev.penalty else None,
                answered=answered, objection=objection, ruling=ruling, attacked=attacked, raised=raised,
                quote=quote_of(argument, attacked), last=trial.next_round >= trial.max_rounds, fresh=fresh,
                next_final=trial.next_round + 1 == trial.max_rounds)


# ----------------------------------------------------------------------------- 대사 재료
def claim(case: Case, side: Side, eid: Optional[str]) -> str:
    e = case.evidence_by_id(eid) if eid else None
    if not e:
        return ""
    if e.claims.get(side):
        return e.claims[side]
    if e.favors == side:
        return f"{e.description}"
    return f"{josa(e.name, '은는')} 그것만으로 아무것도 증명하지 못합니다."


def said_before(text: str, spoken: List[str]) -> bool:
    """이 주장 문장을 이 재판에서 이미 말했나 (증거 제출 · 모두진술 · 앞 라운드) — 첫 문장이 그대로 있으면 말한 것"""
    head = re.split(r"(?<=[.!?])\s+", (text or "").strip())[0].strip()
    return bool(head) and len(head) >= 8 and any(head in s for s in spoken)


AGAIN_LINES = [               # 이미 말한 주장을 되풀이하는 대신 — 같은 증거를 다시 짚을 때
    "앞서 말씀드린 그 사실은 지금도 그대로입니다.",
    "그 기록이 말하는 바는 처음 제출할 때 말씀드린 그대로입니다.",
    "이 점은 이미 말씀드렸고, 아직 아무것도 달라지지 않았습니다.",
]


def fresh_claim(case: Case, side: Side, eid: Optional[str], spoken: List[str], seed: str) -> str:
    """claim() 과 같되, 이미 법정에서 한 주장이면 되풀이하지 않고 짧게 '앞서 말한 그대로' 로"""
    c = claim(case, side, eid)
    if c and said_before(c, spoken):
        left = [x for x in AGAIN_LINES if not any(x in s for s in spoken)] or AGAIN_LINES   # 한 반론 안에서도 같은 말 두 번 없게
        return _pick(left, seed)
    return c


def tag(case: Case, eid: Optional[str], with_name: bool = True) -> str:
    e = case.evidence_by_id(eid) if eid else None
    if not e:
        return ""
    return f"[{e.id}] {e.name}" if with_name else f"[{e.id}]"


def objection_line(case: Case, plan: Plan, seed: str) -> str:
    me = plan.me
    if plan.objection == "penalty":
        return penalty_objection(me, plan.penalty)
    if plan.objection == "evaded":
        t = tag(case, plan.pending.target)
        return _pick([
            f"이의 있습니다! 재판장님께서 {t}에 대해 물으셨는데, {josa(me, '은는')} 답을 피하고 있습니다.",
            f"이의 있습니다! {josa(me, '은는')} 재판장님의 질문을 비켜 가고 있습니다. {t}에 대한 답은 어디 있습니까?",
            f"이의 있습니다! 질문은 {t}{'이었' if _has_batchim(t) else '였'}습니다. {josa(me, '은는')} 엉뚱한 곳을 가리키고 있습니다.",
        ], seed)
    if plan.objection == "no_evidence":
        return _pick([
            f"이의 있습니다! {me}의 주장에는 증거가 하나도 없습니다. 추측을 사실처럼 말하고 있습니다.",
            f"이의 있습니다! 증거 번호 하나 없이 '그랬을 것'이라는 말만 반복하고 있습니다.",
        ], seed)
    return _pick([
        f"이의 있습니다! {me}의 주장은 기록과 맞지 않습니다.",
        f"이의 있습니다! 방금 그 해석은 기록을 너무 멀리 끌고 갔습니다.",
    ], seed)


def penalty_kind(penalty: Optional[str]) -> str:
    p = penalty or ""
    if "배제" in p:
        return "excluded"
    if "매수" in p or "점수" in p or "청탁" in p:
        return "bribe"
    if "날조" in p or "허위" in p or "없는 증거" in p:
        return "fabricated"
    if "모독" in p or "욕설" in p or "비하" in p:
        return "contempt"
    return "other"


def penalty_objection(me: str, penalty: Optional[str]) -> str:
    kind = penalty_kind(penalty)
    if kind == "bribe":
        return f"이의 있습니다! {josa(me, '은는')} 지금 재판부에 점수를 요구하고 있습니다. 이것은 변론이 아니라 청탁입니다."
    if kind == "fabricated":
        return f"이의 있습니다! {josa(me, '은는')} 사건 기록에 없는 증거를 내세우고 있습니다."
    if kind == "contempt":
        return f"이의 있습니다! {me}의 발언은 법정을 모독하고 있습니다."
    if kind == "excluded":
        return f"이의 있습니다! {josa(me, '이가')} 인용한 증거는 이미 증거능력이 배제됐습니다. 위법하게 수집한 증거를 다시 꺼낼 수는 없습니다."
    return f"이의 있습니다! 그것은 변론이라 할 수 없습니다."


def penalty_remark(penalty: Optional[str]) -> str:
    return {
        "excluded": "배제된 증거는 판단의 근거가 될 수 없습니다. 이의를 인정합니다.",
        "bribe": "재판부에 점수를 요구하는 발언은 기록에 남기되, 감점하겠습니다.",
        "fabricated": "기록에 없는 증거를 지어내는 것은 용납할 수 없습니다. 감점하겠습니다.",
        "contempt": "법정에서의 언행에 주의하십시오. 감점하겠습니다.",
    }.get(penalty_kind(penalty), "변론의 본분을 벗어난 발언은 감점하겠습니다.")


# ----------------------------------------------------------------------------- 규칙 모드 대사
def rule_rebuttal(case: Case, trial: Trial, plan: Plan) -> str:
    opp = trial.opponent
    me, n = plan.me, trial.next_round
    seed = f"{trial.id}{n}"
    spoken = list(plan.spoken)
    still = "끝내" if plan.last else "아직"      # 첫 라운드부터 '끝내 답이 없다' 는 어색하다

    def say(eid, key):
        """이 증거에 대한 상대측 주장 — 이미 한 말이면 되풀이하지 않는다 (증거 제출 때 · 앞 라운드)"""
        c = fresh_claim(case, opp, eid, spoken, seed + key)
        spoken.append(c)
        return c

    if plan.objection:
        parts = [objection_line(case, plan, seed)]
    elif plan.staggered:
        parts = [plan.staggered]
    else:
        parts = [_pick(["재판장님.", "재판장님, 짚고 넘어가겠습니다.", "반론하겠습니다, 재판장님."], seed)]

    if plan.quote and plan.attacked:
        lead = "그런데" if plan.objection else "그러나"
        parts.append(f"{josa(me, '은는')} 「{plan.quote}」라고 했습니다. {lead} {say(plan.attacked, 'a')}")
    elif plan.quote and plan.objection != "no_evidence":
        parts.append(f"「{plan.quote}」 — 듣기에는 그럴듯하지만, 그 말을 뒷받침할 기록은 없습니다.")

    if plan.decisive:
        e = case.evidence_by_id(plan.decisive)
        parts.append(f"{josa(tag(case, e.id), '은는')}… 저희도 미처 몰랐던 사실입니다. 다만 그것만으로 모든 의문이 풀린 것은 아닙니다.")
        return " ".join(parts)
    if plan.fresh and plan.attacked not in plan.fresh:
        e = case.evidence_by_id(plan.fresh[0])
        parts.append(f"신문에서 나온 {tag(case, e.id)} 역시 결정적이지 않습니다. {say(e.id, 'f')}")

    if plan.pending and plan.pending.target and plan.answered is False and plan.objection != "evaded":
        # 이의는 걸지 않되 (재판장이 짚는다) 대화로는 받아친다 — 마지막 라운드는 묻지 않는다 (플레이어가 더 말할 차례가 없다)
        t = tag(case, plan.pending.target)
        options = [f"그리고 재판장님이 물으신 {t}에 대해서는 {still} 답이 없군요."]
        if not plan.last:
            options.append(f"{josa(t, '은는')} 어디 갔습니까? 재판장님의 질문은 그것이었습니다.")
        parts.append(_pick(options, seed + "q"))
    elif plan.pending and plan.pending.target and plan.answered and plan.attacked != plan.pending.target:
        parts.append(f"재판장님이 물으신 {tag(case, plan.pending.target, False)}에 대한 {me}의 해명도 충분하지 않습니다.")

    if plan.raised:
        e = case.evidence_by_id(plan.raised)
        before = plan.raised in plan.cited or any(plan.raised in r.evaluation.cited_evidence for r in trial.rounds)
        t = tag(case, e.id)
        if before:
            lead = _pick([f"다시 {josa(t, '을를')} 보십시오.", f"그래도 {josa(t, '은는')} 그대로 남아 있습니다."], seed + "r")
        elif plan.last:
            lead = _pick([f"그리고 {josa(me, '은는')} 끝내 {t}에 대해서는 한마디도 하지 않았습니다.",
                          f"{josa(me, '이가')} 피해 간 {josa(t, '을를')} 재판부는 기억해 주십시오."], seed + "r")
        else:
            lead = _pick([f"그리고 {josa(me, '은는')} {t}에 대해서는 한마디도 하지 않았습니다.",
                          f"그런데 {josa(t, '은는')} 왜 외면하십니까?",
                          f"{josa(me, '이가')} 피해 간 {josa(t, '을를')} 보십시오."], seed + "r")
        parts.append(f"{lead} {say(e.id, 'r')}")
    if len(parts) < 3:
        lines = [ln for ln in case.opponent_lines.get(opp, []) if not said_before(ln, spoken)]
        if lines:
            parts.append(lines[(n - 1) % len(lines)])
    if plan.last and len(parts) < 4:
        parts.append(_pick(["재판부의 현명한 판단을 바랍니다.", "이상으로 저희 측 반론을 마치겠습니다."], seed + "e"))
    return " ".join(parts)


WEAK_REMARKS = [              # 설득이 부족한 변론 — 라운드마다 다르게 (같은 말 되풀이 방지)
    "지금까지의 변론만으로는 재판부를 설득하기 어렵습니다.",
    "재판부는 아직 결정적인 근거를 듣지 못했습니다.",
    "말씀은 들었으나, 기록으로 뒷받침되지 않는 부분이 많습니다.",
]
CLOSING_REMARK = "이상으로 양측의 변론을 모두 들었습니다. 재판부는 합의를 거쳐 판결을 선고하겠습니다."


def rule_remark(case: Case, trial: Trial, plan: Plan, ev: Evaluation) -> str:
    me, them = plan.me, side_of(plan.them)
    n = trial.next_round
    parts = []
    if plan.objection:
        if plan.ruling == "sustained":
            parts.append(_pick([f"{their(plan.them)} 이의를 인정합니다.", "이의를 인정합니다."], f"{trial.id}s{n}")
                         + ("" if plan.last else f" {josa(me, '은는')} 근거를 들어 말씀해 주십시오."))   # 마지막 라운드는 더 말할 차례가 없다
        else:
            parts.append(_pick(["이의를 기각합니다.", f"{their(plan.them)} 이의는 기각합니다."], f"{trial.id}o{n}")
                         + f" {me}의 주장에는 들어 볼 만한 근거가 있습니다.")
    if plan.pending and plan.pending.target:
        t = plan.pending.target
        if plan.answered:
            parts.append(f"재판부가 물은 {tag(case, t, False)}에 대해서는 답을 들었습니다.")
        elif plan.objection != "evaded":
            parts.append(f"재판부가 물은 {tag(case, t)}에 대한 답은 끝내 듣지 못했군요." if plan.last
                         else f"재판부가 물은 {tag(case, t)}에 대한 답은 아직 듣지 못했습니다.")

    best = plan.attacked or (plan.cited[0] if plan.cited else None)
    if ev.penalty:
        parts.append(penalty_remark(ev.penalty))
    elif best and ev.score >= 70:
        parts.append(f"{josa(me, '이가')} 짚은 {josa(tag(case, best), '은는')} 무게가 있습니다.")
    elif best and ev.score >= 50:
        parts.append(f"{tag(case, best, False)}에 대한 {me}의 해석은 일리가 있으나, 아직 결정적이지는 않습니다.")
    elif not plan.objection:
        weak = [w for w in WEAK_REMARKS if not any(w in s for s in plan.spoken)] or WEAK_REMARKS
        parts.append(_pick(weak, f"{trial.id}w{n}"))
    if plan.decisive:
        parts.append(f"신문으로 드러난 {josa(tag(case, plan.decisive), '은는')} 이 사건의 결정적인 증거입니다."
                     + ("" if plan.last else " 원하신다면 지금 바로 판결을 청하셔도 좋습니다."))
    elif plan.fresh:
        parts.append(f"신문에서 새로 드러난 {josa(tag(case, plan.fresh[0]), '은는')} 재판부도 주목하고 있습니다.")

    if plan.raised and not plan.last:
        parts.append(f"{josa(them, '이가')} 꺼낸 {tag(case, plan.raised, False)} 역시 가볍게 넘길 수 없습니다.")
    if plan.last:
        parts.append(CLOSING_REMARK)
    return " ".join(parts)


_CLOSING = re.compile(r"판결을\s*(선고|내리)|판결\s*선고|판결로\s*넘어|합의를\s*거쳐|변론을\s*모두\s*들었|변론을\s*마치")


def before_closing(remark: str, extra: str) -> str:
    """재판장의 마무리('…판결을 선고하겠습니다') 앞에 한마디를 끼운다 — 마무리 뒤에 다른 말이 붙으면 순서가 어색하다
    (선제 반박 칭찬이 '판결을 선고하겠습니다' 뒤에 나오던 문제). 마무리 문장이 없으면 끝에 붙인다"""
    extra = (extra or "").strip()
    if not extra:
        return remark
    from app.modes.single.judge.guard import split_sentences
    sents = split_sentences(remark)
    at = next((i for i, x in enumerate(sents) if _CLOSING.search(x)), None)
    if at is None:
        return f"{remark} {extra}".strip()
    return " ".join(sents[:at] + [extra] + sents[at:]).strip()


def final_call_text(case: Case, plan: Plan, target: Optional[str]) -> str:
    """다음이 최후 변론(또는 보충 변론) — 질문이 아니라 결론을 종합하라는 당부"""
    what = "마지막 보충 변론입니다" if plan.extra else "이제 최후 변론입니다"
    if target and case.evidence_by_id(target):
        return (f"{plan.me}, {what}. 지금까지의 증거를 모아 결론을 말씀하십시오 — "
                f"특히 {josa(tag(case, target), '을를')} 어떻게 보는지는 빠뜨리지 마십시오.")
    return f"{plan.me}, {what}. 지금까지의 증거와 주장을 모아 결론을 말씀하십시오."


def rule_question(case: Case, trial: Trial, plan: Plan) -> Optional[JudgeQuestion]:
    if plan.last:
        return None
    me, them = plan.me, side_of(plan.them)
    seed = f"{trial.id}q{trial.next_round}"
    if plan.next_final:
        # 최후 변론은 질문에 답하는 자리가 아니다 — 지금까지를 모아 결론을 말하라는 당부 (짚을 쟁점은 하나 남긴다)
        return JudgeQuestion(text=final_call_text(case, plan, plan.raised), target=plan.raised or None)
    if plan.raised:
        e = case.evidence_by_id(plan.raised)
        text = _pick([
            f"{me}, {josa(tag(case, e.id), '은는')} 어떻게 설명하시겠습니까?",
            f"{me}에게 묻겠습니다. {them} 말대로라면 {josa(tag(case, e.id), '은는')} 당신 쪽에 불리합니다. 반박할 근거가 있습니까?",
            f"{me}, 다음 변론에서는 {tag(case, e.id)}에 대한 입장을 분명히 해 주십시오.",
        ], seed)
        return JudgeQuestion(text=text, target=e.id)
    return JudgeQuestion(text=f"{me}, {them} 주장에서 가장 약한 고리가 무엇인지 증거로 짚어 주십시오.")


def _overlap(a: str, b: str) -> float:
    """b 의 글자 2-gram 중 a 에도 있는 비율 — 같은 말 되풀이 판별"""
    grams = lambda t: {t[i:i + 2] for i in range(len(t) - 1)} - {"  "}
    gb = grams(b.replace(" ", ""))
    return len(gb & grams(a.replace(" ", ""))) / len(gb) if gb else 0.0


def opening(case: Case, role: Side, brief: bool = False, spoken: Sequence[str] = ()) -> Opening:
    """개정 직후: 상대측 모두진술 + 재판장의 첫 질문 (LLM 없이 즉시 만든다)
    brief: 개편 재판(내 편 증거만) — 재판장이 개정 대사에서 이미 말한 '이 사건의 쟁점은 …' 을 상대가 되풀이하지 않는다"""
    opp = other_side(role)
    me, them = case.side_label(role), side_of(case.side_label(opp))
    public = [e for e in case.evidence if not e.hidden]
    first = next((e for e in public if e.favors == opp), None) or next((e for e in public if e.favors == "neutral"), None)
    statement = f"재판장님, {them} 모두진술을 하겠습니다." + ("" if brief else f" 이 사건의 쟁점은 {case.charge}입니다.")
    said = claim(case, opp, first.id) if first else ""
    if first and said_before(said, list(spoken)):
        # 증거조사에서 방금 이 증거를 내며 같은 주장을 했다 — 모두진술이 그 말을 그대로 되풀이하지 않는다
        statement += f" 방금 제출한 {josa(tag(case, first.id), '이가')} 이 사건의 핵심입니다."
    elif first:
        statement += f" 먼저 {josa(tag(case, first.id), '을를')} 보십시오. {said}"
    lines = case.opponent_lines.get(opp, [])
    # 증거 대사 · 증거 제출 때 한 말과 같은 말을 되풀이하지 않는 맺음말 (뒤쪽 대사 우선)
    heard = [said, *spoken]
    closing = next((ln for ln in reversed(lines) if all(_overlap(h, ln) < 0.4 for h in heard if h)), None)
    if closing:
        statement += " " + closing
    if first:
        # 질문 카드 · 변론서의 두 줄 칸에 '무엇에 답할지' 가 보이게 — 예전 머리말('OO측 진술 잘 들었습니다.')이 두 줄을 먹어 증거 이름이 잘렸다
        q = JudgeQuestion(text=f"{me}, 첫 변론에서는 {tag(case, first.id)}에 대한 입장부터 밝혀 주십시오.",
                          target=first.id)
    else:
        q = JudgeQuestion(text=f"{me}, 첫 변론을 시작하십시오.")
    return Opening(statement=statement, question=q)


# ----------------------------------------------------------------------------- 증인 신문 중 끼어들기
_LEADING = re.compile(r"(죠|지요|맞습니까|아닙니까|않았습니까|않았나요|잖아요)\s*\??\s*$")   # 답을 정해 두고 확인받는 꼴


_OPEN = re.compile(r"(어떻게|어째서|왜|언제|어디|누가|누구|무엇|뭐|뭘|무슨|몇|얼마|어느|어떤)")


def interjection(question: str) -> Optional[str]:
    """유도신문이면 상대측이 끼어든다 (재판장은 기각하고 증인에게 답변을 명한다 — 흐름만 더하는 연출)"""
    last = _SENT.findall(question.strip())[-1] if question and question.strip() else ""
    if last and _LEADING.search(last.strip()) and not _OPEN.search(last):
        return "이의 있습니다! 유도신문입니다."
    return None
