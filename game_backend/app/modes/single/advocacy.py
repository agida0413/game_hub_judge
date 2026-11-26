"""
법정 공방의 코드 규칙 (LLM 없음 — 판정이 흔들리지 않고 비용도 0)

  증인 신빙성   credibility_after   비밀을 털어놓으면 −40. 그 밖에는 AI 가 매긴 '이 질문이 얼마나 몰아붙였나'(0~3)만큼
                                    −0 · −6 · −15 · −25 (증거 없이도 진술의 허점을 찌르면 흔들린다), 찔리는 증거는 최소 −25.
                                    평범한 질문에는 조금 평정을 되찾는다 (+4). 0 이 되면 자백 — 남은 비밀 증거를 모두 내놓는다
  이의 있음!    judge_counter       상대측 반론이 기댄 증거(raised · attacked)에 내 쪽에 유리한 다른 증거로 맞서면 인용(+),
                                    근거가 없으면 기각(−). 라운드당 한 번, 판결 심증에 더해진다
  판정 해설     build_review        판결 뒤 '복기' — 라운드별 점수의 이유 · 놓친 증거 · 숨은 모순. 점수를 더 얻을 수 없는 재판에만
  명변론 전당   HALL_MIN_SCORE      이 점수 이상 · 벌점 없는 변론만 올릴 수 있다
"""
from typing import List, Optional, Tuple

from app.domain.models import Case, Evidence
from app.modes.single.judge.dialogue import josa
from app.modes.single.models import Counter, Trial, TrialStatus

CRED_START = 100
CRED_SECRET = 40        # 비밀 하나를 털어놓을 때
CRED_PRESSED = 25       # 찔리는 증거를 들이밀었는데 아직 버틸 때
PRESSURE_DROP = (0, 6, 15, 25)   # AI 가 매긴 압박 0~3 → 깎이는 신빙성
CRED_RECOVER = 4        # 평범한 질문 — 증인이 평정을 조금 되찾는다
COUNTER_SUSTAINED = 4   # 이의 인용 — 판결 심증 (변론 평균과 같은 0~100 척도)
COUNTER_DECISIVE = 6    # 신문으로 확보한 숨은 증거로 맞선 인용
COUNTER_OVERRULED = -2  # 기각 — 근거 없는 이의는 손해
HALL_MIN_SCORE = 70


def side_str(side) -> str:
    return str(getattr(side, "value", side))


# ------------------------------------------------------------------ 증인 신빙성
def credibility_after(witness, trial: Trial, presented: Optional[Evidence], revealed: List[str],
                      pressure: int = 0) -> Tuple[int, int, bool, List[str]]:
    """(새 신빙성, 이번에 깎인 값 — 음수면 되찾음, 자백했는가, 자백으로 내놓는 증거 ID)"""
    before = trial.credibility.get(witness.id, CRED_START)
    if before <= 0:
        return 0, 0, False, []
    pressure = max(0, min(3, int(pressure or 0)))
    if revealed:
        shaken = CRED_SECRET * len(revealed)
    else:
        shaken = PRESSURE_DROP[pressure]
        if presented:
            pressed = any(presented.id in (s.present or []) for s in witness.secrets) or presented.id in (witness.reactions or {})
            if pressed:
                shaken = max(shaken, CRED_PRESSED)
        if shaken == 0:
            shaken = -min(CRED_RECOVER, CRED_START - before)      # 평정을 되찾음 (100 을 넘지 않게)
    cred = max(0, min(CRED_START, before - shaken))
    if cred > 0:
        return cred, shaken, False, []
    rest = [s.unlocks for s in witness.secrets
            if s.unlocks and s.unlocks not in trial.unlocked_evidence and s.unlocks not in revealed]
    return 0, shaken, bool(rest) or bool(witness.secrets), rest


# ------------------------------------------------------------------ 이의 있음!
OBJECTION_GROUNDS = ("contradiction", "speculation", "misuse")
COUNTER_SPECULATION = 3   # 근거 없는 추측 — 상대가 증거 없이 주장
COUNTER_MISUSE = 5        # 증거 왜곡 — 상대가 내게 유리한 증거 · 배제된 증거에 기댐
COUNTER_ABUSE = -1        # 이의 남발 — 기각이 두 번 이어지면 추가 감점
JURY_SWAY_SUSTAINED = 6   # 인정되면 배심원이 내 쪽으로
JURY_SWAY_OVERRULED = -3


def judge_counter(case: Case, trial: Trial, evidence: Optional[Evidence], them: str, ground: str = "contradiction") -> Counter:
    """이의 판정 — 사유(ground)별 규칙. 증거와 모순(내 쪽 증거로 반박) · 근거 없는 추측(상대가 증거 없이 주장) ·
    증거 왜곡(상대가 내게 유리한 증거 · 위법수집으로 배제된 증거에 기댐)"""
    rnd = trial.rounds[-1]
    target_id = rnd.raised or rnd.attacked
    target = case.evidence_by_id(target_id) if target_id else None
    mine = side_str(trial.role)
    eid = evidence.id if evidence else ""

    def out(sustained: bool, bonus: int, remark: str) -> Counter:
        if not sustained:
            prev = next((r.counter for r in reversed(trial.rounds[:-1]) if r.counter), None)
            if prev and not prev.sustained:      # 기각이 두 번 이어짐 — 남발
                bonus += COUNTER_ABUSE
                remark += " 그리고 근거 없는 이의가 거듭되고 있습니다. 재판부는 이를 좋게 보지 않습니다."
        return Counter(evidence_id=eid, ground=ground, sustained=sustained, bonus=bonus, remark=remark)

    if ground == "speculation":
        if not target:
            return out(True, COUNTER_SPECULATION, f"이의를 인정합니다. {them}의 방금 주장은 기록상 어떤 증거에도 기대지 않은 추측입니다. "
                                                   f"재판부는 그 부분을 판단에서 배제하겠습니다.")
        return out(False, COUNTER_OVERRULED, f"기각합니다. {josa(them, '은는')} [{target.id}] 「{target.name}」에 근거해 주장했습니다. 추측이라 볼 수 없습니다.")
    if ground == "misuse":
        admission = (trial.investigation.admission if trial.investigation else []) or []
        excluded = {a.evidence_id for a in admission if a.status in ("excluded", "planted")}
        if target and target.id in excluded:
            return out(True, COUNTER_MISUSE, f"이의를 인정합니다. [{target.id}] {josa(f'「{target.name}」', '은는')} 증거로 채택되지 않은 자료입니다. "
                                              f"{josa(them, '은는')} 그것에 기댈 수 없습니다.")
        if target and target.favors == mine:
            return out(True, COUNTER_MISUSE, f"이의를 인정합니다. [{target.id}] {josa(f'「{target.name}」', '은는')} 오히려 상대측에 유리한 내용입니다. "
                                              f"{josa(them, '은는')} 그 증거를 왜곡해 인용했습니다.")
        if target:
            return out(False, COUNTER_OVERRULED, f"기각합니다. {them}의 증거 인용에는 왜곡이 보이지 않습니다.")
        return out(False, COUNTER_OVERRULED, f"기각합니다. {josa(them, '은는')} 방금 증거를 인용하지 않았습니다.")
    # 증거와 모순 (기본)
    if not evidence:
        return out(False, COUNTER_OVERRULED, "기각합니다. 반박할 증거를 제시하십시오.")
    name = f"[{evidence.id}] 「{evidence.name}」"
    if not target:
        return out(False, COUNTER_OVERRULED, f"기각합니다. {josa(them, '은는')} 방금 특정 증거에 기대어 주장하지 않았습니다. "
                                             f"증거 없는 주장이라면 '근거 없는 추측' 으로 이의하십시오.")
    if evidence.id == target.id:
        return out(False, COUNTER_OVERRULED, f"기각합니다. {josa(name, '은는')} {josa(them, '이가')} 방금 든 바로 그 증거입니다. 같은 증거로는 반박이 되지 않습니다.")
    if evidence.favors != mine:
        return out(False, COUNTER_OVERRULED, f"기각합니다. {name}만으로는 [{target.id}] 「{target.name}」에 근거한 {them}의 주장을 뒤집을 수 없습니다.")
    decisive = evidence.hidden or evidence.id in trial.unlocked_evidence
    return out(True, COUNTER_DECISIVE if decisive else COUNTER_SUSTAINED,
               f"이의를 인정합니다. {name}에 비추어 보면 [{target.id}] 「{target.name}」에 기댄 {them}의 주장은 "
               f"그대로 받아들이기 어렵습니다. 재판부는 이 점을 기록해 두겠습니다.")


def sway_jury(trial: Trial, counter: Counter) -> None:
    """이의 판정에 따라 배심원 기울기 — 인정되면 내 쪽으로, 기각되면 조금 멀어진다 (−100 유죄 ~ +100 무죄)"""
    if not trial.jury:
        return
    toward = 1 if side_str(trial.role) == "defense" else -1
    step = (JURY_SWAY_SUSTAINED if counter.sustained else JURY_SWAY_OVERRULED) * toward
    for k, v in trial.jury.items():
        trial.jury[k] = max(-100, min(100, v + step))


def counter_edge(trial: Trial) -> int:
    """플레이어의 이의(인용 + · 기각 −) + 상대측 이의에 대한 반박(뒤집음 + · 실패 −)"""
    return sum(r.counter.bonus for r in trial.rounds if r.counter) + sum(r.reply.bonus for r in trial.rounds if r.reply)


# ------------------------------------------------------------------ 판정 해설 (복기)
def review_allowed(trial: Trial) -> bool:
    """점수를 더 얻을 수 없는 재판에만 — 패소한 랭크 재판은 다시 도전해 점수를 얻을 수 있으므로 정답을 보여 주지 않는다"""
    if trial.status != TrialStatus.FINISHED or not trial.verdict:
        return False
    if trial.ranked is None or trial.ranked is False:      # 게스트 · 이미 이긴 역할 · 진실을 본 사건
        return True
    return trial.verdict.result in ("win", "partial")    # 이겼으면 이 역할은 더 이상 점수 없음


def build_review(case: Case, full: Case, trial: Trial) -> dict:
    mine = side_str(trial.role)
    cited = {eid for r in trial.rounds for eid in r.evaluation.cited_evidence}
    available = {e.id for e in case.available_evidence(trial.unlocked_evidence)}
    rounds = []
    for r in trial.rounds:
        ev = r.evaluation
        rounds.append({"number": r.number, "score": ev.score, "logic": ev.logic, "evidence": ev.evidence,
                       "persuasion": ev.persuasion, "answered": ev.answered, "cited": ev.cited_evidence,
                       "penalty": ev.penalty, "decisive": ev.decisive, "objection": r.objection, "ruling": r.ruling,
                       "counter": r.counter.dump() if r.counter else None, "comment": ev.comment})
    unused = [{"id": e.id, "name": e.name} for e in full.evidence
              if e.id in available and e.favors == mine and e.id not in cited]
    holder = {}
    for w in full.witnesses:
        person = full.character(w.character_id) if hasattr(full, "character") else None
        for s in w.secrets:
            if s.unlocks:
                holder[s.unlocks] = getattr(person, "name", None) or w.id
    hidden_missed = [{"id": e.id, "name": e.name, "witness": holder.get(e.id)} for e in full.evidence
                     if e.hidden and e.favors == mine and e.id not in trial.unlocked_evidence]
    contra = full.contradiction or {}
    from app.modes.single.judge.scoring import _detected_contradiction
    found = _detected_contradiction(full, trial) if contra else False
    tips = []
    unanswered = sum(1 for r in trial.rounds if r.evaluation.answered is False)
    if unanswered:
        tips.append(f"재판장의 질문에 답하지 않은 변론이 {unanswered}번 있었습니다 — 질문에 먼저 정면으로 답하면 점수가 크게 오릅니다.")
    if unused:
        tips.append(f"내게 유리한 증거 {len(unused)}개를 한 번도 인용하지 않았습니다: " + ", ".join(f"「{u['name']}」" for u in unused[:4]))
    if hidden_missed:
        tips.append(f"증인 신문으로 얻을 수 있었던 내게 유리한 숨은 증거 {len(hidden_missed)}개를 놓쳤습니다.")
    if contra and not found:
        tips.append("사건에 숨은 결정적 모순을 짚지 못했습니다 — 아래 '숨은 모순' 을 확인하세요.")
    penalties = [r.number for r in trial.rounds if r.evaluation.penalty]
    if penalties:
        tips.append(f"제{', '.join(map(str, penalties))}회 변론은 벌점을 받았습니다 — 재판부를 압박하거나 지시하는 말은 0점입니다.")
    counters = [r.counter for r in trial.rounds if r.counter]
    if not counters:
        tips.append("상대측 반론 도중 '이의 있음!' 을 한 번도 쓰지 않았습니다 — 반론이 기댄 증거에 내 쪽 증거로 맞서면 심증이 오릅니다.")
    return {"rounds": rounds, "unusedEvidence": unused, "hiddenMissed": hidden_missed,
            "contradiction": {"exists": bool(contra), "found": found, "keywords": contra.get("keywords", []) if contra else [],
                              "summary": contra.get("summary") or contra.get("description")} if contra else None,
            "tips": tips}
