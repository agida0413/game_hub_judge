"""
사건 자동 생성 고도화 — 지난 자동 생성에서 실패했던 것들의 회귀 테스트

  JSON 괄호 짝 · 잘린 출력 → balance_json / parse_json 후보 고르기
  형식 실수(설명 누락 · 1글자 별칭 · 겹친 별칭 · 조사 포인트 어긋남 · 물음표 증언 · 경찰 기록 0개 …) → normalize(repair)
  실존 이름(청송 · KBN · 리*오브레전드 · 오세훈) → scrub_real_names · 재시도 피드백
  사진: 비전 모델 라벨 매칭 · 현장 사진 조사 포인트 재시도 · 일부만 찾은 포인트 보존
  재미 · 다양성: 사건 구조 고르기 · 최근 유형/톤 피하기 · 미끼(planted) · 해결 경로
"""
import copy
import json
from datetime import date

import pytest

from makgan_contract.seeds import story_example
from makgan_contract.validation import parse_case


def example() -> dict:
    return copy.deepcopy(story_example())


# ----------------------------------------------------------------------------- JSON
def test_balance_json_fixes_brackets_truncation_and_newlines():
    from batch_app.generator import balance_json
    assert json.loads(balance_json('{"a": [1, 2}, "b": 3}')) == {"a": [1, 2], "b": 3}          # ] 가 모자람
    assert json.loads(balance_json('{"a": {"b": 1}}}, "c": 2}')) == {"a": {"b": 1}, "c": 2}     # } 가 넘침 (맨 위가 일찍 닫힘)
    assert json.loads(balance_json('{"a": "줄\n바꿈", "b": [1, 2,'), strict=False) == {"a": "줄\n바꿈", "b": [1, 2]}   # 잘린 출력
    assert json.loads(balance_json('{"a": "끝나지 않은 문자열')) == {"a": "끝나지 않은 문자열"}
    assert json.loads(balance_json('{"a": [1, 2, ], }')) == {"a": [1, 2]}                       # 끝 쉼표


def test_parse_json_picks_the_most_case_like_repair():
    from batch_app.generator import parse_json
    raw = json.dumps(example(), ensure_ascii=False)
    broken = raw.replace('"facts": [', '"facts": [[', 1)            # 괄호 하나 더 열림 → 'Field required' 로 실패하던 꼴
    d = parse_json(broken)
    assert d.get("title") == example()["title"] and len(d.get("evidence", [])) == len(example()["evidence"])
    cut = raw[: int(len(raw) * 0.97)]                                 # max_tokens 에서 잘림
    d = parse_json(cut)
    assert d.get("title") == example()["title"] and d.get("evidence")


# ----------------------------------------------------------------------------- 형식 수선
def _damaged() -> dict:
    """지난 배치 로그 · 제보에서 나온 실수를 한 사건에 모두"""
    c = example()
    ev = {e["id"]: e for e in c["evidence"]}
    ev["E3"].pop("description")                                      # 설명 누락 → 'Field required'
    ev["E4"]["aliases"] = ["컵", "처방전", "POS 기록"]                  # 1글자 · 다른 증거(E1) 별칭과 겹침
    ev["E5"]["favors"] = "변호인"
    ev["E2"]["media"]["lines"] = [{"text": "박봉출 절도 전과 1회"}]       # report 인데 {text} 만 → 빈 칸으로 보이던 것
    ev["E7"].pop("media")                                            # media 없음
    loc = c["investigation"]["locations"][0]
    loc["photo"]["hotspots"] = loc["photo"]["hotspots"][:1]           # 조사 포인트 < 단서
    loc["photo"]["hotspots"][0]["x"] = 140                            # 좌표가 0~100 밖
    for lc in c["investigation"]["locations"]:
        for cl in lc["clues"]:
            cl["evidenceId"] = cl.get("evidenceId") or "E1"          # 모든 증거를 단서에 → 경찰 기록 0개
            cl["tool"] = "look"                                      # 숨겨진 단서 비율 미달
    c["investigation"]["locations"][2]["clues"][0]["id"] = "C1"       # 단서 ID 중복
    w = c["witnesses"][1]
    w["testimony"][0]["text"] = "제가 그 노인을 일부러 괴롭혔단 말이에요?"  # 물음표 증언
    w.pop("fallback")
    w.pop("persona")
    c["keywords"].pop("defense")
    c["sentences"].pop("notGuilty")
    c["relations"].append({"a": "bongchul", "b": "nobody", "label": "모름"})
    c["cinematic"][0]["media"] = "loc:L9"
    c["truth"].pop("title")
    c["id"] = "새벽 분유 사건"
    return c


def test_normalize_repairs_damaged_case_until_it_validates():
    from batch_app.generator import normalize
    raw = _damaged()
    before, rep = parse_case(raw)
    assert before is None or rep.errors                                # 고치기 전엔 통과 못 함
    c = copy.deepcopy(raw)
    normalize(c)
    case, report = parse_case(c)
    assert case is not None and report.ok, report.errors
    ev = {e.id: e for e in case.evidence}
    assert ev["E3"].description and ev["E5"].favors == "defense"
    assert "컵" not in ev["E4"].aliases and "POS 기록" not in ev["E4"].aliases and "처방전" in ev["E4"].aliases
    assert all(line.get("label") and line.get("value") for line in ev["E2"].media.model_extra["lines"])
    assert ev["E7"].media.type == "document"
    clue_ids = [cl.id for _, cl in case.investigation.clues()]
    assert len(clue_ids) == len(set(clue_ids))
    for loc in case.investigation.locations:
        spots = {s["id"]: s for s in loc.photo.hotspots}
        assert {cl.id for cl in loc.clues} <= set(spots) and all(0 <= s["x"] <= 100 for s in spots.values())
    assert sum(1 for _, cl in case.investigation.clues() if cl.tool != "look") * 2 >= len(clue_ids)
    t = case.witness("w-taehoon").testimony[0].text
    assert not t.endswith("?") and t.endswith(".")
    assert case.witness("w-taehoon").fallback and case.witness("w-taehoon").persona
    assert case.keywords["defense"] and case.sentences["notGuilty"]
    assert case.truth.title and case.cinematic[0].media == "cover" and case.id.startswith("case-")
    assert all(r.b != "nobody" for r in case.relations)


def test_statement_text_turns_questions_into_statements():
    from batch_app.repair import statement_text
    assert statement_text("제가 푸딩을 먹었단 말이에요?") == "제가 푸딩을 먹었습니다."
    assert statement_text("그날은 집에 있었어요?") == "그날은 집에 있었어요."
    assert statement_text("열한 시에 잤습니다.") == "열한 시에 잤습니다."


def test_planted_decoy_is_kept_once_and_never_breaks_a_lie():
    """미끼(심어 둔 가짜) — 어려움 이상에서 하나만. 법정에서 배제되므로 거짓을 깨는 근거 · 비밀을 여는 증거에서 뺀다"""
    from batch_app.generator import normalize
    c = example()
    c["difficulty"] = 3
    locs = c["investigation"]["locations"]
    locs[1]["clues"][0].update({"planted": True, "tell": "젖병에 지문이 하나도 없다"})           # E3
    locs[2]["clues"][0].update({"planted": True, "tell": "장부 잉크가 어제 산 펜"})                # 두 번째 미끼 → 빠짐
    w = next(x for x in c["witnesses"] if x["id"] == "w-bongchul")
    w["testimony"][1]["contradictedBy"] = ["E3", "E7"]
    normalize(c)
    case, report = parse_case(c)
    assert report.ok, report.errors
    planted = [cl for _, cl in case.investigation.clues() if cl.planted]
    assert [cl.evidence_id for cl in planted] == ["E3"]
    lie = case.witness("w-bongchul").testimony[1]
    assert lie.contradicted_by == ["E7"]
    assert all("E3" not in s.present for s in case.witness("w-bongchul").secrets)
    easy = example()
    easy["investigation"]["locations"][1]["clues"][0].update({"planted": True, "tell": "x"})
    normalize(easy)
    assert not any(cl.get("planted") for loc in easy["investigation"]["locations"] for cl in loc["clues"])   # 쉬운 사건엔 함정 없음


def test_validation_flags_unbreakable_and_single_path_lies():
    from makgan_contract.models import Case
    from makgan_contract.validation import validate_case
    c = example()
    c["difficulty"] = 3
    c["investigation"]["locations"][1]["clues"][0].update({"planted": True, "tell": "지문 없음"})   # E3 가짜
    w = next(x for x in c["witnesses"] if x["id"] == "w-bongchul")
    w["testimony"][1]["contradictedBy"] = ["E3"]
    rep = validate_case(Case.model_validate(c))
    assert any("심어 둔 가짜" in e for e in rep.errors)
    w["testimony"][1]["contradictedBy"] = ["E4"]                       # 현장 한 곳의 증거 하나뿐
    rep = validate_case(Case.model_validate(c))
    assert not rep.errors and any("깨는 길이 현장 한 곳뿐" in x for x in rep.warnings)
    from batch_app.repair import single_path_lies
    assert single_path_lies(c) == ["w-bongchul:T2"]


def test_example_models_two_paths_per_lie():
    """형식 예시가 지금 규칙을 보여 준다 — 증언 · 거짓마다 깨는 길 둘 · CCTV 증거 없음 · 생성 기록 없음"""
    from batch_app.repair import single_path_lies
    c = example()
    lies = [s for w in c["witnesses"] for s in w.get("testimony", []) if s.get("lie")]
    assert len(lies) >= 2 and all(len(s["contradictedBy"]) == 2 for s in lies)
    assert single_path_lies(c) == []
    raw = json.dumps(c, ensure_ascii=False)
    assert "generated" not in raw and "CCTV" not in c["evidence"][0]["name"]


# ----------------------------------------------------------------------------- 빈 칸 · 다른 모양
def test_empty_strings_and_list_shaped_fields_are_accepted():
    """모델이 빈 칸을 "" 로 채우거나 reactions 를 목록으로 보내도 통과 (예전엔 conflictsWith "" · evidenceId "" 가 검증 오류)"""
    from batch_app.generator import normalize
    c = example()
    for w in c["witnesses"]:
        w["reactions"] = [{"evidenceId": k, "text": v} for k, v in (w.get("reactions") or {}).items()]
        for s in w.get("testimony", []):
            s["conflictsWith"] = ""
    for loc in c["investigation"]["locations"]:
        for cl in loc["clues"]:
            cl["evidenceId"] = cl.get("evidenceId") or ""
    for e in c["evidence"]:
        e["media"].setdefault("variant", "")
        e["media"].setdefault("lines", [])
    c["twist"] = {"kind": "reversal", "culprit": "", "witnessId": "w-taehoon", "reveal": "x", "clue": "", "favors": ""}
    normalize(c)
    case, report = parse_case(c)
    assert report.ok, report.errors
    assert case.witness("w-taehoon").reactions and case.twist.favors == "defense"
    assert all(cl.evidence_id is None or cl.evidence_id.startswith("E") for _, cl in case.investigation.clues())


# ----------------------------------------------------------------------------- 실존 이름
def test_scrub_real_names_replaces_places_and_brands_but_reports_people():
    from batch_app.legal import scan_terms, scrub_real_names
    c = {"title": "청송고택의 속삭임", "location": "강남구 청솔동", "complainant": "방송사 KBN",
         "facts": ["둘은 리*오브레전드 봇 듀오였다", "삼성 냉장고가 열려 있었다", "오세훈 시장이 왔다"],
         "evidence": [{"id": "E1", "name": "KBN 방송 원본", "media": {"type": "photo", "prompt": "KBN logo", "src": "/api/media/KBN"}}],
         "characters": [{"id": "kbn", "name": "청송이"}]}
    renamed, people = scrub_real_names(c)
    assert {"청송", "강남", "KBN", "리그오브레전드", "삼성"} <= {a for a, _ in renamed}
    assert people and people[0][0] == "오세훈"
    blocks, regions = scan_terms(c)
    assert {t for cat, t, _ in blocks} == {"오세훈"} and not regions      # 남은 것은 실존 인물뿐
    assert c["title"].endswith("고택의 속삭임") and not c["title"].startswith("청송")
    assert c["evidence"][0]["id"] == "E1" and c["evidence"][0]["media"]["src"] == "/api/media/KBN"   # ID · 경로는 그대로
    assert "KBN" not in c["evidence"][0]["media"]["prompt"]                                          # 그림 지시문은 바꿈
    assert c["characters"][0]["id"] == "kbn" and c["characters"][0]["name"] == "청송이"               # 지명+장소명사가 아니면 사람 이름은 그대로
    # 받침이 같은 가상 지명 — '청송고택이' 같은 조사가 어색해지지 않게
    from batch_app.legal import _has_batchim
    new = dict(renamed)["청송"]
    assert _has_batchim(new) == _has_batchim("청송")


def test_masked_real_names_are_caught():
    from batch_app.legal import scan_terms
    blocks, _ = scan_terms({"facts": ["리*오브레전드 대회", "메이플스토○ 길드", "이건 컨트롤 문제"]})
    assert {t for _, t, _ in blocks} == {"리그오브레전드", "메이플스토리"}


def test_real_incidents_groups_and_contacts():
    """실제 참사 · 정당/종교는 보류 대상이라 생성기에 되돌리고, 연락처 형식은 개통되지 않는 번호 · 예시 도메인으로 가린다"""
    import asyncio
    from batch_app.legal import legal_problems, scan_pii, scan_terms, scrub_real_names
    c = {"title": "세월호의 기억", "facts": ["신천지 모임에서 만났다", "유튜브에 영상을 올렸다", "틱톡으로 퍼졌다", "카톡으로 연락했다",
                                        "연락처 010-2345-6789 · 02-123-4567", "주민번호 900101-1234567", "메일 kim.min@naver.com"],
         "evidence": [{"id": "E1", "name": "명함", "media": {"lines": [{"text": "010 9876 5432"}]}}]}
    renamed, people = scrub_real_names(c)
    assert {p for p, _ in people} == {"세월호", "신천지"}                              # 바꾸지 않고 다시 쓰게
    after = " ".join(c["facts"]) + c["evidence"][0]["media"]["lines"][0]["text"]
    assert "유튜브" not in after and "틱톡" not in after and "솔빛상사" not in after   # 플랫폼은 플랫폼다운 가상 이름
    assert "카톡으로" in after                                                          # 보통명사처럼 쓰는 말은 그대로
    assert "010-0000-6789" in after and "02-000-4567" in after and "010 0000 5432" in after
    assert "900101-1******" in after and "kim.min@example.com" in after
    assert scan_pii(c) == []
    assert any(a.startswith("전화번호") for a, _ in renamed)
    # 이미 안전한 형식 · 날짜 · 금액은 그대로
    safe = {"facts": ["010-0000-1234 로 전화", "2026-11-22 23:10", "1,234,567원", "admin@example.com", "900101-1******"]}
    assert scan_pii(safe) == [] and scan_terms(safe) == ([], [])
    # 공개 직전 검토 — 남아 있으면 AI 없이도 보류
    probs, _ = asyncio.run(legal_problems({"facts": ["이태원 참사 그날", "연락처 010-2345-6789"]}, None))
    joined = " ".join(m for _, m in probs)
    assert "실존 사건" in joined and "개인정보 형식" in joined


def test_vehicle_plates_are_masked():
    """차량번호 — 실제 차일 수 있어 뒤 네 자리를 가린다. 층 · 시각 · 호수 같은 숫자는 그대로"""
    from batch_app.legal import scan_pii, scrub_real_names
    c = {"facts": ["흰색 SUV 12가 3456", "검은 세단 123너4567이 섰다", "서울34바5678 택시", "그 차(45호 1234)는 렌터카"],
         "evidence": [{"id": "E1", "name": "CCTV", "description": "번호판 67다 8901 이 찍혔다"}]}
    renamed, _ = scrub_real_names(c)
    text = " ".join(c["facts"]) + c["evidence"][0]["description"]
    for masked in ("12가 ****", "123너 ****이", "서울34바 ****", "45호 ****", "67다 ****"):
        assert masked in text, masked
    assert scan_pii(c) == [] and sum(a.startswith("차량번호") for a, _ in renamed) == 5
    safe = {"facts": ["3층 1204호", "10시 2026년", "B동 3401", "12가 ****", "1,234,567원", "제3가 1234번지"]}
    assert [k for k, *_ in scan_pii(safe) if k == "차량번호"] == []


# ----------------------------------------------------------------------------- 다양성
def test_pick_structure_avoids_recent_and_matches_twist():
    from batch_app.generator import STRUCTURES, pick_structure
    d = date(2026, 11, 23)
    s = pick_structure(d, 2, False, [])
    assert s == pick_structure(d, 2, False, [])                       # 날짜로 정해짐
    recent = [f"사건{i} [구조:{k}]" for i, k in enumerate(["alibi", "crossed", "shield", "trail"])]
    for day in range(30):
        x = pick_structure(date(2026, 12, 1 + day % 28), 3, False, recent)
        assert x[0] not in {"alibi", "crossed", "shield", "trail", "culprit", "fabricated"}
        y = pick_structure(date(2026, 12, 1 + day % 28), 3, True, [])
        assert y[4] in (None, True)
    assert all(pick_structure(date(2026, 1, 1 + i), 1, False, [])[3] <= 1 for i in range(28))
    assert len({k for k, *_ in STRUCTURES}) == len(STRUCTURES)


def test_diversity_hint_avoids_recent_kinds_and_tones():
    from batch_app.generator import DIVERSITY_POOL, GeminiCaseGenerator
    recent = [f"x [유형:{d[0]}] [톤:thriller]" for d in DIVERSITY_POOL[:5]]
    for i in range(20):
        hint = GeminiCaseGenerator._diversity_hint(date(2026, 11, 1 + i), recent)
        kind = hint.splitlines()[0].removeprefix("유형: ")
        assert kind not in {d[0] for d in DIVERSITY_POOL[:5]} and "tone 필드 값: thriller" not in hint
    text, marks = GeminiCaseGenerator.direction(date(2026, 11, 23), recent, None)
    assert "사건 구조:" in text and marks["structure"] and marks["kind"]
    admin, m2 = GeminiCaseGenerator.direction(date(2026, 11, 23), [], "주제·소재: 고양이 실종\n반전: 넣음 — x")
    assert "사건 구조:" in admin and m2["structure"] in ("shield", "trail", "staged", "fabricated", "culprit", "alibi", "crossed")
    remake, m3 = GeminiCaseGenerator.direction(date(2026, 11, 23), [], "예전 형식으로 만든 사건을 지금 형식으로 다시 씁니다.")
    assert "사건 구조:" not in remake and "structure" not in m3


def test_feedback_block_adds_how_to_fix():
    from batch_app.generator import feedback_block
    out = feedback_block(["처음부터 주어지는 증거가 0개 — 최소 1개", "처음부터 주어지는 증거가 0개 — 최소 1개",
                          "실존 인물 이름 '오세훈' — 가상의 흔한 이름으로 바꿀 것"])
    assert out.count("처음부터 주어지는 증거") == 1 and "[고치는 법]" in out and "경찰 기록 =" in out and "흔한 가상의" in out


# ----------------------------------------------------------------------------- 생성기 · 재시도
class StubGenerator:
    """GeminiCaseGenerator.generate 를 그대로 쓰고 LLM 호출만 바꾼다"""
    def __new__(cls, outputs):
        from batch_app.generator import GeminiCaseGenerator

        class _G(GeminiCaseGenerator):
            name = "stub"

            def __init__(self):
                self.outputs, self.prompts = list(outputs), []

            async def _call(self, system, prompt):
                from batch_app.generator import _Usage
                self.prompts.append(prompt)
                return self.outputs.pop(0), _Usage(10, 10), "stub-model"
        return _G()


@pytest.mark.asyncio
async def test_generate_scrubs_names_marks_structure_and_retries_real_people():
    from batch_app.catalog.memory import MemoryCaseCatalog
    from batch_app.daily import generate_valid
    from batch_app.events import EventPublisher
    bad = example()
    bad["facts"].append("오세훈 시장이 편의점을 방문했다")
    good = example()
    good["title"] = "청송고택 편의점의 분유"
    good["facts"].append("KBN 기자가 취재했다")
    gen = StubGenerator([json.dumps(bad, ensure_ascii=False), json.dumps(good, ensure_ascii=False)])
    cat = MemoryCaseCatalog(events=EventPublisher())
    case, report, g, attempts = await generate_valid(cat, gen, date(2026, 11, 23), 3)
    assert case is not None and len(attempts) == 2
    assert any("오세훈" in e for e in attempts[0]["errors"])
    assert "실존 인물 이름 '오세훈'" in gen.prompts[1] and "[고치는 법]" in gen.prompts[1]
    assert "청송" not in case.title and "KBN" not in " ".join(case.facts)
    assert g.meta["structure"] and g.meta["renamed"]
    assert "사건 구조:" in gen.prompts[0]


@pytest.mark.asyncio
async def test_generate_valid_renames_duplicate_id_instead_of_retrying():
    from batch_app.catalog.base import CaseSource
    from batch_app.catalog.memory import MemoryCaseCatalog
    from batch_app.daily import generate_valid
    from batch_app.events import EventPublisher
    cat = MemoryCaseCatalog(events=EventPublisher())
    first = example()
    c0, _ = parse_case(first)
    await cat.save(c0, source=CaseSource.BATCH)
    gen = StubGenerator([json.dumps(example(), ensure_ascii=False)])
    case, report, _, attempts = await generate_valid(cat, gen, date(2026, 11, 23), 3)
    assert case is not None and len(attempts) == 1 and case.id == "example-case-2"


# ----------------------------------------------------------------------------- 사진
def test_match_located_uses_index_and_loose_labels():
    from batch_app.media.provider import match_located
    labels = ["소파 밑 틈", "벽시계", "「낡은」 서랍"]
    items = [{"index": 2, "label": "벽 시계", "box_2d": [100, 100, 200, 200]},
             {"label": "소파밑 틈", "box_2d": [500, 500, 600, 600]},
             {"index": 9, "label": "낡은 서랍", "box_2d": [300, 300, 400, 400]},
             {"index": 1, "label": "x", "box_2d": [0, 0, 0, 0]}]
    found = match_located(items, labels)
    assert set(found) == set(labels)


class StepMedia:
    """첫 사진에선 단서 물건 하나를 못 찾고, 다음 사진에선 다 찾는 비전 모델"""
    name, image_model, supports_reference = "fake", "fake-image", True

    def __init__(self):
        self.prompts, self.locates = [], 0

    async def generate_image(self, prompt, *, aspect="4:3", **kw):
        import io
        from PIL import Image
        self.prompts.append(prompt)
        out = io.BytesIO()
        Image.new("RGB", (64, 48), (len(self.prompts) * 30 % 255, 90, 60)).save(out, "PNG")
        return out.getvalue()

    async def locate(self, image, mime, labels):
        self.locates += 1
        keep = labels if self.locates > 1 else labels[:-1]
        return {lb: (20.0 + i * 20, 50.0, 6.0) for i, lb in enumerate(keep)}

    async def verify(self, image, mime, expectation):
        return {"match": True, "seen": ""}


@pytest.mark.asyncio
async def test_location_photo_retries_until_every_clue_object_is_located():
    from makgan_contract.models import Case
    from batch_app.catalog.base import CaseSource
    from batch_app.catalog.memory import MemoryCaseCatalog
    from batch_app.config import MediaConfig
    from batch_app.events import EventPublisher
    from batch_app.generator import normalize
    from batch_app.media.studio import MediaStudio, qa_problems
    cat = MemoryCaseCatalog(events=EventPublisher())
    c = example()
    normalize(c)
    await cat.save(Case.model_validate(c), source=CaseSource.BATCH)
    media = StepMedia()
    studio = MediaStudio(cat, media, MediaConfig(provider="none", image_model="fake-image", vision_model="v", max_width=800,
                                                webp_quality=80, storage="db", s3_bucket="", s3_region="", s3_endpoint=""))
    out = await studio.enrich("example-case", only=["loc:L1"])
    assert out["loc:L1"].startswith("ok") and "hotspots=located" in out["loc:L1"]
    assert len(media.prompts) == 2 and "NOT visible" in media.prompts[1]           # 못 찾은 물건을 짚어 다시 그림
    from makgan_contract.catalog import content_of
    content = content_of((await cat.record("example-case")).case)
    loc = content["investigation"]["locations"][0]
    assert {s["id"] for s in loc["photo"]["hotspots"]} == {cl["id"] for cl in loc["clues"]}
    assert not [p for p in qa_problems(content) if p[0] == "loc:L1"]


def test_partial_hotspots_are_kept_and_flagged():
    from batch_app.media.studio import qa_problems
    content = {"investigation": {"locations": [{"id": "L1", "name": "방", "description": "방", "photo": {
        "src": "/api/media/a", "hotspots": [{"id": "C1", "label": "a"}, {"id": "C2", "label": "b"}],
        "generated": {"hotspots": "located_partial", "missing": ["b"]}}}]}}
    probs = qa_problems(content)
    assert probs and "b" in probs[0][1]


def test_character_with_a_famous_name_is_renamed_not_regenerated():
    """등장인물 이름이 유명인과 같으면 성은 두고 이름만 바꾼다 — 사건 전체를 다시 쓰지 않게 (2026-11-22 생성 시험: 피고인 '오달수')"""
    from batch_app.legal import _has_batchim, scan_terms, scrub_real_names
    c = {"characters": [{"id": "dalsu", "name": "오달수", "role": "피고인"}, {"id": "b", "name": "오태수", "role": "이웃"}],
         "facts": ["달수 씨가 호박을 옮겼다", "오달수는 부인했다"], "witnesses": [{"characterId": "dalsu", "opening": "저는 달수입니다."}]}
    renamed, people = scrub_real_names(c)
    new = c["characters"][0]["name"]
    assert people == [] and new.startswith("오") and new != "오달수" and new != "오태수"
    assert _has_batchim(new) == _has_batchim("오달수")
    assert c["facts"] == [f"{new[1:]} 씨가 호박을 옮겼다", f"{new}는 부인했다"] and new[1:] in c["witnesses"][0]["opening"]
    assert c["characters"][0]["id"] == "dalsu" and c["witnesses"][0]["characterId"] == "dalsu"
    assert scan_terms(c) == ([], [])


def test_parse_json_truncated_output_with_preamble_has_no_closing_brace():
    """'사건: {…' 처럼 앞말이 붙고 닫는 괄호가 하나도 없이 잘린 출력 — rindex('}') 의 ValueError 로 생성이 멈추던 것"""
    from batch_app.generator import json_error, parse_json
    assert parse_json('사건입니다: {"title": "t", "a": [1, 2') == {"title": "t", "a": [1, 2]}
    assert json_error('사건입니다: {"title": "t"') is not None


def _fake_genai(text):
    """generate_content 가 text 를 돌려주는 가짜 Gemini 클라이언트"""
    from types import SimpleNamespace

    async def generate_content(**kw):
        return SimpleNamespace(text=text, usage_metadata=None)
    return SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))


def test_legal_review_and_photo_verify_survive_non_object_json():
    """스키마를 어긴 응답(배열 · null) — 예전엔 out.get 에서 AttributeError 로 배치가 멈췄다"""
    import asyncio
    from types import SimpleNamespace

    from batch_app.legal import LegalReviewer
    from batch_app.media.provider import GeminiMediaProvider as GeminiProvider
    r = LegalReviewer.__new__(LegalReviewer)
    r.types = SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
    r.model, r.timeout_sec = "m", 5
    for bad in ("[]", '{"issues": null}', "null"):
        r.client = _fake_genai(bad)
        assert asyncio.run(r.review({"title": "t"}, [])) is None              # 실패로 보고 사람 확인으로
    r.client = _fake_genai('{"issues": [{"severity": "warn"}, "x"]}')
    assert asyncio.run(r.review({"title": "t"}, [])) == [{"severity": "warn"}]

    p = GeminiProvider.__new__(GeminiProvider)
    p.types = SimpleNamespace(GenerateContentConfig=lambda **kw: kw, Part=SimpleNamespace(from_bytes=lambda **kw: kw))
    p.vision_model, p.timeout_sec = "v", 5
    p.client = _fake_genai("[1, 2]")
    assert asyncio.run(p.verify(b"x", "image/png", "기대"))["match"] is True


def test_normalize_survives_list_ids_and_nan_numbers():
    """ID 칸에 목록 · 객체, 숫자 칸에 NaN · 글자 — set · dict 조회의 TypeError · int() 의 ValueError 로 생성 시도가 날아갔다"""
    from batch_app.generator import normalize
    c = example()
    c["difficulty"] = "어려움"
    c["evidence"][0]["id"] = [c["evidence"][0]["id"]]
    c["characters"][0]["id"] = {"id": "x"}
    loc = (c.get("investigation") or {}).get("locations") or []
    if loc and (loc[0].get("photo") or {}).get("hotspots"):
        loc[0]["photo"]["hotspots"][0]["r"] = float("nan")
    for j in c.get("jury") or []:
        j["lean"] = "왼쪽"
    normalize(c)
    assert 1 <= c["difficulty"] <= 4
    assert isinstance(c["evidence"][0]["id"], str)
    for l in (c.get("investigation") or {}).get("locations") or []:   # normalize 가 사건을 새 객체로 바꾼다
        for s in (l.get("photo") or {}).get("hotspots") or []:
            assert isinstance(s.get("r"), int)
