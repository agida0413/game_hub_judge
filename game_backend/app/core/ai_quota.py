"""
하루 AI 횟수 (게임 중간중간 AI 를 쓰는 게임 공용 — 2026-11-23 사용자: "하루 제한 횟수를 두도록 · 사용자도 알 수 있어야 함")

  단위   게임마다 정한 '한 번' — 최후의 변론(judge)은 AI 재판장이 붙는 재판 1판 (그 판 안의 신문 · 평가 · 판결 호출은 더 세지 않는다)
  한도   게임 키별 · 계정 / 손님별 — 환경 변수로 바꾼다 (judge: AI_DAILY_TRIALS_USER=5 · AI_DAILY_TRIALS_GUEST=3)
         한국 시간 0시에 다시 채운다. 운영자는 세지 않는다 (부르는 쪽이 판단 — 지표 제외와 같은 기준)
  넘으면 막지 않는다 — 부르는 쪽이 AI 없는 규칙 진행으로 바꾼다 (최후의 변론: 규칙 재판장). 하루 AI 비용 상한(BUDGET)은 그대로 위에 남는다
  중복   한 번의 단위(재판 ID 등)는 여러 번 take 해도 한 번만 센다 — Redis 집합 mg:aiq:{게임}:{날짜}:{신원} (SADD · 2일 뒤 만료)
  Redis 가 없으면(로컬 · 시험) 프로세스 메모리. 집계 실패는 게임을 막지 않는다 (AI 쪽으로 — 비용은 BUDGET 이 지킨다)
"""
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, Optional, Set
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

KEEP_SEC = 2 * 86400


@dataclass(frozen=True)
class QuotaRule:
    user_env: str
    user_default: int
    guest_env: str
    guest_default: int


# 게임 키 → 한도 (다른 게임의 AI 기능도 여기에 한 줄 — 예: 단체방 AI 답변)
RULES: Dict[str, QuotaRule] = {
    "judge": QuotaRule("AI_DAILY_TRIALS_USER", 5, "AI_DAILY_TRIALS_GUEST", 3),
}


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return default


class AiQuota:
    def __init__(self):
        self.redis, self.tz = None, ZoneInfo("Asia/Seoul")
        self._mem: Dict[str, Set[str]] = {}

    def configure(self, *, redis=None, tz: str = "Asia/Seoul") -> None:
        self.redis, self.tz = redis, ZoneInfo(tz)
        self._mem = {}

    # ------------------------------------------------------------------ 날짜 · 한도
    def now(self) -> datetime:
        return datetime.now(self.tz)

    def day(self, now: Optional[datetime] = None) -> str:
        return (now or self.now()).astimezone(self.tz).date().isoformat()

    def reset_at(self, now: Optional[datetime] = None) -> str:
        """다음 한국 시간 0시"""
        n = (now or self.now()).astimezone(self.tz)
        return (datetime(n.year, n.month, n.day, tzinfo=self.tz) + timedelta(days=1)).isoformat()

    @staticmethod
    def limit(game: str, guest: bool) -> int:
        r = RULES.get(game)
        if not r:
            return 0
        return _int_env(r.guest_env, r.guest_default) if guest else _int_env(r.user_env, r.user_default)

    def _key(self, game: str, who: str, now: Optional[datetime] = None) -> str:
        return f"mg:aiq:{game}:{self.day(now)}:{who}"

    # ------------------------------------------------------------------ 읽기 · 쓰기
    async def _members(self, key: str) -> Set[str]:
        if self.redis is not None:
            try:
                return {m.decode() if isinstance(m, bytes) else str(m) for m in await self.redis.smembers(key)}
            except Exception as e:  # noqa: BLE001
                logger.warning(f"AI 횟수 확인 실패 error={type(e).__name__}")
                return set()
        return set(self._mem.get(key, set()))

    async def _add(self, key: str, unit: str) -> None:
        if self.redis is not None:
            try:
                async with self.redis.pipeline(transaction=False) as p:
                    p.sadd(key, unit)
                    p.expire(key, KEEP_SEC)
                    await p.execute()
            except Exception as e:  # noqa: BLE001
                logger.warning(f"AI 횟수 기록 실패 error={type(e).__name__}")
            return
        self._mem.setdefault(key, set()).add(unit)

    async def status(self, game: str, who: str, guest: bool, now: Optional[datetime] = None) -> dict:
        """{used, limit, left, resetAt}"""
        lim = self.limit(game, guest)
        used = len(await self._members(self._key(game, who, now)))
        return {"used": used, "limit": lim, "left": max(0, lim - used), "resetAt": self.reset_at(now)}

    async def take(self, game: str, who: str, guest: bool, unit: str, now: Optional[datetime] = None) -> tuple:
        """한 번 쓰기 — (AI 를 써도 되나, status). 같은 unit 은 다시 세지 않는다 (이미 센 unit 이면 True)"""
        key = self._key(game, who, now)
        members = await self._members(key)
        lim = self.limit(game, guest)
        if unit in members:
            return True, {"used": len(members), "limit": lim, "left": max(0, lim - len(members)), "resetAt": self.reset_at(now)}
        if len(members) >= lim:
            return False, {"used": len(members), "limit": lim, "left": 0, "resetAt": self.reset_at(now)}
        await self._add(key, unit)
        used = len(members) + 1
        return True, {"used": used, "limit": lim, "left": max(0, lim - used), "resetAt": self.reset_at(now)}


    async def usage_summary(self, game: str, now: Optional[datetime] = None) -> dict:
        """운영자 현황판 — 오늘 이 게임 AI 를 쓴 사람 수와 하루 횟수를 다 쓴 사람 수 (신원 · 닉네임은 내보내지 않는다 · 개수만)
        손님(g_ 로 시작)과 계정은 한도가 달라 따로 센다"""
        day = self.day(now)
        prefix = f"mg:aiq:{game}:{day}:"
        counts: Dict[str, int] = {}
        if self.redis is not None:
            try:
                async for k in self.redis.scan_iter(match=prefix + "*", count=500):
                    k = k.decode() if isinstance(k, bytes) else str(k)
                    counts[k[len(prefix):]] = int(await self.redis.scard(k))
            except Exception as e:  # noqa: BLE001
                logger.warning(f"AI 횟수 집계 실패 error={type(e).__name__}")
        else:
            counts = {k[len(prefix):]: len(v) for k, v in self._mem.items() if k.startswith(prefix)}
        out = {"day": day, "userLimit": self.limit(game, False), "guestLimit": self.limit(game, True)}
        for name, guest in (("users", False), ("guests", True)):
            lim = self.limit(game, guest)
            used = [n for who, n in counts.items() if who.startswith("g_") == guest]
            out[name] = {"people": len(used), "trials": sum(used), "exhausted": sum(1 for n in used if lim and n >= lim)}
        return out



AI_QUOTA = AiQuota()
