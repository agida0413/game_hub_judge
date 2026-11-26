"""
생성기 수선 함수의 성질 시험 (DB · LLM 없음) — 모델이 내는 '엉뚱한 JSON' 을 무작위로 만들어 넣는다

  normalize (repair.repair_all 포함)  어떤 dict 가 와도 예외 없이 끝나고, 결과는 계약 모델로 읽히거나(형식 오류 목록) 둘 중 하나.
                                      예전엔 목록 · 객체가 ID 자리에 오면 set · dict 조회에서 TypeError → 사건 생성 시도가 통째로 날아갔다
                                      (LLM 호출 비용은 이미 쓴 뒤). 올바른 예시는 두 번 고쳐도 그대로 (멱등)
  parse_json · balance_json · json_error  잘리거나 괄호가 틀린 응답에도 예외 없이 dict · {} · 설명
  legal.scan_terms · scrub_real_names     어떤 모양의 사건에도 죽지 않고, 바꾼 뒤 다시 훑으면 바꾼 이름이 남지 않음
"""
import copy
import json
import math
import os
import random

import pytest

from makgan_contract.catalog import content_of
from makgan_contract.seeds import load_seed_cases, story_example
from makgan_contract.validation import parse_case

N = int(os.getenv("PROPS_N", "40"))     # 깊게 볼 때 PROPS_N=1000
JUNK = [None, "", "abc", -1, 0, 1, 7, 999, 2.5, float("nan"), float("inf"), [], {}, ["x"], [["E1"]], {"x": 1},
        True, False, "E99", "T1", "w-x:T9", "왼쪽 위", {"id": ["C1"]}, [{"id": {"a": 1}}]]


def _paths(o, path=()):
    if isinstance(o, dict):
        for k, v in o.items():
            yield path + (k,), v
            yield from _paths(v, path + (k,))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield path + (i,), v
            yield from _paths(v, path + (i,))


def mutate(raw: dict, r: random.Random, n: int, grow: bool = True) -> dict:
    d = copy.deepcopy(raw)
    for _ in range(n):
        paths = [p for p, _ in _paths(d)]
        if not paths:
            break
        p = r.choice(paths)
        parent = d
        for k in p[:-1]:
            parent = parent[k]
        k = p[-1]
        op = r.random()
        if op < 0.55:
            parent[k] = copy.deepcopy(r.choice(JUNK))
        elif op < 0.7 and isinstance(parent, dict):
            parent.pop(k, None)
        elif op < 0.85 and isinstance(parent[k], list) and parent[k]:
            parent[k].append(copy.deepcopy(r.choice(parent[k])))
        elif grow and isinstance(parent[k], str):
            parent[k] = parent[k] * r.randint(2, 30)
    return d


def sources():
    out = [("story-example", story_example())]
    out += [(c.id, json.loads(json.dumps(content_of(c), ensure_ascii=False))) for c in load_seed_cases()]
    return out


@pytest.mark.parametrize("name,raw", sources(), ids=[n for n, _ in sources()])
def test_normalize_never_crashes_on_model_junk(name, raw):
    from batch_app.generator import normalize
    r = random.Random(f"normalize:{name}")
    parsed = 0
    for i in range(N):
        bad = mutate(raw, r, r.randint(1, 8))
        try:
            normalize(bad, allow_hell=bool(i % 2))
        except Exception as e:  # noqa: BLE001
            pytest.fail(f"{name} #{i}: normalize 가 죽음 {type(e).__name__}: {e}")
        case, report = parse_case(json.loads(json.dumps(bad, ensure_ascii=False, default=str)))
        assert case is not None or report.errors
        parsed += case is not None
        # 정리된 결과의 바닥 — 난이도 범위 · 조사 포인트 반경
        assert 1 <= bad["difficulty"] <= (5 if i % 2 else 4)
        inv = bad.get("investigation")
        if isinstance(inv, dict):
            for loc in inv.get("locations") or []:
                for s in (loc.get("photo") or {}).get("hotspots") or []:
                    assert isinstance(s.get("r"), int) and 1 <= s["r"] <= 10
                    assert all(isinstance(s[k], float) and math.isfinite(s[k]) for k in ("x", "y"))
    assert parsed, "수선 뒤 한 번도 사건으로 읽히지 않으면 수선이 제 역할을 못 한다"


def test_normalize_is_idempotent_on_good_example():
    from batch_app.generator import normalize
    once = copy.deepcopy(story_example())
    normalize(once)
    twice = copy.deepcopy(once)
    normalize(twice)
    assert twice == once
    case, report = parse_case(once)
    assert case is not None and report.ok, report.errors


@pytest.mark.parametrize("kind", ["truncate", "brackets", "fence", "prose", "garbage"])
def test_json_helpers_never_crash(kind):
    from batch_app.generator import balance_json, json_error, parse_json
    text = json.dumps(story_example(), ensure_ascii=False, indent=1)
    r = random.Random(f"json:{kind}")
    for _ in range(12):
        t = text
        if kind == "truncate":
            t = t[: r.randint(0, len(t))]
        elif kind == "brackets":
            for _ in range(r.randint(1, 3)):
                i = r.randrange(len(t))
                t = t[:i] + r.choice(["}", "]", "", "}}", "{"]) + t[i + 1:]
        elif kind == "fence":
            t = "```json\n" + t[: r.randint(0, len(t))] + r.choice(["\n```", "", "```"])
        elif kind == "prose":
            t = r.choice(["다음은 사건입니다:\n", "", "{ 잘린 "]) + t[: r.randint(0, 200)]
        else:
            t = "".join(r.choice('{}[]":,ab \n\\') for _ in range(r.randint(0, 300)))
        d = parse_json(t)
        assert isinstance(d, (dict, list, str, int, float, bool)) or d is None
        balance_json(t)
        err = json_error(t)
        assert err is None or isinstance(err, str)
    assert parse_json(text) == story_example()


def test_parse_json_open_brace_without_close():
    """잘린 응답에 '{' 만 있고 '}' 가 없으면 — 예전엔 rindex 가 ValueError (사건 생성 시도 전체가 실패)"""
    from batch_app.generator import json_error, parse_json
    for t in ('설명 {"id": "a", "title": "잘림', '{', 'x { "a": [1, 2'):
        assert isinstance(parse_json(t), dict)
        assert isinstance(json_error(t), str)


@pytest.mark.parametrize("name,raw", sources()[:3], ids=[n for n, _ in sources()[:3]])   # 낱말 검사는 느려서 세 사건만
def test_legal_scan_and_scrub_are_total(name, raw):
    from batch_app.legal import scan_terms, scrub_real_names
    r = random.Random(f"legal:{name}")
    plant = ["청송고택", "KBN 기자", "리*오브레전드", "강남구의 한 카페", "해운대에서"]
    for _ in range(5):
        bad = mutate(raw, r, r.randint(0, 5), grow=False)
        texts = [(p, v) for p, v in _paths(bad) if isinstance(v, str) and p and p[-1] in ("summary", "description", "text")]
        if texts:
            p, v = r.choice(texts)
            parent = bad
            for k in p[:-1]:
                parent = parent[k]
            parent[p[-1]] = v + " " + r.choice(plant)
        renamed, people = scrub_real_names(bad)
        blocks, regions = scan_terms(bad)
        left = {t for _, t, _ in blocks} & {a for a, _ in renamed}
        assert not left, f"바꾼 이름이 남음 {left}"
