"""
최후의 변론 개편 (revamp.py · reports/judge_revamp_proposal.html) — 서버 규칙

  확정 2  내 편 증거만 — 스위치 JUDGE_SIDE_EVIDENCE(off · operator · on). 상대편 단서는 자물쇠, 법정에서 상대가 전부 제출
  정할 것 5 · 9  종결은 이름 기록만(JUDGE_CLOSURE=record) · 도전장을 반대편으로도(JUDGE_CROSS_CHALLENGE)
  가장 중요한 것: 스위치가 꺼졌거나 일반 사용자이면 지금 사용자 버전과 응답 · 규칙이 완전히 같다
"""
import uuid

import pytest

from makgan_contract.models import Case
from makgan_contract.seeds import load_seed_cases, story_example
from app.catalog.memory import MemoryCaseCatalog
from app.core.config import Settings
from app.main import create_app
from app.modes.single import hints, investigation as inv_mod, metrics, revamp
from app.modes.single.judge import dialogue, scoring
from app.modes.single.models import Trial, TrialStatus
from app.modes.single.store_memory import MemorySingleStore
from app.platform.auth import AuthConfig
from tests.fastclient import FastClient as TestClient
from tests.test_auth_rank import SECRET, FakeRedis, token
from tests.test_game import GOOD_DEFENSE, parse_sse

CASE_ID = "example-case"


def story(**update) -> Case:
    case = Case.model_validate(story_example())
    return case.model_copy(update=update) if update else case


def make(case: Case = None):
    settings = Settings()
    settings.auth = AuthConfig(jwt_secret=SECRET, required=True, service_url="http://auth", internal_key="k" * 24)
    catalog = MemoryCaseCatalog(seeds=[*load_seed_cases(), case or story()])
    app = create_app(settings, single_store=MemorySingleStore(3600), llm=None, typing_delay=0, cases=catalog)
    mode = app.state.modes["single"]

    async def fake_post(path, body):
        return {"ranked": True} if path.endswith("/attempts") else {"ranked": True, "delta": 1, "points": 1}

    async def none(*_a, **_k):
        return None

    mode.auth._post = fake_post
    mode.auth.closure = none
    mode.auth.wins = none
    mode.auth.redis = FakeRedis()
    return TestClient(app), mode


def who(mode=None, boss=False, nick="손님"):
    uid = str(uuid.uuid4())
    h = {"Authorization": f"Bearer {token(uid, nick)}"}
    if boss:
        mode.auth.cfg.early_access = frozenset({*mode.auth.cfg.early_access, uid})
        h["X-MG-Preview"] = "1"
    return uid, h


def start(client, h, role="defense", case_id=CASE_ID, **body):
    r = client.post("/api/trials", json={"caseId": case_id, "role": role, **body}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def spot(case: Case, cid: str):
    for loc in case.investigation.locations:
        for s in loc.photo.hotspots:
            if s["id"] == cid:
                return loc.id, s
    raise KeyError(cid)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("JUDGE_SIDE_EVIDENCE", "JUDGE_CROSS_CHALLENGE", "JUDGE_CLOSURE"):
        monkeypatch.delenv(k, raising=False)


# ----------------------------------------------------------------------------- 스위치 · 일반 사용자 무변경
def test_switch_levels(monkeypatch):
    assert revamp.level("JUDGE_SIDE_EVIDENCE") == "operator"            # 기본 — 운영자만
    assert revamp.on("JUDGE_SIDE_EVIDENCE", early=True) and not revamp.on("JUDGE_SIDE_EVIDENCE", early=False)
    monkeypatch.setenv("JUDGE_SIDE_EVIDENCE", "on")
    assert revamp.on("JUDGE_SIDE_EVIDENCE", early=False)
    monkeypatch.setenv("JUDGE_SIDE_EVIDENCE", "off")
    assert not revamp.on("JUDGE_SIDE_EVIDENCE", early=True)
    monkeypatch.setenv("JUDGE_SIDE_EVIDENCE", "아무거나")                  # 모르는 값은 기본(operator)
    assert revamp.level("JUDGE_SIDE_EVIDENCE") == "operator"
    assert revamp.closure_blocks()
    monkeypatch.setenv("JUDGE_CLOSURE", "record")
    assert not revamp.closure_blocks()


def test_regular_user_sees_todays_version(monkeypatch):
    """기본(operator) — 일반 사용자 재판에는 개편 필드가 하나도 없고, 상대 증거를 지금처럼 직접 찾아 확보한다"""
    client, mode = make()
    case = story()
    _, h = who()
    view = start(client, h, "defense")
    tid = view["trial"]["id"]
    assert "sideEvidence" not in view and "otherSide" not in view
    assert "onlySide" not in view["trial"]["investigation"] and "locksSeen" not in view["trial"]["investigation"]
    assert "side" not in view["investigation"]
    assert all("locks" not in loc and "mineTotal" not in loc for loc in view["investigation"]["locations"])
    # 상대(검사) 증거 C2 → E6 를 지금처럼 확보한다
    lid, s = spot(case, "C2")
    client.post(f"/api/trials/{tid}/investigate", json={"action": "visit", "locationId": lid}, headers=h)
    r = client.post(f"/api/trials/{tid}/investigate",
                    json={"action": "search", "locationId": lid, "x": s["x"], "y": s["y"], "aspect": 16 / 9, "tool": "search"},
                    headers=h).json()
    assert "locked" not in r["result"] and r["result"]["hit"]["id"] == "C2"
    assert "E6" in r["trial"]["investigation"]["evidence"]
    done = client.post(f"/api/trials/{tid}/investigate", json={"action": "finish", "subpoena": []}, headers=h).json()
    assert "sideEvidence" not in done
    assert all("claim" not in a and "locked" not in a for a in done["court"]["admission"])
    assert "이 사건의 쟁점은" in done["trial"]["opening"]["statement"]          # 모두진술도 지금 그대로
    filed = [a for a in done["court"]["admission"] if a["status"] == "opponent"]
    assert all(a["note"].startswith("당신이 찾지 못한") for a in filed)


def test_off_switch_keeps_operator_on_todays_rules(monkeypatch):
    monkeypatch.setenv("JUDGE_SIDE_EVIDENCE", "off")
    client, mode = make()
    _, h = who(mode, boss=True)
    view = start(client, h, "defense")
    assert "sideEvidence" not in view and "onlySide" not in view["trial"]["investigation"]


def test_operator_preview_gets_side_rules_but_header_is_needed(monkeypatch):
    client, mode = make()
    uid, h = who(mode, boss=True)
    view = start(client, h, "defense")
    assert view["trial"]["investigation"]["onlySide"] == "defense"
    side = view["sideEvidence"]
    assert side["on"] and side["side"] == "defense" and side["lockedCount"] == 1
    assert side["locked"] == [{"id": "E6", "name": "편의점 손실 장부"}] and side["submit"] == []
    # 같은 운영자라도 미리보기 헤더가 없으면 일반 사용자와 같다
    h2 = {k: v for k, v in h.items() if k != "X-MG-Preview"}
    view2 = start(client, h2, "prosecution")
    assert "sideEvidence" not in view2
    # 모두에게 켜면 일반 사용자도
    monkeypatch.setenv("JUDGE_SIDE_EVIDENCE", "on")
    _, h3 = who()
    assert start(client, h3, "prosecution")["sideEvidence"]["lockedCount"] == 3


# ----------------------------------------------------------------------------- 현장 규칙
def side_state(case, side="defense"):
    st = inv_mod.start(case, side)
    for loc in case.investigation.locations:
        inv_mod.visit(case, st, loc.id)
    return st


def test_locked_clue_is_not_collected_and_shows_lock():
    case = story()
    st = side_state(case, "defense")
    lid, s = spot(case, "C2")                                            # E6 — 검사에게 유리
    r = inv_mod.search(case, st, lid, s["x"], s["y"], 16 / 9, "search")
    assert r["hit"] is None and r["near"] is False
    lock = r["locked"]
    assert lock["id"] == "C2" and lock["evidence"] == {"id": "E6", "name": "편의점 손실 장부"} and lock["first"] is True
    assert lock["retort"] == case.evidence_by_id("E6").claims["defense"]   # 내가 받아칠 말 (사건 데이터 · AI 없음)
    assert "C2" not in st.clues and "E6" not in st.evidence and st.locks_seen == ["C2"]
    assert inv_mod.search(case, st, lid, s["x"], s["y"], 16 / 9, "look")["locked"]["first"] is False
    assert st.dry.get(lid, 0) == 0                                       # 자물쇠는 허탕으로 세지 않는다
    # 내 편 · 중립 단서는 지금처럼
    lid3, s3 = spot(case, "C3")
    assert inv_mod.search(case, st, lid3, s3["x"], s3["y"], 16 / 9, "light")["collected"]["id"] == "E3"
    # discover 를 직접 불러도 상대 증거는 확보하지 않는다 (이중 방어)
    loc = case.investigation.location(lid)
    inv_mod.discover(case, st, loc, case.investigation.clue("C2"))
    assert "E6" not in st.evidence


def test_planted_clue_is_never_locked():
    case = story()
    data = case.model_dump()
    for loc in data["investigation"]["locations"]:
        for c in loc["clues"]:
            if c["id"] == "C2":
                c["planted"] = True
    planted = Case.model_validate(data)
    st = side_state(planted, "defense")
    assert not inv_mod.side_blocked(planted, st, planted.investigation.clue("C2"))
    assert inv_mod.side_locks(planted, st) == []


def test_public_state_locks_and_counts():
    case = story()
    trial = Trial(id="t_x", case_id=case.id, player_id="p", nickname="n", role="prosecution", max_rounds=3,
                  status=TrialStatus.INVESTIGATING, investigation=side_state(case, "prosecution"))
    pub = inv_mod.public_state(case, trial)
    assert pub["side"]["lockedCount"] == 3 and pub["side"]["mineTotal"] == 3     # C1(단서만) · C2(E6) · C6(E7)
    l2 = next(x for x in pub["locations"] if x["id"] == "L2")
    assert l2["mineTotal"] == 0 and {x["id"] for x in l2["locks"]} == {"C3", "C4"}
    assert all(x["evidence"]["name"] and "description" not in x["evidence"] for x in l2["locks"])
    assert pub["clueTotal"] == 6                                         # 지금 필드는 그대로 (옛 화면 캐시)


def test_hints_skip_locked_clues():
    case = story()
    st = side_state(case, "prosecution")
    loc = case.investigation.location("L2")                              # 단서 둘 다 변호 쪽 — 줄 힌트가 없다
    st.dry["L2"] = 99
    assert hints._candidates(case, st, loc) == [] and not hints.ready(case, st, loc)
    loc1 = case.investigation.location("L1")
    assert [c.id for c in hints._candidates(case, st, loc1)] == ["C1", "C2"]


def test_finish_files_all_opponent_evidence():
    case = story()
    st = side_state(case, "prosecution")
    adm = inv_mod.finish(case, st, "prosecution", [])
    filed = [a for a in adm if a.status == "opponent"]
    assert {a.evidence_id for a in filed} == {"E3", "E4", "E5"}
    assert all("잠겨 있던" in a.note for a in filed)


def test_unlocks_of_locked_clue_open_at_start():
    case = story()
    data = case.model_dump()
    data["investigation"]["locations"][2]["locked"] = "현장 1 의 장부를 보고 나서"
    for c in data["investigation"]["locations"][0]["clues"]:
        if c["id"] == "C2":
            c["unlocks"] = ["L3"]
    gated = Case.model_validate(data)
    old = inv_mod.start(gated)
    assert "L3" not in old.unlocked                                      # 지금 규칙은 그대로
    st = inv_mod.start(gated, "defense")                                 # 잠긴 C2 가 열던 L3 — 처음부터 연다
    assert "L3" in st.unlocked


def test_inquiry_score_relative_to_findable():
    case = story()
    st = side_state(case, "prosecution")
    for cid in ("C1", "C2", "C6"):                                       # 찾을 수 있는 것 전부
        lid, s = spot(case, cid)
        tool = case.investigation.clue(cid).tool
        inv_mod.search(case, st, lid, s["x"], s["y"], 16 / 9, tool)
    inv_mod.finish(case, st, "prosecution", [])
    trial = Trial(id="t_s", case_id=case.id, player_id="p", nickname="n", role="prosecution", max_rounds=3,
                  status=TrialStatus.IN_PROGRESS, investigation=st)
    court = inv_mod.courtroom_case(case, trial)
    v = scoring.compute_verdict(court, trial)
    # 다 찾으면 지금 규칙에서 단서 6개 · 조사 증거 5개를 다 찾은 것과 같은 점수
    assert v.breakdown["inquiry"] == 6 * scoring.CLUE_BONUS + 5 * scoring.INQUIRY_EVIDENCE_BONUS
    old = st.model_copy(update={"only_side": None})
    v_old = scoring.compute_verdict(court, trial.model_copy(update={"investigation": old}))
    assert v_old.breakdown["inquiry"] == 3 * scoring.CLUE_BONUS + 2 * scoring.INQUIRY_EVIDENCE_BONUS
    assert v.player_won == v_old.player_won and v.player_average == v_old.player_average   # 승패 · 심증은 그대로


def test_side_for_exceptions_and_minimum(monkeypatch):
    case = story()
    assert revamp.side_for(case, "defense", early=True) == "defense"
    assert revamp.side_for(case, "defense", early=False) is None
    monkeypatch.setattr(revamp, "SIDE_EXCEPTIONS", frozenset({(case.id, "defense")}))
    assert revamp.side_for(case, "defense", early=True) is None
    assert revamp.side_for(case, "prosecution", early=True) == "prosecution"
    # 찾을 수 있는 증거가 2개 미만인 편은 지금 규칙
    data = case.model_dump()
    for e in data["evidence"]:
        if e["id"] == "E7":
            e["favors"] = "defense"
    thin = Case.model_validate(data)
    assert revamp.findable_evidence(thin, "prosecution") == 1
    assert revamp.side_for(thin, "prosecution", early=True) is None
    assert revamp.side_for(story(investigation=None), "defense", early=True) is None


def test_opening_brief_drops_repeated_issue():
    case = story()
    assert "이 사건의 쟁점은" in dialogue.opening(case, "defense").statement
    assert "이 사건의 쟁점은" not in dialogue.opening(case, "defense", brief=True).statement


# ----------------------------------------------------------------------------- 법정 데이터 계약
def _four_opponent_case():
    """상대(검사) 증거가 현장에 넷 — 셋째부터 묶어서 한 번"""
    data = story().model_dump()
    for e in data["evidence"]:
        if e["id"] in ("E3", "E4", "E5", "E7"):
            e["favors"] = "prosecution"
        elif e["id"] == "E6":
            e["favors"] = "defense"
    data["evidence"].append({"id": "E8", "name": "피고인의 영수증", "description": "그날 산 분유 영수증", "favors": "defense"})
    data["investigation"]["locations"][0]["clues"].append({"id": "C9", "tool": "look", "evidenceId": "E8"})
    data["investigation"]["locations"][0]["photo"]["hotspots"].append(
        {"id": "C9", "x": 90, "y": 90, "r": 4, "label": "영수증", "note": "분유"})
    return Case.model_validate(data)


def test_court_contract_submit_otherside_and_brief_opening():
    case = _four_opponent_case()
    client, mode = make(case)
    _, h = who(mode, boss=True)
    view = start(client, h, "defense")
    tid = view["trial"]["id"]
    assert view["sideEvidence"]["lockedCount"] == 4
    done = client.post(f"/api/trials/{tid}/investigate", json={"action": "finish", "subpoena": []}, headers=h).json()
    side = done["sideEvidence"]
    submit = side["submit"]
    assert [b["index"] for b in submit] == [1, 2, 3] and all(b["total"] == 3 for b in submit)
    assert [len(b["ids"]) for b in submit] == [1, 1, 2] and submit[2]["grouped"] and not submit[0]["grouped"]
    assert submit[2]["name"].endswith("외 1개") and len(submit[2]["names"]) == 2
    e3 = case.evidence_by_id(submit[0]["id"])
    assert submit[0]["claim"] == e3.claims["prosecution"]                # 상대의 주장 문장 (사건 데이터)
    filed = [a for a in done["court"]["admission"] if a["status"] == "opponent"]
    assert len(filed) == 4 and all(a["locked"] and a["claim"] for a in filed)
    assert "이 사건의 쟁점은" not in done["trial"]["opening"]["statement"]
    assert "otherSide" not in done
    client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    events = parse_sse(client.post(f"/api/trials/{tid}/verdict", json={}, headers=h).text)
    final = next(d for n, d in events if n == "done")
    assert final["otherSide"] == {"role": "prosecution", "label": "검사", "lockedCount": 4}


def test_verdict_reached_metric_by_role_and_rule(monkeypatch):
    monkeypatch.setenv("JUDGE_SIDE_EVIDENCE", "on")
    client, mode = make()
    _, h = who()
    tid = start(client, h, "defense")["trial"]["id"]
    client.post(f"/api/trials/{tid}/investigate", json={"action": "finish", "subpoena": []}, headers=h)
    client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    before = {r: metrics.VERDICT_REACHED.labels("defense", "side", r)._value.get() for r in ("win", "partial", "loss")}
    parse_sse(client.post(f"/api/trials/{tid}/verdict", json={}, headers=h).text)
    after = {r: metrics.VERDICT_REACHED.labels("defense", "side", r)._value.get() for r in ("win", "partial", "loss")}
    assert sum(after.values()) == sum(before.values()) + 1


# ----------------------------------------------------------------------------- 도전장 반대편 · 종결 기록만
def _finished(client, h, case_id="pudding", role="defense"):
    v = start(client, h, role, case_id=case_id)
    tid = v["trial"]["id"]
    client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    parse_sse(client.post(f"/api/trials/{tid}/verdict", json={}, headers=h).text)
    return tid


def test_cross_challenge_only_when_switch_on(monkeypatch):
    client, mode = make()
    _, ha = who(nick="보낸사람")
    tid = _finished(client, ha)
    dare = client.post(f"/api/trials/{tid}/challenge", json={}, headers=ha).json()
    # 일반 사용자 — 반대편이면 지금처럼 보통 재판 (도전장 연결 없음)
    _, hb = who(nick="받은사람")
    assert "crossOk" not in client.get(f"/api/challenges/{dare['token']}", headers=hb).json()
    v = start(client, hb, "prosecution", case_id="pudding", challenge=dare["token"])
    assert v["trial"]["challenge"] is None
    # 운영자 미리보기 — 반대편으로도 그 도전장 재판
    _, hc = who(mode, boss=True, nick="운영자")
    assert client.get(f"/api/challenges/{dare['token']}", headers=hc).json()["crossOk"] is True
    v = start(client, hc, "prosecution", case_id="pudding", challenge=dare["token"])
    assert v["trial"]["challenge"] == dare["token"]


def test_closure_never_blocks(monkeypatch):
    client, mode = make()

    async def closed(case_id):
        return {"nickname": "명탐정", "role": "defense"}

    mode.auth.closure = closed
    _, h = who()
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h)
    assert r.status_code == 200 and r.json()["trial"]["ranked"] is True             # 종결 폐기(2026-11-24) — 기본 설정에서도 막지 않는다


def test_unranked_retry_reports_verdict_only():
    """점수 없는 재도전 — 판결 결과만 /internal/rank/verdict 로 (랭크 결과 /results 는 지금처럼 한 번)"""
    from tests.test_auth_rank import make as make_rank, play
    client, calls, _ = make_rank()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    play(client, h)
    t2, res2 = play(client, h)
    assert t2["ranked"] is False and res2["rank"] == {"ranked": False, "reason": "already_won"}
    assert len([c for c in calls if c[0].endswith("/results")]) == 1
    sent = [c[1] for c in calls if c[0].endswith("/rank/verdict")]
    assert len(sent) == 1 and sent[0]["trialId"] == t2["id"] and sent[0]["result"] in ("win", "partial", "loss")
