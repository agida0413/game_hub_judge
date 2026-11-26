"""
싱글플레이 모드 조립 — 플레이어 1명 vs AI 상대측, AI 재판장 (지금의 게임 전부)

  저장소  SingleStore (공용 StateBackend 위 — Redis 키 mg:trial …)
  판사    Judge (modes/single/judge — 평가 · 반론 · 정리 · 증인 · 판결문, LLM 실패 시 규칙 판사)
  서비스  SingleTrialService (재판 진행 · SSE)
  API     /api/trials … (router.py) — 플레이어 신원 · 랭크는 app.platform.auth (인증 서비스)
"""
from typing import Iterable, Optional

from fastapi import APIRouter

from app.modes.single import metrics
from app.modes.single.judge.judge import Judge
from app.modes.single.router import build_router
from app.modes.single.service import SingleTrialService
from app.modes.single.store import SingleStore, create_single_store
from app.platform import internal
from app.platform.auth import Auth
from app.platform.mode import GameMode, ModeContext


class SingleMode(GameMode):
    name = "single"
    title = "싱글플레이"

    def __init__(self, ctx: ModeContext, *, store: Optional[SingleStore] = None, typing_delay: Optional[float] = None):
        super().__init__(ctx)
        s = ctx.settings
        self.store = store or create_single_store(ctx.backend, s.store.trial_ttl_sec)
        self.judge = Judge(ctx.llm) if typing_delay is None else Judge(ctx.llm, typing_delay=typing_delay)
        self.auth = Auth(s.auth, ctx.backend.redis)
        self.service = SingleTrialService(self.store, ctx.catalog, self.judge, s.game, self.auth)
        metrics.init_labels(getattr(ctx.llm, "name", None), getattr(ctx.llm, "model", None))

    def router(self) -> APIRouter:
        return build_router(self.service, self.auth)

    async def health(self) -> dict:
        return {"judge": self.judge.mode, "store": self.store.name}

    def public_config(self) -> dict:
        g = self.ctx.settings.game
        return {"maxRounds": g.max_rounds, "maxQuestions": g.max_questions}

    async def shutdown(self) -> None:
        await self.auth.close()

    def on_cases_listed(self, case_ids: Iterable[str]) -> None:
        metrics.init_cases(case_ids)

    async def share_challenge(self, token: str, case_id: str, human: bool) -> Optional[dict]:
        try:
            rec = await self.service.get_challenge(token)
        except Exception:  # noqa: BLE001 — 없거나 만료 · 저장소 장애면 보통 초대 링크로
            return None
        if rec.get("caseId") != case_id:
            return None
        if human and not await internal.excluded():       # 운영자(IP · 휴대폰)가 연 도전장 링크는 세지 않는다
            metrics.CHALLENGES.labels("opened").inc()
        return rec
