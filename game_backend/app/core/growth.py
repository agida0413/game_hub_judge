"""
성장 지표 — '재미있어서 다시 오는가 · 친구를 데려오는가 · 어디서 그만두는가' (외부 이용자만: 내부 계정은 platform/internal 로 뺀다)

  재방문 D1 · D7 (방문자 ID 기준)
    처음 본 방문자를 그날의 동기(cohort)에 넣고, 다음 날 · 7일째에 다시 오면 '돌아옴'으로 센다 (정확히 그날)
      mg:ret:new:{날짜}        그날 처음 온 방문자 (집합, 40일)
      mg:ret:back{1|7}:{날짜}  그 동기 중 1일 · 7일 뒤에 돌아온 방문자 (집합, 40일)
    지표: mg_growth_cohort_total · mg_growth_return_total{day} (누적) + mg_growth_retention_ratio{day} (최근 7개 동기 합산 비율)
  링크 전환 — 초대 · 도전장 링크 → 가입 → 첫 재판 → 첫 판결
    화면이 단계마다 POST /api/funnel {visitorId, kind, step} — 방문자 · 단계마다 한 번만 센다
      mg:fun:{kind}:{step}:{날짜}  그날 거친 방문자 (집합, 60일 — 최근 60일 집합으로 중복을 거른다) · mg:fun:day:{날짜}  그날 단계별 수 (해시, 40일)
    지표: mg_growth_funnel_total{kind, step}
  재판 단계 — 시작 → 출두(법정) → 첫 변론 → 판결 · 걸린 활동 시간 (첫 판 / 그 뒤를 나눠서)
    지표: mg_trial_stage_total{stage, first} · mg_trial_active_minutes{first} (판결 때) · mg:stage:day:{날짜} (해시, 40일)

관리자 화면 표는 report() — 날짜별 동기 · D1 · D7 · 링크 전환 · 단계 수 (한국 시간).
Redis 가 없으면(로컬 · 시험) 프로세스 메모리. 집계 실패가 게임을 막지 않는다.
"""
import logging
import time
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from prometheus_client import Counter, Gauge, Histogram

logger = logging.getLogger(__name__)

KEEP_SEC = 40 * 86400
FUNNEL_DAYS = 60
FUNNEL_SEC = FUNNEL_DAYS * 86400
SET_CAP = 100_000             # 가짜 방문자 ID 를 쏟아부어도 집합이 끝없이 커지지 않게
RETURN_DAYS = (1, 7)
KINDS = ("invite", "challenge")
STEPS = ("open", "signup", "first_trial", "first_verdict")
STAGES = ("start", "court", "argument", "verdict")

COHORT = Counter("mg_growth_cohort_total", "처음 온 외부 방문자 (재방문 동기)")
RETURNS = Counter("mg_growth_return_total", "동기 중 정확히 N일 뒤 다시 온 방문자", ["day"])
RETENTION = Gauge("mg_growth_retention_ratio", "재방문율 — 최근 7개 동기 합산 (D1: 어제까지 · D7: 7일 전까지 끝난 동기)",
                  ["day"], multiprocess_mode="max")
FUNNEL = Counter("mg_growth_funnel_total", "초대 · 도전장 링크 전환 (방문자 · 단계마다 한 번)", ["kind", "step"])
STAGE = Counter("mg_trial_stage_total", "재판 단계 도달 (외부 이용자) — 시작 · 출두 · 첫 변론 · 판결", ["stage", "first"])
ACTIVE_MIN = Histogram("mg_trial_active_minutes", "판결까지 걸린 활동 시간(분, 외부 이용자)", ["first"],
                       buckets=(3, 5, 8, 10, 12, 15, 20, 25, 30, 45, 60))


def init_labels() -> None:
    for d in RETURN_DAYS:
        RETURNS.labels(f"d{d}")
        RETENTION.labels(f"d{d}")
    for k in KINDS:
        for s in STEPS:
            FUNNEL.labels(k, s)
    for st in STAGES:
        for f in ("true", "false"):
            STAGE.labels(st, f)
    for f in ("true", "false"):
        ACTIVE_MIN.labels(f)


class MemoryKV:
    """Redis 없이 — 시험 · 로컬용 (같은 모양의 비동기 함수만)"""

    def __init__(self):
        self.sets: Dict[str, set] = {}
        self.hashes: Dict[str, Dict[str, int]] = {}

    async def sadd(self, key, member):
        s = self.sets.setdefault(key, set())
        if member in s:
            return 0
        s.add(member)
        return 1

    async def sismember(self, key, member):
        return 1 if member in self.sets.get(key, ()) else 0

    async def scard(self, key):
        return len(self.sets.get(key, ()))

    async def smembers(self, key):
        return set(self.sets.get(key, ()))

    async def hincrby(self, key, field, n=1):
        h = self.hashes.setdefault(key, {})
        h[field] = h.get(field, 0) + n
        return h[field]

    async def hgetall(self, key):
        return dict(self.hashes.get(key, {}))

    async def expire(self, key, sec):
        return True


class GrowthTracker:
    REFRESH_SEC = 60

    def __init__(self):
        self.kv, self.tz = MemoryKV(), ZoneInfo("Asia/Seoul")
        self._refreshed = 0.0

    def configure(self, *, redis=None, tz: str = "Asia/Seoul") -> None:
        self.kv = redis if redis is not None else MemoryKV()
        self.tz = ZoneInfo(tz)
        self._refreshed = 0.0

    def today(self) -> date:
        return datetime.now(self.tz).date()

    async def _add(self, key: str, member: str, ttl: int = KEEP_SEC) -> bool:
        if await self.kv.scard(key) >= SET_CAP:
            return False
        added = bool(await self.kv.sadd(key, member))
        if added:
            await self.kv.expire(key, ttl)
        return added

    async def _count(self, key: str, field: str) -> None:
        await self.kv.hincrby(key, field, 1)
        await self.kv.expire(key, KEEP_SEC)

    # ------------------------------------------------------------------ 재방문
    async def visit(self, visitor_id: str, *, new_ever: bool, internal: bool, bot: bool) -> None:
        if internal or bot or not visitor_id:
            return
        try:
            day = self.today()
            if new_ever and await self._add(f"mg:ret:new:{day.isoformat()}", visitor_id):
                COHORT.inc()
            for d in RETURN_DAYS:
                start = (day - timedelta(days=d)).isoformat()
                if await self.kv.sismember(f"mg:ret:new:{start}", visitor_id) and \
                        await self._add(f"mg:ret:back{d}:{start}", visitor_id):
                    RETURNS.labels(f"d{d}").inc()
            await self.refresh()
        except Exception as e:  # noqa: BLE001 — 집계 실패가 게임을 막지 않게
            logger.warning(f"재방문 집계 실패 error={type(e).__name__}")

    async def retention(self, d: int, cohorts: int = 7) -> Optional[float]:
        """끝난 동기 최근 N개의 합산 재방문율 (D1 은 어제 동기까지, D7 은 7일 전 동기까지)"""
        last = self.today() - timedelta(days=d)
        new = back = 0
        for i in range(cohorts):
            day = (last - timedelta(days=i)).isoformat()
            new += int(await self.kv.scard(f"mg:ret:new:{day}"))
            back += int(await self.kv.scard(f"mg:ret:back{d}:{day}"))
        return round(back / new, 4) if new else None

    async def refresh(self, force: bool = False) -> None:
        if not force and time.time() - self._refreshed < self.REFRESH_SEC:
            return
        self._refreshed = time.time()
        for d in RETURN_DAYS:
            r = await self.retention(d)
            if r is not None:
                RETENTION.labels(f"d{d}").set(r)

    # ------------------------------------------------------------------ 링크 전환
    async def funnel(self, visitor_id: str, kind: str, step: str, *, internal: bool, day: Optional[date] = None) -> bool:
        """방문자 · 단계마다 최근 60일 안에 한 번만 센다. 거친 방문자는 날짜별 집합(mg:fun:{kind}:{step}:{날짜})에 두고
        각 집합은 그날로부터 60일 뒤 사라진다 — 예전 한 덩어리 집합은 새 방문자마다 만료가 늘어 사실상 기한이 없었다
        (2026-11-24 처리방침 확정: 링크 전환 기록 60일 뒤 삭제). 예전 키 mg:fun:{kind}:{step} 는 더 쓰지 않아 60일 안에 만료된다"""
        if internal or kind not in KINDS or step not in STEPS or not visitor_id:
            return False
        d = day or self.today()
        try:
            keys = [f"mg:fun:{kind}:{step}:{(d - timedelta(days=i)).isoformat()}" for i in range(FUNNEL_DAYS)]
            if hasattr(self.kv, "pipeline"):             # Redis — 60개 확인을 한 번에
                async with self.kv.pipeline(transaction=False) as p:
                    for k in keys:
                        p.sismember(k, visitor_id)
                    seen = await p.execute()
            else:
                seen = [await self.kv.sismember(k, visitor_id) for k in keys]
            if any(seen):
                return False
            if not await self._add(f"mg:fun:{kind}:{step}:{d.isoformat()}", visitor_id, FUNNEL_SEC):
                return False
            FUNNEL.labels(kind, step).inc()
            await self._count(f"mg:fun:day:{d.isoformat()}", f"{kind}:{step}")
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning(f"링크 전환 집계 실패 error={type(e).__name__}")
            return False

    # ------------------------------------------------------------------ 재판 단계
    async def first_play(self, player_id: str) -> bool:
        """이 플레이어의 첫 재판인가 (처음 시작할 때 한 번 — 그 뒤 단계는 재판에 적어 둔 값으로)"""
        try:
            return await self._add("mg:stage:players", player_id, 400 * 86400)
        except Exception:  # noqa: BLE001
            return False

    async def stage(self, stage: str, *, first: bool, internal: bool, active_sec: Optional[float] = None) -> None:
        if internal or stage not in STAGES:
            return
        f = "true" if first else "false"
        STAGE.labels(stage, f).inc()
        if stage == "verdict" and active_sec is not None:
            ACTIVE_MIN.labels(f).observe(max(0.0, active_sec) / 60)
        try:
            await self._count(f"mg:stage:day:{self.today().isoformat()}", f"{stage}:{f}")
            if stage == "verdict" and active_sec is not None:
                await self.kv.hincrby(f"mg:stage:day:{self.today().isoformat()}", f"sec:{f}", int(active_sec))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"재판 단계 집계 실패 error={type(e).__name__}")

    # ------------------------------------------------------------------ 관리자 표
    async def report(self, days: int = 14) -> dict:
        today = self.today()
        rows: List[dict] = []
        for i in range(days):
            day = today - timedelta(days=i)
            k = day.isoformat()
            new = int(await self.kv.scard(f"mg:ret:new:{k}"))
            row = {"date": k, "new": new}
            for d in RETURN_DAYS:
                done = (today - day).days >= d       # 그날이 아직 안 왔으면 None
                row[f"d{d}"] = int(await self.kv.scard(f"mg:ret:back{d}:{k}")) if done else None
            fun = {kk if isinstance(kk, str) else kk.decode(): int(v)
                   for kk, v in (await self.kv.hgetall(f"mg:fun:day:{k}") or {}).items()}
            st = {kk if isinstance(kk, str) else kk.decode(): int(v)
                  for kk, v in (await self.kv.hgetall(f"mg:stage:day:{k}") or {}).items()}
            row["funnel"] = fun
            row["stages"] = st
            rows.append(row)
        inc = []
        try:      # 운영자 몫을 지우지 못한 날 (정리 스크립트가 적는다 — core/game_stats.py TAINTED_KEY) → 그날 재판 단계 수는 운영자 포함
            inside = {(today - timedelta(days=i)).isoformat() for i in range(days)}
            inc = sorted(d for d in ((x.decode() if isinstance(x, bytes) else x) for x in await self.kv.smembers("mg:gs:tainted") or ())
                         if d in inside)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"운영자 포함 날짜 읽기 실패 error={type(e).__name__}")
        return {"days": rows, "retention": {f"d{d}": await self.retention(d) for d in RETURN_DAYS},
                "tz": str(self.tz), "steps": list(STEPS), "kinds": list(KINDS), "stages": list(STAGES), "operatorIncluded": inc}


GROWTH = GrowthTracker()
