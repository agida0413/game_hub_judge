"""
운영 알림 — Slack Incoming Webhook (SLACK_WEBHOOK_URL, 비우면 보내지 않음)
  일 배치 실패 · 내일 사건이 없음(대기열 비었음) · 생성된 사건이 검수를 기다림
알림 실패는 작업을 막지 않는다.
"""
import asyncio
import json
import logging
import urllib.request

logger = logging.getLogger(__name__)


class Alerts:
    def __init__(self, webhook_url: str = ""):
        self.url = webhook_url
        self.sent = []      # 테스트 확인용

    async def send(self, text: str) -> None:
        self.sent.append(text)
        if not self.url:
            return
        body = json.dumps({"text": f"[막간 · 사건 배치] {text}"}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        try:
            await asyncio.to_thread(urllib.request.urlopen, req, timeout=10)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Slack 알림 실패 error={type(e).__name__}")
