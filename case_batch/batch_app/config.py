"""
사건 배치 서비스 설정 (.env → 환경변수 → 기본값)

이 서비스가 하는 일: 사건 카탈로그의 유일한 쓰기 주체
  - 테이블 스키마(마이그레이션) · 게임 서버용 읽기 전용 뷰와 계정
  - 일 배치 (발행 대기열 → 오늘의 사건, 생성기 호출) · 이미지 생성 · 관리 CLI
  - 바뀐 사건을 이벤트로 알림 (Redis Pub/Sub → 게임 서버 캐시 무효화)
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def env_int(key: str, default: int) -> int:
    return int(os.getenv(key, str(default)))


def env_bool(key: str, default: bool) -> bool:
    return env(key, "true" if default else "false").lower() in ("1", "true", "yes")


def choice(key: str, default: str, choices: tuple) -> str:
    value = env(key, default).lower() or default
    if value not in choices:
        raise ValueError(f"{key} 는 {choices} 중 하나여야 합니다: {value!r}")
    return value


@dataclass
class CatalogConfig:
    """
    backend: postgres (운영 · compose) / memory (테스트 — 저장되지 않음)
    reader_user · reader_password: 게임 서버가 쓸 읽기 전용 계정. migrate 가 만들고 게임용 뷰에만 SELECT 권한을 준다
    unlock_hour: 매일 이 시각(KST)에 scheduled → published 전환 (기본 9시)
    publish_slots_raw: 하루 공개 슬롯 시각 쉼표 구분 (기본 12:00,18:00)
    """
    backend: str
    database_url: str
    timezone: str
    publish_hour: int
    unlock_hour: int
    reader_user: str
    reader_password: str
    publish_slots_raw: str = "12:00,18:00"
    auth_user: str = "makgan_auth"           # 인증 서비스 전용 계정 (auth 스키마 주인 · 슈퍼유저 아님)
    auth_password: str = ""                   # 비어 있으면 만들지 않음 (AUTH_DB_PASSWORD)
    ops_user: str = "makgan_ops"             # 운영자 조회 계정 (DBeaver — SELECT 만)
    ops_password: str = ""                    # 비어 있으면 만들지 않음 (OPS_DB_PASSWORD)

    @property
    def publish_slots(self) -> list[tuple[int, int]]:
        """[(hour, minute), ...] — CASE_PUBLISH_SLOTS 파싱"""
        result = []
        for s in self.publish_slots_raw.split(","):
            s = s.strip()
            if s:
                h, m = s.split(":")
                result.append((int(h), int(m)))
        return result or [(12, 0), (18, 0)]


@dataclass
class BatchConfig:
    """
    일 배치: 그날 사건이 있으면 건너뜀 → 발행 대기열(approved) → 비면 생성기(generator)
    auto_publish: false(검수 대기) | scheduled(예약 — 09:00에 자동 공개) | true(즉시 발행)
    max_attempts: 검증 실패 시 재생성 횟수 / with_media: 생성 직후 사진 생성
    """
    generator: str
    auto_publish: str   # false | scheduled | true
    max_attempts: int
    with_media: bool
    generator_model: str = "gemini-3.8-flash"     # 사건 텍스트 생성 모델 (CASE_GENERATOR=llm)


@dataclass
class MediaConfig:
    """
    사진 · CCTV 키프레임 생성 — provider: none | gemini (GEMINI_API_KEY) | cloudflare (Workers AI FLUX, 저가)
      cloudflare: 그림은 Cloudflare, 프롬프트 영어 번역 · 조사 포인트 위치 찾기는 Gemini 텍스트/비전 (저렴)
    파일 저장 — storage: db | s3 (s3_bucket · s3_region, s3_endpoint 는 MinIO 같은 호환 저장소 시험용)
    """
    provider: str
    image_model: str
    vision_model: str
    max_width: int
    webp_quality: int
    storage: str
    s3_bucket: str
    s3_region: str
    s3_endpoint: str
    prompt_model: str = "gemini-3.5-flash-lite"   # 저가 이미지 모델용 프롬프트 영어 번역
    cf_account_id: str = ""
    cf_api_token: str = ""


@dataclass
class Settings:
    catalog: CatalogConfig = field(default_factory=lambda: CatalogConfig(
        backend=choice("CASE_STORE", "postgres", ("postgres", "memory")),
        database_url=env("DATABASE_URL", "postgresql://makgan:makgan@localhost:5433/makgan"),
        timezone=env("CASE_TIMEZONE", "Asia/Seoul"),
        publish_hour=env_int("CASE_PUBLISH_HOUR", 0),
        unlock_hour=env_int("CASE_UNLOCK_HOUR", 9),
        reader_user=env("CATALOG_READER_USER", "makgan_reader"),
        reader_password=env("CATALOG_READER_PASSWORD"),
        publish_slots_raw=env("CASE_PUBLISH_SLOTS", "12:00,18:00"),
        auth_user=env("AUTH_DB_USER", "makgan_auth"),
        auth_password=env("AUTH_DB_PASSWORD"),
        ops_user=env("OPS_DB_USER", "makgan_ops"),
        ops_password=env("OPS_DB_PASSWORD"),
    ))
    batch: BatchConfig = field(default_factory=lambda: BatchConfig(
        generator=choice("CASE_GENERATOR", "none", ("none", "llm")),
        auto_publish=choice("CASE_AUTO_PUBLISH", "false", ("false", "scheduled", "true")),
        max_attempts=env_int("CASE_GENERATE_ATTEMPTS", 3),
        with_media=env_bool("CASE_GENERATE_MEDIA", True),
        generator_model=env("CASE_GENERATOR_MODEL", "gemini-3.8-flash"),
    ))
    media: MediaConfig = field(default_factory=lambda: MediaConfig(
        provider=choice("MEDIA_PROVIDER", "none", ("none", "gemini", "cloudflare")),
        image_model=env("MEDIA_IMAGE_MODEL", ""),   # 비우면 공급자 기본값 (gemini-3.1-flash-image / flux-1-schnell)
        vision_model=env("MEDIA_VISION_MODEL", "gemini-3.8-flash"),
        max_width=env_int("MEDIA_MAX_WIDTH", 1600),
        webp_quality=env_int("MEDIA_WEBP_QUALITY", 82),
        storage=choice("MEDIA_STORAGE", "db", ("db", "s3")),
        s3_bucket=env("MEDIA_S3_BUCKET"),
        s3_region=env("AWS_REGION", "ap-northeast-2"),
        s3_endpoint=env("MEDIA_S3_ENDPOINT"),
        prompt_model=env("MEDIA_PROMPT_MODEL", "gemini-3.5-flash-lite"),
        cf_account_id=env("CLOUDFLARE_ACCOUNT_ID"),
        cf_api_token=env("CLOUDFLARE_API_TOKEN"),
    ))
    # 운영 알림 (Slack Incoming Webhook) — 일 배치 실패 · 내일 사건 없음 · 검수 대기
    slack_webhook_url: str = field(default_factory=lambda: env("SLACK_WEBHOOK_URL"))
    # 이벤트 버스 (비우면 이벤트를 보내지 않음 — 게임 서버는 캐시 TTL 로 따라온다)
    events_url: str = field(default_factory=lambda: env("CATALOG_EVENTS_URL"))
    # 생성기 · 이미지 모델 키 (게임 서버와 같은 Secret 에서)
    gemini_api_key: str = field(default_factory=lambda: env("GEMINI_API_KEY"))
    anthropic_api_key: str = field(default_factory=lambda: env("ANTHROPIC_API_KEY"))
    log_level: str = field(default_factory=lambda: env("LOG_LEVEL", "INFO"))
