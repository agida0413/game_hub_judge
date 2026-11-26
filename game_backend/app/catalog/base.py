"""
사건 카탈로그 (읽기 전용) — 게임 서버가 사건 목록 · 상세 · 오늘의 사건 · 미디어를 읽는 곳

쓰기는 사건 배치 서비스(case-batch)만 한다. 게임 서버는
  - 운영: 배치 서비스가 공개한 게임용 뷰(catalog_game_cases · catalog_game_media)를 읽기 전용 계정으로 SELECT
  - 개발 · 테스트: 계약 패키지의 기준 사건을 메모리에 (DB 없음)
배치 서비스의 이벤트(발행 · 보관 · 미디어 변경)를 받으면 캐시를 비운다 (app/catalog/events.py).
"""
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional, Tuple

from fastapi.encoders import jsonable_encoder

from makgan_contract.models import Case


def json_bytes(obj) -> bytes:
    """FastAPI 가 dict 를 JSON 으로 내보내는 것과 바이트까지 같은 직렬화 (JSONResponse.render)"""
    return json.dumps(jsonable_encoder(obj), ensure_ascii=False, allow_nan=False, indent=None,
                      separators=(",", ":")).encode("utf-8")


@dataclass
class GameCase:
    """게임용 뷰 한 줄"""
    id: str
    status: str                      # scheduled | published | archived
    source: str
    case: Case
    publish_date: Optional[date]
    published_at: Optional[datetime]
    public_bytes: Optional[bytes] = field(default=None, repr=False, compare=False)   # 상세 응답 바이트(행 캐시와 함께 사라짐)

    @property
    def locked(self) -> bool:
        return self.status == "scheduled"

    def early_visible(self) -> bool:
        """미리 보기 계정에게 열리는 사건 — 공개 예약 · 점검 중(9999년 예약) · 보관까지 모두"""
        return self.status in ("scheduled", "published", "archived")

    def visible(self, now: datetime, include_archived: bool, early: bool = False) -> bool:
        if early and self.early_visible():
            return True
        if self.published_at is None or self.published_at > now:
            return False                                     # 발행 예약 — 그 시각 전에는 숨김
        return self.status == "published" or (include_archived and self.status == "archived")

    def with_meta(self) -> Case:
        return self.case.model_copy(update={
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "daily_date": self.publish_date.isoformat() if self.publish_date else None,
            "source": self.source,
        })

    def list_item(self) -> dict:
        """목록용 요약 (summary + 메타 필드). 잠금 사건에는 locked · opensAt 추가"""
        item = {**self.case.summary_view(),
                "publishedAt": self.published_at.isoformat() if self.published_at else None,
                "dailyDate": self.publish_date.isoformat() if self.publish_date else None,
                "source": self.source}
        if self.locked:
            item["locked"] = True
            item["opensAt"] = self.published_at.isoformat() if self.published_at else None
        return item


class CaseCatalog(ABC):
    name = "base"

    async def init(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def ping(self) -> bool:
        """DB 연결"""
        return True

    async def ready(self) -> bool:
        """게임용 뷰를 읽을 수 있는가 (배치 서비스의 마이그레이션이 끝났는가) — 준비 전에는 트래픽을 받지 않는다"""
        return True

    def invalidate(self, case_id: Optional[str] = None) -> None:
        """캐시 비우기 (배치 서비스 이벤트를 받았을 때)"""

    @abstractmethod
    async def list_public(self, now: datetime, *, limit: int = 50, offset: int = 0) -> Tuple[List[dict], int]:
        """목록에 보일 사건 요약 (published 이고 published_at <= now). 최근 발행 → 쉬운 순"""

    @abstractmethod
    async def get_public(self, case_id: str, now: datetime, *, include_archived: bool = True,
                         early: bool = False) -> Optional[Case]:
        """상세 · 재판용. 보관된 사건은 이어 보기만 (include_archived)"""

    async def public_json(self, case_id: str, now: datetime) -> Optional[bytes]:
        """사건 상세 응답 바이트 (공개 아니면 None) — 기본 구현은 매번 만든다"""
        case = await self.get_public(case_id, now)
        return json_bytes(case.public_view()) if case else None

    @abstractmethod
    async def daily(self, day: date, now: datetime) -> Optional[Case]:
        """그날의 '오늘의 사건'"""

    @abstractmethod
    async def get_asset(self, asset_id: str) -> Optional[Tuple[str, bytes]]:
        """(mime, 바이트)"""

    async def cast(self) -> dict:
        """고정 배역 캐릭터 이미지 {role: {mood: src}} — 없으면 빈 dict (화면은 SVG 인물로)"""
        return {}
