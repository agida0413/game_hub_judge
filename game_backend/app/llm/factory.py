"""
LLM 공급자 선택 (LLM_PROVIDER=auto|anthropic|gemini|mock)

None 을 돌려주면 '규칙 기반(mock) 모드' — API 키 없이도 게임 전체가 동작한다.
SDK 는 선택된 공급자만 import 하므로, 쓰지 않는 공급자의 패키지가 없어도 된다.
"""
import logging
from typing import Optional

from app.core.config import LLMConfig
from app.llm.base import LLMProvider

logger = logging.getLogger(__name__)


def create_llm(cfg: LLMConfig) -> Optional[LLMProvider]:
    provider = cfg.resolved_provider()
    if provider == "anthropic":
        if not cfg.anthropic_api_key:
            raise ValueError("LLM_PROVIDER=anthropic 이지만 ANTHROPIC_API_KEY 가 비어 있습니다")
        from app.llm.anthropic_provider import AnthropicProvider
        llm = AnthropicProvider(api_key=cfg.anthropic_api_key, model=cfg.anthropic_model,
                                effort=cfg.anthropic_effort, timeout_sec=cfg.timeout_sec)
    elif provider == "gemini":
        if not cfg.gemini_api_key:
            raise ValueError("LLM_PROVIDER=gemini 이지만 GEMINI_API_KEY 가 비어 있습니다")
        from app.llm.gemini_provider import GeminiProvider
        llm = GeminiProvider(api_key=cfg.gemini_api_key, model=cfg.gemini_model, timeout_sec=cfg.timeout_sec,
                             thinking=cfg.gemini_thinking)
    else:
        logger.info("LLM 공급자 없음 → 규칙 기반(mock) 판사로 동작")
        return None
    logger.info(f"LLM 공급자 선택 provider={llm.name} model={llm.model}")
    return llm
