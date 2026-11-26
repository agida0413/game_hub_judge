"""
사건 배치 서비스 테스트 — 카탈로그 쓰기 · 일 배치 · 생성기 재시도 · 미디어 · 이벤트 · 읽기 전용 계정

메모리 카탈로그로 항상 실행하고, TEST_DATABASE_URL 이 있으면 같은 테스트를 PostgreSQL 로도 실행한다.
  TEST_DATABASE_URL=postgresql://makgan:makgan@localhost:5433/makgan_test pytest -q
  ※ 그 DB 의 카탈로그 테이블을 테스트마다 비운다 — 전용 테스트 DB 만 지정할 것
"""
import asyncio
import io
import os
from datetime import date, datetime, timedelta, timezone

import pytest
from PIL import Image

from makgan_contract.catalog import content_of
from makgan_contract.events import CASE_ARCHIVED, CASE_PUBLISHED, MEDIA_UPDATED
from makgan_contract.models import Case
from makgan_contract.seeds import seed_case
from makgan_contract.validation import parse_case, validate_case
from batch_app.catalog.base import CaseSource, CaseStatus, CatalogError
from batch_app.catalog.memory import MemoryCaseCatalog
from batch_app.config import BatchConfig, CatalogConfig, MediaConfig
from batch_app.daily import DailyCaseJob, approve, resolve_date
from batch_app.events import EventPublisher
from batch_app.generator import CaseGenerator, GeneratedCase
from batch_app.media.provider import MediaProvider
from batch_app.media.studio import MediaStudio

KST = CatalogConfig(backend="memory", database_url="", timezone="Asia/Seoul", publish_hour=0,
                    unlock_hour=9, reader_user="makgan_reader_test", reader_password="reader-pass-1")
BATCH = BatchConfig(generator="none", auto_publish="false", max_attempts=3, with_media=False)
MEDIA = MediaConfig(provider="none", image_model="fake-image", vision_model="fake-vision", max_width=800, webp_quality=80,
                    storage="db", s3_bucket="", s3_region="", s3_endpoint="")
TEST_DB = os.getenv("TEST_DATABASE_URL")
KINDS = ["memory"] + (["postgres"] if TEST_DB else [])


def new_case(case_id="daily-001", title="시험 사건", base="pudding") -> Case:
    c = content_of(seed_case(base))
    c["id"], c["title"] = case_id, title
    # 예전 시드의 실존 지명 · 상호 — 공개 전 법적 검토에 걸리므로 시험용 사건은 가상 이름으로
    import json
    raw = json.dumps(c, ensure_ascii=False)
    for real, fake in (("GS25", "해담마트"), ("마포구", "해담구"), ("성수동", "하늬동"), ("성남시", "하늬시"), ("분당구", "하늬구"),
                       ("당근마켓", "중고장터"), ("인스타그램", "사진 앱"), ("CU", "편의점")):
        raw = raw.replace(real, fake)
    return Case.model_validate(json.loads(raw))


class FakeBlobs:
    """S3 대역 — 키 → (바이트, mime)"""
    name, location = "fake-s3", "s3://test-bucket"

    def __init__(self):
        self.objects = {}

    async def put(self, key, data, mime):
        self.objects[key] = (data, mime)

    async def get(self, key):
        return self.objects[key][0]

    async def delete(self, key):
        self.objects.pop(key, None)


async def make_catalog(kind, blobs=None):
    events = EventPublisher()
    if kind == "memory":
        return MemoryCaseCatalog(events=events, blobs=blobs)
    from batch_app.catalog.postgres import PostgresCaseCatalog, seed_catalog
    # 이 테스트는 테이블을 비운다 — 이름에 'test' 가 들어간 전용 DB 가 아니면 거부 (실제 카탈로그를 지운 사고 재발 방지)
    db_name = TEST_DB.rsplit("/", 1)[-1].split("?")[0]
    if "test" not in db_name:
        raise RuntimeError(f"TEST_DATABASE_URL 은 테스트 전용 DB 여야 합니다 (이름에 'test'): {db_name}")
    cat = PostgresCaseCatalog(TEST_DB, events=events, blobs=blobs)
    await cat.init()
    await cat.migrate()
    await cat.pool.execute("TRUNCATE media_assets, case_batch_runs, cases CASCADE")
    await seed_catalog(cat)
    events.sent.clear()
    return cat


def run(kind, body, blobs=None):
    async def main():
        cat = await make_catalog(kind, blobs)
        try:
            await body(cat)
        finally:
            await cat.close()
    asyncio.run(main())


# ----------------------------------------------------------------------------- 검증 (계약 패키지)
def test_seed_cases_are_valid():
    for cid in ("pudding", "piano", "speaker"):
        report = validate_case(seed_case(cid))
        assert report.ok and not report.warnings, (cid, report.errors, report.warnings)


def test_validation_catches_unplayable_cases():
    c = content_of(seed_case("pudding"))
    c["id"] = "Bad ID"
    c["evidence"][1]["id"] = "E1"
    c["witnesses"][0]["secrets"][0]["unlocks"] = "E99"
    c["witnesses"][1]["characterId"] = "nobody"
    c["keywords"]["defense"] = []
    c["gallery"][0]["hotspots"][0]["x"] = 140
    _, report = parse_case(c)
    joined = "\n".join(report.errors)
    for needle in ("id 'Bad ID'", "증거 ID 중복", "unlocks 'E99'", "E8 를 여는 비밀이 없음", "없는 인물 'nobody'",
                   "keywords.defense", "좌표"):
        assert needle in joined, needle
    _, broken = parse_case({"id": "x"})
    assert not broken.ok and broken.errors[0].startswith("형식:")


# ----------------------------------------------------------------------------- 카탈로그 · 일 배치
@pytest.mark.parametrize("kind", KINDS)
def test_manual_approve_records_legal_review_without_blocking(kind):
    """사람이 공개하는 경로(관리자 '공개' · approve) — 법적 검토 결과를 메모 한 줄로 남기고 막지는 않는다 (관리자 목록 ⚖ 표시)"""
    from batch_app.daily import legal_check, merge_note

    async def body(cat):
        c = new_case("legal-001")
        bad = c.model_copy(update={"summary": c.summary + " 세월호 이야기 · 연락처 010-2345-6789"})
        await cat.save(bad, source=CaseSource.MANUAL, note="수동 등록")
        problems, _, line = await legal_check(cat, "legal-001")
        assert problems and line.startswith("[법적검토 걸림]") and "세월호" in line
        res = await approve(cat, "legal-001")
        rec = await cat.record("legal-001")
        assert rec.status == CaseStatus.APPROVED and res["legal"]                  # 막지 않음
        assert rec.note.splitlines()[0] == "수동 등록" and rec.note.splitlines()[-1].startswith("[법적검토 걸림]")
        assert merge_note(rec.note, "[법적검토 통과]").splitlines() == ["수동 등록", "[법적검토 통과]"]   # 예전 줄은 바뀜
        await cat.save(new_case("legal-002"), source=CaseSource.MANUAL)
        await approve(cat, "legal-002")
        assert (await cat.record("legal-002")).note == "[법적검토 통과]"
    run(kind, body)


@pytest.mark.parametrize("kind", KINDS)
def test_queue_to_daily_case_lifecycle(kind):
    async def body(cat):
        job = DailyCaseJob(cat, KST, BATCH)
        day = date.today() + timedelta(days=3)
        assert (await job.run(day))["action"] == "queue_empty"

        await cat.save(new_case(), source=CaseSource.MANUAL)
        with pytest.raises(CatalogError):
            await cat.publish("daily-001", published_at=datetime.now(timezone.utc))   # draft 는 발행 불가
        await approve(cat, "daily-001")
        res = await job.run(day, trigger="cron")
        assert res["status"] == "succeeded" and res["action"] == "published_from_queue"
        rec = await cat.record("daily-001")
        assert rec.status == CaseStatus.SCHEDULED and rec.publish_date == day   # 미래 날짜 → 잠금(scheduled), 그 시각에 unlock
        # 첫 번째 슬롯(12:00 KST)으로 공개 예약됐는지 확인 (슬롯 결과에서)
        first_slot = (res.get("slotResults") or [res])[0]
        assert rec.published_at == datetime.fromisoformat(first_slot["detail"]["opensAt"])
        assert (CASE_PUBLISHED, "daily-001") in cat.events.sent                        # 게임 서버에 알림

        # 슬롯 1은 채워졌으므로 재실행 시 슬롯 2를 채우려 시도 (대기열·생성기 없음 → queue_empty)
        assert (await job.run(day))["action"] == "queue_empty"
        with pytest.raises(CatalogError):
            await cat.save(new_case(title="바꾼 제목"), source=CaseSource.MANUAL)
        # 두 번째 사건을 슬롯 2 시각으로 직접 발행 (하루 2건 허용)
        await cat.save(new_case("daily-002"), source=CaseSource.MANUAL)
        await approve(cat, "daily-002")
        from datetime import time as dt_time
        from zoneinfo import ZoneInfo
        slot2_at = datetime.combine(day, dt_time(18, 0), tzinfo=ZoneInfo("Asia/Seoul"))
        await cat.publish("daily-002", published_at=slot2_at, publish_date=day)
        # 3건째는 하루 2건 초과로 에러
        await cat.save(new_case("daily-003"), source=CaseSource.MANUAL)
        await approve(cat, "daily-003")
        with pytest.raises(CatalogError):
            await cat.publish("daily-003", published_at=slot2_at, publish_date=day)

        # 두 슬롯이 모두 채워지면 already_published
        assert (await job.run(day))["action"] == "already_published"

        await cat.set_status("daily-001", CaseStatus.ARCHIVED)
        assert (CASE_ARCHIVED, "daily-001") in cat.events.sent
        with pytest.raises(CatalogError):
            await cat.set_status("daily-001", CaseStatus.DRAFT)                         # 발행된 사건은 되돌릴 수 없음

        runs = await cat.runs()
        # run 순서: queue_empty → published_from_queue(슬롯1) → queue_empty(슬롯2 시도) → already_published
        assert [r.action for r in runs[:4]] == [
            "already_published", "queue_empty", "published_from_queue", "queue_empty"]
    run(kind, body)


@pytest.mark.parametrize("kind", KINDS)
def test_broken_case_in_queue_is_rejected_and_skipped(kind):
    async def body(cat):
        bad = content_of(new_case("daily-bad"))
        bad["witnesses"][0]["secrets"][0]["unlocks"] = None
        await cat.save(Case.model_validate(bad), source=CaseSource.MANUAL)
        await cat.set_status("daily-bad", CaseStatus.APPROVED)       # 검증을 우회해 대기열에 들어간 경우
        await cat.save(new_case("daily-ok"), source=CaseSource.MANUAL)
        await approve(cat, "daily-ok")
        res = await DailyCaseJob(cat, KST, BATCH).run(date.today() + timedelta(days=5))
        assert res["caseId"] == "daily-ok" and res["detail"]["rejected"] == ["daily-bad"]
        assert (await cat.record("daily-bad")).status == CaseStatus.REJECTED
    run(kind, body)


class FlakyGenerator(CaseGenerator):
    """첫 시도는 깨진 사건, 검증 오류를 받으면 고쳐서 다시"""
    name = "fake"

    def __init__(self):
        self.calls = []

    async def generate(self, *, target_date, recent, feedback, hint_override=None):
        self.calls.append(feedback)
        c = content_of(new_case(f"gen-{target_date:%m%d}", "생성된 사건"))
        if not feedback:
            c["truth"] = None
        return GeneratedCase(content=c, meta={"model": "fake-1"})


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("auto", ["true", "false"])
def test_generator_retries_with_feedback(kind, auto):
    async def body(cat):
        gen = FlakyGenerator()
        cfg = BatchConfig(generator="fake", auto_publish=auto, max_attempts=3, with_media=False)
        day = date.today() + timedelta(days=7)
        res = await DailyCaseJob(cat, KST, cfg, gen).run(day)
        # 슬롯 1: 2번 시도 (첫 번째 실패 → 피드백 반영 → 성공), 슬롯 2 는 ID 중복으로 실패 가능
        assert len(gen.calls) >= 2 and "truth" in gen.calls[1][0]
        rec = await cat.record(f"gen-{day:%m%d}")
        assert rec.source == CaseSource.BATCH and rec.generator["attempts"] == 2
        if auto == "true":
            assert res["action"] == "generated" and rec.status == CaseStatus.SCHEDULED and rec.publish_date == day
        else:
            assert res["action"] == "generated_for_review" and rec.status == CaseStatus.DRAFT
    run(kind, body)


def test_resolve_date_auto_switches_at_noon_kst():
    evening = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)      # 21:00 KST → 내일 예약
    midnight = datetime(2026, 11, 18, 15, 5, tzinfo=timezone.utc)     # 00:05 KST(11/19) → 오늘 보충
    assert resolve_date("auto", KST, evening) == date(2026, 11, 19)
    assert resolve_date("auto", KST, midnight) == date(2026, 11, 19)
    assert resolve_date("tomorrow", KST, midnight) == date(2026, 11, 20)


# ----------------------------------------------------------------------------- 미디어
def png(color=(120, 90, 60), size=(640, 480)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


class FakeMedia(MediaProvider):
    name, image_model = "fake", "fake-image"

    def __init__(self, find_ratio=1.0):
        self.find_ratio, self.prompts = find_ratio, []

    async def generate_image(self, prompt, *, aspect="4:3"):
        self.prompts.append(prompt)
        return png((len(self.prompts) * 20 % 255, 80, 60))

    async def locate(self, image, mime, labels):
        keep = labels[: int(len(labels) * self.find_ratio + 0.0001)]
        return {label: (10.0 + i * 10, 20.0, 6.0) for i, label in enumerate(keep)}


@pytest.mark.parametrize("kind", KINDS)
def test_media_enrich_relocates_hotspots_and_keeps_game_safe(kind):
    async def body(cat):
        studio = MediaStudio(cat, FakeMedia(), MEDIA)
        report = await studio.enrich("pudding", only=["E1", "E6", "gallery"])
        assert report["E1"].startswith("ok") and "located" in report["E1"]
        assert (MEDIA_UPDATED, "pudding") in cat.events.sent
        case = (await cat.record("pudding")).case
        e1 = next(e for e in case.evidence if e.id == "E1").media
        assert e1.src.startswith("/api/media/") and e1.generated["hotspots"] == "located"
        assert e1.hotspots[0]["x"] == 10.0 and e1.generated["sceneHotspots"][0]["x"] != 10.0
        cctv = next(e for e in case.evidence if e.id == "E6").media
        assert len(cctv.frames) == 3 and cctv.scene
        asset = await cat.asset(e1.src.rsplit("/", 1)[1])
        assert asset.mime == "image/webp" and asset.data[:4] == b"RIFF"
        label = next(e for e in seed_case("pudding").evidence if e.id == "E1").media.hotspots[0]["label"]
        assert any(label in p for p in studio.provider.prompts)

        weak = MediaStudio(cat, FakeMedia(find_ratio=0.0), MEDIA)
        out = await weak.enrich("piano", only=["gallery:0"])
        g0 = (await cat.record("piano")).case.gallery[0]
        assert out["gallery:0"].startswith("kept illustration") and not g0.src and g0.generated["candidate"]
        before = (await cat.record("pudding")).case.gallery[1]
        out = await weak.enrich("pudding", only=["gallery:1"], force=True)
        after = (await cat.record("pudding")).case.gallery[1]
        assert out["gallery:1"].startswith("kept current photo")
        assert after.src == before.src and after.hotspots == before.hotspots

        await studio.detach("pudding", "E1")
        e1b = next(e for e in (await cat.record("pudding")).case.evidence if e.id == "E1").media
        assert not e1b.src and e1b.hotspots == seed_case("pudding").evidence[0].media.hotspots

        tampered = content_of((await cat.record("pudding")).case)
        tampered["truth"]["title"] = "조작"
        with pytest.raises(CatalogError):
            await cat.update_media("pudding", Case.model_validate(tampered))
    run(kind, body)


# ----------------------------------------------------------------------------- 데이터 소유권 (PostgreSQL 전용)
@pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL 필요")
def test_reader_account_sees_only_game_views():
    """게임 서버 계정은 게임용 뷰만 읽을 수 있고, 테이블 · 배치 기록 · 쓰기는 거부된다"""
    import asyncpg

    async def body(cat):
        await cat.ensure_reader(KST.reader_user, KST.reader_password)
        await cat.save(new_case("draft-hidden"), source=CaseSource.MANUAL)
        host = TEST_DB.split("@", 1)[1]
        conn = await asyncpg.connect(f"postgresql://{KST.reader_user}:{KST.reader_password}@{host}")
        try:
            ids = {r["id"] for r in await conn.fetch("SELECT id FROM catalog_game_cases")}
            assert {"pudding", "piano", "speaker"} <= ids and "draft-hidden" not in ids   # 초안은 뷰에 없음
            await conn.fetch("SELECT id FROM catalog_game_media LIMIT 1")
            for sql in ("SELECT * FROM cases LIMIT 1", "SELECT * FROM case_batch_runs LIMIT 1",
                        "UPDATE cases SET title = 'x'", "DELETE FROM media_assets"):
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await conn.execute(sql)
        finally:
            await conn.close()
    run("postgres", body)



# ----------------------------------------------------------------------------- S3 저장 · 알림
@pytest.mark.parametrize("kind", KINDS)
def test_media_goes_to_s3_when_configured(kind):
    blobs = FakeBlobs()

    async def body(cat):
        from makgan_contract.catalog import media_object_key
        await MediaStudio(cat, FakeMedia(), MEDIA).enrich("pudding", only=["cover"], force=True)   # 시드 이미지가 이미 있어도 새로
        src = (await cat.record("pudding")).case.cover.src
        asset_id = src.rsplit("/", 1)[1]
        key = media_object_key(asset_id)
        assert key == f"media/{asset_id[:2]}/{asset_id}" and blobs.objects[key][1] == "image/webp"
        a = await cat.asset(asset_id)
        assert a.storage == "s3" and a.object_key == key and a.data[:4] == b"RIFF"   # 읽을 때 S3 에서
        if kind == "postgres":   # DB 에는 위치만, 게임용 뷰에도 위치가 보임
            row = await cat.pool.fetchrow("SELECT data, storage, object_key FROM catalog_game_media WHERE id = $1", asset_id)
            assert row["data"] is None and row["storage"] == "s3" and row["object_key"] == key
    run(kind, body, blobs)


@pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL 필요")
def test_move_db_assets_to_s3():
    async def body(cat):
        await MediaStudio(cat, FakeMedia(), MEDIA).enrich("piano", only=["cover"])     # blobs 없음 → DB 에 저장
        assert await cat.pool.fetchval("SELECT count(*) FROM media_assets WHERE storage = 'db'") >= 1
        cat.blobs = FakeBlobs()
        moved = await cat.move_assets_to_blob()
        assert moved and await cat.pool.fetchval("SELECT count(*) FROM media_assets WHERE storage = 'db'") == 0
        a = await cat.asset(moved[0])
        assert a.storage == "s3" and a.data[:4] == b"RIFF"
    run("postgres", body)


def test_alerts_for_empty_queue_and_failures():
    from batch_app.alerts import Alerts

    async def body(cat):
        alerts = Alerts()
        day = date.today() + timedelta(days=9)
        await DailyCaseJob(cat, KST, BATCH, alerts=alerts).run(day)
        assert "대기열이 비었습니다" in alerts.sent[-1]

        class Boom(CaseGenerator):
            name = "boom"

            async def generate(self, **_):
                raise RuntimeError("모델 장애")
        with pytest.raises(RuntimeError):
            await DailyCaseJob(cat, KST, BATCH, Boom(), alerts=alerts).run(day + timedelta(days=1))
        assert "일 배치 실패" in alerts.sent[-1] and "모델 장애" in alerts.sent[-1]
    run("memory", body)



# ----------------------------------------------------------------------------- 기준 사건 이미지 (export-seeds → 운영 등록)
def test_seed_media_helpers():
    from makgan_contract.catalog import referenced_assets, without_generated_media
    from makgan_contract.seeds import load_media_manifest
    with_media = content_of(seed_case("pudding", with_media=True))
    plain = content_of(seed_case("pudding"))
    ids = referenced_assets(with_media)
    assert ids and not referenced_assets(plain)                                  # 기본은 일러스트
    manifest = {a["id"]: a for a in load_media_manifest()}
    assert set(ids) <= set(manifest) and all(manifest[i]["objectKey"].startswith("media/") for i in ids)
    assert without_generated_media(with_media)["evidence"][0]["media"]["hotspots"] == plain["evidence"][0]["media"]["hotspots"]
    assert validate_case(seed_case("pudding", with_media=True)).ok


@pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL 필요")
def test_seed_sync_registers_s3_media_without_bytes():
    from makgan_contract.catalog import referenced_assets
    from batch_app.catalog.postgres import seed_catalog

    async def body(cat):
        rows = await cat.pool.fetch("SELECT id, storage, object_key, data FROM media_assets")
        assert rows and all(r["storage"] == "s3" and r["data"] is None for r in rows)     # 위치만, 바이트 없음
        ids = referenced_assets(content_of((await cat.record("speaker")).case))
        assert ids and set(ids) <= {r["id"] for r in rows}
        assert await seed_catalog(cat) == []                                                 # 다시 돌려도 변경 없음
    run("postgres", body, FakeBlobs())


@pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL 필요")
def test_seed_sync_keeps_archived_seed_archived():
    """운영에서 보관한 기준 사건은 시드 JSON 이 바뀌어도 배포(migrate --seed) 때 되살아나지 않는다"""
    from batch_app.catalog.postgres import seed_catalog

    async def body(cat):
        await cat.set_status("pudding", CaseStatus.ARCHIVED)
        await cat.pool.execute("UPDATE cases SET content_hash = 'stale' WHERE id = 'pudding'")   # 시드가 바뀐 것처럼
        assert "pudding" not in await seed_catalog(cat)
        assert (await cat.record("pudding")).status == CaseStatus.ARCHIVED
    run("postgres", body)


@pytest.mark.parametrize("kind", KINDS)
def test_remake_replaces_published_case_as_draft(kind):
    """다시 만들기: 발행된 배치 사건도 같은 ID 로 새 내용을 넣고 검수(draft)로 내린다 — 그 외에는 발행된 사건 덮어쓰기 금지"""
    async def body(cat):
        await cat.save(new_case("old-batch", "예전 사건"), source=CaseSource.BATCH)
        await approve(cat, "old-batch")
        await cat.publish("old-batch", published_at=datetime.now(timezone.utc) - timedelta(days=1))
        with pytest.raises(CatalogError):
            await cat.save(new_case("old-batch", "몰래 바꾼 사건"), source=CaseSource.BATCH)
        rec = await cat.save(new_case("old-batch", "새 형식 사건"), source=CaseSource.BATCH, replace=True)
        assert rec.status == CaseStatus.DRAFT and rec.case.title == "새 형식 사건"
        await approve(cat, "old-batch")
        rec = await cat.publish("old-batch", published_at=datetime.now(timezone.utc))
        assert rec.status == CaseStatus.PUBLISHED and rec.case.title == "새 형식 사건"
    run(kind, body)


# ----------------------------------------------------------------------------- 캐릭터 이미지 (반실사 · 투명 배경)
class FakePortraits(MediaProvider):
    """녹색 배경 위 인물 실루엣 — 참조 이미지가 넘어오는지도 기록"""
    name, image_model = "fake", "fake-image"

    def __init__(self):
        self.calls = []

    async def generate_image(self, prompt, *, aspect="4:3", reference=None):
        self.calls.append((prompt, reference is not None, aspect))
        img = Image.new("RGB", (400, 500), (0, 255, 0))
        from PIL import ImageDraw
        ImageDraw.Draw(img).ellipse((120, 60, 280, 260), fill=(200, 160, 130 + len(self.calls)))   # 얼굴
        ImageDraw.Draw(img).rectangle((80, 260, 320, 500), fill=(20, 20, 24))                      # 법복
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()

    async def locate(self, image, mime, labels):
        return {}


def test_green_screen_cut_out_is_transparent():
    from batch_app.media.images import cut_out_green
    webp, w, h = cut_out_green(asyncio.run(FakePortraits().generate_image("x")))
    img = Image.open(io.BytesIO(webp))
    assert img.mode == "RGBA" and img.getpixel((5, h - 5))[3] == 0          # 녹색 배경 → 투명
    assert img.getpixel((w // 2, h - 20))[3] == 255                           # 인물(법복) → 불투명


def test_cast_and_witness_sprites():
    from makgan_contract.catalog import CAST_MOODS, referenced_assets
    from makgan_contract.events import CAST_UPDATED
    from batch_app.media.characters import CharacterStudio

    async def body(cat):
        fake = FakePortraits()
        studio = CharacterStudio(cat, fake)
        report = await studio.generate_cast(roles=["judge"])
        assert set(report["judge"]) == set(CAST_MOODS) and (CAST_UPDATED, None) in cat.events.sent
        assert fake.calls[0][1] is False and all(ref for _, ref, _ in fake.calls[1:])   # 표정은 기본 얼굴을 참조
        assert all(aspect == "4:5" for _, _, aspect in fake.calls)
        assert set((await cat.cast())["judge"]) == set(CAST_MOODS)
        n = len(fake.calls)
        assert (await studio.generate_cast(roles=["judge"]))["judge"] == {} and len(fake.calls) == n   # 이미 있으면 건너뜀

        made = await studio.generate_witnesses("pudding", who=["doyun"])
        doyun = next(c for c in (await cat.record("pudding")).case.characters if c.id == "doyun")
        assert set(made["doyun"]) == {"neutral", "shaken", "surprised"} and doyun.sprites["shaken"].startswith("/api/media/")
        assert set(referenced_assets(content_of((await cat.record("pudding")).case))) >= {s.rsplit("/", 1)[1] for s in doyun.sprites.values()}
    run("memory", body)


# ----------------------------------------------------------------------------- 저가 이미지 공급자 · 생성기
def test_crop_to_aspect_makes_requested_ratio():
    import io
    from PIL import Image
    from batch_app.media.images import crop_to_aspect
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), "gray").save(buf, "JPEG")
    for aspect, size in (("4:3", (1024, 768)), ("16:9", (1024, 576))):
        assert Image.open(io.BytesIO(crop_to_aspect(buf.getvalue(), aspect))).size == size


def test_cloudflare_provider_needs_keys(monkeypatch):
    import pytest
    from batch_app.config import Settings
    from batch_app.media.provider import CloudflareMediaProvider, MediaError, create_media_provider
    monkeypatch.setenv("MEDIA_PROVIDER", "cloudflare")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    with pytest.raises(MediaError):
        create_media_provider(Settings())
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    p = create_media_provider(Settings())
    assert isinstance(p, CloudflareMediaProvider) and p.image_model == "@cf/black-forest-labs/flux-1-schnell"


def test_generator_example_is_current_format():
    """생성기의 형식 예시는 지금 형식 사건 — 예전 형식(숨은 증거 · 사진첩 · CCTV)이 섞이면 모델이 따라 한다"""
    import json
    from makgan_contract.validation import parse_case
    from batch_app.generator import SYSTEM, GeminiCaseGenerator
    example = json.loads(GeminiCaseGenerator._example())
    assert example["cinematic"] and example["behind"]["beats"] and len(example["investigation"]["locations"]) == 3
    assert not example["gallery"] and not any(e.get("hidden") for e in example["evidence"])
    assert all((e.get("media") or {}).get("type") in ("photo", "document") for e in example["evidence"])
    assert '"src"' not in GeminiCaseGenerator._example()          # 이미지 주소 없이
    case, report = parse_case(example)
    assert case is not None and report.ok, report.errors
    assert "CCTV · 영상 · 녹음 증거는 쓰지 않는다" in SYSTEM


def test_normalize_strips_old_mechanics():
    from batch_app.generator import normalize, remake_hint
    content = {
        "investigation": {"hours": 30, "intro": "x", "interviews": [{"witnessId": "W1"}],
                          "locations": [{"id": "L1", "locked": "닫힘", "hours": 4,
                                         "photo": {"hotspots": [{"id": "H1"}]},
                                         "clues": [{"id": "C1", "acquire": [], "expires": 3}]}]},
        "evidence": [{"id": "E1", "hidden": True}], "characters": [{"id": "a", "name": "가", "role": "증인"}],
        "witnesses": [{"characterId": "a", "secrets": [{"id": "S1", "unlocks": "E1", "answer": "사실은", "triggers": ["그날"]}]}],
        "gallery": [{"type": "photo"}], "dilemma": {"x": 1}, "contradiction": {"summary": "s"},
        "jury": [{"archetype": "principle"}],
    }
    normalize(content)
    inv = content["investigation"]
    assert inv["hours"] == 0 and inv["interviews"] == [] and "locked" not in inv["locations"][0]
    assert inv["locations"][0]["photo"]["hotspots"][0]["id"] == "C1"     # 조사 포인트 ID 를 단서 ID 에 맞춤
    assert "acquire" not in inv["locations"][0]["clues"][0]
    assert content["evidence"][0]["hidden"] is False and "unlocks" not in content["witnesses"][0]["secrets"][0]
    assert content["gallery"] == [] and content["dilemma"] is None and content["contradiction"] is None
    assert content["jury"] == []                                          # 5명 · 성향 5가지가 아니면 배심 없음
    assert inv["timeLimitSec"] == 480 and inv["locations"][0]["photo"]["hotspots"][0]["r"] == 6   # 난이도 기본 2
    hard = {"difficulty": 4, "investigation": {"locations": [{"photo": {"hotspots": [{"id": "C1", "r": 8}]}, "clues": [{"id": "C1"}]}]},
            "contradiction": {"summary": "s", "evidenceIds": ["E1"], "keywords": ["04:21", "2통"]}}
    normalize(hard)
    assert hard["investigation"]["timeLimitSec"] == 330 and hard["investigation"]["locations"][0]["photo"]["hotspots"][0]["r"] == 4
    assert hard["contradiction"]["keywords"] == ["04:21", "2통"]           # 어려운 사건의 숨겨진 모순은 유지
    hell = {"difficulty": 5, "investigation": {"locations": [{"photo": {"hotspots": [{"id": "C1", "r": 9}]}, "clues": [{"id": "C1"}]}]}}
    normalize(hell, allow_hell=True)
    assert hell["investigation"]["timeLimitSec"] == 270 and hell["investigation"]["locations"][0]["photo"]["hotspots"][0]["r"] == 4   # 지옥
    auto = {"difficulty": 5, "prosecutionDifficulty": 5, "unlock": {"requires": [{"caseId": "x"}]}}
    normalize(auto)                                    # 매일 배치(관리자 지정 아님) — 지옥은 극악으로 낮추고 해금 조건은 지운다
    assert auto["difficulty"] == 4 and auto["prosecutionDifficulty"] == 4 and "unlock" not in auto
    easy = {"difficulty": 1, "contradiction": {"keywords": ["a", "b"]}}
    normalize(easy)
    assert easy["contradiction"] is None                                  # 쉬움은 모순 없음
    jury = [{"archetype": a, "lean": 90} for a in ("principle", "empathy", "victim", "evidence", "skeptic")]
    content["jury"] = jury
    normalize(content)
    assert [j["id"] for j in content["jury"]] == ["J1", "J2", "J3", "J4", "J5"] and content["jury"][0]["lean"] == 25
    hint = remake_hint({"id": "pudding", "title": "사라진 푸딩", "codename": "2026고단314", "characters": [], "evidence": []})
    assert "id 'pudding'" in hint and "2026고단314" in hint


def test_people_library_and_apply():
    from makgan_contract.catalog import apply_people, people_brief
    from makgan_contract.seeds import load_people
    people = load_people()
    assert len(people) >= 40 and len({p["id"] for p in people}) == len(people)
    assert all(p["gender"] in ("male", "female") and p["appearance"] and p["portrait"] for p in people)
    lib = [{**people[0], "sprites": {"neutral": "/api/media/aaa", "shaken": "/api/media/bbb"}}]
    content = {"characters": [{"id": "a", "personId": people[0]["id"]}, {"id": "b", "personId": "nope"}, {"id": "c"}]}
    assert apply_people(content, lib) == ["a"]
    assert content["characters"][0]["sprites"]["shaken"] == "/api/media/bbb" and "sprites" not in content["characters"][1]
    assert people[0]["id"] in people_brief(people)


def test_normalize_keeps_one_police_record():
    """모든 증거를 현장 단서에 연결한 생성 결과 → 하나(문서 우선)를 경찰 기록으로 돌려 검증 통과 (재시도 3번을 다 쓰고 실패하던 문제)"""
    from batch_app.generator import normalize
    content = {"difficulty": 1,
               "evidence": [{"id": "E1", "media": {"type": "photo"}}, {"id": "E2", "media": {"type": "document"}},
                            {"id": "E3", "media": {"type": "photo"}}],
               "investigation": {"locations": [{"photo": {"hotspots": []}, "clues": [
                   {"id": "C1", "evidenceId": "E1"}, {"id": "C2", "evidenceId": "E2"}, {"id": "C3", "evidenceId": "E3"}]}]}}
    normalize(content)
    linked = [c.get("evidenceId") for c in content["investigation"]["locations"][0]["clues"]]
    assert linked == ["E1", None, "E3"]                       # 문서 E2 가 경찰 기록으로
    two = {"evidence": [{"id": "E1"}, {"id": "E2"}],
           "investigation": {"locations": [{"photo": {"hotspots": []}, "clues": [{"id": "C1", "evidenceId": "E1"}, {"id": "C2", "evidenceId": "E2"}]}]}}
    normalize(two)                                             # 현장 증거가 2개뿐이면 건드리지 않음 (현장 최소 2개 규칙)
    assert [c["evidenceId"] for c in two["investigation"]["locations"][0]["clues"]] == ["E1", "E2"]


def test_normalize_repairs_common_slips():
    """00:00 배치가 3번 모두 실패한 실수들 — 1글자 별칭 · 한 증거가 두 단서에 · truth.title 없음 — 을 코드가 고친다"""
    from batch_app.generator import normalize
    content = {"title": "시험 사건", "truth": {"body": "진실"},
               "evidence": [{"id": "E1", "aliases": ["컵", "종이컵"]}, {"id": "E2"}, {"id": "E3"}, {"id": "E4"}],
               "investigation": {"locations": [{"photo": {"hotspots": []}, "clues": [
                   {"id": "C1", "evidenceId": "E2"}, {"id": "C2", "evidenceId": "E2"}, {"id": "C3", "evidenceId": "E3"}]}]}}
    normalize(content)
    assert content["evidence"][0]["aliases"] == ["종이컵"]
    assert [c["evidenceId"] for c in content["investigation"]["locations"][0]["clues"]] == ["E2", None, "E3"]
    assert content["truth"]["title"] == "「시험 사건」의 진실"


def test_normalize_gives_every_case_a_music_tone():
    """배치 사건도 분위기(음악) 카테고리가 꼭 붙는다 — serious · 빈값은 내용으로 골라 준다"""
    from batch_app.generator import normalize
    for content, want in (({"tone": "absurd", "title": "x"}, "absurd"),
                          ({"tone": "serious", "title": "치매 어머니의 유언장"}, "sad"),
                          ({"title": "손녀를 위해 훔친 분유"}, "touching"),
                          ({"tone": "touching", "title": "x"}, "touching"),
                          ({"title": "탕비실 원두 실종 소동"}, "humorous"),
                          ({"tone": "serious", "title": "격납고의 시신"}, "thriller"),
                          ({"title": "계약서 해석 분쟁"}, "thriller")):
        normalize(content)
        assert content["tone"] == want, (content["title"], content["tone"])


def test_horror_tone():
    """공포 분위기 — 그대로 받고, 비었으면 괴담 · 흉가 낱말로 고른다 (살인 낱말이 같이 있어도 공포가 먼저)"""
    from batch_app.generator import _ensure_tone, TONES
    assert "horror" in TONES
    c = {"tone": "horror", "title": "x"}
    _ensure_tone(c)
    assert c["tone"] == "horror"
    c = {"title": "흉가 체험 방송 중 사망 사건", "tagline": "귀신의 짓이라던 그 밤"}
    _ensure_tone(c)
    assert c["tone"] == "horror"


def test_media_quality_gate_rules():
    """공개 전 사진 품질 검사 — 빈 현장 사진 · 설명과 다른 사진 · 위치 못 찾은 조사 포인트를 잡는다"""
    from batch_app.media.studio import expectation, qa_problems
    content = {
        "evidence": [
            {"id": "E1", "name": "격납고 CCTV 영상 캡처", "description": "격납고 앞을 걷는 인물", "media": {"type": "photo", "src": "/api/media/x",
             "generated": {"verified": False, "seen": "열쇠꾸러미"}}},
            {"id": "E2", "name": "흉기 렌치", "description": "렌치", "media": {"type": "photo", "src": "/api/media/y", "generated": {"verified": True}}},
        ],
        "investigation": {"locations": [
            {"id": "L1", "name": "열람실 통로", "description": "밤의 열람실", "photo": {"hotspots": [{"label": "데스크 서랍"}],
             "generated": {"missing": ["데스크 서랍"], "candidate": "abc"}}},
            {"id": "L2", "name": "좌석", "description": "좌석", "photo": {"src": "/api/media/z", "generated": {"hotspots": "located"}}},
        ]},
    }
    probs = dict(qa_problems(content))
    assert "E1" in probs and "열쇠꾸러미" in probs["E1"]          # 설명과 다른 사진
    assert "loc:L1" in probs and "사진이 없음" in probs["loc:L1"]   # 빈 현장 사진
    assert "E2" not in probs and "loc:L2" not in probs
    assert "CCTV" in expectation(content, "E1", "cctv", content["evidence"][0]["media"])
    assert "데스크 서랍" in expectation(content, "loc:L1", "location", content["investigation"]["locations"][0]["photo"])
    assert expectation(content, "cover", "cover", {}) is None      # 분위기 사진은 검사하지 않음


def test_parse_json_repairs_bracket_mismatch():
    """2026-11-22 admin-generate: 모델이 '}]}}' 로 괄호를 하나 더 닫아 3회 모두 'Field required' 로 실패"""
    from batch_app.generator import json_error, parse_json
    extra = '{"id":"a","inv":{"locs":[{"id":"L1","clues":[{"id":"C1"}]},"description":"d"},{"id":"L2"}]},"title":"t"}'
    r = parse_json(extra)
    assert r["title"] == "t" and [l["id"] for l in r["inv"]["locs"]] == ["L1", "L2"]
    missing = '{"id":"a","ev":[{"id":"E1","aliases":["x"},{"id":"E2"}],"title":"t"}'
    assert parse_json(missing)["title"] == "t"
    assert parse_json("not json at all") == {} and json_error("{oops") is not None and json_error('{"a":1}') is None


def test_legal_scan_terms():
    """공개 전 법적 검토 — 차단 목록 · 지역 후보 (2026-11-22 '청송고택' · 'KBN' · '리*오브레전드' 사건)"""
    from batch_app.legal import scan_terms
    content = {"title": "청송고택의 속삭임", "complainant": "방송사 KBN", "facts": ["둘은 리그오브레전드 봇 듀오였다"],
               "evidence": [{"id": "E1", "name": "컨트롤 기록", "description": "원딜과 서포터가 와드를 박았다",
                             "media": {"src": "/media/KBS.png", "prompt": "삼성 로고"}}],
               "location": "해담시 월영동 PC방"}
    blocks, regions = scan_terms(content)
    terms = {t for _, t, _ in blocks}
    assert terms == {"KBN", "리그오브레전드"}                      # 경로 · 사진 지시(src · prompt)는 보지 않음
    assert {w for w, _ in regions} == {"청송고택"}                  # 월영동(실존 동)은 AI 몫 · 해담시는 가상
    clean = {"title": "기숙사 냉장고의 트러플 치킨", "facts": ["음성 메시지를 남겼다", "예산이 부족했다", "롤케이크를 먹었다"]}
    assert scan_terms(clean) == ([], [])


def test_legal_problems_without_ai_holds_on_candidates():
    # CI 에는 pytest-asyncio 가 없다 — asyncio.run 으로 (2026-11-22 Jenkins #83 실패)
    from batch_app.legal import legal_problems as _lp
    legal_problems = lambda c, r: asyncio.run(_lp(c, r))  # noqa: E731
    probs, warns = legal_problems({"title": "청송고택의 속삭임"}, None)
    assert probs and "청송고택" in probs[0][1]
    probs, _ = legal_problems({"title": "청솔고택의 속삭임"}, None)
    assert probs == []

    class FakeAI:
        async def review(self, content, hints):
            return [{"severity": "block", "category": "place", "quote": "월영동", "reason": "실존 동", "fix": "월하동"},
                    {"severity": "warn", "category": "other", "quote": "x", "reason": "참고", "fix": ""}]
    probs, warns = legal_problems({"title": "월영당"}, FakeAI())
    assert len(probs) == 1 and "월영동" in probs[0][1] and len(warns) == 1


def test_repair_testimony_drops_unbreakable_lies_and_bad_twist():
    """깰 수 없는 거짓 · 없는 증거 · 숨은 증거 경로 · 어긋난 대질 · 성립하지 않는 반전은 코드가 먼저 걷어 낸다"""
    from batch_app.generator import _repair_testimony
    c = {"evidence": [{"id": "E1"}, {"id": "E2"}], "characters": [{"id": "a"}, {"id": "b"}],
         "witnesses": [{"id": "w1", "testimony": [
             {"id": "T1", "text": "사실", "lie": False, "truth": "x", "contradictedBy": ["E1"]},
             {"id": "T2", "text": "깰 수 없는 거짓", "lie": True, "contradictedBy": ["E9"], "truth": "t"},
             {"id": "T3", "text": "깰 수 있는 거짓", "lie": True, "contradictedBy": ["E2", "E9"], "truth": "t", "unlocks": "E5",
              "conflictsWith": "w2:T7"}]},
             {"id": "w2", "testimony": [{"id": "T1", "text": "다른 증인", "conflictsWith": "w1:T2"}]}],
         "twist": {"kind": "hidden_culprit", "culprit": "a", "witnessId": "w1", "reveal": "진범은 a"}}
    _repair_testimony(c)
    t = c["witnesses"][0]["testimony"]
    assert [s["text"] for s in t] == ["사실", "깰 수 있는 거짓"] and [s["id"] for s in t] == ["T1", "T2"]
    assert t[0]["contradictedBy"] == [] and t[0]["truth"] == ""                 # 사실 문장은 깨는 증거가 없다
    assert t[1]["contradictedBy"] == ["E2"] and "unlocks" not in t[1] and "conflictsWith" not in t[1]
    assert c["twist"]["culprit"] == "a"                                          # 그 증인에게 거짓이 남아 있으니 반전 유지
    c["twist"]["culprit"] = "nobody"
    _repair_testimony(c)
    assert c["twist"] is None


def test_twist_is_occasional_by_difficulty():
    from batch_app.generator import twist_for
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(400)]
    assert not any(twist_for(d, 1) for d in days)                                # 쉬움엔 반전 없음
    rate = sum(twist_for(d, 3) for d in days) / len(days)
    assert 0.25 < rate < 0.45                                                    # 어려움 ≈ 35% — 매일은 아니다
    assert [twist_for(d, 3) for d in days[:20]] == [twist_for(d, 3) for d in days[:20]]   # 재실행해도 같은 답


def test_gemini_provider_really_verifies_photos():
    """2026-11-22: match_located 가 클래스 한가운데 끼면서 verify 가 그 함수 안으로 들어가 버려
    기본 구현(늘 통과)이 불리고 있었다 — 사진 검수가 꺼진 채 배포됨. 메서드가 실제로 있는지 지킨다"""
    from batch_app.media.provider import CloudflareMediaProvider, GeminiMediaProvider, MediaProvider
    assert GeminiMediaProvider.verify is not MediaProvider.verify
    assert "verify" in GeminiMediaProvider.__dict__ and "locate" in GeminiMediaProvider.__dict__
    assert CloudflareMediaProvider.verify is not MediaProvider.verify


def test_horror_variety_figures_and_motifs():
    """공포 사건마다 비슷하지 않게 — 한 사건 안 장소마다 다른 형체, 최근 사건의 소재는 피함"""
    from batch_app.generator import HORROR_MOTIFS, horror_motif, with_tone_guide
    from batch_app.media.horror import FIGURES, figures_for_case
    assert len(FIGURES) >= 12
    figs = figures_for_case("case-a", 4)
    assert len(set(figs)) == 4 and figs == figures_for_case("case-a", 4)          # 겹치지 않고 다시 돌려도 같다
    assert figures_for_case("case-a", 4) != figures_for_case("case-b", 4)
    recent = " ".join(kw for kw, _ in HORROR_MOTIFS[:-1])                         # 하나만 남기고 최근에 다 씀
    assert HORROR_MOTIFS[-1][1] in horror_motif("s1", recent)
    picked = {horror_motif(f"s{i}") for i in range(40)}
    assert len(picked) >= 6
    assert "소재" in with_tone_guide("tone 필드 값: horror", seed="x") and with_tone_guide("tone 필드 값: humorous") == "tone 필드 값: humorous"
