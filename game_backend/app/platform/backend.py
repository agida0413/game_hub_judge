"""
상태 저장 기반 (StateBackend) — 모드들이 함께 쓰는 연결 · 잠금 · 상태 확인

  MemoryBackend  설정 없이 바로 (프로세스 1개 전용, 테스트 · 로컬)
  RedisBackend   파드가 여러 개여도 공유 (운영) — redis.asyncio 클라이언트를 .redis 로 노출
각 모드는 이 위에 자기 저장소를 만든다 (싱글: modes/single/store.py). 키 접두사는 모드마다 겹치지 않게.
방문자 집계 · 하루 AI 비용 상한도 같은 .redis 를 쓴다.
"""
import logging
import time
from abc import ABC, abstractmethod
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)
LOCK_PREFIX = "mg:lock:"   # 기존 키와 같음 (운영 데이터 호환)
_RELEASE_IF_MINE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


class StateBackend(ABC):
    name = "base"
    redis = None   # RedisBackend 만 값이 있다

    @abstractmethod
    async def acquire_lock(self, key: str, ttl_sec: int, token: str = "1") -> bool:
        """같은 대상(재판 · 방)에 요청이 겹치지 않게 — 이미 잠겨 있으면 False. token: 이 잠금의 주인 표시"""

    @abstractmethod
    async def release_lock(self, key: str, token: Optional[str] = None) -> None:
        """token 이 있으면 그 토큰으로 잡은 잠금일 때만 푼다 — TTL 이 지나 다른 요청이 새로 잡은 잠금을
        늦게 끝난 요청이 풀어 버리지 않게 (값 비교 후 삭제). None 이면 무조건 (예전 방식 · 시험)"""

    async def is_locked(self, key: str) -> bool:
        """지금 잠겨 있는가 — 새로고침한 화면이 앞 요청이 끝나기를 기다릴 때"""
        return False

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class MemoryBackend(StateBackend):
    name = "memory"

    def __init__(self):
        self._locks: Dict[str, Tuple[float, str]] = {}      # 키 → (만료 시각, 주인 토큰)

    async def acquire_lock(self, key: str, ttl_sec: int, token: str = "1") -> bool:
        now = time.time()
        if self._locks.get(key, (0, ""))[0] > now:
            return False
        self._locks[key] = (now + ttl_sec, token)
        return True

    async def release_lock(self, key: str, token: Optional[str] = None) -> None:
        held = self._locks.get(key)
        if held and (token is None or held[1] == token):
            self._locks.pop(key, None)

    async def is_locked(self, key: str) -> bool:
        return self._locks.get(key, (0, ""))[0] > time.time()


class RedisBackend(StateBackend):
    name = "redis"

    def __init__(self, url: str):
        import redis.asyncio as redis
        self.redis = redis.from_url(url, decode_responses=True)

    async def acquire_lock(self, key: str, ttl_sec: int, token: str = "1") -> bool:
        return bool(await self.redis.set(LOCK_PREFIX + key, token, nx=True, ex=ttl_sec))

    async def release_lock(self, key: str, token: Optional[str] = None) -> None:
        if token is None:
            await self.redis.delete(LOCK_PREFIX + key)
            return
        await self.redis.eval(_RELEASE_IF_MINE, 1, LOCK_PREFIX + key, token)   # 값 비교 후 삭제 (원자적)

    async def is_locked(self, key: str) -> bool:
        return bool(await self.redis.exists(LOCK_PREFIX + key))

    async def ping(self) -> bool:
        try:
            return bool(await self.redis.ping())
        except Exception:  # noqa: BLE001
            return False

    async def close(self) -> None:
        await self.redis.aclose()


def create_backend(kind: str, redis_url: Optional[str] = None) -> StateBackend:
    """STORE_BACKEND=memory|redis"""
    backend = RedisBackend(redis_url) if kind == "redis" else MemoryBackend()
    logger.info(f"저장소 선택 store={backend.name}")
    return backend
