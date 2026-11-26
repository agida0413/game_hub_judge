"""
환경 설정 (.env → 환경변수 → 기본값)

설계 원칙
  - 모든 값은 환경변수로 바꿀 수 있고, 아무것도 설정하지 않아도 데모가 동작한다 (LLM=mock, 저장소=memory).
  - LLM 공급자·저장소는 '선택'만 여기서 하고, 실제 구현은 services/llm, store 의 팩토리가 만든다.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

APP_ROOT = Path(__file__).resolve().parents[2]  # game_backend 폴더
load_dotenv(APP_ROOT / ".env")


def get_env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def get_env_int(key: str, default: int) -> int:
    return int(os.getenv(key, str(default)))


def get_env_float(key: str, default: float) -> float:
    return float(os.getenv(key, str(default)))


def _choice(key: str, default: str, choices: tuple) -> str:
    value = get_env(key, default).lower() or default
    if value not in choices:
        raise ValueError(f"{key} 는 {choices} 중 하나여야 합니다: {value!r}")
    return value


@dataclass
class LLMConfig:
    """
    provider: auto      → ANTHROPIC_API_KEY 있으면 anthropic, GEMINI_API_KEY 있으면 gemini, 둘 다 없으면 mock
              anthropic / gemini / mock → 강제 지정
    LLM 호출이 실패하면(할당량·네트워크·형식 오류) 해당 단계만 규칙 기반(mock)으로 대체해 게임은 계속된다.
    """
    provider: str
    timeout_sec: float
    gemini_api_key: str
    gemini_model: str
    gemini_thinking: str    # Gemini 3 생각 수준 low|medium|high|off — 게임 응답 속도를 위해 기본 low (default 대비 약 3배 빠름)
    anthropic_api_key: str
    anthropic_model: str
    anthropic_effort: str   # low | medium | high | xhigh | max (게임 응답 속도를 위해 기본 low)
    daily_budget_usd: float = 5.0   # 하루 AI 비용 상한 (모든 파드 합계, Redis) — 넘으면 자정까지 규칙 판사. 0 = 무제한
    # 손님(로그인 없이 — 손님 토큰) 재판의 판사 (reports/design_guest_play.md) — 계정 사용자에게는 영향 없음
    guest_judge: str = "llm"            # llm: AI 판사 (아래 손님 상한까지) · rule: 손님은 처음부터 규칙 판사
    guest_daily_budget_usd: float = 2.0  # 손님 재판만의 하루 AI 비용 상한 — 넘으면 그날 손님은 규칙 판사. 0 = 손님 따로 상한 없음 (전체 상한만)

    def resolved_provider(self) -> str:
        if self.provider != "auto":
            return self.provider
        if self.anthropic_api_key:
            return "anthropic"
        if self.gemini_api_key:
            return "gemini"
        return "mock"


@dataclass
class StoreConfig:
    """backend: memory(단일 인스턴스·재시작 시 초기화) / redis(여러 인스턴스·영속)"""
    backend: str
    redis_url: str
    trial_ttl_sec: int      # 재판 세션 보관 시간


@dataclass
class CatalogConfig:
    """
    사건 카탈로그 (읽기 전용 — 쓰기는 사건 배치 서비스 case-batch)
      backend: memory   — 계약 패키지의 기준 사건만, DB 없음 (개발 · 테스트)
               postgres — 배치 서비스가 공개한 게임용 뷰를 읽기 전용 계정으로 (compose · 운영)
      events_url: 배치 서비스 이벤트(Redis Pub/Sub) — 받으면 캐시를 즉시 비움. 비우면 TTL 로만 반영
      s3_*: 배치 서비스가 S3 에 둔 미디어를 읽을 버킷 (비우면 DB 에 있는 미디어만)
    """
    backend: str
    database_url: str
    cache_sec: float            # 목록 · 상세 캐시 (이벤트를 못 받았을 때 새 사건이 보이기까지 최대 지연)
    timezone: str               # '오늘'의 기준
    publish_hour: int           # 오늘의 사건이 열리는 시각 (0 = 자정)
    events_url: str
    s3_bucket: str
    s3_region: str
    s3_endpoint: str


@dataclass
class GameConfig:
    max_rounds: int             # 변론 라운드 수
    argument_max_chars: int     # 1회 변론 최대 글자 수
    max_questions: int          # 증인 신문 횟수
    question_max_chars: int
    daily_trials: int = 0       # 한 플레이어가 하루에 시작할 수 있는 재판 수 (0 = 제한 없음) — 재판 하나의 AI 호출은
                                #   변론 · 신문 · 판결 횟수로 이미 묶여 있으므로, 이것으로 계정 하나가 쓸 수 있는 AI 비용 상한이 정해진다
    guest_trials_per_ip_day: int = 10   # 손님(손님 토큰)이 한 IP 에서 하루에 시작할 수 있는 재판 수 (0 = 제한 없음) — 손님 ID 를 바꿔 위 상한을 피하지 못하게


@dataclass
class MultiConfig:
    """
    실화 법정(고소장 접수 → 두 사람이 변론 → AI 판결) — 데모. demo=false(기본)면 모드를 등록하지 않아 지금과 똑같다.
      screen_model   접수 심사 · 라운드 정리에 쓸 싼 모델 (비우면 공급자별 기본: gemini-3.5-flash-lite / claude-haiku-5-5)
      verdict_model  판결 모델 (비우면 screen_model 과 같음)
    """
    demo: bool = False
    screen_model: str = ""
    verdict_model: str = ""
    rounds: int = 2                 # 답변서 다음 반박 라운드 수 (라운드마다 원고 → 피고)
    turn_hours: float = 24          # 차례 기한 — 넘기면 결석 처리하고 다음 차례로
    invite_hours: float = 72        # 초대 링크 기한
    daily_filings: int = 3          # 한 사람이 하루에 낼 수 있는 고소장
    max_open: int = 3               # 동시에 진행 중일 수 있는 내 사건
    keep_days: int = 30             # 판결 뒤 보관 기간 (지나면 자동 삭제)
    story_max: int = 1500
    turn_max: int = 800
    opens_at: float = 0             # 오픈 시각 (epoch 초) — 이전에는 고소장을 받지 않음 (미리 보기 계정 제외). 0 = 바로
    early_access: frozenset = frozenset()   # 미리 보기 계정 UUID (EARLY_ACCESS_USERS — 싱글플레이와 같은 변수)
    allowed_users: frozenset = frozenset()  # 비어 있지 않으면 이 로그인 계정들만 실화 법정 전체(API · 화면 · 초대 링크)를 쓴다 — 운영 시범
    verdict_temperature: float = -1 # 판결 호출만 온도 (Gemini) — 음수면 공용 값 그대로. 사이클 16: 0 으로 낮춰도 효과 미미
    verdict_swap: str = ""          # 판결 2회 평균 — "" 끔 · "label" 이름표만 바꿈(사이클 9: 악화, 쓰지 말 것) · "mirror" 순서까지 바꿈
    ai_before_consent: bool = False # 항상 false (법무 검토 A1 — 환경변수로도 켤 수 없음, 시험에서만): 동의 전에는 규칙 심사만,
                                    #   AI 심사는 동의 직후 (law_constraints_for_multi.md M2 · 개인정보 국외 이전 최소화)
    accept_new: bool = True         # 새 고소장 · 새 출석(상대 수락)을 받나. 운영 기본은 false (MULTI_ACCEPT_NEW — 2026-11-24 처리방침 확정):
                                    #   화면(features realCourt)을 내린 동안 API 로 들어오는 실제 사연이 처리방침에 없는 수집 · AI 전송이 되지 않게.
                                    #   미리 보기 계정(early_access)은 계속 시험할 수 있다. 다시 열려면 처리방침에 먼저 적고(30일 전 안내) true


@dataclass
class Settings:
    llm: LLMConfig = field(default_factory=lambda: LLMConfig(
        provider=_choice("LLM_PROVIDER", "auto", ("auto", "anthropic", "gemini", "mock")),
        timeout_sec=get_env_float("LLM_TIMEOUT_SEC", 45),
        daily_budget_usd=get_env_float("LLM_DAILY_BUDGET_USD", 5.0),
        guest_judge=_choice("GUEST_JUDGE", "llm", ("llm", "rule")),
        guest_daily_budget_usd=get_env_float("GUEST_DAILY_BUDGET_USD", 2.0),
        gemini_api_key=get_env("GEMINI_API_KEY"),
        gemini_model=get_env("GEMINI_MODEL", "gemini-3.8-flash"),
        gemini_thinking=_choice("GEMINI_THINKING_LEVEL", "low", ("low", "medium", "high", "off")),
        anthropic_api_key=get_env("ANTHROPIC_API_KEY"),
        anthropic_model=get_env("ANTHROPIC_MODEL", "claude-opus-5-5"),
        anthropic_effort=_choice("ANTHROPIC_EFFORT", "low", ("low", "medium", "high", "xhigh", "max")),
    ))
    store: StoreConfig = field(default_factory=lambda: StoreConfig(
        backend=_choice("STORE_BACKEND", "memory", ("memory", "redis")),
        redis_url=get_env("REDIS_URL", "redis://localhost:6379/0"),
        trial_ttl_sec=get_env_int("TRIAL_TTL_SEC", 60 * 60 * 24),
    ))
    catalog: CatalogConfig = field(default_factory=lambda: CatalogConfig(
        backend=_choice("CASE_STORE", "memory", ("memory", "postgres")),
        database_url=get_env("DATABASE_URL", "postgresql://makgan_reader:makgan_reader@localhost:5433/makgan"),
        cache_sec=get_env_float("CASE_CACHE_SEC", 30),
        timezone=get_env("CASE_TIMEZONE", "Asia/Seoul"),
        publish_hour=get_env_int("CASE_PUBLISH_HOUR", 0),
        events_url=get_env("CATALOG_EVENTS_URL"),
        s3_bucket=get_env("MEDIA_S3_BUCKET"),
        s3_region=get_env("AWS_REGION", "ap-northeast-2"),
        s3_endpoint=get_env("MEDIA_S3_ENDPOINT"),
    ))
    game: GameConfig = field(default_factory=lambda: GameConfig(
        max_rounds=get_env_int("GAME_MAX_ROUNDS", 3),
        argument_max_chars=get_env_int("GAME_ARGUMENT_MAX_CHARS", 600),
        max_questions=get_env_int("GAME_MAX_QUESTIONS", 6),
        question_max_chars=get_env_int("GAME_QUESTION_MAX_CHARS", 200),
        daily_trials=get_env_int("GAME_PLAYER_DAILY_TRIALS", 0),
        guest_trials_per_ip_day=get_env_int("GUEST_TRIALS_PER_IP_DAY", 10),
    ))
    multi: MultiConfig = field(default_factory=lambda: MultiConfig(
        demo=get_env("MULTI_DEMO", "false").lower() == "true",
        screen_model=get_env("MULTI_SCREEN_MODEL"),
        verdict_model=get_env("MULTI_VERDICT_MODEL"),
        rounds=max(1, min(4, get_env_int("MULTI_ROUNDS", 2))),
        turn_hours=get_env_float("MULTI_TURN_HOURS", 24),
        invite_hours=get_env_float("MULTI_INVITE_HOURS", 72),
        daily_filings=get_env_int("MULTI_DAILY_FILINGS", 3),
        max_open=get_env_int("MULTI_MAX_OPEN", 3),
        keep_days=get_env_int("MULTI_KEEP_DAYS", 30),
        verdict_temperature=get_env_float("MULTI_VERDICT_TEMPERATURE", -1),
        opens_at=_epoch(get_env("MULTI_OPENS_AT", MULTI_OPENS_DEFAULT)),
        early_access=frozenset(x.strip() for x in get_env("EARLY_ACCESS_USERS").split(",") if x.strip()),
        allowed_users=frozenset(x.strip() for x in get_env("MULTI_ALLOWED_USERS").split(",") if x.strip()),
        verdict_swap={"true": "label", "label": "label", "mirror": "mirror"}.get(get_env("MULTI_VERDICT_SWAP", "").lower(), ""),
        accept_new=get_env("MULTI_ACCEPT_NEW", "false").lower() == "true",
    ))
    # 플레이어 계정 (인증 · 랭크 서비스 auth-service) — 비우면 게스트(playerId)만, 랭크 없음
    auth: "AuthConfig" = field(default_factory=lambda: _auth_config())
    cors_origins: list = field(default_factory=lambda: [
        o.strip() for o in get_env("CORS_ORIGINS", "*").split(",") if o.strip()
    ])
    # 정식 사이트 주소 (예: https://example.com — 쿠버네티스 site-config). 공유 미리보기의 사진 · og:url 이 이 주소를 쓴다
    #   비우면(로컬 · 시험) 요청이 온 주소 그대로
    site_origin: str = field(default_factory=lambda: get_env("SITE_ORIGIN", "").strip().rstrip("/"))


MULTI_OPENS_DEFAULT = "2026-11-23T00:00:00+09:00"   # 고소장 접수 전체 공개 (2026-11-23 사용자 지시 — 프론트 ComplaintCta 의 OPENS_AT 와 같게)


def _epoch(iso: str) -> float:
    """'2026-12-06T19:00:00+09:00' → epoch 초 · 비우거나 off/0 이면 0 (제한 없음 — 로컬 · 시험)"""
    if not iso or iso.lower() in ("off", "0", "none"):
        return 0.0
    from datetime import datetime
    return datetime.fromisoformat(iso).timestamp()


def _auth_config():
    from app.platform.auth import AuthConfig
    return AuthConfig(
        jwt_secret=get_env("AUTH_JWT_SECRET"),                 # 인증 서비스와 같은 값
        required=get_env("AUTH_REQUIRED", "false").lower() == "true",
        service_url=get_env("AUTH_SERVICE_URL"),               # 예: http://auth-service:4002
        internal_key=get_env("AUTH_INTERNAL_KEY"),
        early_access=frozenset(x.strip() for x in get_env("EARLY_ACCESS_USERS", "").split(",") if x.strip()),
    )


settings = Settings()
