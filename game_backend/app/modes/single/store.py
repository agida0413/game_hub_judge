"""
싱글플레이 저장소 인터페이스 (SingleStore)

  재판 세션(Trial)     : 저장 · 조회 (TTL)
  잠금                 : 같은 재판에 변론이 동시에 두 번 들어오는 것 방지 — 공용 StateBackend 에 맡긴다
  (랭크 · 티어는 인증 서비스 — 이 저장소에는 없다)

구현: store_memory.MemorySingleStore (테스트 · 로컬) · store_redis.RedisSingleStore (운영)
멀티플레이는 자기 저장소(MultiStore)를 따로 만든다 — 이 파일은 바꾸지 않는다.
"""
import asyncio
from abc import ABC, abstractmethod
from typing import List, Optional

from app.modes.single.models import Trial
from app.platform.backend import StateBackend


class SingleStore(ABC):
    name = "base"

    def __init__(self, backend: StateBackend):
        self.backend = backend

    @abstractmethod
    async def save_trial(self, trial: Trial) -> None: ...

    @abstractmethod
    async def get_trial(self, trial_id: str) -> Optional[Trial]: ...

    # 플레이어별 재판 목록 (이어 하기 — 다른 기기 · 재접속에서도). 진행 중인지는 서비스가 재판을 읽어 가린다
    @abstractmethod
    async def index_trial(self, player_id: str, trial_id: str) -> None: ...

    @abstractmethod
    async def player_trials(self, player_id: str) -> List[str]: ...

    @abstractmethod
    async def unindex_trial(self, player_id: str, trial_id: str) -> None: ...

    # 도전장 (challenge.py) — 재판보다 오래 (30일). 구현이 없으면 도전장 기능만 꺼진다
    async def save_challenge(self, token: str, data: dict, ttl_sec: int) -> None:
        return None

    async def get_challenge(self, token: str) -> Optional[dict]:
        return None

    # 보낸 사람의 도전장 목록 · 도전장마다 받은 사람 수 (accepted · completed · beaten — 닉네임 없이 숫자만)
    async def index_challenge(self, player_id: str, token: str, ttl_sec: int) -> None:
        return None

    async def player_challenges(self, player_id: str) -> List[str]:
        return []

    async def bump_challenge(self, token: str, field: str, ttl_sec: int) -> None:
        return None

    async def challenge_stats(self, token: str) -> dict:
        return {}

    async def acquire_lock(self, key: str, ttl_sec: int, token: str = "1") -> bool:
        return await self.backend.acquire_lock(key, ttl_sec, token)

    async def is_locked(self, key: str) -> bool:
        return await self.backend.is_locked(key)

    async def release_lock(self, key: str, token: Optional[str] = None) -> None:
        # 요청이 취소돼도(새로고침 · 연결 끊김) 잠금은 끝까지 푼다 — 취소가 해제 await 까지 끊으면 잠금이 TTL(3분) 동안 남아
        # 새로고침한 화면이 "이전 요청을 처리하고 있어요" 로 멈췄다
        #   (예전엔 shield 뒤에 한 번 더 풀었다 — 토큰 방식에서는 한 번이면 된다)
        await asyncio.shield(self.backend.release_lock(key, token))

    async def ping(self) -> bool:
        return await self.backend.ping()


def create_single_store(backend: StateBackend, trial_ttl_sec: int) -> SingleStore:
    """공용 기반이 Redis 면 Redis 저장소, 아니면 메모리 저장소"""
    if backend.redis is not None:
        from app.modes.single.store_redis import RedisSingleStore
        return RedisSingleStore(backend, trial_ttl_sec)
    from app.modes.single.store_memory import MemorySingleStore
    return MemorySingleStore(trial_ttl_sec, backend)
