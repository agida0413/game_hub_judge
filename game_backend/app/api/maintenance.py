"""점검 범위 — 어드민에서 '전체' 또는 게임별로 점검을 켜고 끈다 (2026-11-23 사용자 지시)
   + 게임 상태 덮기 — 어드민이 배포 없이 게임을 서비스 · 점검 중 · 준비 중으로 바꾼다 (2026-11-25 사용자 지시 '어드민을 허브 전체에 맞게')

  상태는 Redis 키 mg:maint (JSON) — 파드가 여럿이어도 같은 값. Redis 가 없으면 프로세스 안에서만.
    {"scopes": ["all" | "judge" | "future" | "search" | "room" | "knows" …], "message": "…", "until": "ISO 시각 | null", "at": epoch}
  게임 상태 덮기 mg:gstatus (JSON {게임 id: "live" | "maint" | "soon"}) — 어드민이 바꾼 게임만. 없는 게임은 화면의 hub/games.js 값 그대로
    바꾼 기록 mg:gstatus:log (Redis 목록, 최근 200개 — {at, game, from, to, by})
  GET  /api/maintenance            누구나 — 화면이 열릴 때 · 1분마다 읽고, 그 게임이 점검 중이면 점검 화면 (운영자는 통과)
                                   games 칸 = 위 덮기 값 (화면 hub/liveStatus.js 가 games.js 의 status 를 덮는다 — 순서는 그대로)
  POST /internal/maintenance       어드민만(X-Internal-Key) — {scopes, message, until} 켜기 / scopes=[] 이면 끄기
  GET  /internal/game-status       어드민만 — {games, scopes, message, until, log}
  POST /internal/game-status       어드민만 — {game, status | null(덮기 해제), by, prev} → 바꾼 뒤의 {games, entry}
  'all' 이면 서버도 막는다: /api/ 아래 요청 중 점검 · 상태 확인 · 접속 알림을 뺀 나머지는 503 code=maintenance
  (인프라 점검 · DB 복원처럼 서버 자체를 내릴 때는 지금처럼 게이트웨이 MAINTENANCE=on 을 쓴다)
"""
import hmac
import json
import time
from typing import List, Literal, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

KEY = "mg:maint"
STATUS_KEY = "mg:gstatus"
STATUS_LOG = "mg:gstatus:log"
LOG_KEEP = 200
STATUSES = ("live", "maint", "soon")
MAX_GAMES = 40                     # 덮을 수 있는 게임 수 상한 (값이 한없이 커지지 않게)
GAMES = ("all", "judge", "future", "search", "room", "knows")
# 'all' 점검 중에도 열어 두는 /api 경로 (점검 상태 · 상태 확인 · 접속 알림)
#   /api/ops/knock — 운영자 IP 등록 링크 (점검 중일수록 휴대폰에서 어드민이 필요하다)
OPEN_PATHS = ("/api/maintenance", "/api/health", "/api/ready", "/api/online", "/api/visit", "/api/ops/knock",
              "/api/v1/maintenance", "/api/v1/health", "/api/v1/ready", "/api/v1/online", "/api/v1/visit")   # /api/v1 별칭 (플랫폼 I)


class MaintBody(BaseModel):
    scopes: List[str] = Field(default_factory=list, max_length=len(GAMES))
    message: str = Field(default="", max_length=200)
    until: Optional[str] = Field(default=None, max_length=40)


class StatusBody(BaseModel):
    game: str = Field(pattern=r"^[a-z0-9]{1,12}$")
    status: Optional[Literal["live", "maint", "soon"]] = None     # None = 덮기 해제 (화면의 games.js 값으로)
    by: str = Field(default="", max_length=40)
    prev: Optional[str] = Field(default=None, max_length=8)       # 어드민이 본 이전 상태 (기록용)


def _game_id(k) -> bool:
    return isinstance(k, str) and 0 < len(k) <= 12 and all(c.isdigit() or "a" <= c <= "z" for c in k)


def clean_games(raw) -> dict:
    """저장된 값 → {id: status} (모르는 값 · 이상한 id 는 버린다)"""
    if not isinstance(raw, dict):
        return {}
    out = {k: v for k, v in raw.items() if _game_id(k) and v in STATUSES}
    return dict(list(out.items())[:MAX_GAMES])


def _loads(raw):
    try:
        return json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None


class MaintenanceState:
    def __init__(self, redis=None):
        self.redis = redis
        self.local: dict = {"scopes": [], "message": "", "until": None, "at": 0}
        self.cache: dict = dict(self.local)
        self.cache_at = 0.0
        self.games_local: dict = {}
        self.games_cache: dict = {}
        self.log_local: list = []

    async def get(self) -> dict:
        """점검 범위 + games(상태 덮기) — 5초 캐시. Redis 문제면 마지막 값 (점검 때문에 서비스가 멈추지 않게)"""
        if not self.redis:
            return {**self.local, "games": dict(self.games_local)}
        if time.time() - self.cache_at < 5:          # 요청마다 Redis 를 치지 않게 5초 캐시
            return {**self.cache, "games": dict(self.games_cache)}
        try:
            raw = await self.redis.get(KEY)
            self.cache = json.loads(raw) if raw else {"scopes": [], "message": "", "until": None, "at": 0}
        except Exception:  # noqa: BLE001 — Redis 문제면 마지막 값으로
            pass
        try:
            self.games_cache = clean_games(_loads(await self.redis.get(STATUS_KEY)))
        except Exception:  # noqa: BLE001
            pass
        self.cache_at = time.time()
        return {**self.cache, "games": dict(self.games_cache)}

    async def set(self, scopes: List[str], message: str, until: Optional[str]) -> dict:
        val = {"scopes": [s for s in GAMES if s in set(scopes)], "message": message.strip(), "until": until, "at": int(time.time())}
        if self.redis:
            if val["scopes"]:
                await self.redis.set(KEY, json.dumps(val, ensure_ascii=False))
            else:
                await self.redis.delete(KEY)
        self.local = val
        self.cache, self.cache_at = val, time.time()
        return val

    async def _games_now(self) -> dict:
        """쓰기 전에는 캐시가 아니라 저장소에서 (두 어드민 화면이 번갈아 바꿔도 서로 지우지 않게)"""
        if not self.redis:
            return dict(self.games_local)
        return clean_games(_loads(await self.redis.get(STATUS_KEY)))

    async def set_status(self, game: str, status: Optional[str], by: str = "", prev: Optional[str] = None) -> dict:
        games = await self._games_now()
        before = games.get(game)
        if status is None:
            games.pop(game, None)
        else:
            if game not in games and len(games) >= MAX_GAMES:
                raise ValueError("too_many")
            games[game] = status
        entry = {"at": int(time.time()), "game": game, "from": prev if prev in STATUSES else before, "to": status,
                 "by": (by or "admin")[:40]}
        if self.redis:
            if games:
                await self.redis.set(STATUS_KEY, json.dumps(games, ensure_ascii=False))
            else:
                await self.redis.delete(STATUS_KEY)
            await self.redis.lpush(STATUS_LOG, json.dumps(entry, ensure_ascii=False))
            await self.redis.ltrim(STATUS_LOG, 0, LOG_KEEP - 1)
        self.games_local = dict(games)
        self.log_local = ([entry] + self.log_local)[:LOG_KEEP]
        self.games_cache, self.cache_at = dict(games), 0.0     # 다음 읽기는 저장소에서
        return {"games": games, "entry": entry}

    async def status_log(self, limit: int = 50) -> list:
        if not self.redis:
            return self.log_local[:limit]
        out = []
        for raw in await self.redis.lrange(STATUS_LOG, 0, limit - 1) or []:
            v = _loads(raw)
            if isinstance(v, dict):
                out.append(v)
        return out


def _key_ok(request: Request, internal_key: str) -> bool:
    return bool(internal_key) and hmac.compare_digest(request.headers.get("x-internal-key", ""), internal_key)


def _forbidden() -> JSONResponse:
    return JSONResponse({"detail": {"code": "forbidden", "message": "내부 키가 필요합니다"}}, status_code=403)


def build_maintenance_router(state: MaintenanceState, internal_key: str) -> APIRouter:
    r = APIRouter(tags=["maintenance"])

    @r.get("/api/v1/maintenance", tags=["v1"])
    @r.get("/api/maintenance")
    async def read_state():
        s = await state.get()
        return {"scopes": s.get("scopes", []), "message": s.get("message", ""), "until": s.get("until"), "games": s.get("games", {})}

    @r.post("/internal/maintenance")
    async def write_state(body: MaintBody, request: Request):
        if not _key_ok(request, internal_key):
            return _forbidden()
        bad = [s for s in body.scopes if s not in GAMES]
        if bad:
            return JSONResponse({"detail": {"code": "bad_scope", "message": f"알 수 없는 범위: {', '.join(bad)}"}}, status_code=422)
        return await state.set(body.scopes, body.message, body.until)

    @r.get("/internal/game-status")
    async def read_status(request: Request, limit: int = Query(50, ge=1, le=LOG_KEEP)):
        if not _key_ok(request, internal_key):
            return _forbidden()
        state.cache_at = 0.0                                    # 어드민은 늘 저장소의 지금 값
        s = await state.get()
        return {"games": s.get("games", {}), "scopes": s.get("scopes", []), "message": s.get("message", ""),
                "until": s.get("until"), "log": await state.status_log(limit)}

    @r.post("/internal/game-status")
    async def write_status(body: StatusBody, request: Request):
        if not _key_ok(request, internal_key):
            return _forbidden()
        try:
            return await state.set_status(body.game, body.status, body.by, body.prev)
        except ValueError:
            return JSONResponse({"detail": {"code": "too_many", "message": f"게임 상태는 {MAX_GAMES}개까지 덮을 수 있습니다"}},
                                status_code=422)

    return r


class MaintenanceMiddleware:
    """'all' 점검이면 /api 요청을 503 으로 (열어 둔 경로 · 내부 경로 제외) — 순수 ASGI (응답 스트림을 건드리지 않음)"""

    def __init__(self, app, state: MaintenanceState):
        self.app = app
        self.state = state

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope["path"]
            if path.startswith("/api/") and not path.startswith(OPEN_PATHS):
                s = await self.state.get()
                if "all" in s.get("scopes", []):
                    resp = JSONResponse({"detail": {"code": "maintenance", "message": s.get("message") or "점검 중입니다. 잠시 뒤에 다시 와 주세요."}},
                                        status_code=503, headers={"Retry-After": "300"})
                    return await resp(scope, receive, send)
        await self.app(scope, receive, send)
