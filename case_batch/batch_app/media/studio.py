"""
미디어 스튜디오 — 사건의 사진 · CCTV 를 이미지 모델로 만들어 DB(media_assets)에 넣고 사건에 연결한다

  python -m batch_app media enrich <사건ID> [--only cover,gallery,evidence,cctv] [--force]
  python -m batch_app media attach <사건ID> <대상> <파일>      (직접 찍은 · 만든 이미지 · 영상 넣기)
  대상 이름: cover | gallery:0 | E3

원칙: 게임이 깨질 바에는 바꾸지 않는다
  - 조사 포인트(hotspots)가 있는 사진은, 생성된 사진에서 비전 모델이 그 물건들을 찾아야만 교체한다
      전부 찾음 → located   2/3 이상 → located_partial (못 찾은 포인트는 뺌)   그보다 적음 → 일러스트 유지(후보로만 저장)
  - 생성 프롬프트에 조사 포인트 라벨을 '반드시 보이게' 넣어, 찾을 수 있는 사진이 나오게 한다
  - CCTV 는 영상 생성 대신 키프레임 3장 → 화면이 감시카메라 영상처럼 이어 재생 (비용 · 일관성)
  - 원래 일러스트(scene)는 지우지 않는다 → 미디어를 지우면 언제든 일러스트로 돌아감
"""
import logging
import os
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from makgan_contract.catalog import content_of
from batch_app.catalog.base import CaseCatalog, CatalogError, MediaAsset
from batch_app.config import MediaConfig
from makgan_contract.models import Case
from batch_app.media.images import VIDEO_MIMES, sniff_mime, to_webp
from batch_app.media.provider import MediaError, MediaProvider

logger = logging.getLogger(__name__)
# 표지 · 현장 · 비하인드처럼 화면을 가득 채우는 사진은 고품질 모델로 (비우면 기본 모델)
HERO_MODEL = os.getenv("MEDIA_HERO_MODEL", "gemini-3-pro-image")
COURT_PROMPT = (
    "Photorealistic wide interior of a modern Korean criminal courtroom at night, seen from the gallery toward the bench. "
    "Raised dark walnut judge's bench in the center with an empty high-backed leather chair, the Korean court emblem as a "
    "plain gold circle on the wood-paneled wall behind (no readable text), prosecution desk on the left, defense desk on "
    "the right, a witness stand in front of the bench, soft warm practical lights, cinematic low-key lighting, subtle haze, "
    "depth of field, 35mm, no people, no text, no watermark. Leave the center of the bench uncluttered — a character will "
    "be composited there.")

STYLE = (
    "Photorealistic documentary photograph for a Korean courtroom mystery game. "
    "Real camera, natural imperfections, believable everyday clutter, Korean setting and Korean signage only if essential. "
    "No captions, no watermarks, no on-image text overlays, no UI. Faces of people must not be clearly identifiable. "
)
# 설명 문구는 장면을 이해시키는 참고일 뿐 — 모델이 그대로 그림 속 글자로 넣지 않게 마지막에 한 번 더 못 박는다
NO_TEXT = ("\nIMPORTANT: The Korean descriptions above are context only. Do NOT render any of them as text. "
           "The image must contain no readable letters, subtitles, labels or timestamps "
           "(only real-world printed text that is part of an object, if essential, may appear small and blurred).")
# 문서형 증거(유언장·편지·계약서 등) — 한국어 텍스트 오버레이가 사후에 추가되므로 영문 플레이스홀더만 허용
DOC_TEXT = ("\nThis evidence is a physical document (letter, will, contract, etc.). "
            "Photograph it as an object — show paper texture, edges, folds, envelope, evidence marker. "
            "CRITICAL: Use extreme shallow depth-of-field so ALL text/handwriting is completely out-of-focus and unreadable — "
            "just smeared ink strokes, NO recognizable letters or characters in ANY language. "
            "Alternatively shoot at a steep angle or distance so text is too small to read. "
            "The image must contain zero legible text. Treat this as a hard constraint.")

NOTE_TEXT = ("\nThis evidence is ONE small note (a sticky note or a small memo slip) — it is the single subject of the photo. "
             "Show only that one small note in place, filling a good part of the frame. Do NOT add any other papers, letters, "
             "documents, envelopes or hands holding paper. Any writing on it must be smeared and completely unreadable "
             "(no recognizable letters in any language).")
_NOTE_KEYWORDS = ("포스트잇", "메모지", "쪽지", "sticky note", "post-it")


def _is_small_note(ev: Optional[dict]) -> bool:
    if not ev:
        return False
    text = (ev.get("name", "") + " " + ev.get("description", "") + " " + str((ev.get("media") or {}).get("prompt", ""))).lower()
    big = ("편지", "유언", "계약", "각서", "진술서", "고소장", "letter", "contract")
    return any(k in text for k in _NOTE_KEYWORDS) and not any(k in text for k in big)


_DOC_KEYWORDS = frozenset([
    "유언장", "유서", "편지", "메모", "쪽지", "계약서", "각서", "진술서", "고소장",
    "영수증", "청구서", "명세서", "합의서", "서약서", "통지서", "고지서", "문서", "서류",
    "letter", "will", "testament", "contract", "memo", "receipt", "notice",
])
KIND_STYLE = {
    "cover": "Cinematic establishing shot at night, moody practical lighting, slight rain atmosphere, wide composition.",
    "gallery": "Crime-scene investigation photo of the location, taken with on-camera flash, slightly high angle, "
               "everything in sharp focus.",
    "location": "Wide photo of the whole place as an investigator walks in, natural available light, lived-in and cluttered, "
                "eye-level, everything in sharp focus. Objects look ordinary at a glance — the clues are subtle details "
                "(a drawer, a bulge, a dark gap, a shiny patch) that only look odd on a closer look. Nothing is labeled or highlighted.",
    "evidence": "Close-up forensic evidence photograph with on-camera flash on a neutral surface or in place, "
                "a small yellow numbered evidence marker and a forensic L-scale ruler next to the object.",
    "behind": "Cinematic film still from a Korean drama, emotional and intimate, shallow depth of field, soft natural light, "
              "muted film color grade, 35mm. The scene shows what really happened — people seen from behind, in silhouette "
              "or partially out of frame so faces are not identifiable.",
    "cctv": "Security camera still frame: high corner angle, wide-angle lens distortion, low resolution, slight noise, "
            "night infrared or dim lighting.",
}


def _targets(content: dict) -> List[Tuple[str, str, dict]]:
    """(대상 이름, 종류, media dict)"""
    out = []
    if content.get("cover"):
        out.append(("cover", "cover", content["cover"]))
    for i, g in enumerate(content.get("gallery", [])):
        out.append((f"gallery:{i}", "gallery", g))
    for loc in (content.get("investigation") or {}).get("locations", []):
        if loc.get("photo"):
            out.append((f"loc:{loc['id']}", "location", loc["photo"]))
    for i, m in enumerate((content.get("behind") or {}).get("images", [])):
        out.append((f"behind:{i}", "behind", m))
    for e in content.get("evidence", []):
        m = e.get("media")
        if m and m.get("type") == "photo":
            # CCTV · 블랙박스 · 화면 캡처인데 사진(photo)으로 온 증거 — 감식 사진 스타일(번호표 · 자)을 붙이면
            #   모델이 엉뚱한 물건을 그린다 (2026-11-22 제3격납고 E1 'CCTV 캡처' → 열쇠꾸러미 사진). 감시카메라 화면 스타일로
            out.append((e["id"], "cctv" if _is_screen_evidence(e) else "evidence", m))
        elif m and m.get("type") == "cctv":
            out.append((e["id"], "cctv", m))
    return out


def _find(content: dict, target: str) -> Tuple[str, dict]:
    for name, kind, media in _targets(content):
        if name == target:
            return kind, media
    raise CatalogError(f"대상 '{target}' 이 없습니다 — cover | gallery:N | E3 (사진 · CCTV 증거만)")


_SCREEN_KEYWORDS = ("cctv", "블랙박스", "감시카메라", "감시 카메라", "방범카메라", "영상 캡처", "영상캡처", "화면 캡처",
                    "화면캡처", "캡처 화면", "녹화 화면", "dashcam", "security camera", "surveillance", "cctv still")


def _is_screen_evidence(ev: Optional[dict]) -> bool:
    """CCTV · 블랙박스 · 화면 캡처형 증거인가 (이름 · 설명 · 캡션 · 이미지 지시문)"""
    if not ev:
        return False
    m = ev.get("media") or {}
    text = " ".join(str(x) for x in (ev.get("name"), ev.get("description"), m.get("caption"), m.get("prompt")) if x).lower()
    return any(kw in text for kw in _SCREEN_KEYWORDS)


def _is_doc_evidence(ev: Optional[dict]) -> bool:
    """증거 이름·설명에 문서형 키워드가 있으면 True — 한국어 텍스트 오버레이 대상"""
    if not ev:
        return False
    text = (ev.get("name", "") + " " + ev.get("description", "")).lower()
    return any(kw in text for kw in _DOC_KEYWORDS)


def build_prompt(content: dict, target: str, kind: str, media: dict) -> str:
    """사건 설정 + 이 사진의 설명 + 꼭 보여야 할 것(조사 포인트) → 이미지 지시문"""
    ev = next((e for e in content.get("evidence", []) if e["id"] == target), None)
    is_doc = kind == "evidence" and _is_doc_evidence(ev)
    if media.get("prompt"):
        base = media["prompt"]
        if ev and kind in ("evidence", "cctv"):
            # 생성기가 쓴 영어 지시문이 주인공을 흐리게 쓰면 엉뚱한 물건이 그려졌다 (CCTV 캡처 → 열쇠꾸러미) — 증거 이름을 못 박는다
            base += (f"\nMAIN SUBJECT (Korean context): {ev.get('name')} — {ev.get('description', '')}. "
                     "This must be the single, central, clearly recognizable subject of the photo; "
                     "no other large object or person may dominate the frame.")
    else:
        lines = [f"Setting: {content.get('location', '')} / {content.get('occurredAt', '')}.",
                 f"Story context (Korean): {content.get('summary', '')}"]
        if ev:
            lines.append(f"Subject (Korean): {ev['name']} — {ev['description']}")
            if ev.get("detail") and not is_doc:
                lines.append(f"Details (Korean): {ev['detail']}")
            if kind == "evidence":   # 감식 사진에만 번호표 (CCTV · 현장 사진에는 없음)
                lines.append(f"Evidence marker number: {target.lstrip('E')}")
        if media.get("title"):
            lines.append(f"What the photo shows (context, Korean): {media['title']}")
        if media.get("caption"):
            lines.append(f"Scene note (context, Korean): {media['caption']}")
        base = "\n".join(lines)
    must = [s["label"] for s in media.get("hotspots") or []]
    if must:
        base += "\nThese details MUST be clearly visible and recognizable in the frame (they are clues): " + "; ".join(must)
    if kind == "cctv":   # 시각 · 카메라 이름은 화면이 HTML 로 겹쳐 그린다 — 그림에 넣으면 이중으로 보임
        base += "\nDo not draw any timestamp, camera name or REC indicator; the player overlays them."
    # 포스트잇 · 메모지 같은 작은 쪽지는 편지 · 계약서용 지시(종이 질감 · 봉투 · 접힌 자국)를 붙이면 모델이 큰 문서를 함께 그린다
    #   (2026-11-22 치킨 사건 E7 '포스트잇' → 장갑 낀 손이 든 큰 갈색 문서가 화면을 차지). 작은 쪽지 하나만 보이게
    suffix = (NOTE_TEXT if _is_small_note(ev) else DOC_TEXT) if is_doc else NO_TEXT
    return STYLE + KIND_STYLE[kind] + "\n" + base + suffix


def expectation(content: dict, target: str, kind: str, media: dict) -> Optional[str]:
    """품질 검사에서 '이 사진은 이것을 보여 줘야 한다' (한국어). 표지 · 갤러리 · 비하인드는 분위기 사진이라 검사하지 않음"""
    if kind in ("evidence", "cctv"):
        ev = next((e for e in content.get("evidence", []) if e.get("id") == target), None)
        if not ev:
            return None
        base = f"증거 「{ev.get('name')}」 — {ev.get('description', '')} {ev.get('detail') or ''}".strip()
        if kind == "cctv":
            base += " (감시카메라 · 블랙박스 화면: 높은 곳에서 내려다본 장면)"
        return base
    if kind == "location":
        loc = next((l for l in (content.get("investigation") or {}).get("locations", []) if f"loc:{l.get('id')}" == target), None)
        if not loc:
            return None
        must = [s.get("label") for s in media.get("hotspots") or [] if s.get("label")]
        return f"현장 「{loc.get('name')}」 — {loc.get('description', '')}" + (f" (보여야 할 것: {', '.join(must)})" if must else "")
    return None


def qa_problems(content: dict) -> List[Tuple[str, str]]:
    """공개 전 품질 검사 — [(대상, 문제)] 비어 있으면 통과.
    빈 현장 사진 · 설명과 다른 사진 · 위치를 못 찾은 조사 포인트 · 사진 없는 사진형 증거"""
    out: List[Tuple[str, str]] = []
    for target, kind, media in _targets(content):
        g = media.get("generated") or {}
        has = bool(media.get("src") or media.get("frames") or media.get("scene"))
        if kind in ("location", "evidence", "cctv") and not has:
            out.append((target, "사진이 없음 (생성 실패 · 조사 포인트 미확인으로 후보만 남음)"))
        if g.get("verified") is False:
            out.append((target, f"설명과 다른 사진 (보인 것: {g.get('seen') or '?'})"))
        if kind == "location" and g.get("hotspots") in ("unlocated", "unlocated-used", "located_partial"):
            # 일부만 찾은 것도 막는다 — 못 찾은 단서는 사진에 없는 물건을 짚어야 하는 '찾을 수 없는 단서' 가 된다
            out.append((target, f"조사 포인트 위치를 사진에서 찾지 못함: {', '.join(g.get('missing') or [])}"))
    return out


def _scene_spots(media: dict) -> Optional[list]:
    """일러스트 기준 조사 포인트 — 이미 한 번 옮겼으면 그때 보관한 원본"""
    return (media.get("generated") or {}).get("sceneHotspots") or media.get("hotspots")


class MediaStudio:
    def __init__(self, catalog: CaseCatalog, provider: Optional[MediaProvider], cfg: MediaConfig, music="auto"):
        self.catalog, self.provider, self.cfg = catalog, provider, cfg
        # 사건 전용 배경음 — 'auto': GEMINI_API_KEY 가 있고 CASE_MUSIC 이 꺼져 있지 않으면 (테스트는 None 또는 가짜를 넘긴다)
        if music == "auto":
            from batch_app.media.sound import create_case_music
            music = create_case_music(catalog)
        self.music = music

    async def _content(self, case_id: str) -> dict:
        rec = await self.catalog.record(case_id)
        if not rec:
            raise CatalogError(f"없는 사건: {case_id}")
        return content_of(rec.case)

    async def _store(self, data: bytes, case_id: str, kind: str, meta: dict, max_width: Optional[int] = None) -> MediaAsset:
        mime = sniff_mime(data)
        if mime in VIDEO_MIMES:
            asset = MediaAsset(id=MediaAsset.make_id(data), mime=mime, data=data, kind="video", case_id=case_id, meta=meta)
        else:
            webp, w, h = to_webp(data, max_width=max_width or self.cfg.max_width, quality=self.cfg.webp_quality)
            asset = MediaAsset(id=MediaAsset.make_id(webp), mime="image/webp", data=webp, kind=kind, width=w, height=h,
                               case_id=case_id, meta=meta)
        return await self.catalog.put_asset(asset)

    async def _place_hotspots(self, media: dict, data: bytes, mime: str) -> Tuple[str, Optional[list], List[str]]:
        """생성된 사진에서 조사 포인트(단서 물건)의 위치를 찾아 옮긴다 → (상태, 옮긴 포인트, 못 찾은 라벨)
        일부만 찾으면 못 찾은 포인트는 원래 좌표로 남긴다 — 예전엔 빼 버려서 그 단서 · 증거를 영영 못 찾았고,
        그 증거로만 깨지는 거짓 증언까지 깰 수 없게 됐다. 남긴 포인트는 품질 검사(qa_problems)가 잡아 다시 만든다"""
        spots = _scene_spots(media) or []
        if not spots:
            return "none", None, []
        found = await self.provider.locate(data, mime, [s["label"] for s in spots])
        # 반경은 물건 크기를 따르되 난이도 반경의 2.5배까지 — 벽 · 천장처럼 큰 물건이면 사진의 1/5 이 정답이 되어 조사가 너무 쉬웠다
        cap = lambda s: max(6.0, float(s.get("r") or 5) * 2.5)   # noqa: E731
        moved = [{**s, "x": found[s["label"]][0], "y": found[s["label"]][1], "r": round(min(found[s["label"]][2], cap(s)), 1)}
                 if s["label"] in found else dict(s) for s in spots]
        missing = [s["label"] for s in spots if s["label"] not in found]
        if not missing:
            return "located", moved, []
        if (len(spots) - len(missing)) * 3 >= len(spots) * 2:
            return "located_partial", moved, missing
        return "unlocated", None, missing

    async def enrich(self, case_id: str, *, only: Optional[Iterable[str]] = None, force: bool = False) -> Dict[str, str]:
        if not self.provider:
            raise MediaError("이미지 모델이 설정되지 않았습니다 (MEDIA_PROVIDER=gemini + GEMINI_API_KEY)")
        content = await self._content(case_id)
        only = set(only or ())
        report = {}
        for target, kind, media in _targets(content):
            group = "evidence" if kind in ("evidence",) else kind
            if only and group not in only and target not in only:
                continue
            if (media.get("src") or media.get("frames")) and not force:
                report[target] = "skip: 이미 미디어 있음 (--force 로 다시 생성)"
                continue
            try:
                # 재생형 CCTV(type=cctv)만 키프레임 여러 장 — 사진형 CCTV 캡처(type=photo)는 감시카메라 스타일 사진 한 장
                report[target] = await (self._cctv(case_id, content, target, media)
                                        if kind == "cctv" and media.get("type") == "cctv"
                                        else self._photo(case_id, content, target, kind, media))
            except MediaError as e:
                report[target] = f"failed: {e}"
                logger.warning(f"미디어 생성 실패 case={case_id} target={target} error={e}")
        await self.catalog.update_media(case_id, Case.model_validate(content))
        # 사건 전용 배경음 — 사진 다음에 (실패해도 사건 · 사진은 그대로). --only 로 고를 때는 music 을 넣어야만
        if self.music and (not only or "music" in only):
            try:
                report["music"] = await self.music.attach(case_id, force=force and "music" in only)
            except Exception as e:  # noqa: BLE001
                report["music"] = f"failed: {type(e).__name__}: {str(e)[:200]}"
                logger.warning(f"사건 음악 실패 case={case_id} error={e}")
        # 공포 사건 연출 — 현장 사진의 비친 형체 · 끝 장면 (사진이 생긴 뒤에. 실패해도 사건 · 사진은 그대로)
        from batch_app.media.horror import HorrorStudio, editor_for
        if content.get("tone") == "horror" and getattr(editor_for(self.provider), "supports_edit", False) and (not only or "horror" in only):
            try:
                for k, v in (await HorrorStudio(self.catalog, self.provider, max_width=self.cfg.max_width,
                                                quality=self.cfg.webp_quality).attach(case_id, force=force and "horror" in only)).items():
                    report[k if k == "horror" else f"horror:{k}"] = v
            except Exception as e:  # noqa: BLE001
                report["horror"] = f"failed: {type(e).__name__}: {str(e)[:200]}"
                logger.warning(f"공포 연출 실패 case={case_id} error={e}")
        return report

    async def _photo(self, case_id: str, content: dict, target: str, kind: str, media: dict) -> str:
        prompt = build_prompt(content, target, kind, media)
        wide = kind in ("cover", "location", "behind")      # 화면을 가득 채우는 장면 — 16:9, 고품질 모델
        extra = {"model": HERO_MODEL} if wide and HERO_MODEL and getattr(self.provider, "name", "") == "gemini" else {}
        # 품질 검사 — 증거 · CCTV · 현장 사진은 만든 직후 비전 모델이 '설명과 맞는가' 를 판정, 틀리면 이유를 붙여 다시 (최대 2번 더)
        #   (2026-11-22 'CCTV 캡처' 에 열쇠꾸러미 · '포스트잇' 에 큰 문서가 그려진 채 공개된 일이 있었다)
        expect = expectation(content, target, kind, media)
        # 조사 포인트가 있는 사진(현장)은 '단서 물건이 사진에 실제로 보이는가' 까지 같은 고리에서 본다 —
        #   예전엔 마지막 한 장만 위치를 찾아, 못 찾으면 그 단서가 빠지거나 엉뚱한 자리에 남았다 (2026-11 현장 사진 · 조사 포인트 제보)
        has_spots = bool(_scene_spots(media))
        best = None          # (점수, 사진, 판정, (상태, 포인트, 못 찾은 것))
        note = ""
        for attempt in range(3):
            raw = await self.provider.generate_image(prompt + note, aspect="16:9" if wide else "4:3", **extra)
            verdict = await self.provider.verify(raw, sniff_mime(raw), expect) if expect else {"match": True, "seen": ""}
            placed = ("none", None, [])
            if has_spots and verdict.get("match"):
                try:
                    placed = await self._place_hotspots(media, raw, sniff_mime(raw))
                except MediaError as e:   # 비전 모델 오류 — 사진은 버리지 않는다 (다시 위치만 찾으면 됨)
                    logger.warning(f"조사 포인트 위치 찾기 실패 target={target} error={e}")
                    placed = ("unlocated", None, [s["label"] for s in _scene_spots(media) or []])
            score = (bool(verdict.get("match")), -len(placed[2]))
            if best is None or score > best[0]:
                best = (score, raw, verdict, placed)
            if verdict.get("match") and not placed[2]:
                break
            if not verdict.get("match"):
                logger.warning(f"사진 검수 불일치 case={case_id} target={target} try={attempt + 1} seen={verdict.get('seen')!r} reason={verdict.get('reason')!r}")
                note = (f"\nIMPORTANT — a previous attempt was WRONG: it mainly showed {verdict.get('seen')}. "
                        f"The photo MUST mainly show exactly this (context in Korean): {expect}")
            else:
                logger.warning(f"조사 포인트 일부를 사진에서 못 찾음 case={case_id} target={target} try={attempt + 1} missing={placed[2]}")
                note = ("\nIMPORTANT — in a previous attempt these objects were NOT visible or not recognizable: "
                        + "; ".join(placed[2]) + ". Each of them must be clearly visible as a distinct object in the scene "
                        "(not hidden, not cut off by the frame, enough light on it).")
        _, raw, verdict, (state, spots, missing) = best

        asset = await self._store(raw, case_id, "image", {"target": target, "model": self.provider.image_model,
                                                           "prompt": prompt[:2000]})
        if has_spots and not verdict.get("match") and state == "none":
            state, missing = "unlocated", [s["label"] for s in _scene_spots(media) or []]
        stamp = {"model": self.provider.image_model, "assetId": asset.id,
                 "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "hotspots": state,
                 # 품질 검사 결과 — 공개 전 검사(qa_problems)가 verified=false 를 막는다
                 **({"verified": bool(verdict.get("match"))} if expect else {}),
                 **({"seen": verdict.get("seen"), "verifyReason": verdict.get("reason")} if expect and not verdict.get("match") else {})}
        if state == "unlocated" and not media.get("src") and not media.get("scene"):
            # 지금 보여 줄 것(사진 · 일러스트)이 아무것도 없으면 후보를 그대로 쓴다 — 예전엔 후보로만 남겨 화면이 비었다
            #   (2026-11-22 '열람실의 포스트잇' L1 현장 사진이 안 보임). 조사 포인트는 원래 좌표 그대로 · 관리자가 확인하도록 경고
            logger.warning(f"조사 포인트 위치를 찾지 못했지만 보여 줄 사진이 없어 후보를 사용 case={case_id} target={target} "
                           f"missing={missing} asset={asset.id} — 좌표 확인 필요")
            media["src"] = asset.url
            media.pop("apparition", None)
            media["generated"] = {**stamp, "hotspots": "unlocated-used", "missing": missing}
            return f"ok {asset.id} hotspots=unlocated (보여 줄 것이 없어 후보 사용 — 좌표 확인 필요)"
        if state == "unlocated":
            # 조사 포인트를 못 찾으면 지금 것(일러스트 또는 이전 사진)을 유지 — 생성본은 후보로만 남긴다
            current = "current photo" if media.get("src") else "illustration"
            media["generated"] = {**(media.get("generated") or {}), "candidate": asset.id, "missing": missing}
            return f"kept {current}: 조사 포인트 {len(missing)}개를 찾지 못함 (후보 {asset.id})"
        media["src"] = asset.url
        media.pop("apparition", None)              # 사진이 바뀌면 그 사진에서 만든 공포 연출도 버린다 (horror 단계가 다시 만든다)
        media["generated"] = {**stamp, **({"missing": missing} if missing else {})}
        if spots is not None:
            media["generated"]["sceneHotspots"] = _scene_spots(media)   # 일러스트 좌표 보관 (되돌릴 때)
            media["hotspots"] = spots
        return f"ok {asset.id} hotspots={state}"

    async def _cctv(self, case_id: str, content: dict, target: str, media: dict) -> str:
        duration = float(media.get("duration") or 20)
        prompt = build_prompt(content, target, "cctv", media)
        beats = [(0.0, "the first moment of the clip, the scene before anything happens"),
                 (round(duration * 0.45, 1), "the key moment of the clip, the action described above happening"),
                 (round(duration * 0.85, 1), "the end of the clip, right after the action")]
        if not getattr(self.provider, "supports_reference", True):
            # 프레임끼리 같은 장면을 유지할 수 없는 모델(FLUX 등) → 핵심 순간 한 장만, 화면이 천천히 당기며 재생
            beats = [(0.0, "the key moment of the clip, the action described above happening")]
        frames, ref = [], None
        for at, beat in beats:
            p = prompt + f"\nThis frame shows {beat}. Same camera position, same framing and lighting as the other frames."
            raw = await self.provider.generate_image(p, aspect="16:9")
            asset = await self._store(raw, case_id, "frame", {"target": target, "at": at, "model": self.provider.image_model,
                                                               "prompt": p[:2000]}, max_width=1280)
            frames.append({"src": asset.url, "at": at})
            ref = ref or asset.id
        media["frames"] = frames
        media["generated"] = {"model": self.provider.image_model, "frames": len(frames),
                              "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        return f"ok frames={len(frames)}"

    async def attach(self, case_id: str, target: str, data: bytes, *, filename: str = "",
                     keep_hotspots: bool = False, at: Optional[float] = None) -> str:
        """직접 만든 · 찍은 파일을 붙인다. 조사 포인트가 있는 사진은 위치를 다시 찾거나(keep_hotspots=False), 그대로 둔다"""
        content = await self._content(case_id)
        kind, media = _find(content, target)
        asset = await self._store(data, case_id, "frame" if kind == "cctv" and at is not None else "image",
                                  {"target": target, "file": filename, "manual": True})
        if asset.kind == "video":
            media["src"] = asset.url
            result = f"ok video {asset.id}"
        elif kind == "cctv" and at is not None:
            frames = [f for f in media.get("frames") or [] if f.get("at") != at] + [{"src": asset.url, "at": at}]
            media["frames"] = sorted(frames, key=lambda f: f["at"])
            result = f"ok frame at={at}s {asset.id}"
        else:
            spots = media.get("hotspots") or []
            if spots and not keep_hotspots:
                if not self.provider:
                    raise CatalogError("이 사진에는 조사 포인트가 있습니다 — 이미지 모델(MEDIA_PROVIDER)로 위치를 다시 찾거나, "
                                       "새 사진에서도 위치가 같다면 --keep-hotspots 를 쓰세요")
                state, moved, missing = await self._place_hotspots(media, asset.data, asset.mime)
                if state == "unlocated":
                    raise CatalogError(f"새 사진에서 조사 포인트를 찾지 못했습니다: {missing}")
            else:
                state, moved = ("kept" if spots else "none"), None
            scene_spots = _scene_spots(media)
            media["src"] = asset.url
            media.pop("apparition", None)          # 사진이 바뀌면 그 사진에서 만든 공포 연출도 버린다
            media["generated"] = {"manual": True, "assetId": asset.id, "hotspots": state,
                                  "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            if moved is not None:
                media["generated"]["sceneHotspots"] = scene_spots
                media["hotspots"] = moved
            result = f"ok {asset.id} hotspots={state}"
        await self.catalog.update_media(case_id, Case.model_validate(content))
        return result

    async def detach(self, case_id: str, target: str) -> str:
        """생성 · 첨부한 미디어를 떼고 일러스트로 되돌린다 (파일은 DB 에 남음)"""
        content = await self._content(case_id)
        _, media = _find(content, target)
        original = (media.get("generated") or {}).get("sceneHotspots")
        if original:
            media["hotspots"] = original
        for k in ("src", "frames", "generated", "apparition"):
            media.pop(k, None)
        await self.catalog.update_media(case_id, Case.model_validate(content))
        return "ok — 일러스트와 원래 조사 포인트로 되돌림"
