"""
싱글플레이 지표 — 이름은 운영 대시보드와 같게 유지 (mg_trials_started_total …)
  공용 지표(HTTP · LLM · 방문자 · 비용)는 app/core/metrics.py
멀티플레이는 자기 지표를 modes/multi/metrics.py 에 (이름 접두사 mg_multi_…)
"""
from typing import Iterable, Optional

from prometheus_client import Counter

from app.core.metrics import init_llm_labels

TRIALS_STARTED = Counter("mg_trials_started_total", "재판 시작", ["case", "role"])
VERDICTS = Counter("mg_verdicts_total", "판결", ["case", "won", "grade"])
ARGUMENTS = Counter("mg_arguments_total", "변론 제출")
INTERROGATIONS = Counter("mg_interrogations_total", "증인 신문", ["source"])
# 법정 공방 행동 — 증언 추궁 · 증거 제시 · 대질 · 이의 · 이의 반박의 결과 (게임 설계 지표: 어떤 행동이 쓰이고 맞는가)
COURT_ACTIONS = Counter("mg_court_actions_total", "법정 공방 행동", ["action", "outcome"])
COURT_ACTION_LABELS = {"press": ("first", "repeat"), "present": ("broken", "miss", "already"),
                       "confront": ("conflict", "miss", "already"), "counter": ("sustained", "overruled"),
                       "reply": ("success", "fail")}
# 같은 사건 도전장 — created(보냄) · opened(링크 열림, 봇 제외) · accepted(도전장으로 재판 시작) · completed(그 재판 판결)
CHALLENGES = Counter("mg_challenges_total", "도전장", ["event"])
CHALLENGE_EVENTS = ("created", "opened", "accepted", "completed")

# 싱글플레이 판사의 LLM 호출 용도 (judge.set_llm_kind 와 같은 값)
LLM_KINDS = ("evaluate", "rebuttal", "ruling", "witness", "verdict", "other")
ROLES = ("prosecution", "defense")
GRADES = ("S", "A", "B", "C", "D")
_cases_seen: set = set()


def init_labels(provider: Optional[str], model: Optional[str]) -> None:
    """알 수 있는 라벨 조합을 0 으로 미리 — Prometheus increase() 가 첫 증가를 놓치지 않게"""
    for source in ("llm", "rule"):
        INTERROGATIONS.labels(source)
    init_quality_labels()
    init_revamp_labels()
    for event in CHALLENGE_EVENTS:
        CHALLENGES.labels(event)
    for action, outcomes in COURT_ACTION_LABELS.items():
        for outcome in outcomes:
            COURT_ACTIONS.labels(action, outcome)
    init_llm_labels(provider, model, LLM_KINDS)


def init_cases(case_ids: Iterable[Optional[str]]) -> None:
    """사건 목록을 줄 때마다 — 새로 공개된 사건도 첫 재판 전에 0 으로 (이미 본 사건은 건너뜀)"""
    for cid in case_ids:
        if not cid or cid in _cases_seen:
            continue
        _cases_seen.add(cid)
        for role in ROLES:
            TRIALS_STARTED.labels(cid, role)
        for won in ("true", "false"):
            for grade in GRADES:
                VERDICTS.labels(cid, won, grade)

# 선제 반박 — 화면에 '상대측이 노리는 증거' 를 예고한 변론에서 먼저 짚었나 (preempted) · 못 짚었나 (missed). +PREEMPT_EDGE 조정 근거
PREEMPT = Counter("mg_preempt_total", "다음 수 예고가 있던 변론의 선제 반박", ["outcome"])
# 실무 재판 — AI 가 쓴 글(평가 · 반론 · 정리 · 판결문)의 법조문 인용. known=false 는 확인 목록 밖 (사람이 볼 것 — judging/statutes.py)
LEGAL_REFS = Counter("mg_legal_refs_total", "실무 재판 법조문 인용", ["kind", "known"])
LEGAL_TEXTS = Counter("mg_legal_texts_total", "실무 재판에서 점검한 AI 글 (법조문이 없어도)", ["kind"])
# 법정 대사 검사기 (judge/guard.py) — 대사(line: rebuttal · ruling · question · verdict)에서 걸린 유형(kind) · 출처(source: llm · rule)
#   GUARD_LINES 는 검사한 대사 수 — 비율 = 걸린 대사 / 검사한 대사 (프롬프트를 고친 전후 비교 · 운영 감시)
GUARD_LINES = Counter("mg_dialogue_guard_lines_total", "검사한 법정 대사", ["line", "source"])
GUARD_ISSUES = Counter("mg_dialogue_guard_issues_total", "검사기에 걸린 법정 대사 문제", ["line", "kind", "source"])
GUARD_LINE_KINDS = ("rebuttal", "ruling", "question", "verdict", "witness", "comment")


def init_quality_labels() -> None:
    from app.modes.single.judge.guard import KINDS
    for o in ("preempted", "missed"):
        PREEMPT.labels(o)
    for k in ("evaluation", "rebuttal", "ruling", "verdict"):
        LEGAL_TEXTS.labels(k)
        for known in ("true", "false"):
            LEGAL_REFS.labels(k, known)
    for line in GUARD_LINE_KINDS:
        for source in ("llm", "rule"):
            GUARD_LINES.labels(line, source)
            for kind in KINDS:
                GUARD_ISSUES.labels(line, kind, source)


def guard_seen(line: str, source: str, kinds: Iterable[str]) -> None:
    """검사한 대사 한 줄 — 걸린 유형마다 1 (같은 유형이 여러 문장이어도 대사당 1)"""
    GUARD_LINES.labels(line, source).inc()
    for kind in set(kinds):
        GUARD_ISSUES.labels(line, kind, source).inc()


# 최후의 변론 개편 (revamp.py) — 내 편 증거만 · 편별 판결 도달. rule: side(내 편 증거만) · old(지금 규칙) — 켜기 전후 · 규칙끼리 비교
SIDE_LOCKS = Counter("mg_side_locks_total", "현장 자물쇠 누름 (내 편 증거만)", ["press"])
COURT_SIDE = Counter("mg_court_side_evidence_total", "출두 때 채택된 내 편 증거 수", ["rule", "count"])
VERDICT_REACHED = Counter("mg_verdict_reached_total", "판결 도달 (편 · 규칙 · 결과)", ["role", "rule", "result"])
COURT_SIDE_MAX = 5          # 5 = '5개 이상'


def court_side(rule: str, n: int) -> None:
    COURT_SIDE.labels(rule, str(min(max(0, n), COURT_SIDE_MAX))).inc()


def init_revamp_labels() -> None:
    for p in ("first", "again"):
        SIDE_LOCKS.labels(p)
    for rule in ("side", "old"):
        for n in range(COURT_SIDE_MAX + 1):
            COURT_SIDE.labels(rule, str(n))
        for role in ROLES:
            for result in ("win", "partial", "loss"):
                VERDICT_REACHED.labels(role, rule, result)
