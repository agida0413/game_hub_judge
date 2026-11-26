"""카탈로그 이벤트 발행 (Redis Pub/Sub) — 형식 · 채널은 계약 패키지(makgan_contract.events)"""
import logging
from typing import Optional

from makgan_contract.events import CHANNEL, make_event

logger = logging.getLogger(__name__)


class EventPublisher:
    """기본: 아무것도 보내지 않음 (테스트 · 이벤트 버스 없는 환경)"""
    name = "none"

    def __init__(self):
        self.sent = []          # 테스트에서 확인용

    async def emit(self, kind: str, case_id: Optional[str] = None) -> None:
        self.sent.append((kind, case_id))

    async def close(self) -> None:
        pass


class RedisEventPublisher(EventPublisher):
    name = "redis"

    def __init__(self, url: str):
        super().__init__()
        import redis.asyncio as redis
        self.client = redis.from_url(url)

    async def emit(self, kind: str, case_id: Optional[str] = None) -> None:
        await super().emit(kind, case_id)
        try:
            receivers = await self.client.publish(CHANNEL, make_event(kind, case_id))
            logger.info(f"이벤트 발행 type={kind} case={case_id} receivers={receivers}")
        except Exception as e:  # noqa: BLE001  — 이벤트 실패는 작업을 막지 않는다 (게임 서버는 TTL 로 따라옴)
            logger.warning(f"이벤트 발행 실패 type={kind} case={case_id} error={e}")

    async def close(self) -> None:
        await self.client.aclose()


def create_publisher(url: str) -> EventPublisher:
    return RedisEventPublisher(url) if url else EventPublisher()
