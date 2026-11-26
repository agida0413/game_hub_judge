"""
게임 서버의 카탈로그 읽기 — 공개 규칙 · 오늘의 사건 · 미디어 · 준비 상태 · 배치 서비스 이벤트

TEST_READER_DATABASE_URL 이 있으면 배치 서비스가 만든 게임용 뷰를 읽기 전용 계정으로 읽는 계약 테스트도 돈다
  (먼저 case-batch 에서 migrate --seed 를 실행해 둔 DB, 예: postgresql://makgan_reader:makgan_reader@localhost:5433/makgan)
"""
import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest
from tests.fastclient import FastClient as TestClient   # TestClient 와 같은 모양 · 요청당 수십 ms → 몇 ms

from makgan_contract.catalog import content_of
from makgan_contract.events import CASE_PUBLISHED, make_event
from makgan_contract.models import Case
from makgan_contract.seeds import SEED_DIR, seed_case
from app.catalog.base import CaseCatalog
from app.catalog.events import handle_event
from app.catalog.memory import MemoryCaseCatalog
from app.core.config import Settings
from app.main import create_app
from app.modes.single.store_memory import MemorySingleStore

NOW = datetime.now(timezone.utc)


def new_case(case_id, title="시험 사건") -> Case:
    c = content_of(seed_case("pudding"))
    c["id"], c["title"] = case_id, title
    return Case.model_validate(c)


def test_visibility_rules():
    cat = MemoryCaseCatalog()
    cat.put(new_case("later"), published_at=NOW + timedelta(hours=2), publish_date=(NOW + timedelta(days=1)).date())
    cat.put(new_case("old"), status="archived", published_at=NOW - timedelta(days=3))
    cat.put(new_case("fresh"), published_at=NOW - timedelta(minutes=1), publish_date=NOW.date())

    async def body():
        items, total = await cat.list_public(NOW)
        ids = [c["id"] for c in items]
        assert ids[0] == "fresh" and total == 1 + len(list(SEED_DIR.glob("*.json")))            # 최근 → 쉬운 순
        assert [i for i in ids if i in ("pudding", "piano", "speaker")] == ["pudding", "piano", "speaker"]
        assert items[0]["dailyDate"] == NOW.date().isoformat() and items[0]["source"] == "manual"
        assert await cat.get_public("later", NOW) is None                                # 예약 — 아직 안 보임
        assert (await cat.get_public("later", NOW + timedelta(hours=3))).id == "later"
        assert (await cat.get_public("old", NOW)).id == "old"                            # 보관 — 진행 중 재판은 열람
        assert await cat.get_public("old", NOW, include_archived=False) is None          # 새 재판은 불가
        assert (await cat.daily(NOW.date(), NOW)).id == "fresh"
    asyncio.run(body())


def test_api_today_media_and_ready():
    cat = MemoryCaseCatalog()
    cat.put(new_case("today-case"), published_at=NOW - timedelta(minutes=1),
            publish_date=(NOW + timedelta(hours=9)).date())
    cat.put_asset("a" * 24, "image/webp", b"RIFF0000WEBPVP8 ")
    client = TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, cases=cat, typing_delay=0))
    data = client.get("/api/cases").json()
    assert data["today"] == "today-case" and data["cases"][0]["id"] == "today-case"
    assert client.get("/api/cases/today").json()["case"]["id"] == "today-case"
    res = client.get("/api/media/" + "a" * 24)
    assert res.status_code == 200 and res.headers["content-type"] == "image/webp" and "immutable" in res.headers["cache-control"]
    assert client.get("/api/media/" + "a" * 24, headers={"If-None-Match": res.headers["etag"]}).status_code == 304
    assert client.get("/api/media/zzz").status_code == 404
    assert client.get("/api/ready").json() == {"ready": True, "storeOk": True, "catalogOk": True, "degraded": False}


class NotReady(MemoryCaseCatalog):
    async def ready(self):
        return False


def test_not_ready_until_batch_migrated():
    client = TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, cases=NotReady(), typing_delay=0))
    with client:
        res = client.get("/api/ready")
        assert res.status_code == 503 and res.json()["catalogOk"] is False
        assert client.get("/api/health").status_code == 200        # 살아는 있음 (liveness 는 통과)


def test_batch_event_invalidates_cache():
    class Spy(CaseCatalog):
        def __init__(self):
            self.dropped = []

        def invalidate(self, case_id=None):
            self.dropped.append(case_id)

        async def list_public(self, *a, **k): ...
        async def get_public(self, *a, **k): ...
        async def daily(self, *a, **k): ...
        async def get_asset(self, *a, **k): ...

    spy = Spy()
    assert handle_event(spy, make_event(CASE_PUBLISHED, "daily-1"))["type"] == CASE_PUBLISHED
    assert handle_event(spy, b"not json") is None and handle_event(spy, '{"type": "unknown"}') is None
    assert spy.dropped == ["daily-1"]


@pytest.mark.skipif(not os.getenv("TEST_READER_DATABASE_URL"), reason="TEST_READER_DATABASE_URL 필요")
def test_reads_batch_views_with_reader_account():
    from app.catalog.postgres import PostgresCaseCatalog

    async def body():
        cat = PostgresCaseCatalog(os.environ["TEST_READER_DATABASE_URL"], cache_sec=0)
        await cat.init()
        try:
            assert await cat.ready()
            items, total = await cat.list_public(datetime.now(timezone.utc))
            assert {"pudding", "piano", "speaker"} <= {c["id"] for c in items} and total >= 3
            assert (await cat.get_public("pudding", datetime.now(timezone.utc))).evidence
        finally:
            await cat.close()
    asyncio.run(body())



def test_media_from_s3_via_view():
    """게임용 뷰의 storage=s3 행은 S3 에서 읽어 내보낸다 (DB 에는 위치만)"""
    from app.catalog.postgres import PostgresCaseCatalog

    class Rows:
        async def fetchrow(self, sql, asset_id):
            assert "object_key" in sql
            return {"s3": {"mime": "image/webp", "data": None, "storage": "s3", "object_key": "media/ab/ab12"},
                    "db": {"mime": "image/png", "data": b"PNGDATA", "storage": "db", "object_key": None}}.get(asset_id)

    class Blobs:
        async def get(self, key):
            return b"FROM-S3:" + key.encode()

    cat = PostgresCaseCatalog("postgresql://unused", blobs=Blobs())
    cat.pool = Rows()

    async def body():
        assert await cat.get_asset("s3") == ("image/webp", b"FROM-S3:media/ab/ab12")
        assert await cat.get_asset("db") == ("image/png", b"PNGDATA")
        assert await cat.get_asset("none") is None
    asyncio.run(body())


def test_s3_reader_pool_and_single_thread_read():
    """S3 연결 묶음 32 (기본 10 은 사진이 몰리면 넘쳐 연결을 버린다 — 운영 11/24 경고) · 받기와 본문 읽기를 한 번에, 다 읽으면 닫는다"""
    from app.catalog.storage import S3_POOL, S3Reader

    reader = S3Reader("unit-test-bucket", region="ap-northeast-2")       # 클라이언트만 만든다 (네트워크 없음)
    assert reader.client.meta.config.max_pool_connections == S3_POOL >= 32

    class Body:
        closed = False

        def read(self):
            return b"IMG"

        def close(self):
            Body.closed = True

    class Client:
        calls = []

        def get_object(self, **kw):
            Client.calls.append(kw)
            return {"Body": Body()}

    reader.client = Client()
    assert asyncio.run(reader.get("media/ab/ab12")) == b"IMG"
    assert Client.calls == [{"Bucket": "unit-test-bucket", "Key": "media/ab/ab12"}] and Body.closed


def test_cast_endpoint_empty_without_images():
    client = TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, cases=MemoryCaseCatalog(), typing_delay=0))
    assert client.get("/api/cast").json() == {"cast": {}}
