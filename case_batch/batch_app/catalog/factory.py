"""카탈로그 선택 (CASE_STORE=postgres|memory) + 파일 저장소 (MEDIA_STORAGE=db|s3)"""
from typing import Optional

from batch_app.catalog.base import CaseCatalog
from batch_app.config import CatalogConfig
from batch_app.events import EventPublisher


def create_catalog(cfg: CatalogConfig, events: Optional[EventPublisher] = None, blobs=None) -> CaseCatalog:
    if cfg.backend == "postgres":
        from batch_app.catalog.postgres import PostgresCaseCatalog
        return PostgresCaseCatalog(cfg.database_url, events=events, blobs=blobs)
    from batch_app.catalog.memory import MemoryCaseCatalog
    return MemoryCaseCatalog(events=events, blobs=blobs)
