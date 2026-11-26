"""
법정 흐름의 코드 규칙 2 — 증언 · 반전 · 돌발 사건 · 상대측 성향 · 보충 변론 · 이의 반박 (판정은 모두 코드, LLM 은 대사만)

  증언          증인이 증인석에서 3~4문장으로 증언한다. 플레이어는 문장마다
                  추궁 press      캐묻기 — 횟수를 쓰지 않는다 (문장마다 한 번). 거짓 문장이면 증인이 흔들리는 기색을 보인다
                  제시 present    그 문장에 증거를 내민다 — 거짓 문장에 그것을 깨는 증거면 '거짓 붕괴'
                                  (신빙성 −35 · 진실을 털어놓음 · 숨은 증거 확보 · 심증 +). 엉뚱하면 헛짚음 (증인이 여유를 찾음)
                  대질 confront   다른 증인의 진술과 맞붙인다 — 서로 어긋나는 짝이면 둘 다 흔들림
                거짓은 판결 뒤 '증언 검증' 에서 모두 공개된다 (왜 거짓말했는지 · 무엇으로 깰 수 있었는지) —
                플레이어가 '증인이 이상한 말을 했다 = 버그' 로 오해하지 않게
  반전          case.twist — 그 증인의 거짓을 모두 깨면 반전이 법정에서 드러난다 (숨은 진범 · 사건 뒤집기)
  돌발 사건     라운드 사이 (마지막 제외) 일정 확률 · 재판당 최대 2개. 같은 재판은 같은 결과 (재판 ID 로 시드)
  상대측 성향   공격형 · 감성형 · 기술형 · 지연형 — 이의 예산 · 반론 말투가 달라진다
  보충 변론     마지막 변론 직후 심증이 접전(±EXTRA_BAND)이면 재판부가 한 번 더 허용 (재판당 한 번)
  이의 반박     AI 상대측의 이의가 인정됐을 때 증거로 맞받아치면 판정이 뒤집힌다 (라운드당 한 번)
"""
import hashlib
import os
import random
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from app.domain.models import Case, Evidence, Witness
from app.modes.single.models import ObjectionReply, Trial, TrialEvent

# ------------------------------------------------------------------ 상대측 성향
STYLES: Dict[str, dict] = {
    "aggressive": {"label": "공격형", "budget": 2,
                   "voice": "공격적이고 빠르게 몰아붙입니다. 짧은 문장, 강한 단정, 빈틈이 보이면 바로 이의를 겁니다."},
    "emotional": {"label": "감성형", "budget": 1,
                  "voice": "사람의 사정과 감정에 호소합니다. 피해 · 상처 · 가족 같은 말로 재판부와 배심원의 마음을 움직이려 합니다."},
    "technical": {"label": "기술형", "budget": 1,
                  "voice": "기록의 수치 · 시각 · 절차를 집요하게 따집니다. 증거 해석의 오류를 하나하나 짚습니다."},
    "stalling": {"label": "노련형", "budget": 1,
                 "voice": "여유롭고 노련합니다. 쟁점을 다른 데로 돌리고, 상대가 놓친 증거를 슬쩍 꺼내 들며 시간을 법니다."},
}


def assign_style(case: Case, trial_id: str) -> str:
    """같은 재판은 늘 같은 성향 — 어려운 사건일수록 공격형이 잦다"""
    rnd = random.Random(int(hashlib.md5(f"{trial_id}:style".encode()).hexdigest(), 16))
    weights = {"aggressive": 1 + max(0, case.difficulty - 2), "emotional": 2 if case.tone in ("sad", "touching", "dramatic") else 1,
               "technical": 2 if case.tone in ("thriller", "serious") else 1, "stalling": 1}
    keys = list(weights)
    return rnd.choices(keys, weights=[weights[k] for k in keys])[0]


def objection_budget(style: Optional[str]) -> int:
    return STYLES.get(style or "", {}).get("budget", 1)


def style_voice(style: Optional[str]) -> str:
    s = STYLES.get(style or "")
    return f"\n\n[당신의 변론 스타일 — {s['label']}]\n{s['voice']}" if s else ""


def style_public(style: Optional[str]) -> Optional[dict]:
    s = STYLES.get(style or "")
    return {"key": style, "label": s["label"]} if s else None


# ------------------------------------------------------------------ 증언
CRED_BROKEN = 35           # 거짓이 깨질 때 신빙성
CRED_MISS_RECOVER = 6      # 엉뚱한 증거 — 증인이 여유를 찾는다
CRED_CONFLICT = 20         # 진술끼리의 어긋남을 드러냄 (두 증인 모두)
BROKEN_EDGE, BROKEN_EDGE_MAX = 4, 12     # 거짓 붕괴 — 판결 심증 (변론 평균과 같은 0~100 척도)
MISS_EDGE, MISS_FREE, MISS_EDGE_MIN = -1, 2, -4   # 헛짚음 — 두 번까지는 봐준다
CONFLICT_EDGE = 2
TWIST_EDGE = 8             # 반전을 드러냄 — 그 반전이 유리한 쪽(보통 변호)의 심증
INQUIRY_EDGE = 2           # 재판장 직권 확인 요청에 응함
BROKEN_SCORE, TWIST_SCORE = 120, 300     # 최종 점수 (화면 표시용)


def attach_testimony(case: Case, derived: Dict[str, List[dict]]) -> Case:
    """증언 데이터가 없는 예전 사건 — 이 재판에서 AI 가 만든 증언을 붙인 사본 (캐시된 원본은 건드리지 않는다)"""
    if not derived or not any(w.id in derived and not w.testimony for w in case.witnesses):
        return case
    from makgan_contract.models import TestimonyStatement
    witnesses = [w.model_copy(update={"testimony": [TestimonyStatement.model_validate(s) for s in derived[w.id]]})
                 if w.id in derived and not w.testimony else w for w in case.witnesses]
    return case.model_copy(update={"witnesses": witnesses})


def _josa(word: str, pair: str) -> str:
    from app.modes.single.judge.dialogue import josa   # dialogue 가 court 를 불러 쓰므로 늦게 가져온다
    return josa(word, pair)


def ref(witness_id: str, sid: str) -> str:
    return f"{witness_id}:{sid}"


def statement(witness: Witness, sid: str):
    return next((s for s in witness.testimony if s.id == sid), None)


def _name(case: Case, witness: Witness) -> str:
    who = case.character(witness.character_id)
    return who.name if who else witness.id


def testimony_public(case: Case, trial: Trial) -> Dict[str, dict]:
    """플레이어가 보는 증언 — 거짓 여부는 숨기고, 추궁 · 붕괴 결과만"""
    wavering = {e.data.get("ref") for e in trial.events if e.kind == "wavering"}
    out = {}
    for w in case.witnesses:
        if not w.testimony:
            continue
        rows = []
        for s in w.testimony:
            r = ref(w.id, s.id)
            row = {"id": s.id, "text": s.text, "pressed": r in trial.pressed, "broken": r in trial.broken,
                   "wavering": r in wavering}
            if r in trial.pressed and s.press:
                row["press"] = s.press
            if r in trial.broken:
                row["truth"] = s.truth
            rows.append(row)
        out[w.id] = {"statements": rows, "conflictable": any(s.conflicts_with for s in w.testimony)}
        left = hiding(case, trial, w)
        if left:
            out[w.id]["hiding"] = left
    return out


def stand_hint(case: Case, trial: Trial) -> Optional[dict]:
    """첫 변론 전 — 재판장이 증인석을 권한다 ('짧은 성공 순간'을 앞으로: 외부 51판 중 증거 제시 10번 · 그중 절반이 거짓 붕괴).
    지금 법정 기록의 증거로 깰 수 있는 거짓이 있는 증인 하나 (어느 진술 · 어느 증거인지는 말하지 않는다 — 찾는 건 플레이어).
    첫 변론을 냈거나, 이미 증인석에 누군가를 불렀거나(신문 · 추궁 · 제시), 질문이 남지 않았으면 없음"""
    if trial.rounds or trial.interrogations or trial.pressed or trial.broken or trial.questions_left <= 0:
        return None
    have = {e.id for e in case.available_evidence(trial.unlocked_evidence)}
    for w in case.witnesses:
        if any(s.lie and set(s.contradicted_by) & have for s in w.testimony):
            return {"witnessId": w.id, "name": _name(case, w),
                    "line": f"변론에 앞서 — 증인 {_name(case, w)}의 진술에 석연치 않은 데가 있군요. 먼저 증인석에서 확인해 보시겠습니까?"}
    return None


# ------------------------------------------------------------------ 반전 복선
FORESHADOW_LINE = "…증인의 눈빛이 흔들립니다. 이 증인은 아직 무언가를 더 숨기고 있습니다."


def hiding(case: Case, trial: Trial, witness: Witness) -> int:
    """반전을 쥔 증인의 남은 거짓 수 — 그 증인의 거짓을 하나라도 깬 뒤에만 (반전이 드러나면 0).
    반전은 가장 큰 정점인데 '거짓을 모두' 깨야 열려 대부분 놓쳤다 → 첫 붕괴 뒤 '아직 더 있다' 를 알려 준다"""
    t = case.twist
    if not t or trial.twist_found or t.witness_id != witness.id:
        return 0
    lies = [ref(witness.id, s.id) for s in witness.lies()]
    broken = [r for r in lies if r in trial.broken]
    return len(lies) - len(broken) if broken else 0


def press(case: Case, trial: Trial, witness: Witness, sid: str) -> dict:
    s = statement(witness, sid)
    if not s:
        raise KeyError(sid)
    r = ref(witness.id, sid)
    first = r not in trial.pressed
    if first:
        trial.pressed.append(r)
    line = s.press or ("…그, 그건 말씀드린 그대로입니다." if s.lie else "제가 본 그대로입니다. 더 보탤 것은 없어요.")
    return {"line": line, "first": first, "nervous": s.lie}


def present(case: Case, trial: Trial, witness: Witness, sid: str, evidence: Evidence) -> dict:
    """진술에 증거 제시 → {outcome: broken|miss|already, line, truth, unlocks, credibility, shaken, twist}"""
    s = statement(witness, sid)
    if not s:
        raise KeyError(sid)
    r = ref(witness.id, sid)
    before = trial.credibility.get(witness.id, 100)
    if r in trial.broken:
        return {"outcome": "already", "line": "그건 이미 인정했잖아요…", "credibility": before, "shaken": 0}
    if s.lie and evidence.id in s.contradicted_by:
        trial.broken.append(r)
        cred = max(0, before - CRED_BROKEN)
        trial.credibility[witness.id] = cred
        unlocks = s.unlocks if s.unlocks and s.unlocks not in trial.unlocked_evidence and case.evidence_by_id(s.unlocks) else None
        if unlocks:
            trial.unlocked_evidence.append(unlocks)
        twist = reveal_twist(case, trial)
        out = {"outcome": "broken", "line": s.truth, "truth": s.truth, "unlocks": unlocks,
               "credibility": cred, "shaken": before - cred, "twist": twist}
        left = hiding(case, trial, witness)
        if left:   # 반전 복선 — 반전을 쥔 증인의 거짓 하나가 무너졌는데 아직 남았다
            out["foreshadow"] = {"left": left, "line": FORESHADOW_LINE}
        return out
    trial.misses += 1
    cred = min(100, before + CRED_MISS_RECOVER)
    trial.credibility[witness.id] = cred
    line = (f"「{evidence.name}」요? 그게 제 말과 무슨 상관이죠?" if not s.lie
            else f"「{evidence.name}」… 그걸로는 제 말이 틀렸다는 게 안 되죠.")
    return {"outcome": "miss", "line": line, "credibility": cred, "shaken": before - cred}


def confront(case: Case, trial: Trial, witness: Witness, sid: str, other_ref: str) -> dict:
    """대질 — 이 진술과 다른 증인의 진술을 맞붙인다"""
    s = statement(witness, sid)
    ow_id, _, osid = (other_ref or "").partition(":")
    ow = case.witness(ow_id)
    o = statement(ow, osid) if ow else None
    if not s or not o or ow.id == witness.id:
        raise KeyError(other_ref)
    a, b = ref(witness.id, sid), ref(ow.id, osid)
    pair = "|".join(sorted((a, b)))
    if pair in trial.conflicts:
        return {"outcome": "already", "line": "두 분의 말이 어긋난다는 건 이미 드러났습니다."}
    if s.conflicts_with == b or o.conflicts_with == a:
        trial.conflicts.append(pair)
        for w in (witness, ow):
            trial.credibility[w.id] = max(0, trial.credibility.get(w.id, 100) - CRED_CONFLICT)
        liar = s if s.lie else o if o.lie else None
        return {"outcome": "conflict", "other": _name(case, ow),
                "line": f"{_name(case, ow)}의 말과 {_name(case, witness)}의 말은 함께 사실일 수 없습니다.",
                "hint": "둘 중 한 사람은 거짓을 말하고 있습니다 — 증거로 누구의 말이 틀렸는지 짚으세요." if liar else ""}
    trial.misses += 1
    return {"outcome": "miss", "other": _name(case, ow), "line": "두 진술은 서로 부딪히지 않습니다. 재판부는 대질의 실익을 모르겠군요."}


def reveal_twist(case: Case, trial: Trial) -> Optional[dict]:
    """반전을 쥔 증인의 거짓을 모두 깨면 반전이 드러난다 (한 번)"""
    t = case.twist
    if not t or trial.twist_found or not t.witness_id:
        return None
    w = case.witness(t.witness_id)
    if not w or not w.lies() or any(ref(w.id, s.id) not in trial.broken for s in w.lies()):
        return None
    trial.twist_found = True
    culprit = case.character(t.culprit) if t.culprit else None
    return {"kind": t.kind, "reveal": t.reveal, "culprit": culprit.name if culprit else None}


def testimony_edge(case: Case, trial: Trial) -> int:
    """증언 공방이 판결 심증에 더하는 값"""
    edge = min(BROKEN_EDGE_MAX, BROKEN_EDGE * len(trial.broken))
    edge += max(MISS_EDGE_MIN, MISS_EDGE * max(0, trial.misses - MISS_FREE))
    edge += CONFLICT_EDGE * len(trial.conflicts)
    if trial.twist_found and case.twist and str(getattr(trial.role, "value", trial.role)) == twist_side(case):
        edge += TWIST_EDGE
    for e in trial.events:
        if e.kind == "judge_inquiry" and e.data.get("met") == "1":
            edge += INQUIRY_EDGE
    return edge


def twist_side(case: Case) -> str:
    """반전이 유리한 쪽 — 숨은 진범이면 피고인이 범인이 아니다(늘 변호). 사건 뒤집기는 사건이 정한 쪽 (twist.favors, 기본 변호)
    — 피고인의 딱한 사정이 꾸민 것으로 드러나는 반전이면 검사가 반전으로 이긴다"""
    t = case.twist
    if not t or t.kind == "hidden_culprit":
        return "defense"
    return getattr(t, "favors", None) or "defense"


def testimony_report(case: Case, trial: Trial, reveal_answers: bool, court: Optional[Case] = None) -> Optional[dict]:
    """판결 뒤 '증언 검증' — 거짓 증언이 있었다는 것은 늘 알려 준다 (이상한 증언을 버그로 오해하지 않게).
    무엇으로 깰 수 있었는지 · 진실은 reveal_answers(점수를 더 얻을 수 없는 재판)일 때만 — 다시 도전할 재미를 남긴다
    court: 이 재판의 법정 기록 — 깨는 증거가 거기 없었으면(조사로 못 찾음 · 배제) '이번 재판 기록에는 없던 증거'"""
    in_court = {e.id for e in (court or case).available_evidence(trial.unlocked_evidence)}
    rows = []
    for w in case.witnesses:
        for s in w.testimony:
            if not s.lie:
                continue
            r = ref(w.id, s.id)
            broken = r in trial.broken
            row = {"witness": _name(case, w), "witnessId": w.id, "id": s.id, "text": s.text, "broken": broken}
            if broken or reveal_answers:
                row.update({"truth": s.truth, "motive": s.motive,
                            "evidence": [{"id": eid, "name": (case.evidence_by_id(eid).name if case.evidence_by_id(eid) else eid)}
                                         for eid in s.contradicted_by]})
                row["unreachable"] = not any(eid in in_court for eid in s.contradicted_by)
            rows.append(row)
    t = case.twist
    twist = None
    if t:
        culprit = case.character(t.culprit) if t.culprit else None
        twist = {"kind": t.kind, "found": trial.twist_found}
        if trial.twist_found or reveal_answers:
            twist.update({"reveal": t.reveal, "clue": t.clue, "culprit": culprit.name if culprit else None})
    if not rows and not twist:
        return None
    return {"lies": rows, "broken": sum(1 for r in rows if r["broken"]), "total": len(rows),
            "misses": trial.misses, "twist": twist, "answers": reveal_answers}


# ------------------------------------------------------------------ 돌발 사건
EVENTS_ON = os.getenv("GAME_EVENTS", "true").lower() not in ("0", "false", "off", "no")
EVENT_CHANCE = 0.45
EVENT_MAX = 2
RECESS_SEC = 150
RECESS_GRACE_SEC = 30      # 휴정 제한 시간의 여유 — 재판장 대사를 읽는 시간 · 스트림 지연
RECESS_LATE = 4            # 휴정 시간을 넘겨 낸 변론 — 재판장 재촉 (설득력 −). 예전엔 시간이 되면 쓰던 글을 강제로 냈다


def recess_late(trial: Trial, now: Optional[datetime] = None) -> bool:
    """이번 변론이 휴정 제한 시간(+여유)을 넘겼는가 — 직전 라운드 뒤의 휴정만"""
    now = now or datetime.now(timezone.utc)
    for e in trial.events:
        if e.kind == "recess" and e.after_round == len(trial.rounds) and e.data.get("until"):
            try:
                until = datetime.fromisoformat(e.data["until"])
            except ValueError:
                return False
            return (now - until).total_seconds() > RECESS_GRACE_SEC
    return False


# ------------------------------------------------------------------ 선제 반박
PREEMPT_EDGE = 2           # 상대측이 노리던 증거(예고)를 먼저 짚음 — 판결 심증


def maybe_event(case: Case, trial: Trial) -> Optional[TrialEvent]:
    """방금 끝난 라운드 뒤 돌발 사건 하나 (없을 수도). 마지막 라운드 뒤에는 없다"""
    if not EVENTS_ON:
        return None
    n = len(trial.rounds)
    if n >= trial.max_rounds or sum(1 for e in trial.events if e.kind != "extra_round") >= EVENT_MAX:
        return None
    rnd = random.Random(int(hashlib.md5(f"{trial.id}:event:{n}".encode()).hexdigest(), 16))
    if rnd.random() > EVENT_CHANCE:
        return None
    used = {e.kind for e in trial.events}
    opp = str(getattr(trial.opponent, "value", trial.opponent))
    them = case.side_label(trial.opponent)
    options: List[Tuple[str, int]] = []
    surprise = [e for e in case.evidence if e.hidden and e.favors == opp and e.id not in trial.unlocked_evidence]
    if surprise:
        options.append(("surprise_evidence", 3))
    open_lies = [(w, s) for w in case.witnesses for s in w.lies() if ref(w.id, s.id) not in trial.broken]
    if open_lies:
        options += [("wavering", 2), ("judge_inquiry", 2)]
    options.append(("recess", 1))
    if case.jury:
        options.append(("gallery", 2))
    options = [(k, wgt) for k, wgt in options if k not in used]
    if not options:
        return None
    kind = rnd.choices([k for k, _ in options], weights=[wgt for _, wgt in options])[0]
    if kind == "surprise_evidence":
        e = rnd.choice(surprise)
        trial.unlocked_evidence.append(e.id)
        return TrialEvent(after_round=n, kind=kind, data={"evidenceId": e.id},
                          text=f"{them}: 재판장님, 새로 확보한 증거를 제출하겠습니다. 「{e.name}」입니다. — 재판부가 증거로 채택합니다.")
    if kind == "wavering":
        w, s = rnd.choice(open_lies)
        return TrialEvent(after_round=n, kind=kind, data={"ref": ref(w.id, s.id), "witnessId": w.id},
                          text=f"방청석의 {_josa(_name(case, w), '이가')} 안절부절못합니다. 아까 한 말 중 하나가 마음에 걸리는 듯합니다.")
    if kind == "judge_inquiry":
        w, _ = rnd.choice(open_lies)
        return TrialEvent(after_round=n, kind=kind, data={"witnessId": w.id, "met": "0"},
                          text=f"재판장: 다음 변론 전에, 증인 {_name(case, w)}의 증언을 다시 확인해 보십시오. 재판부는 그 증언에 의문이 있습니다.")
    if kind == "gallery":
        return TrialEvent(after_round=n, kind=kind,
                          text="방청석이 술렁입니다. 재판장: 정숙하십시오! …배심원석에도 동요가 번집니다.")
    until = (datetime.now(timezone.utc) + timedelta(seconds=RECESS_SEC)).isoformat()
    return TrialEvent(after_round=n, kind="recess", data={"seconds": str(RECESS_SEC), "until": until},
                      text=f"재판장: 잠시 휴정하겠습니다. 다음 변론은 {RECESS_SEC // 60}분 {RECESS_SEC % 60}초 안에 해 주십시오.")


def inquiry_met(trial: Trial, witness_id: str) -> None:
    """재판장 직권 확인 요청 — 다음 변론 전에 그 증인의 거짓을 깨면 응한 것"""
    for e in trial.events:
        if e.kind == "judge_inquiry" and e.data.get("witnessId") == witness_id and e.data.get("met") == "0" \
                and e.after_round == len(trial.rounds):
            e.data["met"] = "1"


def gallery_sway(trial: Trial, leading: bool) -> None:
    """방청석 소란 — 앞서고 있는 쪽으로 배심원이 조금 더 기운다"""
    if not trial.jury:
        return
    toward = 1 if str(getattr(trial.role, "value", trial.role)) == "defense" else -1
    step = (4 if leading else -4) * toward
    for k, v in trial.jury.items():
        trial.jury[k] = max(-100, min(100, v + step))


# ------------------------------------------------------------------ 보충 변론
EXTRA_BAND = 6


# ------------------------------------------------------------------ AI 이의에 대한 반박
REPLY_SUCCESS, REPLY_FAIL = 2, -1


def judge_reply(case: Case, trial: Trial, evidence: Evidence, them: str) -> ObjectionReply:
    """상대측 이의(근거 없음 · 기록과 맞지 않음)가 인정된 뒤 — 내 쪽 증거를 대면 판정을 뒤집는다"""
    rnd = trial.rounds[-1]
    mine = str(getattr(trial.role, "value", trial.role))
    name = f"「{evidence.name}」"
    # 반박은 내 쪽에 유리한 증거여야 한다 (중립 · 상대 증거로는 '근거' 가 되지 않는다)
    if evidence.favors == mine:
        rnd.ruling = "overruled"
        return ObjectionReply(evidence_id=evidence.id, success=True, bonus=REPLY_SUCCESS,
                              remark=f"{_josa(name, '을를')} 보니 근거가 있군요. 앞선 판정을 바로잡아 {them}의 이의를 기각합니다.")
    return ObjectionReply(evidence_id=evidence.id, success=False, bonus=REPLY_FAIL,
                          remark=f"{name}만으로는 {them}의 이의를 뒤집을 수 없습니다. 판정은 그대로입니다.")
