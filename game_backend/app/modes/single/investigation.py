"""
조사 단계 — 재판 전, 남은 시간(hours)을 써서 현장을 수색하고 증인을 면담하고 증거를 '어떻게' 손에 넣을지 고른다

  visit    장소에 간다 (첫 방문만 시간이 든다)
  search   사진의 한 곳을 짚는다 → 단서 위치는 서버만 안다 (적중 · 근처 · 헛짚음)
  extra    (옛 화면 호환용 — 아무것도 깎지 않는다. 수색 횟수 제한은 없고 제한 시간만 남았다)
  acquire  찾은 증거의 확보 방법 — 적법 절차(시간) vs 지름길(위법 수집 → 법정에서 배제될 수 있음)
  ask      증인 면담 질문 (법정용 비밀은 여기서 털어놓지 않는다 — 누구를 소환할지 고르는 근거)
  finish   법정 출두: 소환할 증인을 고르고 → 증거 채택 절차 (위법 수집은 배제, 독립 출처를 찾았으면 채택)

법정에서는 courtroom_case() 가 '이 재판의 기록'만 남긴 사건 사본을 만든다
  남는 것: 처음부터 주어진 증거 + 조사로 확보해 채택된 증거 + 상대측이 제출한 증거(놓친 증거 중 상대에게 유리한 것)
           + 소환한 증인 + 그 증인이 털어놓을 수 있는 숨은 증거
  판사 · 상대측 · 채점 코드는 사본만 보므로 조사 단계를 몰라도 된다.
"""
import math
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from makgan_contract.models import LOCKED_TIMELINE_EVENT, Case, InvestigationClue, InvestigationLocation

from app.modes.single import hints
from app.modes.single.models import Admission, InvestigationState, LogEntry, Trial, TrialStatus
from app.platform.errors import GameError

PROBES_PER_VISIT = 6
EXTRA_PROBES = 4
EXTRA_HOURS = 2
#   지금 형식: 장소마다 수색 횟수 = 난이도별 기본(예전의 3배) — 단서가 많은 장소는 단서 수 × 3 + 여유 (최소 SIMPLE_PROBES, 최대 SIMPLE_PROBES_MAX)
#   예전엔 6/5/4/4/3 고정 — 단서 3개 · 숨은 단서는 도구로 한 번 더 짚어야 해서 어려움부터는 '단서 수 ≒ 기회' 였다
#   (테스터 피드백 2026-11-22: 수색 횟수가 너무 짜다). 마구 찍기는 제한 시간 · 상한이 막는다
SIMPLE_PROBES = {1: 18, 2: 15, 3: 12, 4: 12, 5: 9}  # 예전(6/5/4/4/3)의 3배 — 운영자 지시 2026-11-22 (어려울수록 적게 · 5 지옥)
SIMPLE_SLACK = {1: 9, 2: 6, 3: 3, 4: 3, 5: 0}       # 단서가 많은 장소: 단서마다 3번 + 이만큼
SIMPLE_PROBES_MAX = 24
SIMPLE_EXTRA_PROBES = 6                    # 다시 살펴보기 한 번에 늘어나는 수색 (장소마다 한 번 · 예전 2의 3배)
EXTRA_COST_SEC = 30                        # 다시 살펴보기가 깎는 조사 시간


def probes_for(case, loc=None) -> int:
    inv = case.investigation
    if not (inv and inv.hours == 0):
        return PROBES_PER_VISIT
    base = SIMPLE_PROBES.get(case.difficulty, 10)
    if loc is None:
        return base
    return min(SIMPLE_PROBES_MAX, max(base, len(loc.clues) * 3 + SIMPLE_SLACK.get(case.difficulty, 3)))
MIN_RADIUS = 3.2       # 사진 너비의 % — 손가락으로 눌러도 맞도록 (화면 PhotoInspector 의 최소 22px 와 비슷)
NEAR_FACTOR = 2.6      # 반경의 이 배수 안이면 '근처' (뜨거워진다)
# 쉬운 사건은 단서 반경을 넓힌다 (2026-11-22 이탈 분석: 외부 적중 18% · '근처' 15% · 방문자 75% 휴대폰)
#   사건 데이터의 반경은 대개 5% — 390px 휴대폰 사진에서 반지름 약 20px 로 손가락 터치 권장 크기(44pt → 반지름 22px)보다 작다
#   쉬움 ×1.4 (≈27px) · 보통 ×1.15 (≈22px) — 어려움부터는 그대로 (찾는 재미 · 난이도 차이 유지)
RADIUS_SCALE = {1: 1.4, 2: 1.15}
SIMPLE_LIMIT_SEC = 480 # 단순 흐름 현장 조사 기본 제한시간 (실제 시간)
GRACE_SEC = 3          # 네트워크 지연 여유


# ----------------------------------------------------------------------------- 시작
def start(case: Case, only_side: Optional[str] = None) -> InvestigationState:
    inv = case.investigation
    st = InvestigationState(hours_left=inv.hours,
                            started_at=datetime.now(timezone.utc).isoformat() if inv.hours == 0 else None)
    if only_side:
        st.only_side = only_side
    if inv.intro:
        _log(st, inv, inv.intro, "note")
    if only_side:
        # 내 편 증거만 — 잠긴(상대편) 단서가 열어 주던 장소 · 질문은 처음부터 연다 (내 손으로 찾을 수 없어 길이 막히지 않게)
        for _, c in inv.clues():
            if c.unlocks and side_blocked(case, st, c):
                _unlock(case, st, c.unlocks)
    return st


def _spent(st: InvestigationState, inv) -> int:
    return inv.hours - st.hours_left


def _log(st: InvestigationState, inv, text: str, kind: str = "note") -> None:
    st.log.append(LogEntry(at=_spent(st, inv), text=text, kind=kind))


# 현장 조사 시간을 넉넉하게 (예전 값이 너무 빠듯했다) — 사건에 저장된 예전 값 → 새 값. 새로 만드는 사건은 처음부터 새 값으로 저장
#   쉬움 7:00→10:00 · 보통 5:00→8:00 · 어려움 4:00→6:40 · 극악 3:00→5:30 · 지옥 2:30→4:30
_OLD_LIMITS = {420: 600, 300: 480, 240: 400, 180: 330, 150: 270}


def time_limit(inv) -> Optional[int]:
    if inv.hours != 0:
        return None
    limit = inv.time_limit_sec or SIMPLE_LIMIT_SEC
    return _OLD_LIMITS.get(limit, limit)


def time_left(st: InvestigationState, inv) -> Optional[int]:
    """단순 흐름의 남은 실제 시간(초) — 시간 제한이 없으면 None"""
    limit = time_limit(inv)
    if not limit or not st.started_at:
        return None
    spent = (datetime.now(timezone.utc) - datetime.fromisoformat(st.started_at)).total_seconds() + st.penalty_sec
    return max(0, int(limit - spent))


def _require_time(st: InvestigationState, inv) -> None:
    left = time_left(st, inv)
    if left is not None and left <= 0:
        limit = time_limit(inv)
        spent = (datetime.now(timezone.utc) - datetime.fromisoformat(st.started_at)).total_seconds() + st.penalty_sec
        if spent > limit + GRACE_SEC:
            raise GameError(409, "time_up", "현장 조사 시간이 끝났습니다 — 찾은 증거로 법정에 출두하세요")


def expired(st: InvestigationState, inv, clue: InvestigationClue) -> bool:
    return bool(clue.expires) and _spent(st, inv) >= clue.expires


def _spend(st: InvestigationState, hours: int, what: str, case: Optional[Case] = None) -> None:
    if case is not None and case.investigation and case.investigation.hours == 0:
        return                      # 단순 흐름 — 시간 제한 없음
    if hours > st.hours_left:
        raise GameError(409, "no_time", f"재판까지 남은 시간이 부족합니다 ({what}: {hours}시간 필요, {st.hours_left}시간 남음)")
    if case is None or not case.investigation:
        st.hours_left -= hours
        return
    inv = case.investigation
    before = [c for _, c in inv.clues() if c.expires and not expired(st, inv, c) and c.id not in st.clues]
    st.hours_left -= hours
    for loc, c in inv.clues():
        if c in before and expired(st, inv, c):
            # 시간이 흘러 흔적이 사라졌다 — 일지에만 남는다 (어디에 무엇이 있었는지는 말하지 않는다)
            if c.id in st.noticed:
                st.noticed.remove(c.id)
            _log(st, inv, f"「{loc.name}」 — {c.gone or '그곳에 남아 있던 흔적은 이제 사라졌을 것이다.'}", "gone")


# ----------------------------------------------------------------------------- 열림 여부
def location_open(case: Case, st: InvestigationState, loc: InvestigationLocation) -> bool:
    return not loc.locked or loc.id in st.unlocked


def topic_open(st: InvestigationState, topic) -> bool:
    return not topic.locked or topic.id in st.unlocked


def _spot(loc: InvestigationLocation, sid: str) -> Optional[dict]:
    return next((s for s in (getattr(loc.photo, "hotspots", None) or []) if isinstance(s, dict) and s.get("id") == sid), None)


def _unlock(case: Case, st: InvestigationState, ids: List[str]) -> List[str]:
    """열린 것의 이름 목록 (일지 · 화면 안내용)"""
    inv, names = case.investigation, []
    for u in ids:
        if u in st.unlocked:
            continue
        st.unlocked.append(u)
        loc = inv.location(u)
        if loc:
            names.append(f"장소 「{loc.name}」")
            continue
        hit = inv.topic(u)
        if hit:
            iv, t = hit
            w = case.witness(iv.witness_id)
            person = case.character(w.character_id) if w else None
            names.append(f"{person.name if person else '증인'}에게 물을 것 「{t.question}」")
    return names


# ----------------------------------------------------------------------------- 행동
def visit(case: Case, st: InvestigationState, location_id: str) -> dict:
    inv = case.investigation
    loc = inv.location(location_id or "")
    if not loc:
        raise GameError(404, "location_not_found", "없는 장소입니다")
    if not location_open(case, st, loc):
        raise GameError(409, "location_locked", f"아직 갈 수 없습니다 — {loc.locked}")
    _require_time(st, inv)
    first = loc.id not in st.probes
    if first:
        _spend(st, loc.hours, f"{loc.name} 방문", case)
        st.probes[loc.id] = probes_for(case, loc)
        _log(st, inv, f"「{loc.name}」에 도착했다.", "visit")
    st.location = loc.id
    return {"first": first, "hours": loc.hours if first else 0}


def extra(case: Case, st: InvestigationState, location_id: str) -> dict:
    """'다시 살펴보기' — 수색 횟수 제한이 없어져 더는 필요 없다. 옛 화면 캐시 호환을 위해 받기만 하고 시간 · 횟수를 깎지 않는다."""
    inv = case.investigation
    loc = inv.location(location_id or "")
    if not loc or loc.id not in st.probes:
        raise GameError(409, "not_visited", "먼저 그 장소에 가야 합니다")
    _require_time(st, inv)
    return {"probes": st.probes[loc.id]}


TOOL_HINT = {
    "search": "손으로 열거나 들춰 봐야 할 것 같다.",
    "light": "어두워서 안쪽이 보이지 않는다. 빛을 비춰 봐야 한다.",
    "uv": "눈에는 보이지 않는 흔적이 남아 있을지 모른다.",
}


def search(case: Case, st: InvestigationState, location_id: str, x: float, y: float, aspect: float,
           tool: str = "look") -> dict:
    """사진의 한 곳을 도구로 조사한다 → {hit: 단서 | None, suspicious: 수상한 점 | None, near, repeat, wrong}"""
    inv = case.investigation
    loc = inv.location(location_id or "")
    if not loc or loc.id not in st.probes:
        raise GameError(409, "not_visited", "먼저 그 장소에 가야 합니다")
    _require_time(st, inv)
    # NaN · 무한대 좌표는 어떤 거리 비교도 거짓 → 아래 '헛짚음' 판정을 건너뛰어 첫 단서를 공짜로 찾게 된다 (API 는 0~100 으로 막지만 함수도 스스로 막는다)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise GameError(400, "bad_probe", "짚은 위치가 올바르지 않습니다")
    aspect = aspect if aspect and math.isfinite(aspect) and 0.2 < aspect < 5 else 4 / 3
    best: Optional[Tuple[float, dict, InvestigationClue]] = None
    locked: Optional[Tuple[float, dict, InvestigationClue]] = None   # 내 편 증거만 — 짚은 곳이 상대편 증거 자리 (자물쇠)
    scale = RADIUS_SCALE.get(case.difficulty, 1.0)
    for c in loc.clues:
        s = _spot(loc, c.id)
        if not s or (expired(st, inv, c) and c.id not in st.clues):
            continue
        try:
            d = math.hypot(float(s["x"]) - x, (float(s["y"]) - y) / aspect)
            r = max(float(s.get("r") or 5), MIN_RADIUS) * scale
        except (KeyError, TypeError, ValueError):
            continue                # 좌표가 깨진 조사 포인트 (검증에서 걸러지지만 수색 전체가 500 이 되지 않게)
        if not math.isfinite(d):
            continue
        if side_blocked(case, st, c):
            # 상대편 증거 — 내 손으로는 확보할 수 없다 (사진에 자물쇠로 보인다 · 적중 · '근처' 판정에도 넣지 않는다)
            if d / r <= 1 and (locked is None or d / r < locked[0]):
                locked = (d / r, s, c)
            continue
        if best is None or d / r < best[0]:
            best = (d / r, s, c)
    if locked and (not best or best[0] > 1 or locked[0] < best[0]):
        return {"hit": None, "near": False, "repeat": False, "locked": press_lock(case, st, loc, locked[2])}
    if best and best[0] <= 1 and best[2].id in st.clues:
        clue = best[2]
        if tool == "uv" and clue.planted and clue.id not in st.exposed:
            # 심어 둔 가짜를 감식등으로 다시 본다 — 조작을 간파 (수색 1회)
            st.exposed.append(clue.id)
            hints.note_progress(st, loc.id)
            if clue.id in st.pending:
                st.pending.remove(clue.id)
            if clue.evidence_id in st.evidence:           # 이미 챙겼다면 — 가짜인 걸 알았으니 내지 않는다
                st.evidence.remove(clue.evidence_id)
                if clue.evidence_id in st.tainted:
                    st.tainted.remove(clue.evidence_id)
            _log(st, inv, f"조작의 흔적 — {clue.tell or '누군가 사건 뒤에 이것을 여기 갖다 놓았다.'}", "moral")
            _unlock(case, st, clue.unlocks)
            return {"hit": clue_view(case, st, loc, clue), "near": False, "repeat": False, "exposed": True}
        return {"hit": clue_view(case, st, loc, clue), "near": False, "repeat": True}   # 이미 찾은 단서를 다시 짚음 — 공짜
    # 수색 횟수 제한 없음 (운영자 지시 2026-11-23) — 마구 찍기 남용은 제한 시간(_require_time) · 게이트웨이 호출 제한이 막는다
    if not best or best[0] > 1:
        near = bool(best and best[0] <= NEAR_FACTOR and best[2].id not in st.clues)
        st.misses.setdefault(loc.id, []).append([round(x, 1), round(y, 1)])
        st.misses[loc.id] = st.misses[loc.id][-12:]
        hints.note_miss(st, loc.id)
        return {"hit": None, "near": near, "repeat": False}
    clue = best[2]
    if clue.tool != "look" and tool != clue.tool:
        # 숨겨진 단서 — 겉으로 보이는 수상한 점만. 알맞은 도구로 다시 조사해야 드러난다
        wrong = clue.id in st.noticed
        if wrong:
            hints.note_miss(st, loc.id)          # 도구가 또 틀렸다 — 막힌 것으로 센다
        else:
            hints.note_progress(st, loc.id)
            st.noticed.append(clue.id)
            _log(st, inv, f"수상한 점 — {clue.surface or (_spot(loc, clue.id) or {}).get('label', '')}", "note")
        return {"hit": None, "near": False, "repeat": False, "wrong": wrong,
                "suspicious": suspicious_view(loc, clue, hint=wrong)}
    if clue.id in st.noticed:
        st.noticed.remove(clue.id)
    hints.note_progress(st, loc.id)
    found = discover(case, st, loc, clue)
    return {"hit": clue_view(case, st, loc, clue), "near": False, "repeat": False, "tool": tool, **found}


def suspicious_view(loc: InvestigationLocation, clue: InvestigationClue, hint: bool = True) -> dict:
    s = _spot(loc, clue.id) or {}
    return {"id": clue.id, "locationId": loc.id, "surface": clue.surface or s.get("label", ""),
            "label": s.get("label", ""), "x": s.get("x"), "y": s.get("y"), "r": s.get("r"),
            "hint": TOOL_HINT.get(clue.tool) if hint else None}


def discover(case: Case, st: InvestigationState, loc: InvestigationLocation, clue: InvestigationClue) -> dict:
    inv = case.investigation
    st.clues.append(clue.id)
    spot = _spot(loc, clue.id) or {}
    _log(st, inv, f"단서 발견 — {clue.reveal or spot.get('label', clue.id)}: {spot.get('note', '')}".strip(), "clue")
    opened = _unlock(case, st, clue.unlocks)
    for name in opened:
        _log(st, inv, f"새로운 실마리 — {name}", "lead")
    if clue.moral and not st.moral:
        st.moral = True
        _log(st, inv, "이 사건에는 기록에 없는 사정이 있다. 법만으로는 끝나지 않을 것 같다.", "moral")
    collected = None
    if clue.evidence_id and side_blocked(case, st, clue):
        pass                        # 내 편 증거만 — 상대편 증거는 확보하지 않는다 (search 가 먼저 막지만 한 번 더)
    elif clue.evidence_id:
        if clue.acquire:
            st.pending.append(clue.id)
        else:
            collected = _collect(case, st, clue.evidence_id, legal=True)
    return {"opened": opened, "collected": collected, "moral": clue.moral}


# ----------------------------------------------------------------------------- 내 편 증거만 (개편 확정 2 · revamp.py)
def side_blocked(case: Case, st: InvestigationState, clue: InvestigationClue) -> bool:
    """상대편에 유리한 증거로 이어지는 단서인가 (내 편 · 중립만 확보). 지금 규칙(only_side 없음)이면 늘 False.
    심어 둔 가짜는 잠그지 않는다 — 상대도 법정에 내지 않으므로('상대가 낼 것' 이 거짓이 된다). 지금처럼 찾고 감식등으로 가려낸다"""
    if not st.only_side or not clue.evidence_id or clue.planted:
        return False
    e = case.evidence_by_id(clue.evidence_id)
    return bool(e) and e.favors not in (st.only_side, "neutral")


def lock_view(case: Case, st: InvestigationState, loc: InvestigationLocation, clue: InvestigationClue) -> dict:
    """사진 위 자물쇠 — 자리 · 증거 이름 · 내가 받아칠 말(사건 데이터의 내 편 주장 문장). 설명 · 사진은 법정에서"""
    s = _spot(loc, clue.id) or {}
    e = case.evidence_by_id(clue.evidence_id) if clue.evidence_id else None
    return {"id": clue.id, "locationId": loc.id, "x": s.get("x"), "y": s.get("y"), "r": s.get("r"),
            "evidence": {"id": e.id, "name": e.name} if e else None,
            "retort": (e.claims.get(st.only_side) or "") if e else "",
            "seen": clue.id in st.locks_seen}


def press_lock(case: Case, st: InvestigationState, loc: InvestigationLocation, clue: InvestigationClue) -> dict:
    """자물쇠를 눌렀다 — 처음이면 first (화면의 조수 한 줄 · 지표). 그 단서가 알려 주던 사건의 이면은 여기서 안다"""
    first = clue.id not in st.locks_seen
    if first:
        st.locks_seen.append(clue.id)
        e = case.evidence_by_id(clue.evidence_id)
        _log(st, case.investigation, f"상대가 법정에서 낼 증거 — 「{e.name if e else clue.id}」", "note")
        if clue.moral and not st.moral:
            st.moral = True
            _log(st, case.investigation, "이 사건에는 기록에 없는 사정이 있다. 법만으로는 끝나지 않을 것 같다.", "moral")
    return {**lock_view(case, st, loc, clue), "first": first}


def side_locks(case: Case, st: InvestigationState) -> List[dict]:
    """현장에서 잠긴 상대 증거 — [{id(증거), name}] (단서 순서 · 같은 증거는 한 번)"""
    out, seen = [], set()
    if not st.only_side or not case.investigation:
        return out
    for _, c in case.investigation.clues():
        if side_blocked(case, st, c) and c.evidence_id not in seen:
            seen.add(c.evidence_id)
            e = case.evidence_by_id(c.evidence_id)
            out.append({"id": c.evidence_id, "name": e.name if e else c.evidence_id})
    return out


def side_findable(case: Case, st: InvestigationState) -> int:
    """이 재판에서 내가 찾을 수 있는 단서 수 (자물쇠 제외 · 심어 둔 가짜 포함)"""
    return sum(1 for _, c in case.investigation.clues() if not side_blocked(case, st, c)) if case.investigation else 0


def _collect(case: Case, st: InvestigationState, eid: str, *, legal: bool) -> dict:
    e = case.evidence_by_id(eid)
    if eid not in st.evidence:
        st.evidence.append(eid)
    if not legal and eid not in st.tainted:
        st.tainted.append(eid)
    _log(st, case.investigation, f"증거 확보 — [{eid}] {e.name}" + ("" if legal else " (위법 수집: 법정에서 문제가 될 수 있다)"),
         "evidence" if legal else "tainted")
    return {**e.dump(), "tainted": not legal}


def acquire(case: Case, st: InvestigationState, clue_id: str, option_id: str) -> dict:
    inv = case.investigation
    if clue_id not in st.pending:
        raise GameError(409, "nothing_to_acquire", "확보를 기다리는 증거가 아닙니다")
    clue = inv.clue(clue_id)
    opt = next((o for o in clue.acquire if o.id == option_id), None)
    if not opt:
        raise GameError(400, "option_not_found", "없는 확보 방법입니다")
    _spend(st, opt.hours, opt.label, case)
    st.pending.remove(clue_id)
    _log(st, inv, f"「{opt.label}」" + (f" — {opt.hours}시간이 걸렸다." if opt.hours else " — 순식간이었다."),
         "note" if opt.legal else "tainted")
    return {"collected": _collect(case, st, clue.evidence_id, legal=opt.legal), "legal": opt.legal}


def ask(case: Case, st: InvestigationState, witness_id: str, topic_id: str) -> dict:
    inv = case.investigation
    iv = inv.interview(witness_id or "")
    topic = next((t for t in iv.topics if t.id == topic_id), None) if iv else None
    if not topic:
        raise GameError(404, "topic_not_found", "없는 질문입니다")
    if not topic_open(st, topic):
        raise GameError(409, "topic_locked", "아직 물어볼 근거가 없습니다 — 다른 단서를 먼저 찾으세요")
    if topic.id in st.topics:
        raise GameError(409, "already_asked", "이미 물어본 질문입니다")
    w = case.witness(iv.witness_id)
    person = case.character(w.character_id) if w else None
    name = person.name if person else "증인"
    first = not any(t.id in st.topics for t in iv.topics)
    _spend(st, topic.hours, f"{name} 면담", case)
    st.topics.append(topic.id)
    if first:
        _log(st, inv, f"{name}을(를) 만났다. 증언 요지: {iv.knows}", "interview")
    _log(st, inv, f"{name} — 「{topic.question}」", "interview")
    opened = _unlock(case, st, topic.unlocks)
    for n in opened:
        _log(st, inv, f"새로운 실마리 — {n}", "lead")
    if topic.moral and not st.moral:
        st.moral = True
        _log(st, inv, "이 사건에는 기록에 없는 사정이 있다. 법만으로는 끝나지 않을 것 같다.", "moral")
    return {"answer": topic.answer, "opened": opened, "moral": topic.moral, "first": first}


# ----------------------------------------------------------------------------- 출두 (조사 종료)
def finish(case: Case, st: InvestigationState, role: str, subpoena: List[str]) -> List[Admission]:
    inv = case.investigation
    valid = {w.id for w in case.witnesses}
    picked = list(dict.fromkeys(w for w in subpoena if w in valid))
    if not inv.interviews:          # 단순 흐름 — 면담 · 소환 선택 없이 증인 전원이 법정에
        picked = [w.id for w in case.witnesses]
    elif len(picked) > inv.max_subpoena:
        raise GameError(400, "too_many_witnesses", f"증인은 {inv.max_subpoena}명까지 소환할 수 있습니다")
    st.subpoena = picked
    opponent = "defense" if role == "prosecution" else "prosecution"
    cured = {eid for cid in st.clues if (c := inv.clue(cid)) for eid in c.cures}
    planted = {c.evidence_id for _, c in inv.clues() if c.planted and c.evidence_id}
    out = []
    for eid in st.evidence:
        if eid in planted:
            out.append(Admission(evidence_id=eid, status="planted",
                                 note="사건 뒤에 누군가 현장에 갖다 놓은 것 — 조작된 증거로 드러나 배제됩니다."))
        elif eid in st.tainted:
            if eid in cured:
                out.append(Admission(evidence_id=eid, status="cured",
                                     note="위법하게 수집됐지만, 같은 사실을 독립된 출처로도 확인해 증거능력이 인정됩니다."))
            else:
                out.append(Admission(evidence_id=eid, status="excluded",
                                     note="적법한 절차 없이 수집된 증거 — 위법수집증거 배제법칙에 따라 증거능력이 없습니다."))
        else:
            out.append(Admission(evidence_id=eid, status="admitted"))
    for eid in inv.evidence_ids():
        e = case.evidence_by_id(eid)
        if eid not in st.evidence and eid not in planted and e and e.favors == opponent:
            # 상대측 제출 — 지금 규칙: 내가 찾지 못한 상대편 증거 · 내 편 증거만: 상대편 증거 전부 (현장에서 잠겨 있던 것)
            out.append(Admission(evidence_id=eid, status="opponent",
                                 note="현장에서 잠겨 있던 상대측 증거 — 상대측이 법정에 제출했습니다." if st.only_side
                                 else "당신이 찾지 못한 증거 — 상대측이 따로 확보해 제출했습니다."))
    st.admission = out
    st.location = None
    _log(st, inv, "조사를 마치고 법정으로 향했다." + (f" 소환한 증인 {len(picked)}명." if picked else " 소환한 증인 없음."), "note")
    return out


# ----------------------------------------------------------------------------- 법정 기록
def admitted_ids(st: InvestigationState) -> set:
    return {a.evidence_id for a in st.admission if a.status in ("admitted", "cured", "opponent")}


def excluded_ids(st: Optional[InvestigationState]) -> set:
    return {a.evidence_id for a in st.admission if a.status in ("excluded", "planted")} if st else set()


def courtroom_case(case: Case, trial: Trial) -> Case:
    """이 재판의 법정 기록만 남긴 사건 사본 (조사 단계가 없거나 아직 조사 중이면 원본)"""
    st = trial.investigation
    if not st or not case.investigation or trial.status == TrialStatus.INVESTIGATING:
        return case
    found_ids = case.investigation_evidence()
    admitted = admitted_ids(st)
    witnesses = [w for w in case.witnesses if w.id in st.subpoena]
    reachable = ({s.unlocks for w in witnesses for s in w.secrets if s.unlocks}
                 | {s.unlocks for w in witnesses for s in w.testimony if s.unlocks})   # 거짓 증언을 깨서 여는 증거
    evidence = [e for e in case.evidence
                if (e.hidden and e.id in reachable) or (not e.hidden and (e.id not in found_ids or e.id in admitted))]
    keep = {e.id for e in evidence}
    hidden_all = {e.id for e in case.evidence if e.hidden}
    timeline = []
    for t in case.timeline:
        if t.evidence_id and t.evidence_id not in keep:
            # 법정에 오르지 못한 숨은 증거의 일은 끝까지 가린다 (비밀이 경위로 새지 않게)
            update = {"evidence_id": None}
            if t.evidence_id in hidden_all:
                update["event"] = LOCKED_TIMELINE_EVENT
            t = t.model_copy(update=update)
        timeline.append(t)
    return case.model_copy(update={"evidence": evidence, "witnesses": witnesses, "timeline": timeline})


# ----------------------------------------------------------------------------- 화면
def clue_view(case: Case, st: InvestigationState, loc: InvestigationLocation, clue: InvestigationClue) -> dict:
    s = _spot(loc, clue.id) or {}
    e = case.evidence_by_id(clue.evidence_id) if clue.evidence_id else None
    view = {"id": clue.id, "locationId": loc.id, "label": s.get("label", ""), "note": s.get("note", ""),
            "x": s.get("x"), "y": s.get("y"), "r": s.get("r"), "moral": clue.moral,
            "tool": clue.tool, "surface": clue.surface or None, "reveal": clue.reveal or None,
            "exposed": clue.id in st.exposed}
    if clue.id in st.exposed:
        view["tell"] = clue.tell or "누군가 사건 뒤에 이것을 여기 갖다 놓았다."
    if e:
        view["evidence"] = {"id": e.id, "name": e.name, "description": e.description,
                            "media": e.media.dump() if e.media else None}
        view["pending"] = clue.id in st.pending
        view["collected"] = e.id in st.evidence
        view["tainted"] = e.id in st.tainted
        if clue.id in st.pending:
            view["options"] = [o.dump() for o in clue.acquire]
    return view


def public_state(case: Case, trial: Trial) -> dict:
    """조사 화면이 그리는 전부 — 찾은 것만 보이고, 단서 좌표 · 답 · 증거 연결은 찾은 뒤에만"""
    inv, st = case.investigation, trial.investigation
    locations = []
    for loc in inv.locations:
        photo = loc.photo.dump()
        photo.pop("hotspots", None)
        photo.pop("prompt", None)
        found = [clue_view(case, st, loc, c) for c in loc.clues if c.id in st.clues]
        locations.append({
            "id": loc.id, "name": loc.name, "description": loc.description, "hours": loc.hours, "photo": photo,
            "open": location_open(case, st, loc), "lockReason": None if location_open(case, st, loc) else loc.locked,
            "visited": loc.id in st.probes, "probesLeft": st.probes.get(loc.id, 0), "unlimitedProbes": True, "extraUsed": loc.id in st.extras,
            "clueTotal": len(loc.clues), "clues": found, "misses": st.misses.get(loc.id, []),
            "suspicious": [suspicious_view(loc, c, hint=False) for c in loc.clues if c.id in st.noticed],
            # 사라지는 흔적: 아직 남은 것의 최소 남은 시간 (무엇인지 · 어디인지는 말하지 않는다) · 이미 사라진 수
            "fadingIn": min((c.expires - _spent(st, inv) for c in loc.clues
                             if c.expires and c.id not in st.clues and not expired(st, inv, c)), default=None),
            "lost": sum(1 for c in loc.clues if c.id not in st.clues and expired(st, inv, c)),
            **hints.location_view(case, st, loc),
        })
        if st.only_side:     # 내 편 증거만 — 사진 위 자물쇠(처음부터 보임) · 이 현장에서 내가 찾을 수 있는 단서 수
            locations[-1]["locks"] = [lock_view(case, st, loc, c) for c in loc.clues if side_blocked(case, st, c)]
            locations[-1]["mineTotal"] = sum(1 for c in loc.clues if not side_blocked(case, st, c))
    interviews = []
    for iv in inv.interviews:
        w = case.witness(iv.witness_id)
        met = any(t.id in st.topics for t in iv.topics)
        interviews.append({
            "witnessId": iv.witness_id, "characterId": w.character_id if w else None, "greeting": iv.greeting,
            "met": met, "knows": iv.knows if met else None,
            "topics": [{"id": t.id, "question": t.question, "hours": t.hours, "asked": t.id in st.topics,
                        "answer": t.answer if t.id in st.topics else None, "open": topic_open(st, t)}
                       for t in iv.topics if topic_open(st, t) or t.id in st.topics],
            "hiddenTopics": sum(1 for t in iv.topics if not topic_open(st, t)),
        })
    pending = []
    for cid in st.pending:
        for loc, c in inv.clues():
            if c.id == cid:
                pending.append(clue_view(case, st, loc, c))
    collected = []
    for eid in st.evidence:
        e = case.evidence_by_id(eid)
        if e:
            collected.append({**e.dump(), "tainted": eid in st.tainted})
    extra = {}
    if st.only_side:
        locked = side_locks(case, st)
        extra["side"] = {"on": True, "side": st.only_side, "locked": locked, "lockedCount": len(locked),
                         "mineTotal": side_findable(case, st), "locksSeen": len(st.locks_seen)}
    return {
        **extra,
        "hoursTotal": inv.hours, "hoursLeft": st.hours_left, "intro": inv.intro, "location": st.location,
        "locations": locations, "interviews": interviews, "evidence": collected, "pending": pending,
        "clueCount": len(st.clues), "clueTotal": sum(len(loc.clues) for loc in inv.locations),
        "evidenceTotal": len(inv.evidence_ids()), "moral": st.moral,
        "log": [x.dump() for x in st.log[-60:]], "maxSubpoena": inv.max_subpoena, "subpoena": st.subpoena,
        "admission": [a.dump() for a in st.admission],
        "unlimitedProbes": True, "probesPerVisit": probes_for(case), "extraHours": EXTRA_HOURS,
        "extraProbes": SIMPLE_EXTRA_PROBES if inv.hours == 0 else EXTRA_PROBES, "extraCostSec": EXTRA_COST_SEC,
        "timeLimitSec": time_limit(inv), "timeLeftSec": time_left(st, inv),
        **hints.public(case, st, trial.role),
    }
