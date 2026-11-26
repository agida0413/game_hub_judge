"""
현장 조사 규칙의 성질 시험 — 수색 기회 · 도구 · 시간 제한 · 사라지는 흔적 · 심어 둔 가짜 · 위법 수집 · 증거 채택 · 법정 기록
무작위 행동 수백 번을 함수에 직접 넣고, GameError(정상적인 거절) 말고는 어떤 예외도 나지 않는지 · 상태가 늘 말이 되는지 본다.
"""
import math
import os
import random
from datetime import datetime, timedelta, timezone

import pytest

from app.modes.single import investigation as inv_mod
from app.modes.single.models import Trial, TrialStatus
from app.platform.errors import GameError

from tests.sim_cases import CASES

INV_CASES = [c for c in CASES.values() if c.investigation]


def fresh(case):
    return inv_mod.start(case)


def spots(loc):
    return {s["id"]: s for s in (loc.photo.dump().get("hotspots") or [])}


def check_state(case, st):
    inv = case.investigation
    assert st.hours_left >= 0 and st.penalty_sec >= 0
    assert all(n >= 0 for n in st.probes.values()), st.probes
    for lst in (st.clues, st.evidence, st.tainted, st.pending, st.topics, st.unlocked, st.exposed, st.noticed, st.extras):
        assert len(set(lst)) == len(lst), lst
    assert set(st.tainted) <= set(st.evidence)
    assert set(st.clues) <= {c.id for _, c in inv.clues()}
    assert not set(st.noticed) & set(st.clues), "드러난 단서는 '수상한 점' 목록에서 빠진다"
    assert not set(st.pending) & set(st.exposed), "가짜로 드러난 단서는 확보 대기에서 빠진다"
    assert set(st.pending) <= set(st.clues)
    planted_ev = {c.evidence_id for _, c in inv.clues() if c.planted and c.id in st.exposed}
    assert not planted_ev & set(st.evidence), "가짜로 간파한 증거는 챙기지 않는다"
    assert set(st.exposed) <= {c.id for _, c in inv.clues() if c.planted}
    if inv.hours == 0:
        assert st.hours_left == 0, "단순 흐름은 시간(hours)을 쓰지 않는다"
        assert all(loc_id in st.probes for loc_id in st.extras)


def random_action(r, case, st):
    inv = case.investigation
    locs = inv.locations
    act = r.choice(["visit", "search", "search", "search", "extra", "acquire", "ask"])
    if act == "visit":
        return inv_mod.visit(case, st, r.choice([l.id for l in locs] + ["L9", ""]))
    if act == "search":
        loc = r.choice(locs)
        sp = spots(loc)
        if sp and r.random() < 0.6:
            s = r.choice(list(sp.values()))
            x, y = s["x"] + r.uniform(-3, 3), s["y"] + r.uniform(-3, 3)
        else:
            x, y = r.uniform(0, 100), r.uniform(0, 100)
        clue = next((c for c in loc.clues if c.id in sp), None)
        tool = clue.tool if clue and r.random() < 0.5 else r.choice(["look", "search", "light", "uv"])
        return inv_mod.search(case, st, loc.id, x, y, r.choice([4 / 3, 1.0, 0.1, 9, None]), tool)
    if act == "extra":
        return inv_mod.extra(case, st, r.choice([l.id for l in locs]))
    if act == "acquire":
        cid = r.choice(st.pending + ["C9"]) if st.pending else "C9"
        clue = inv.clue(cid)
        opts = [o.id for o in clue.acquire] if clue else []
        return inv_mod.acquire(case, st, cid, r.choice(opts + ["bad"]))
    if inv.interviews:
        iv = r.choice(inv.interviews)
        return inv_mod.ask(case, st, iv.witness_id, r.choice([t.id for t in iv.topics] + ["Q9"]))
    return None


@pytest.mark.parametrize("case", INV_CASES, ids=lambda c: c.id)
def test_random_investigation_keeps_state_consistent(case):
    r = random.Random(f"inv:{case.id}")
    errors = set()
    for _ in range(int(os.getenv("PROPS_N", "60"))):
        st = fresh(case)
        for _ in range(r.randint(1, 60)):
            try:
                random_action(r, case, st)
            except GameError as e:
                assert 400 <= e.status < 500
                errors.add(e.code)
            check_state(case, st)
        role = r.choice(["prosecution", "defense"])
        subpoena = r.sample([w.id for w in case.witnesses], k=r.randint(0, len(case.witnesses)))
        try:
            adm = inv_mod.finish(case, st, role, subpoena)
        except GameError as e:
            assert e.code == "too_many_witnesses" and len(set(subpoena)) > case.investigation.max_subpoena
            continue
        check_admission(case, st, role, adm)
        check_courtroom(case, st, role)
    assert {"not_visited"} & errors or case.investigation.hours, "거절 경로를 한 번도 밟지 않음"


def check_admission(case, st, role, adm):
    inv = case.investigation
    planted = {c.evidence_id for _, c in inv.clues() if c.planted and c.evidence_id}
    cured = {e for cid in st.clues for e in (inv.clue(cid).cures or [])}
    by = {a.evidence_id: a.status for a in adm}
    assert len(by) == len(adm), "증거마다 채택 결과는 하나"
    opp = "defense" if role == "prosecution" else "prosecution"
    for eid in st.evidence:
        want = ("planted" if eid in planted else
                ("cured" if eid in cured else "excluded") if eid in st.tainted else "admitted")
        assert by[eid] == want, (eid, by[eid], want)
    for eid, s in by.items():
        if s == "opponent":
            assert eid not in st.evidence and eid not in planted and case.evidence_by_id(eid).favors == opp


def check_courtroom(case, st, role):
    t = Trial(id="t_c", case_id=case.id, player_id="p", nickname="n", role=role, max_rounds=3,
              status=TrialStatus.IN_PROGRESS, investigation=st)
    court = inv_mod.courtroom_case(case, t)
    found = case.investigation_evidence()
    admitted = inv_mod.admitted_ids(st)
    keep = {e.id for e in court.evidence}
    for e in court.evidence:
        if e.id in found:
            assert e.id in admitted, f"채택되지 않은 조사 증거 {e.id} 가 법정에"
        if e.hidden:
            assert any(s.unlocks == e.id for w in court.witnesses for s in [*w.secrets, *w.testimony]), \
                f"소환하지 않은 증인의 숨은 증거 {e.id}"
    assert inv_mod.excluded_ids(st).isdisjoint(keep), "배제 · 조작 증거는 법정 기록에 없다"
    assert {w.id for w in court.witnesses} <= set(st.subpoena)
    for t_ in court.timeline:
        assert t_.evidence_id is None or t_.evidence_id in keep, "법정 기록의 경위는 법정에 있는 증거에만 이어진다"
    # 법정 기록은 원본을 바꾸지 않는다 (캐시된 사건)
    assert len(case.evidence) >= len(court.evidence)


def test_search_geometry_tools_and_probe_budget():
    case = CASES["sim-simple"]
    st = fresh(case)
    loc = case.investigation.locations[0]           # L1: C1(search 도구 · 확보 방법) · C2(look · moral)
    sp = spots(loc)
    with pytest.raises(GameError) as e:
        inv_mod.search(case, st, loc.id, 50, 50, 4 / 3)
    assert e.value.code == "not_visited"
    inv_mod.visit(case, st, loc.id)
    budget = st.probes[loc.id]
    assert budget == inv_mod.probes_for(case, loc)
    # 겉보기만: 맞는 자리 · 틀린 도구 → 수상한 점, 한 번 더 같은 도구면 'wrong' 힌트
    c1 = sp["C1"]
    res = inv_mod.search(case, st, loc.id, c1["x"], c1["y"], 4 / 3, "light")
    assert res["hit"] is None and res["suspicious"]["id"] == "C1" and not res["wrong"]
    res = inv_mod.search(case, st, loc.id, c1["x"], c1["y"], 4 / 3, "light")
    assert res["wrong"] and res["suspicious"]["hint"]
    res = inv_mod.search(case, st, loc.id, c1["x"], c1["y"], 4 / 3, "search")
    assert res["hit"]["id"] == "C1" and "C1" in st.pending and "C1" not in st.noticed
    assert st.probes[loc.id] == budget          # 수색 횟수는 깎이지 않는다 (제한 없음 · 2026-11-23)
    # 이미 찾은 단서를 다시 짚으면 공짜
    again = inv_mod.search(case, st, loc.id, c1["x"], c1["y"], 4 / 3, "search")
    assert again["repeat"] and st.probes[loc.id] == budget
    # 반경의 2.6배 안 · 밖
    near = inv_mod.search(case, st, loc.id, sp["C2"]["x"] + sp["C2"]["r"] * 2, sp["C2"]["y"], 1.0, "look")
    assert near["hit"] is None and near["near"]
    far = inv_mod.search(case, st, loc.id, 0, 100, 1.0, "look")
    assert far["hit"] is None and not far["near"] and [0.0, 100.0] in st.misses[loc.id]
    # 여러 번 짚어도 막히지 않는다 · 다시 살펴보기는 호환용 — 시간 · 횟수를 깎지 않는다
    for _ in range(budget * 3):
        inv_mod.search(case, st, loc.id, 1, 99, 1.0, "look")
    assert st.probes[loc.id] == budget
    inv_mod.extra(case, st, loc.id)
    inv_mod.extra(case, st, loc.id)
    assert st.probes[loc.id] == budget and st.penalty_sec == 0
    # 시간이 끝나면 막힌다 (남용을 막는 것은 제한 시간)
    st.started_at = "2000-01-01T00:00:00+00:00"
    with pytest.raises(GameError) as e:
        inv_mod.search(case, st, loc.id, 1, 99, 1.0, "look")
    assert e.value.code == "time_up"
    assert len(st.misses[loc.id]) <= 12


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_search_rejects_non_finite_coordinates(bad):
    """NaN 좌표는 어떤 단서와도 거리 비교가 거짓 → 예전엔 '헛짚음' 판정도 건너뛰어 첫 단서를 공짜로 찾았다"""
    case = CASES["sim-simple"]
    st = fresh(case)
    loc = case.investigation.locations[1]
    inv_mod.visit(case, st, loc.id)
    for x, y in ((bad, 50), (50, bad), (bad, bad)):
        with pytest.raises(GameError) as e:
            inv_mod.search(case, st, loc.id, x, y, 4 / 3, "light")
        assert e.value.code == "bad_probe"
    assert not st.clues and not st.noticed and st.probes[loc.id] == inv_mod.probes_for(case, loc)


def test_planted_clue_exposed_with_uv_is_not_filed():
    case = CASES["sim-simple"]
    loc = case.investigation.location("L3")
    c6 = spots(loc)["C6"]
    for expose in (False, True):
        st = fresh(case)
        inv_mod.visit(case, st, "L3")
        hit = inv_mod.search(case, st, "L3", c6["x"], c6["y"], 4 / 3, "look")
        assert hit["hit"]["id"] == "C6" and "E6" in st.evidence and "planted" not in hit["hit"]
        if expose:
            res = inv_mod.search(case, st, "L3", c6["x"], c6["y"], 4 / 3, "uv")
            assert res["exposed"] and res["hit"]["tell"] and "E6" not in st.evidence and "C6" in st.exposed
            again = inv_mod.search(case, st, "L3", c6["x"], c6["y"], 4 / 3, "uv")
            assert again["repeat"] and "exposed" not in again           # 두 번 간파하지 않는다
        adm = {a.evidence_id: a.status for a in inv_mod.finish(case, st, "defense", [])}
        assert adm.get("E6") == (None if expose else "planted")


def test_hours_mode_spends_time_and_traces_fade():
    case = CASES["dawn-store-test"]
    inv = case.investigation
    st = fresh(case)
    assert st.hours_left == inv.hours and st.started_at is None
    inv_mod.visit(case, st, "L1")
    assert st.hours_left == inv.hours - inv.location("L1").hours
    assert inv_mod.visit(case, st, "L1")["hours"] == 0, "다시 가는 데는 시간이 들지 않는다"
    with pytest.raises(GameError):
        inv_mod.visit(case, st, "L3")                                  # 잠긴 장소
    inv_mod.ask(case, st, "W1", "Q2")                                  # Q2 → L3 열림
    inv_mod.visit(case, st, "L3")
    # 남은 시간보다 큰 행동은 거절 (시간은 음수가 되지 않는다)
    st.hours_left = 1
    with pytest.raises(GameError) as e:
        inv_mod.visit(case, st, "L2")
    assert e.value.code == "no_time" and st.hours_left == 1
    # 사라지는 흔적: C3 는 7시간 뒤 사라진다 — 지나면 짚어도 찾을 수 없다
    st = fresh(case)
    inv_mod.visit(case, st, "L1")
    inv_mod.ask(case, st, "W1", "Q1")
    inv_mod.ask(case, st, "W1", "Q2")
    inv_mod.visit(case, st, "L2")                                     # 3+1+1+3 = 8 시간
    c3 = spots(inv.location("L2"))["C3"]
    res = inv_mod.search(case, st, "L2", c3["x"], c3["y"], 4 / 3, "light")
    assert res["hit"] is None and "C3" not in st.clues
    assert any(x.kind == "gone" for x in st.log)
    view = inv_mod.public_state(case, Trial(id="t", case_id=case.id, player_id="p", nickname="n", role="defense",
                                            max_rounds=3, status=TrialStatus.INVESTIGATING, investigation=st))
    l2 = next(x for x in view["locations"] if x["id"] == "L2")
    assert l2["lost"] == 1 and l2["fadingIn"] is None


def test_simple_flow_time_limit_with_grace():
    case = CASES["sim-simple"]
    st = fresh(case)
    limit = inv_mod.time_limit(case.investigation)
    assert limit == 600 and inv_mod.time_left(st, case.investigation) <= limit
    inv_mod.visit(case, st, "L1")
    past = lambda sec: (datetime.now(timezone.utc) - timedelta(seconds=sec)).isoformat()   # noqa: E731
    st.started_at = past(limit + inv_mod.GRACE_SEC - 1)               # 네트워크 지연 여유 안
    inv_mod.search(case, st, "L1", 1, 99, 1.0, "look")
    st.started_at = past(limit + inv_mod.GRACE_SEC + 2)
    for fn, args in ((inv_mod.search, ("L1", 1, 99, 1.0, "look")), (inv_mod.visit, ("L2",)), (inv_mod.extra, ("L1",))):
        with pytest.raises(GameError) as e:
            fn(case, st, *args)
        assert e.value.code == "time_up"
    assert inv_mod.time_left(st, case.investigation) == 0
    # 다시 살펴보기의 벌점 시간도 제한에 들어간다
    st = fresh(case)
    st.penalty_sec = limit + 10
    with pytest.raises(GameError):
        inv_mod.visit(case, st, "L1")


def test_probe_budget_formula():
    for case in INV_CASES:
        for loc in case.investigation.locations:
            n = inv_mod.probes_for(case, loc)
            if case.investigation.hours:
                assert n == inv_mod.PROBES_PER_VISIT
            else:
                assert inv_mod.SIMPLE_PROBES[case.difficulty] <= n <= max(inv_mod.SIMPLE_PROBES_MAX,
                                                                           inv_mod.SIMPLE_PROBES[case.difficulty])
                assert n >= len(loc.clues) * 2, "단서마다 최소 두 번은 짚어 볼 수 있다 (겉보기 + 알맞은 도구)"


def test_public_state_hides_unfound_clues_and_answers():
    for case in INV_CASES:
        r = random.Random(f"pub:{case.id}")
        for _ in range(40):
            st = fresh(case)
            for _ in range(r.randint(0, 30)):
                try:
                    random_action(r, case, st)
                except GameError:
                    pass
            t = Trial(id="t", case_id=case.id, player_id="p", nickname="n", role="defense", max_rounds=3,
                      status=TrialStatus.INVESTIGATING, investigation=st)
            view = inv_mod.public_state(case, t)
            for loc in view["locations"]:
                assert "hotspots" not in loc["photo"] and "prompt" not in loc["photo"]
                assert {c["id"] for c in loc["clues"]} <= set(st.clues)
                assert {c["id"] for c in loc["suspicious"]} <= set(st.noticed)
                assert all(c["hint"] is None for c in loc["suspicious"])
                assert loc["probesLeft"] >= 0
            for iv in view["interviews"]:
                for tp in iv["topics"]:
                    assert (tp["answer"] is not None) == tp["asked"]
                assert (iv["knows"] is not None) == iv["met"]
            assert view["clueCount"] == len(st.clues) <= view["clueTotal"]
            for p in view["pending"]:
                assert p["options"], "확보를 기다리는 단서에는 고를 방법이 있다"
