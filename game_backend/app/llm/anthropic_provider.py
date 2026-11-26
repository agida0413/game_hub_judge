"""
Claude (Anthropic API) 공급자

- 구조화 결과: output_config.format(json_schema) → 스키마에 맞는 JSON 만 반환
- 스트리밍: messages.stream().text_stream
- effort: 게임은 응답 속도가 중요해 기본 low (ANTHROPIC_EFFORT 로 조정)
- 안전 정책 거절(stop_reason=refusal) 대비: 서버측 fallback("default") 사용, 그래도 거절이면 LLMRefusal
"""
import json
import logging
import time
from typing import AsyncIterator

import anthropic

from app.core.metrics import BUDGET, record_llm
from app.llm.base import CircuitBreaker, LLMError, LLMProvider, LLMRefusal

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, *, api_key: str, model: str, effort: str, timeout_sec: float):
        self.model = model
        self.effort = effort
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout_sec, max_retries=2)
        self.breaker = CircuitBreaker()

    def _common(self) -> dict:
        return {"model": self.model, "betas": [FALLBACK_BETA], "fallbacks": "default"}

    def _wrap(self, e: Exception) -> LLMError:
        if isinstance(e, anthropic.RateLimitError):
            retry_after = float(e.response.headers.get("retry-after", "60") or 60)
            self.breaker.trip(self.name, retry_after)
            return LLMError(f"Claude 요청 한도 초과: {e.message}", retry_after=retry_after)
        if isinstance(e, anthropic.AuthenticationError):
            self.breaker.trip(self.name, 600)   # 키가 잘못됐으면 계속 실패하므로 길게 쉼
            return LLMError("Claude API 키가 올바르지 않음")
        if isinstance(e, anthropic.APIStatusError):
            return LLMError(f"Claude 오류 status={e.status_code}: {e.message}")
        if isinstance(e, anthropic.APIConnectionError):
            return LLMError(f"Claude 연결 실패: {e}")
        return LLMError(f"Claude 호출 실패: {type(e).__name__}: {e}")

    async def generate_json(self, *, system: str, prompt: str, schema: dict) -> dict:
        self.breaker.check(self.name)
        if await BUDGET.exceeded():
            record_llm(self.name, self.model, seconds=0, status="blocked", error="daily budget")
            raise LLMError("오늘 AI 비용 상한에 도달 — 자정까지 규칙 판사로 대체")
        t0 = time.perf_counter()
        try:
            res = await self.client.beta.messages.create(
                **self._common(),
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.APIError as e:
            err = self._wrap(e)
            record_llm(self.name, self.model, seconds=time.perf_counter() - t0, status="error", error=str(err))
            raise err from e
        await BUDGET.spend(record_llm(self.name, self.model, seconds=time.perf_counter() - t0, mode="json",
                   input_tokens=res.usage.input_tokens or 0, output_tokens=res.usage.output_tokens or 0,
                   cached_tokens=getattr(res.usage, "cache_read_input_tokens", 0) or 0))
        if res.stop_reason == "refusal":
            raise LLMRefusal("Claude 가 평가 요청을 거절함")
        text = "".join(b.text for b in res.content if b.type == "text")
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"Claude JSON 파싱 실패: {text[:200]}") from e

    async def stream_text(self, *, system: str, prompt: str) -> AsyncIterator[str]:
        self.breaker.check(self.name)
        if await BUDGET.exceeded():
            record_llm(self.name, self.model, seconds=0, status="blocked", error="daily budget")
            raise LLMError("오늘 AI 비용 상한에 도달 — 자정까지 규칙 판사로 대체")
        t0 = time.perf_counter()
        try:
            async with self.client.beta.messages.stream(
                **self._common(),
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": self.effort},
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except anthropic.APIError as e:
            err = self._wrap(e)
            record_llm(self.name, self.model, seconds=time.perf_counter() - t0, status="error", error=str(err))
            raise err from e
        await BUDGET.spend(record_llm(self.name, self.model, seconds=time.perf_counter() - t0, mode="stream",
                   input_tokens=final.usage.input_tokens or 0, output_tokens=final.usage.output_tokens or 0,
                   cached_tokens=getattr(final.usage, "cache_read_input_tokens", 0) or 0))
        if final.stop_reason == "refusal":
            raise LLMRefusal("Claude 가 응답 도중 거절함")
