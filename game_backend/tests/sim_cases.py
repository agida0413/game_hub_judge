"""시험용 사건 묶음 — 기준 사건 + 기능을 골고루 켠 사건 (시뮬레이션 · 성질 시험이 같이 쓴다)

  dawn-store-test  시간제 조사 · 면담 · 소환 · 위법 수집 · 독립 출처 · 사라지는 흔적 · 배심 · 딜레마 (fixtures/cataclysm_case.json)
  sim-simple       단순 흐름 조사 (실시간 제한 · 도구 · 심어 둔 가짜 · 면담 없음 · 증인 전원 출석)
  sim-testimony    증언 · 거짓 · 대질 · 숨은 진범 반전 (푸딩 사건에 붙임)
  sim-horror       증언 데이터가 없는 예전 사건 + 공포 — 증인석에 세우면 AI 가 증언을 만든다
"""
import json
from pathlib import Path

from makgan_contract.catalog import content_of
from makgan_contract.models import Case
from makgan_contract.seeds import load_seed_cases, seed_case

from tests.test_court import case_with_testimony

FIXTURE = Path(__file__).parent / "fixtures" / "cataclysm_case.json"


def _cataclysm() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def sim_cases() -> list:
    out = list(load_seed_cases())
    out.append(Case.model_validate(_cataclysm()))
    simple = _cataclysm()
    simple["id"] = "sim-simple"
    inv = simple["investigation"]
    inv["hours"], inv["interviews"], inv["timeLimitSec"] = 0, [], 600
    for loc in inv["locations"]:
        loc.pop("locked", None)
        for c in loc["clues"]:
            c.pop("expires", None)
            c["unlocks"] = [u for u in c.get("unlocks", []) if u.startswith("L")]   # 면담이 없으니 질문은 열 수 없다
            if c["id"] == "C6":
                c.update({"planted": True, "tell": "영수증 뒷면에 지문이 하나도 없다", "tool": "look", "acquire": []})
    out.append(Case.model_validate(simple))
    tw = content_of(case_with_testimony())
    tw["id"] = "sim-testimony"
    out.append(Case.model_validate(tw))
    horror = content_of(seed_case("piano"))
    horror.update({"id": "sim-horror", "tone": "horror", "difficulty": 4})
    out.append(Case.model_validate(horror))
    return out


CASES = {c.id: c for c in sim_cases()}
