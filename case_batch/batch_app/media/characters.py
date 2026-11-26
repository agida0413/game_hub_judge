"""
캐릭터 이미지 (반실사 · 투명 배경) — 재판장 · 검사 · 변호인(고정 배역)과 사건마다의 증인

  python -m batch_app cast generate [--roles judge,…] [--moods …] [--force]
  python -m batch_app media sprites <사건ID> [--who doyun,…] [--force]

같은 얼굴 유지: 기본(neutral) 이미지를 먼저 만들고, 그것을 참조 이미지로 넣어 '표정만' 바꾼다
배경: 단색 녹색으로 생성 → 오려 내서 투명 WebP (media/images.cut_out_green) → 법정 무대 위에 올린다
"""
import io
import logging
from typing import Dict, Iterable, List, Optional

from PIL import Image

from makgan_contract.catalog import CAST_MOODS, CAST_ROLES, WITNESS_MOODS, asset_id_of, content_of
from makgan_contract.events import CAST_UPDATED
from makgan_contract.models import Case

from batch_app.catalog.base import CaseCatalog, CatalogError, MediaAsset
from batch_app.media.images import cut_out_green
from batch_app.media.provider import MediaError, MediaProvider

logger = logging.getLogger(__name__)

STYLE = ("Semi-realistic digital painting character illustration for a Korean courtroom visual-novel game: "
         "painterly but detailed face, realistic proportions, soft cinematic key light from the upper left, subtle rim light. "
         "Not a photo, not anime, not chibi. Composition: waist-up portrait, facing the viewer, centered, "
         "top of the head near the top edge with a small margin, body visible down to the waist. "
         "Background: perfectly flat solid pure green (#00FF00), no gradient, no floor, no shadow on the background, "
         "no props, no text, no watermark.")

CAST = {
    "judge": ("A Korean presiding judge in his late fifties, short neatly combed graying hair, thin rimless glasses, "
              "calm and dignified face with faint wrinkles, wearing a plain black judicial robe without buttons, "
              "a white shirt collar, and a narrow dark-gold trim on the robe collar."),
    "prosecution": ("A Korean female prosecutor in her early forties, sharp chin-length black bob haircut, focused confident eyes, "
                    "light natural makeup, wearing a plain black court robe without buttons with a narrow dark crimson trim on the "
                    "collar over a white blouse."),
    "defense": ("A Korean male defense attorney in his early thirties, short neat black hair, earnest determined face, "
                "wearing a plain black court robe without buttons with a narrow navy-blue trim on the collar over a white shirt "
                "and a dark tie."),
}
# 가리킬 때 팔 방향 — 검사는 화면 오른쪽(변호인 쪽), 변호인은 왼쪽(검사 쪽)으로
POINT_DIR = {"prosecution": "right", "defense": "left", "judge": "right"}

MOODS = {
    "neutral": "neutral and composed, attentive look",
    "stern": "stern and strict, brows lowered, eyes narrowed, mouth pressed firmly",
    "smug": "confident with a slight knowing smirk, one eyebrow subtly raised",
    "shaken": "nervous and shaken, worried brows, eyes glancing away, a small bead of sweat on the temple",
    "surprised": "startled and surprised, eyes wide, eyebrows raised, mouth slightly open",
    "point": ("determined and forceful, pointing sharply with one arm extended toward the viewer's {dir}, index finger out, "
              "the whole arm and hand inside the frame"),
}

KEEP = ("Same person, same outfit, same lighting and the same flat pure green (#00FF00) background as the reference image. "
        "Keep exactly the same camera distance, crop and framing: the head must be the same size and at the same position, "
        "body visible down to the waist — do not zoom in. Keep the face identity, hairstyle, clothing and accessories "
        "exactly the same (do not add or remove buttons, badges or jewelry). Change only: ")


def _on_green(webp: bytes) -> bytes:
    """저장된 투명 이미지를 녹색 배경에 다시 얹어 참조 이미지로 (다음 표정을 같은 얼굴로 만들 때)"""
    sprite = Image.open(io.BytesIO(webp)).convert("RGBA")
    bg = Image.new("RGBA", sprite.size, (0, 255, 0, 255))
    bg.alpha_composite(sprite)
    out = io.BytesIO()
    bg.convert("RGB").save(out, "PNG")
    return out.getvalue()


class CharacterStudio:
    def __init__(self, catalog: CaseCatalog, provider: Optional[MediaProvider]):
        self.catalog, self.provider = catalog, provider

    def _need_provider(self):
        if not self.provider:
            raise MediaError("이미지 모델이 설정되지 않았습니다 (MEDIA_PROVIDER=gemini + GEMINI_API_KEY)")

    async def _make(self, description: str, mood: str, *, reference: Optional[bytes], direction: str,
                    meta: dict) -> MediaAsset:
        mood_text = MOODS[mood].format(dir=direction)
        if reference is None:
            prompt = f"{STYLE}\n{description}\nExpression: {mood_text}."
        else:
            prompt = f"{KEEP}the facial expression{' and pose' if mood == 'point' else ''} — {mood_text}."
        raw = await self.provider.generate_image(prompt, aspect="4:5", reference=reference)
        webp, w, h = cut_out_green(raw)
        asset = MediaAsset(id=MediaAsset.make_id(webp), mime="image/webp", data=webp, kind="image", width=w, height=h,
                           meta={**meta, "mood": mood, "model": self.provider.image_model, "prompt": prompt[:2000]})
        return await self.catalog.put_asset(asset)

    async def _sprite_set(self, description: str, moods: Iterable[str], existing: Dict[str, str], *, force: bool,
                          direction: str, meta: dict) -> Dict[str, str]:
        """기본(neutral) → 나머지 표정. 이미 있는 건 건너뜀(force 면 새로). 반환: 새로 만든 {mood: src}"""
        made: Dict[str, str] = {}
        base_src = existing.get("neutral")
        moods = list(moods)
        # 기본 얼굴은 없을 때, 또는 neutral 을 명시해 다시 만들 때만 (--moods shaken --force → 그 표정만 다시)
        if not base_src or (force and "neutral" in moods):
            base = await self._make(description, "neutral", reference=None, direction=direction, meta=meta)
            made["neutral"] = base.url
            base_data = base.data
        else:
            base_asset = await self.catalog.asset(asset_id_of(base_src))
            if not base_asset:
                raise CatalogError(f"기본 이미지 {base_src} 를 찾을 수 없습니다 (--force 로 다시 생성)")
            base_data = base_asset.data
        reference = _on_green(base_data)
        for mood in moods:
            if mood == "neutral":
                continue
            if mood in existing and not force and "neutral" not in made:   # 이미 있고 기본 얼굴도 그대로면 건너뜀
                continue
            try:
                asset = await self._make(description, mood, reference=reference, direction=direction, meta=meta)
                made[mood] = asset.url
            except MediaError as e:
                logger.warning(f"표정 생성 실패 mood={mood} error={e}")
        return made

    # ------------------------------------------------------------------ 고정 배역
    async def generate_cast(self, roles: Iterable[str] = CAST_ROLES, moods: Iterable[str] = CAST_MOODS,
                            force: bool = False) -> Dict[str, Dict[str, str]]:
        self._need_provider()
        current = await self.catalog.cast()
        report = {}
        from makgan_contract.seeds import load_judges
        roster = {f"judge-{j['id']}": j["appearance"] for j in load_judges()}   # 재판장 명단 — 재판마다 한 명 배정
        for role in roles:
            desc = CAST.get(role) or roster.get(role)
            if not desc:
                raise CatalogError(f"알 수 없는 배역: {role} ({', '.join([*CAST, *roster])})")
            made = await self._sprite_set(desc, moods, current.get(role, {}), force=force,
                                          direction=POINT_DIR.get(role, "right"), meta={"cast": role})
            for mood, src in made.items():
                await self.catalog.set_cast_sprite(role, mood, asset_id_of(src))
            report[role] = made
        if any(report.values()):
            await self.catalog.events.emit(CAST_UPDATED)
        return report

    async def generate_court(self, force: bool = False) -> str:
        """법정 배경 한 장 (cast_sprites 의 scene/court) — 재판장 자리를 비워 둔 실사풍 법정"""
        from batch_app.media.images import to_webp
        from batch_app.media.studio import COURT_PROMPT, HERO_MODEL
        self._need_provider()
        if (await self.catalog.cast()).get("scene", {}).get("court") and not force:
            return "이미 있음 (--force 로 다시)"
        extra = {"model": HERO_MODEL} if HERO_MODEL and getattr(self.provider, "name", "") == "gemini" else {}
        raw = await self.provider.generate_image(COURT_PROMPT, aspect="16:9", **extra)
        webp, w, h = to_webp(raw, max_width=1920, quality=82)
        asset = await self.catalog.put_asset(MediaAsset(id=MediaAsset.make_id(webp), mime="image/webp", data=webp,
                                                        kind="image", width=w, height=h, meta={"cast": "scene/court"}))
        await self.catalog.set_cast_sprite("scene", "court", asset.id)
        await self.catalog.events.emit(CAST_UPDATED)
        return asset.url

    # ------------------------------------------------------------------ 인물 라이브러리 (사건과 무관한 증인 얼굴 세트)
    async def generate_people(self, ids: Optional[List[str]] = None, force: bool = False,
                              moods: Iterable[str] = WITNESS_MOODS, concurrency: int = 4) -> Dict[str, Dict[str, str]]:
        """seeds/people.json 의 인물마다 표정 세트를 만들고, 한 명 끝날 때마다 파일에 저장 (도중에 멈춰도 남는다)"""
        import asyncio
        import json
        from makgan_contract.seeds import PEOPLE, load_people
        self._need_provider()
        people = load_people()
        targets = [p for p in people if (not ids or p["id"] in ids) and (force or not p.get("sprites", {}).get("neutral")
                                                                           or set(moods) - set(p.get("sprites", {})))]
        lock, sem, report = asyncio.Lock(), asyncio.Semaphore(concurrency), {}

        async def one(person):
            async with sem:
                try:
                    made = await self._sprite_set(person["appearance"] + " Everyday modern Korean look.", moods,
                                                  person.get("sprites") or {}, force=force, direction="right",
                                                  meta={"person": person["id"]})
                except (MediaError, CatalogError) as e:
                    logger.warning(f"인물 생성 실패 person={person['id']} error={e}")
                    report[person["id"]] = {"error": str(e)[:200]}
                    return
                async with lock:
                    person["sprites"] = {**(person.get("sprites") or {}), **made}
                    PEOPLE.write_text(json.dumps(people, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
                report[person["id"]] = made
                logger.info(f"인물 완료 {person['id']} {sorted(made)}")

        await asyncio.gather(*(one(p) for p in targets))
        return report

    # ------------------------------------------------------------------ 사건의 증인 (인물)
    async def generate_witnesses(self, case_id: str, who: Optional[List[str]] = None, force: bool = False,
                                 moods: Iterable[str] = WITNESS_MOODS) -> Dict[str, Dict[str, str]]:
        self._need_provider()
        rec = await self.catalog.record(case_id)
        if not rec:
            raise CatalogError(f"없는 사건: {case_id}")
        content = content_of(rec.case)
        witness_people = {w["characterId"] for w in content.get("witnesses", [])}
        report = {}
        for ch in content.get("characters", []):
            if ch["id"] not in witness_people or (who and ch["id"] not in who):
                continue
            age = f"{ch['age']}-year-old " if ch.get("age") else ""
            desc = (f"A Korean {age}person: {ch['name']}, {ch.get('occupation') or ch['role']}. "
                    f"Personality and look (Korean): {ch['description']} "
                    "Everyday modern Korean clothing that fits the occupation.")
            made = await self._sprite_set(desc, moods, ch.get("sprites") or {}, force=force, direction="right",
                                          meta={"case": case_id, "character": ch["id"]})
            if made:   # 한 사람씩 바로 저장 — 도중에 한도 · 오류로 멈춰도 만든 것은 남는다
                ch["sprites"] = {**(ch.get("sprites") or {}), **made}
                await self.catalog.update_media(case_id, Case.model_validate(content))
            report[ch["id"]] = made
        return report
