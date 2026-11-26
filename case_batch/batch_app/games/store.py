"""
새 게임 생성물 저장소 — game_contents (마이그레이션 011) · 게임별 실행 기록 game_batch_runs

  MemoryGameStore    시험 · 로컬 (CASE_STORE=memory)
  PostgresGameStore  운영 — 사건 카탈로그와 같은 DB · 같은 연결 풀

상태: draft ─approve─▶ approved ─schedule─▶ scheduled ─(시각 · unlock)─▶ published ─archive─▶ archived
                  └─reject─▶ rejected
공개된 생성물의 내용은 바꾸지 않는다 (플레이 기록 · 공유 링크 보호). 바꾸려면 새 id 로.
"""
import hashlib
import itertools
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from batch_app.games.base import GameError

GAME_CONTENTS_VIEW = "catalog_game_contents"
STATUSES = ("draft", "approved", "scheduled", "published", "archived", "rejected")
STALE_RUN = timedelta(hours=3)      # 이보다 오래 running 이면 죽은 실행 → 실패 처리 (다음 실행을 막지 않게)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def content_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


@dataclass
class ContentRecord:
    game: str
    id: str
    kind: str
    status: str
    content: Dict[str, Any]
    content_hash: str
    published_at: Optional[datetime] = None
    note: Optional[str] = None
    generator: Optional[Dict[str, Any]] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def summary(self) -> dict:
        return {"game": self.game, "id": self.id, "kind": self.kind, "status": self.status,
                "publishedAt": self.published_at.isoformat() if self.published_at else None,
                "note": self.note, "createdAt": self.created_at.isoformat() if self.created_at else None,
                "usd": (self.generator or {}).get("usd")}


@dataclass
class RunRecord:
    id: int
    batch_id: str
    game: str
    run_date: date
    trigger: str
    status: str
    action: Optional[str] = None
    item_ids: List[str] = field(default_factory=list)
    usd: float = 0.0
    detail: Dict[str, Any] = field(default_factory=dict)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    def dump(self) -> dict:
        return {"id": self.id, "batchId": self.batch_id, "game": self.game, "runDate": self.run_date.isoformat(),
                "trigger": self.trigger, "status": self.status, "action": self.action, "itemIds": list(self.item_ids),
                "usd": round(float(self.usd), 4), "detail": self.detail,
                "startedAt": self.started_at.isoformat() if self.started_at else None,
                "finishedAt": self.finished_at.isoformat() if self.finished_at else None}


# 상태 바꾸기 규칙 — set_status 로 갈 수 있는 곳 (공개 · 예약은 publish · schedule 로만)
_ALLOWED = {
    "approved": {"draft", "rejected"},
    "rejected": {"draft", "approved"},
    "draft": {"rejected", "approved"},
    "archived": {"published", "scheduled"},
}


class GameContentStore(ABC):
    name = "base"

    async def init(self) -> None:
        pass

    async def close(self) -> None:
        pass

    # ------------------------------------------------------------------ 생성물
    @abstractmethod
    async def save(self, game: str, item_id: str, kind: str, content: dict, *, status: str = "draft",
                   note: Optional[str] = None, generator: Optional[dict] = None) -> ContentRecord:
        """새 생성물 (draft · approved 만). 같은 id 가 있으면 GameError"""

    @abstractmethod
    async def get(self, game: str, item_id: str) -> Optional[ContentRecord]: ...

    @abstractmethod
    async def items(self, game: Optional[str] = None, status: Optional[str] = None, limit: int = 50) -> List[ContentRecord]: ...

    @abstractmethod
    async def ids(self, game: str) -> set: ...

    @abstractmethod
    async def set_status(self, game: str, item_id: str, status: str, note: Optional[str] = None) -> ContentRecord: ...

    @abstractmethod
    async def schedule(self, game: str, item_id: str, published_at: datetime) -> ContentRecord:
        """approved → scheduled (published_at 에 unlock_scheduled 가 공개)"""

    @abstractmethod
    async def publish(self, game: str, item_id: str, published_at: Optional[datetime] = None) -> ContentRecord:
        """approved · scheduled → published"""

    @abstractmethod
    async def unlock_scheduled(self, now: Optional[datetime] = None) -> List[str]:
        """published_at <= now 인 scheduled → published. ['게임/id', …]"""

    # ------------------------------------------------------------------ 실행 기록
    @abstractmethod
    async def start_run(self, batch_id: str, game: str, run_date: date, trigger: str) -> int:
        """같은 게임이 이미 실행 중이면 GameError"""

    @abstractmethod
    async def finish_run(self, run_id: int, status: str, *, action: Optional[str] = None, item_ids=(),
                         usd: float = 0.0, detail: Optional[dict] = None) -> None: ...

    @abstractmethod
    async def record_run(self, batch_id: str, game: str, run_date: date, trigger: str, status: str,
                         action: str, detail: Optional[dict] = None) -> int:
        """돌지 않은 게임(건너뜀)도 한 줄 남긴다"""

    @abstractmethod
    async def runs(self, limit: int = 30, game: Optional[str] = None) -> List[RunRecord]: ...


def _check_status(status: str) -> None:
    if status not in STATUSES:
        raise GameError(f"상태는 {STATUSES} 중 하나: {status}")


class MemoryGameStore(GameContentStore):
    name = "memory"

    def __init__(self):
        self._items: Dict[tuple, ContentRecord] = {}
        self._runs: Dict[int, RunRecord] = {}
        self._run_ids = itertools.count(1)

    def _require(self, game: str, item_id: str) -> ContentRecord:
        rec = self._items.get((game, item_id))
        if not rec:
            raise GameError(f"없는 생성물: {game}/{item_id}")
        return rec

    async def save(self, game, item_id, kind, content, *, status="draft", note=None, generator=None):
        if status not in ("draft", "approved", "rejected"):
            raise GameError("새 생성물은 draft · approved · rejected 로만 저장합니다 (공개는 publish)")
        if (game, item_id) in self._items:
            raise GameError(f"이미 있는 id: {game}/{item_id}")
        now = _now()
        rec = ContentRecord(game=game, id=item_id, kind=kind, status=status, content=json.loads(json.dumps(content)),
                            content_hash=content_hash(content), note=note, generator=generator,
                            created_at=now, updated_at=now)
        self._items[(game, item_id)] = rec
        return rec

    async def get(self, game, item_id):
        return self._items.get((game, item_id))

    async def items(self, game=None, status=None, limit=50):
        recs = [r for r in self._items.values() if (game is None or r.game == game) and (status is None or r.status == status)]
        return sorted(recs, key=lambda r: r.updated_at, reverse=True)[:limit]

    async def ids(self, game):
        return {i for g, i in self._items if g == game}

    async def set_status(self, game, item_id, status, note=None):
        _check_status(status)
        rec = self._require(game, item_id)
        if status != rec.status and rec.status not in _ALLOWED.get(status, set()):
            raise GameError(f"{game}/{item_id}: {rec.status} → {status} 로 바꿀 수 없습니다")
        rec.status, rec.updated_at = status, _now()
        if note is not None:
            rec.note = note
        return rec

    async def schedule(self, game, item_id, published_at):
        rec = self._require(game, item_id)
        if rec.status not in ("approved", "scheduled"):
            raise GameError(f"{game}/{item_id}: approved 만 예약할 수 있습니다 (현재 {rec.status})")
        rec.status, rec.published_at, rec.updated_at = "scheduled", published_at, _now()
        return rec

    async def publish(self, game, item_id, published_at=None):
        rec = self._require(game, item_id)
        if rec.status not in ("approved", "scheduled"):
            raise GameError(f"{game}/{item_id}: approved · scheduled 만 공개할 수 있습니다 (현재 {rec.status})")
        rec.status, rec.published_at, rec.updated_at = "published", published_at or _now(), _now()
        return rec

    async def unlock_scheduled(self, now=None):
        now = now or _now()
        out = []
        for rec in self._items.values():
            if rec.status == "scheduled" and rec.published_at and rec.published_at <= now:
                rec.status, rec.updated_at = "published", _now()
                out.append(f"{rec.game}/{rec.id}")
        return sorted(out)

    async def start_run(self, batch_id, game, run_date, trigger):
        for r in self._runs.values():
            if r.game == game and r.status == "running":
                if r.started_at and r.started_at < _now() - STALE_RUN:
                    r.status, r.finished_at = "failed", _now()
                    r.detail = {**r.detail, "error": "3시간 넘게 끝나지 않아 실패 처리"}
                else:
                    raise GameError(f"{game} 배치가 이미 실행 중입니다 (run {r.id})")
        run = RunRecord(id=next(self._run_ids), batch_id=batch_id, game=game, run_date=run_date, trigger=trigger,
                        status="running", started_at=_now())
        self._runs[run.id] = run
        return run.id

    async def finish_run(self, run_id, status, *, action=None, item_ids=(), usd=0.0, detail=None):
        r = self._runs[run_id]
        r.status, r.action, r.item_ids, r.usd, r.detail, r.finished_at = (
            status, action, list(item_ids), float(usd), detail or {}, _now())

    async def record_run(self, batch_id, game, run_date, trigger, status, action, detail=None):
        run = RunRecord(id=next(self._run_ids), batch_id=batch_id, game=game, run_date=run_date, trigger=trigger,
                        status=status, action=action, detail=detail or {}, started_at=_now(), finished_at=_now())
        self._runs[run.id] = run
        return run.id

    async def runs(self, limit=30, game=None):
        rs = [r for r in self._runs.values() if game is None or r.game == game]
        return sorted(rs, key=lambda r: r.id, reverse=True)[:limit]


class PostgresGameStore(GameContentStore):
    """사건 카탈로그(PostgresCaseCatalog)의 연결 풀을 같이 쓴다 — 표는 마이그레이션 011"""
    name = "postgres"
    COLS = "game, id, kind, status, content, content_hash, published_at, note, generator, created_at, updated_at"

    def __init__(self, pool):
        self.pool = pool

    @staticmethod
    def _rec(row) -> ContentRecord:
        return ContentRecord(**{k: row[k] for k in ("game", "id", "kind", "status", "content", "content_hash",
                                                     "published_at", "note", "generator", "created_at", "updated_at")})

    @staticmethod
    def _run(row) -> RunRecord:
        return RunRecord(id=row["id"], batch_id=row["batch_id"], game=row["game"], run_date=row["run_date"],
                         trigger=row["trigger"], status=row["status"], action=row["action"],
                         item_ids=list(row["item_ids"] or []), usd=float(row["usd"] or 0), detail=row["detail"] or {},
                         started_at=row["started_at"], finished_at=row["finished_at"])

    async def save(self, game, item_id, kind, content, *, status="draft", note=None, generator=None):
        import asyncpg
        if status not in ("draft", "approved", "rejected"):
            raise GameError("새 생성물은 draft · approved · rejected 로만 저장합니다 (공개는 publish)")
        try:
            row = await self.pool.fetchrow(
                f"INSERT INTO game_contents (game, id, kind, status, content, content_hash, note, generator) "
                f"VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING {self.COLS}",
                game, item_id, kind, status, content, content_hash(content), note, generator)
        except asyncpg.UniqueViolationError:
            raise GameError(f"이미 있는 id: {game}/{item_id}") from None
        except asyncpg.CheckViolationError as e:
            raise GameError(f"저장 규칙 위반 {game}/{item_id}: {e}") from None
        return self._rec(row)

    async def get(self, game, item_id):
        row = await self.pool.fetchrow(f"SELECT {self.COLS} FROM game_contents WHERE game = $1 AND id = $2", game, item_id)
        return self._rec(row) if row else None

    async def items(self, game=None, status=None, limit=50):
        rows = await self.pool.fetch(
            f"SELECT {self.COLS} FROM game_contents WHERE ($1::text IS NULL OR game = $1) "
            f"AND ($2::text IS NULL OR status = $2) ORDER BY updated_at DESC LIMIT $3", game, status, limit)
        return [self._rec(r) for r in rows]

    async def ids(self, game):
        return {r["id"] for r in await self.pool.fetch("SELECT id FROM game_contents WHERE game = $1", game)}

    async def _get_for_update(self, conn, game, item_id):
        row = await conn.fetchrow(f"SELECT {self.COLS} FROM game_contents WHERE game = $1 AND id = $2 FOR UPDATE",
                                  game, item_id)
        if not row:
            raise GameError(f"없는 생성물: {game}/{item_id}")
        return self._rec(row)

    async def set_status(self, game, item_id, status, note=None):
        _check_status(status)
        async with self.pool.acquire() as conn, conn.transaction():
            rec = await self._get_for_update(conn, game, item_id)
            if status != rec.status and rec.status not in _ALLOWED.get(status, set()):
                raise GameError(f"{game}/{item_id}: {rec.status} → {status} 로 바꿀 수 없습니다")
            row = await conn.fetchrow(
                f"UPDATE game_contents SET status = $3, note = COALESCE($4, note), updated_at = now() "
                f"WHERE game = $1 AND id = $2 RETURNING {self.COLS}", game, item_id, status, note)
        return self._rec(row)

    async def schedule(self, game, item_id, published_at):
        async with self.pool.acquire() as conn, conn.transaction():
            rec = await self._get_for_update(conn, game, item_id)
            if rec.status not in ("approved", "scheduled"):
                raise GameError(f"{game}/{item_id}: approved 만 예약할 수 있습니다 (현재 {rec.status})")
            row = await conn.fetchrow(
                f"UPDATE game_contents SET status = 'scheduled', published_at = $3, updated_at = now() "
                f"WHERE game = $1 AND id = $2 RETURNING {self.COLS}", game, item_id, published_at)
        return self._rec(row)

    async def publish(self, game, item_id, published_at=None):
        async with self.pool.acquire() as conn, conn.transaction():
            rec = await self._get_for_update(conn, game, item_id)
            if rec.status not in ("approved", "scheduled"):
                raise GameError(f"{game}/{item_id}: approved · scheduled 만 공개할 수 있습니다 (현재 {rec.status})")
            row = await conn.fetchrow(
                f"UPDATE game_contents SET status = 'published', published_at = $3, updated_at = now() "
                f"WHERE game = $1 AND id = $2 RETURNING {self.COLS}", game, item_id, published_at or _now())
        return self._rec(row)

    async def unlock_scheduled(self, now=None):
        rows = await self.pool.fetch(
            "UPDATE game_contents SET status = 'published', updated_at = now() "
            "WHERE status = 'scheduled' AND published_at <= $1 RETURNING game, id", now or _now())
        return sorted(f"{r['game']}/{r['id']}" for r in rows)

    async def start_run(self, batch_id, game, run_date, trigger):
        import asyncpg
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "UPDATE game_batch_runs SET status = 'failed', finished_at = now(), "
                "detail = detail || '{\"error\": \"3시간 넘게 끝나지 않아 실패 처리\"}'::jsonb "
                "WHERE game = $1 AND status = 'running' AND started_at < now() - interval '3 hours'", game)
            try:
                return await conn.fetchval(
                    "INSERT INTO game_batch_runs (batch_id, game, run_date, trigger, status) "
                    "VALUES ($1, $2, $3, $4, 'running') RETURNING id", batch_id, game, run_date, trigger)
            except asyncpg.UniqueViolationError:
                raise GameError(f"{game} 배치가 이미 실행 중입니다") from None

    async def finish_run(self, run_id, status, *, action=None, item_ids=(), usd=0.0, detail=None):
        await self.pool.execute(
            "UPDATE game_batch_runs SET status = $2, action = $3, item_ids = $4, usd = $5, detail = $6, "
            "finished_at = now() WHERE id = $1", run_id, status, action, list(item_ids), round(float(usd), 4), detail or {})

    async def record_run(self, batch_id, game, run_date, trigger, status, action, detail=None):
        return await self.pool.fetchval(
            "INSERT INTO game_batch_runs (batch_id, game, run_date, trigger, status, action, detail, finished_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, now()) RETURNING id",
            batch_id, game, run_date, trigger, status, action, detail or {})

    async def runs(self, limit=30, game=None):
        rows = await self.pool.fetch(
            "SELECT * FROM game_batch_runs WHERE ($1::text IS NULL OR game = $1) ORDER BY id DESC LIMIT $2", game, limit)
        return [self._run(r) for r in rows]


def create_game_store(catalog) -> GameContentStore:
    """사건 카탈로그가 Postgres 면 같은 풀로, 아니면 메모리"""
    pool = getattr(catalog, "pool", None)
    return PostgresGameStore(pool) if pool is not None else MemoryGameStore()
