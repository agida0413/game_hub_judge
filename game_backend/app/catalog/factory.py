"""카탈로그 선택 (CASE_STORE=memory|postgres) — 둘 다 읽기 전용"""
from app.catalog.base import CaseCatalog
from app.core.config import CatalogConfig


def create_catalog(cfg: CatalogConfig) -> CaseCatalog:
    if cfg.backend == "postgres":
        from app.catalog.postgres import PostgresCaseCatalog   # asyncpg · boto3 는 postgres 일 때만 import
        from app.catalog.storage import create_reader
        return PostgresCaseCatalog(cfg.database_url, cache_sec=cfg.cache_sec,
                                   blobs=create_reader(cfg.s3_bucket, cfg.s3_region, cfg.s3_endpoint))
    from app.catalog.memory import MemoryCaseCatalog
    return MemoryCaseCatalog()
