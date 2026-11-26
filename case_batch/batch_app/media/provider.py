"""
이미지 모델 — 텍스트 LLM(판사 · 상대측)과 별개다. 사진을 '그리는' 모델과, 사진 속 물건 위치를 '찾는' 비전 모델

  generate_image(prompt, aspect)       → 이미지 바이트
  locate(image, labels)                → {라벨: (x%, y%, r%)}  — 조사 포인트를 생성된 사진 위에 다시 놓기 위해

구현
  GeminiMediaProvider       gemini-3.1-flash-image (생성 · 참조 이미지) + gemini-3.8-flash (위치 찾기, box_2d 0~1000 좌표)
  CloudflareMediaProvider   저가 — Workers AI FLUX.1 schnell (생성, 영어 번역 후) + Gemini (위치 찾기)
  다른 모델(Imagen · OpenAI gpt-image · FLUX 등)을 쓰려면 MediaProvider 를 구현해 create_media_provider 에 등록
영상 생성 모델(Veo 등)은 초당 비용이 커서 기본으로 쓰지 않는다 → CCTV 는 키프레임 몇 장을 화면이 감시카메라처럼 재생
"""
import asyncio
import time
import logging
from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Tuple

from batch_app.config import Settings

from batch_app.costs import LEDGER

logger = logging.getLogger(__name__)

Point = Tuple[float, float, float]


class MediaError(Exception):
    pass


class MediaProvider(ABC):
    name = "base"
    image_model = ""
    supports_reference = True    # 기준 이미지를 주면 같은 장면·인물을 유지하는가 (CCTV 여러 프레임 · 표정 바꾸기)

    @abstractmethod
    async def generate_image(self, prompt: str, *, aspect: str = "4:3", reference: Optional[bytes] = None) -> bytes:
        ...

    @abstractmethod
    async def locate(self, image: bytes, mime: str, labels: List[str]) -> Dict[str, Point]:
        ...

    async def verify(self, image: bytes, mime: str, expectation: str) -> Dict[str, object]:
        """품질 검사 — 이 사진이 기대한 장면 · 물건을 실제로 보여 주는가 {match, seen, reason}. 비전 모델이 없으면 통과"""
        return {"match": True, "seen": "", "reason": "검사 안 함 (비전 모델 없음)"}

    # 공포 연출 — 같은 사진을 그대로 두고 희미한 형체 하나만 더한다 (batch_app/media/horror.py). 지원하는 공급자만
    supports_edit = False

    async def compare_edit(self, original: bytes, edited: bytes, mime: str) -> Dict[str, object]:
        """원본과 고친 사진 비교 — {figure, box_2d, visibility 1~5, face, gore, changed, note}. 비전 모델이 없으면 빈 dict (불합격)"""
        return {}

    async def write_json(self, system: str, prompt: str, schema: dict, model: str) -> dict:
        """짧은 글 쓰기 (공포 사건의 끝 장면 한 줄) — 텍스트 모델이 없으면 MediaError"""
        raise MediaError("글 쓰기 모델이 없습니다")


EDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "figure": {"type": "boolean", "description": "B 에만 있는 사람 같은 형체 · 실루엣이 있는가"},
        "box_2d": {"type": "array", "items": {"type": "integer"}, "description": "그 형체의 [ymin, xmin, ymax, xmax] 0~1000 (B 기준)"},
        "visibility": {"type": "integer", "description": "1 비교해도 못 찾음 · 2 찾으려고 봐야 보임 · 3 다시 보면 보임 · 4 첫눈에 보임 · 5 화면의 주인공"},
        "face": {"type": "boolean", "description": "눈 · 입 같은 얼굴 생김새가 알아볼 만큼 보이는가"},
        "gore": {"type": "boolean", "description": "피 · 상처 · 기괴한 신체가 있는가"},
        "changed": {"type": "boolean", "description": "형체 말고도 구도 · 물건 · 조명 · 색이 눈에 띄게 바뀌었는가"},
        "note": {"type": "string", "description": "한 줄 (한국어)"},
    },
    "required": ["figure", "visibility", "face", "gore", "changed"],
}
EDIT_CHECK_PROMPT = (
    "Image A is an original photograph. Image B is an edited copy that should be pixel-identical except for ONE faint, "
    "ambiguous human-like figure (a silhouette in a doorway, at the end of a corridor, behind a curtain, or a reflection) "
    "that was added somewhere. Compare A and B carefully.\n"
    "- figure: true only if B contains a human-like figure or silhouette that is NOT in A.\n"
    "- box_2d: bounding box of that figure in B as [ymin, xmin, ymax, xmax], normalized 0-1000.\n"
    "- visibility: how noticeable the figure is to someone casually looking at B alone (without A): "
    "1 = cannot find it even when comparing, 2 = only found when deliberately searching, 3 = noticed on a second look, "
    "4 = noticed at first glance, 5 = obvious / the main subject.\n"
    "- face: true if facial features (eyes, mouth, nose) are discernible.\n"
    "- gore: true if there is blood, wounds, or grotesque body features.\n"
    "- changed: true if ANYTHING besides the figure differs noticeably (framing, crop, camera angle, objects added or removed, "
    "lighting, colors, text).\n- note: one short line in Korean describing the figure.")


VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "match": {"type": "boolean", "description": "사진의 주된 대상이 기대한 것과 같은가"},
        "seen": {"type": "string", "description": "사진에 실제로 주로 보이는 것 (한국어 한 줄)"},
        "reason": {"type": "string", "description": "맞지 않으면 무엇이 다른지 (한국어 한 줄)"},
    },
    "required": ["match", "seen"],
}


LOCATE_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "index": {"type": "integer", "description": "찾을 목록의 번호 (1부터)"},
            "label": {"type": "string"},
            "box_2d": {"type": "array", "items": {"type": "integer"},
                       "description": "[ymin, xmin, ymax, xmax] 0~1000 정규화 좌표"},
        },
        "required": ["index", "label", "box_2d"],
    },
}


def box_to_point(box: List[int]) -> Optional[Point]:
    if len(box) != 4:
        return None
    ymin, xmin, ymax, xmax = (max(0, min(1000, int(v))) for v in box)
    if xmax <= xmin or ymax <= ymin:
        return None
    x, y = (xmin + xmax) / 20, (ymin + ymax) / 20                  # 0~1000 → %
    r = max(4.0, min(18.0, max(xmax - xmin, ymax - ymin) / 20))    # 너무 작으면 찾기 어렵고, 크면 너무 쉬움
    return round(x, 1), round(y, 1), round(r, 1)


def _norm_label(s: str) -> str:
    import re
    return re.sub(r"[\s·'\"「」()]+", "", str(s or ""))


def match_located(items: list, labels: List[str]) -> Dict[str, Point]:
    """비전 모델 응답 → {라벨: 좌표}. 라벨을 글자 그대로 되돌려 주지 않는 일이 잦아(띄어쓰기 · 따옴표)
    번호(index)로 먼저 잇고, 없으면 공백 · 기호를 뺀 라벨로 잇는다 — 예전엔 글자가 다르면 '못 찾음' 이 되어 조사 포인트가 빠졌다"""
    by_norm = {_norm_label(lb): lb for lb in labels}
    found: Dict[str, Point] = {}
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        p = box_to_point(it.get("box_2d") or [])
        if not p:
            continue
        label = None
        try:
            i = int(it.get("index"))
            if 1 <= i <= len(labels):
                label = labels[i - 1]
        except (TypeError, ValueError):
            pass
        label = label or (it.get("label") if it.get("label") in labels else by_norm.get(_norm_label(it.get("label"))))
        if label and label not in found:
            found[label] = p
    return found


class GeminiMediaProvider(MediaProvider):
    name = "gemini"
    supports_edit = True

    async def compare_edit(self, original: bytes, edited: bytes, mime: str) -> Dict[str, object]:
        import json
        t = self.types
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=self.vision_model,
                contents=["Image A:", t.Part.from_bytes(data=original, mime_type=mime),
                          "Image B:", t.Part.from_bytes(data=edited, mime_type=mime), EDIT_CHECK_PROMPT],
                config=t.GenerateContentConfig(response_mime_type="application/json",
                                               response_json_schema=EDIT_SCHEMA, temperature=0)),
                timeout=self.timeout_sec)
            LEDGER.text(self.vision_model, "edit-check", getattr(res, "usage_metadata", None), int((time.perf_counter() - t0) * 1000))
            out = json.loads(res.text or "{}")
        except Exception as e:  # noqa: BLE001
            raise MediaError(f"사진 비교 실패: {type(e).__name__}: {str(e)[:300]}") from e
        return out if isinstance(out, dict) else {}

    async def write_json(self, system: str, prompt: str, schema: dict, model: str) -> dict:
        import json
        t = self.types
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=model, contents=prompt,
                config=t.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                               response_json_schema=schema, temperature=0.9)),
                timeout=self.timeout_sec)
            LEDGER.text(model, "write", getattr(res, "usage_metadata", None), int((time.perf_counter() - t0) * 1000))
            out = json.loads(res.text or "{}")
        except Exception as e:  # noqa: BLE001
            raise MediaError(f"글 쓰기 실패: {type(e).__name__}: {str(e)[:300]}") from e
        return out if isinstance(out, dict) else {}

    def __init__(self, *, api_key: str, image_model: str, vision_model: str, timeout_sec: float = 120):
        from google import genai
        from google.genai import types
        self.types = types
        self.image_model, self.vision_model, self.timeout_sec = image_model, vision_model, timeout_sec
        self.client = genai.Client(api_key=api_key,
                                   http_options=types.HttpOptions(timeout=int(timeout_sec * 1000)))

    async def generate_image(self, prompt: str, *, aspect: str = "4:3", reference: Optional[bytes] = None,
                             model: Optional[str] = None) -> bytes:
        """reference: 같은 인물 · 구도를 유지할 기준 이미지 (표정만 바꿀 때)"""
        t = self.types
        contents = [t.Part.from_bytes(data=reference, mime_type="image/png"), prompt] if reference else prompt
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=model or self.image_model, contents=contents,
                config=t.GenerateContentConfig(response_modalities=["IMAGE"],
                                               image_config=t.ImageConfig(aspect_ratio=aspect))),
                timeout=self.timeout_sec)
        except Exception as e:  # noqa: BLE001
            raise MediaError(f"이미지 생성 실패: {type(e).__name__}: {str(e)[:300]}") from e
        for cand in res.candidates or []:
            for part in (cand.content.parts if cand.content else []) or []:
                if part.inline_data and part.inline_data.data:
                    LEDGER.image(self.name, model or self.image_model, int((time.perf_counter() - t0) * 1000))
                    return part.inline_data.data
        raise MediaError("이미지 생성 응답에 이미지가 없습니다 (안전 정책으로 거부되었을 수 있음)")

    async def locate(self, image: bytes, mime: str, labels: List[str]) -> Dict[str, Point]:
        t = self.types
        prompt = ("이 사진에서 아래 물건 · 흔적을 각각 찾아 경계 상자를 돌려주세요. 보이지 않는 것은 빼세요.\n"
                  "box_2d 는 [ymin, xmin, ymax, xmax], 0~1000 정규화 좌표. index 는 아래 목록의 번호, label 은 그 이름 그대로.\n"
                  + "\n".join(f"{i}. {label}" for i, label in enumerate(labels, 1)))
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=self.vision_model,
                contents=[t.Part.from_bytes(data=image, mime_type=mime), prompt],
                config=t.GenerateContentConfig(response_mime_type="application/json",
                                               response_json_schema=LOCATE_SCHEMA, temperature=0)),
                timeout=self.timeout_sec)
            import json
            LEDGER.text(self.vision_model, "locate", getattr(res, "usage_metadata", None), int((time.perf_counter() - t0) * 1000))
            items = json.loads(res.text or "[]")
        except Exception as e:  # noqa: BLE001
            raise MediaError(f"위치 찾기 실패: {type(e).__name__}: {str(e)[:300]}") from e
        return match_located(items, labels)

    async def verify(self, image: bytes, mime: str, expectation: str) -> Dict[str, object]:
        t = self.types
        prompt = ("당신은 게임 사진 검수자입니다. 아래 '기대' 와 이 사진의 주된 대상이 같은지 판정하세요.\n"
                  "엄격하게: 기대한 핵심 대상(예: CCTV 화면 속 걷는 인물, 포스트잇 한 장, 열람실 전경)이 사진의 중심이어야 match=true.\n"
                  "엉뚱한 물건이 주인공이거나(예: 기대는 CCTV 화면인데 열쇠꾸러미 사진), 기대에 없는 큰 물건이 화면을 차지하면 match=false.\n"
                  "사진이 거의 검거나 하얗게 날아가 대상을 알아볼 수 없거나, 텅 빈 벽 · 바닥만 보이면 match=false.\n"
                  "번호표 · 자 같은 감식 소품, 흐릿한 글씨는 판정에 넣지 마세요.\n\n기대: " + expectation[:1200])
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=self.vision_model,
                contents=[t.Part.from_bytes(data=image, mime_type=mime), prompt],
                config=t.GenerateContentConfig(response_mime_type="application/json",
                                               response_json_schema=VERIFY_SCHEMA, temperature=0)),
                timeout=self.timeout_sec)
            import json
            LEDGER.text(self.vision_model, "verify", getattr(res, "usage_metadata", None), int((time.perf_counter() - t0) * 1000))
            out = json.loads(res.text or "{}")
        except Exception as e:  # noqa: BLE001  — 검사 자체가 실패하면 막지 않는다 (기록만)
            return {"match": True, "seen": "", "reason": f"검사 실패: {type(e).__name__}"}
        if not isinstance(out, dict):      # 배열 · null — 검사 실패와 같게 막지 않는다 (예전엔 AttributeError 로 미디어 단계가 멈춤)
            return {"match": True, "seen": "", "reason": "검사 실패: 응답 형식"}
        return {"match": bool(out.get("match", True)), "seen": str(out.get("seen", ""))[:200], "reason": str(out.get("reason", ""))[:200]}


TRANSLATE_SYSTEM = (
    "You rewrite image-generation instructions for a fast open-weight text-to-image model (FLUX) that only understands "
    "English. Translate any Korean, drop story background that cannot be seen, and keep every concrete visual detail: "
    "objects and clues that must be visible, EXACT colors (e.g. pink stays pink, never turn it into red), place, "
    "lighting, camera position and angle (keep 'high corner security camera angle' etc. word for word), photo style. "
    "The model draws broken fake letters, so the image must contain NO text at all: describe every sign, sticker, label, "
    "screen or document as blank or as a simple pictogram/icon without letters or numbers (a small single digit on a "
    "machine is the only exception). Leave OUT shop signs, neon signs, posters, banners and screens entirely unless the "
    "instructions say that object is a clue; prefer plain walls. Put the most important subject first. "
    "Output ONE plain English paragraph, max 900 characters, no lists, no quotes, no Korean."
)


class CloudflareMediaProvider(MediaProvider):
    """
    저가 모드 — 그림: Cloudflare Workers AI (기본 FLUX.1 schnell · 무료 한도 하루 1만 neurons ≈ 1024px 170장)
                프롬프트 영어 번역 · 조사 포인트 위치 찾기: Gemini (텍스트 · 비전 호출이라 장당 비용이 매우 작음)
    참조 이미지(같은 인물 표정 바꾸기)는 지원하지 않는다 → 캐릭터는 미리 만든 인물 세트를 쓰는 전제
    """
    name = "cloudflare"
    supports_reference = False
    API = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"

    def __init__(self, *, account_id: str, api_token: str, image_model: str, gemini: "GeminiMediaProvider",
                 prompt_model: str, steps: int = 8, timeout_sec: float = 120):
        self.account_id, self.api_token = account_id, api_token
        self.image_model, self.gemini, self.prompt_model = image_model, gemini, prompt_model
        self.steps, self.timeout_sec = steps, timeout_sec

    async def _english(self, prompt: str) -> str:
        t = self.gemini.types
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.gemini.client.aio.models.generate_content(
                model=self.prompt_model, contents=prompt,
                config=t.GenerateContentConfig(system_instruction=TRANSLATE_SYSTEM, temperature=0.2)),
                timeout=60)
            LEDGER.text(self.prompt_model, "translate", getattr(res, "usage_metadata", None), int((time.perf_counter() - t0) * 1000))
            text = (res.text or "").strip()
            if text:
                return text[:1900]
        except Exception as e:  # noqa: BLE001  — 번역 실패면 원문 영어 부분만이라도
            logger.warning(f"프롬프트 번역 실패 → 원문 사용 error={e}")
        return prompt[:1900]

    def _post(self, body: dict) -> dict:
        import json
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.API.format(account=self.account_id, model=self.image_model),
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise MediaError(f"Cloudflare 이미지 생성 실패 HTTP {e.code}: {e.read().decode()[:300]}") from e
        except Exception as e:  # noqa: BLE001
            raise MediaError(f"Cloudflare 이미지 생성 실패: {type(e).__name__}: {str(e)[:200]}") from e

    async def generate_image(self, prompt: str, *, aspect: str = "4:3", reference: Optional[bytes] = None) -> bytes:
        if reference is not None:
            raise MediaError("cloudflare 공급자는 참조 이미지(표정 바꾸기)를 지원하지 않습니다 — 캐릭터는 gemini 로 생성")
        import base64
        from batch_app.media.images import crop_to_aspect
        english = await self._english(prompt)
        t0 = time.perf_counter()
        res = await asyncio.to_thread(self._post, {"prompt": english, "steps": self.steps})
        image = (res.get("result") or {}).get("image") if isinstance(res, dict) else None
        if not res.get("success", True) or not image:
            raise MediaError(f"Cloudflare 응답에 이미지가 없습니다: {str(res.get('errors') or res)[:300]}")
        LEDGER.image(self.name, self.image_model, int((time.perf_counter() - t0) * 1000))
        return crop_to_aspect(base64.b64decode(image), aspect)

    async def locate(self, image: bytes, mime: str, labels: List[str]) -> Dict[str, Point]:
        return await self.gemini.locate(image, mime, labels)

    async def verify(self, image: bytes, mime: str, expectation: str) -> Dict[str, object]:
        return await self.gemini.verify(image, mime, expectation)

    async def write_json(self, system: str, prompt: str, schema: dict, model: str) -> dict:
        return await self.gemini.write_json(system, prompt, schema, model)


def create_media_provider(settings: Settings) -> Optional[MediaProvider]:
    cfg = settings.media
    if cfg.provider == "gemini":
        if not settings.gemini_api_key:
            raise MediaError("MEDIA_PROVIDER=gemini 이지만 GEMINI_API_KEY 가 비어 있습니다")
        return GeminiMediaProvider(api_key=settings.gemini_api_key, image_model=cfg.image_model or "gemini-3.1-flash-image",
                                   vision_model=cfg.vision_model)
    if cfg.provider == "cloudflare":
        if not (cfg.cf_account_id and cfg.cf_api_token):
            raise MediaError("MEDIA_PROVIDER=cloudflare 이지만 CLOUDFLARE_ACCOUNT_ID · CLOUDFLARE_API_TOKEN 이 비어 있습니다")
        if not settings.gemini_api_key:
            raise MediaError("MEDIA_PROVIDER=cloudflare 도 프롬프트 번역 · 위치 찾기에 GEMINI_API_KEY 가 필요합니다")
        gemini = GeminiMediaProvider(api_key=settings.gemini_api_key, image_model="", vision_model=cfg.vision_model)
        model = cfg.image_model if cfg.image_model.startswith("@cf/") else "@cf/black-forest-labs/flux-1-schnell"
        return CloudflareMediaProvider(account_id=cfg.cf_account_id, api_token=cfg.cf_api_token, image_model=model,
                                       gemini=gemini, prompt_model=cfg.prompt_model)
    return None
