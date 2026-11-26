"""
공포 연출 — 공포(tone=horror) 사건의 '진실 전' 체험을 무섭게 (결론이 늘 '사람의 짓' 이어도, 가는 길은 섬뜩하게)

  python -m batch_app media horror --cases all|<ID,…> [--parts apparition,unexplained] [--force] [--dry-run]

만드는 것 (모두 미디어 필드만 — 게임 내용은 그대로, 몇 번을 다시 돌려도 안전)
  1. 비친 형체 (location.photo.apparition {src, x, y, r})
     현장 사진을 기준 이미지로 주고 '그대로 두고 희미한 형체 하나만' 고친다 → 비전 모델이 원본과 비교해
     형체가 있는가 · 너무 뚜렷하지 않은가 · 얼굴 · 피 없음 · 나머지가 그대로인가를 본다 (어긋나면 이유를 붙여 다시, 최대 2번 더)
     통과한 사진도 형체 둘레만 원본 위에 부드럽게 덧댄다 → 나머지 픽셀은 원본과 똑같다 (화면이 그 둘레만 잠깐 겹쳐 보인다)
  2. 설명되지 않는 끝 장면 (behind.unexplained {text, image})
     진실이 다 밝혀진 뒤에도 하나 남는 작은 어긋남 한 줄 + 마지막 사진의 구석에 희미한 형체.
     새 사건은 생성기가 글(text · prompt)을 쓰고, 예전 사건은 여기서 진실 · 비하인드로 글을 쓴다
원칙: 놀래키는 얼굴 · 피 · 귀신 형상은 그리지 않는다. 형체는 '거기 누가 서 있었던 것 같은' 정도까지
"""
import hashlib
import io
import logging
import math
import os
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat

from makgan_contract.catalog import asset_id_of, content_of
from makgan_contract.models import Case
from batch_app.catalog.base import CatalogError, MediaAsset
from batch_app.media.images import to_webp
from batch_app.media.provider import MediaError, MediaProvider

logger = logging.getLogger(__name__)

# 고치기는 원본을 얼마나 그대로 두느냐가 전부 — 고품질 모델 (비우면 공급자 기본)
EDIT_MODEL = os.getenv("MEDIA_HORROR_MODEL", os.getenv("MEDIA_HERO_MODEL", "gemini-3-pro-image"))
TEXT_MODEL = os.getenv("CASE_GENERATOR_MODEL", "gemini-3.8-flash")
PARTS = ("apparition", "unexplained")
MAX_TRIES = 3                      # 처음 1번 + 다시 2번

# 형체의 모습 · 자리 — 12가지. 사건마다 매번 비슷하지 않게 (사용자 요청 2026-11-22)
#   한 사건 안에서는 장소마다 겹치지 않게 고르고(사건 ID 로 섞은 순서), 다시 돌려도 같은 결과
FIGURES = (
    "standing perfectly still in a dark doorway or the narrow gap of a half-open door, half hidden by the door frame",
    "standing at the far end of a corridor or at the very back of the room, almost swallowed by the shadows",
    "standing behind a curtain, frosted glass or a thin screen, only its vague outline pressing through",
    "seen only as a reflection in a window, mirror or dark glass surface — not present in the room itself",
    "a small, child-sized figure sitting hunched on a staircase step or in a far corner, head bowed",
    "a figure with long dark hair standing very close to a wall with its back to the camera, facing the wall",
    "only a pair of bare feet and lower legs visible in the dark gap under a door or under a bed",
    "a figure crouched low under a table, desk or bench in the shadows, hugging its knees",
    "half of a body leaning out from behind a pillar, wardrobe or wall edge, the rest hidden",
    "a tall, unnaturally thin silhouette standing outside, seen faintly through a window at night",
    "a dark figure sitting motionless on a chair or bench at the edge of the room, as if waiting",
    "a figure standing in the far background of the outdoor scene (between trees, by a gate or at the end of a path), barely separable from the dark",
)
EDIT_RULES = (
    "Keep EVERYTHING else exactly identical: same framing and crop, same camera position, same lens, same lighting, "
    "same colors and white balance, same film grain and noise, same objects in the same places. Do not clean up, "
    "sharpen, relight, restyle or recompose the photo. Do not add text.\n"
    "The figure must be VERY subtle and ambiguous: a dark, low-contrast, slightly soft human silhouette, as if someone "
    "was really standing there when the shutter fired. It is small (about {size} of the frame height), partially "
    "occluded, and blends into the existing shadows. Someone glancing at the photo should NOT notice it; on a second "
    "look it should quietly feel wrong.\n"
    "Strictly no face details (no eyes, no mouth), no glowing eyes, no pale ghost makeup, no transparency/double-exposure "
    "effect, no blood, no wounds, no hands reaching out, no horror-movie styling. Realistic photography only."
)
APPARITION_PROMPT = (
    "Edit this photograph of a real place (Korean mystery game, investigation photo).\n"
    "Add exactly ONE faint human-like figure {figure}, located in the {region}{spot}.\n" + EDIT_RULES
)
UNEXPLAINED_PROMPT = (
    "Edit this photograph (the last scene of a Korean mystery story).\n"
    "Add exactly ONE faint human-like figure near an edge or corner of the frame, away from the center: {figure}\n"
    + EDIT_RULES
)

UNEXPLAINED_SYSTEM = (
    "당신은 공포 추리 게임 '최후의 변론' 의 에필로그 작가입니다. 사건의 진실(사람의 짓)이 다 밝혀진 뒤, 시네마틱 맨 끝에 "
    "조용히 남는 '설명되지 않는 한 장면' 을 씁니다.\n"
    "규칙\n"
    "- text: 한국어 한두 문장, 45자 이내. 담담한 서술체. 진실과 모순되지 않는 작은 어긋남 하나 "
    "(예: '그날 밤 방명록의 마지막 줄은, 아무도 쓴 적이 없다고 했다.' · '경비실 모니터에는, 그 뒤로도 가끔 복도 끝 불이 켜진다.').\n"
    "- 사건의 결론(누가 · 왜 · 어떻게)을 뒤집거나 의심하게 만들지 않는다. 범인 · 피해자 · 증거에 대한 새 사실을 만들지 않는다.\n"
    "- 귀신 · 저주가 '있다' 고 단정하지 않는다 — 설명이 남지 않은 사실 하나를 건조하게 둘 뿐.\n"
    "- 피 · 시신 · 신체 훼손 · 자해 · 실존 장소 · 실존 인물 금지. 느낌표 · 말줄임표 남발 금지.\n"
    "- prompt: 영어 한두 문장 — 그 장면의 마지막 사진 어디에 희미한 형체를 둘지 (예: 'in the dark hallway behind the "
    "open door at the left edge'). 얼굴 · 피 · 귀신 분장 없이, 실루엣만."
)
UNEXPLAINED_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "prompt": {"type": "string"}},
    "required": ["text", "prompt"],
}


# ----------------------------------------------------------------------------- 사진 다루기
def _open(data: bytes) -> Image.Image:
    return ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _box_px(box: List[int], size: Tuple[int, int]) -> Optional[Tuple[int, int, int, int]]:
    if not isinstance(box, list) or len(box) != 4:
        return None
    try:
        ymin, xmin, ymax, xmax = (max(0, min(1000, int(v))) for v in box)
    except (TypeError, ValueError):
        return None
    if xmax <= xmin or ymax <= ymin:
        return None
    W, H = size
    return round(xmin * W / 1000), round(ymin * H / 1000), round(xmax * W / 1000), round(ymax * H / 1000)


def outside_diff(a: Image.Image, b: Image.Image, box: Tuple[int, int, int, int]) -> float:
    """형체 둘레를 뺀 나머지가 얼마나 달라졌나 (0~255 평균) — 고친 모델이 구도 · 색을 바꿨는지 숫자로"""
    W, H = a.size
    x0, y0, x1, y1 = box
    pad = max(x1 - x0, y1 - y0) // 2 + 12
    mask = Image.new("L", a.size, 255)
    ImageDraw.Draw(mask).rectangle((max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)), fill=0)
    diff = ImageChops.difference(a.filter(ImageFilter.BoxBlur(2)), b.filter(ImageFilter.BoxBlur(2))).convert("L")
    return float(ImageStat.Stat(diff, mask).mean[0])


def composite(original: Image.Image, edited: Image.Image, box: Tuple[int, int, int, int]) -> Tuple[Image.Image, dict]:
    """형체 둘레만 원본 위에 부드럽게 덧댄다 → (사진, {x, y, r} %) — 나머지 픽셀은 원본 그대로"""
    W, H = original.size
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    rx, ry = bw * 0.5 + max(10, bw * 0.45), bh * 0.5 + max(10, bh * 0.3)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(max(6, min(rx, ry) * 0.35)))
    out = Image.composite(edited, original, mask)
    r = max(rx, ry) * 1.05 / W * 100           # 화면 가림막 반경 — 가로 % (세로는 화면이 비율로)
    return out, {"x": round(cx / W * 100, 1), "y": round(cy / H * 100, 1), "r": round(min(30.0, max(5.0, r)), 1)}


def pick_region(hotspots: list, seed: str) -> Tuple[float, float, str]:
    """형체를 둘 자리 — 단서(조사 포인트)에서 먼 쪽 · 화면 가운데가 아닌 곳 (주의가 덜 가는 주변부)"""
    spots = [(float(s.get("x", 50)), float(s.get("y", 50))) for s in hotspots or [] if isinstance(s, dict)]
    cands = [(x, y) for x in (12, 26, 74, 88) for y in (32, 50)]
    h = int(hashlib.md5(seed.encode()).hexdigest(), 16)

    def score(p):
        far = min((math.hypot(p[0] - sx, p[1] - sy) for sx, sy in spots), default=60)
        return min(far, 45) + (h % 7) * 0.01 * (cands.index(p) + 1)    # 같은 조건이면 사건마다 다른 쪽
    x, y = max(cands, key=score)
    side = "left" if x < 50 else "right"
    edge = "far " if x in (12, 88) else ""
    height = "upper-middle" if y < 40 else "middle"
    return x, y, f"{edge}{side} part of the frame, {height} height"


def figure_for(seed: str) -> str:
    return FIGURES[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(FIGURES)]


def _case_figure(case_id: str, content: dict, loc_id) -> str:
    """이 사건에서 이 장소(없으면 에필로그)가 쓸 형체 — 장소 순서대로 서로 다른 것, 에필로그는 그 다음"""
    locs = [l.get("id") for l in ((content.get("investigation") or {}).get("locations") or [])]
    figs = figures_for_case(case_id, len(locs) + 1)
    return figs[locs.index(loc_id)] if loc_id in locs else figs[len(locs)]


def figures_for_case(case_id: str, count: int) -> list:
    """사건 하나에 쓸 형체들 — 사건 ID 로 섞은 순서대로, 장소마다 서로 다른 것 (그 다음 에필로그)"""
    import random
    order = list(FIGURES)
    random.Random(int(hashlib.md5(f"{case_id}:figures".encode()).hexdigest(), 16)).shuffle(order)
    return [order[i % len(order)] for i in range(count)]


def judge(check: dict, diff: Optional[float]) -> Tuple[bool, str]:
    """비교 결과 → (합격, 다시 할 때 붙일 말)"""
    if not check:
        return False, ""
    if not check.get("figure"):
        return False, "The previous attempt added NO visible figure at all. Add one faint silhouette — subtle, but really there."
    vis = int(check.get("visibility") or 0)
    if check.get("face") or check.get("gore"):
        return False, "The previous figure showed facial features or gore. Make it a featureless dark silhouette only."
    if check.get("changed") or (diff is not None and diff > 14):
        return False, ("The previous attempt changed the rest of the photo (framing, colors or objects). "
                       "Leave every other pixel exactly as in the original.")
    if vis >= 4:
        return False, "The previous figure was far too noticeable. Make it smaller, darker, lower contrast and more hidden."
    if vis <= 1:
        return False, "The previous figure was invisible. Make it slightly more present (still dark and subtle)."
    return True, ""


def estimate_case_usd(n_images: int) -> float:
    from batch_app.costs import image_price
    return n_images * image_price(EDIT_MODEL)


# ----------------------------------------------------------------------------- 스튜디오
class HorrorStudio:
    def __init__(self, catalog, provider: MediaProvider, *, max_width: int = 1600, quality: int = 82,
                 edit_model: str = EDIT_MODEL, text_model: str = TEXT_MODEL):
        self.catalog, self.provider = catalog, editor_for(provider)
        self.max_width, self.quality = max_width, quality
        self.edit_model, self.text_model = edit_model, text_model

    # -------------------------------------------------------------- 무엇이 필요한가
    @staticmethod
    def needs(case: Case, parts=PARTS, force: bool = False) -> List[str]:
        """대상 이름 목록 ('loc:L1' · 'unexplained') — 공포 사건 · 사진이 있는 곳만, 이미 있으면 빼고"""
        if case.tone != "horror":
            return []
        out = []
        if "apparition" in parts and case.investigation:
            for loc in case.investigation.locations:
                photo = loc.photo.model_dump(by_alias=True)
                if asset_id_of(photo.get("src")) and (force or not (photo.get("apparition") or {}).get("src")):
                    out.append(f"loc:{loc.id}")
        if "unexplained" in parts and case.behind and _unexplained_base(content_of(case)):
            u = case.behind.unexplained
            if force or not (u and u.image and u.text):
                out.append("unexplained")
        return out

    # -------------------------------------------------------------- 한 장 고치기
    async def _original(self, src: str) -> Tuple[Image.Image, bytes]:
        aid = asset_id_of(src)
        asset = await self.catalog.asset(aid) if aid else None
        if not asset:
            raise MediaError(f"원본 사진 파일이 없습니다: {src}")
        img = _open(asset.data)
        return img, _png(img)

    async def _edit(self, original: Image.Image, original_png: bytes, prompt: str) -> Tuple[Optional[Image.Image], dict, str]:
        """고치고 비교 — 합격할 때까지 최대 3번 → (덧댄 사진 또는 None, 자리 {x, y, r}, 결과 한 줄)"""
        W, H = original.size
        aspect = "16:9" if W / H > 1.5 else "4:3" if W / H > 1.2 else "1:1"
        note, best, last = "", None, ""
        extra = {"model": self.edit_model} if self.edit_model and getattr(self.provider, "name", "") == "gemini" else {}
        for attempt in range(MAX_TRIES):
            raw = await self.provider.generate_image(prompt + ("\nIMPORTANT: " + note if note else ""), aspect=aspect,
                                                     reference=original_png, **extra)
            edited = _open(raw).resize((W, H), Image.LANCZOS)
            check = await self.provider.compare_edit(original_png, _png(edited), "image/png")
            box = _box_px(check.get("box_2d") or [], (W, H))
            diff = outside_diff(original, edited, box) if box else None
            ok, note = judge(check, diff)
            if ok and not box:
                ok, note = False, "Add one faint silhouette that is clearly locatable."
            last = (f"try={attempt + 1} figure={check.get('figure')} vis={check.get('visibility')} "
                    f"diff={diff if diff is None else round(diff, 1)} {str(check.get('note') or '')[:60]}")
            logger.info(f"공포 연출 비교 {last}")
            if ok:
                img, spot = composite(original, edited, box)
                return img, {**spot, "visibility": int(check.get("visibility") or 0)}, last
            best = best or last
        return None, {}, last or best or "비교 실패"

    async def _store(self, img: Image.Image, case_id: str, target: str, prompt: str) -> MediaAsset:
        webp, w, h = to_webp(_png(img), max_width=self.max_width, quality=self.quality)
        asset = MediaAsset(id=MediaAsset.make_id(webp), mime="image/webp", data=webp, kind="image", width=w, height=h,
                           case_id=case_id, meta={"target": target, "model": self.edit_model, "prompt": prompt[:2000]})
        return await self.catalog.put_asset(asset)

    async def apparition(self, case_id: str, content: dict, loc: dict) -> Tuple[Optional[dict], str]:
        photo = loc["photo"]
        original, original_png = await self._original(photo["src"])
        seed = f"{case_id}:{loc['id']}"
        _, _, region = pick_region(photo.get("hotspots") or [], seed)
        spot = f" (for example near: {', '.join(s for s in _dark_spots(loc))})" if _dark_spots(loc) else ""
        prompt = APPARITION_PROMPT.format(figure=_case_figure(case_id, content, loc["id"]), region=region, spot=spot, size="12-22%")
        img, where, line = await self._edit(original, original_png, prompt)
        if img is None:
            return None, f"failed: 기준을 넘는 사진을 얻지 못함 ({line})"
        asset = await self._store(img, case_id, f"loc:{loc['id']}:apparition", prompt)
        return ({"src": asset.url, "x": where["x"], "y": where["y"], "r": where["r"],
                 "generated": {"model": self.edit_model, "assetId": asset.id, "visibility": where["visibility"],
                               "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}},
                f"ok {asset.id} ({where['x']}%, {where['y']}%) vis={where['visibility']}")

    async def write_unexplained(self, content: dict) -> dict:
        beats = "\n".join(f"- {b.get('label', '')} {b.get('text', '')}" for b in (content.get("behind") or {}).get("beats", []))
        last = _unexplained_base(content, with_caption=True)
        prompt = (f"[사건] {content.get('title')} — {content.get('summary', '')}\n"
                  f"[사건의 진실]\n{(content.get('truth') or {}).get('body', '')[:2500]}\n\n"
                  f"[사건의 진실 시네마틱]\n{beats[:2000]}\n\n"
                  f"[마지막 사진] {last[1] if last else ''}\n\n"
                  "설명되지 않는 끝 장면(text · prompt)을 JSON 으로.")
        out = await self.provider.write_json(UNEXPLAINED_SYSTEM, prompt, UNEXPLAINED_SCHEMA, self.text_model)
        text = " ".join(str(out.get("text") or "").split())[:80]
        if not text:
            raise MediaError("끝 장면 글이 비어 있습니다")
        return {"text": text, "prompt": " ".join(str(out.get("prompt") or "").split())[:400]}

    async def unexplained(self, case_id: str, content: dict, force: bool = False) -> Tuple[Optional[dict], str]:
        u = dict((content.get("behind") or {}).get("unexplained") or {})
        if force or not u.get("text"):
            u.update(await self.write_unexplained(content))
        base = _unexplained_base(content)
        if not base:
            return (u, "ok 글만 (사진 없음)") if u.get("text") else (None, "skip: 사진 없음")
        original, original_png = await self._original(base)
        seed = f"{case_id}:unexplained"
        where_hint = u.get("prompt") or _case_figure(case_id, content, None)
        prompt = UNEXPLAINED_PROMPT.format(figure=where_hint, size="10-20%")
        img, where, line = await self._edit(original, original_png, prompt)
        if img is None:
            return (u, f"글만 — 사진은 기준을 넘지 못함 ({line})") if u.get("text") else (None, f"failed: {line}")
        asset = await self._store(img, case_id, "behind:unexplained", prompt)
        u.update({"image": asset.url, "generated": {"model": self.edit_model, "assetId": asset.id, "base": asset_id_of(base),
                                                    "visibility": where["visibility"],
                                                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}})
        return u, f"ok {asset.id} 「{u['text']}」"

    # -------------------------------------------------------------- 사건 하나
    async def attach(self, case_id: str, *, parts=PARTS, force: bool = False) -> Dict[str, str]:
        """공포 사건에 연출 미디어를 만들어 붙인다 (미디어 필드만) → {대상: 결과}"""
        if not getattr(self.provider, "supports_edit", False):
            return {"horror": "skip: 이 이미지 공급자는 사진 고치기를 지원하지 않습니다 (MEDIA_PROVIDER=gemini)"}
        rec = await self.catalog.record(case_id)
        if not rec:
            raise CatalogError(f"없는 사건: {case_id}")
        todo = self.needs(rec.case, parts, force)
        if not todo:
            return {"horror": "skip: 이미 있음 (또는 공포 사건 · 사진이 아님)"}
        content = content_of(rec.case)
        report, made_loc, made_u = {}, {}, None
        for target in todo:
            try:
                if target == "unexplained":
                    made_u, report[target] = await self.unexplained(case_id, content, force)
                else:
                    loc = next(l for l in content["investigation"]["locations"] if f"loc:{l['id']}" == target)
                    app, report[target] = await self.apparition(case_id, content, loc)
                    if app:
                        made_loc[loc["id"]] = app
            except (MediaError, CatalogError) as e:
                report[target] = f"failed: {e}"
                logger.warning(f"공포 연출 실패 case={case_id} target={target} error={e}")
        if made_loc or made_u:
            # 만드는 동안 사건이 바뀌었을 수 있으니 다시 읽어서 연출 필드만
            fresh = content_of((await self.catalog.record(case_id)).case)
            for loc in (fresh.get("investigation") or {}).get("locations", []):
                if loc["id"] in made_loc:
                    loc["photo"]["apparition"] = made_loc[loc["id"]]
            if made_u and fresh.get("behind"):
                fresh["behind"]["unexplained"] = made_u
            await self.catalog.update_media(case_id, Case.model_validate(fresh))
        return report


def _dark_spots(loc: dict) -> List[str]:
    """장소 설명에 이미 있는 '형체가 숨기 좋은 곳' (문 · 복도 · 창 · 거울 · 커튼) — 있으면 그 자리를 권한다"""
    text = f"{loc.get('name', '')} {loc.get('description', '')}"
    words = {"문": "the doorway", "복도": "the corridor", "창": "the window", "거울": "the mirror", "커튼": "the curtain",
             "계단": "the stairs", "유리": "the glass"}
    return [en for ko, en in words.items() if ko in text][:2]


def _unexplained_base(content: dict, with_caption: bool = False):
    """끝 장면 사진의 바탕 — 비하인드 마지막 사진 (없으면 표지)"""
    imgs = [m for m in (content.get("behind") or {}).get("images", []) if asset_id_of(m.get("src"))]
    m = imgs[-1] if imgs else (content.get("cover") if asset_id_of((content.get("cover") or {}).get("src")) else None)
    if not m:
        return None
    return (m["src"], f"{m.get('title') or ''} {m.get('caption') or ''}".strip()) if with_caption else m["src"]


def editor_for(provider: Optional[MediaProvider]) -> Optional[MediaProvider]:
    """사진 고치기를 할 수 있는 공급자 — 저가 모드(cloudflare)도 안에 Gemini 를 들고 있으면 그것으로"""
    if getattr(provider, "supports_edit", False):
        return provider
    inner = getattr(provider, "gemini", None)
    return inner if getattr(inner, "supports_edit", False) else provider
