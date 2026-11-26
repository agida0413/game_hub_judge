"""
공통 로깅 설정 (Receipt2Vec 과 같은 형식 → 이후 Loki·Grafana 를 붙여도 그대로 검색 가능)

형식 (Grafana/Loki 에서 검색하기 쉽게 한 줄 = 한 사건, 값은 key=value)
  2026-11-13 16:20:01.123 | INFO    | rid=a1b2c3d4 | app.modes.single.service | 변론 접수 trial=t_ab12 round=1

- rid(요청 ID): gateway(nginx) → game_backend 까지 같은 값이 이어짐 (X-Request-ID 헤더)
  → Grafana 에서 rid 하나로 요청 전체 흐름을 볼 수 있음
- 요청마다 '요청 시작' / '요청 완료 status ms' 한 줄씩 (헬스체크는 DEBUG)
- 4xx 는 WARNING, 5xx 와 처리되지 않은 예외는 ERROR + 스택트레이스
- 시끄러운 라이브러리 로그(httpx, anthropic, redis …)는 WARNING 이상만
"""
import contextvars
import logging
import logging.config
import os
import time
import uuid
from typing import Optional

from starlette.datastructures import MutableHeaders
from starlette.requests import Request

from app.platform import internal

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

QUIET_LOGGERS = (
    "httpx", "httpcore", "urllib3", "google_genai", "google_genai.models", "google.auth",
    "anthropic", "redis", "multipart",
)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.rid = request_id_var.get()
        return True


def setup_logging(service: str) -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"rid": {"()": RequestIdFilter}},
        "formatters": {
            "std": {
                "format": "%(asctime)s.%(msecs)03d | %(levelname)-7s | rid=%(rid)s | %(name)s | %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            },
        },
        "handlers": {
            "stdout": {"class": "logging.StreamHandler", "stream": "ext://sys.stdout",
                       "formatter": "std", "filters": ["rid"]},
        },
        "root": {"level": level, "handlers": ["stdout"]},
        "loggers": {
            # uvicorn 로그도 같은 형식으로 (접속 로그는 아래 미들웨어가 더 자세히 남기므로 끔)
            "uvicorn": {"level": "INFO", "handlers": [], "propagate": True},
            "uvicorn.error": {"level": "INFO", "handlers": [], "propagate": True},
            "uvicorn.access": {"level": "WARNING", "handlers": [], "propagate": False},
            **{name: {"level": "WARNING"} for name in QUIET_LOGGERS},
        },
    })
    logging.getLogger("app").info(f"로깅 설정 완료 service={service} level={level}")


_QUIET_PATHS = ("/", "/api/health", "/api/health/", "/api/ready", "/favicon.ico", "/metrics")
# 스레드가 영상을 가져가는 공개 주소 — 방문 통계(요청 지표 · 요청 로그)에 넣지 않는다 (app/promo/api.py)
_UNCOUNTED_PREFIXES = ("/api/promo/media/",)


class RequestLoggingMiddleware:
    """요청마다 rid 부여 + 시작/완료 로그 (메서드, 경로, 쿼리, 사용자, 상태, 소요시간)
    순수 ASGI — 응답 스트림을 감싸지 않고 send 만 한 겹 씌운다 (BaseHTTPMiddleware 의 요청마다 태스크 · 큐 비용이 없다).
    로그 줄 내용 · 수준 · X-Request-ID · 지표는 예전과 같다"""

    def __init__(self, app, service: str):
        self.app = app
        self.service = service
        self.log = logging.getLogger(f"app.http.{service}")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        rid = (request.headers.get("x-request-id") or uuid.uuid4().hex[:16])[:32]
        token = request_id_var.set(rid)
        started = time.perf_counter()
        path = request.url.path
        quiet = path in _QUIET_PATHS or path.startswith(_UNCOUNTED_PREFIXES)
        # 문지기 확인(/internal/ops/allowed)은 Grafana 화면 요청마다 불린다 — 거절(403)까지 DEBUG (게이트웨이 접속 로그에 원래 요청이 남는다)
        silent = path == "/internal/ops/allowed"
        user = request.query_params.get("playerId")
        visitor = (request.headers.get("x-visitor-id") or "")[:64]
        client = request.client.host if request.client else "-"
        # 운영자 고정 IP · 부하 시험(대역 · User-Agent) — 요청 로그 끝 internal=1 · 요청 지표 internal 라벨 (platform/internal.py, 입출력 없음)
        op = internal.request_static(request)
        tag = " internal=1" if op else ""
        # 운영자 IP 등록 경로는 쿼리를 남기지 않는다 (토큰은 # 뒤라 오지 않지만, 누가 ?k= 로 잘못 붙여도 로그에 남지 않게)
        query = "" if path.startswith("/api/ops/") else request.url.query
        if not quiet and not silent:
            self.log.info(f"요청 시작 method={request.method} path={path}"
                          + (f" query={query[:200]}" if query else "")
                          + (f" user={user}" if user else "") + (f" visitor={visitor}" if visitor else "") + f" client={client}"
                          + f" size={request.headers.get('content-length', '0')}" + tag)
        started_response = False

        async def send_wrapper(message):
            nonlocal started_response
            if message["type"] == "http.response.start" and not started_response:
                started_response = True
                ms = int((time.perf_counter() - started) * 1000)
                status = message["status"]
                _observe(request, status, time.perf_counter() - started, op)
                # SSE 같은 스트리밍 응답은 '응답 시작' 시점까지의 시간 (본문 완료는 각 서비스가 별도로 기록)
                msg = f"요청 완료 method={request.method} path={path} status={status} ms={ms}{tag}"
                if (quiet and status < 400) or (silent and status < 500):
                    self.log.debug(msg)
                elif status >= 500:
                    self.log.error(msg)
                elif status >= 400:
                    self.log.warning(msg)
                else:
                    self.log.info(msg)
                MutableHeaders(scope=message)["X-Request-ID"] = rid
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception:
                if not started_response:     # 응답이 시작된 뒤의 예외는 예전에도 여기서 기록하지 않았다
                    ms = int((time.perf_counter() - started) * 1000)
                    self.log.exception(f"요청 실패 method={request.method} path={path} status=500 ms={ms} (처리되지 않은 예외){tag}")
                    _observe(request, 500, time.perf_counter() - started, op)
                raise
        finally:
            request_id_var.reset(token)


def _observe(request: Request, status: int, seconds: float, op: Optional[str] = None) -> None:
    """API 지표 — 경로는 '/api/cases/{case_id}' 같은 틀로 (사건 · 재판 ID 마다 따로 세지 않게)"""
    from app.core.metrics import HTTP_REQUESTS, HTTP_SECONDS
    route = request.scope.get("route")
    path = getattr(route, "path", None) or "unmatched"
    if path.startswith("/") and request.url.path.startswith("/api/") and not path.startswith("/api/"):
        path = "/api" + path   # 라우터(prefix=/api)의 경로 틀에는 prefix 가 빠져 있다
    if path == "/metrics" or request.url.path.startswith(_UNCOUNTED_PREFIXES):
        return
    flag = "1" if op else "0"
    HTTP_REQUESTS.labels(request.method, path, str(status), flag).inc()
    HTTP_SECONDS.labels(request.method, path, flag).observe(seconds)


def current_request_id() -> Optional[str]:
    rid = request_id_var.get()
    return None if rid == "-" else rid


def short(text: Optional[str], n: int = 120) -> str:
    """로그용 문자열 (줄바꿈 제거, 길이 제한, 따옴표)"""
    t = (text or "").replace("\n", " ").replace('"', "'")
    return f'"{t[:n]}{"…" if len(t) > n else ""}"'
