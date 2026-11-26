"""성능 캐시 — 오늘의 사건 · 사건 상세 바이트 · 상태 확인. 응답 모양은 그대로, 공개 여부 판정은 요청마다"""
import asyncio
import json
from datetime import datetime, timedelta, timezone

from tests.fastclient import FastClient as TestClient

from makgan_contract.catalog import content_of
from makgan_contract.models import Case
from makgan_contract.seeds import seed_case
from app.catalog.base import json_bytes
from app.catalog.memory import MemoryCaseCatalog
from app.catalog.postgres import PostgresCaseCatalog
from app.core.config import Settings
from app.main import create_app
from app.modes.single.store_memory import MemorySingleStore

NOW = datetime(2026, 11, 25, 3, 10, 20, tzinfo=timezone.utc)


class FakePool:
    """fetchval · fetchrow 호출 수를 센다"""
    def __init__(self, row):
        self.row, self.vals, self.rows = row, 0, 0

    async def fetchval(self, *a):
        self.vals += 1
        return "c1"

    async def fetchrow(self, *a):
        self.rows += 1
        return self.row


def _case(cid="c1") -> Case:
    c = content_of(seed_case("pudding"))
    c["id"] = cid
    return Case.model_validate(c)


def _row(case, published_at):
    return {"id": case.id, "status": "published", "source": "manual", "content": case.model_dump(by_alias=True, mode="json"),
            "publish_date": None, "published_at": published_at}


def test_daily_same_minute_one_query():
    case = _case()
    pool = FakePool(_row(case, NOW - timedelta(days=1)))
    cat = PostgresCaseCatalog("x", cache_sec=30)
    cat.pool = pool

    async def body():
        a = await cat.daily(NOW.date(), NOW)
        b = await cat.daily(NOW.date(), NOW + timedelta(seconds=20))
        assert a.id == b.id == "c1" and pool.vals == 1
        await cat.daily(NOW.date(), NOW + timedelta(minutes=1))         # 분이 바뀌면 다시
        assert pool.vals == 2
        cat.invalidate()                                                 # 배치 이벤트 — 바로 비움
        await cat.daily(NOW.date(), NOW)
        assert pool.vals == 3
    asyncio.run(body())


def test_daily_none_is_cached_and_ttl0_is_live():
    class Empty(FakePool):
        async def fetchval(self, *a):
            self.vals += 1
            return None
    pool = Empty(None)
    cat = PostgresCaseCatalog("x", cache_sec=30)
    cat.pool = pool

    async def body():
        assert await cat.daily(NOW.date(), NOW) is None
        assert await cat.daily(NOW.date(), NOW) is None
        assert pool.vals == 1
        zero = PostgresCaseCatalog("x", cache_sec=0)
        zero.pool = pool
        await zero.daily(NOW.date(), NOW)
        await zero.daily(NOW.date(), NOW)
        assert pool.vals == 3                                            # TTL 0 — 캐시 없음
    asyncio.run(body())


def test_public_json_bytes_same_and_visibility_each_request():
    case = _case()
    published = NOW + timedelta(hours=1)                                 # 예약 — 아직 숨김
    pool = FakePool(_row(case, published))
    cat = PostgresCaseCatalog("x", cache_sec=30)
    cat.pool = pool

    async def body():
        assert await cat.public_json("c1", NOW) is None                  # 숨김
        got = await cat.public_json("c1", published + timedelta(seconds=1))
        again = await cat.public_json("c1", published + timedelta(seconds=2))
        assert got is again and pool.rows == 1                           # 바이트는 한 번만 만든다
        assert await cat.public_json("c1", NOW) is None                  # 캐시돼 있어도 다시 숨김 판정
        row = await cat._row("c1")
        expect = json.dumps(row.with_meta().public_view(), ensure_ascii=False, separators=(",", ":")).encode()
        assert got == expect == json_bytes(row.with_meta().public_view())
        cat.invalidate("c1")
        await cat.public_json("c1", published + timedelta(seconds=3))
        assert pool.rows == 2                                            # 이벤트를 받으면 바이트도 새로
    asyncio.run(body())


def _client():
    cat = MemoryCaseCatalog()
    return TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, cases=cat, typing_delay=0)), cat


def test_case_detail_response_shape():
    c, cat = _client()
    r = c.get("/api/cases/pudding")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.headers["cache-control"] == "private, no-store" and r.headers["vary"].startswith("Authorization")
    row = cat._cases["pudding"]
    assert r.content == json.dumps(row.with_meta().public_view(), ensure_ascii=False, separators=(",", ":")).encode()
    nf = c.get("/api/cases/none")
    assert nf.status_code == 404 and nf.json()["error"]["code"] == "case_not_found" if "error" in nf.json() else nf.status_code == 404


def test_case_list_response_shape():
    c, _ = _client()
    r = c.get("/api/cases")
    assert r.status_code == 200 and r.headers["content-type"] == "application/json"
    assert r.headers["cache-control"] == "private, no-store"
    d = r.json()
    assert set(d) >= {"cases", "total", "today", "earlyAccess", "modes"} and d["earlyAccess"] is False
    assert r.content == json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode()


def test_health_cache(monkeypatch):
    calls = {"n": 0}
    c, cat = _client()
    orig = cat.ping

    async def counting():
        calls["n"] += 1
        return await orig()
    cat.ping = counting
    a, b = c.get("/api/health").json(), c.get("/api/health").json()
    assert a == b and calls["n"] == 1                                    # 5초 안 — 한 번만 확인

    monkeypatch.setenv("HEALTH_CACHE_SEC", "0")
    c2, cat2 = _client()
    orig2 = cat2.ping

    async def counting2():
        calls["n"] += 1
        return await orig2()
    cat2.ping = counting2
    c2.get("/api/health"), c2.get("/api/health")
    assert calls["n"] == 3                                               # TTL 0 — 매번
