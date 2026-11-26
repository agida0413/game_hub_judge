"""
공포 사건 연출 — 현장 사진의 비친 형체 · 설명되지 않는 끝 장면 (batch_app/media/horror.py)

  기준을 넘지 못한 사진은 다시 (최대 3번) · 통과해도 형체 둘레만 원본에 덧댄다 · 미디어 필드만 바꾼다 · 다시 돌려도 안전
"""
import asyncio
import copy
import io

from PIL import Image, ImageDraw

from makgan_contract.catalog import content_of, media_url, referenced_assets, strip_media
from makgan_contract.models import Case
from makgan_contract.seeds import story_example
from batch_app.catalog.base import CaseSource, MediaAsset
from batch_app.catalog.memory import MemoryCaseCatalog
from batch_app.events import EventPublisher
from batch_app.media.horror import HorrorStudio, composite, judge, pick_region
from batch_app.media.provider import MediaProvider

FIG = (820, 300, 880, 600)   # 가짜 모델이 그리는 형체 자리 (1000 기준 x0, y0, x1, y1)


def photo(seed: int, size=(800, 450)) -> bytes:
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for x in range(0, size[0], 80):          # 무늬 — 원본과 다른 곳이 있으면 드러나게
        d.rectangle((x, 0, x + 79, size[1]), fill=((x // 4 + seed * 40) % 200 + 40, 90, 60))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


class FakeEditor(MediaProvider):
    """기준 이미지에 어두운 형체를 그려 돌려준다 (다른 크기로 — 화면 비율만 같게). 비교 결과는 차례대로"""
    name, image_model, supports_edit = "fake", "fake-edit", True

    def __init__(self, visibility=(4, 2)):
        self.visibility, self.calls, self.prompts, self.writes = list(visibility), 0, [], 0

    async def generate_image(self, prompt, *, aspect="4:3", reference=None, **kw):
        self.prompts.append(prompt)
        img = Image.open(io.BytesIO(reference)).convert("RGB").resize((640, 360))
        W, H = img.size
        x0, y0, x1, y1 = FIG
        ImageDraw.Draw(img).ellipse((x0 * W / 1000, y0 * H / 1000, x1 * W / 1000, y1 * H / 1000), fill=(10, 10, 12))
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()

    async def locate(self, image, mime, labels):
        return {}

    async def compare_edit(self, original, edited, mime):
        vis = self.visibility[min(self.calls, len(self.visibility) - 1)]
        self.calls += 1
        return {"figure": True, "box_2d": [FIG[1], FIG[0], FIG[3], FIG[2]], "visibility": vis, "face": False,
                "gore": False, "changed": False, "note": "문틈의 그림자"}

    async def write_json(self, system, prompt, schema, model):
        self.writes += 1
        return {"text": "그날 밤 방명록의 마지막 줄은, 아무도 쓴 적이 없다고 했다.", "prompt": "in the dark hallway at the right edge"}


async def horror_catalog():
    cat = MemoryCaseCatalog(events=EventPublisher())
    c = copy.deepcopy(story_example())
    c["id"], c["tone"], c["difficulty"] = "horror-1", "horror", 4
    for i, loc in enumerate(c["investigation"]["locations"]):
        a = await cat.put_asset(MediaAsset(id=MediaAsset.make_id(photo(i)), mime="image/png", data=photo(i), kind="image"))
        loc["photo"]["src"] = media_url(a.id)
    for i, m in enumerate(c["behind"]["images"]):
        a = await cat.put_asset(MediaAsset(id=MediaAsset.make_id(photo(10 + i)), mime="image/png", data=photo(10 + i), kind="image"))
        m["src"] = media_url(a.id)
    await cat.save(Case.model_validate(c), source=CaseSource.MANUAL)
    plain = copy.deepcopy(c)
    plain["id"], plain["tone"] = "plain-1", "dramatic"
    await cat.save(Case.model_validate(plain), source=CaseSource.MANUAL)
    return cat


def test_horror_studio_adds_apparitions_and_unexplained_safely():
    async def body():
        cat = await horror_catalog()
        before = content_of((await cat.record("horror-1")).case)
        fake = FakeEditor(visibility=(4, 2, 2, 2, 2, 2, 2))
        studio = HorrorStudio(cat, fake, max_width=800)
        n_locs = len(before["investigation"]["locations"])
        assert HorrorStudio.needs((await cat.record("horror-1")).case) == [f"loc:{l['id']}" for l in before["investigation"]["locations"]] + ["unexplained"]
        assert HorrorStudio.needs((await cat.record("plain-1")).case) == []          # 공포 사건만

        report = await studio.attach("horror-1")
        assert all(r.startswith("ok") for r in report.values()), report
        assert fake.calls == n_locs + 1 + 1                     # 첫 장면은 '너무 뚜렷함(4)' → 한 번 더
        assert "far too noticeable" in fake.prompts[1]          # 다시 할 때 이유를 붙인다
        assert fake.writes == 1                                 # 끝 장면 글은 예전 사건이라 여기서 씀

        after = content_of((await cat.record("horror-1")).case)
        assert strip_media(after) == strip_media(before)        # 게임 내용은 그대로 (미디어만)
        for loc in after["investigation"]["locations"]:
            app = loc["photo"]["apparition"]
            assert app["src"].startswith("/api/media/") and app["src"] != loc["photo"]["src"]
            assert 80 <= app["x"] <= 90 and 25 <= app["y"] <= 65 and 5 <= app["r"] <= 30
            # 형체 둘레 밖은 원본과 똑같다 (덧댄 것)
            orig = Image.open(io.BytesIO((await cat.asset(loc["photo"]["src"].rsplit("/", 1)[1])).data)).convert("RGB")
            var = Image.open(io.BytesIO((await cat.asset(app["src"].rsplit("/", 1)[1])).data)).convert("RGB")
            assert var.size == orig.size
            assert max(abs(a - b) for a, b in zip(orig.getpixel((40, 40)), var.getpixel((40, 40)))) <= 6   # 왼쪽 위 — 손대지 않음
            assert sum(var.getpixel((int(0.85 * 800), int(0.45 * 450)))) < 120                          # 형체 자리 — 어둡게
        u = after["behind"]["unexplained"]
        assert u["text"].startswith("그날 밤") and u["image"].startswith("/api/media/")
        ids = set(referenced_assets(after))
        assert u["image"].rsplit("/", 1)[1] in ids and all(l["photo"]["apparition"]["src"].rsplit("/", 1)[1] in ids
                                                          for l in after["investigation"]["locations"])

        # 화면에 내보내는 사건의 진실 — 글 · 사진만 (지시문 · 생성 기록 없이)
        dumped = (await cat.record("horror-1")).case.behind.dump()
        assert set(dumped["unexplained"]) == {"text", "image"}

        # 다시 돌려도 안전 — 이미 있으면 아무것도 하지 않는다
        again = await studio.attach("horror-1")
        assert list(again.values())[0].startswith("skip") and fake.calls == n_locs + 2
        # 공포 사건이 아니면 손대지 않는다
        assert (await studio.attach("plain-1"))["horror"].startswith("skip")
    asyncio.run(body())


def test_horror_studio_gives_up_after_three_tries_without_breaking_the_case():
    async def body():
        cat = await horror_catalog()
        before = content_of((await cat.record("horror-1")).case)
        fake = FakeEditor(visibility=(5,))                      # 늘 너무 뚜렷함 → 붙이지 않는다
        report = await HorrorStudio(cat, fake, max_width=800).attach("horror-1", parts=("apparition",))
        assert all(r.startswith("failed") for r in report.values())
        assert fake.calls == 3 * len(before["investigation"]["locations"])
        assert content_of((await cat.record("horror-1")).case) == before
    asyncio.run(body())


def test_judge_and_placement_rules():
    ok = {"figure": True, "visibility": 2, "face": False, "gore": False, "changed": False}
    assert judge(ok, 3.0)[0]
    assert not judge({**ok, "visibility": 4}, 3.0)[0]
    assert not judge({**ok, "visibility": 1}, 3.0)[0]
    assert not judge({**ok, "face": True}, 3.0)[0]
    assert not judge({**ok, "changed": True}, 3.0)[0]
    assert not judge(ok, 30.0)[0]                                # 숫자로 봐도 나머지가 많이 바뀜
    assert not judge({}, None)[0]                                 # 비전 모델 없음 → 불합격
    # 단서(조사 포인트)가 왼쪽에 몰려 있으면 형체는 오른쪽에
    x, _, words = pick_region([{"x": 15, "y": 40}, {"x": 30, "y": 60}], "c:L1")
    assert x > 50 and "right" in words
    # 덧대기 — 바깥은 원본 그대로
    a = Image.new("RGB", (200, 100), (100, 100, 100))
    b = Image.new("RGB", (200, 100), (0, 0, 0))
    out, spot = composite(a, b, (160, 30, 180, 70))
    assert out.getpixel((10, 10)) == (100, 100, 100) and out.getpixel((170, 50))[0] < 30
    assert 80 <= spot["x"] <= 90 and spot["r"] >= 5


def test_generator_keeps_unexplained_only_for_horror():
    from batch_app.generator import _ensure_unexplained
    c = {"tone": "horror", "behind": {"unexplained": {"text": "  그날 밤   마지막 줄은 " + "가" * 100, "prompt": "left edge"}}}
    _ensure_unexplained(c)
    assert c["behind"]["unexplained"]["text"].startswith("그날 밤 마지막 줄은") and len(c["behind"]["unexplained"]["text"]) == 80
    d = {"tone": "sad", "behind": {"unexplained": {"text": "무언가"}}}
    _ensure_unexplained(d)
    assert "unexplained" not in d["behind"]


def test_cli_dry_run_prints_targets_and_cost(capsys):
    from types import SimpleNamespace

    from batch_app.cli import _horror_cases

    async def body():
        cat = await horror_catalog()
        args = SimpleNamespace(cases="horror-1,plain-1", parts="apparition,unexplained", force=False, dry_run=True)
        assert await _horror_cases(args, None, cat) == 0
    asyncio.run(body())
    out = capsys.readouterr().out
    assert "plain-1: 공포 사건이 아님" in out and "대상 1건" in out and "horror-1" in out and "$" in out
