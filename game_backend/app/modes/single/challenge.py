"""
같은 사건 '도전장' — 판결 뒤 "내가 「사건」을 92점 · 7분 32초에 풀었다. 너도 해 봐"

  만들기   POST /trials/{id}/challenge     판결 난 내 재판 → 토큰 (같은 재판은 같은 토큰)
  보기     GET  /challenges/{token}        도전장 요약 (닉네임 · 사건 · 역할 · 점수 · 시간 · 등급 · 결과) — 링크를 가진 사람만
  받기     POST /trials {challenge}        같은 사건 · 같은 역할일 때만 도전장으로 기록 (자기 도전장은 기록 안 함)
  비교     판결 뒤 view["challenge"] = {them, me} — 도전장으로 시작한 재판의 주인에게만

담는 것: 닉네임 · 점수(변론 평균) · 활동 시간 · 등급 · 결과 · 판세 요약(장면 종류만 — 증인 이름 · 증거 · 진실은 없음).
보내는 사람의 계정 ID 는 저장만 하고 밖으로 내보내지 않는다 (자기 도전장 거르기 · 지표용).
"""
import re
import secrets
from datetime import datetime, timezone
from typing import Optional

from app.domain.models import Case
from app.modes.single import standing
from app.modes.single.models import Trial, TrialStatus

TTL_SEC = 30 * 86400                     # 도전장은 30일 동안 열린다
TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,24}$")


def new_token() -> str:
    return secrets.token_urlsafe(9)      # 12자


def _role(trial: Trial) -> str:
    return str(getattr(trial.role, "value", trial.role))


def _plain(label: str) -> str:
    """판세 장면 이름에서 사람 이름을 뗀다 — '거짓 붕괴 — 증인 ○○' → '거짓 붕괴' (누가 거짓말했는지는 정답의 일부)"""
    return (label or "").split(" — ")[0].strip()


def summary(case: Case, trial: Trial) -> Optional[dict]:
    """판결 난 재판의 비교용 요약 — 정답 · 진실 없이"""
    v = trial.verdict
    if trial.status != TrialStatus.FINISHED or not v:
        return None
    m = standing.momentum(case, trial) or {}
    beats = m.get("beats") or []
    best = beats[m["best"]] if m.get("best") is not None else None
    worst = beats[m["worst"]] if m.get("worst") is not None else None
    return {
        "nickname": trial.nickname,
        "role": _role(trial),
        "roleLabel": case.side_label(trial.role),
        "score": int(v.player_average or 0),
        "grade": v.grade,
        "result": v.result,
        "seconds": int(trial.active_sec or 0),
        "rounds": len(trial.rounds),
        "broken": len(trial.broken),
        "objections": sum(1 for r in trial.rounds if r.counter and r.counter.sustained),
        "best": _plain(best["label"]) if best else None,
        "worst": _plain(worst["label"]) if worst else None,
        "mode": trial.mode or "standard",
    }


def record(case: Case, trial: Trial, token: str) -> Optional[dict]:
    s = summary(case, trial)
    if not s:
        return None
    return {"token": token, "caseId": case.id, "role": _role(trial), "from": trial.player_id, "trialId": trial.id,
            "createdAt": datetime.now(timezone.utc).isoformat(), "summary": s}


def public(rec: dict, case: Optional[Case]) -> dict:
    """링크를 가진 사람에게 — 계정 ID · 재판 ID 는 빼고"""
    return {"token": rec["token"], "caseId": rec["caseId"], "role": rec["role"],
            "caseTitle": case.title if case else None, "createdAt": rec.get("createdAt"), **rec["summary"]}


def clock(seconds: int) -> str:
    m, s = divmod(max(0, int(seconds)), 60)
    return f"{m}분 {s:02d}초" if m else f"{s}초"


def beats(me: dict, them: dict) -> bool:
    """도전 결과 — 점수가 높으면 이김, 같으면 빨리 푼 쪽 (화면 dareOutcome 과 같은 규칙)"""
    if me.get("score", 0) != them.get("score", 0):
        return me.get("score", 0) > them.get("score", 0)
    return me.get("seconds", 0) < them.get("seconds", 0)
