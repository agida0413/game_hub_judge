"""
현장 조사 '형사의 감' — 허탕이 쌓이면 이야기 속 조수가 묘사로 방향을 짚어 준다 (AI 호출 없음 · 사건 데이터에서 규칙으로)

  장소마다 연속 허탕(st.dry)을 센다 — 단서 · 수상한 점을 찾으면 0 으로, 힌트를 들어도 0 으로 (다음 힌트는 또 막혀야)
  문턱(HINT_AFTER)을 넘으면 화면에 조수가 나서고, 플레이어가 눌러야 듣는다 (들을지는 플레이어가 고른다)
    1단계  막연하게 — 사진의 어느 쪽(왼쪽 아래 · 한가운데 …)과 감각 ("그늘진 틈이 있다" · "닦인 자리가 있다")
    2단계  구체적으로 — 사진에 보이는 물건(hotspot label) · 숨겨진 단서는 겉의 수상한 점(surface) + 알맞은 도구
  좌표 · 정답(reveal · 증거 이름)은 말하지 않는다. 숨겨진 단서의 label 은 속에 든 것을 말해 버리므로 쓰지 않는다.
  난이도별로 문턱 · 횟수 · 최대 단계가 다르다 — 어려울수록 늦게 · 적게 · 막연하게만.
  들은 힌트 수(st.hints_used)는 조사 성과 점수에서 조금 깎인다 (scoring.HINT_COST).
"""
from typing import List, Optional

from makgan_contract.models import Case, InvestigationClue, InvestigationLocation

from app.modes.single.models import InvestigationState
from app.platform.errors import GameError

HINT_AFTER = {1: 3, 2: 4, 3: 5, 4: 8, 5: 8}      # 같은 장소 연속 허탕 몇 번 뒤에 조수가 나서는가
HINT_MAX = {1: 3, 2: 3, 3: 2, 4: 2, 5: 1}        # 재판 하나에서 들을 수 있는 힌트 수
HINT_LEVELS = {1: 2, 2: 2, 3: 2, 4: 1, 5: 1}     # 한 단서에 대해 어디까지 (1 막연 · 2 구체) — 극악 · 지옥은 막연하게만
NOTES_KEPT = 3                                   # 장소마다 화면에 다시 보여 줄 최근 힌트

SENSE = {      # 1단계 — 도구가 아니라 '무엇이 느껴지는가'로
    "look": "눈에 걸리는 게 하나 있던데요",
    "search": "열어 보거나 들춰 볼 만한 데가 있어 보여요",
    "light": "유난히 그늘진 틈이 있어요. 안쪽이 안 보이네요",
    "uv": "이상하게 깨끗이 닦인 자리가 있어요",
}
TOOL_ADVICE = {  # 2단계 — 숨겨진 단서에 맞는 손놀림
    "search": "손으로 직접 열고 들춰 보시죠.",
    "light": "손전등을 비춰 보시죠.",
    "uv": "감식등을 대 보면 뭔가 나올 겁니다.",
    "look": "가까이 들여다보시죠.",
}
OPENERS = {
    "dark": ["…저기요.", "(목소리를 낮추며)", "…아까부터 마음에 걸리는 게."],
    "light": ["어, 혹시요?", "제 촉이 맞다면요,", "에이, 설마 했는데요."],
    "plain": ["잠깐만요.", "제 생각엔요,", "혹시 모르니까요."],
}
DARK_TONES = {"horror", "thriller", "sad"}
LIGHT_TONES = {"humorous", "absurd"}


def _diff(case: Case) -> int:
    return case.difficulty if case.difficulty in HINT_AFTER else 3


def assistant(case: Case, role: str) -> dict:
    """사건 톤 · 내 역할에 맞는 동행 — 검사 쪽은 수사관, 변호 · 원고 대리인은 사무장, 공포 사건은 현장을 지키던 순경"""
    if case.tone == "horror":
        return {"name": "윤 순경", "title": "현장을 지키던 경관"}
    if role == "prosecution" and "검" in (case.side_label("prosecution") or "검사"):
        return {"name": "오 수사관", "title": "동행한 수사관"}
    return {"name": "한 사무장", "title": "사무소 사무장"}


def _region(spot: dict) -> str:
    """사진의 어느 쪽 — 3×3 칸을 말로만 (좌표는 주지 않는다)"""
    try:
        x, y = float(spot.get("x")), float(spot.get("y"))
    except (TypeError, ValueError):
        return "이 근처"
    h = "왼쪽" if x < 34 else "오른쪽" if x > 66 else ""
    v = "위쪽" if y < 34 else "아래쪽" if y > 66 else ""
    if h and v:
        return f"{h} {v[:-1]}"          # '왼쪽 아래'
    return h or v or "한가운데"


def _spot(loc: InvestigationLocation, cid: str) -> Optional[dict]:
    return next((s for s in (getattr(loc.photo, "hotspots", None) or []) if isinstance(s, dict) and s.get("id") == cid), None)


def _candidates(case: Case, st: InvestigationState, loc: InvestigationLocation) -> List[InvestigationClue]:
    """힌트를 줄 수 있는 단서 — 아직 못 찾았고, 사라지지 않았고, 심어 둔 가짜가 아니고, 더 말해 줄 단계가 남은 것"""
    from app.modes.single.investigation import expired, side_blocked
    top = HINT_LEVELS[_diff(case)]
    out = [c for c in loc.clues
           if c.id not in st.clues and not c.planted and not expired(st, case.investigation, c)
           and _spot(loc, c.id) and st.hinted.get(c.id, 0) < top
           and not side_blocked(case, st, c)]      # 내 편 증거만 — 잠긴(상대편) 단서는 이미 자물쇠로 보인다 (힌트가 늘 내가 찾을 수 있는 곳을 가리키게)
    # 이미 수상한 점을 알아챈 것 → 이미 한 번 짚어 준 것 → 사건에 적힌 순서
    return sorted(out, key=lambda c: (c.id not in st.noticed, -st.hinted.get(c.id, 0), loc.clues.index(c)))


def left(case: Case, st: InvestigationState) -> int:
    return max(0, HINT_MAX[_diff(case)] - st.hints_used)


def ready(case: Case, st: InvestigationState, loc: InvestigationLocation) -> bool:
    return (loc.id in st.probes and left(case, st) > 0 and st.dry.get(loc.id, 0) >= HINT_AFTER[_diff(case)]
            and bool(_candidates(case, st, loc)))


def note_miss(st: InvestigationState, loc_id: str) -> None:
    st.dry[loc_id] = st.dry.get(loc_id, 0) + 1


def note_progress(st: InvestigationState, loc_id: str) -> None:
    st.dry[loc_id] = 0


def _text(case: Case, st: InvestigationState, loc: InvestigationLocation, clue: InvestigationClue, level: int) -> str:
    spot = _spot(loc, clue.id) or {}
    where = _region(spot)
    if clue.id in st.noticed and clue.tool != "look":
        # 수상한 점은 이미 봤다 — 막힌 건 '어떻게'다
        what = clue.surface or "그 수상한 곳"
        return f"「{what}」 말인데요, 눈으로만 봐서는 안 될 것 같습니다. {TOOL_ADVICE.get(clue.tool, '')}".strip()
    if level <= 1:
        return f"사진 {where} 어딘가… {SENSE.get(clue.tool, SENSE['look'])}."
    if clue.tool == "look":
        thing = spot.get("label") or "그 물건"
        return f"{where} 쪽 「{thing}」, 저걸 한 번 자세히 보시죠."
    if clue.surface:
        return f"{where} 쪽 — {clue.surface}. 저게 아무래도 수상합니다. {TOOL_ADVICE.get(clue.tool, '')}".strip()
    return f"{where} 쪽이 아무래도 수상합니다. {TOOL_ADVICE.get(clue.tool, '')}".strip()


def give(case: Case, st: InvestigationState, location_id: str, role: str) -> dict:
    """조수에게 듣는다 — 한 번에 한 단계 · 한 단서"""
    from app.modes.single.investigation import _log, _require_time
    inv = case.investigation
    loc = inv.location(location_id or "")
    if not loc or loc.id not in st.probes:
        raise GameError(409, "not_visited", "먼저 그 장소에 가야 합니다")
    _require_time(st, inv)
    if left(case, st) <= 0:
        raise GameError(409, "no_hints", "조수도 더는 짚이는 게 없답니다 — 스스로 찾아보세요")
    if not ready(case, st, loc):
        raise GameError(409, "hint_not_ready", "조수는 아직 지켜보고 있습니다 — 조금 더 둘러보세요")
    clue = _candidates(case, st, loc)[0]
    noticed = clue.id in st.noticed and clue.tool != "look"
    level = HINT_LEVELS[_diff(case)] if noticed else st.hinted.get(clue.id, 0) + 1
    st.hinted[clue.id] = level
    st.hints_used += 1
    st.dry[loc.id] = 0
    who = assistant(case, role)
    group = "dark" if case.tone in DARK_TONES else "light" if case.tone in LIGHT_TONES else "plain"
    opener = OPENERS[group][(st.hints_used - 1) % len(OPENERS[group])]
    text = f"{opener} {_text(case, st, loc, clue, level)}"
    notes = st.hint_notes.setdefault(loc.id, [])
    notes.append(text)
    st.hint_notes[loc.id] = notes[-NOTES_KEPT:]
    _log(st, inv, f"{who['name']} — {text}", "hint")
    return {"hint": {"speaker": who["name"], "title": who["title"], "text": text, "level": level,
                     "left": left(case, st)}}


def location_view(case: Case, st: InvestigationState, loc: InvestigationLocation) -> dict:
    return {"hintReady": ready(case, st, loc), "hints": list(st.hint_notes.get(loc.id, []))}


def public(case: Case, st: InvestigationState, role: str) -> dict:
    d = _diff(case)
    return {"assistant": assistant(case, role), "hintsLeft": left(case, st), "hintsMax": HINT_MAX[d],
            "hintsUsed": st.hints_used, "hintAfter": HINT_AFTER[d]}
