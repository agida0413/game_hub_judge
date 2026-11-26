"""
사건 스케줄러 — 장기 실행 서비스 (docker-compose: case-scheduler)

  매일 00:00 KST: 사건 2건 생성 → scheduled 저장 (12:00 · 18:00 KST 슬롯)
  매시간 정각    : unlock_scheduled() — published_at <= now() 인 scheduled → published 전환

실행: python -m batch_app.scheduler
"""
import asyncio
import logging
import signal
import sys
from datetime import datetime, time as dt_time, timedelta, timezone
from zoneinfo import ZoneInfo

from batch_app.alerts import Alerts
from batch_app.catalog.factory import create_catalog
from batch_app.config import Settings
from batch_app.daily import DailyCaseJob, resolve_date
from batch_app.events import create_publisher
from batch_app.logging_setup import setup_logging
from batch_app.media.provider import create_media_provider
from batch_app.media.studio import MediaStudio
from batch_app.generator import create_generator
from batch_app.storage import create_blob_store

logger = logging.getLogger(__name__)


def _kst_now() -> datetime:
    return datetime.now(ZoneInfo("Asia/Seoul"))


def _next_hour(now: datetime) -> datetime:
    """다음 정각"""
    return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def _next_midnight(now: datetime) -> datetime:
    """다음 자정 00:00 KST"""
    return datetime.combine(now.date() + timedelta(days=1), dt_time(0), tzinfo=now.tzinfo)


async def run_generation(settings: Settings) -> None:
    import os
    if os.environ.get("CASE_GENERATION_PAUSED", "").lower() == "true":   # 사건 생성 멈춤 (2026-11-23 사용자 지시) — 잠금 해제(공개)는 그대로
        logger.info("사건 생성 멈춤 — CASE_GENERATION_PAUSED=true, 건너뜀")
        return
    from batch_app.costs import LEDGER
    events = create_publisher(settings.events_url)
    catalog = create_catalog(settings.catalog, events, create_blob_store(settings.media))
    await catalog.init()
    try:
        provider = create_media_provider(settings)
        studio = MediaStudio(catalog, provider, settings.media) if provider else None
        job = DailyCaseJob(catalog, settings.catalog, settings.batch, create_generator(settings), studio,
                           Alerts(settings.slack_webhook_url))
        now = _kst_now()
        day = resolve_date("today", settings.catalog, now)
        logger.info(f"사건 생성 배치 시작 day={day}")
        result = await job.run(day, trigger="cron")
        logger.info(f"사건 생성 배치 완료 result={result}")
    except Exception as e:  # noqa: BLE001
        logger.exception(f"사건 생성 배치 오류: {e}")
    finally:
        await catalog.close()
        await events.close()
        LEDGER.flush("scheduler/generate")


async def run_unlock(settings: Settings) -> None:
    events = create_publisher(settings.events_url)
    catalog = create_catalog(settings.catalog, events, create_blob_store(settings.media))
    await catalog.init()
    try:
        unlocked = await catalog.unlock_scheduled()
        if unlocked:
            logger.info(f"잠금 해제 완료 count={len(unlocked)} cases={unlocked}")
            await Alerts(settings.slack_webhook_url).send(f"🔓 사건 {len(unlocked)}건 공개: {', '.join(unlocked)}")
        else:
            logger.info("잠금 해제: 해당 사건 없음")
    except Exception as e:  # noqa: BLE001
        logger.exception(f"잠금 해제 배치 오류: {e}")
    finally:
        await catalog.close()
        await events.close()


async def scheduler_loop(settings: Settings) -> None:
    logger.info("스케줄러 시작 — 생성: 매일 00:00 KST 2건 / 잠금 해제: 매시간 정각 KST")
    _stop = asyncio.Event()

    def _sig(_sig, _frame):
        logger.info("종료 신호 수신")
        _stop.set()

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)

    while not _stop.is_set():
        now = _kst_now()
        next_midnight = _next_midnight(now)
        next_unlock = _next_hour(now)
        # 가장 가까운 이벤트까지 대기
        candidates = [(next_unlock, "unlock"), (next_midnight, "generate")]
        candidates.sort(key=lambda x: x[0])
        target_time, job_name = candidates[0]
        wait_sec = max(0, (target_time - _kst_now()).total_seconds())
        logger.info(f"다음 작업: {job_name} at {target_time.isoformat()} ({wait_sec:.0f}초 뒤)")
        try:
            await asyncio.wait_for(_stop.wait(), timeout=wait_sec)
        except asyncio.TimeoutError:
            pass
        if _stop.is_set():
            break
        # 작업 실행
        logger.info(f"작업 실행: {job_name}")
        if job_name == "generate":
            await run_generation(settings)
        else:
            await run_unlock(settings)
        # 같은 분에 다시 실행되지 않도록 1분 대기
        await asyncio.sleep(70)


async def main() -> None:
    settings = Settings()
    setup_logging(settings.log_level)
    await scheduler_loop(settings)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
