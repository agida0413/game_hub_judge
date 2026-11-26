"""
Redis 저장소 — game-backend 를 여러 인스턴스로 늘려도 세션 · 잠금을 공유

키 구조 (접두사 mg:)
  mg:trial:{id}        재판 세션 JSON (TTL)
  mg:lock:{key}        잠금 (SET NX EX) — 공용 StateBackend 가 담당
  mg:ptrials:{player}  플레이어의 재판 ID (sorted set, 점수 = 시작 시각) — 이어 하기 목록. 재판과 같은 TTL
  (랭크 · 티어는 인증 서비스의 Postgres — 예전 리더보드 mg:lb:* 는 쓰지 않는다)
"""
import json
import time
from typing import List, Optional

from app.modes.single.models import Trial
from app.modes.single.store import SingleStore
from app.platform.backend import StateBackend

PREFIX = "mg"


class RedisSingleStore(SingleStore):
    name = "redis"

    def __init__(self, backend: StateBackend, trial_ttl_sec: int):
        super().__init__(backend)            # 공용 Redis 연결 (잠금 · 방문자 · 비용 상한과 같은 클라이언트)
        self.redis = backend.redis
        self.trial_ttl_sec = trial_ttl_sec

    async def save_trial(self, trial: Trial) -> None:
        await self.redis.set(f"{PREFIX}:trial:{trial.id}", json.dumps(trial.dump(), ensure_ascii=False),
                             ex=self.trial_ttl_sec)

    async def get_trial(self, trial_id: str) -> Optional[Trial]:
        raw = await self.redis.get(f"{PREFIX}:trial:{trial_id}")
        return Trial.model_validate_json(raw) if raw else None

    async def index_trial(self, player_id: str, trial_id: str) -> None:
        key = f"{PREFIX}:ptrials:{player_id}"
        now = time.time()
        await self.redis.zadd(key, {trial_id: now})
        await self.redis.zremrangebyscore(key, 0, now - self.trial_ttl_sec)   # 재판 기록이 이미 사라졌을 것
        await self.redis.expire(key, self.trial_ttl_sec)

    async def player_trials(self, player_id: str) -> List[str]:
        return list(await self.redis.zrevrange(f"{PREFIX}:ptrials:{player_id}", 0, 49))

    async def unindex_trial(self, player_id: str, trial_id: str) -> None:
        await self.redis.zrem(f"{PREFIX}:ptrials:{player_id}", trial_id)

    # mg:challenge:{token} — 도전장 JSON (30일)
    async def save_challenge(self, token: str, data: dict, ttl_sec: int) -> None:
        await self.redis.set(f"{PREFIX}:challenge:{token}", json.dumps(data, ensure_ascii=False), ex=ttl_sec)

    async def get_challenge(self, token: str) -> Optional[dict]:
        raw = await self.redis.get(f"{PREFIX}:challenge:{token}")
        return json.loads(raw) if raw else None

    # mg:pchallenges:{player} 보낸 도전장 (정렬 집합, 30일) · mg:challenge:stat:{token} 받은 사람 수 (해시, 30일)
    async def index_challenge(self, player_id: str, token: str, ttl_sec: int) -> None:
        key = f"{PREFIX}:pchallenges:{player_id}"
        now = time.time()
        await self.redis.zadd(key, {token: now})
        await self.redis.zremrangebyscore(key, 0, now - ttl_sec)
        await self.redis.expire(key, ttl_sec)

    async def player_challenges(self, player_id: str) -> List[str]:
        return [t if isinstance(t, str) else t.decode() for t in
                await self.redis.zrevrange(f"{PREFIX}:pchallenges:{player_id}", 0, 19)]

    async def bump_challenge(self, token: str, field: str, ttl_sec: int) -> None:
        key = f"{PREFIX}:challenge:stat:{token}"
        await self.redis.hincrby(key, field, 1)
        await self.redis.expire(key, ttl_sec)

    async def challenge_stats(self, token: str) -> dict:
        raw = await self.redis.hgetall(f"{PREFIX}:challenge:stat:{token}") or {}
        return {(k if isinstance(k, str) else k.decode()): int(v) for k, v in raw.items()}
