"""
접속 중인 사람의 활동 — '누가 · 어느 사건 · 어떤 단계' (스스로 공개를 켠 계정만)

2026-11-24 종료 ('내 활동 보이기' — 사용자 확정 · 처리방침 2026-12-26 판에서 삭제): api/common.py 가 더는 put 하지 않고,
  로그인 계정이 접속 알림을 보내면 drop 으로 남은 표시를 지운다. 새로 쓰지 않으므로 남은 키도 마지막 기록 1시간 뒤 만료된다.
  다시 켜려면 처리방침에 먼저 적는다 (동의 기반 수집 · 공개)

개인정보 원칙
  - 동의: 화면 설정 '내 활동 보이기' 를 켠 계정만 여기에 남는다 (기본 꺼짐). 끄면 바로 지운다
  - 최소: 닉네임(토큰에서) · 사건 ID · 단계 · 마지막 시각만. IP · 기기 · 방문자 ID 는 남기지 않는다
  - 짧은 보관: 3분(WINDOW_SEC) 안에 다시 알리지 않으면 사라진다 — 로그에도 남기지 않는다
  - 보는 사람: 로그인한 계정만 (목록 API 가 토큰을 요구)

Redis: mg:presence:at (정렬 집합 계정 → 마지막 시각) + mg:presence:data (해시 계정 → JSON). 없으면(로컬 · 시험) 메모리
"""
from __future__ import annotations

import json
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

STAGES = ("browsing", "case", "investigating", "court", "witness", "final", "verdict", "records")
WINDOW_SEC = 180
LIST_LIMIT = 50
AT, DATA = "mg:presence:at", "mg:presence:data"


class PresenceBoard:
    def __init__(self, redis=None):
        self.redis = redis
        self._mem: dict = {}          # 계정 → (시각, dict)

    async def put(self, user_id: str, nickname: str, stage: str, case_id: Optional[str]) -> None:
        if stage not in STAGES:
            return
        now = time.time()
        entry = {"nickname": nickname[:24], "stage": stage, "caseId": case_id}
        if self.redis is None:
            self._mem[user_id] = (now, entry)
            return
        try:
            async with self.redis.pipeline(transaction=False) as p:
                p.zadd(AT, {user_id: now})
                p.hset(DATA, user_id, json.dumps(entry, ensure_ascii=False))
                p.expire(AT, 3600)
                p.expire(DATA, 3600)
                await p.execute()
        except Exception as e:  # noqa: BLE001 — 표시 기능 실패가 게임을 막지 않게
            logger.warning(f"활동 표시 저장 실패 error={type(e).__name__}")

    async def drop(self, user_id: str) -> None:
        """공개를 끄거나 로그아웃 — 바로 지운다"""
        if self.redis is None:
            self._mem.pop(user_id, None)
            return
        try:
            async with self.redis.pipeline(transaction=False) as p:
                p.zrem(AT, user_id)
                p.hdel(DATA, user_id)
                await p.execute()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"활동 표시 삭제 실패 error={type(e).__name__}")

    async def active(self) -> list:
        """3분 안에 알려 온 공개 계정 — [(계정, 마지막 시각, dict)] 최근 순"""
        now = time.time()
        if self.redis is None:
            for k in [k for k, (t, _) in self._mem.items() if t < now - WINDOW_SEC]:
                del self._mem[k]
            rows = sorted(((k, t, d) for k, (t, d) in self._mem.items()), key=lambda r: -r[1])
            return rows[:LIST_LIMIT]
        try:
            stale = await self.redis.zrangebyscore(AT, 0, now - WINDOW_SEC)
            if stale:
                async with self.redis.pipeline(transaction=False) as p:
                    p.zremrangebyscore(AT, 0, now - WINDOW_SEC)
                    p.hdel(DATA, *stale)
                    await p.execute()
            ids = await self.redis.zrevrange(AT, 0, LIST_LIMIT - 1, withscores=True)
            if not ids:
                return []
            raw = await self.redis.hmget(DATA, [k for k, _ in ids])
            out = []
            for (k, t), v in zip(ids, raw):
                if v:
                    try:
                        out.append((k, float(t), json.loads(v)))
                    except ValueError:
                        continue
            return out
        except Exception as e:  # noqa: BLE001
            logger.warning(f"활동 표시 조회 실패 error={type(e).__name__}")
            return []
