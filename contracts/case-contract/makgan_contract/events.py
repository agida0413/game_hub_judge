"""
카탈로그 이벤트 — 배치 서비스 → (Redis Pub/Sub) → 게임 서버

  채널  makgan:catalog
  내용  {"type": "case.published" | "case.updated" | "case.archived" | "media.updated", "caseId": "...", "at": ISO}

게임 서버는 받으면 그 사건의 캐시를 비운다 → 새 사건 · 새 이미지가 즉시 보인다.
Pub/Sub 은 '최대 한 번' 전달이라 유실될 수 있다 → 게임 서버의 캐시 TTL(CASE_CACHE_SEC)이 최종 보장 (이벤트는 지연을 줄이는 최적화).
"""
import json
from datetime import datetime, timezone
from typing import Optional

CHANNEL = "makgan:catalog"
CASE_PUBLISHED = "case.published"
CASE_UPDATED = "case.updated"
CASE_ARCHIVED = "case.archived"
MEDIA_UPDATED = "media.updated"
CAST_UPDATED = "cast.updated"               # 고정 배역 캐릭터 이미지가 바뀜 (caseId 없음)
TYPES = {CASE_PUBLISHED, CASE_UPDATED, CASE_ARCHIVED, MEDIA_UPDATED, CAST_UPDATED}


def make_event(kind: str, case_id: Optional[str] = None) -> str:
    if kind not in TYPES:
        raise ValueError(f"알 수 없는 이벤트: {kind}")
    return json.dumps({"type": kind, "caseId": case_id,
                       "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, ensure_ascii=False)


def parse_event(raw) -> Optional[dict]:
    try:
        data = json.loads(raw)
        return data if data.get("type") in TYPES else None
    except (TypeError, ValueError):
        return None
