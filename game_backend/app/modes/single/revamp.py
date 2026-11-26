"""
최후의 변론 개편 — 서버 스위치 (reports/judge_revamp_proposal.html · 2026-11-23 사용자: "개편서대로 전부 추천할 만한 거로")

  JUDGE_SIDE_EVIDENCE    확정 2 — 내 편 + 중립 증거만 손에 넣는다 (상대 증거는 현장 사진 위 자물쇠 → 법정에서 상대가 제출)
  JUDGE_CROSS_CHALLENGE  정할 것 9 — 받은 도전장으로 반대편 역할도 맞선다
    값: off(끔 · 지금 그대로) · operator(기본 — 운영자 미리보기 헤더 X-MG-Preview: 1 을 보낸 운영자 계정만) · on(모두)
  JUDGE_CLOSURE          정할 것 5 — '완벽 해결 시 사건 종결'
    값: block(기본 — 지금 그대로: 종결된 사건은 아무도 못 맡음) · record(이름 기록만 남기고 막지 않음. 종결 기록 데이터는 그대로)

공개 방식(정할 것 7): 운영자가 먼저 시험 → 모두(on · record) → 켜기 전후 1주 비교. 되돌리기는 값을 되돌리는 것뿐 (데이터 그대로)
스위치는 재판을 '시작할 때' 한 번 본다 — 진행 중 재판은 끝까지 그 재판의 규칙 (InvestigationState.only_side)
"""
import os
from typing import Optional

from app.domain.models import Case

LEVELS = ("off", "operator", "on")

# 난이도 재측정(reports/judge_difficulty_remeasure.md) — '편마다 찾을 수 있는 증거 2개 이상' 에 못 미치는 사건 · 편.
# 이 사건 · 편은 스위치가 켜져도 지금 규칙 (현장에서 빈손이 되지 않게). (사건 ID, 역할)
SIDE_EXCEPTIONS = frozenset({
    ("silver-studio-stranger", "prosecution"),   # 은빛사진관의 낯선 손님 · 검사 — 찾을 수 있는 증거 1개 (2026-11-23 재측정)
})
SIDE_MIN_FINDABLE = 2


def level(name: str, default: str = "operator") -> str:
    v = (os.getenv(name) or default).strip().lower()
    return v if v in LEVELS else default


def on(name: str, early: bool) -> bool:
    """이 요청에 켜졌나 — early: 운영자 미리보기(헤더 + 미리 보기 계정) 요청인가 (service._early)"""
    v = level(name)
    return v == "on" or (v == "operator" and early)


def closure_blocks() -> bool:
    return (os.getenv("JUDGE_CLOSURE") or "block").strip().lower() != "record"


def side_for(case: Case, role, early: bool) -> Optional[str]:
    """새 재판의 '내 편 증거만' 규칙 — 켜졌으면 내 편(역할), 아니면 None (지금 규칙)
    현장 조사가 없는 사건 · 예외 목록의 사건 · 편 · 찾을 수 있는 증거가 모자란 편은 지금 규칙"""
    if not case.investigation or not on("JUDGE_SIDE_EVIDENCE", early):
        return None
    side = str(getattr(role, "value", role) or "")
    if side not in ("prosecution", "defense") or (case.id, side) in SIDE_EXCEPTIONS:
        return None
    if findable_evidence(case, side) < SIDE_MIN_FINDABLE:
        return None
    return side


def findable_evidence(case: Case, side: str) -> int:
    """그 편이 현장에서 손에 넣을 수 있는 증거 수 — 내 편 · 중립 (심어 둔 가짜는 빼고 센다)"""
    inv = case.investigation
    if not inv:
        return 0
    planted = {c.evidence_id for _, c in inv.clues() if c.planted and c.evidence_id}
    n = 0
    for eid in inv.evidence_ids():
        e = case.evidence_by_id(eid)
        if e and eid not in planted and e.favors in (side, "neutral"):
            n += 1
    return n
