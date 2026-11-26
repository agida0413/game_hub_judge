"""
사건 카탈로그 (쓰기) — 사건 · 미디어 파일 · 일 배치 실행 기록

사건의 일생
    draft ──검수──▶ approved ──(일 배치가 날짜 배정)──▶ published ──▶ archived
      └──────────▶ rejected (검증 실패 · 검수 반려)

규칙
  - 발행된 사건의 게임 내용은 바꾸지 않는다 (진행 중인 재판 · 리더보드 보호)
    예외 1) source=seed (계약 패키지의 기준 사건) 는 배포 때 갱신   예외 2) 미디어(이미지 · 영상 · 조사 포인트) 보강
  - 게임에 보이는 변화(발행 · 보관 · 미디어)가 생기면 이벤트를 보낸다 → 게임 서버가 캐시를 비움
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from makgan_contract.catalog import CaseSource, CaseStatus, hash_content, media_url  # noqa: F401 (다시 내보내기)
from makgan_contract.models import Case

from batch_app.events import EventPublisher


class CatalogError(Exception):
    """카탈로그 규칙 위반 (발행된 사건 수정, 없는 사건, 날짜 중복 등)"""


@dataclass
class CaseRecord:
    id: str
    status: CaseStatus
    source: CaseSource
    case: Case
    content_hash: str
    publish_date: Optional[date] = None
    published_at: Optional[datetime] = None
    note: Optional[str] = None
    generator: Optional[Dict[str, Any]] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def summary(self) -> dict:
        return {"id": self.id, "status": self.status.value, "source": self.source.value,
                "title": self.case.title, "difficulty": self.case.difficulty,
                "publishDate": self.publish_date.isoformat() if self.publish_date else None,
                "publishedAt": self.published_at.isoformat() if self.published_at else None,
                "note": self.note, "createdAt": self.created_at.isoformat() if self.created_at else None}


@dataclass
class MediaAsset:
    """이미지 · 영상 · 키프레임 원본 (id = sha256 앞 24자 → 같은 파일은 한 번만)"""
    id: str
    mime: str
    data: bytes
    kind: str = "image"
    storage: str = "db"          # db | s3
    object_key: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    case_id: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def url(self) -> str:
        return media_url(self.id)

    @staticmethod
    def make_id(data: bytes) -> str:
        import hashlib
        return hashlib.sha256(data).hexdigest()[:24]


@dataclass
class BatchRun:
    id: int
    run_date: date
    trigger: str
    status: str                  # running | succeeded | skipped | failed
    action: Optional[str] = None
    case_id: Optional[str] = None
    detail: Dict[str, Any] = field(default_factory=dict)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    def dump(self) -> dict:
        return {"id": self.id, "runDate": self.run_date.isoformat(), "trigger": self.trigger, "status": self.status,
                "action": self.action, "caseId": self.case_id, "detail": self.detail,
                "startedAt": self.started_at.isoformat() if self.started_at else None,
                "finishedAt": self.finished_at.isoformat() if self.finished_at else None}


class CaseCatalog(ABC):
    name = "base"

    def __init__(self, events: Optional[EventPublisher] = None, blobs=None):
        self.events = events or EventPublisher()
        self.blobs = blobs          # None → 파일 바이트를 DB 에, BlobStore → S3 (batch_app/storage.py)

    async def init(self) -> None:
        pass

    async def close(self) -> None:
        pass

    # ------------------------------------------------------------------ 사건
    @abstractmethod
    async def record(self, case_id: str) -> Optional[CaseRecord]: ...

    @abstractmethod
    async def records(self, status: Optional[CaseStatus] = None, limit: int = 50) -> List[CaseRecord]: ...

    @abstractmethod
    async def save(self, case: Case, *, source: CaseSource, status: CaseStatus = CaseStatus.DRAFT,
                   note: Optional[str] = None, generator: Optional[dict] = None, replace: bool = False) -> CaseRecord:
        """새 사건 등록 또는 (발행 전) 내용 교체. 발행된 사건은 seed 만 갱신 가능 (replace=True: remake — 발행·보관된 사건도 draft 로 교체)"""

    @abstractmethod
    async def set_status(self, case_id: str, status: CaseStatus, note: Optional[str] = None) -> CaseRecord: ...

    @abstractmethod
    async def publish(self, case_id: str, *, published_at: datetime, publish_date: Optional[date] = None) -> CaseRecord:
        """approved(또는 seed · archived) → published. publish_date 는 하루에 한 사건만"""

    @abstractmethod
    async def next_approved(self) -> Optional[CaseRecord]: ...

    @abstractmethod
    async def published_on(self, day: date) -> Optional[CaseRecord]: ...

    @abstractmethod
    async def published_on_all(self, day: date) -> list: ...

    @abstractmethod
    async def schedule(self, case_id: str, *, published_at: datetime, publish_date: Optional[date] = None) -> CaseRecord:
        """draft/approved → scheduled. published_at(= 잠금 해제 시각)에 unlock_scheduled 가 published 로"""

    @abstractmethod
    async def unlock_scheduled(self) -> list:
        """published_at <= now() 인 scheduled 사건을 published 로 전환. 전환한 case_id 목록 반환"""

    @abstractmethod
    async def update_media(self, case_id: str, case: Case) -> CaseRecord:
        """미디어(src · hotspots · frames)만 바뀐 내용으로 교체 — 게임 내용이 바뀌면 거부"""

    # ------------------------------------------------------------------ 미디어 파일
    @abstractmethod
    async def put_asset(self, asset: MediaAsset) -> MediaAsset: ...

    @abstractmethod
    async def asset(self, asset_id: str) -> Optional[MediaAsset]: ...

    @abstractmethod
    async def assets(self, case_id: Optional[str] = None, limit: int = 100) -> List[MediaAsset]:
        """목록 (data 는 비워서)"""

    # ------------------------------------------------------------------ 고정 배역 캐릭터 이미지
    @abstractmethod
    async def cast(self) -> Dict[str, Dict[str, str]]:
        """{role: {mood: src}}"""

    @abstractmethod
    async def set_cast_sprite(self, role: str, mood: str, asset_id: str) -> None: ...

    async def move_assets_to_blob(self, limit: int = 1000) -> List[str]:
        """DB 에 있던 파일을 S3 로 옮긴다 (MEDIA_STORAGE=s3 로 바꾼 뒤 한 번)"""
        raise CatalogError("이 카탈로그는 파일 이동을 지원하지 않습니다")

    # ------------------------------------------------------------------ 일 배치 기록
    @abstractmethod
    async def start_run(self, run_date: date, trigger: str) -> BatchRun:
        """같은 날짜가 이미 실행 중이면 CatalogError"""

    @abstractmethod
    async def finish_run(self, run_id: int, status: str, *, action: Optional[str] = None,
                         case_id: Optional[str] = None, detail: Optional[dict] = None) -> None: ...

    @abstractmethod
    async def runs(self, limit: int = 30) -> List[BatchRun]: ...


__all__ = ["CaseCatalog", "CaseRecord", "MediaAsset", "BatchRun", "CatalogError", "CaseStatus", "CaseSource",
           "hash_content"]
