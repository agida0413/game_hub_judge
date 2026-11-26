"""대격변 — 조사 단계 · 증거 채택 · 배심원 · 딜레마 · 에필로그 (메모리 저장소 + 규칙 판사, 외부 호출 없음)"""
import json
from pathlib import Path

import pytest
from tests.fastclient import FastClient as TestClient   # TestClient 와 같은 모양 · 요청당 수십 ms → 몇 ms

from makgan_contract.models import Case
from makgan_contract.seeds import load_seed_cases
from makgan_contract.validation import validate_case
from app.catalog.memory import MemoryCaseCatalog
from app.core.config import Settings
from app.main import create_app
from app.modes.single.store_memory import MemorySingleStore

from tests.test_game import parse_sse

PLAYER = "player_cata_0001"
CASE_ID = "dawn-store-test"
FIXTURE = Path(__file__).parent / "fixtures" / "cataclysm_case.json"


def load_case() -> Case:
    return Case.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


def make_client() -> TestClient:
    catalog = MemoryCaseCatalog(seeds=[*load_seed_cases(), load_case()])
    return TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, typing_delay=0,
                                 cases=catalog))


def start(client, role="defense"):
    res = client.post("/api/trials", json={"caseId": CASE_ID, "role": role, "playerId": PLAYER, "nickname": "수사관"})
    assert res.status_code == 200, res.text
    return res.json()


def act(client, tid, action, **body):
    return client.post(f"/api/trials/{tid}/investigate", json={"playerId": PLAYER, "action": action, **body})


def ok(res):
    assert res.status_code == 200, res.text
    return res.json()


def location(view, lid):
    return next(x for x in view["investigation"]["locations"] if x["id"] == lid)


# ----------------------------------------------------------------------------- 사건 데이터
def test_fixture_is_valid_case():
    report = validate_case(load_case())
    assert report.ok, report.errors


def test_public_view_hides_investigation_secrets():
    client = make_client()
    detail = client.get(f"/api/cases/{CASE_ID}").json()
    assert [e["id"] for e in detail["evidence"]] == ["E1", "E2"]          # 조사로 찾을 증거는 목록에 없다
    assert detail["clueEvidenceCount"] == 4
    inv = detail["investigation"]
    assert all("hotspots" not in loc["photo"] for loc in inv["locations"])  # 단서 좌표 비공개
    assert "clues" not in json.dumps(inv) and "answer" not in json.dumps(inv)
    assert "dilemma" not in detail and len(detail["jury"]) == 5
    assert all(t.get("evidenceId") in (None, "E1", "E2", "E7") for t in detail["timeline"])
    summary = next(c for c in client.get("/api/cases").json()["cases"] if c["id"] == CASE_ID)
    assert summary["investigation"] is True and summary["evidenceCount"] == 2


# ----------------------------------------------------------------------------- 조사 흐름
def test_investigation_flow_cured_shortcut_and_court_record():
    client = make_client()
    view = start(client)
    tid = view["trial"]["id"]
    assert view["trial"]["status"] == "investigating" and view["trial"]["opening"] is None
    assert view["investigation"]["hoursLeft"] == 16
    # 조사 중에는 변론 · 신문 불가
    assert client.post(f"/api/trials/{tid}/arguments", json={"playerId": PLAYER, "text": "변론을 시작합니다."}).status_code == 409
    # 잠긴 장소
    assert act(client, tid, "visit", locationId="L3").status_code == 409

    v = ok(act(client, tid, "visit", locationId="L1"))
    assert v["investigation"]["hoursLeft"] == 13 and location(v, "L1")["probesLeft"] == 6
    miss = ok(act(client, tid, "search", locationId="L1", x=95, y=95, aspect=4 / 3))
    assert miss["result"]["hit"] is None and miss["result"]["near"] is False
    near = ok(act(client, tid, "search", locationId="L1", x=31, y=30, aspect=4 / 3))
    assert near["result"]["hit"] is None and near["result"]["near"] is True
    # 숨겨진 단서: 눈으로 보면 수상한 점만 → 엉뚱한 도구는 헛수고(귀띔) → 알맞은 도구로 드러난다
    sus = ok(act(client, tid, "search", locationId="L1", x=21, y=31, aspect=4 / 3))
    assert sus["result"]["hit"] is None and sus["result"]["suspicious"]["surface"].startswith("책상 맨 아래 서랍")
    assert location(sus, "L1")["suspicious"][0]["id"] == "C1"
    wrong = ok(act(client, tid, "search", locationId="L1", x=21, y=31, aspect=4 / 3, tool="uv"))
    assert wrong["result"]["wrong"] and "열거나" in wrong["result"]["suspicious"]["hint"]
    hit = ok(act(client, tid, "search", locationId="L1", x=21, y=31, aspect=4 / 3, tool="search"))
    clue = hit["result"]["hit"]
    assert clue["id"] == "C1" and clue["pending"] and {o["id"] for o in clue["options"]} == {"warrant", "snap"}
    assert clue["reveal"].startswith("서랍 이중 바닥") and not location(hit, "L1")["suspicious"]
    assert location(hit, "L1")["unlimitedProbes"] is True and hit["investigation"]["unlimitedProbes"] is True
    again = ok(act(client, tid, "search", locationId="L1", x=20, y=30, aspect=4 / 3))
    assert again["result"]["repeat"] and location(again, "L1")["probesLeft"] == 6      # 찾은 곳 다시 짚기는 공짜
    # 지름길 — 위법 수집
    got = ok(act(client, tid, "acquire", clueId="C1", optionId="snap"))
    assert got["result"]["legal"] is False and got["investigation"]["evidence"][0]["tainted"]
    assert got["investigation"]["hoursLeft"] == 13
    # 이면 · 잠긴 장소 열기
    moral = ok(act(client, tid, "search", locationId="L1", x=70, y=60, aspect=4 / 3))
    assert moral["result"]["moral"] and moral["investigation"]["moral"]
    assert location(moral, "L3")["open"]

    ok(act(client, tid, "visit", locationId="L2"))
    ok(act(client, tid, "search", locationId="L2", x=40, y=40, aspect=4 / 3, tool="light"))    # C3 → E4 즉시 확보
    cure = ok(act(client, tid, "search", locationId="L2", x=80, y=20, aspect=4 / 3, tool="search"))  # C4 → E3 독립 출처
    assert cure["result"]["hit"]["id"] == "C4"
    ok(act(client, tid, "visit", locationId="L3"))
    ok(act(client, tid, "search", locationId="L3", x=50, y=50, aspect=4 / 3, tool="search"))    # C5 → E5, Q3 열림
    pend = ok(act(client, tid, "search", locationId="L3", x=30, y=70, aspect=4 / 3))
    assert pend["investigation"]["pending"][0]["id"] == "C6"
    legal = ok(act(client, tid, "acquire", clueId="C6", optionId="consent"))
    assert legal["investigation"]["hoursLeft"] == 4                                   # 16 − 3 − 3 − 4 − 2
    more = ok(act(client, tid, "extra", locationId="L3"))
    assert more["investigation"]["hoursLeft"] == 4 and location(more, "L3")["probesLeft"] == 6     # 옛 화면 호환 — 아무것도 깎지 않는다
    asked = ok(act(client, tid, "ask", witnessId="W1", topicId="Q1"))
    assert asked["result"]["answer"] == "나랑 야간 근무자요." and asked["investigation"]["hoursLeft"] == 3
    w1 = next(i for i in asked["investigation"]["interviews"] if i["witnessId"] == "W1")
    assert w1["met"] and w1["knows"] and any(t["id"] == "Q3" for t in w1["topics"])   # C5 가 연 질문
    assert act(client, tid, "ask", witnessId="W1", topicId="Q1").status_code == 409   # 같은 질문 두 번
    ok(act(client, tid, "ask", witnessId="W2", topicId="Q4"))

    done = ok(act(client, tid, "finish", subpoena=["W1"]))
    assert done["trial"]["status"] == "in_progress" and done["trial"]["opening"]
    status = {a["evidenceId"]: a["status"] for a in done["court"]["admission"]}
    assert status == {"E3": "cured", "E4": "admitted", "E5": "admitted", "E6": "admitted"}
    assert [e["id"] for e in done["court"]["evidence"]] == ["E1", "E2", "E3", "E4", "E5", "E6"]
    assert [w["id"] for w in done["court"]["witnesses"]] == ["W1"] and done["court"]["hiddenCount"] == 1
    assert done["dilemma"]["known"] and done["dilemma"]["premise"]
    assert act(client, tid, "visit", locationId="L1").status_code == 409              # 조사는 끝났다


def test_excluded_evidence_and_opponent_filing():
    client = make_client()
    tid = start(client)["trial"]["id"]
    ok(act(client, tid, "visit", locationId="L1"))
    ok(act(client, tid, "search", locationId="L1", x=20, y=30, aspect=4 / 3, tool="search"))
    ok(act(client, tid, "acquire", clueId="C1", optionId="snap"))
    done = ok(act(client, tid, "finish", subpoena=["W2", "W3"]))
    status = {a["evidenceId"]: a["status"] for a in done["court"]["admission"]}
    assert status == {"E3": "excluded", "E5": "opponent"}            # 독립 출처 없음 → 배제 · 놓친 상대측 증거는 상대가 제출
    ev = {e["id"]: e for e in done["court"]["evidence"]}
    assert set(ev) == {"E1", "E2", "E5"} and ev["E5"]["filedBy"] == "opponent"
    assert done["court"]["excluded"][0]["id"] == "E3"
    assert done["court"]["hiddenCount"] == 0                          # 숨은 증거를 아는 점주를 소환하지 않음
    assert not done["dilemma"]["known"] and done["dilemma"]["premise"] is None
    # 배제된 증거를 인용하면 '날조'가 아니라 '배제된 증거 인용'
    res = client.post(f"/api/trials/{tid}/arguments", json={
        "playerId": PLAYER, "text": "재판장님, [E3] 점주의 장부를 보면 점주가 전날 280만 원을 이미 꺼내 갔습니다. 피고인은 무죄입니다."})
    events = parse_sse(res.text)
    ev = next(d for n, d in events if n == "evaluation")["evaluation"]
    assert ev["penalty"] == "배제된 증거 인용"


def test_too_many_witnesses_rejected():
    client = make_client()
    tid = start(client)["trial"]["id"]
    assert act(client, tid, "finish", subpoena=["W1", "W2", "W3"]).status_code == 400


# ----------------------------------------------------------------------------- 배심원 · 딜레마 · 에필로그
def test_jury_reacts_dilemma_and_epilogue():
    client = make_client()
    tid = start(client)["trial"]["id"]
    ok(act(client, tid, "visit", locationId="L1"))
    ok(act(client, tid, "search", locationId="L1", x=20, y=30, aspect=4 / 3, tool="search"))
    ok(act(client, tid, "acquire", clueId="C1", optionId="warrant"))
    ok(act(client, tid, "search", locationId="L1", x=70, y=60, aspect=4 / 3))
    done = ok(act(client, tid, "finish", subpoena=["W1"]))
    before = {j["id"]: j["stance"] for j in done["jury"]}
    assert before == {"J1": 0, "J2": 10, "J3": -15, "J4": 0, "J5": -5}

    res = client.post(f"/api/trials/{tid}/arguments", json={
        "playerId": PLAYER,
        "text": "재판장님, [E3] 점주의 현금 장부에는 사건 전날 280만 원 임시 인출 메모가 있습니다. [E2] 근무 일지대로 피고인은 "
                "3시 5분부터 창고에 있었고, 금고가 열린 [E1] 3시 12분에는 계산대에 없었습니다. 장부와 기록이 피고인의 무죄를 가리킵니다."})
    events = parse_sse(res.text)
    names = [n for n, _ in events]
    assert "jury" in names and names.index("jury") > names.index("evaluation")
    jury_ev = next(d for n, d in events if n == "jury")
    assert set(jury_ev["round"]["deltas"]) == {"J1", "J2", "J3", "J4", "J5"}
    assert all(jury_ev["round"]["reactions"].values())
    after = {j["id"]: j["stance"] for j in jury_ev["jury"]}
    assert after != before

    # 딜레마: 내 쪽 선택지만, 한 번만
    assert client.post(f"/api/trials/{tid}/dilemma", json={"playerId": PLAYER, "choiceId": "mercy"}).status_code == 400
    chose = ok(client.post(f"/api/trials/{tid}/dilemma", json={"playerId": PLAYER, "choiceId": "reveal"}))
    assert chose["trial"]["dilemma"] == "reveal" and chose["juryRound"]["deltas"]["J2"] == 15
    assert client.post(f"/api/trials/{tid}/dilemma", json={"playerId": PLAYER, "choiceId": "facts"}).status_code == 409

    events = parse_sse(client.post(f"/api/trials/{tid}/verdict", json={"playerId": PLAYER}).text)
    verdict = next(d for n, d in events if n == "result")["verdict"]
    assert len(verdict["juryVotes"]) == 5 and verdict["edge"] == -2
    assert "inquiry" in verdict["breakdown"] and "jury" in verdict["breakdown"]
    final = next(d for n, d in events if n == "done")
    assert final["epilogue"]["text"].startswith("5년 뒤") and final["epilogue"]["choice"] == "사정을 드러낸다"


def test_legacy_case_unchanged():
    """조사 단계가 없는 사건은 예전 흐름 그대로 (바로 변론, 배심 · 딜레마 없음)"""
    client = make_client()
    res = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "playerId": PLAYER, "nickname": "테스터"})
    view = ok(res)
    assert view["trial"]["status"] == "in_progress" and view["trial"]["opening"]
    assert "investigation" not in view and "jury" not in view and "dilemma" not in view
    events = parse_sse(client.post(f"/api/trials/{view['trial']['id']}/arguments", json={
        "playerId": PLAYER, "text": "재판장님, [E5] 공유 냉장고 규칙상 유통기한이 지난 음식은 버려도 됩니다."}).text)
    assert "jury" not in [n for n, _ in events]


def test_fading_trace_disappears_with_time():
    """사라지는 흔적 — 시간이 지나면 찾을 수 없고, 일지에는 '사라졌다'만 남는다"""
    client = make_client()
    tid = start(client)["trial"]["id"]
    v = ok(act(client, tid, "visit", locationId="L1"))                     # 3시간 경과
    assert location(v, "L2")["fadingIn"] == 4
    for w, q in (("W1", "Q1"), ("W1", "Q2"), ("W2", "Q4"), ("W3", "Q6")):    # 면담으로 4시간 → 7시간 경과, C3 사라짐
        v = ok(act(client, tid, "ask", witnessId=w, topicId=q))
    assert location(v, "L2")["fadingIn"] is None and location(v, "L2")["lost"] == 1
    gone = [e for e in v["investigation"]["log"] if e["kind"] == "gone"]
    assert len(gone) == 1 and "정리돼" in gone[0]["text"]
    ok(act(client, tid, "visit", locationId="L2"))
    miss = ok(act(client, tid, "search", locationId="L2", x=40, y=40, aspect=4 / 3, tool="light"))
    assert miss["result"]["hit"] is None


def test_simple_flow_research_is_unlimited():
    """지금 형식(현장 사진 3장 · 실제 시간 제한): 수색 횟수 제한 없음 · 다시 살펴보기(옛 호환)는 시간을 깎지 않는다"""
    from makgan_contract.seeds import story_example
    from app.modes.single import investigation as inv_mod
    case = Case.model_validate(story_example())
    client = TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, typing_delay=0,
                                   cases=MemoryCaseCatalog(seeds=[case])))
    res = client.post("/api/trials", json={"caseId": case.id, "role": "defense", "playerId": PLAYER, "nickname": "수사관"})
    assert res.status_code == 200, res.text
    tid = res.json()["trial"]["id"]
    lid = case.investigation.locations[0].id
    view = ok(act(client, tid, "visit", locationId=lid))
    loc = location(view, lid)
    expect = inv_mod.probes_for(case, case.investigation.locations[0])   # 예전의 3배 이상
    assert expect >= 3 * {1: 6, 2: 5, 3: 4, 4: 4, 5: 3}[case.difficulty] and loc["probesLeft"] == expect and loc["extraUsed"] is False
    before = view["investigation"]["timeLeftSec"]
    for _ in range(expect * 2):
        res = ok(act(client, tid, "search", locationId=lid, x=1, y=99, aspect=4 / 3))
    assert location(res, lid)["probesLeft"] == expect and res["investigation"]["unlimitedProbes"] is True
    view = ok(act(client, tid, "extra", locationId=lid))
    assert location(view, lid)["probesLeft"] == expect and before - view["investigation"]["timeLeftSec"] <= 3
    assert act(client, tid, "extra", locationId=lid).status_code == 200
