"""
새 게임 글 생성용 LLM — 짧은 JSON 한 덩어리를 받는다 (사례 하나 · 대사 몇 줄)

  ClaudeTextLLM  운영 (GAME_LLM=claude) — Claude Haiku, 생각 깊이 low, 한 번 호출의 최대 비용을 미리 계산할 수 있게 max_tokens 고정
  FakeTextLLM    시험 · 로컬 (GAME_LLM=fake) — 네트워크 없이 정해 둔 답. 비용 장부에는 정해 둔 토큰 수로 적는다
  없음           GAME_LLM=none (기본) — 글이 필요한 생성기는 '건너뜀(no_llm)' 으로 끝난다

비용: 호출마다 비용 장부(batch_app.costs.LEDGER)에 적는다 → 게임별 상한(Budget)이 같은 장부를 본다.
"""
import json
import logging
import re
import time
from abc import ABC, abstractmethod
from typing import Callable, List, Optional

from batch_app.costs import LEDGER, text_price

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """호출 실패 · 거절 · 형식 오류 — 그 건은 실패, 다음 시도로"""


class _Usage:
    """비용 장부가 읽는 이름으로 (Gemini 사용량과 같은 모양)"""
    def __init__(self, inp: int, out: int):
        self.prompt_token_count, self.candidates_token_count, self.thoughts_token_count = inp, out, 0


class TextLLM(ABC):
    name = "base"
    model = ""

    def worst_usd(self, system: str, prompt: str, max_tokens: int) -> float:
        """이번 호출이 최대로 쓸 돈 — 입력은 글자 수만큼 토큰(한국어 기준 넉넉히), 출력은 max_tokens 전부(생각 포함)"""
        pin, pout = text_price(self.model)
        return ((len(system) + len(prompt) + 50) * pin + max_tokens * pout) / 1_000_000

    @abstractmethod
    async def complete(self, system: str, prompt: str, *, max_tokens: int = 3000, kind: str = "game") -> str:
        ...


class ClaudeTextLLM(TextLLM):
    name = "claude"

    def __init__(self, *, api_key: str, model: str = "claude-haiku-5-5", timeout_sec: float = 90):
        import anthropic
        self.anthropic = anthropic
        self.model = model
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout_sec, max_retries=2)

    async def complete(self, system: str, prompt: str, *, max_tokens: int = 3000, kind: str = "game") -> str:
        a = self.anthropic
        t0 = time.perf_counter()
        try:
            msg = await self.client.messages.create(
                model=self.model, max_tokens=max_tokens,
                output_config={"effort": "low"},       # 짧은 JSON — 깊게 생각할 일이 아니다 (비용 · 시간)
                system=system,
                messages=[{"role": "user", "content": prompt + "\n\nJSON 객체 하나만 출력하세요 (설명 · 코드 블록 없이)."}],
            )
        except a.RateLimitError as e:
            raise LLMError(f"요청 한도 (429): {str(e)[:200]}") from e
        except a.AuthenticationError as e:
            raise LLMError("인증 실패 — ANTHROPIC_API_KEY 확인") from e
        except a.BadRequestError as e:
            raise LLMError(f"요청 오류 (400): {str(e)[:200]}") from e
        except a.APIStatusError as e:
            raise LLMError(f"API 오류 {e.status_code}: {str(e)[:200]}") from e
        except a.APIConnectionError as e:
            raise LLMError(f"연결 실패: {str(e)[:200]}") from e
        ms = int((time.perf_counter() - t0) * 1000)
        LEDGER.text(self.model, kind, _Usage(msg.usage.input_tokens, msg.usage.output_tokens), ms)
        if msg.stop_reason == "refusal":
            raise LLMError("모델이 답을 거절함")
        if msg.stop_reason == "max_tokens":
            logger.warning(f"글 생성이 max_tokens 에서 잘림 kind={kind} — JSON 이 깨졌으면 다시 시도")
        return "".join(b.text for b in msg.content if b.type == "text")


class FakeTextLLM(TextLLM):
    """
    가짜 LLM — responder(system, prompt, kind, n) 가 답을 만든다 (n = 몇 번째 호출, 1부터)
    responses 를 주면 그것부터 차례로 쓴다 (깨진 답 → 다시 시도 시험). usage: 장부에 적을 (입력, 출력) 토큰
    """
    name = "fake"

    def __init__(self, responder: Optional[Callable[[str, str, str, int], str]] = None,
                 responses: Optional[List[str]] = None, *, model: str = "claude-haiku-5-5",
                 usage: tuple = (1200, 600)):
        if responder is None:
            from batch_app.games.fakes import default_responder
            responder = default_responder
        self.responder, self.responses = responder, list(responses or [])
        self.model, self.usage = model, usage
        self.calls: List[dict] = []

    async def complete(self, system: str, prompt: str, *, max_tokens: int = 3000, kind: str = "game") -> str:
        self.calls.append({"kind": kind, "system": system, "prompt": prompt, "maxTokens": max_tokens})
        LEDGER.text(self.model, kind, _Usage(*self.usage), 0)
        if self.responses:
            return self.responses.pop(0)
        return self.responder(system, prompt, kind, len(self.calls))


def create_text_llm(config, settings) -> Optional[TextLLM]:
    """GAME_LLM: none | fake | claude"""
    if config.llm == "fake":
        return FakeTextLLM(model=config.llm_model)
    if config.llm == "claude":
        if not settings.anthropic_api_key:
            raise ValueError("GAME_LLM=claude 는 ANTHROPIC_API_KEY 가 필요합니다 (Secret makgan-gen)")
        return ClaudeTextLLM(api_key=settings.anthropic_api_key, model=config.llm_model)
    if config.llm in ("none", ""):
        return None
    raise ValueError(f"GAME_LLM 은 none · fake · claude 중 하나: {config.llm!r}")


_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def parse_json_object(text: str) -> Optional[dict]:
    """답에서 JSON 객체 하나 — 코드 블록 · 앞뒤 설명이 붙어도 첫 '{' 부터 마지막 '}' 까지"""
    if not text:
        return None
    t = _FENCE.sub("", text.strip())
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(t[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
