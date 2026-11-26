"""
효과음 세트 — 실제 소리(폴리)를 생성 모델로 만든다

  Lyria 는 효과음을 시키면 음악을 만든다(검사 1/10) → 효과음은 Gemini Omni (영상+소리 생성, 360p 초당 $0.023)
  한 클립(최대 15초)에 '사이에 완전한 정적이 있는' 소리 사건 여러 개를 담아 만들고 → 소리만 뽑아 → 정적에서 잘라
  → 조각마다 듣기 모델(Gemini)이 어떤 소리인지 이름을 붙인다 (기대한 소리가 아니면 버림)

  비용: 사건마다 만들면 10여 개 × 약 $0.1 = 사건당 $1 안팎 → 비싸다. 그래서 '세트' 로 만들어 사건이 고른다 (music.sfxSet)
    공포 4세트(폐가 · 병원 · 학교 · 숲과 물가) + 일반 1세트(도시) + 법정 · 조사 공용 + 공포 바탕 소리
  python -m batch_app media sound generate --kind sfx --out sound_out   (ffmpeg 필요 — 로컬에서 만들어 upload)

저장 이름 (고정 자산 표 role='sound'):  sfx/<세트>/<소리>-N · amb/<이름>
"""
import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from batch_app.costs import LEDGER, OMNI_PER_SEC
from batch_app.media.provider import MediaError

logger = logging.getLogger(__name__)

OMNI_MODEL = os.getenv("SFX_MODEL", "gemini-omni-1.2-flash")
OMNI_RES = os.getenv("SFX_RESOLUTION", "360p")
LISTEN_MODEL = os.getenv("SFX_LISTEN_MODEL", "gemini-3.5-flash")

_STYLE = ("Static locked-off camera, dim light, nothing dramatic on screen — the SOUND is what matters. "
          "Realistic foley recording, close microphone. Each sound event is separate and is followed by about one and a "
          "half seconds of COMPLETE digital silence (no room tone, no hum, no wind between events). "
          "Absolutely no music, no score, no speech, no voices, no breathing.")

# 세트: (길이 초, 장면, {소리 이름: 소리 설명})
SFX_SETS: Dict[str, Tuple[int, str, Dict[str, str]]] = {
    "house": (15, "The dark hallway of an abandoned old Korean house at night.", {
        "creak": "an old wooden door slowly creaking open on rusty hinges",
        "knock": "three slow heavy knocks on a wooden wall from the other side",
        "steps": "four slow heavy footsteps on creaking wooden floorboards",
        "scrape": "a metal object dragged and scraping across a concrete floor",
        "thud": "a heavy dull thud of something falling in the room upstairs"}),
    "hospital": (15, "An empty abandoned hospital corridor at night.", {
        "buzz": "a flickering fluorescent tube light buzzing and clicking",
        "wheels": "a hospital gurney with squeaky wheels rolling slowly down the corridor",
        "beep": "a heart monitor beeping a few times and then a flat-line tone",
        "tray": "a metal tray of surgical instruments crashing onto a tiled floor",
        "slam": "a heavy door slamming shut far down the corridor"}),
    "school": (15, "An empty old school classroom and corridor at night.", {
        "desk": "a wooden school desk dragged across the floor",
        "chalk": "chalk slowly scratching on a blackboard",
        "bell": "an old electric school bell ringing far away for two seconds",
        "locker": "a metal locker door slamming",
        "ball": "a small rubber ball bouncing slowly down an empty corridor"}),
    "water": (15, "A dark forest by a still lake at night.", {
        "branch": "a dry branch snapping under a heavy footstep",
        "crow": "a single crow cawing twice",
        "drip": "water dripping slowly in a cave, echoing",
        "splash": "something heavy splashing into deep water",
        "rustle": "leaves and bushes rustling as something moves through them"}),
    "city": (12, "A rainy city street outside an apartment at night.", {
        "car": "a car passing by on a wet road",
        "phone": "a smartphone vibrating on a wooden table",
        "elevator": "an elevator arrival ding and the doors sliding open",
        "siren": "a police siren passing in the distance"}),
    "court": (15, "A quiet wooden courtroom.", {
        "gavel": "a judge's wooden gavel striking the sound block once, sharp and loud",
        "stamp": "a rubber stamp pressed firmly onto paper on a wooden desk",
        "page": "a single page of a thick document being turned",
        "pen": "a ballpoint pen clicking twice",
        "gasp": "a courtroom audience murmuring in surprise for two seconds"}),
    "inquiry": (12, "A dim room being searched by an investigator.", {
        "flashlight": "a flashlight switch clicking on",
        "drawer": "a wooden drawer sliding open",
        "rummage": "rummaging through papers and small objects in a box",
        "shutter": "a camera shutter clicking once"}),
}
# 바탕 소리 (반복 재생) — 정적 없이 이어지는 소리
AMBIENCE: Dict[str, Tuple[int, str]] = {
    "horror": (10, "Inside an abandoned house at night: cold wind howling through broken windows, distant faint creaks of old wood, "
                   "a very low rumble. Continuous, no music, no voices, no sudden loud sounds."),
}
# 공포 사건이 고를 수 있는 세트 · 일반 사건 세트
HORROR_SETS = ("house", "hospital", "school", "water")
SET_KEYWORDS = {
    "hospital": ("병원", "병동", "응급", "요양", "의원", "수술", "간호", "영안실", "진료"),
    "school": ("학교", "교실", "학원", "기숙사", "캠퍼스", "교무실", "강의실", "체육관", "학생"),
    "water": ("숲", "산", "계곡", "저수지", "호수", "강가", "바다", "우물", "캠핑", "낚시", "섬", "물가", "등산"),
    "house": ("집", "주택", "고택", "폐가", "아파트", "빌라", "다락", "지하실", "별장", "한옥"),
}


def pick_sfx_set(case) -> str:
    """사건이 쓸 효과음 세트 — 공포는 장소 낱말로 4세트 중 하나(없으면 사건 ID 로 고르게), 그 밖은 도시"""
    if case.tone != "horror":
        return "city"
    text = " ".join([case.location or "", case.title or "", case.tagline or "", (case.summary or "")[:300]])
    for name in ("hospital", "school", "water", "house"):
        if any(k in text for k in SET_KEYWORDS[name]):
            return name
    return HORROR_SETS[int(hashlib.sha1(case.id.encode()).hexdigest(), 16) % len(HORROR_SETS)]


def omni_usd(seconds: int, res: str = OMNI_RES) -> float:
    return seconds * OMNI_PER_SEC.get(res, OMNI_PER_SEC["720p"])


def estimate_sfx_usd(sets: List[str], ambience: List[str]) -> float:
    return sum(omni_usd(SFX_SETS[s][0]) for s in sets) + sum(omni_usd(AMBIENCE[a][0]) for a in ambience)


# ----------------------------------------------------------------------------- ffmpeg 손질
def _ff(args: List[str], inp: bytes, suffix_in: str, suffix_out: str) -> bytes:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise MediaError("효과음 손질에 ffmpeg 가 필요합니다 — 로컬에서 --out 으로 만든 뒤 upload 하세요")
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / f"in{suffix_in}", Path(d) / f"out{suffix_out}"
        src.write_bytes(inp)
        r = subprocess.run([exe, "-y", "-loglevel", "error", "-i", str(src), *args, str(dst)], capture_output=True)
        if r.returncode != 0 or not dst.exists():
            raise MediaError(f"ffmpeg 실패: {r.stderr.decode(errors='ignore')[:200]}")
        return dst.read_bytes()


def envelope(wav: bytes, win: float = 0.05) -> Tuple[List[float], float]:
    """16bit WAV → 창(win 초)마다 음량(dB) · 창 길이. 외부 도구 없이"""
    import array
    import io
    import math
    import wave
    with wave.open(io.BytesIO(wav)) as w:
        ch, rate, raw = w.getnchannels(), w.getframerate(), w.readframes(w.getnframes())
    pcm = array.array("h", raw)
    step = max(1, int(rate * win)) * ch
    out = []
    for i in range(0, len(pcm) - step + 1, step):
        part = pcm[i:i + step:2]
        rms = math.sqrt(sum(x * x for x in part) / max(1, len(part))) / 32768
        out.append(20 * math.log10(max(rms, 1e-6)))
    return out, win


def segments(env: List[float], win: float, *, above: float = 14, min_len: float = 0.2,
             bridge: float = 0.25) -> List[Tuple[float, float]]:
    """소리 구간 — 정적의 기준을 클립마다 잡는다 (조용한 20% 의 음량 + above dB 보다 크면 소리).
    생성 클립은 '완전한 정적' 을 주지 않고 바닥 잡음이 있어서, 고정 dB 로 자르면 전부 한 덩어리가 된다"""
    if not env:
        return []
    floor = sorted(env)[len(env) // 5]
    loud = [v > floor + above for v in env]
    segs, start, gap = [], None, 0
    for i, on in enumerate(loud + [False] * (int(bridge / win) + 2)):
        if on:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap * win > bridge:
                end = i - gap + 1
                if (end - start) * win >= min_len:
                    segs.append((start * win, end * win))
                start, gap = None, 0
    return segs


def cut_mp3(wav: bytes, start: float, end: float) -> bytes:
    """조각 → 앞뒤 20ms 여유 · 짧은 페이드 · 모노 128k MP3"""
    a, b = max(0.0, start - 0.02), end + 0.05
    dur = b - a
    return _ff(["-ss", f"{a:.3f}", "-t", f"{dur:.3f}", "-af",
                f"afade=t=in:d=0.01,afade=t=out:st={max(0.0, dur - 0.08):.3f}:d=0.08", "-ac", "1", "-b:a", "128k"],
               wav, ".wav", ".mp3")


LABEL_SCHEMA = {"type": "object", "properties": {
    "label": {"type": "string", "description": "가장 잘 맞는 소리 이름, 없으면 none"},
    "music": {"type": "boolean", "description": "음악 · 노래 · 말소리가 섞였는가"},
    "quality": {"type": "integer", "description": "실제 소리처럼 들리는 정도 1-10"}}, "required": ["label", "music", "quality"]}


class SfxStudio:
    def __init__(self, client, types):
        self.client, self.types = client, types

    async def clip(self, prompt: str, seconds: int) -> bytes:
        """Omni 로 영상+소리 → MP4 바이트"""
        t0 = time.perf_counter()
        try:
            res = await asyncio.to_thread(
                self.client.interactions.create, model=OMNI_MODEL, input=prompt, response_modalities=["audio"],
                response_format={"duration": f"{seconds}s", "resolution": OMNI_RES, "aspect_ratio": "16:9"})
        except Exception as e:  # noqa: BLE001
            raise MediaError(f"효과음 생성 실패 ({OMNI_MODEL}): {type(e).__name__}: {str(e)[:300]}") from e
        LEDGER.audio("gemini", OMNI_MODEL, int((time.perf_counter() - t0) * 1000), usd=omni_usd(seconds))
        video = getattr(res, "output_video", None)
        data = getattr(video, "data", None) if video is not None else None
        if not data:
            raise MediaError("효과음 응답에 영상(소리)이 없습니다")
        return base64.b64decode(data) if isinstance(data, str) else data

    async def label(self, mp3: bytes, labels: Dict[str, str]) -> dict:
        t = self.types
        listing = "\n".join(f"- {k}: {v}" for k, v in labels.items())
        try:
            res = await self.client.aio.models.generate_content(
                model=LISTEN_MODEL,
                contents=[t.Part.from_bytes(data=mp3, mime_type="audio/mpeg"),
                          "Which ONE of these sound effects is this clip? Answer 'none' if it matches none of them.\n" + listing],
                config=t.GenerateContentConfig(response_mime_type="application/json", response_json_schema=LABEL_SCHEMA,
                                               temperature=0))
            LEDGER.text(LISTEN_MODEL, "sfx-label", getattr(res, "usage_metadata", None))
            return json.loads(res.text or "{}")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"효과음 이름 붙이기 실패 error={e}")
            return {"label": "none", "music": False, "quality": 0}

    async def raw(self, name: str, prompt: str, seconds: int, raw_dir: Optional[Path]) -> bytes:
        """생성 원본(WAV) — raw_dir 에 있으면 다시 쓰고(무료로 다시 자르기), 없으면 만들어 저장"""
        path = raw_dir / f"{name}.wav" if raw_dir else None
        if path and path.exists():
            logger.info(f"효과음 원본 다시 씀 {path}")
            return path.read_bytes()
        wav = _ff(["-vn", "-ac", "1", "-ar", "44100"], await self.clip(prompt, seconds), ".mp4", ".wav")
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(wav)
        return wav

    async def make_set(self, name: str, raw_dir: Optional[Path] = None) -> Dict[str, bytes]:
        """세트 하나 → {'sfx/<세트>/<소리>-N.mp3': 바이트} (같은 소리가 여러 번 나오면 변주로 모두)"""
        seconds, scene, labels = SFX_SETS[name]
        prompt = (f"{scene} {_STYLE}\nIn this order: " + "; then ".join(labels.values()) + ".")
        wav = await self.raw(name, prompt, seconds, raw_dir)
        env, win = envelope(wav)
        segs = []
        for a, b in segments(env, win):
            if b - a <= 6:
                segs.append((a, b))
                continue
            # 길면 두 소리가 붙은 것 — 그 안에서 더 큰 소리 기준으로 다시 나눈다
            i, j = int(a / win), int(b / win)
            segs += [(a + x, a + y) for x, y in segments(env[i:j], win, above=24) if y - x <= 6]
        logger.info(f"효과음 세트 {name}: 조각 {len(segs)}개 {[(round(a, 2), round(b, 2)) for a, b in segs]}")
        out, counts = {}, {}
        for a, b in segs:
            mp3 = cut_mp3(wav, a, b)
            info = await self.label(mp3, labels)
            lab = info.get("label")
            if lab not in labels or info.get("music") or int(info.get("quality") or 0) < 5:
                logger.info(f"  버림 {a:.2f}-{b:.2f} {info}")
                continue
            counts[lab] = counts.get(lab, 0) + 1
            out[f"sfx/{name}/{lab}-{counts[lab]}.mp3"] = mp3
            logger.info(f"  {lab}-{counts[lab]} {a:.2f}-{b:.2f} 품질 {info.get('quality')}")
        return out

    async def make_ambience(self, name: str, raw_dir: Optional[Path] = None) -> Dict[str, bytes]:
        seconds, prompt = AMBIENCE[name]
        wav = await self.raw(f"amb-{name}", prompt, seconds, raw_dir)
        return {f"amb/{name}.mp3": _ff(["-ac", "1", "-b:a", "128k"], wav, ".wav", ".mp3")}
