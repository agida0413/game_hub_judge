"""
실화 법정(고소장 접수) 모드 조립 — MULTI_DEMO=true 일 때만 main.py 가 등록한다 (끄면 지금과 똑같음)

  저장소  MultiStore (공용 StateBackend 위 — Redis 키 mg:multi:…)
  재판장  MultiJudge — 심사 · 라운드 정리는 싼 모델, 판결은 MULTI_VERDICT_MODEL (기본 같은 싼 모델)
  서비스  MultiService (비동기 차례 · 기한 · 동의 · 공개 동의 · 신고 · 삭제)
  API     /api/multi/… (router.py)
"""
import asyncio
import dataclasses
import logging
import os
from typing import Optional

from fastapi import APIRouter

from app.llm.base import LLMProvider
from app.llm.factory import create_llm
from app.modes.multi import metrics
from app.modes.multi.judge import MultiJudge
from app.modes.multi.live import LiveCourt
from app.modes.multi.push import WebPush
from app.modes.multi.tuning import steady
from app.modes.multi.router import build_internal_router, build_router
from app.modes.multi.service import MultiService
from app.modes.multi.store import MultiStore, create_multi_store
from app.platform.auth import DELETED, Auth
from app.platform.mode import GameMode, ModeContext

logger = logging.getLogger(__name__)

PURGE_QUEUE = "mg:multi:purge"     # auth-service 회원 탈퇴 → 사용자 ID (auth_service/app/main.py 와 같은 이름)
CHEAP = {"gemini": "gemini-3.5-flash-lite", "anthropic": "claude-haiku-5-5"}
_UNSET = object()


def cheap_llm(ctx: ModeContext, model: str) -> Optional[LLMProvider]:
    """공용 LLM 과 같은 공급자 · 키로, 모델만 싼 것으로 (공급자가 없으면 None = 규칙 판사)"""
    llm = ctx.llm
    if llm is None or llm.name not in CHEAP:
        return llm                         # 시험용 가짜 공급자 · 규칙 판사는 그대로
    model = model or CHEAP[llm.name]
    if model == llm.model:
        return llm
    field = "gemini_model" if llm.name == "gemini" else "anthropic_model"
    try:
        return create_llm(dataclasses.replace(ctx.settings.llm, provider=llm.name, **{field: model}))
    except Exception as e:  # noqa: BLE001 — 만들 수 없으면 공용 LLM 그대로
        logger.warning(f"실화 법정 싼 모델 준비 실패 model={model}: {e}")
        return llm


class MultiMode(GameMode):
    name = "multi"
    title = "실화 법정"

    def __init__(self, ctx: ModeContext, *, store: Optional[MultiStore] = None, screen_llm=_UNSET,
                 verdict_llm=_UNSET, clock=None):
        super().__init__(ctx)
        cfg = ctx.settings.multi
        screen = cheap_llm(ctx, cfg.screen_model) if screen_llm is _UNSET else screen_llm
        verdict = (cheap_llm(ctx, cfg.verdict_model) if cfg.verdict_model else screen) if verdict_llm is _UNSET else verdict_llm
        self.store = store or create_multi_store(ctx.backend)
        verdict = steady(verdict, cfg.verdict_temperature if cfg.verdict_temperature >= 0 else None)
        self.judge = MultiJudge(screen, verdict, swap=cfg.verdict_swap)
        self.auth = Auth(ctx.settings.auth, ctx.backend.redis)
        self.service = MultiService(self.store, self.judge, cfg, **({"clock": clock} if clock else {}))
        self.live = LiveCourt(self.service)
        self.service.push = WebPush(os.getenv("MULTI_VAPID_PUBLIC", ""), os.getenv("MULTI_VAPID_PRIVATE", ""),
                                    os.getenv("MULTI_VAPID_SUB", ""), ctx.backend.redis)
        metrics.init_labels(getattr(screen, "name", None), getattr(screen, "model", None))
        logger.info(f"실화 법정(데모) 준비 screen={getattr(screen, 'model', 'rule')} verdict={getattr(verdict, 'model', 'rule')}")

    def router(self) -> APIRouter:
        return build_router(self.service, self.auth, self.live)

    def internal_router(self) -> APIRouter:
        """운영자 API (/internal/multi/… — 게이트웨이는 /api/ 만 넘기므로 밖에서 안 보임 + MULTI_ADMIN_KEY)"""
        return build_internal_router(self.service, os.getenv("MULTI_ADMIN_KEY", ""))

    async def health(self) -> dict:
        return {"available": True, "demo": True, "gated": bool(self.ctx.settings.multi.allowed_users),
                "judge": self.judge.mode, "store": self.store.name}

    def public_config(self) -> dict:
        return {"demo": True, "rounds": self.ctx.settings.multi.rounds}

    async def startup(self) -> None:
        redis = self.ctx.backend.redis
        if redis is None:
            return

        async def gone(uid: str) -> bool:
            try:
                return bool(await redis.exists(f"{DELETED}{uid}"))
            except Exception:  # noqa: BLE001 — Redis 장애로 사건 조회를 막지 않는다
                return False

        self.service.is_deleted = gone
        self._purger = asyncio.create_task(self._purge_loop(redis))

    async def _purge_loop(self, redis) -> None:
        """회원 탈퇴 대기열 — auth-service 가 탈퇴 때 mg:multi:purge 에 사용자 ID 를 넣는다 (파드 여럿이어도 LPOP 이라 한 번씩)"""
        while True:
            try:
                uid = await redis.lpop(PURGE_QUEUE)
                if uid:
                    await self.service.purge_user(uid)
                    continue
                await self.store.sweep()            # 만료된 사건 · 초대 · 결과 카드 (TTL 대신 — store.RedisMultiStore 참고)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                logger.warning(f"실화 법정 탈퇴 정리 실패: {type(e).__name__}: {e}")
            await asyncio.sleep(30)

    async def shutdown(self) -> None:
        task = getattr(self, "_purger", None)
        if task:
            task.cancel()
        await self.auth.close()
