"""
LLM 공급자 공통 인터페이스

게임 로직(services/judge)은 이 인터페이스만 알고, 어떤 회사의 모델인지는 모른다.
  generate_json(system, prompt, schema) → dict   : 판사 평가처럼 구조화된 결과
  stream_text(system, prompt)          → 텍스트 조각 : 상대측 반론·판결문처럼 글자 단위로 보여줄 결과

새 공급자 추가 = 이 클래스를 상속한 파일 하나 + factory.py 에 한 줄.
LLM 이 없거나 실패하면 judge 서비스가 규칙 기반(rules.py)으로 대체하므로 게임은 멈추지 않는다.
"""
import logging
import time
from abc import ABC, abstractmethod
from typing import AsyncIterator, Optional

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """LLM 호출 실패 (네트워크, 서버 오류, 형식 오류 등) — 호출한 쪽에서 규칙 기반으로 대체"""

    def __init__(self, message: str, *, retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after   # 할당량 초과 시 쉬어야 하는 시간 (초)


class LLMRefusal(LLMError):
    """모델이 안전 정책으로 응답을 거절함"""


class LLMProvider(ABC):
    name: str = "base"
    model: str = ""

    @abstractmethod
    async def generate_json(self, *, system: str, prompt: str, schema: dict) -> dict: ...

    @abstractmethod
    def stream_text(self, *, system: str, prompt: str) -> AsyncIterator[str]: ...


class CircuitBreaker:
    """
    할당량 초과(429)·결제 문제가 나면 일정 시간 LLM 호출을 아예 하지 않는다 (Receipt2Vec QuotaGuard 와 같은 역할).
    차단 중에는 즉시 LLMError → 규칙 기반 대체 → 사용자는 기다리지 않음.
    """

    def __init__(self, default_cooldown_sec: float = 60.0):
        self.default_cooldown_sec = default_cooldown_sec
        self._until = 0.0

    def check(self, provider: str) -> None:
        remain = self._until - time.time()
        if remain > 0:
            raise LLMError(f"{provider} 호출 일시 중단 중 ({remain:.0f}초 남음)")

    def trip(self, provider: str, retry_after: Optional[float]) -> None:
        wait = retry_after or self.default_cooldown_sec
        self._until = time.time() + wait
        from app.core.metrics import LLM_BREAKER_UNTIL   # 운영자 알림 'AI 호출 차단 중'
        LLM_BREAKER_UNTIL.set(self._until)
        logger.warning(f"LLM 호출 차단 provider={provider} sec={wait:.0f}")
