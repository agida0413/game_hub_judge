"""
점수·승패 계산 (항상 코드가 담당 — LLM 은 결과를 바꿀 수 없음)

  라운드 점수     = (논리 + 증거 + 설득) / 3   · 평균은 max_rounds 기준 (남긴 라운드는 0점)
  상대측 실력     = 역할별 난이도(없으면 사건 난이도)별 고정값 (쉬움 55 · 보통 63 · 어려움 70)
  승소            = 플레이어 평균 점수 >= 상대측 실력
  결정적 증거     = 신문으로 확보한 자기 쪽 숨은 증거를 짚은 변론 → 바로 판결을 청해도 남은 라운드를 그 점수로 채움 (+150)
  최종 점수       = 평균×10 + 승소 보너스 500 + 인용한 증거 종류×30 + 확보한 숨은 증거×80 + 결정적 증거 150
                    + 난이도 보너스 − 힌트×60
  등급            = 평균 기준 S(90) A(80) B(70) C(60) D — 단 승소하면 최소 C (이기고 D 는 어색하다)
대격변 (조사 · 배심 · 딜레마가 있는 사건만 — 없는 사건은 위 식 그대로)
  재판부 심증     = 변론 평균 + 배심 평결(찬성 − 반대) × JURY_SWING + 딜레마 선택의 edge → 이것으로 승패
  조사 성과       = 찾은 단서 × 15 + 법정에 채택된 조사 증거 × 40 + 사건의 이면 발견 60 − 조수 힌트 × 10
  배심 설득       = 내 편 배심원 × 40 (+ 만장일치 120) · 위법 수집으로 배제된 증거 × −40
"""
import os
import re
from typing import Iterable, List, Optional

from app.domain.models import Case
from app.modes.single.judge import jury
from app.modes.single.models import Evaluation, Trial, Verdict

OPPONENT_POWER = {1: 55, 2: 63, 3: 70, 4: 80, 5: 86}   # 상대측 실력 — 5 지옥
WIN_BONUS = 500
EVIDENCE_BONUS = 30
INVESTIGATION_BONUS = 80
DECISIVE_VERDICT_BONUS = 150   # 결정적 증거로 사건을 뒤집음
CONTRADICTION_BONUS = 250      # 숨겨진 데이터 모순을 발견해 변론에 짚어냄
CONTRADICTION_EDGE = 8         # 모순을 짚으면 재판부 심증도 그만큼 기운다 (점수를 보여 주지 않는 지금 형식에서 실제로 판결을 바꾸는 값)
DIFFICULTY_BONUS = {1: 0, 2: 100, 3: 200, 4: 400, 5: 700}
GRADES = ((90, "S"), (80, "A"), (70, "B"), (60, "C"))
JURY_SWING = 1             # 배심원 한 표 차이가 심증에 더하는 값 (5:0 이면 ±5)
JURY_VOTE_BONUS = 40
JURY_UNANIMOUS_BONUS = 120
CLUE_BONUS = 15
INQUIRY_EVIDENCE_BONUS = 40
MORAL_BONUS = 60
EXCLUDED_PENALTY = 40
HINT_COST = 10             # 현장 조사에서 조수 힌트 한 번 (hints.py) — 단서 하나(+15)보다 작게: 듣고 찾으면 그래도 이득
# 완벽한 해결 (사건 종결) — 흔치 않지만 잘하면 닿는 정도: 모든 라운드 85 이상 · 평균 90 이상 · 승소 · 감점 없음 · 질문 회피 없음 · 모순 짚기
PERFECT_SCORE = int(os.getenv("GAME_PERFECT_SCORE", "85"))     # 라운드 최저
PERFECT_AVERAGE = int(os.getenv("GAME_PERFECT_AVERAGE", "90"))  # 라운드 평균
PARTIAL_BAND = 10          # 상대측 실력에 이만큼 못 미쳐도 '절반의 결과'(감경)
PLANTED_PENALTY = 100      # 심어 둔 가짜를 그대로 법정에 냄
EXPOSED_BONUS = 80         # 심어 둔 가짜를 감식으로 간파함


def clamp(value, lo: int = 0, hi: int = 100) -> int:
    try:
        return max(lo, min(hi, int(round(float(value)))))
    except (TypeError, ValueError):
        return lo


# 인용 감지는 모드와 무관한 공용 도구 (app.judging.citations) — 예전 import 경로를 위해 다시 내보낸다
from app.judging.citations import detect_citations  # noqa: E402,F401


def grade_of(avg: int) -> str:
    for threshold, grade in GRADES:
        if avg >= threshold:
            return grade
    return "D"


def _detected_contradiction(case: Case, trial: Trial) -> bool:
    """플레이어가 변론 중 숨겨진 모순의 핵심 수치를 2개 이상 언급했는지 감지"""
    if not case.contradiction:
        return False
    keywords = case.contradiction.get("keywords", [])
    if len(keywords) < 2:
        return False
    all_arguments = " ".join(r.argument for r in trial.rounds if r.argument)
    # '04:21' · '4시 21분' · '11월 12일' · '11.12' 처럼 표기가 달라도 같은 날짜 · 시각이면 짚은 것으로
    from app.judging.record import fact_tokens
    said = set(fact_tokens(all_arguments))
    squeezed = all_arguments.replace(" ", "")

    def hit(kw: str) -> bool:
        toks = set(fact_tokens(kw))
        return kw in all_arguments or kw.replace(" ", "") in squeezed or bool(toks and toks <= said)
    return sum(1 for kw in keywords if hit(kw)) >= 2


def role_difficulty(case: Case, role) -> int:
    """이 역할로 맡았을 때의 난이도 — 사건의 역할별 난이도(검사측 · 변호인측), 0(미설정)이면 사건 난이도.
    (예전엔 사건 배치가 일부러 비대칭으로 준 값을 쓰지 않고 사건 난이도 하나로 문턱을 정했다 — 검사 판결 도달 15% vs 변호 35%)"""
    side = str(getattr(role, "value", role) or "")
    own = (case.prosecution_difficulty if side == "prosecution"
           else case.defense_difficulty if side == "defense" else 0)
    d = own if own in OPPONENT_POWER else case.difficulty
    return d if d in OPPONENT_POWER else 3


def opponent_power(case: Case, trial: Trial) -> int:
    """상대측 실력(판결 문턱) — 역할별 난이도 + 재판 모드 (입문 −5 · 실무 +5)"""
    from app.modes.single.easy import power_shift
    return OPPONENT_POWER[role_difficulty(case, trial.role)] + power_shift(trial)


def rounds_needed(trial: Trial) -> int:
    """평균을 낼 라운드 수 — 접전으로 받은 보충 변론(덤)을 쓰지 않고 판결을 청하면 원래 라운드 수로
    (예전엔 안 쓴 보충 변론이 0점으로 들어가 평균이 3/4 로 떨어졌다 — 접전이던 재판이 거의 늘 패소)"""
    needed = trial.max_rounds or 0
    if trial.extra_round and len(trial.rounds) < needed:
        needed -= 1
    return needed


def _edge_parts(case: Case, trial: Trial):
    """(요소별 값, 배심 평결, 내 편 표 수, 고른 딜레마 선택지, 숨은 모순을 짚었나)"""
    from app.modes.single.advocacy import counter_edge
    from app.modes.single.court import PREEMPT_EDGE, testimony_edge
    votes = jury.votes(case, trial) if case.jury else {}
    mine = "guilty" if trial.role == "prosecution" else "not_guilty"
    pro = sum(1 for v in votes.values() if v == mine)
    choice = case.dilemma.choice(trial.role, trial.dilemma) if case.dilemma and trial.dilemma else None
    found = _detected_contradiction(case, trial)
    parts = {
        "jury": (pro - (len(votes) - pro)) * JURY_SWING if votes else 0,
        "dilemma": choice.edge if choice else 0,
        "objection": counter_edge(trial),           # 상대측 반론에 건 '이의 있음!' (인용 + · 기각 −) · 이의 반박
        "testimony": testimony_edge(case, trial),   # 증언 공방 — 거짓 붕괴 · 헛짚음 · 대질 · 반전 · 재판부 요청
        "contradiction": CONTRADICTION_EDGE if found else 0,
        "preempt": PREEMPT_EDGE * sum(1 for r in trial.rounds if r.preempted),   # 상대측이 노리던 증거를 먼저 짚음
    }
    return parts, votes, pro, choice, found


def edges(case: Case, trial: Trial) -> dict:
    """변론 평균 밖에서 재판부 심증을 움직이는 요소 — 판결(compute_verdict) · 진행 중 저울(standing) 이 같은 값을 쓴다
    (예전엔 화면 저울이 변론 평균만 봐서, 거짓을 깨도 · 이의가 인정돼도 움직이지 않았다)"""
    return _edge_parts(case, trial)[0]


def compute_verdict(case: Case, trial: Trial) -> Verdict:
    evaluations: List[Evaluation] = [r.evaluation for r in trial.rounds]
    # 변론하지 않고 남긴 라운드는 0점으로 친다 (1라운드만 잘하고 판결을 요청하는 꼼수 방지)
    # 단 결정적 증거를 짚은 뒤의 조기 판결은 정당한 결론 → 남긴 라운드는 결정적 변론의 점수로 채운다
    decisive = [e for e in evaluations if e.decisive and not e.penalty]
    scores = [e.score for e in evaluations]
    needed = rounds_needed(trial)
    if decisive and needed and len(scores) < needed:
        scores += [max(e.score for e in decisive)] * (needed - len(scores))
    played = max(len(scores), needed)
    avg = round(sum(scores) / played) if played else 0
    power = opponent_power(case, trial)
    # 배심 평결 (권고적) · 딜레마 선택 · 이의 · 증언 공방 · 숨은 모순 → 재판부 심증 (진행 중 저울도 같은 값 — edges)
    from app.modes.single.court import BROKEN_SCORE, TWIST_SCORE
    parts, votes, pro, choice, found_contradiction = _edge_parts(case, trial)
    swing, edge, counters = parts["jury"], parts["dilemma"], parts["objection"]
    margin = avg - power + sum(parts.values())
    won = margin >= 0
    # 검사(원고측)가 이기면 유죄(책임 인정), 변호인(피고측)이 이기면 무죄
    guilty = won if trial.role == "prosecution" else not won
    tiered = bool(case.cinematic) or not case.acquittable or "reduced" in case.sentences
    result = "win" if won else "loss"
    outcome = "guilty" if guilty else "not_guilty"
    if tiered:
        # 3단계: 완승 · 절반 (감경) · 패소 — 무죄가 어려운 사건이면 변호의 '완승'은 감경
        result = "win" if won else "partial" if margin >= -PARTIAL_BAND else "loss"
        if trial.role == "defense":
            outcome = {"win": "not_guilty" if case.acquittable else "reduced", "partial": "reduced", "loss": "guilty"}[result]
        else:
            outcome = {"win": "guilty", "partial": "reduced", "loss": "not_guilty" if case.acquittable else "reduced"}[result]
    cited = {eid for e in evaluations for eid in e.cited_evidence}
    breakdown = {
        "argument": avg * 10,
        "win": WIN_BONUS if won else 0,
        "evidence": len(cited) * EVIDENCE_BONUS,
        "investigation": len(trial.unlocked_evidence) * INVESTIGATION_BONUS,
        "decisive": DECISIVE_VERDICT_BONUS if decisive else 0,
        "contradiction": CONTRADICTION_BONUS if found_contradiction else 0,
        "objection": counters * 20,
        "testimony": len(trial.broken) * BROKEN_SCORE,
        "twist": TWIST_SCORE if trial.twist_found else 0,
        "difficulty": DIFFICULTY_BONUS.get(role_difficulty(case, trial.role), 200),
    }
    st = trial.investigation
    if st:
        inquiry_ids = set(case.investigation_evidence()) if case.investigation else set()
        admitted = {a.evidence_id for a in st.admission if a.status in ("admitted", "cured")}
        clue_part = len(st.clues) * CLUE_BONUS
        evidence_part = len(admitted & inquiry_ids) * INQUIRY_EVIDENCE_BONUS
        if st.only_side and case.investigation:
            # 내 편 증거만 — 찾을 수 있는 수가 줄어든 만큼 '찾을 수 있는 수 대비'로 (다 찾으면 지금 규칙에서 다 찾은 것과 같은 점수)
            clue_part, evidence_part = side_scaled(case, st, clue_part, evidence_part)
        breakdown["inquiry"] = (clue_part + evidence_part
                                + (MORAL_BONUS if st.moral else 0) + len(st.exposed) * EXPOSED_BONUS
                                - st.hints_used * HINT_COST)
        breakdown["excluded"] = -(sum(1 for a in st.admission if a.status == "excluded") * EXCLUDED_PENALTY
                                  + sum(1 for a in st.admission if a.status == "planted") * PLANTED_PENALTY)
    if votes:
        breakdown["jury"] = pro * JURY_VOTE_BONUS + (JURY_UNANIMOUS_BONUS if pro == len(votes) else 0)
    key = {"guilty": "guilty", "not_guilty": "notGuilty", "reduced": "reduced"}[outcome]
    base_sentence = case.sentences.get(key) or case.sentences["guilty" if outcome != "not_guilty" else "notGuilty"]
    return Verdict(
        outcome=outcome,
        result=result,
        player_won=won,
        player_average=avg,
        opponent_power=power,
        final_score=max(0, sum(breakdown.values())),
        grade=min(grade_of(avg), "C", key="SABCD".index) if won else grade_of(avg),
        sentence=(choice.sentences.get(key) if choice else None) or base_sentence,
        breakdown=breakdown,
        jury_votes=votes,
        jury_swing=swing,
        edge=edge,
        perfect=is_perfect(case, trial, won, scores, found_contradiction),
    )


def side_scaled(case: Case, st, clue_part: int, evidence_part: int):
    """조사 점수(단서 · 채택된 조사 증거)를 '찾을 수 있는 수 대비'로 — 승패(심증)에는 영향 없음, 최종 점수만"""
    from app.modes.single.investigation import side_blocked
    clues = [c for _, c in case.investigation.clues()]
    open_clues = [c for c in clues if not side_blocked(case, st, c)]
    planted = {c.evidence_id for c in clues if c.planted and c.evidence_id}
    all_ev = {c.evidence_id for c in clues if c.evidence_id and c.evidence_id not in planted}
    open_ev = {c.evidence_id for c in open_clues if c.evidence_id and c.evidence_id not in planted}
    if open_clues:
        clue_part = round(clue_part * len(clues) / len(open_clues))
    if open_ev:
        evidence_part = round(evidence_part * len(all_ev) / len(open_ev))
    return clue_part, evidence_part


def margin_of(case: Case, trial: Trial) -> int:
    """지금 판결하면 재판부 심증이 상대측 실력보다 얼마나 앞서는가 (+ 플레이어 우세) — 보충 변론 판단용"""
    v = compute_verdict(case, trial)
    return v.player_average - v.opponent_power + sum(edges(case, trial).values())


def is_perfect(case: Case, trial: Trial, won: bool, scores: List[int], found_contradiction: bool) -> bool:
    """완벽한 해결 — 이기고, 모든 라운드를 변론했고(조기 판결은 결정적 증거로 채운 점수까지), 모든 라운드 PERFECT_SCORE 이상 ·
    평균 PERFECT_AVERAGE 이상, 감점(날조 · 모독 · 매수 · 배제 증거 인용) 없음, 재판장 질문을 피한 라운드 없음,
    숨은 모순이 있는 사건이면 그 모순까지 짚었을 때"""
    if not won or not scores or len(scores) < rounds_needed(trial):
        return False
    if any(r.evaluation.penalty or r.evaluation.answered is False for r in trial.rounds):
        return False
    if case.contradiction and not found_contradiction:
        return False
    return min(scores) >= PERFECT_SCORE and sum(scores) / len(scores) >= PERFECT_AVERAGE
