"""
카탈로그 이벤트 구독 — 사건 배치 서비스가 보낸 발행 · 보관 · 미디어 변경을 받아 캐시를 비운다

  채널 · 형식: makgan_contract.events (Redis Pub/Sub)
  연결이 끊기면 다시 붙는다. 구독이 멈춰도 게임은 캐시 TTL 로 따라오므로 기동을 막지 않는다.
"""
import asyncio
import logging
from typing import Optional

from makgan_contract.events import CHANNEL, parse_event

from app.catalog.base import CaseCatalog

logger = logging.getLogger(__name__)


def handle_event(catalog: CaseCatalog, raw) -> Optional[dict]:
    event = parse_event(raw)
    if event:
        catalog.invalidate(event.get("caseId"))
        logger.info(f"카탈로그 이벤트 type={event['type']} case={event.get('caseId')} → 캐시 비움")
    return event


class CatalogSubscriber:
    def __init__(self, url: str, catalog: CaseCatalog):
        self.url, self.catalog = url, catalog
        self._task: Optional[asyncio.Task] = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="catalog-events")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    async def _run(self) -> None:
        import redis.asyncio as redis
        delay = 1
        while True:
            client = redis.from_url(self.url)
            try:
                async with client.pubsub() as pubsub:
                    await pubsub.subscribe(CHANNEL)
                    logger.info(f"카탈로그 이벤트 구독 시작 channel={CHANNEL}")
                    self.catalog.invalidate()          # 끊겨 있던 동안 놓친 이벤트 대비
                    delay = 1
                    async for msg in pubsub.listen():
                        if msg.get("type") == "message":
                            handle_event(self.catalog, msg.get("data"))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                logger.warning(f"카탈로그 이벤트 구독 끊김 → {delay}초 뒤 재연결 error={type(e).__name__}: {e}")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
            finally:
                await client.aclose()
