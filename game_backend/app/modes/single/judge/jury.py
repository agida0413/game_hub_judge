"""
배심원 (국민참여재판) — 규칙 기반 · 결정적: 같은 변론이면 같은 반응

  기울기(stance)  −100 유죄(책임 인정) ~ +100 무죄(책임 없음). 사건이 정한 처음 기울기(lean)에서 시작
  변론마다        성향별 가중치로 본 변론 점수 + 그 배심원이 중시하는 말(values) − 감점 · 상대측 반론의 압력
                  → 플레이어 쪽으로 움직인 값(delta)과 겉으로 보이는 반응(reaction)
  딜레마 선택     선택지가 성향별로 정한 만큼 움직인다
  평결            기울기 부호로 한 표씩 (0 이면 '의심스러울 때는 피고인의 이익으로' — 피해자 중심 배심원만 유죄)
                  권고적 평결: 재판부 심증(변론 평균)에 (찬성 − 반대) × JURY_SWING 만큼 더해진다 (scoring)
"""
import hashlib
from typing import Dict, List, Optional

from makgan_contract.models import Case, DilemmaChoice, Juror

from app.modes.single.models import Evaluation, JuryRound, Trial

# 성향 → (논리, 증거, 설득) 가중치
WEIGHTS = {
    "principle": (0.55, 0.20, 0.25),
    "empathy": (0.15, 0.15, 0.70),
    "victim": (0.30, 0.40, 0.30),
    "evidence": (0.15, 0.70, 0.15),
    "skeptic": (0.40, 0.45, 0.15),
}
LABEL = {"principle": "원칙주의", "empathy": "공감형", "victim": "피해자 중심", "evidence": "증거주의", "skeptic": "회의론자"}
BASELINE = 58          # 이 점수보다 잘하면 플레이어 쪽으로
GAIN = 0.45
VALUE_BONUS = 6        # 중시하는 말 하나당 (최대 2개)
MAX_STEP = 20

REACTIONS = {
    "big_up": ["펜을 내려놓고 당신을 똑바로 본다", "옆 배심원에게 무언가 속삭인다", "크게 고개를 끄덕인다"],
    "up": ["고개를 끄덕인다", "무언가를 수첩에 적는다", "몸을 앞으로 기울인다"],
    "flat": ["표정에 변화가 없다", "기록을 다시 들여다본다", "천장을 잠시 올려다본다"],
    "down": ["팔짱을 낀다", "고개를 갸웃한다", "작게 한숨을 쉰다"],
    "big_down": ["눈살을 찌푸린다", "고개를 젓는다", "의자에 등을 기대며 시선을 피한다"],
}


def _pick(options: List[str], seed: str) -> str:
    return options[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(options)]


def _band(d: int) -> str:
    return "big_up" if d >= 10 else "up" if d >= 3 else "big_down" if d <= -10 else "down" if d <= -3 else "flat"


def _sign(trial: Trial) -> int:
    """플레이어 쪽 방향 (기울기 + 가 무죄)"""
    return 1 if trial.role == "defense" else -1


def _clamp(v: float, lo: int = -100, hi: int = 100) -> int:
    return int(max(lo, min(hi, round(v))))


def initial(case: Case) -> Dict[str, int]:
    return {j.id: j.lean for j in case.jury}


def stance(trial: Trial, j: Juror) -> int:
    return trial.jury.get(j.id, j.lean)


def react(case: Case, trial: Trial, ev: Evaluation, argument: str, opponent_power: int) -> Optional[JuryRound]:
    """변론 한 번에 대한 배심원석의 반응 — trial.jury 를 바꾸고 기록(JuryRound)을 남긴다"""
    if not case.jury:
        return None
    sign = _sign(trial)
    rnd = JuryRound(round=len(trial.rounds))
    for j in case.jury:
        wl, we, wp = WEIGHTS.get(j.archetype, WEIGHTS["skeptic"])
        d = (wl * ev.logic + we * ev.evidence + wp * ev.persuasion - BASELINE) * GAIN
        hits = [v for v in j.values if v and v in argument][:2]
        d += VALUE_BONUS * len(hits)
        if ev.penalty:
            d -= 22 if j.archetype in ("skeptic", "principle") else 14
        if ev.decisive:
            d += 16 if j.archetype == "evidence" else 10
        if ev.answered is False and j.archetype in ("principle", "skeptic"):
            d -= 4
        d -= (opponent_power - 55) * 0.25          # 상대측 반론이 배심원석을 되돌리는 힘 (어려운 사건일수록)
        step = _clamp(d, -MAX_STEP, MAX_STEP)
        rnd.deltas[j.id] = step
        trial.jury[j.id] = _clamp(stance(trial, j) + sign * step)
        seed = f"{trial.id}{rnd.round}{j.id}"
        if hits and step > 0:
            rnd.reactions[j.id] = f"'{hits[0]}'라는 말에 {_pick(REACTIONS[_band(step)], seed)}"
        else:
            rnd.reactions[j.id] = _pick(REACTIONS[_band(step)], seed)
    trial.jury_log.append(rnd)
    return rnd


def apply_choice(case: Case, trial: Trial, choice: DilemmaChoice) -> JuryRound:
    sign = _sign(trial)
    rnd = JuryRound(round=-1)
    for j in case.jury:
        step = _clamp(choice.jury.get(j.archetype, 0), -30, 30)
        rnd.deltas[j.id] = step
        trial.jury[j.id] = _clamp(stance(trial, j) + sign * step)
        rnd.reactions[j.id] = _pick(REACTIONS[_band(step)], f"{trial.id}d{j.id}")
    trial.jury_log.append(rnd)
    return rnd


def votes(case: Case, trial: Trial) -> Dict[str, str]:
    out = {}
    for j in case.jury:
        s = stance(trial, j)
        if s == 0:
            out[j.id] = "guilty" if j.archetype == "victim" else "not_guilty"
        else:
            out[j.id] = "not_guilty" if s > 0 else "guilty"
    return out


def public(case: Case, trial: Trial) -> List[dict]:
    """배심원석 — 기울기는 플레이어 쪽이 + 가 되도록 돌려서도 준다 (toward)"""
    sign = _sign(trial)
    last = trial.jury_log[-1] if trial.jury_log else None
    out = []
    for j in case.jury:
        s = stance(trial, j)
        out.append({**j.dump(), "label": LABEL.get(j.archetype, j.archetype), "stance": s, "toward": s * sign,
                    "lastDelta": last.deltas.get(j.id) if last else None,
                    "lastReaction": last.reactions.get(j.id) if last else None})
    return out
