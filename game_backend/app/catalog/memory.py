"""메모리 카탈로그 — DB 없이 개발 · 테스트 (기준 사건을 발행된 상태로, put() 으로 사건 · 미디어 추가)"""
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple

from makgan_contract.models import Case
from makgan_contract.seeds import load_seed_cases

from app.catalog.base import CaseCatalog, GameCase

SEED_PUBLISHED_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


class MemoryCaseCatalog(CaseCatalog):
    name = "memory"

    def __init__(self, seeds: Optional[List[Case]] = None):
        self._cases: Dict[str, GameCase] = {}
        self._assets: Dict[str, Tuple[str, bytes]] = {}
        for c in load_seed_cases() if seeds is None else seeds:
            self.put(c, source="seed", published_at=SEED_PUBLISHED_AT)

    # ------------------------------------------------------------------ 개발 · 테스트용 쓰기
    def put(self, case: Case, *, status: str = "published", source: str = "manual",
            published_at: Optional[datetime] = None, publish_date: Optional[date] = None) -> None:
        self._cases[case.id] = GameCase(id=case.id, status=status, source=source, case=case,
                                        publish_date=publish_date, published_at=published_at or SEED_PUBLISHED_AT)

    def put_asset(self, asset_id: str, mime: str, data: bytes) -> None:
        self._assets[asset_id] = (mime, data)

    # ------------------------------------------------------------------ 읽기
    async def list_public(self, now: datetime, *, limit: int = 50, offset: int = 0) -> Tuple[List[dict], int]:
        rows = sorted((r for r in self._cases.values() if r.visible(now, False)),
                      key=lambda r: (-r.published_at.timestamp(), r.case.difficulty, r.id))
        return [r.with_meta().summary_view() for r in rows[offset:offset + limit]], len(rows)

    async def get_public(self, case_id: str, now: datetime, *, include_archived: bool = True,
                         early: bool = False) -> Optional[Case]:
        row = self._cases.get(case_id)
        return row.with_meta() if row and row.visible(now, include_archived, early) else None

    async def daily(self, day: date, now: datetime) -> Optional[Case]:
        row = next((r for r in self._cases.values() if r.publish_date == day), None)
        return row.with_meta() if row and row.visible(now, False) else None

    async def get_asset(self, asset_id: str) -> Optional[Tuple[str, bytes]]:
        return self._assets.get(asset_id)
