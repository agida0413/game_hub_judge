"""
PostgreSQL 카탈로그 (읽기 전용) — 배치 서비스가 공개한 게임용 뷰만 읽는다

  catalog_game_cases · catalog_game_media  (형식: makgan_contract/catalog.py)
  계정: 읽기 전용(makgan_reader) — 테이블 · 배치 기록은 볼 수 없고 쓰기는 DB 가 거부한다
캐시
  목록 CASE_CACHE_SEC, 상세 2배. 배치 서비스 이벤트를 받으면 즉시 비운다 (못 받아도 TTL 이 지나면 반영)
  발행 예약(published_at 미래)은 조회 시각으로 걸러서 캐시와 무관하게 정확
"""
import asyncio
import json
import logging
import time
from datetime import date, datetime
from typing import List, Optional, Tuple

import asyncpg

from makgan_contract.catalog import GAME_CASES_VIEW, GAME_CAST_VIEW, GAME_MEDIA_VIEW
from makgan_contract.models import Case

from app.catalog.base import CaseCatalog, GameCase, json_bytes

logger = logging.getLogger(__name__)


class _NoResetConnection(asyncpg.Connection):
    """연결을 풀에 돌려줄 때의 초기화 쿼리를 생략 — 읽기 전용 · 세션 설정 없음 (asyncpg 0.30+)"""

    def get_reset_query(self):
        return ""


async def _init_conn(conn):
    for t in ("jsonb", "json"):
        await conn.set_type_codec(t, encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


class _TTLCache:
    def __init__(self, ttl: float, size: int = 256):
        self.ttl, self.size, self._d = ttl, size, {}

    def get(self, key):
        hit = self._d.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        self._d.pop(key, None)
        return None

    def put(self, key, value):
        if len(self._d) >= self.size:
            self._d.pop(next(iter(self._d)))
        self._d[key] = (time.monotonic() + self.ttl, value)

    def drop(self, key=None):
        if key is None:
            self._d.clear()
        else:
            self._d.pop(key, None)


class PostgresCaseCatalog(CaseCatalog):
    name = "postgres"

    def __init__(self, dsn: str, *, cache_sec: float = 30, pool_max: int = 5, blobs=None):
        self.dsn, self.pool_max = dsn, pool_max
        self.blobs = blobs          # S3Reader — storage=s3 인 미디어를 읽을 때
        self.pool: Optional[asyncpg.Pool] = None
        self._lock = asyncio.Lock()
        self._list = _TTLCache(cache_sec, 64)
        self._cases = _TTLCache(cache_sec * 2, 256)

    async def init(self, attempts: int = 5) -> None:
        """
        연결 — 실패해도 서버는 뜬다 (readiness 만 꺼진 채로, 요청 때 다시 연결).
        첫 설치 때는 DB 기동 · 네트워크 정책 적용 · 배치 서비스가 읽기 전용 계정을 만들기 전이라 접속이 안 될 수 있다
        """
        for i in range(1, attempts + 1):
            if await self._connect(log=i == attempts):
                return
            await asyncio.sleep(2)

    async def _connect(self, log: bool = True) -> bool:
        if self.pool:
            return True
        async with self._lock:
            if self.pool:
                return True
            try:
                self.pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=self.pool_max, init=_init_conn, connection_class=_NoResetConnection,
                                                      command_timeout=15)
                logger.info("카탈로그 DB 연결됨 (읽기 전용 계정)")
                return True
            except (OSError, asyncpg.PostgresError, asyncio.TimeoutError) as e:
                if log:
                    logger.warning(f"카탈로그 DB 연결 안 됨 — 준비 전으로 두고 요청 때 다시 시도 error={type(e).__name__}: {e}")
                return False

    async def _pool(self) -> asyncpg.Pool:
        if not await self._connect():
            raise ConnectionError("카탈로그 DB 에 연결할 수 없습니다")
        return self.pool

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
            self.pool = None

    async def ping(self) -> bool:
        try:
            return await (await self._pool()).fetchval("SELECT 1") == 1
        except Exception:  # noqa: BLE001
            return False

    async def ready(self) -> bool:
        try:
            await (await self._pool()).fetchval(f"SELECT 1 FROM {GAME_CASES_VIEW} LIMIT 1")
            return True
        except Exception:  # noqa: BLE001  — 뷰가 아직 없음(배치 서비스 마이그레이션 전) · 권한 없음 · DB 다운
            return False

    def invalidate(self, case_id: Optional[str] = None) -> None:
        self._list.drop()
        self._cases.drop(case_id)

    # ------------------------------------------------------------------ 읽기
    async def list_public(self, now: datetime, *, limit: int = 50, offset: int = 0) -> Tuple[List[dict], int]:
        key = (limit, offset, now.replace(second=0, microsecond=0))   # 분 단위 → 예약 시각을 지나면 1분 안에 보임
        hit = self._list.get(key)
        if hit:
            return hit
        rows = await (await self._pool()).fetch(
            f"SELECT id, status, source, summary, publish_date, published_at, count(*) OVER () AS total "
            f"FROM {GAME_CASES_VIEW} "
            "WHERE (status = 'published' AND published_at <= $1) OR status = 'scheduled' "
            "ORDER BY published_at DESC, difficulty, id "
            "LIMIT $2 OFFSET $3", now, limit, offset)
        items = []
        for r in rows:
            summary = r["summary"]
            if isinstance(summary, str):
                summary = json.loads(summary)
            item = {**summary, "publishedAt": r["published_at"].isoformat(),
                    "dailyDate": r["publish_date"].isoformat() if r["publish_date"] else None, "source": r["source"]}
            if r["status"] == "scheduled":
                item["locked"] = True
                item["opensAt"] = r["published_at"].isoformat()
            items.append(item)
        result = (items, rows[0]["total"] if rows else 0)
        self._list.put(key, result)
        return result

    async def _row(self, case_id: str) -> Optional[GameCase]:
        row = self._cases.get(case_id)
        if row is None:
            r = await (await self._pool()).fetchrow(
                f"SELECT id, status, source, content, publish_date, published_at FROM {GAME_CASES_VIEW} WHERE id = $1",
                case_id)
            if not r:
                return None
            content = r["content"]
            if isinstance(content, str):
                content = json.loads(content)
            row = GameCase(id=r["id"], status=r["status"], source=r["source"],
                           case=Case.model_validate(content),
                           publish_date=r["publish_date"], published_at=r["published_at"])
            self._cases.put(case_id, row)
        return row

    async def get_locked_info(self, case_id: str) -> Optional[dict]:
        """scheduled 사건의 잠금 정보 — 클라이언트가 직접 URL 입력 시 안내용"""
        row = await self._row(case_id)
        if row and row.locked:
            return {"locked": True, "opensAt": row.published_at.isoformat() if row.published_at else None}
        return None

    async def get_public(self, case_id: str, now: datetime, *, include_archived: bool = True,
                         early: bool = False) -> Optional[Case]:
        row = await self._row(case_id)
        return row.with_meta() if row and row.visible(now, include_archived, early) else None

    async def daily(self, day: date, now: datetime) -> Optional[Case]:
        key = ("daily", day, now.replace(second=0, microsecond=0))   # 분 단위 — 목록 캐시와 같은 규칙. 없음도 캐시(튜플)
        hit = self._list.get(key)
        if hit is not None:
            (case_id,) = hit
        else:
            case_id = await (await self._pool()).fetchval(
                f"SELECT id FROM {GAME_CASES_VIEW} WHERE publish_date = $1 AND status = 'published' AND published_at <= $2",
                day, now)
            self._list.put(key, (case_id,))
        return await self.get_public(case_id, now, include_archived=False) if case_id else None

    async def public_json(self, case_id: str, now: datetime) -> Optional[bytes]:
        """사건 상세 응답 바이트 — 행마다 한 번만 만든다(행 캐시와 함께 사라짐). 공개 여부는 요청마다 판정"""
        row = await self._row(case_id)
        if not row or not row.visible(now, True):
            return None
        if row.public_bytes is None:
            row.public_bytes = json_bytes(row.with_meta().public_view())
        return row.public_bytes

    async def cast(self) -> dict:
        hit = self._list.get("cast")
        if hit is not None:
            return hit
        try:
            rows = await (await self._pool()).fetch(f"SELECT role, mood, src FROM {GAME_CAST_VIEW}")
        except asyncpg.UndefinedTableError:      # 배치 서비스 004 마이그레이션 전
            rows = []
        out: dict = {}
        for r in rows:
            out.setdefault(r["role"], {})[r["mood"]] = r["src"]
        self._list.put("cast", out)
        return out

    async def get_asset(self, asset_id: str) -> Optional[Tuple[str, bytes]]:
        r = await (await self._pool()).fetchrow(
            f"SELECT mime, data, storage, object_key FROM {GAME_MEDIA_VIEW} WHERE id = $1", asset_id)
        if not r:
            return None
        if r["storage"] == "s3":
            if not self.blobs:
                raise RuntimeError("S3 에 있는 미디어인데 MEDIA_S3_BUCKET 이 설정되지 않았습니다")
            return r["mime"], await self.blobs.get(r["object_key"])
        return r["mime"], bytes(r["data"])
