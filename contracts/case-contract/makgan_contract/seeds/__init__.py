"""
기준 사건 (시드) — 저장소에 함께 배포되는 사건 JSON + 생성 미디어 목록

  cases/*.json         사건 내용. 생성 이미지가 있으면 src(/api/media/…) · 옮긴 조사 포인트까지 들어 있다
  media_manifest.json  그 이미지들의 S3 위치 (배치 서비스 media export-seeds 가 만든다)

  배치 서비스: 카탈로그 DB 에 넣고 배포 때 갱신 (migrate --seed). S3 가 있으면 이미지 목록도 등록
  게임 서버 · 테스트: DB · S3 없이 쓸 때는 with_media=False → 일러스트로
"""
import json
from pathlib import Path
from typing import List

from makgan_contract.catalog import without_generated_media
from makgan_contract.models import Case

SEED_DIR = Path(__file__).resolve().parent / "cases"
MANIFEST = Path(__file__).resolve().parent / "media_manifest.json"
CAST = Path(__file__).resolve().parent / "cast.json"
PEOPLE = Path(__file__).resolve().parent / "people.json"


def load_seed_cases(directory: Path = SEED_DIR, *, with_media: bool = False) -> List[Case]:
    cases, seen = [], set()
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        case = Case.model_validate(data if with_media else without_generated_media(data))
        if case.id in seen:
            raise ValueError(f"시드 사건 ID 중복: {case.id} ({path.name})")
        seen.add(case.id)
        cases.append(case)
    return cases


def seed_case(case_id: str, *, with_media: bool = False) -> Case:
    """테스트 · 도구용: 시드 사건 하나 (기본: 일러스트)"""
    return next(c for c in load_seed_cases(with_media=with_media) if c.id == case_id)


def load_cast(path: Path = CAST) -> dict:
    """{role: {mood: src}} — 고정 배역(재판장 · 검사 · 변호인) 캐릭터 이미지. 없으면 빈 dict"""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def load_people(path: Path = PEOPLE) -> List[dict]:
    """인물 라이브러리 [{id, gender, age, occupation, tags, appearance, portrait, sprites{neutral,shaken,surprised}}]
    증인 얼굴을 사건마다 그리지 않고 여기서 골라 쓴다 (공식 · 사용자 사건 공통)"""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def load_media_manifest(path: Path = MANIFEST) -> List[dict]:
    """[{id, mime, kind, width, height, bytes, caseId, objectKey, target}] — 없으면 빈 목록"""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


JUDGES = Path(__file__).resolve().parent / "judges.json"


def load_judges(path: Path = JUDGES) -> List[dict]:
    """재판장 명단 [{id, name, title, intro, traits, speech, likes, dislikes, appearance, portrait}] — 재판마다 한 명을 배정한다
    traits 는 플레이어에게 보이는 성향, likes · dislikes 는 판정에만 쓰는 숨은 선호 (화면에 내보내지 않는다)"""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def judge_public(j: dict) -> dict:
    out = {k: j.get(k) for k in ("id", "name", "title", "age", "intro", "traits", "portrait")}
    # 목소리(이의 인정 · 기각) 고르기용 — 외모 설명에서 성별만
    out["gender"] = "f" if "female" in (j.get("appearance") or "").lower() else "m"
    return out


EXAMPLES = Path(__file__).resolve().parent / "examples"


def story_example() -> dict:
    """사건 생성기의 형식 예시 — 지금 형식(시네마틱 · 현장 사진 조사 · 사건의 진실) 사건 하나, 이미지 주소는 뺀 것"""
    return json.loads((EXAMPLES / "story.json").read_text(encoding="utf-8"))
