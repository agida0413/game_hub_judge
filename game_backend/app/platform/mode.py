"""
게임 모드 인터페이스 — 새 모드는 GameMode 를 구현해 main.py 의 MODES 에 등록하기만 하면 된다

  ModeContext  모드가 받는 공용 의존성 (설정 · 사건 카탈로그 · LLM · 상태 저장 기반)
               모드는 이것만 쓰고, 다른 모드의 코드를 import 하지 않는다.
  GameMode     name · router() · startup/shutdown · health() · public_config() · on_cases_listed()

예) 멀티플레이를 붙일 때
    class MultiMode(GameMode):
        name = "multi"
        def __init__(self, ctx): self.service = MultiRoomService(MultiStore(ctx.backend), ctx.catalog, MultiJudge(ctx.llm))
        def router(self): return build_multi_router(self.service)      # /api/multi/...
    main.py: MODES = (SingleMode, MultiMode)
싱글플레이(modes/single)는 그대로 둔다.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterable, Optional

from fastapi import APIRouter

from app.catalog.base import CaseCatalog
from app.core.config import Settings
from app.llm.base import LLMProvider
from app.platform.backend import StateBackend


@dataclass
class ModeContext:
    settings: Settings
    catalog: CaseCatalog
    llm: Optional[LLMProvider]     # None 이면 규칙 기반 (모드마다 자기 판사가 대체 로직을 가진다)
    backend: StateBackend


class GameMode(ABC):
    name: str = "base"             # API · 지표 · 로그에서 모드를 구분하는 이름 ('single', 'multi' …)
    title: str = ""

    def __init__(self, ctx: ModeContext):
        self.ctx = ctx

    @abstractmethod
    def router(self) -> APIRouter:
        """이 모드의 API (main 이 /api 아래에 붙인다). 경로는 다른 모드와 겹치지 않게 (멀티: /multi/…)"""

    async def startup(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def health(self) -> dict:
        """/api/health 의 modes.<name> 에 들어갈 상태"""
        return {}

    def public_config(self) -> dict:
        """사건 목록 응답(/api/cases)에 함께 실을 이 모드의 공개 설정 (예: 라운드 수)"""
        return {}

    def on_cases_listed(self, case_ids: Iterable[str]) -> None:
        """사건 목록을 줄 때마다 — 지표 라벨 미리 만들기 등 (선택)"""
        return None

    async def share_challenge(self, token: str, case_id: str, human: bool) -> Optional[dict]:
        """공유 링크(/api/share/{caseId}?c=토큰)의 도전장 — 메신저 미리보기에 쓸 요약 {nickname, score, seconds, roleLabel …}
        없으면 None (보통 초대 링크로). human: 사람이 연 것(봇 · 미리보기 수집기 아님) — 지표용 (선택)"""
        return None
