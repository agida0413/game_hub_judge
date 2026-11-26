"""
카탈로그 계약 — 배치 서비스(쓰기)와 게임 서버(읽기) 사이의 약속

데이터 소유권
  case-batch 서비스만 카탈로그 테이블을 만들고(마이그레이션) 쓴다.
  game-backend 는 아래 '게임용 뷰' 두 개만 읽기 전용 계정으로 SELECT 한다 → 배치 쪽이 테이블을 바꿔도 뷰 모양만 지키면 된다.

  catalog_game_cases (published · archived 사건만)
    id text · status text · source text · summary jsonb · content jsonb · difficulty smallint
    publish_date date · published_at timestamptz
  catalog_game_media
    id text · mime text · data bytea(storage=db 일 때) · storage text(db | s3) · object_key text(storage=s3 일 때)

미디어 파일 저장 위치 (media_assets.storage)
  db  파일 바이트를 DB 에 (로컬 · 소규모)
  s3  S3 버킷(MEDIA_S3_BUCKET)의 object_key — 배치 서비스가 올리고, 게임 서버는 읽어서 /api/media/{id} 로 내보낸다
      키 규칙: media_object_key() — 두 서비스가 같은 규칙을 쓰도록 여기서만 정의
"""
import hashlib
import json
from enum import Enum

from makgan_contract.models import Case

GAME_CASES_VIEW = "catalog_game_cases"
GAME_MEDIA_VIEW = "catalog_game_media"
GAME_CAST_VIEW = "catalog_game_cast"         # role text · mood text · src text  (고정 배역 캐릭터 이미지)

# 캐릭터 이미지 (반실사, 투명 배경) — 화면은 대사의 표정에 맞는 것을 고르고, 없으면 neutral, 그것도 없으면 SVG
CAST_ROLES = ("judge", "prosecution", "defense")                                    # 사건마다 같은 고정 배역
CAST_MOODS = ("neutral", "stern", "smug", "shaken", "surprised", "point")           # point = 손가락으로 가리키기
WITNESS_MOODS = ("neutral", "shaken", "surprised")


class CaseStatus(str, Enum):
    DRAFT = "draft"            # 생성 · 등록됨, 게임에 안 보임
    APPROVED = "approved"      # 검수 통과 → 발행 대기열
    SCHEDULED = "scheduled"    # 발행 예약 — 잠금 상태로 목록에 보임, published_at 에 자동 공개
    PUBLISHED = "published"    # published_at 부터 공개
    ARCHIVED = "archived"      # 목록에서 내림 (진행 중 재판은 유지)
    REJECTED = "rejected"      # 검증 실패 · 반려


class CaseSource(str, Enum):
    SEED = "seed"              # 계약 패키지의 기준 사건
    MANUAL = "manual"          # 관리자가 등록
    BATCH = "batch"            # 일 배치가 생성


META_FIELDS = {"published_at", "daily_date", "source"}


def apply_people(content: dict, people: list) -> list:
    """personId 가 있는 인물에 라이브러리의 표정 이미지 · 초상을 붙인다 → 연결한 인물 ID 목록 (그 자리에서 수정)"""
    by_id = {p["id"]: p for p in people}
    linked = []
    for ch in content.get("characters", []):
        person = by_id.get(ch.get("personId") or "")
        if not person:
            continue
        if person.get("sprites"):
            ch["sprites"] = dict(person["sprites"])
        if person.get("portrait"):
            ch["portrait"] = dict(person["portrait"])
        linked.append(ch["id"])
    return linked


def people_brief(people: list) -> str:
    """생성기 프롬프트용 한 줄 목록 — id · 성별 · 나이 · 직업 · 어울리는 배역"""
    g = {"male": "남", "female": "여"}
    return "\n".join(f"{p['id']} | {g.get(p['gender'], '?')} {p['age']}세 | {p['occupation']} | {', '.join(p.get('tags', []))}"
                     for p in people)


def content_of(case: Case) -> dict:
    """DB 에 저장할 게임 내용 (카탈로그 메타 제외)"""
    return case.model_dump(by_alias=True, mode="json", exclude_none=True, exclude=META_FIELDS)


def summary_of(case: Case) -> dict:
    """목록용 요약 (메타는 조회 때 열에서 채운다)"""
    s = case.summary_view()
    for k in ("publishedAt", "dailyDate", "source"):
        s.pop(k, None)
    return s


def hash_content(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def media_url(asset_id: str) -> str:
    return f"/api/media/{asset_id}"


MEDIA_KEY_PREFIX = "media/"


def media_object_key(asset_id: str) -> str:
    """S3 객체 키 — media/ab/abcdef… (앞 두 글자로 나눠 목록 · 수명 주기 관리가 쉽게)"""
    return f"{MEDIA_KEY_PREFIX}{asset_id[:2]}/{asset_id}"


def _media_items(content: dict):
    if content.get("cover"):
        yield content["cover"]
    yield from content.get("gallery", [])
    for e in content.get("evidence", []):
        if e.get("media"):
            yield e["media"]


def asset_id_of(src) -> str:
    return src.rsplit("/", 1)[1] if src and src.startswith(media_url("")) else ""


def referenced_assets(content: dict) -> list:
    """사건이 쓰는 미디어 파일 ID (src · CCTV 키프레임 · 인물 표정 이미지)"""
    srcs = []
    for m in _media_items(content):
        srcs += [m.get("src")] + [f.get("src") for f in m.get("frames") or []]
    for c in content.get("characters", []):
        srcs += list((c.get("sprites") or {}).values())
    srcs += [v for k, v in (content.get("music") or {}).items() if k != "model"]   # 사건 전용 배경음
    for loc in (content.get("investigation") or {}).get("locations", []):         # 공포 연출 (비친 형체 · 끝 장면)
        srcs.append(((loc.get("photo") or {}).get("apparition") or {}).get("src"))
    srcs.append(((content.get("behind") or {}).get("unexplained") or {}).get("image"))
    return list(dict.fromkeys(a for a in map(asset_id_of, srcs) if a))


def without_generated_media(content: dict) -> dict:
    """
    생성 · 첨부한 미디어를 떼고 일러스트로 — 미디어 파일 저장소가 없는 환경(로컬 · 테스트)에서 기준 사건을 쓸 때
    조사 포인트도 일러스트 좌표(sceneHotspots)로 되돌린다
    """
    c = json.loads(json.dumps(content))
    for m in _media_items(c):
        original = (m.get("generated") or {}).get("sceneHotspots")
        if original:
            m["hotspots"] = original
        for k in ("src", "frames", "generated"):
            m.pop(k, None)
    for ch in c.get("characters", []):
        ch.pop("sprites", None)
    c.pop("music", None)
    for loc in (c.get("investigation") or {}).get("locations", []):
        (loc.get("photo") or {}).pop("apparition", None)
    ((c.get("behind") or {}).get("unexplained") or {}).pop("image", None)
    return c


def strip_media(content: dict) -> dict:
    """미디어 필드(src · hotspots · 생성 정보)를 뺀 게임 내용 — '미디어만 바뀌었는가' 비교용"""
    def clean(m):
        if isinstance(m, dict):
            # apparition: 공포 사건 현장 사진의 '비친 형체' 변형본 — 미디어 (기존 사건에 나중에 붙인다)
            return {k: v for k, v in m.items() if k not in ("src", "hotspots", "frames", "generated", "poster", "apparition")}
        return m
    c = json.loads(json.dumps(content))
    c.pop("music", None)                       # 사건 전용 배경음도 미디어
    for ch in c.get("characters", []):          # 인물 표정 이미지 · 라이브러리 연결 · 초상도 미디어
        for k in ("sprites", "personId", "portrait"):
            ch.pop(k, None)
    if c.get("cover"):
        c["cover"] = clean(c["cover"])
    c["gallery"] = [clean(g) for g in c.get("gallery", [])]
    for e in c.get("evidence", []):
        if e.get("media"):
            e["media"] = clean(e["media"])
    for loc in (c.get("investigation") or {}).get("locations", []):   # 조사 장소 사진도 미디어
        if loc.get("photo"):
            loc["photo"] = clean(loc["photo"])
    if c.get("behind"):
        c["behind"]["images"] = [clean(m) for m in c["behind"].get("images", [])]
        c["behind"].pop("unexplained", None)     # 공포 사건의 설명되지 않는 끝 장면 — 음악처럼 나중에 붙이는 연출
    return c
