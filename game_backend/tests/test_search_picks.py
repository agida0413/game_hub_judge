"""검색 기록 선택 비율 (core/search_picks.py · /api/v1/search2/*) — 한 기기 한 표 · 20표 전에는 숨김 · 입력 검증 · 운영자 제외 · 실패해도 무사"""
import asyncio

from app.core.search_picks import MIN_TOTAL, SEARCH_PICKS, SearchPicks
from app.platform import internal

from tests.test_game import make_client

OPTS = ["시험 전날", "면접 전날", "첫 출근", "발표"]


def run(c):
    return asyncio.run(c)


def _fresh():
    c = make_client()
    SEARCH_PICKS.configure()          # 앱이 붙인 저장소 대신 깨끗한 메모리
    return c


def test_one_vote_per_device_per_case():
    async def go():
        s = SearchPicks()
        assert await s.pick("dev_aaaaaaaa", "exam", "시험 전날")
        assert not await s.pick("dev_aaaaaaaa", "exam", "면접 전날")      # 같은 기기 같은 사례 두 번째
        assert await s.pick("dev_aaaaaaaa", "funeral", "장례식")           # 다른 사례는 새 한 표
        assert await s.pick("dev_bbbbbbbb", "exam", "면접 전날")
        r = await s.ratios("exam")
        assert not r["ready"] and r["options"] == {}                       # 2표 — 아직 숨김
    run(go())


def test_ratios_hidden_until_min_total():
    async def go():
        s = SearchPicks()
        for i in range(MIN_TOTAL - 1):
            assert await s.pick(f"dev_{i:08d}", "exam", OPTS[i % 2])
        assert (await s.ratios("exam")) == {"ready": False, "total": 0, "options": {}}
        assert await s.pick("dev_last0000", "exam", "발표")
        r = await s.ratios("exam")
        assert r["ready"] and r["total"] == MIN_TOTAL
        assert r["options"] == {"시험 전날": 10, "면접 전날": 9, "발표": 1}
    run(go())


def test_bad_input_and_caps_are_ignored():
    async def go():
        s = SearchPicks()
        assert not await s.pick("dev_aaaaaaaa", "Exam", "시험")            # 대문자 사례 id
        assert not await s.pick("dev_aaaaaaaa", "ex", "x" * 13)             # 보기 너무 김
        assert not await s.pick("dev_aaaaaaaa", "ex", "<b>")                # 허용 밖 문자
        assert not await s.pick("dev_aaaaaaaa", "ex", "  ")
        assert not await s.pick("", "ex", "시험")
        assert not await s.pick("dev_aaaaaaaa", "ex", "시험", internal=True)   # 운영자
        for i in range(6):
            assert await s.pick(f"dev_opt{i:05d}", "capcase", f"보기{i}")
        assert not await s.pick("dev_opt99999", "capcase", "일곱째")        # 보기 종류 상한
        assert (await s.ratios("../x"))["ready"] is False
    run(go())


def test_failure_does_not_raise():
    class Boom:
        async def sismember(self, *a): raise ConnectionError("redis down")
        async def hgetall(self, *a): raise ConnectionError("redis down")
    async def go():
        s = SearchPicks(Boom())
        assert await s.pick("dev_aaaaaaaa", "exam", "시험") is False
        assert (await s.ratios("exam"))["ready"] is False
    run(go())


def test_http_endpoints_roundtrip_and_validation():
    c = _fresh()
    for i in range(MIN_TOTAL):
        r = c.post("/api/v1/search2/pick", json={"visitorId": f"dev_http_{i:04d}", "caseId": "exam", "option": OPTS[i % 4]})
        assert r.status_code == 204
    assert c.post("/api/v1/search2/pick", json={"visitorId": "dev_http_0000", "caseId": "exam", "option": "발표"}).status_code == 204   # 중복도 204
    r = c.get("/api/v1/search2/picks", params={"case": "exam"})
    assert r.status_code == 200
    body = r.json()
    assert body["ready"] and body["total"] == MIN_TOTAL and sum(body["options"].values()) == MIN_TOTAL
    assert body["options"]["시험 전날"] == 5
    assert "max-age" in r.headers["cache-control"]
    assert c.get("/api/v1/search2/picks", params={"case": "nothing"}).json() == {"ready": False, "total": 0, "options": {}}
    for bad in ({"visitorId": "short", "caseId": "exam", "option": "발표"},
                {"visitorId": "dev_http_9999", "caseId": "Exam!", "option": "발표"},
                {"visitorId": "dev_http_9999", "caseId": "exam", "option": "x" * 40},
                {"visitorId": "dev_http_9999", "caseId": "exam", "option": "<script>"}):
        assert c.post("/api/v1/search2/pick", json=bad).status_code == 422
    assert c.get("/api/v1/search2/picks", params={"case": "../etc"}).status_code == 422
    assert c.get("/api/v1/search2/picks").status_code == 422
    assert c.post("/api/search2/pick", json={}).status_code in (404, 405)    # 옛 경로 별칭은 없다 (처음부터 v1)


def test_operator_votes_are_not_counted(monkeypatch):
    c = _fresh()
    monkeypatch.setattr(internal, "INTERNAL_IDS", frozenset({"dev_operator1"}))
    assert c.post("/api/v1/search2/pick", json={"visitorId": "dev_operator1", "caseId": "exam", "option": "발표"}).status_code == 204
    assert run(SEARCH_PICKS.picks.kv.hgetall("mg:sp:cnt:exam")) == {}


def test_game_id_path_shares_the_same_counts():
    """게임 id 주소 /api/v1/search/… (2026-11-26 게임 독립) — 옛 /search2/ 와 같은 표를 센다 (화면은 새 주소, 옛 화면은 옛 주소)"""
    c = _fresh()
    for i in range(MIN_TOTAL):
        path = "/api/v1/search/pick" if i % 2 else "/api/v1/search2/pick"
        assert c.post(path, json={"visitorId": f"dev_gid_{i:04d}", "caseId": "exam", "option": OPTS[i % 4]}).status_code == 204
    a = c.get("/api/v1/search/picks", params={"case": "exam"}).json()
    assert a == c.get("/api/v1/search2/picks", params={"case": "exam"}).json() and a["total"] == MIN_TOTAL
    assert c.post("/api/v1/search/pick", json={"visitorId": "short", "caseId": "exam", "option": "발표"}).status_code == 422
