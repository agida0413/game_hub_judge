"""
재판부 심증 — 판결과 같은 식을 재판 도중에도 보여 준다 (화면의 저울 · 판결 뒤 '판세 흐름')

  standing(case, trial)   지금의 심증 차이 (+ 플레이어 우세). 판결 식(scoring.compute_verdict)과 같은 요소(scoring.edges)를 쓰되
                          아직 하지 않은 라운드는 0점으로 치지 않는다 (진행 중 저울이 처음부터 바닥으로 기울지 않게)
                          → 거짓을 깨거나 · 이의가 인정되거나 · 숨은 모순을 짚으면 저울이 그 자리에서 움직인다
                          (예전 저울은 변론 평균만 봐서, 토스트는 "심증 +4" 라는데 저울은 그대로였다)
  momentum(case, trial)   판결 뒤 — 장면별 심증 변화 (가장 결정적이었던 장면 · 가장 아팠던 장면)
                          마지막 누적값은 판결의 심증 차이(scoring.margin_of)와 같다. 정답(무엇으로 깰 수 있었나)은 담지 않는다
                          → 정답을 숨기는 랭크 패소 재판에도 '왜 졌나' 를 보여 줄 수 있다
"""
from typing import List, Optional

from app.domain.models import Case
from app.modes.single import court
from app.modes.single.judge.scoring import (CONTRADICTION_EDGE, OPPONENT_POWER, opponent_power, _detected_contradiction, edges,
                                            margin_of)
from app.modes.single.models import Trial, TrialStatus

LABELS = {"argument": "변론", "jury": "배심원", "dilemma": "최후 전략", "objection": "이의",
          "testimony": "증언 공방", "contradiction": "숨은 모순", "preempt": "선제 반박"}


def standing(case: Case, trial: Trial) -> dict:
    power = opponent_power(case, trial)
    scores = [r.evaluation.score for r in trial.rounds]
    avg = round(sum(scores) / len(scores)) if scores else None
    parts = {"argument": (avg - power) if avg is not None else 0, **edges(case, trial)}
    margin = sum(parts.values())
    # 보충 변론을 받아 둔 상태 — 재판부가 접전이라 본 것. 저울도 '팽팽' 으로 (보충 변론 판단과 저울이 같은 말을 하게)
    extra = bool(trial.extra_round and trial.status == TrialStatus.IN_PROGRESS
                 and len(trial.rounds) == trial.max_rounds - 1)
    return {"margin": margin, "parts": parts, "average": avg, "power": power,
            "close": abs(margin) <= court.EXTRA_BAND, "extra": extra}


def _beat(beats: List[dict], kind: str, label: str, delta: int, *, round_no: int = 0, note: str = "") -> None:
    if not delta and kind not in ("argument",):
        return
    total = (beats[-1]["total"] if beats else 0) + delta
    beats.append({"kind": kind, "label": label, "delta": delta, "total": total, "round": round_no, "note": note})


def momentum(case: Case, trial: Trial) -> Optional[dict]:
    """끝난 재판의 장면별 심증 변화. 기록에서 다시 계산한다 (저장 형식을 바꾸지 않음)
    판결 — 마지막 누적값 = 판결의 심증 차이 (남긴 라운드 0점까지)
    포기 · 시간 초과(abandoned) — 판결 전에 멈춘 자리까지만 (stopped). 남긴 라운드를 0점으로 치지 않는다:
      '어디까지 와 있었나' 를 보여 주는 것 (진행 중 저울 standing 과 같은 값)"""
    stopped = trial.status == TrialStatus.ABANDONED
    if not stopped and (trial.status != TrialStatus.FINISHED or not trial.rounds):
        return None
    power = opponent_power(case, trial)
    role = str(getattr(trial.role, "value", trial.role))
    beats: List[dict] = []
    # 증언 공방 상태 — court.testimony_edge 와 같은 규칙을 장면마다
    broken: set = set()
    misses = 0
    tw = case.twist
    tw_witness = case.witness(tw.witness_id) if tw and tw.witness_id else None
    twist_counted = False
    inquiries = [e for e in trial.events if e.kind == "judge_inquiry" and e.data.get("met") == "1"]

    def broken_edge(n: int) -> int:
        return min(court.BROKEN_EDGE_MAX, court.BROKEN_EDGE * n)

    def miss_edge(m: int) -> int:
        return max(court.MISS_EDGE_MIN, court.MISS_EDGE * max(0, m - court.MISS_FREE))

    def witness_name(wid: str) -> str:
        w = case.witness(wid)
        return court._name(case, w) if w else wid

    def testimony_beats(after: int) -> None:
        nonlocal misses, twist_counted
        for q in trial.interrogations:
            if q.after_round != after or q.outcome not in ("broken", "miss", "conflict"):
                continue
            name = witness_name(q.witness_id)
            if q.outcome == "broken":
                before = broken_edge(len(broken))
                broken.add(court.ref(q.witness_id, q.statement or ""))
                _beat(beats, "broken", f"거짓 붕괴 — {name}", broken_edge(len(broken)) - before, round_no=after)
                for e in [e for e in inquiries if e.data.get("witnessId") == q.witness_id and e.after_round == after]:
                    inquiries.remove(e)
                    _beat(beats, "inquiry", "재판부 요청에 응함", court.INQUIRY_EDGE, round_no=after)
                if (tw_witness and not twist_counted and trial.twist_found and q.witness_id == tw_witness.id
                        and all(court.ref(tw_witness.id, s.id) in broken for s in tw_witness.lies())):
                    twist_counted = True
                    if role == court.twist_side(case):
                        _beat(beats, "twist", "숨은 반전을 드러냄", court.TWIST_EDGE, round_no=after)
            elif q.outcome == "miss":
                before = miss_edge(misses)
                misses += 1
                _beat(beats, "miss", f"헛짚음 — {name}", miss_edge(misses) - before, round_no=after)   # 두 번까지는 0 → 빠진다
            else:
                _beat(beats, "conflict", f"대질 — {name}", court.CONFLICT_EDGE, round_no=after)

    testimony_beats(0)
    arg_before, found_before = 0, False
    for k, r in enumerate(trial.rounds, start=1):
        scores = [x.evaluation.score for x in trial.rounds[:k]]
        arg_now = round(sum(scores) / k) - power
        final_no = trial.max_rounds - (1 if trial.extra_round else 0)    # 보충 변론이 있으면 그 앞이 최후 변론
        label = ("보충 변론" if trial.extra_round and k == trial.max_rounds else
                 "최후 변론" if k == final_no and len(trial.rounds) >= final_no else f"제{k}회 변론")
        ev = r.evaluation
        note = "결정적 증거" if ev.decisive else "벌점" if ev.penalty else \
            ("재판장 질문에 답함" if ev.answered else "재판장 질문을 비켜 감" if ev.answered is False else "")
        _beat(beats, "argument", label, arg_now - arg_before, round_no=k, note=note)
        if r.preempted:
            _beat(beats, "preempt", "선제 반박", court.PREEMPT_EDGE, round_no=k)
        arg_before = arg_now
        found_now = _detected_contradiction(case, trial.model_copy(update={"rounds": trial.rounds[:k]}))
        if found_now and not found_before:
            _beat(beats, "contradiction", "숨은 모순을 짚음", CONTRADICTION_EDGE, round_no=k)
        found_before = found_now
        if r.counter:
            _beat(beats, "objection", "이의 인정" if r.counter.sustained else "이의 기각", r.counter.bonus, round_no=k)
        if r.reply:
            _beat(beats, "objection", "이의 반박 — 판정 뒤집음" if r.reply.success else "이의 반박 실패", r.reply.bonus, round_no=k)
        testimony_beats(k)
    for e in inquiries:   # 짝을 못 찾은 요청 응답 (기록이 예전 형식일 때)
        _beat(beats, "inquiry", "재판부 요청에 응함", court.INQUIRY_EDGE, round_no=e.after_round)
    ed = edges(case, trial)
    if ed["jury"]:
        _beat(beats, "jury", "배심원 심증" if stopped else "배심원 평결", ed["jury"], round_no=len(trial.rounds))
    if ed["dilemma"]:
        _beat(beats, "dilemma", "최후 전략", ed["dilemma"], round_no=len(trial.rounds))
    if stopped:
        if not beats:          # 아무것도 하지 않고 멈춤 — 보여 줄 흐름이 없다
            return None
        final = beats[-1]["total"]
        gap = 0
    else:
        final = margin_of(case, trial)
        gap = final - (beats[-1]["total"] if beats else 0)
    if gap:   # 남긴 라운드(0점) · 결정적 증거로 채운 라운드 — 판결은 max_rounds 로 평균을 낸다
        _beat(beats, "unplayed", "결정적 증거로 일찍 끝냄" if any(r.evaluation.decisive for r in trial.rounds) else "변론하지 않은 라운드", gap,
              round_no=len(trial.rounds))
    best = max(beats, key=lambda b: b["delta"]) if beats else None
    worst = min(beats, key=lambda b: b["delta"]) if beats else None
    return {"beats": beats, "final": final, "power": power, "stopped": stopped,
            "best": beats.index(best) if best and best["delta"] > 0 else None,
            "worst": beats.index(worst) if worst and worst["delta"] < 0 else None}
