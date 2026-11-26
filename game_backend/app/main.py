"""
최후의 변론 게임 서버 (FastAPI) — 공용 인프라를 만들고 게임 모드를 등록한다

  공용   설정 · 사건 카탈로그 · LLM 공급자 · 상태 저장 기반(Redis/메모리) · 방문자 · AI 비용 상한 · 공용 API
  모드   MODES 에 등록된 GameMode 마다 자기 저장소 · 판사 · 서비스 · API 를 조립 (싱글플레이 + MULTI_DEMO=true 면 실화 법정)
         멀티플레이를 붙일 때: app/modes/multi 를 만들고 MODES 에 추가 — 싱글플레이 코드는 바꾸지 않는다.

테스트는 같은 함수에 다른 구현(메모리 저장소, 가짜 LLM)을 넣어 실행한다.
"""
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.common import build_common_router, build_internal_router
from app.api.maintenance import MaintenanceState, build_maintenance_router, MaintenanceMiddleware
from app.api.ops_knock import OpsAllowList
from app.core.first_play import FIRST_PLAY
from app.core.game_stats import GAME_STATS, init_labels as init_game_stat_labels
from app.core.search_picks import SEARCH_PICKS
from app.core.growth import GROWTH, init_labels as init_growth_labels
from app.catalog.base import CaseCatalog
from app.catalog.events import CatalogSubscriber
from app.catalog.factory import create_catalog
from app.core.config import Settings, settings as default_settings
from app.core.logging_setup import RequestLoggingMiddleware, setup_logging
from app.core.ai_quota import AI_QUOTA
from app.core.metrics import BUDGET, VisitorTracker, init_labels, metrics_response
from app.llm.base import LLMProvider
from app.llm.factory import create_llm
from app.modes.multi.mode import MultiMode
from app.modes.single.mode import SingleMode
from app.modes.single.store import SingleStore
from app.platform.backend import StateBackend, create_backend
from app.platform.auth import PreviewMiddleware
from app.platform import internal as operators
from app.platform.errors import GameError
from app.platform.http import v1_alias
from app.platform.mode import GameMode, ModeContext

SERVICE = "game-backend"
setup_logging(SERVICE)
logger = logging.getLogger(__name__)

_UNSET = object()


def _infra_errors() -> tuple:
    """연결 장애로 볼 예외 (OSError = ConnectionError · TimeoutError 포함). 설치된 드라이버의 것만"""
    kinds = [OSError]
    try:
        import redis.exceptions as rexc
        kinds += [rexc.ConnectionError, rexc.TimeoutError, rexc.BusyLoadingError]
    except ImportError:
        pass
    try:
        import asyncpg
        kinds += [asyncpg.PostgresConnectionError, asyncpg.InterfaceError, asyncpg.CannotConnectNowError]
    except (ImportError, AttributeError):
        pass
    return tuple(kinds)


def create_app(
    settings: Settings = default_settings,
    *,
    backend: Optional[StateBackend] = None,
    single_store: Optional[SingleStore] = None,   # 테스트: 싱글플레이 저장소 직접 주입 (그 저장소의 backend 를 공용으로 씀)
    llm=_UNSET,                                   # None 을 넘기면 규칙 기반 판사 강제
    cases: Optional[CaseCatalog] = None,
    typing_delay: Optional[float] = None,
) -> FastAPI:
    # ------------------------------------------------------------------ 공용 인프라
    backend = backend or (single_store.backend if single_store else create_backend(settings.store.backend, settings.store.redis_url))
    cases = cases or create_catalog(settings.catalog)
    llm_provider: Optional[LLMProvider] = create_llm(settings.llm) if llm is _UNSET else llm
    ctx = ModeContext(settings=settings, catalog=cases, llm=llm_provider, backend=backend)
    visitors = VisitorTracker(backend.redis, settings.catalog.timezone)   # Redis 면 파드끼리 공유 (중복 제거)
    init_labels(getattr(llm_provider, "name", None), getattr(llm_provider, "model", None))
    BUDGET.configure(redis=backend.redis, limit_usd=settings.llm.daily_budget_usd, tz=settings.catalog.timezone,
                     guest_judge=settings.llm.guest_judge, guest_limit_usd=settings.llm.guest_daily_budget_usd)
    GROWTH.configure(redis=backend.redis, tz=settings.catalog.timezone)   # 재방문 · 링크 전환 · 재판 단계 (core/growth.py)
    init_growth_labels()
    AI_QUOTA.configure(redis=backend.redis, tz=settings.catalog.timezone)    # 하루 AI 횟수 (core/ai_quota.py — 게임 키별 한도)
    GAME_STATS.configure(redis=backend.redis, tz=settings.catalog.timezone)   # 게임별 DAU · MAU · 이탈 (core/game_stats.py)
    init_game_stat_labels()
    FIRST_PLAY.configure(redis=backend.redis, tz=settings.catalog.timezone)   # 첫 판 Slack 알림 (core/first_play.py)
    SEARCH_PICKS.configure(redis=backend.redis)   # 검색 기록 선택 비율 (core/search_picks.py)
    # 운영자 판정 (platform/internal.py) — 배운 방문자 ID(Redis) · 휴대폰 허용 IP(IP 등록 링크와 같은 목록)
    ops_allow = OpsAllowList(getattr(backend, "redis", None))
    operators.OPERATORS.configure(redis=backend.redis, ops=ops_allow)
    operators.init_labels()

    # ------------------------------------------------------------------ 게임 모드
    modes: Dict[str, GameMode] = {}
    single = SingleMode(ctx, store=single_store, typing_delay=typing_delay)
    modes[single.name] = single
    if settings.multi.demo:                      # 실화 법정(고소장 접수) 데모 — MULTI_DEMO=true 일 때만 (끄면 지금과 똑같음)
        multi = MultiMode(ctx)
        modes[multi.name] = multi

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await cases.init()
        subscriber = None
        if settings.catalog.events_url and cases.name != "memory":
            subscriber = CatalogSubscriber(settings.catalog.events_url, cases)
            subscriber.start()
        for m in modes.values():
            await m.startup()
        if await cases.ready():
            _, total = await cases.list_public(datetime.now(timezone.utc), limit=1)
        else:   # 배치 서비스의 마이그레이션 전 — /api/ready 가 503 이라 트래픽을 받지 않는다
            total = "준비 전"
            logger.warning("카탈로그 뷰를 아직 읽을 수 없음 (case-batch migrate 대기)")
        logger.info(f"서버 준비 완료 judge={llm_provider.name if llm_provider else 'rule'} store={backend.name} "
                    f"catalog={cases.name} cases={total} events={'on' if subscriber else 'off'} modes={','.join(modes)}")
        FIRST_PLAY.fp.start()
        yield
        await FIRST_PLAY.fp.stop()
        for m in modes.values():
            await m.shutdown()
        if subscriber:
            await subscriber.stop()
        await backend.close()
        await cases.close()

    # 자동 API 문서(/docs · /redoc · /openapi.json)는 개발용 — 운영은 API_DOCS=false 로 끈다 (공격 표면 축소)
    docs = os.getenv("API_DOCS", "true").lower() != "false"
    app = FastAPI(title="Final Argument API (최후의 변론 게임 서버)", version="0.2.0", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url="/redoc" if docs else None,
                  openapi_url="/openapi.json" if docs else None)
    app.state.modes = modes
    common = build_common_router(ctx, modes, visitors)
    app.include_router(common, prefix="/api")
    app.include_router(v1_alias(common), prefix="/api/v1", tags=["v1"])
    app.include_router(build_internal_router(ctx))     # /internal/growth — 관리자 페이지만 (게이트웨이 밖)
    # 점검 범위 (전체 · 게임별) — 어드민이 켜고 끈다, 화면은 /api/maintenance 를 읽는다
    maint = MaintenanceState(getattr(backend, "redis", None))
    app.state.maintenance = maint
    app.include_router(build_maintenance_router(maint, getattr(settings.auth, "internal_key", "") or ""))
    for m in modes.values():
        mode_router = m.router()
        app.include_router(mode_router, prefix="/api")
        app.include_router(v1_alias(mode_router), prefix="/api/v1", tags=["v1"])
        internal = getattr(m, "internal_router", None)    # 운영자용 내부 API (게이트웨이 밖) — 있는 모드만
        if internal:
            app.include_router(internal())

    @app.exception_handler(GameError)
    async def game_error_handler(_: Request, exc: GameError):
        return JSONResponse(status_code=exc.status, content={"detail": {"code": exc.code, "message": exc.message}})

    # Redis · DB 연결 장애 → 'Internal Server Error' 대신 503 + 안내 (화면이 그대로 보여 준다). 파드는 준비 상태를 유지한다
    async def infra_error_handler(request: Request, exc: Exception):
        logger.error(f"의존 서비스 장애 path={request.url.path} error={type(exc).__name__}: {str(exc)[:200]}")
        return JSONResponse(status_code=503, headers={"Retry-After": "15"}, content={"detail": {
            "code": "service_unavailable", "message": "서버가 잠시 불안정해요. 잠시 후 다시 시도해 주세요"}})

    for exc_type in _infra_errors():
        app.add_exception_handler(exc_type, infra_error_handler)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(x) for x in first.get("loc", [])[1:])
        return JSONResponse(status_code=422, content={"detail": {
            "code": "invalid_request", "message": f"요청 형식이 올바르지 않아요 ({field})", "errors": exc.errors()}})

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        # Prometheus 수집용 — 게이트웨이는 /api/ 만 넘기므로 외부에서는 보이지 않는다
        return metrics_response()

    @app.get("/")
    async def root():
        return {"message": "Final Argument game server is running", "modes": list(modes)}

    app.add_middleware(MaintenanceMiddleware, state=maint)    # '전체' 점검이면 /api 를 503 (순수 ASGI — 가장 안쪽)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
    app.add_middleware(PreviewMiddleware)                    # X-MG-Preview: 1 — 운영자 미리보기 요청 표시
    app.add_middleware(operators.OperatorMiddleware)         # 요청의 IP · 운영자 설정값 판정 (지표에서 운영자 빼기 — platform/internal.py)
    app.add_middleware(RequestLoggingMiddleware, service=SERVICE)
    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 4001)))
