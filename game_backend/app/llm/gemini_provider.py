"""
Gemini 공급자 (Receipt2Vec 과 같은 google-genai SDK, v1beta)

- 구조화 결과: response_mime_type=application/json + response_json_schema
- 스트리밍: aio.models.generate_content_stream
- 생각 수준(thinking_level): 기본 low — 지원하지 않는 모델(2.5 등)이면 한 번 알아챈 뒤 옵션 없이 호출
- 429(할당량) → CircuitBreaker 로 일정 시간 호출 중단 (Receipt2Vec QuotaGuard 와 같은 정책)
"""
import asyncio
import json
import logging
import re
import time
from typing import AsyncIterator, Optional

from google import genai
from google.genai import errors, types

from app.core.metrics import BUDGET, record_llm
from app.llm.base import CircuitBreaker, LLMError, LLMProvider

logger = logging.getLogger(__name__)


def _retry_delay(message: str) -> Optional[float]:
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s", message)
    return float(m.group(1)) if m else None


def _usage(meta) -> dict:
    """응답의 usage_metadata → 토큰 수 (스트림은 마지막 조각에 들어 있음)"""
    if meta is None:
        return {}
    g = lambda k: int(getattr(meta, k, 0) or 0)   # noqa: E731
    return {"input_tokens": g("prompt_token_count"), "output_tokens": g("candidates_token_count"),
            "thinking_tokens": g("thoughts_token_count"), "cached_tokens": g("cached_content_token_count")}


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, *, api_key: str, model: str, timeout_sec: float, thinking: str = "low"):
        self.model = model
        self.thinking: Optional[str] = None if thinking == "off" else thinking
        self.timeout_sec = timeout_sec
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=int(timeout_sec * 1000)),
        )
        self.breaker = CircuitBreaker()

    def _wrap(self, e: Exception) -> LLMError:
        code = getattr(e, "code", None)
        if code in (402, 429):
            retry_after = _retry_delay(str(e)) or (600 if code == 402 else 60)
            self.breaker.trip(self.name, retry_after)
            return LLMError(f"Gemini 할당량/결제 문제 code={code}", retry_after=retry_after)
        if isinstance(e, asyncio.TimeoutError):
            return LLMError("Gemini 응답 시간 초과")
        return LLMError(f"Gemini 호출 실패: {type(e).__name__}: {str(e)[:300]}")

    def _config(self, **kw) -> types.GenerateContentConfig:
        if self.thinking:
            kw["thinking_config"] = types.ThinkingConfig(thinking_level=self.thinking)
        return types.GenerateContentConfig(**kw)

    def _thinking_unsupported(self, e: Exception) -> bool:
        """이 모델이 thinking_level 을 모르면 끄고 True (호출부가 한 번 재시도)"""
        if self.thinking and getattr(e, "code", None) == 400 and "hinking" in str(e):
            logger.warning(f"Gemini 모델이 thinking_level 미지원 → 끄고 재시도 model={self.model} level={self.thinking}")
            self.thinking = None
            return True
        return False

    async def _check(self, t0: float, mode: str) -> None:
        try:
            self.breaker.check(self.name)
            if await BUDGET.exceeded():
                raise LLMError("오늘 AI 비용 상한에 도달 — 자정까지 규칙 판사로 대체")
        except LLMError as e:
            record_llm(self.name, self.model, seconds=0, status="blocked", mode=mode, error=str(e))
            raise

    async def generate_json(self, *, system: str, prompt: str, schema: dict) -> dict:
        t0 = time.perf_counter()
        await self._check(t0, "json")
        for attempt in (1, 2):
            try:
                res = await asyncio.wait_for(self.client.aio.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=self._config(
                        system_instruction=system,
                        response_mime_type="application/json",
                        response_json_schema=schema,
                        temperature=0.4,
                    ),
                ), timeout=self.timeout_sec)
                break
            except Exception as e:  # noqa: BLE001 — 네트워크(httpx) 오류도 LLMError 로 (규칙 기반 대체)
                if attempt == 1 and self._thinking_unsupported(e):
                    continue
                err = self._wrap(e)
                record_llm(self.name, self.model, seconds=time.perf_counter() - t0, status="error", mode="json", error=str(err))
                raise err from e
        await BUDGET.spend(record_llm(self.name, self.model, seconds=time.perf_counter() - t0, mode="json",
                                      **_usage(res.usage_metadata)))
        try:
            return json.loads(res.text or "")
        except json.JSONDecodeError as e:
            raise LLMError(f"Gemini JSON 파싱 실패: {(res.text or '')[:200]}") from e

    async def _open_stream(self, system: str, prompt: str):
        return await asyncio.wait_for(self.client.aio.models.generate_content_stream(
            model=self.model,
            contents=prompt,
            config=self._config(system_instruction=system, temperature=0.8),
        ), timeout=self.timeout_sec)

    async def stream_text(self, *, system: str, prompt: str) -> AsyncIterator[str]:
        t0 = time.perf_counter()
        await self._check(t0, "stream")
        meta = None
        try:
            try:
                stream = await self._open_stream(system, prompt)
            except errors.APIError as e:
                if not self._thinking_unsupported(e):
                    raise
                stream = await self._open_stream(system, prompt)
            async for chunk in stream:
                if getattr(chunk, "usage_metadata", None) is not None:
                    meta = chunk.usage_metadata
                if chunk.text:
                    yield chunk.text
        except Exception as e:  # noqa: BLE001 — 네트워크(httpx) 오류도 LLMError 로
            err = self._wrap(e)
            record_llm(self.name, self.model, seconds=time.perf_counter() - t0, status="error", mode="stream", error=str(err))
            raise err from e
        await BUDGET.spend(record_llm(self.name, self.model, seconds=time.perf_counter() - t0, mode="stream", **_usage(meta)))
