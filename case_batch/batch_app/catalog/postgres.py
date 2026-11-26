"""
PostgreSQL 카탈로그 (asyncpg) — 배치 서비스가 소유하는 테이블에 쓰기

  - 마이그레이션: catalog/migrations/NNN_*.sql 을 순서대로, schema_migrations 에 기록 (advisory lock 으로 동시 실행 방지)
  - 게임 서버용 읽기 전용 계정(CATALOG_READER_USER)을 만들고 게임용 뷰 두 개에만 SELECT 권한을 준다
  - 게임에 보이는 변화(발행 · 보관 · 미디어 · 시드 갱신)는 커밋 뒤 이벤트로 알린다
"""
import asyncio
import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import asyncpg

from makgan_contract.catalog import (GAME_CASES_VIEW, GAME_CAST_VIEW, GAME_MEDIA_VIEW, content_of, hash_content,
                                      media_object_key, media_url, strip_media, summary_of)
from makgan_contract.events import CASE_ARCHIVED, CASE_PUBLISHED, CASE_UPDATED, MEDIA_UPDATED
from makgan_contract.models import Case

from batch_app.catalog.base import (BatchRun, CaseCatalog, CaseRecord, CaseSource, CaseStatus, CatalogError,
                                    MediaAsset)
from batch_app.events import EventPublisher

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION_LOCK = 7_351_001          # pg_advisory_lock 키 (여러 파드가 동시에 migrate 해도 한 번만)
CASE_COLUMNS = ("id, status, source, content, content_hash, publish_date, published_at, note, generator, "
                "created_at, updated_at")


async def _init_conn(conn):
    for t in ("jsonb", "json"):
        await conn.set_type_codec(t, encoder=lambda v: json.dumps(v, ensure_ascii=False), decoder=json.loads,
                                  schema="pg_catalog")


def _rec(row) -> CaseRecord:
    return CaseRecord(id=row["id"], status=CaseStatus(row["status"]), source=CaseSource(row["source"]),
                      case=Case.model_validate(row["content"]), content_hash=row["content_hash"],
                      publish_date=row["publish_date"], published_at=row["published_at"], note=row["note"],
                      generator=row["generator"], created_at=row["created_at"], updated_at=row["updated_at"])


def _run(row) -> BatchRun:
    return BatchRun(id=row["id"], run_date=row["run_date"], trigger=row["trigger"], status=row["status"],
                    action=row["action"], case_id=row["case_id"], detail=row["detail"] or {},
                    started_at=row["started_at"], finished_at=row["finished_at"])


class PostgresCaseCatalog(CaseCatalog):
    name = "postgres"

    def __init__(self, dsn: str, *, pool_max: int = 3, events: Optional[EventPublisher] = None, blobs=None):
        super().__init__(events, blobs)
        self.dsn, self.pool_max = dsn, pool_max
        self.pool: Optional[asyncpg.Pool] = None

    async def init(self, attempts: int = 15) -> None:  # noqa: D401
        """연결 — 막 뜬 파드는 DB 기동 · 네트워크 정책 적용을 몇 초 기다려야 할 수 있어 재시도"""
        for i in range(1, attempts + 1):
            if self.pool:
                return
            try:
                self.pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=self.pool_max, init=_init_conn,
                                                      command_timeout=30)
            except (OSError, asyncpg.CannotConnectNowError, asyncpg.TooManyConnectionsError) as e:
                if i == attempts:
                    raise
                logger.warning(f"DB 연결 대기 attempt={i}/{attempts} error={type(e).__name__}")
                await asyncio.sleep(2)

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
            self.pool = None

    async def ping(self) -> bool:
        try:
            return await self.pool.fetchval("SELECT 1") == 1
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------------ 마이그레이션
    async def migrate(self) -> List[str]:
        applied = []
        async with self.pool.acquire() as conn:
            await conn.execute("SELECT pg_advisory_lock($1)", MIGRATION_LOCK)
            try:
                await conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                                   "(version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
                done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
                for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                    version = path.stem
                    if version in done:
                        continue
                    async with conn.transaction():
                        await conn.execute(path.read_text(encoding="utf-8"))
                        await conn.execute("INSERT INTO schema_migrations (version) VALUES ($1)", version)
                    applied.append(version)
                    logger.info(f"마이그레이션 적용 version={version}")
            finally:
                await conn.execute("SELECT pg_advisory_unlock($1)", MIGRATION_LOCK)
        return applied

    async def ensure_auth_role(self, user: str, password: str) -> None:
        """인증 서비스 전용 계정 — auth 스키마의 주인일 뿐 슈퍼유저 · DB 생성 · 역할 생성 권한 없음.
        사건 카탈로그(public)의 테이블은 읽지도 못한다 (인증 서비스가 뚫려도 사건 정답 · 다른 스키마 · OS 명령은 막힘).
        이미 있던 auth 스키마 · 테이블(예전엔 테이블 주인 계정이 만들었음)은 이 계정 소유로 넘긴다"""
        if not password:
            return
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT set_config('makgan.auth_user', $1, true), "
                               "set_config('makgan.auth_pw', $2, true)", user, password)
            await conn.execute("""
                DO $$
                DECLARE u text := current_setting('makgan.auth_user');
                        p text := current_setting('makgan.auth_pw');
                        r record;
                BEGIN
                    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = u) THEN
                        EXECUTE format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L', u, p);
                    ELSE
                        EXECUTE format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L', u, p);
                    END IF;
                    EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), u);
                    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', u);
                    IF NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'auth') THEN
                        EXECUTE format('CREATE SCHEMA auth AUTHORIZATION %I', u);
                    ELSE
                        EXECUTE format('ALTER SCHEMA auth OWNER TO %I', u);
                    END IF;
                    -- 테이블 · 뷰 (테이블에 딸린 시퀀스 · 인덱스는 테이블을 따라 넘어간다)
                    FOR r IN SELECT c.oid::regclass AS obj, c.relkind FROM pg_class c
                             JOIN pg_namespace n ON n.oid = c.relnamespace
                             WHERE n.nspname = 'auth' AND c.relkind IN ('r', 'p', 'v', 'm') LOOP
                        EXECUTE format('ALTER %s %s OWNER TO %I',
                                       CASE r.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' ELSE 'TABLE' END,
                                       r.obj, u);
                    END LOOP;
                    -- 테이블에 딸리지 않은 시퀀스
                    FOR r IN SELECT c.oid::regclass AS obj FROM pg_class c
                             JOIN pg_namespace n ON n.oid = c.relnamespace
                             WHERE n.nspname = 'auth' AND c.relkind = 'S'
                               AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.objid = c.oid AND d.deptype IN ('a', 'i')) LOOP
                        EXECUTE format('ALTER SEQUENCE %s OWNER TO %I', r.obj, u);
                    END LOOP;
                END $$""")
        logger.info(f"인증 서비스 계정 준비 user={user} (auth 스키마 주인 · 슈퍼유저 아님)")

    async def ensure_ops_reader(self, user: str, password: str) -> None:
        """운영자 조회 계정 (DBeaver · psql 로 데이터 확인용) — public · auth 스키마 전부 SELECT 만. 쓰기 · DDL 불가,
        실수로 UPDATE/DELETE 를 눌러도 DB 가 거부한다. 세션 기본값도 읽기 전용 트랜잭션 · 문장당 30초 제한"""
        if not password:
            return
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT set_config('makgan.ops_user', $1, true), "
                               "set_config('makgan.ops_pw', $2, true)", user, password)
            await conn.execute("""
                DO $$
                DECLARE u text := current_setting('makgan.ops_user');
                        p text := current_setting('makgan.ops_pw');
                        s text;
                BEGIN
                    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = u) THEN
                        EXECUTE format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L', u, p);
                    ELSE
                        EXECUTE format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L', u, p);
                    END IF;
                    EXECUTE format('ALTER ROLE %I SET default_transaction_read_only = on', u);
                    EXECUTE format('ALTER ROLE %I SET statement_timeout = %L', u, '30s');
                    EXECUTE format('ALTER ROLE %I CONNECTION LIMIT 3', u);
                    EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), u);
                    FOREACH s IN ARRAY ARRAY['public', 'auth'] LOOP
                        IF EXISTS (SELECT FROM pg_namespace WHERE nspname = s) THEN
                            EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', s, u);
                            EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO %I', s, u);
                        END IF;
                    END LOOP;
                    -- 앞으로 만들어질 사건 테이블도 (테이블 주인 = 이 마이그레이션을 실행하는 계정)
                    EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO %I', u);
                    -- 인증 서비스가 나중에 만드는 auth 테이블도 (그 테이블의 주인 = auth 스키마 주인)
                    IF EXISTS (SELECT FROM pg_namespace WHERE nspname = 'auth') THEN
                        EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA auth GRANT SELECT ON TABLES TO %I',
                                       (SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'auth'), u);
                    END IF;
                END $$""")
        logger.info(f"운영자 조회 계정 준비 user={user} (SELECT 만 · 읽기 전용 트랜잭션)")

    async def ensure_reader(self, user: str, password: str) -> None:
        """게임 서버용 읽기 전용 계정 — 게임용 뷰 두 개만 SELECT (테이블 · 배치 기록은 볼 수 없음)"""
        if not password:
            return
        async with self.pool.acquire() as conn, conn.transaction():
            # DDL 에는 바인드 변수를 못 쓰므로 세션 설정으로 넘겨 format(%I, %L) 로 안전하게 인용
            await conn.execute("SELECT set_config('makgan.reader_user', $1, true), "
                               "set_config('makgan.reader_pw', $2, true)", user, password)
            await conn.execute(f"""
                DO $$
                DECLARE u text := current_setting('makgan.reader_user');
                        p text := current_setting('makgan.reader_pw');
                BEGIN
                    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = u) THEN
                        EXECUTE format('CREATE ROLE %I LOGIN PASSWORD %L', u, p);
                    ELSE
                        EXECUTE format('ALTER ROLE %I LOGIN PASSWORD %L', u, p);
                    END IF;
                    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', u);
                    EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', u);
                    EXECUTE format('GRANT SELECT ON {GAME_CASES_VIEW}, {GAME_MEDIA_VIEW}, {GAME_CAST_VIEW} TO %I', u);
                    -- 새 게임 생성물 뷰 (마이그레이션 011 — 공개 · 예약 · 보관만). 화면 연결은 아직 꺼져 있다
                    IF to_regclass('public.catalog_game_contents') IS NOT NULL THEN
                        EXECUTE format('GRANT SELECT ON catalog_game_contents TO %I', u);
                    END IF;
                END $$""")
        logger.info(f"읽기 전용 계정 준비 user={user} views={GAME_CASES_VIEW},{GAME_MEDIA_VIEW},{GAME_CAST_VIEW}")

    async def asset(self, asset_id: str) -> Optional[MediaAsset]:
        row = await self.pool.fetchrow("SELECT * FROM media_assets WHERE id = $1", asset_id)
        if not row:
            return None
        if row["storage"] == "s3":
            if not self.blobs:
                raise CatalogError(f"{asset_id} 는 S3 에 있습니다 — MEDIA_STORAGE=s3 · MEDIA_S3_BUCKET 설정 필요")
            data = await self.blobs.get(row["object_key"])
        else:
            data = bytes(row["data"])
        return MediaAsset(id=row["id"], mime=row["mime"], data=data, kind=row["kind"], storage=row["storage"],
                          object_key=row["object_key"], width=row["width"], height=row["height"],
                          case_id=row["case_id"], meta=row["meta"], created_at=row["created_at"])

    # ------------------------------------------------------------------ 관리
    async def record(self, case_id: str) -> Optional[CaseRecord]:
        row = await self.pool.fetchrow(f"SELECT {CASE_COLUMNS} FROM cases WHERE id = $1", case_id)
        return _rec(row) if row else None

    async def records(self, status: Optional[CaseStatus] = None, limit: int = 50) -> List[CaseRecord]:
        rows = await self.pool.fetch(
            f"SELECT {CASE_COLUMNS} FROM cases WHERE ($1::text IS NULL OR status = $1) "
            "ORDER BY updated_at DESC LIMIT $2", status.value if status else None, limit)
        return [_rec(r) for r in rows]

    async def save(self, case: Case, *, source: CaseSource, status: CaseStatus = CaseStatus.DRAFT,
                   note: Optional[str] = None, generator: Optional[dict] = None, replace: bool = False) -> CaseRecord:
        """replace=True: 다시 만들기(remake) — 발행 · 보관된 사건도 같은 ID 로 새 내용을 넣고 status(draft)로 내린다"""
        if status in (CaseStatus.PUBLISHED, CaseStatus.ARCHIVED):
            raise CatalogError("발행은 publish() 로만 합니다")
        content = content_of(case)
        case = Case.model_validate(content)
        async with self.pool.acquire() as conn, conn.transaction():
            old = await conn.fetchrow("SELECT status, source FROM cases WHERE id = $1 FOR UPDATE", case.id)
            if (old and old["status"] in ("published", "scheduled", "archived") and old["source"] != "seed"
                    and not replace):
                raise CatalogError(f"{case.id} 는 이미 발행된 사건이라 내용을 바꿀 수 없습니다 (미디어 보강은 update_media)")
            reseed = bool(old and old["source"] == "seed" and source == CaseSource.SEED)
            row = await conn.fetchrow(
                f"""INSERT INTO cases (id, status, source, title, difficulty, category, content, summary, content_hash,
                                       note, generator)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                    ON CONFLICT (id) DO UPDATE SET
                        status = CASE WHEN $12 THEN cases.status ELSE EXCLUDED.status END,
                        source = EXCLUDED.source, title = EXCLUDED.title, difficulty = EXCLUDED.difficulty,
                        category = EXCLUDED.category, content = EXCLUDED.content, summary = EXCLUDED.summary,
                        content_hash = EXCLUDED.content_hash, note = EXCLUDED.note,
                        generator = COALESCE(EXCLUDED.generator, cases.generator), updated_at = now()
                    RETURNING {CASE_COLUMNS}""",
                case.id, status.value, source.value, case.title, case.difficulty, case.category, content,
                summary_of(case), hash_content(content), note, generator, reseed)
        rec = _rec(row)
        if reseed and rec.status == CaseStatus.PUBLISHED:
            await self.events.emit(CASE_UPDATED, case.id)
        if replace and old and old["status"] in ("published", "scheduled"):
            await self.events.emit(CASE_UPDATED, case.id)      # 게임 서버 캐시 비움 → 검수 동안 목록에서 빠짐
        return rec

    async def set_status(self, case_id: str, status: CaseStatus, note: Optional[str] = None) -> CaseRecord:
        if status == CaseStatus.PUBLISHED:
            raise CatalogError("발행은 publish() 로만 합니다")
        async with self.pool.acquire() as conn, conn.transaction():
            cur = await conn.fetchval("SELECT status FROM cases WHERE id = $1 FOR UPDATE", case_id)
            if cur is None:
                raise CatalogError(f"없는 사건: {case_id}")
            if cur in ("published", "scheduled", "archived") and status != CaseStatus.ARCHIVED:
                raise CatalogError(f"{case_id}: 발행된 사건은 보관(archived)만 가능합니다")
            row = await conn.fetchrow(
                f"UPDATE cases SET status = $2, note = COALESCE($3, note), updated_at = now() WHERE id = $1 "
                f"RETURNING {CASE_COLUMNS}", case_id, status.value, note)
        if cur in ("published", "scheduled") and status == CaseStatus.ARCHIVED:   # 예약(잠금)도 목록에 보인다
            await self.events.emit(CASE_ARCHIVED, case_id)
        return _rec(row)

    async def publish(self, case_id: str, *, published_at: datetime, publish_date: Optional[date] = None) -> CaseRecord:
        async with self.pool.acquire() as conn, conn.transaction():
            cur = await conn.fetchrow("SELECT status, source FROM cases WHERE id = $1 FOR UPDATE", case_id)
            if not cur:
                raise CatalogError(f"없는 사건: {case_id}")
            if cur["status"] not in ("approved", "archived") and cur["source"] != "seed":
                raise CatalogError(f"{case_id}: approved 상태만 발행할 수 있습니다 (현재 {cur['status']})")
            if publish_date:
                cnt = await conn.fetchval(
                    "SELECT COUNT(*) FROM cases WHERE publish_date = $1 AND id <> $2 "
                    "AND status IN ('published','scheduled')", publish_date, case_id)
                if cnt >= 2:
                    raise CatalogError(f"{publish_date} 의 사건이 이미 2건입니다")
            new_status = 'scheduled' if published_at > datetime.now(timezone.utc) else 'published'
            row = await conn.fetchrow(
                f"UPDATE cases SET status = $4, published_at = $2, publish_date = COALESCE($3, publish_date), "
                f"updated_at = now() WHERE id = $1 RETURNING {CASE_COLUMNS}", case_id, published_at, publish_date, new_status)
        await self.events.emit(CASE_PUBLISHED, case_id)
        return _rec(row)

    async def next_approved(self) -> Optional[CaseRecord]:
        row = await self.pool.fetchrow(
            f"SELECT {CASE_COLUMNS} FROM cases WHERE status = 'approved' ORDER BY updated_at, id LIMIT 1")
        return _rec(row) if row else None

    async def published_on(self, day: date) -> Optional[CaseRecord]:
        row = await self.pool.fetchrow(
            f"SELECT {CASE_COLUMNS} FROM cases WHERE publish_date = $1 "
            "AND status IN ('published','scheduled') ORDER BY published_at LIMIT 1", day)
        return _rec(row) if row else None

    async def published_on_all(self, day: date) -> list:
        rows = await self.pool.fetch(
            f"SELECT {CASE_COLUMNS} FROM cases WHERE publish_date = $1 "
            "AND status IN ('published','scheduled') ORDER BY published_at", day)
        return [_rec(r) for r in rows]

    async def schedule(self, case_id: str, *, published_at: datetime, publish_date: Optional[date] = None) -> CaseRecord:
        """draft/approved → scheduled (published_at = 잠금 해제 시각)"""
        async with self.pool.acquire() as conn, conn.transaction():
            cur = await conn.fetchrow("SELECT status FROM cases WHERE id = $1 FOR UPDATE", case_id)
            if not cur:
                raise CatalogError(f"없는 사건: {case_id}")
            if cur["status"] not in ("draft", "approved"):
                raise CatalogError(f"{case_id}: draft · approved 만 예약할 수 있습니다 (현재 {cur['status']})")
            row = await conn.fetchrow(
                f"UPDATE cases SET status = 'scheduled', published_at = $2, "
                f"publish_date = COALESCE($3, publish_date), updated_at = now() "
                f"WHERE id = $1 RETURNING {CASE_COLUMNS}", case_id, published_at, publish_date)
        return _rec(row)

    async def unlock_scheduled(self) -> list:
        """published_at <= now() 인 scheduled 사건을 published 로 전환"""
        rows = await self.pool.fetch(
            f"UPDATE cases SET status = 'published', updated_at = now() "
            "WHERE status = 'scheduled' AND published_at <= now() "
            f"RETURNING {CASE_COLUMNS}")
        unlocked = []
        for row in rows:
            await self.events.emit(CASE_PUBLISHED, row["id"])
            unlocked.append(row["id"])
        return unlocked

    async def update_media(self, case_id: str, case: Case) -> CaseRecord:
        new = content_of(case)
        async with self.pool.acquire() as conn, conn.transaction():
            old = await conn.fetchval("SELECT content FROM cases WHERE id = $1 FOR UPDATE", case_id)
            if old is None:
                raise CatalogError(f"없는 사건: {case_id}")
            old_normalized = content_of(Case.model_validate(old))
            if strip_media(new) != strip_media(old_normalized):
                raise CatalogError("update_media 는 미디어(src · hotspots · frames)만 바꿀 수 있습니다")
            row = await conn.fetchrow(
                f"UPDATE cases SET content = $2, summary = $3, content_hash = $4, updated_at = now() WHERE id = $1 "
                f"RETURNING {CASE_COLUMNS}", case_id, new, summary_of(Case.model_validate(new)), hash_content(new))
        rec = _rec(row)
        if rec.status in (CaseStatus.PUBLISHED, CaseStatus.ARCHIVED):
            await self.events.emit(MEDIA_UPDATED, case_id)
        return rec

    async def put_asset(self, asset: MediaAsset) -> MediaAsset:
        if await self.pool.fetchval("SELECT 1 FROM media_assets WHERE id = $1", asset.id):
            return asset                                    # 같은 내용은 한 번만 (id = 내용 해시)
        size = asset.size
        if self.blobs:   # S3 에 먼저 올리고, DB 에는 위치만 (올리기 실패 시 DB 에 흔적이 남지 않게)
            asset.storage, asset.object_key = "s3", media_object_key(asset.id)
            await self.blobs.put(asset.object_key, asset.data, asset.mime)
        await self.pool.execute(
            "INSERT INTO media_assets (id, kind, mime, data, bytes, width, height, case_id, meta, storage, object_key) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) ON CONFLICT (id) DO NOTHING",
            asset.id, asset.kind, asset.mime, None if self.blobs else asset.data, size, asset.width, asset.height,
            asset.case_id, asset.meta, asset.storage, asset.object_key)
        return asset

    async def cast(self) -> Dict[str, Dict[str, str]]:
        out: Dict[str, Dict[str, str]] = {}
        for r in await self.pool.fetch("SELECT role, mood, asset_id FROM cast_sprites"):
            out.setdefault(r["role"], {})[r["mood"]] = media_url(r["asset_id"])
        return out

    async def set_cast_sprite(self, role: str, mood: str, asset_id: str) -> None:
        await self.pool.execute(
            "INSERT INTO cast_sprites (role, mood, asset_id) VALUES ($1, $2, $3) "
            "ON CONFLICT (role, mood) DO UPDATE SET asset_id = EXCLUDED.asset_id, updated_at = now()", role, mood, asset_id)

    async def has_assets(self, ids: List[str]) -> bool:
        if not ids:
            return False
        n = await self.pool.fetchval("SELECT count(*) FROM media_assets WHERE id = ANY($1::text[])", ids)
        return n == len(set(ids))

    async def register_assets(self, manifest: List[dict]) -> int:
        """S3 에 이미 있는 파일을 위치만 등록 (기준 사건 이미지) — 이미 있으면 그대로"""
        count = 0
        for a in manifest:
            status = await self.pool.execute(
                "INSERT INTO media_assets (id, kind, mime, data, bytes, width, height, case_id, meta, storage, object_key) "
                "VALUES ($1, $2, $3, NULL, $4, $5, $6, (SELECT id FROM cases WHERE id = $7), $8, 's3', $9) "
                "ON CONFLICT (id) DO NOTHING",
                a["id"], a["kind"], a["mime"], a["bytes"], a.get("width"), a.get("height"), a.get("caseId"),
                {"target": a.get("target"), "seed": True}, a["objectKey"])
            count += status.endswith("1")
        return count

    async def move_assets_to_blob(self, limit: int = 1000) -> List[str]:
        if not self.blobs:
            raise CatalogError("MEDIA_STORAGE=s3 · MEDIA_S3_BUCKET 을 설정한 뒤 실행하세요")
        moved = []
        rows = await self.pool.fetch("SELECT id, mime, data FROM media_assets WHERE storage = 'db' LIMIT $1", limit)
        for r in rows:
            key = media_object_key(r["id"])
            await self.blobs.put(key, bytes(r["data"]), r["mime"])
            await self.pool.execute("UPDATE media_assets SET storage = 's3', object_key = $2, data = NULL "
                                    "WHERE id = $1 AND storage = 'db'", r["id"], key)
            moved.append(r["id"])
        return moved

    async def assets(self, case_id: Optional[str] = None, limit: int = 100) -> List[MediaAsset]:
        rows = await self.pool.fetch(
            "SELECT id, kind, mime, bytes, width, height, case_id, meta, created_at, storage, object_key FROM media_assets "
            "WHERE ($1::text IS NULL OR case_id = $1) ORDER BY created_at DESC LIMIT $2", case_id, limit)
        return [MediaAsset(id=r["id"], mime=r["mime"], data=b"", kind=r["kind"], storage=r["storage"],
                           object_key=r["object_key"], width=r["width"], height=r["height"],
                           case_id=r["case_id"], meta={**(r["meta"] or {}), "bytes": r["bytes"]},
                           created_at=r["created_at"]) for r in rows]

    # ------------------------------------------------------------------ 배치 기록
    async def start_run(self, run_date: date, trigger: str) -> BatchRun:
        async with self.pool.acquire() as conn, conn.transaction():
            # 1시간 넘게 'running' 이면 죽은 실행 → 실패 처리 (재실행을 막지 않게)
            await conn.execute(
                "UPDATE case_batch_runs SET status = 'failed', finished_at = now(), "
                "detail = detail || '{\"error\": \"1시간 넘게 끝나지 않아 실패 처리\"}'::jsonb "
                "WHERE run_date = $1 AND status = 'running' AND started_at < now() - interval '1 hour'", run_date)
            try:
                row = await conn.fetchrow(
                    "INSERT INTO case_batch_runs (run_date, trigger, status) VALUES ($1, $2, 'running') RETURNING *",
                    run_date, trigger)
            except asyncpg.UniqueViolationError:
                raise CatalogError(f"{run_date} 배치가 이미 실행 중입니다") from None
        return _run(row)

    async def finish_run(self, run_id: int, status: str, *, action: Optional[str] = None,
                         case_id: Optional[str] = None, detail: Optional[dict] = None) -> None:
        await self.pool.execute(
            "UPDATE case_batch_runs SET status = $2, action = $3, case_id = $4, detail = $5, finished_at = now() "
            "WHERE id = $1", run_id, status, action, case_id, detail or {})

    async def runs(self, limit: int = 30) -> List[BatchRun]:
        return [_run(r) for r in await self.pool.fetch(
            "SELECT * FROM case_batch_runs ORDER BY id DESC LIMIT $1", limit)]


async def seed_catalog(catalog: CaseCatalog) -> List[str]:
    """
    시드 사건을 카탈로그에 넣거나 갱신 (내용이 바뀐 것만). 처음 넣을 때는 바로 발행
    S3 저장소가 있으면(MEDIA_STORAGE=s3) 기준 사건의 생성 이미지까지 — 이미지 목록을 S3 위치로 등록 (바이트 없음)
    없으면 일러스트로 (DB 에 이미 붙여 둔 이미지는 유지)
    """
    from makgan_contract.catalog import asset_id_of
    from makgan_contract.seeds import load_cast, load_media_manifest, load_seed_cases
    from batch_app.catalog.memory import SEED_PUBLISHED_AT
    manifest = load_media_manifest()
    # S3 가 있거나, 기준 사건 이미지가 이 DB 에 이미 다 있으면(이미지를 만든 로컬 개발 DB) 이미지까지 쓴다
    with_media = catalog.blobs is not None or bool(manifest) and await catalog.has_assets([a["id"] for a in manifest])
    changed = []
    for case in load_seed_cases(with_media=with_media):
        old = await catalog.record(case.id)
        if old and old.source != CaseSource.SEED:
            logger.warning(f"시드 건너뜀 id={case.id} — 같은 ID 의 {old.source.value} 사건이 있음")
            continue
        if old and old.status in (CaseStatus.ARCHIVED, CaseStatus.REJECTED):   # 운영에서 내린 사건은 배포 때 되살리지 않음
            continue
        if old:   # 시드 갱신: DB 에서 붙인 미디어(src · hotspots)는 유지 — 합친 결과로 비교해야 매번 다시 쓰지 않는다
            case = _keep_media(case, old.case)
            if old.content_hash == hash_content(content_of(case)):
                continue
        rec = await catalog.save(case, source=CaseSource.SEED, status=CaseStatus.APPROVED)
        if rec.status == CaseStatus.APPROVED:
            # 이미 공개돼 있던 기준 사건은 원래 공개 시각을 그대로 — 예전엔 내용이 바뀐 채 배포되면 공개 시각을 고정값(2026-01-01)으로
            #   덮어써서 사건 목록 순서가 배포 때마다 바뀌었다
            when = old.published_at if old and old.published_at else SEED_PUBLISHED_AT
            await catalog.publish(case.id, published_at=when)
        changed.append(case.id)
    if catalog.blobs is not None:   # 사건이 생긴 뒤에 등록 (case_id 연결) — S3 위치로
        registered = await catalog.register_assets(manifest)
        if registered:
            logger.info(f"기준 사건 이미지 등록 count={registered}")
    if with_media:                  # 고정 배역 캐릭터 이미지 (이미 있으면 그대로 — 운영에서 다시 만든 것을 덮지 않음)
        current = await catalog.cast()
        for role, moods in load_cast().items():
            for mood, src in moods.items():
                if mood not in current.get(role, {}):
                    await catalog.set_cast_sprite(role, mood, asset_id_of(src))
    return changed


def _keep_media(new: Case, old: Case) -> Case:
    """시드 JSON 이 갱신돼도, 이미 생성 · 저장해 둔 사진(src)과 그에 맞춘 조사 포인트는 유지"""
    olds = {"cover": old.cover, **{f"g{i}": g for i, g in enumerate(old.gallery)},
            **{e.id: e.media for e in old.evidence if e.media}}

    def has_generated(m) -> bool:      # 사진(src) 또는 CCTV 키프레임(frames)
        return bool(m and (m.src or m.frames))

    def merge(key, media):
        prev = olds.get(key)
        if media is None or not has_generated(prev) or prev.scene != media.scene:
            return media
        if has_generated(media) and (media.src, media.frames) == (prev.src, prev.frames):
            return media                   # 시드가 같은 이미지를 이미 담고 있음 → 시드 그대로
        # DB 쪽 이미지 유지 (시드엔 없거나, 운영에서 다시 생성한 것) — 사진 좌표는 DB 것, 일러스트 원본은 시드 것
        gen = dict(prev.generated or {})
        extra = {"src": prev.src, "frames": prev.frames}
        if gen.get("sceneHotspots"):
            extra["hotspots"] = getattr(prev, "hotspots", None)
            gen["sceneHotspots"] = (media.generated or {}).get("sceneHotspots") or getattr(media, "hotspots", None)
        extra["generated"] = gen or None
        return media.model_copy(update={k: v for k, v in extra.items() if v is not None})

    old_people = {c.id: c for c in old.characters}

    def keep_sprites(person):
        prev = old_people.get(person.id)
        if prev and prev.sprites and not person.sprites:      # 시드엔 없고 DB 에 있으면 DB 것 유지
            update = {"sprites": prev.sprites}
            if prev.person_id and not person.person_id:       # 인물 라이브러리 연결 · 그 초상도 함께
                update.update(person_id=prev.person_id, portrait=prev.portrait)
            return person.model_copy(update=update)
        return person

    return new.model_copy(update={
        "characters": [keep_sprites(c) for c in new.characters],
        "cover": merge("cover", new.cover),
        "gallery": [merge(f"g{i}", g) for i, g in enumerate(new.gallery)],
        "evidence": [e.model_copy(update={"media": merge(e.id, e.media)}) for e in new.evidence],
        "music": new.music or old.music,          # 운영에서 붙인 사건 전용 배경음 유지
    })
