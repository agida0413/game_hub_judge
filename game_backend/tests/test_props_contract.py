"""
사건 계약 검증의 성질 시험 — 기준 사건을 무작위로 망가뜨려도 validate_case 가 죽지 않고 '오류 목록'으로 답하는지,
공개 화면(public_view)이 어떤 사건에서도 숨은 정보를 내보내지 않는지
"""
import copy
import json
import os
import random

import pytest

from makgan_contract.catalog import content_of
from makgan_contract.validation import parse_case, validate_case

from tests.sim_cases import CASES

SECRET_KEYS = {"keywords", "contradiction", "opponentLines", "truth", "behind", "twist", "secrets", "knowledge",
               "claims", "hotspots", "dilemma", "lie", "contradictedBy", "testimony"}


def _paths(o, path=()):
    if isinstance(o, dict):
        for k, v in o.items():
            yield path + (k,), v
            yield from _paths(v, path + (k,))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield path + (i,), v
            yield from _paths(v, path + (i,))


JUNK = [None, "", "abc", -1, 0, 1, 999, 3.5, float("nan"), [], {}, ["x"], {"x": 1}, True, "E99", "T1", "w-x:T9"]


def mutate(raw: dict, r: random.Random, n: int) -> dict:
    d = copy.deepcopy(raw)
    for _ in range(n):
        paths = [p for p, _ in _paths(d)]
        p = r.choice(paths)
        parent = d
        for k in p[:-1]:
            parent = parent[k]
        k = p[-1]
        op = r.random()
        if op < 0.5:
            parent[k] = r.choice(JUNK)
        elif op < 0.7 and isinstance(parent, dict):
            parent.pop(k, None)
        elif op < 0.85 and isinstance(parent[k], list) and parent[k]:
            parent[k].append(copy.deepcopy(r.choice(parent[k])))              # 중복 항목
        elif isinstance(parent[k], str):
            parent[k] = parent[k] * r.randint(2, 50)                          # 지나치게 긴 글
    return d


@pytest.mark.parametrize("case", list(CASES.values()), ids=lambda c: c.id)
def test_validation_never_crashes_on_mangled_cases(case):
    raw = json.loads(json.dumps(content_of(case), ensure_ascii=False))
    r = random.Random(f"mangle:{case.id}")
    parsed = 0
    for _ in range(int(os.getenv("PROPS_N", "60"))):
        bad = mutate(raw, r, r.randint(1, 6))
        c, report = parse_case(bad)                     # 형식 오류면 None + 오류 목록 — 예외는 안 된다
        assert c is not None or report.errors
        if c is not None:
            parsed += 1
            again = validate_case(c)
            assert again.errors == report.errors, "같은 사건이면 같은 검증 결과"
            pub = c.public_view()
            leaked = {k for p, _ in _paths(pub) for k in p if isinstance(k, str)} & SECRET_KEYS
            assert not leaked - {"hotspots"}, f"공개 화면에 숨은 키 {leaked}"
    assert parsed > 10, "망가뜨린 사건이 거의 다 형식에서 걸리면 의미 있는 검증 경로를 밟지 못한다"


def test_hotspot_junk_is_an_error_not_a_crash():
    raw = content_of(CASES["sim-simple"])
    for junk in ("왼쪽 위", None, float("nan"), "50%", ["x"]):
        bad = copy.deepcopy(raw)
        bad["investigation"]["locations"][0]["photo"]["hotspots"][0]["x"] = junk
        c, report = parse_case(bad)
        assert c is not None and any("좌표" in e for e in report.errors), (junk, report.errors)
    bad = copy.deepcopy(raw)
    bad["investigation"]["locations"][0]["photo"]["hotspots"].append("C9 오른쪽 아래")
    c, report = parse_case(bad)
    assert c is not None and any("형식이 아님" in e for e in report.errors)


def test_seed_and_sim_cases_are_valid():
    """시뮬레이션이 쓰는 시험용 사건도 계약상 올바른 사건 (엉터리 사건으로 게임 규칙을 시험하면 거짓 경보가 난다)"""
    for case in CASES.values():
        report = validate_case(case)
        allowed = ("공개 증거가", "처음부터 주어지는", "숨겨진 단서")   # 단순 흐름 시험 사건은 단서 수를 줄였다
        bad = [e for e in report.errors if not e.startswith(allowed) and not any(a in e for a in allowed)]
        assert not bad, f"{case.id}: {bad}"
