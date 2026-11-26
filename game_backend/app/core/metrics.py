"""
운영 지표 (Prometheus) — GET /metrics (게이트웨이로는 공개하지 않음. 클러스터 안의 Prometheus 만 파드에 직접 접근)

  mg_http_requests_total{method,route,status,internal} · mg_http_request_seconds{method,route,internal}   API 호출 수 · 응답 시간
      (경로는 /api/cases/{case_id} 같은 틀 · internal=1: 운영자 고정 IP · 부하 시험 — platform/internal.py, 대시보드는 internal!="1")
  mg_llm_calls_total{provider,model,kind,status}                           LLM 호출 (status: ok · error · blocked)
  mg_llm_tokens_total{model,kind,type}                                     토큰 (type: input · output · thinking · cached)
  mg_llm_cost_usd_total{model,kind}                                        추정 비용 (USD, 아래 단가표)
  mg_llm_seconds{model,kind}                                               LLM 응답 시간
  mg_llm_fallback_total{kind}                                              LLM 실패 → 규칙 기반 대체
  mg_visits_total{screen,device}                                           화면 조회 (페이지뷰)
  mg_visitors_daily_total{device} · mg_visitors_new_total{device}         오늘 처음 온 방문자 · 처음 온 방문자 (Redis 로 파드 간 중복 제거)
모드별 게임 지표(재판 시작 · 판결 · 변론 …)는 각 모드에 — 싱글플레이: app/modes/single/metrics.py

kind(어떤 용도의 LLM 호출인지)는 판사 코드가 llm_kind(...) 로 정하고, 공급자가 호출을 기록할 때 읽는다.
단가는 공개 가격 기준 추정치 — 실제 청구액은 Google AI Studio / Anthropic 콘솔이 기준. LLM_PRICE_<모델>=입력,출력 (100만 토큰당 USD) 로 덮어쓸 수 있다.
"""
import contextvars
import logging
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest

logger = logging.getLogger(__name__)

# 워커 프로세스가 여럿이면(UVICORN_WORKERS>1) 프로세스마다 값이 따로 쌓인다 → PROMETHEUS_MULTIPROC_DIR 를 주면 파일로 모아 합산
#   운영(k8s)은 파드당 워커 1개라 쓰지 않음 · 로컬 compose 는 워커 2개라 사용
_MULTIPROC = os.getenv("PROMETHEUS_MULTIPROC_DIR")
if _MULTIPROC:
    os.makedirs(_MULTIPROC, exist_ok=True)

HTTP_REQUESTS = Counter("mg_http_requests_total", "API 요청 수", ["method", "route", "status", "internal"])
HTTP_SECONDS = Histogram("mg_http_request_seconds", "API 응답 시간 (SSE 는 응답 시작까지)", ["method", "route", "internal"],
                         buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))
LLM_CALLS = Counter("mg_llm_calls_total", "LLM 호출 수", ["provider", "model", "kind", "status"])
LLM_TOKENS = Counter("mg_llm_tokens_total", "LLM 토큰 수", ["model", "kind", "type"])
LLM_COST = Counter("mg_llm_cost_usd_total", "LLM 추정 비용 (USD)", ["model", "kind"])
LLM_SECONDS = Histogram("mg_llm_seconds", "LLM 응답 시간", ["model", "kind"], buckets=(0.5, 1, 2, 4, 8, 15, 30, 60))
LLM_FALLBACK = Counter("mg_llm_fallback_total", "LLM 실패 → 규칙 기반 대체", ["kind"])
# 규칙 판사로 넘어간 '이유' — 운영자 알림용 (사용자 화면에는 나오지 않음). 파드마다 값, 알림은 max 로 본다
LLM_ENABLED = Gauge("mg_llm_enabled", "AI 판사 공급자가 설정돼 있는가 (0 = 키 없음 → 모든 판정이 규칙 판사)",
                    multiprocess_mode="min")
LLM_BUDGET_EXCEEDED = Gauge("mg_llm_budget_exceeded", "하루 AI 비용 상한 도달 (1 = 자정까지 규칙 판사)",
                            multiprocess_mode="max")
LLM_GUEST_BUDGET_EXCEEDED = Gauge("mg_llm_guest_budget_exceeded", "손님 재판 하루 AI 비용 상한 도달 (1 = 자정까지 손님은 규칙 판사)",
                                  multiprocess_mode="max")
LLM_BREAKER_UNTIL = Gauge("mg_llm_breaker_until_seconds",
                          "할당량 · 결제 오류로 LLM 호출을 멈춘 끝 시각 (unix 초 — 지금보다 뒤면 차단 중)",
                          multiprocess_mode="max")
VISITS = Counter("mg_visits_total", "화면 조회 (페이지뷰)", ["screen", "device"])
VISITORS_DAILY = Counter("mg_visitors_daily_total", "그날 처음 온 방문자 (일별 순방문자 = 하루 증가량)", ["device"])
VISITORS_NEW = Counter("mg_visitors_new_total", "처음 온 방문자 (신규)", ["device"])

# ------------------------------------------------------------------ 라벨 미리 만들기
# Prometheus 의 increase() 는 '처음 생긴 시계열의 첫 증가'를 세지 못한다 (이전 값이 없으므로).
# 방문이 적은 서비스에서는 첫 1건이 큰 비중이라, 알 수 있는 라벨 조합은 시작할 때 0 으로 만들어 둔다.
SCREENS = ("title", "archive", "case", "trial", "records", "other")
DEVICES = ("mobile", "desktop", "bot")


def init_labels(provider: Optional[str], model: Optional[str]) -> None:
    """공용 라벨 (화면 · 기기). LLM 용도(kind) 라벨은 각 모드가 자기 판사의 용도로 init_llm_labels 를 부른다"""
    LLM_ENABLED.set(1 if provider else 0)
    LLM_BUDGET_EXCEEDED.set(0)
    LLM_GUEST_BUDGET_EXCEEDED.set(0)
    LLM_BREAKER_UNTIL.set(0)
    for screen in SCREENS:
        for device in DEVICES:
            VISITS.labels(screen, device)
    for device in DEVICES:
        VISITORS_DAILY.labels(device)
        VISITORS_NEW.labels(device)
    init_llm_labels(provider, model, ("other",))


def init_llm_labels(provider: Optional[str], model: Optional[str], kinds) -> None:
    for kind in kinds:
        LLM_FALLBACK.labels(kind)
        if provider and model:
            for status in ("ok", "error", "blocked"):
                LLM_CALLS.labels(provider, model, kind, status)
            for typ in ("input", "output", "thinking", "cached"):
                LLM_TOKENS.labels(model, kind, typ)
            LLM_COST.labels(model, kind)


# ------------------------------------------------------------------ LLM 단가 (100만 토큰당 USD: 입력, 출력) — 생각 토큰은 출력 단가
PRICES = {
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.5-flash": (0.30, 2.50),
    # Claude 5.5 공개 가격 (2026-11-24 확인 · 사용자 결정으로 바로잡음 — 전에는 Haiku 10배 · Sonnet 1.5배로 잡혀 하루 상한이 일찍 걸렸다)
    #   Haiku 는 프롬프트 10만 토큰 이하 기준 (그 위는 $0.50 / $2.50 — 이 게임 프롬프트는 훨씬 짧다)
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
}
CACHED_INPUT_RATE = 0.25   # 캐시된 입력 토큰은 입력 단가의 1/4 로 계산


def price_of(model: str) -> tuple:
    env = os.getenv("LLM_PRICE_" + re.sub(r"[^A-Z0-9]", "_", model.upper()))
    if env:
        try:
            a, b = (float(x) for x in env.split(","))
            return a, b
        except ValueError:
            logger.warning(f"LLM 단가 설정 형식 오류 model={model} value={env} (입력,출력)")
    if model in PRICES:
        return PRICES[model]
    for name, p in PRICES.items():   # 미리보기 · 날짜 붙은 이름 (gemini-3.8-flash-preview 등)
        if model.startswith(name):
            return p
    return (0.0, 0.0)


def cost_usd(model: str, input_tokens: int, output_tokens: int, thinking_tokens: int = 0, cached_tokens: int = 0) -> float:
    pin, pout = price_of(model)
    fresh = max(0, input_tokens - cached_tokens)
    return (fresh * pin + cached_tokens * pin * CACHED_INPUT_RATE + (output_tokens + thinking_tokens) * pout) / 1_000_000


# ------------------------------------------------------------------ LLM 호출 기록
_kind: contextvars.ContextVar[str] = contextvars.ContextVar("llm_kind", default="other")


def set_llm_kind(kind: str) -> None:
    """이후 이 요청(작업)에서 일어나는 LLM 호출의 용도 — evaluate · rebuttal · ruling · witness · verdict …"""
    _kind.set(kind)


@contextmanager
def llm_kind(kind: str):
    token = _kind.set(kind)
    try:
        yield
    finally:
        _kind.reset(token)


def record_llm(provider: str, model: str, *, seconds: float, status: str = "ok", input_tokens: int = 0,
               output_tokens: int = 0, thinking_tokens: int = 0, cached_tokens: int = 0, mode: str = "json",
               error: Optional[str] = None) -> float:
    """LLM 호출 한 번을 지표 + 로그 한 줄로 남긴다 → 추정 비용(USD)"""
    kind = _kind.get()
    LLM_CALLS.labels(provider, model, kind, status).inc()
    usd = 0.0
    if status == "ok":
        LLM_SECONDS.labels(model, kind).observe(seconds)
    if input_tokens or output_tokens or thinking_tokens:
        for typ, n in (("input", input_tokens), ("output", output_tokens), ("thinking", thinking_tokens), ("cached", cached_tokens)):
            if n:
                LLM_TOKENS.labels(model, kind, typ).inc(n)
        usd = cost_usd(model, input_tokens, output_tokens, thinking_tokens, cached_tokens)
        LLM_COST.labels(model, kind).inc(usd)
    msg = (f"LLM 호출 provider={provider} model={model} kind={kind} mode={mode} status={status} ms={int(seconds * 1000)} "
           f"in={input_tokens} out={output_tokens} think={thinking_tokens} cached={cached_tokens} usd={usd:.6f}")
    if status == "ok":
        logger.info(msg)
    else:
        logger.warning(msg + (f" error={error[:200]}" if error else ""))
    return usd


def record_fallback(kind: str) -> None:
    LLM_FALLBACK.labels(kind).inc()


# ------------------------------------------------------------------ 하루 AI 비용 상한
# 지금 처리 중인 요청이 손님(손님 토큰) 재판인가 — Auth.identify 가 정한다. asyncio 작업 · SSE 응답에도 그대로 이어진다
GUEST_LLM: contextvars.ContextVar[bool] = contextvars.ContextVar("llm_guest", default=False)
# 이 요청의 재판이 규칙 재판장(AI 없음)인가 — 하루 AI 횟수(core/ai_quota.py)를 넘겨 시작한 재판. 켜져 있으면 공급자가 호출 전에 멈추고 판사는 규칙으로
RULE_ONLY: contextvars.ContextVar[bool] = contextvars.ContextVar("llm_rule_only", default=False)


class BudgetGuard:
    """
    하루 AI 비용 상한 — 여러 IP 로 나눠 호출해 IP 당 제한을 피하는 비용 폭탄 방어 (보안: 서비스 거부 · 과금 공격)
      Redis 키 mg:llm:usd:<YYYY-MM-DD> (모든 파드 합계, 2일 뒤 만료) · Redis 가 없으면 프로세스 안에서만
      상한을 넘으면 공급자가 호출 전에 LLMError → 판사는 규칙 기반으로 대체 (게임은 계속), 자정에 자동 해제
    손님 재판(GUEST_LLM): guest_judge=rule 이면 언제나 '넘음'(규칙 판사), llm 이면 손님 몫 상한(mg:llm:guest:usd:<날짜>)도 본다.
      손님 비용은 전체 합계에도 들어간다. 계정 사용자의 요청은 손님 상한과 무관
    """

    REFRESH_SEC = 20

    def __init__(self):
        self.redis, self.limit, self.tz = None, 0.0, ZoneInfo("Asia/Seoul")
        self._day, self._spent, self._checked = None, 0.0, 0.0
        self._warned = None
        self.guest_judge, self.guest_limit = "llm", 0.0
        self._guest_spent, self._guest_checked, self._guest_warned = 0.0, 0.0, None

    def configure(self, *, redis=None, limit_usd: float = 0.0, tz: str = "Asia/Seoul",
                  guest_judge: str = "llm", guest_limit_usd: float = 0.0) -> None:
        self.redis, self.limit, self.tz = redis, max(0.0, float(limit_usd or 0)), ZoneInfo(tz)
        self._day, self._spent, self._checked = None, 0.0, 0.0
        self.guest_judge, self.guest_limit = guest_judge, max(0.0, float(guest_limit_usd or 0))
        self._guest_spent, self._guest_checked = 0.0, 0.0

    def _today(self) -> str:
        day = datetime.now(self.tz).date().isoformat()
        if day != self._day:
            self._day, self._spent, self._checked = day, 0.0, 0.0
            self._guest_spent, self._guest_checked = 0.0, 0.0
        return day

    async def guest_exceeded(self) -> bool:
        """손님 재판이 AI 판사를 쓸 수 없는가 — guest_judge=rule 이거나 손님 몫 하루 상한에 닿음"""
        if self.guest_judge == "rule":
            return True
        if not self.guest_limit:
            return False
        day = self._today()
        if self.redis is not None and time.time() - self._guest_checked > self.REFRESH_SEC:
            try:
                self._guest_spent = float(await self.redis.get(f"mg:llm:guest:usd:{day}") or 0)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"손님 AI 비용 상한 확인 실패 error={type(e).__name__}")
            self._guest_checked = time.time()
        over = self._guest_spent >= self.guest_limit
        if over and self._guest_warned != day:
            self._guest_warned = day
            logger.warning(f"손님 재판 하루 AI 비용 상한 도달 — 자정까지 손님은 규칙 판사 spent={self._guest_spent:.4f} limit={self.guest_limit}")
        LLM_GUEST_BUDGET_EXCEEDED.set(1 if over else 0)
        return over

    async def exceeded(self) -> bool:
        if RULE_ONLY.get():
            return True
        if GUEST_LLM.get() and await self.guest_exceeded():
            return True
        if not self.limit:
            return False
        day = self._today()
        if self.redis is not None and time.time() - self._checked > self.REFRESH_SEC:
            try:
                raw = await self.redis.get(f"mg:llm:usd:{day}")
                self._spent = float(raw or 0)
            except Exception as e:  # noqa: BLE001 — Redis 장애로 게임을 막지 않는다 (마지막 값 사용)
                logger.warning(f"AI 비용 상한 확인 실패 error={type(e).__name__}")
            self._checked = time.time()
        if self._spent >= self.limit and self._warned != day:
            self._warned = day
            logger.error(f"하루 AI 비용 상한 도달 — 자정까지 규칙 판사로 대체 spent={self._spent:.4f} limit={self.limit}")
        over = self._spent >= self.limit
        LLM_BUDGET_EXCEEDED.set(1 if over else 0)
        return over

    def over_cached(self, guest: bool = False) -> bool:
        """마지막으로 확인한 값으로 — 지금 하루 상한에 닿아 있나 (화면 표시용 · Redis 를 다시 읽지 않는다)"""
        if self._day != datetime.now(self.tz).date().isoformat():
            return False
        if guest and (self.guest_judge == "rule" or (self.guest_limit and self._guest_spent >= self.guest_limit)):
            return True
        return bool(self.limit) and self._spent >= self.limit

    async def spend(self, usd: float) -> None:
        if not usd:
            return
        day = self._today()
        self._spent += usd
        if self.redis is not None:
            try:
                key = f"mg:llm:usd:{day}"
                async with self.redis.pipeline(transaction=False) as p:
                    p.incrbyfloat(key, usd)
                    p.expire(key, 2 * 86400)
                    total, _ = await p.execute()
                self._spent, self._checked = float(total), time.time()
            except Exception as e:  # noqa: BLE001
                logger.warning(f"AI 비용 누적 실패 error={type(e).__name__}")
        if GUEST_LLM.get():
            self._guest_spent += usd
            if self.redis is not None:
                try:
                    key = f"mg:llm:guest:usd:{day}"
                    async with self.redis.pipeline(transaction=False) as p:
                        p.incrbyfloat(key, usd)
                        p.expire(key, 2 * 86400)
                        total, _ = await p.execute()
                    self._guest_spent, self._guest_checked = float(total), time.time()
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"손님 AI 비용 누적 실패 error={type(e).__name__}")


    async def snapshot(self) -> dict:
        """운영자 현황판 — 오늘 AI 비용(모든 파드 합계)과 상한. 읽기만 한다"""
        day = self._today()
        spent, guest = self._spent, self._guest_spent
        if self.redis is not None:
            try:
                spent = float(await self.redis.get(f"mg:llm:usd:{day}") or 0)
                guest = float(await self.redis.get(f"mg:llm:guest:usd:{day}") or 0)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"AI 비용 읽기 실패 error={type(e).__name__}")
        return {"day": day, "spentUsd": round(spent, 4), "limitUsd": self.limit, "guestSpentUsd": round(guest, 4),
                "guestLimitUsd": self.guest_limit, "guestJudge": self.guest_judge,
                "over": bool(self.limit) and spent >= self.limit,
                "guestOver": self.guest_judge == "rule" or (bool(self.guest_limit) and guest >= self.guest_limit)}



BUDGET = BudgetGuard()


# ------------------------------------------------------------------ 방문자
_MOBILE = re.compile(r"Mobi|Android|iPhone|iPad|iPod", re.I)
_BOT = re.compile(r"bot|crawl|spider|slurp|preview|headless|monitor|curl|python|uptime", re.I)


def device_of(user_agent: str) -> str:
    if not user_agent or _BOT.search(user_agent):
        return "bot"
    return "mobile" if _MOBILE.search(user_agent) else "desktop"


MEMORY_LIMIT = 100_000


class VisitorTracker:
    """
    방문자 집계 — Redis 가 있으면 파드가 여러 개여도 같은 방문자를 한 번만 센다 (HyperLogLog — 오차 약 0.8%, 메모리 고정),
    없으면(로컬 · 테스트) 프로세스 메모리
      mg:visitors:hll:<YYYY-MM-DD>  그날 본 방문자 (2일 뒤 만료)   mg:visitors:all:hll  처음 본 방문자 (영구, 12KB 고정)
    로컬 메모리 모드도 상한(MEMORY_LIMIT)을 넘으면 비운다 (테스트 · 개발용)
    """

    def __init__(self, redis=None, tz: str = "Asia/Seoul"):
        self.redis = redis
        self.tz = ZoneInfo(tz)
        self._day: dict = {}
        self._all: set = set()

    async def visit(self, visitor_id: str, screen: str, user_agent: str) -> dict:
        device = device_of(user_agent)
        VISITS.labels(screen, device).inc()
        day = datetime.now(self.tz).date().isoformat()
        new_today = new_ever = False
        if device != "bot":
            if self.redis is not None:
                try:
                    key = f"mg:visitors:hll:{day}"   # 예전 SET 키(mg:visitors:day:*)와 이름이 겹치지 않게
                    # HyperLogLog: 방문자가 몇억이어도 키 하나 약 12KB (집합으로 쌓으면 가짜 ID 공격에 Redis 메모리가 고갈됨)
                    async with self.redis.pipeline(transaction=False) as p:
                        p.pfadd(key, visitor_id)
                        p.expire(key, 2 * 86400)
                        p.pfadd("mg:visitors:all:hll", visitor_id)
                        added_day, _, added_all = await p.execute()
                    new_today, new_ever = bool(added_day), bool(added_all)
                except Exception as e:   # 집계 실패가 게임을 막지 않게
                    logger.warning(f"방문자 집계 실패 error={type(e).__name__}: {e}")
            else:
                if len(self._all) > MEMORY_LIMIT:
                    self._all.clear()
                seen = self._day.setdefault(day, set())
                new_today = visitor_id not in seen
                seen.add(visitor_id)
                new_ever = visitor_id not in self._all
                self._all.add(visitor_id)
                for d in [d for d in self._day if d != day]:
                    del self._day[d]
            if new_today:
                VISITORS_DAILY.labels(device).inc()
            if new_ever:
                VISITORS_NEW.labels(device).inc()
        return {"device": device, "newToday": new_today, "newEver": new_ever}


class OnlineTracker:
    """지금 접속 중인 사람 수 — 브라우저가 1분마다 알려 오고, 3분 안에 알려 온 사람만 센다
    Redis 정렬 집합 mg:online (visitor → 마지막 시각). 없으면(로컬 · 테스트) 메모리"""
    WINDOW_SEC = 180
    KEY = "mg:online"

    def __init__(self, redis=None):
        self.redis = redis
        self._seen: dict = {}

    async def count(self) -> int:
        """지금 접속 중인 사람 수 (알리지 않고 세기만)"""
        now = time.time()
        if self.redis is not None:
            try:
                return int(await self.redis.zcount(self.KEY, now - self.WINDOW_SEC, "+inf"))
            except Exception:  # noqa: BLE001
                return 0
        return sum(1 for t in self._seen.values() if t >= now - self.WINDOW_SEC)

    async def ping(self, visitor_id: str) -> int:
        now = time.time()
        if self.redis is not None:
            try:
                async with self.redis.pipeline(transaction=False) as p:
                    p.zadd(self.KEY, {visitor_id: now})
                    p.zremrangebyscore(self.KEY, 0, now - self.WINDOW_SEC)
                    p.zcard(self.KEY)
                    p.expire(self.KEY, 3600)
                    _, _, count, _ = await p.execute()
                return int(count)
            except Exception as e:  # noqa: BLE001 — 집계 실패가 게임을 막지 않게
                logger.warning(f"접속자 집계 실패 error={type(e).__name__}: {e}")
                return 0
        self._seen[visitor_id] = now
        for k in [k for k, t in self._seen.items() if t < now - self.WINDOW_SEC]:
            del self._seen[k]
        if len(self._seen) > MEMORY_LIMIT:
            self._seen.clear()
        return len(self._seen)


def metrics_response():
    from fastapi.responses import Response
    if _MULTIPROC:
        from prometheus_client import multiprocess
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class Timer:
    def __init__(self):
        self.t0 = time.perf_counter()

    @property
    def seconds(self) -> float:
        return time.perf_counter() - self.t0
