"""
실화 법정 저장소 (MultiStore) — 공용 StateBackend 위, 키 접두사 mg:multi: (싱글플레이 mg:trial 과 겹치지 않음)

  mg:multi:case:{id}            사건 JSON (TTL — 판결 뒤 보관 기한이 지나면 자동 삭제)
  mg:multi:invite:{sha256}      초대 토큰 해시 → 사건 ID (TTL = 초대 기한)
  mg:multi:user:{uid}           내 사건 ID 목록 (집합)
  mg:multi:cnt:{name}           횟수 제한 카운터 (TTL)
  mg:multi:block:{uid}          내가 차단한 사람 ID (집합)
  mg:multi:blockedby:{uid}      나를 차단한 사람 수 계산용 (집합)
  mg:multi:share:{shareId}      공개 결과 카드 (개인정보 없음)
메모리 구현은 프로세스 하나 전용 (테스트 · 로컬). Redis 구현은 파드끼리 공유.
"""
import json
import logging
import time
from typing import Dict, Optional, Set, Tuple

from app.modes.multi.models import MultiCase
from app.platform.backend import StateBackend

P = "mg:multi:"
logger = logging.getLogger(__name__)


class MultiStore:
    """키-값 기본 동작(get/set/incr/집합)만 구현체가 갖고, 사건 단위 동작은 여기서 조립"""
    name = "base"

    def __init__(self, backend: StateBackend):
        self.backend = backend

    # ---- 구현체가 채우는 기본 동작
    async def _get(self, key: str) -> Optional[str]: ...
    async def _set(self, key: str, value: str, ttl: int) -> None: ...
    async def _del(self, key: str) -> None: ...
    async def _incr(self, key: str, ttl: int) -> int: ...
    async def _sadd(self, key: str, member: str) -> None: ...
    async def _srem(self, key: str, member: str) -> None: ...
    async def _smembers(self, key: str) -> Set[str]: ...
    async def _rpush(self, key: str, value: str, ttl: int) -> int: ...
    async def _lrange(self, key: str, start: int) -> list: ...

    # ---- 실시간 법정 이벤트 (목록 — 파드끼리 공유 · 2일)
    async def ev_push(self, case_id: str, event: dict) -> int:
        return await self._rpush(f"{P}ev:{case_id}", json.dumps(event, ensure_ascii=False), 2 * 86400)

    async def ev_range(self, case_id: str, start: int) -> list:
        return [json.loads(x) for x in await self._lrange(f"{P}ev:{case_id}", max(0, start))]

    # ---- 사건
    async def save_case(self, case: MultiCase, ttl: int) -> None:
        await self._set(f"{P}case:{case.id}", json.dumps(case.dump(), ensure_ascii=False), ttl)

    async def get_case(self, case_id: str) -> Optional[MultiCase]:
        raw = await self._get(f"{P}case:{case_id}")
        return MultiCase.model_validate_json(raw) if raw else None

    async def delete_case(self, case: MultiCase) -> None:
        await self._del(f"{P}case:{case.id}")
        await self._del(f"{P}ev:{case.id}")
        await self._srem(f"{P}reported", case.id)
        for p in (case.filer, case.respondent):
            if p:
                await self._srem(f"{P}user:{p.id}", case.id)

    async def link_user(self, user_id: str, case_id: str) -> None:
        await self._sadd(f"{P}user:{user_id}", case_id)

    async def user_case_ids(self, user_id: str) -> Set[str]:
        return await self._smembers(f"{P}user:{user_id}")

    async def unlink_user(self, user_id: str, case_id: str) -> None:
        await self._srem(f"{P}user:{user_id}", case_id)

    # ---- 초대
    async def set_invite(self, token_hash: str, case_id: str, ttl: int) -> None:
        await self._set(f"{P}invite:{token_hash}", case_id, ttl)

    async def get_invite(self, token_hash: str) -> Optional[str]:
        return await self._get(f"{P}invite:{token_hash}")

    async def del_invite(self, token_hash: str) -> None:
        await self._del(f"{P}invite:{token_hash}")

    # ---- 횟수 제한
    async def sweep(self, limit: int = 200) -> int:
        return 0

    async def bump(self, name: str, ttl: int) -> int:
        return await self._incr(f"{P}cnt:{name}", ttl)

    async def count(self, name: str) -> int:
        raw = await self._get(f"{P}cnt:{name}")
        return int(raw or 0)

    async def set_flag(self, name: str, ttl: int) -> None:
        await self._set(f"{P}cnt:{name}", "1", ttl)

    # ---- 차단
    async def block(self, user_id: str, other_id: str, nickname: str = "") -> None:
        await self._sadd(f"{P}block:{user_id}", other_id)
        await self._sadd(f"{P}blockedby:{other_id}", user_id)
        if nickname:                                   # 차단 목록 화면에 보여 줄 닉네임 (차단을 풀면 지움)
            await self._set(f"{P}blockname:{user_id}:{other_id}", nickname[:16], 400 * 86400)

    async def unblock(self, user_id: str, other_id: str) -> None:
        await self._srem(f"{P}block:{user_id}", other_id)
        await self._srem(f"{P}blockedby:{other_id}", user_id)
        await self._del(f"{P}blockname:{user_id}:{other_id}")

    async def blocks(self, user_id: str) -> list:
        out = []
        for other in await self._smembers(f"{P}block:{user_id}"):
            out.append({"id": other, "nickname": await self._get(f"{P}blockname:{user_id}:{other}") or "(알 수 없음)"})
        return out

    async def is_blocked(self, user_id: str, other_id: str) -> bool:
        return other_id in await self._smembers(f"{P}block:{user_id}")

    async def blocked_by_count(self, user_id: str) -> int:
        return len(await self._smembers(f"{P}blockedby:{user_id}"))

    # ---- 공개 결과 카드
    async def set_share(self, share_id: str, card: dict, ttl: int) -> None:
        await self._set(f"{P}share:{share_id}", json.dumps(card, ensure_ascii=False), ttl)

    async def get_share(self, share_id: str) -> Optional[dict]:
        raw = await self._get(f"{P}share:{share_id}")
        return json.loads(raw) if raw else None

    async def del_share(self, share_id: str) -> None:
        await self._del(f"{P}share:{share_id}")

    # ---- 신고된 사건 목록 (운영자 처리 대기)
    async def mark_reported(self, case_id: str) -> None:
        await self._sadd(f"{P}reported", case_id)

    async def unmark_reported(self, case_id: str) -> None:
        await self._srem(f"{P}reported", case_id)

    async def reported_ids(self) -> Set[str]:
        return await self._smembers(f"{P}reported")

    # ---- 신고 누적 (피신고자 기준 · 사건 단위로 한 번만 · 90일)
    REPORT_KEEP_SEC = 90 * 86400      # 받은 신고 기록은 90일 (처리방침 2절 — 법무 A8). 집합 자체엔 TTL 이 없어 '사건@시각' 으로 적고 셀 때 정리

    async def add_report_against(self, user_id: str, case_id: str, now: Optional[float] = None) -> None:
        key = f"{P}against:{user_id}"
        if any(m.split("@")[0] == case_id for m in await self._smembers(key)):
            return
        await self._sadd(key, f"{case_id}@{int(now or time.time())}")

    async def report_against_count(self, user_id: str, now: Optional[float] = None) -> int:
        key, now = f"{P}against:{user_id}", now or time.time()
        n = 0
        for m in await self._smembers(key):
            case_id, _, at = m.partition("@")
            if at and now - float(at) > self.REPORT_KEEP_SEC:
                await self._srem(key, m)              # 90일 지난 신고는 지운다
            else:
                n += 1
        return n

    # ---- 잠금 (같은 사건에 두 요청이 겹치지 않게)
    async def acquire_lock(self, key: str, ttl_sec: int) -> bool:
        return await self.backend.acquire_lock("multi:" + key, ttl_sec)

    async def release_lock(self, key: str) -> None:
        await self.backend.release_lock("multi:" + key)


class MemoryMultiStore(MultiStore):
    name = "memory"

    def __init__(self, backend: StateBackend):
        super().__init__(backend)
        self._kv: Dict[str, Tuple[float, str]] = {}
        self._sets: Dict[str, Set[str]] = {}
        self._lists: Dict[str, list] = {}

    def _alive(self, key: str) -> Optional[str]:
        item = self._kv.get(key)
        if not item:
            return None
        if item[0] < time.time():
            self._kv.pop(key, None)
            return None
        return item[1]

    async def _get(self, key):
        return self._alive(key)

    async def _set(self, key, value, ttl):
        self._kv[key] = (time.time() + max(1, ttl), value)

    async def _del(self, key):
        self._kv.pop(key, None)

    async def _incr(self, key, ttl):
        cur = self._alive(key)
        if cur is None:
            self._kv[key] = (time.time() + max(1, ttl), "1")
            return 1
        exp = self._kv[key][0]
        self._kv[key] = (exp, str(int(cur) + 1))
        return int(cur) + 1

    async def _sadd(self, key, member):
        self._sets.setdefault(key, set()).add(member)

    async def _srem(self, key, member):
        self._sets.get(key, set()).discard(member)

    async def _smembers(self, key) -> Set[str]:
        return set(self._sets.get(key, set()))

    async def _rpush(self, key, value, ttl):
        self._lists.setdefault(key, []).append(value)
        return len(self._lists[key])

    async def _lrange(self, key, start):
        return list(self._lists.get(key, []))[start:]


DURABLE = (f"{P}case:", f"{P}invite:", f"{P}share:")
EXPIRY = f"{P}expiry"


class RedisMultiStore(MultiStore):
    """운영 Redis 는 maxmemory + volatile-lru — TTL 이 달린 키는 메모리가 차면 '조용히' 지워진다 (법무 검토 A4).
    사건 · 초대 · 결과 카드는 TTL 없이 저장하고(→ volatile-lru 가 고르지 않음), 만료 시각은 정렬 집합 mg:multi:expiry 에.
    읽을 때 만료를 확인하고(즉시 삭제), mode 의 청소 작업이 30초마다 지난 것을 지운다. 차단 · 신고 집합도 TTL 없음.
    메모리가 정말 차면 쓰기가 OOM 오류로 실패한다 — 조용히 사라지는 대신 시끄럽게 (지표 · 알림으로 잡는다)."""
    name = "redis"

    def __init__(self, backend: StateBackend):
        super().__init__(backend)
        self.redis = backend.redis

    @staticmethod
    def _durable(key: str) -> bool:
        return key.startswith(DURABLE)

    async def _get(self, key):
        if self._durable(key):
            exp = await self.redis.zscore(EXPIRY, key)
            if exp is not None and float(exp) < time.time():
                await self._del(key)
                return None
        return await self.redis.get(key)

    async def _set(self, key, value, ttl):
        if self._durable(key):
            await self.redis.set(key, value)
            await self.redis.zadd(EXPIRY, {key: time.time() + max(1, ttl)})
        else:
            await self.redis.set(key, value, ex=max(1, ttl))

    async def _del(self, key):
        await self.redis.delete(key)
        if self._durable(key):
            await self.redis.zrem(EXPIRY, key)

    async def sweep(self, limit: int = 200) -> int:
        """만료 시각이 지난 사건 · 초대 · 결과 카드 삭제 — 지운 수"""
        keys = await self.redis.zrangebyscore(EXPIRY, "-inf", time.time(), start=0, num=limit)
        for key in keys:
            await self._del(key)
        return len(keys)

    async def _incr(self, key, ttl):
        n = await self.redis.incr(key)
        if n == 1:
            await self.redis.expire(key, max(1, ttl))
        return int(n)

    async def _sadd(self, key, member):
        await self.redis.sadd(key, member)              # TTL 없음 — 차단 · 신고 기록이 메모리 압박으로 사라지지 않게

    async def _srem(self, key, member):
        await self.redis.srem(key, member)

    async def _smembers(self, key) -> Set[str]:
        return set(await self.redis.smembers(key))

    async def _rpush(self, key, value, ttl):
        n = await self.redis.rpush(key, value)
        if n == 1:
            await self.redis.expire(key, ttl)
        if n > 400:                                   # 사건 하나의 실시간 기록 상한 (오래된 것부터는 지우지 않음 — 번호가 어긋나므로 그냥 멈춤)
            logger.warning(f"실화 법정 실시간 이벤트가 많음 key={key} n={n}")
        return int(n)

    async def _lrange(self, key, start):
        return await self.redis.lrange(key, start, -1)


def create_multi_store(backend: StateBackend) -> MultiStore:
    return RedisMultiStore(backend) if backend.redis is not None else MemoryMultiStore(backend)
