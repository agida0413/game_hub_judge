"""이미지 다듬기 — 저장 전에 긴 변 기준 축소 + WebP 변환 (DB · 전송량 절약). 영상은 그대로"""
import io
import textwrap
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageOps

_NANUM_PATH = Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf")
_NANUM_BOLD_PATH = Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf")

IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
VIDEO_MIMES = {"video/mp4": ".mp4", "video/webm": ".webm"}
MAX_UPLOAD = 15 * 1024 * 1024


def sniff_mime(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[4:8] == b"ftyp":
        return "video/mp4"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm"
    raise ValueError("지원하지 않는 파일 형식입니다 (png · jpeg · webp · gif · mp4 · webm)")


def to_webp(data: bytes, *, max_width: int = 1600, quality: int = 82) -> Tuple[bytes, int, int]:
    """→ (webp 바이트, 너비, 높이). EXIF 회전 반영, 투명도 없는 RGB"""
    if len(data) > MAX_UPLOAD:
        raise ValueError(f"파일이 너무 큽니다 ({len(data) // 1024 // 1024}MB > 15MB)")
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    img = img.convert("RGB")
    if max(img.size) > max_width:
        img.thumbnail((max_width, max_width), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=quality, method=5)
    return out.getvalue(), img.width, img.height


def cut_out_green(data: bytes, *, max_height: int = 1200, quality: int = 85) -> Tuple[bytes, int, int]:
    """
    단색 녹색(크로마키) 배경을 지워 투명 WebP 로 — 캐릭터를 법정 무대 위에 올리기 위해
      녹색이 강한 픽셀일수록 투명하게(가장자리는 부드럽게), 머리카락 · 옷 가장자리에 번진 녹색은 빼 준다(despill)
    """
    from PIL import ImageFilter
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    if img.height > max_height:
        img.thumbnail((max_height, max_height), Image.LANCZOS)
    r, g, b = [ch.load() for ch in img.split()]
    w, h = img.size
    alpha = Image.new("L", img.size, 255)
    a = alpha.load()
    out = img.copy()
    px = out.load()
    for y in range(h):
        for x in range(w):
            R, G, B = r[x, y], g[x, y], b[x, y]
            green = G - max(R, B)                     # 녹색이 다른 채널보다 얼마나 강한가
            if green > 70:
                a[x, y] = 0
            elif green > 25:
                a[x, y] = int(255 * (70 - green) / 45)
            if green > 0:                             # 가장자리 녹색 번짐 제거
                px[x, y] = (R, min(G, max(R, B)), B)
    alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))   # 녹색 테두리 한 겹 깎고 부드럽게
    out.putalpha(alpha)
    box = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
    if box:                                           # 위 · 좌우 여백은 남기고 아래는 자르지 않는다 (무대에서 책상 뒤로 들어감)
        out = out.crop((0, max(0, box[1] - 20), w, h))
    buf = io.BytesIO()
    out.save(buf, "WEBP", quality=quality, method=5)
    return buf.getvalue(), out.width, out.height


def overlay_document_text(data: bytes, title: str, body: str) -> bytes:
    """문서형 증거 이미지 위에 한국어 텍스트를 오버레이한다.
    모델이 생성한 영문 플레이스홀더 위로 실제 한국어 내용을 덮어쓴다.
    폰트가 없으면 원본을 그대로 반환한다."""
    if not _NANUM_PATH.exists():
        return data

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
    W, H = img.size

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 문서 영역: 가로 60%, 세로 50% 중앙 패널
    pad_x = int(W * 0.20)
    pad_y = int(H * 0.22)
    box_w = W - pad_x * 2
    box_h = H - pad_y * 2

    # 반투명 크림색 배경 (문서지 느낌)
    draw.rounded_rectangle(
        [pad_x, pad_y, pad_x + box_w, pad_y + box_h],
        radius=6,
        fill=(255, 252, 240, 210),
    )

    # 제목 폰트 (굵게)
    title_size = max(16, box_w // 18)
    body_size = max(12, box_w // 24)
    try:
        font_title = ImageFont.truetype(str(_NANUM_BOLD_PATH if _NANUM_BOLD_PATH.exists() else _NANUM_PATH), title_size)
        font_body = ImageFont.truetype(str(_NANUM_PATH), body_size)
    except OSError:
        return data

    # 제목 그리기
    text_color = (30, 20, 10, 255)
    tx = pad_x + box_w // 2
    ty = pad_y + int(box_h * 0.08)
    draw.text((tx, ty), title, font=font_title, fill=text_color, anchor="mt")

    # 구분선
    sep_y = ty + title_size + 8
    draw.line([(pad_x + 20, sep_y), (pad_x + box_w - 20, sep_y)], fill=(120, 100, 70, 180), width=1)

    # 본문 그리기 (줄바꿈 포함)
    max_chars = max(10, box_w // body_size)
    wrapped = textwrap.wrap(body[:600], width=max_chars)
    line_h = body_size + 6
    by = sep_y + 14
    for line in wrapped:
        if by + line_h > pad_y + box_h - 16:
            draw.text((pad_x + box_w // 2, by), "…", font=font_body, fill=(100, 80, 60, 200), anchor="mt")
            break
        draw.text((pad_x + 24, by), line, font=font_body, fill=text_color)
        by += line_h

    result = Image.alpha_composite(img, overlay).convert("RGB")
    out = io.BytesIO()
    result.save(out, "PNG")
    return out.getvalue()


def crop_to_aspect(data: bytes, aspect: str) -> bytes:
    """정사각형만 내놓는 모델(FLUX schnell 등)의 결과를 '4:3' · '16:9' 로 가운데 자른다 → PNG"""
    w_r, h_r = (float(x) for x in aspect.split(":"))
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    W, H = img.size
    target = w_r / h_r
    if abs(W / H - target) > 0.01:
        if W / H > target:                      # 너무 넓음 → 좌우 자르기
            nw = round(H * target)
            img = img.crop(((W - nw) // 2, 0, (W - nw) // 2 + nw, H))
        else:                                   # 너무 높음 → 위아래 자르기 (살짝 위쪽 위주 — 바닥은 덜 중요)
            nh = round(W / target)
            top = max(0, (H - nh) * 2 // 5)
            img = img.crop((0, top, W, top + nh))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
