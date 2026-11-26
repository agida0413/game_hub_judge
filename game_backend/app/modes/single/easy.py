"""
재판 모드 — 입문(easy) · 자유 변론(standard) · 실무(legal)

  입문 재판   변론을 4지선다로. 보기는 모두 이 사건의 이야기로 만든다 (스토리를 이해해야 고를 수 있게):
              ① 재판장 질문의 대상 증거를 '내 편' 입장으로 해석 (정답)
              ② 사건 속 다른 증거를 짚지만 질문은 비켜 감 (부분)
              ③ 같은 증거를 '상대편' 입장으로 해석 — 이야기를 이해해야 걸러낸다 (약함)
              ④ 확보하지 않은 증거 · 근거 없는 감정 호소 (함정)
              채점은 규칙(AI 호출 없음). 상대측 반론 · 재판장 정리는 그대로 — 고른 뒤에도 이야기가 이어진다. 랭크 ×0.5
  자유 변론   지금 그대로 — 직접 쓴다. ×1
  실무 재판   법조문 · 법리로 다툰다 — 재판장 평가 · 정리 · 판결문이 관련 법조항을 짚고, 상대측이 조금 더 강하다. ×1.5
"""
from __future__ import annotations

import hashlib
import random
from typing import List, Optional

from app.domain.models import Case, Evidence
from app.modes.single.models import Evaluation, Trial

MODES = ("easy", "standard", "legal")
MULTIPLIER = {"easy": 0.5, "standard": 1.0, "legal": 1.5}
POWER_SHIFT = {"easy": -5, "standard": 0, "legal": 5}      # 상대측 실력 (판결 문턱) 조정
TIER_SCORE = {"best": 82, "partial": 60, "weak": 42, "trap": 22}


def multiplier(trial: Trial) -> float:
    return MULTIPLIER.get(trial.mode or "standard", 1.0)


def power_shift(trial: Trial) -> int:
    return POWER_SHIFT.get(trial.mode or "standard", 0)


def _rng(trial: Trial) -> random.Random:
    seed = hashlib.sha256(f"{trial.id}:{trial.next_round}".encode()).hexdigest()
    return random.Random(int(seed[:12], 16))


def _say(case: Case, ev: Evidence, side: str) -> str:
    """증거를 두고 한쪽이 하는 말 — 사건에 적힌 주장(claims), 없으면 설명으로"""
    text = (ev.claims or {}).get(side)
    if text:
        return text.strip()
    who = case.side_label(side)
    return f"{ev.description.strip().rstrip('.')} — 이 점은 {who}의 주장을 뒷받침합니다."


def options(case: Case, trial: Trial) -> List[dict]:
    """이번 라운드의 보기 4개 [{id, text, tier, cites}] — 같은 재판 · 라운드면 늘 같은 보기 (다시 읽어도 바뀌지 않게)"""
    me, them = trial.role, ("defense" if trial.role == "prosecution" else "prosecution")
    pool = case.available_evidence(trial.unlocked_evidence)
    if not pool:
        return []
    rng = _rng(trial)
    q = trial.pending_question
    target = next((e for e in pool if q and e.id == q.target), None)
    mine = [e for e in pool if e.favors in (me, "neutral")] or pool
    if target is None:
        target = rng.choice(mine)
    others = [e for e in mine if e.id != target.id] or [e for e in pool if e.id != target.id] or [target]
    other = rng.choice(others)
    hidden = [e for e in case.evidence if e.hidden and e.id not in trial.unlocked_evidence]
    final = trial.next_round >= trial.max_rounds
    if final:
        # 최후 변론 — 질문에 답하는 자리가 아니라 결론을 종합하는 자리. 정답은 핵심 증거 + 다른 증거를 엮어 결론으로
        close = f"따라서 재판부는 {case.side_label(me)}의 손을 들어 주셔야 합니다."
        opts = [
            {"tier": "best", "cites": [target.id, other.id] if other.id != target.id else [target.id],
             "text": f"최후 변론입니다. 「{target.name}」[{target.id}]부터 보십시오. {_say(case, target, me)} "
                     + (f"여기에 「{other.name}」[{other.id}]까지 더하면 결론은 하나입니다. " if other.id != target.id else "")
                     + close},
            {"tier": "partial", "cites": [other.id],
             "text": f"최후 변론입니다. 「{other.name}」[{other.id}] 하나만 보셔도 됩니다. {_say(case, other, me)} {close}"},
            {"tier": "weak", "cites": [target.id],
             "text": f"최후 변론입니다. 「{target.name}」[{target.id}]을 다시 보면, {_say(case, target, them)}"},
        ]
    else:
        lead = "재판장님의 질문에 답하겠습니다. " if q else ""
        opts = [
            {"tier": "best", "cites": [target.id],
             "text": f"{lead}「{target.name}」[{target.id}]을 보십시오. {_say(case, target, me)}"},
            {"tier": "partial", "cites": [other.id],
             "text": f"「{other.name}」[{other.id}]부터 짚겠습니다. {_say(case, other, me)}"},
            {"tier": "weak", "cites": [target.id],
             "text": f"{lead}「{target.name}」[{target.id}]에 대해 말씀드리면, {_say(case, target, them)}"},
        ]
    if hidden:
        h = rng.choice(hidden)
        opts.append({"tier": "trap", "cites": [],
                     "text": f"아직 법정에 나오지 않은 「{h.name}」이 모든 것을 말해 줄 것입니다. 그것만 보시면 결론은 분명합니다."})
    else:
        opts.append({"tier": "trap", "cites": [],
                     "text": f"증거를 따질 것도 없습니다. {case.side_label(me)}의 말이 옳다는 것은 상식만 있어도 알 수 있습니다."})
    rng.shuffle(opts)
    for i, o in enumerate(opts):
        o["id"] = "abcd"[i]
    return opts


def public_options(case: Case, trial: Trial) -> List[dict]:
    """화면에 보내는 보기 — 등급(tier)은 숨긴다"""
    return [{"id": o["id"], "text": o["text"]} for o in options(case, trial)]


def find(case: Case, trial: Trial, choice_id: Optional[str]) -> Optional[dict]:
    return next((o for o in options(case, trial) if o["id"] == choice_id), None)


def evaluate(trial: Trial, option: dict, extra: str = "") -> Evaluation:
    """고른 보기의 점수 — 규칙 (AI 호출 없음). 한 줄 덧붙이면 설득력에 조금 더"""
    base = TIER_SCORE[option["tier"]]
    bonus = min(6, len(extra.strip()) // 10) if extra and option["tier"] in ("best", "partial") else 0
    answered = None
    if trial.pending_question:
        answered = option["tier"] == "best"
    comments = {
        "best": "질문의 핵심을 정확히 짚었습니다.",
        "partial": "일리는 있지만, 재판부가 물은 것에서 조금 비켜났습니다.",
        "weak": "그 해석은 오히려 상대측 주장에 가깝군요.",
        "trap": "법정에 나오지 않은 것으로는 재판부를 설득할 수 없습니다.",
    }
    return Evaluation(logic=base, evidence=base + (4 if option["cites"] else -6), persuasion=min(100, base + bonus),
                      comment=comments[option["tier"]], cited_evidence=list(option["cites"]),
                      answered=answered, source="rule")
