"""
가짜 AI — 개발 · 시험에서 실제 LLM 을 부르지 않고 배치를 끝까지 돌린다 (GAME_LLM=fake)

  FakeCaseGenerator   최후의 변론 사건 — 기준 사건(pudding)을 바꿔 쓴 것 (실존 지명 · 상호는 가상 이름으로)
  default_responder   새 게임 글 — kind 로 고른다: search(사례 JSON) · room3(대사 JSON)
"""
import json
import re
from datetime import date
from typing import List, Optional

from batch_app.generator import CaseGenerator, GeneratedCase

# 법적 검토 금칙어에 걸리는 예전 시드의 실존 이름 → 가상 이름 (tests/test_batch.py new_case 와 같은 목록)
_FICTION = (("GS25", "해담마트"), ("마포구", "해담구"), ("성수동", "하늬동"), ("성남시", "하늬시"), ("분당구", "하늬구"),
            ("당근마켓", "중고장터"), ("인스타그램", "사진 앱"), ("CU", "편의점"))


class FakeCaseGenerator(CaseGenerator):
    name = "fake"

    def __init__(self, base: str = "pudding"):
        self.base, self.calls = base, 0

    async def generate(self, *, target_date: date, recent: List[str], feedback: List[str],
                       hint_override: Optional[str] = None) -> GeneratedCase:
        from makgan_contract.catalog import content_of
        from makgan_contract.seeds import seed_case
        self.calls += 1
        c = content_of(seed_case(self.base))
        c["id"], c["title"] = f"fake-{target_date:%m%d}-{self.calls}", f"가짜 사건 {self.calls}"
        raw = json.dumps(c, ensure_ascii=False)
        for real, fake in _FICTION:
            raw = raw.replace(real, fake)
        return GeneratedCase(content=json.loads(raw), meta={"model": "fake-case", "ms": 0, "outputTokens": 0})


SEARCH_FAKES = [
    {
        "q": ["비 오는 날 준비물", "휴대용 의자 무게", "밤 기온 확인", "텐트 혼자 치는 법", "모닥불 끄는 법", "아침 라면 끓이기"],
        "key": 4, "ans": {"label": "첫 캠핑", "icon": "Tent"},
        "wrong": [{"label": "등산", "icon": "Leaf", "kill": 3}, {"label": "소풍", "icon": "Salad", "kill": 3},
                  {"label": "차박", "icon": "Car", "kill": 4}],
        "line": "이 사람은 혼자 떠나는 첫 캠핑을 앞두고 있습니다.", "ep": "근육통 빨리 푸는 법",
        "fx": {"2": {"hes": "짐 줄이"}},
    },
    {
        "q": ["바닥 미끄럼 방지 매트", "전선 정리 덮개", "밤에 우는 소리 달래기", "사료 바꾸는 시기", "산책 줄 길이", "동물병원 첫 방문"],
        "key": 4, "ans": {"label": "강아지 입양", "icon": "PawPrint"},
        "wrong": [{"label": "아기 맞이", "icon": "Baby", "kill": 4}, {"label": "이사", "icon": "Truck", "kill": 3},
                  {"label": "집 수리", "icon": "Wrench", "kill": 3}],
        "line": "이 사람은 내일 강아지를 데려옵니다.", "ep": "강아지 이름 짓기",
        "note": {"at": 2, "from": "언니", "text": "준비는 잘 돼 가?"},
    },
]


def _room_lines(prompt: str) -> dict:
    m = re.search(r"SLOTS=(\[.*\])", prompt)
    slots = json.loads(m.group(1)) if m else []
    say = {
        "ga": lambda n, v: f"{n} {'안 됨' if v == '안 돼' else '애매함'}ㅋㅋ",
        "da": lambda n, v: f"{n} {'어려워요' if v == '안 돼' else '조금 고민돼요'}.",
        "ra": lambda n, v: f"{n}... {'힘들어' if v == '안 돼' else '좀 그래'} ㅠㅠ",
        "sa": lambda n, v: f"{n} {'패스' if v == '안 돼' else '글쎄'}~!",
    }
    lines = {}
    for s in slots:
        n = s["names"][0] if s.get("names") else "그건"
        lines[s["key"]] = say[s["who"]](n, s.get("verdict"))
    return {"title": "가짜 번개", "lines": lines}


def default_responder(system: str, prompt: str, kind: str, n: int) -> str:
    if kind == "search":
        return json.dumps(SEARCH_FAKES[(n - 1) % len(SEARCH_FAKES)], ensure_ascii=False)
    if kind == "room3":
        return json.dumps(_room_lines(prompt), ensure_ascii=False)
    return "{}"
