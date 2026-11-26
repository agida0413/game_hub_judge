"""현장 조사 '형사의 감' — 허탕이 쌓이면 조수가 묘사로 방향을 짚는다 (규칙 · AI 호출 없음) + 쉬운 사건 반경"""
import re

import pytest
from tests.fastclient import FastClient as TestClient

from makgan_contract.models import Case
from makgan_contract.seeds import story_example
from app.catalog.memory import MemoryCaseCatalog
from app.core.config import Settings
from app.main import create_app
from app.modes.single import hints, investigation as inv_mod
from app.modes.single.judge import scoring
from app.modes.single.store_memory import MemorySingleStore

PLAYER = "player_hint_0001"


def story(**update) -> Case:
    case = Case.model_validate(story_example())
    return case.model_copy(update=update) if update else case


def fresh(case: Case, loc_id: str = "L1"):
    st = inv_mod.start(case)
    inv_mod.visit(case, st, loc_id)
    return st


def miss(case, st, n, loc_id="L1"):
    for _ in range(n):
        r = inv_mod.search(case, st, loc_id, 2, 2, 16 / 9)     # 사진 귀퉁이 — 단서가 없는 곳
        assert r["hit"] is None and not r.get("suspicious")


# ----------------------------------------------------------------------------- 단계 · 문턱
def test_hint_waits_for_misses_then_goes_vague_to_concrete():
    case = story()                                   # 보통(2) — 4번 허탕 뒤 · 2단계까지
    st = fresh(case)
    loc = case.investigation.location("L1")
    after = hints.HINT_AFTER[2]
    miss(case, st, after - 1)
    assert not hints.ready(case, st, loc)
    with pytest.raises(Exception) as e:
        hints.give(case, st, "L1", "defense")
    assert getattr(e.value, "code", "") == "hint_not_ready"
    miss(case, st, 1)
    assert hints.ready(case, st, loc)

    first = hints.give(case, st, "L1", "defense")["hint"]
    assert first["level"] == 1 and first["speaker"] == "한 사무장"
    clue = loc.clues[0]
    spot = next(s for s in loc.photo.hotspots if s["id"] == clue.id)
    # 1단계: 방향(말) + 감각만 — 좌표 숫자 · 물건 이름 · 드러날 내용은 없다
    assert hints._region(spot) in first["text"] and hints.SENSE[clue.tool] in first["text"]
    assert not re.search(r"\d", first["text"])
    assert spot["label"] not in first["text"] and clue.surface not in first["text"] and clue.reveal not in first["text"]
    assert not hints.ready(case, st, loc)            # 들으면 다시 막혀야 다음 힌트

    miss(case, st, after)
    second = hints.give(case, st, "L1", "defense")["hint"]
    assert second["level"] == 2 and clue.surface in second["text"] and hints.TOOL_ADVICE["search"] in second["text"]
    assert clue.reveal not in second["text"]
    assert st.hints_used == 2 and st.hint_notes["L1"][-1].endswith(second["text"].split(" ", 1)[1])
    assert any(e.kind == "hint" for e in st.log)


def test_hint_limit_and_progress_resets_streak():
    case = story()
    st = fresh(case)
    loc = case.investigation.location("L1")
    miss(case, st, 3)
    spot = next(s for s in loc.photo.hotspots if s["id"] == "C1")
    inv_mod.search(case, st, "L1", spot["x"], spot["y"], 16 / 9, "look")   # 수상한 점을 알아챔 = 진전
    assert st.dry["L1"] == 0
    for _ in range(hints.HINT_MAX[2]):
        st.probes["L1"] = 30
        miss(case, st, hints.HINT_AFTER[2])
        hints.give(case, st, "L1", "defense")
    assert hints.left(case, st) == 0
    miss(case, st, hints.HINT_AFTER[2])
    assert not hints.ready(case, st, loc)
    with pytest.raises(Exception) as e:
        hints.give(case, st, "L1", "defense")
    assert getattr(e.value, "code", "") == "no_hints"


def test_noticed_hidden_clue_gets_tool_advice():
    case = story()
    st = fresh(case, "L2")
    loc = case.investigation.location("L2")
    c3 = next(c for c in loc.clues if c.tool == "light")
    spot = next(s for s in loc.photo.hotspots if s["id"] == c3.id)
    r = inv_mod.search(case, st, "L2", spot["x"], spot["y"], 16 / 9, "look")
    assert r["suspicious"]
    miss(case, st, hints.HINT_AFTER[2], "L2")
    h = hints.give(case, st, "L2", "prosecution")["hint"]
    assert h["speaker"] == "오 수사관" and hints.TOOL_ADVICE["light"] in h["text"] and c3.reveal not in h["text"]


def test_hard_cases_hint_later_and_vaguely_only():
    case = story(difficulty=4)
    st = fresh(case)
    loc = case.investigation.location("L1")
    st.probes["L1"] = 40
    miss(case, st, hints.HINT_AFTER[4] - 1)
    assert not hints.ready(case, st, loc)
    miss(case, st, 1)
    first = hints.give(case, st, "L1", "defense")["hint"]
    assert first["level"] == 1
    miss(case, st, hints.HINT_AFTER[4])
    second = hints.give(case, st, "L1", "defense")["hint"]
    assert second["level"] == 1                      # 다른 단서의 막연한 힌트 — 구체적으로는 말하지 않는다
    assert all(v == 1 for v in st.hinted.values()) and len(st.hinted) == 2


def test_planted_clue_and_found_clues_never_hinted():
    case = story()
    loc = case.investigation.location("L1")
    planted = loc.clues[0].model_copy(update={"planted": True})
    case.investigation.locations[0] = loc.model_copy(update={"clues": [planted, loc.clues[1]]})
    st = fresh(case)
    miss(case, st, hints.HINT_AFTER[2])
    hints.give(case, st, "L1", "defense")
    assert list(st.hinted) == [loc.clues[1].id]
    st.clues.append(loc.clues[1].id)
    miss(case, st, hints.HINT_AFTER[2])
    assert not hints.ready(case, st, case.investigation.location("L1"))   # 남은 건 가짜뿐 — 조수도 말이 없다


def test_horror_case_uses_officer_voice():
    case = story(tone="horror")
    assert hints.assistant(case, "defense")["name"] == "윤 순경"


# ----------------------------------------------------------------------------- 점수 · 반경
def test_hint_costs_a_little_inquiry_score():
    assert 0 < scoring.HINT_COST < scoring.CLUE_BONUS


def test_easy_case_radius_is_wider():
    base = story()
    loc = base.investigation.location("L1")
    spot = next(s for s in loc.photo.hotspots if s["id"] == "C1")
    r = float(spot["r"])
    x = float(spot["x"]) + r * 1.3                  # 원래 반경 밖 · 쉬움 반경(×1.4) 안
    hard = story(difficulty=3)
    st = fresh(hard)
    assert not inv_mod.search(hard, st, "L1", x, float(spot["y"]), 16 / 9, "search")["hit"]
    easy = story(difficulty=1)
    st = fresh(easy)
    assert inv_mod.search(easy, st, "L1", x, float(spot["y"]), 16 / 9, "search")["hit"]["id"] == "C1"


# ----------------------------------------------------------------------------- API
def test_hint_through_api_and_public_state():
    case = story()
    client = TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, typing_delay=0,
                                   cases=MemoryCaseCatalog(seeds=[case])))
    res = client.post("/api/trials", json={"caseId": case.id, "role": "defense", "playerId": PLAYER, "nickname": "수사관"})
    assert res.status_code == 200, res.text
    tid = res.json()["trial"]["id"]

    def act(action, **body):
        return client.post(f"/api/trials/{tid}/investigate", json={"playerId": PLAYER, "action": action, **body})

    v = act("visit", locationId="L1").json()["investigation"]
    assert v["hintsLeft"] == hints.HINT_MAX[2] and v["assistant"]["name"] == "한 사무장"
    assert v["locations"][0]["hintReady"] is False and v["locations"][0]["hints"] == []
    early = act("hint", locationId="L1")
    assert early.status_code == 409 and early.json()["detail"]["code"] == "hint_not_ready"
    for _ in range(hints.HINT_AFTER[2]):
        v = act("search", locationId="L1", x=2, y=2, aspect=16 / 9, tool="look").json()["investigation"]
    assert v["locations"][0]["hintReady"] is True
    body = act("hint", locationId="L1").json()
    assert body["result"]["hint"]["level"] == 1
    inv = body["investigation"]
    assert inv["hintsUsed"] == 1 and inv["locations"][0]["hints"] and inv["locations"][0]["hintReady"] is False
    # 공개 상태에 단서 좌표 · 단계 기록은 새지 않는다
    assert "hinted" not in str(inv) and "dry" not in inv
