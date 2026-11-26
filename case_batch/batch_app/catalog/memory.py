"""메모리 카탈로그 — 테스트용 (시드 사건을 발행된 상태로 싣는다, 저장되지 않음)"""
import itertools
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from makgan_contract.catalog import content_of, hash_content, media_object_key, media_url, strip_media
from makgan_contract.events import CASE_ARCHIVED, CASE_PUBLISHED, CASE_UPDATED, MEDIA_UPDATED
from makgan_contract.models import Case
from makgan_contract.seeds import load_seed_cases

from batch_app.catalog.base import (BatchRun, CaseCatalog, CaseRecord, CaseSource, CaseStatus, CatalogError,
                                    MediaAsset)
from batch_app.events import EventPublisher

SEED_PUBLISHED_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MemoryCaseCatalog(CaseCatalog):
    name = "memory"

    def __init__(self, seeds: Optional[List[Case]] = None, events: Optional[EventPublisher] = None, blobs=None):
        super().__init__(events, blobs)
        self._cases: Dict[str, CaseRecord] = {}
        self._assets: Dict[str, MediaAsset] = {}
        self._runs: Dict[int, BatchRun] = {}
        self._run_ids = itertools.count(1)
        self._cast: Dict[str, Dict[str, str]] = {}
        for c in load_seed_cases() if seeds is None else seeds:
            content = content_of(c)
            self._cases[c.id] = CaseRecord(id=c.id, status=CaseStatus.PUBLISHED, source=CaseSource.SEED,
                                           case=Case.model_validate(content), content_hash=hash_content(content),
                                           published_at=SEED_PUBLISHED_AT, created_at=SEED_PUBLISHED_AT,
                                           updated_at=SEED_PUBLISHED_AT)

    def _require(self, case_id: str) -> CaseRecord:
        rec = self._cases.get(case_id)
        if not rec:
            raise CatalogError(f"없는 사건: {case_id}")
        return rec

    # ------------------------------------------------------------------ 사건
    async def record(self, case_id: str) -> Optional[CaseRecord]:
        return self._cases.get(case_id)

    async def records(self, status: Optional[CaseStatus] = None, limit: int = 50) -> List[CaseRecord]:
        recs = [r for r in self._cases.values() if status is None or r.status == status]
        return sorted(recs, key=lambda r: r.updated_at or SEED_PUBLISHED_AT, reverse=True)[:limit]

    async def save(self, case: Case, *, source: CaseSource, status: CaseStatus = CaseStatus.DRAFT,
                   note: Optional[str] = None, generator: Optional[dict] = None, replace: bool = False) -> CaseRecord:
        if status in (CaseStatus.PUBLISHED, CaseStatus.ARCHIVED):
            raise CatalogError("발행은 publish() 로만 합니다")
        old = self._cases.get(case.id)
        if (old and old.status in (CaseStatus.PUBLISHED, CaseStatus.SCHEDULED, CaseStatus.ARCHIVED)
                and old.source != CaseSource.SEED and not replace):
            raise CatalogError(f"{case.id} 는 이미 발행된 사건이라 내용을 바꿀 수 없습니다 (미디어 보강은 update_media)")
        reseed = bool(old and old.source == CaseSource.SEED and source == CaseSource.SEED)   # 시드 갱신은 발행 상태 유지
        content, now = content_of(case), _now()
        rec = CaseRecord(id=case.id, status=old.status if reseed else status, source=source,
                         case=Case.model_validate(content), content_hash=hash_content(content),
                         publish_date=old.publish_date if old else None, published_at=old.published_at if old else None,
                         note=note, generator=generator or (old.generator if old else None),
                         created_at=old.created_at if old else now, updated_at=now)
        self._cases[case.id] = rec
        if reseed and rec.status == CaseStatus.PUBLISHED:
            await self.events.emit(CASE_UPDATED, case.id)
        return rec

    async def set_status(self, case_id: str, status: CaseStatus, note: Optional[str] = None) -> CaseRecord:
        rec = self._require(case_id)
        if status == CaseStatus.PUBLISHED:
            raise CatalogError("발행은 publish() 로만 합니다")
        if rec.status in (CaseStatus.PUBLISHED, CaseStatus.SCHEDULED, CaseStatus.ARCHIVED) and status != CaseStatus.ARCHIVED:
            raise CatalogError(f"{case_id}: 발행된 사건은 보관(archived)만 가능합니다")
        was_public = rec.status in (CaseStatus.PUBLISHED, CaseStatus.SCHEDULED)   # 예약(잠금)도 목록에 보인다
        rec.status, rec.updated_at = status, _now()
        rec.note = note if note is not None else rec.note
        if was_public and status == CaseStatus.ARCHIVED:
            await self.events.emit(CASE_ARCHIVED, case_id)
        return rec

    async def publish(self, case_id: str, *, published_at: datetime, publish_date: Optional[date] = None) -> CaseRecord:
        rec = self._require(case_id)
        if rec.status not in (CaseStatus.APPROVED, CaseStatus.ARCHIVED) and rec.source != CaseSource.SEED:
            raise CatalogError(f"{case_id}: approved 상태만 발행할 수 있습니다 (현재 {rec.status.value})")
        if publish_date:
            others = await self.published_on_all(publish_date)
            if len(others) >= 2 and not any(o.id == case_id for o in others):
                raise CatalogError(f"{publish_date} 의 사건이 이미 2건입니다")
        # postgres 와 같은 규칙: 공개 시각이 미래면 잠금 상태(scheduled)로 목록에 보이고, 그 시각에 unlock 이 공개로 바꾼다
        status = CaseStatus.SCHEDULED if published_at > _now() else CaseStatus.PUBLISHED
        rec.status, rec.published_at, rec.updated_at = status, published_at, _now()
        rec.publish_date = publish_date or rec.publish_date
        await self.events.emit(CASE_PUBLISHED, case_id)
        return rec

    async def next_approved(self) -> Optional[CaseRecord]:
        queue = [r for r in self._cases.values() if r.status == CaseStatus.APPROVED]
        return min(queue, key=lambda r: (r.updated_at, r.id)) if queue else None

    async def published_on(self, day: date) -> Optional[CaseRecord]:
        return next((r for r in self._cases.values() if r.publish_date == day), None)

    async def published_on_all(self, day: date) -> list:
        return [r for r in self._cases.values()
                if r.publish_date == day and r.status.value in ("published", "scheduled")]

    async def schedule(self, case_id: str, *, published_at: datetime, publish_date: Optional[date] = None) -> CaseRecord:
        rec = self._require(case_id)
        if rec.status not in (CaseStatus.DRAFT, CaseStatus.APPROVED):
            raise CatalogError(f"{case_id}: draft · approved 만 예약할 수 있습니다 (현재 {rec.status.value})")
        rec.status = CaseStatus.SCHEDULED
        rec.published_at = published_at
        if publish_date:
            rec.publish_date = publish_date
        rec.updated_at = _now()
        return rec

    async def unlock_scheduled(self) -> list:
        now = _now()
        unlocked = []
        for case_id, rec in self._cases.items():
            if rec.status == CaseStatus.SCHEDULED and rec.published_at and rec.published_at <= now:
                rec.status = CaseStatus.PUBLISHED
                rec.updated_at = now
                await self.events.emit(CASE_PUBLISHED, case_id)
                unlocked.append(case_id)
        return unlocked

    async def update_media(self, case_id: str, case: Case) -> CaseRecord:
        rec = self._require(case_id)
        new = content_of(case)
        if strip_media(new) != strip_media(content_of(rec.case)):
            raise CatalogError("update_media 는 미디어(src · hotspots · frames)만 바꿀 수 있습니다")
        rec.case, rec.content_hash, rec.updated_at = Case.model_validate(new), hash_content(new), _now()
        if rec.status in (CaseStatus.PUBLISHED, CaseStatus.ARCHIVED):
            await self.events.emit(MEDIA_UPDATED, case_id)
        return rec

    # ------------------------------------------------------------------ 미디어 파일
    async def put_asset(self, asset: MediaAsset) -> MediaAsset:
        if asset.id not in self._assets:
            asset.created_at = asset.created_at or _now()
            if self.blobs:
                asset.storage, asset.object_key = "s3", media_object_key(asset.id)
                await self.blobs.put(asset.object_key, asset.data, asset.mime)
            self._assets[asset.id] = asset
        return self._assets[asset.id]

    async def asset(self, asset_id: str) -> Optional[MediaAsset]:
        a = self._assets.get(asset_id)
        if a and a.storage == "s3":
            return MediaAsset(**{**a.__dict__, "data": await self.blobs.get(a.object_key)})
        return a

    async def assets(self, case_id: Optional[str] = None, limit: int = 100) -> List[MediaAsset]:
        items = [a for a in self._assets.values() if case_id is None or a.case_id == case_id]
        return [MediaAsset(id=a.id, mime=a.mime, data=b"", kind=a.kind, width=a.width, height=a.height,
                           case_id=a.case_id, meta={**a.meta, "bytes": a.size}, created_at=a.created_at)
                for a in items[:limit]]

    async def cast(self) -> Dict[str, Dict[str, str]]:
        return {r: dict(m) for r, m in self._cast.items()}

    async def set_cast_sprite(self, role: str, mood: str, asset_id: str) -> None:
        if asset_id not in self._assets:
            raise CatalogError(f"없는 미디어 파일: {asset_id}")
        self._cast.setdefault(role, {})[mood] = media_url(asset_id)

    # ------------------------------------------------------------------ 배치 기록
    async def start_run(self, run_date: date, trigger: str) -> BatchRun:
        stale = _now() - timedelta(hours=1)
        for r in self._runs.values():
            if r.run_date == run_date and r.status == "running":
                if r.started_at and r.started_at < stale:
                    r.status, r.finished_at = "failed", _now()
                    r.detail = {**r.detail, "error": "1시간 넘게 끝나지 않아 실패 처리"}
                else:
                    raise CatalogError(f"{run_date} 배치가 이미 실행 중입니다 (run {r.id})")
        run = BatchRun(id=next(self._run_ids), run_date=run_date, trigger=trigger, status="running", started_at=_now())
        self._runs[run.id] = run
        return run

    async def finish_run(self, run_id: int, status: str, *, action: Optional[str] = None,
                         case_id: Optional[str] = None, detail: Optional[dict] = None) -> None:
        r = self._runs[run_id]
        r.status, r.action, r.case_id, r.detail, r.finished_at = status, action, case_id, detail or {}, _now()

    async def runs(self, limit: int = 30) -> List[BatchRun]:
        return sorted(self._runs.values(), key=lambda r: r.id, reverse=True)[:limit]
