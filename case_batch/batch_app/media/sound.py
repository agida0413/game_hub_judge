"""
사운드 스튜디오 — 음악 모델(Lyria) · TTS 로 소리를 만들어 미디어 저장소(S3)에 둔다. 게임은 /api/media/{id} 로 받는다

사건 전용 배경음 (사건 내용의 music 필드)
  python -m batch_app media music --cases all|<ID,…> [--parts court,behind] [--force] [--dry-run]
  court  사건의 주제곡 — 소개 시네마틱 · 조사 · 법정 내내 (약 2분 연주곡, Lyria 3.5 · $0.08)
  behind '사건의 진실' 시네마틱 곡 (30초, Lyria 3 Clip · $0.04)  → 사건당 $0.12
  가사가 붙어 오거나 목소리가 들리면(듣기 모델 검사) 버리고 다시 만든다. 이미 있는 사건은 건너뛴다
  새 사건은 일 배치 · 미디어 보강(enrich)이 자동으로 붙인다 (실패해도 사건은 그대로, CASE_MUSIC=off 로 끔)

공용 소리 (고정 자산 표 cast_sprites 의 role='sound' → /api/cast 의 sound)
  python -m batch_app media sound generate [--kind bgm,sting,whisper] [--tone horror] [--out DIR] [--dry-run]
  python -m batch_app media sound upload <폴더|->        ('-': tar 를 stdin 으로 — 원격 1회용 파드)
  bgm      분위기별 배경음 — Lyria 3 Clip (30초 · $0.04). 화면이 여러 벌을 교차 반복
  sting    연출음 — 공포 깜짝 · 반전 · 거짓 붕괴 · 판결 (앞 몇 초만 잘라 쓴다)
  whisper  공포 사건의 속삭임 — Gemini TTS
  --out 을 주면 저장소 대신 로컬 폴더에 (검수용) → 나중에 upload
ffmpeg 가 있으면 다시 압축하고 스팅어 앞의 무음을 잘라 낸다 (없으면 MP3 프레임 단위로 자르기만)
"""
import asyncio
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from batch_app.costs import LEDGER
from batch_app.media.provider import MediaError

logger = logging.getLogger(__name__)

MUSIC_MODEL = os.getenv("MUSIC_MODEL", "lyria-3-clip-preview")
TTS_MODEL = os.getenv("TTS_MODEL", "gemini-2.5-flash-preview-tts")

# 반복 재생용 — 앞뒤 없이 처음부터 끝까지 같은 밀도로 (화면이 끝 3초를 다음 반복과 겹쳐 이어 붙인다)
LOOP = ("Instrumental only, no vocals, no lyrics. Modern high-end film/game score production, NOT retro, NOT chiptune, "
        "NOT 8-bit. Designed as a seamless background loop: no intro, no ending, no fade-in, no fade-out, "
        "constant energy and texture from the first second to the last. Leave space in the mid-range for spoken dialogue.")

# 분위기 → [변주 프롬프트 …]  (화면의 배경음 테마 이름과 같다: sound.js THEMES)
BGM: Dict[str, List[str]] = {
    "calm": [
        "Contemporary noir piano nocturne for the main menu of a Korean courtroom mystery game. Soft felt piano in D minor, "
        "warm cello and muted string pad, faint rain on a window, 68 BPM, intimate, late-night, elegant and modern.",
    ],
    "tense": [
        "Modern legal-thriller underscore for a courtroom investigation. Low string ostinato in E minor, subtle ticking "
        "clock-like percussion, felt piano motif, deep synth sub pulse, 92 BPM, focused, suspenseful, restrained.",
        "Courtroom cross-examination underscore, cinematic and tense. Pulsing staccato cellos and basses, soft taiko-like "
        "low hits every two bars, airy high string harmonics, analog synth bass, D minor, 96 BPM, cool and determined.",
    ],
    "thriller": [
        "Dark psychological thriller score. Heartbeat-like low kick, nervous staccato violins, detuned piano clusters, "
        "metallic scrapes, rising tension that never resolves, F minor, 104 BPM, paranoid and gripping.",
    ],
    "horror": [
        "Terrifying horror film underscore, pure dread. Sustained sub-bass drone, dissonant sul ponticello string clusters, "
        "bowed cymbal and waterphone squeals, a detuned music box fragment far away in a huge empty room, unintelligible "
        "breathy textures, irregular moments of near silence, no melody, no drums, about 50 BPM, cold and suffocating.",
        "Korean K-horror underscore, deeply unsettling. Eerie bowed haegeum-like glissandi bending down, distant cracked "
        "temple bell, low reversed piano swells, creaking wood, slow irregular low thuds like something heavy moving "
        "upstairs, dissonant tritone drone, no melody, 48 BPM, claustrophobic and haunted.",
    ],
    "dramatic": [
        "Emotional cinematic drama score. Flowing piano arpeggios over slowly swelling strings, solo cello melody, A minor, "
        "72 BPM, heartfelt, bittersweet, building gently but never climaxing.",
    ],
    "touching": [
        "Heartwarming hopeful cinematic score. Gentle piano, warm strings, soft French horn, light glockenspiel, C major, "
        "76 BPM, tender, uplifting, family and reconciliation.",
    ],
    "sad": [
        "Melancholic sparse score. Slow solo piano with long reverb and a mournful cello, A minor, 58 BPM, quiet grief, "
        "lonely rainy night, very restrained.",
    ],
    "light": [
        "Quirky comedic mystery underscore. Pizzicato strings, bassoon and clarinet, light brushed snare, playful "
        "sneaky walking bass, C major, 112 BPM, witty, cartoonish but tasteful.",
    ],
}

# 스팅어 → (프롬프트, 남길 초)
STING = {
    "scare": ("Horror movie jump scare stinger. At exactly 0:00 an extremely sudden, violent, loud dissonant orchestral "
              "string screech and brass cluster stab with a metallic slam impact, then a decaying reverb tail, then "
              "silence for the rest of the clip. Instrumental only.", 5.0),
    "twist": ("Dramatic mystery plot-twist reveal stinger. At exactly 0:00 a huge deep cinematic boom hit with a low "
              "brass cluster, then a tense sustained string chord swelling and fading out within 5 seconds, then silence "
              "for the rest of the clip. Instrumental only.", 6.0),
    "lie": ("Courtroom game 'lie exposed' impact stinger. At exactly 0:00 sharp shattering glass layered with a powerful "
            "orchestral hit and timpani, a short brass accent, then a 2-second reverb tail, then silence for the rest "
            "of the clip. Instrumental only.", 4.0),
    "win": ("Triumphant courtroom verdict victory fanfare. Starts at exactly 0:00 with bright brass and timpani, "
            "resolves on a major chord by 6 seconds with a ringing tail, then silence for the rest of the clip. "
            "Instrumental only.", 8.0),
    "lose": ("Somber courtroom defeat stinger. Starts at exactly 0:00 with a heavy low piano chord and a descending "
             "mournful cello line, fades by 6 seconds, then silence for the rest of the clip. Instrumental only.", 8.0),
    "objection": ("Courtroom 'Objection!' impact stinger. At exactly 0:00 a huge sudden orchestral hit: brass stab, taiko "
                  "boom and a sharp whoosh, a 1.5-second ringing tail, then silence for the rest of the clip. "
                  "Instrumental only.", 2.6),
    "present": ("Evidence-presented stinger. At exactly 0:00 a fast whoosh into a short punchy orchestral accent with a "
                "snare crack, then silence for the rest of the clip. Instrumental only.", 2.0),
    "reveal": ("Clue-discovered chime. At exactly 0:00 a bright crystalline glockenspiel and celesta sparkle rising upward "
               "with a shimmering tail, then silence for the rest of the clip. Instrumental only.", 2.6),
}

# 법정 목소리 — 이의 있습니다! · 이의를 인정합니다 · 기각합니다 (f: 여 · m: 남). Gemini TTS 로 연기 지시와 함께
VOICES = {
    "objection_f": ("이의 있습니다!", "Kore", "Shout with full force and absolute conviction, like a sharp prosecutor in a "
                    "dramatic courtroom game, one powerful burst: "),
    "objection_m": ("이의 있습니다!", "Fenrir", "Shout with full force and absolute conviction, like a defense lawyer in a "
                    "dramatic courtroom game, one powerful burst: "),
    "sustained_f": ("이의를 인정합니다.", "Kore", "Say it as a calm, authoritative judge ruling from the bench, firm and clear: "),
    "sustained_m": ("이의를 인정합니다.", "Charon", "Say it as a calm, authoritative judge ruling from the bench, firm and clear: "),
    "overruled_f": ("이의를 기각합니다.", "Kore", "Say it as a calm, authoritative judge ruling from the bench, firm and cold: "),
    "overruled_m": ("이의를 기각합니다.", "Charon", "Say it as a calm, authoritative judge ruling from the bench, firm and cold: "),
}

# 공포 속삭임 — 짧고, 사건 내용과 상관없이 어디서든 섬뜩하게 (실존 인물 · 지명 없음)
WHISPER = [
    ("돌아보지 마…", "Enceladus"), ("거짓말이야…", "Achernar"), ("여기… 있어.", "Enceladus"),
    ("뒤에… 누가 있어.", "Achernar"), ("쉬잇…", "Algenib"), ("다 알고 있어…", "Algenib"),
    ("왜… 거기 서 있어?", "Achernar"), ("지금도… 보고 있어…", "Enceladus"),
]
WHISPER_STYLE = ("Whisper this in Korean, extremely quietly, breathy and slow, like a ghost right behind the listener's "
                 "ear in a dark empty room. Creepy, intimate, no normal speaking voice at all: ")


# ----------------------------------------------------------------------------- MP3 · WAV 손질 (외부 도구 없이)
_BITRATES = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]   # MPEG-1 Layer III (kbps)
_RATES = [44100, 48000, 32000]


def _skip_id3(data: bytes) -> int:
    if data[:3] == b"ID3" and len(data) > 10:
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        return 10 + size + (10 if data[5] & 0x10 else 0)
    return 0


def mp3_frames(data: bytes):
    """(시작, 길이) — MPEG-1 Layer III 프레임만. 형식이 다르면 빈 목록"""
    i, out = _skip_id3(data), []
    while i + 4 <= len(data):
        if data[i] != 0xFF or (data[i + 1] & 0xFE) != 0xFA:       # 11비트 동기 + MPEG-1 + Layer III
            if out:
                break
            i += 1
            continue
        br, sr, pad = data[i + 2] >> 4, (data[i + 2] >> 2) & 3, (data[i + 2] >> 1) & 1
        if br in (0, 15) or sr == 3:
            if out:
                break
            i += 1
            continue
        n = 144000 * _BITRATES[br] // _RATES[sr] + pad
        out.append((i, n))
        i += n
    return out


def mp3_duration(data: bytes) -> float:
    frames = mp3_frames(data)
    if not frames:
        return 0.0
    sr = _RATES[(data[frames[0][0] + 2] >> 2) & 3]
    return len(frames) * 1152 / sr


def mp3_trim(data: bytes, seconds: float) -> bytes:
    """앞에서 seconds 초만 — 프레임 경계에서 자른다. 'Xing/Info' 머리 프레임(전체 길이 정보)은 버린다"""
    frames = mp3_frames(data)
    if not frames:
        return data
    sr = _RATES[(data[frames[0][0] + 2] >> 2) & 3]
    keep = max(1, int(seconds * sr / 1152))
    head = data[:frames[0][0]]
    body = []
    for k, (s, n) in enumerate(frames):
        chunk = data[s:s + n]
        if k == 0 and (b"Xing" in chunk[:64] or b"Info" in chunk[:64]):
            continue
        body.append(chunk)
        if len(body) >= keep:
            break
    return head + b"".join(body)


def pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _ffmpeg(data: bytes, args: List[str], suffix: str = ".mp3") -> Optional[bytes]:
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / f"in{suffix}", Path(d) / f"out{suffix}"
        src.write_bytes(data)
        r = subprocess.run([exe, "-y", "-loglevel", "error", "-i", str(src), *args, str(dst)], capture_output=True)
        if r.returncode != 0 or not dst.exists():
            logger.warning(f"ffmpeg 실패 → 원본 사용: {r.stderr.decode(errors='ignore')[:200]}")
            return None
        return dst.read_bytes()


def shape_sting(data: bytes, seconds: float) -> bytes:
    """앞 무음을 잘라 첫 타격이 바로 오게 → seconds 초 · 끝 0.6초 페이드. ffmpeg 가 없으면 프레임 단위로 자르기만"""
    out = _ffmpeg(data, ["-af", f"silenceremove=start_periods=1:start_threshold=-38dB,atrim=0:{seconds},"
                               f"afade=t=out:st={max(0.1, seconds - 0.6)}:d=0.6", "-b:a", "160k"])
    return out or mp3_trim(data, seconds)


def shrink_loop(data: bytes, bitrate: int) -> bytes:
    if not bitrate:
        return data
    return _ffmpeg(data, ["-b:a", f"{bitrate}k"]) or data


# ----------------------------------------------------------------------------- 생성 (Gemini API — Lyria · TTS)
SOUND_ROLE = "sound"          # 공용 소리는 고정 자산 표(cast_sprites)에 role='sound', mood='bgm/horror-1' 처럼 등록
MIMES = {".mp3": "audio/mpeg", ".wav": "audio/wav"}
_LYRIC_MARKS = re.compile(r"\[\[?[^\]]*\]\]?|<[^>]*>|\([^)]*\)")


def lyric_words(texts: List[str]) -> str:
    """음악 응답에 붙어 오는 글 — 구간 표시([[A0]]) · <instrumental> 를 빼고 남은 '가사' (비어 있어야 연주곡)"""
    rest = _LYRIC_MARKS.sub(" ", " ".join(texts or []))
    words = re.findall(r"[A-Za-z가-힣]{2,}", rest)
    return " ".join(w for w in words if w.lower() not in {"instrumental", "intro", "outro", "verse", "chorus", "bridge",
                                                           "section", "end", "instrument"})


class _Gemini:
    def __init__(self, *, api_key: str, timeout_sec: float = 240):
        from google import genai
        from google.genai import types
        self.types = types
        # Lyria · TTS 는 v1beta 에만 있다
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_sec * 1000),
                                                                                    api_version="v1beta"))
        self.timeout_sec = timeout_sec

    async def _audio(self, model: str, contents, config=None) -> tuple:
        """(소리 바이트, mime, usage, 함께 온 글)"""
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(model=model, contents=contents, config=config),
                                         timeout=self.timeout_sec)
        except Exception as e:  # noqa: BLE001
            raise MediaError(f"오디오 생성 실패 ({model}): {type(e).__name__}: {str(e)[:300]}") from e
        data, mime, texts = None, "", []
        for cand in res.candidates or []:
            for part in (cand.content.parts if cand.content else []) or []:
                if part.inline_data and part.inline_data.data and data is None:
                    data, mime = part.inline_data.data, part.inline_data.mime_type or ""
                elif getattr(part, "text", None):
                    texts.append(part.text)
        if data is None:
            raise MediaError(f"오디오 응답에 소리가 없습니다 ({model}) — 안전 정책으로 거부되었을 수 있음")
        return data, mime, getattr(res, "usage_metadata", None), texts

    async def music(self, prompt: str, model: str) -> tuple:
        """(MP3 바이트, 함께 온 글)"""
        t0 = time.perf_counter()
        data, mime, _, texts = await self._audio(model, prompt)
        LEDGER.audio("gemini", model, int((time.perf_counter() - t0) * 1000))
        if "mpeg" not in mime and "mp3" not in mime:
            raise MediaError(f"예상과 다른 형식: {mime}")
        return data, texts


class SoundStudio(_Gemini):
    """공용 소리 (분위기별 배경음 · 연출음 · 속삭임) — out_dir 이 있으면 파일로, 없으면 카탈로그(S3 + 고정 자산 표)에"""

    def __init__(self, *, api_key: str, out_dir: Optional[Path] = None, catalog=None, music_model: str = MUSIC_MODEL,
                 tts_model: str = TTS_MODEL, bitrate: int = 128, timeout_sec: float = 180):
        super().__init__(api_key=api_key, timeout_sec=timeout_sec)
        self.out = Path(out_dir) if out_dir else None
        self.catalog, self.music_model, self.tts_model, self.bitrate = catalog, music_model, tts_model, bitrate

    async def whisper(self, text: str, voice: str, style: str = WHISPER_STYLE) -> bytes:
        t = self.types
        cfg = t.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=t.SpeechConfig(
            voice_config=t.VoiceConfig(prebuilt_voice_config=t.PrebuiltVoiceConfig(voice_name=voice))))
        t0 = time.perf_counter()
        data, mime, usage, _ = await self._audio(self.tts_model, style + text, cfg)
        LEDGER.text(self.tts_model, "tts", usage, int((time.perf_counter() - t0) * 1000))
        rate = 24000
        if "rate=" in mime:
            try:
                rate = int(mime.split("rate=")[1].split(";")[0])
            except ValueError:
                pass
        return pcm_to_wav(data, rate) if "wav" not in mime else data

    async def existing(self) -> set:
        """이미 있는 소리 (상대 경로)"""
        if self.out:
            return {str(p.relative_to(self.out)).replace("\\", "/") for p in self.out.rglob("*") if p.suffix in MIMES}
        keys = (await self.catalog.cast()).get(SOUND_ROLE, {})
        return {k + (".wav" if k.startswith(("whisper/", "voice/")) else ".mp3") for k in keys}

    @staticmethod
    def plan(kinds: List[str], tones: List[str], have: set, force: bool) -> List[tuple]:
        """만들 목록 (종류, 이름, 상대 경로, 프롬프트 · 인자)"""
        todo = []
        if "bgm" in kinds:
            for mood, prompts in BGM.items():
                if tones and mood not in tones:
                    continue
                for k, p in enumerate(prompts, 1):
                    todo.append(("bgm", mood, f"bgm/{mood}-{k}.mp3", p))
        if "sting" in kinds:
            for name, (p, sec) in STING.items():
                if tones and name not in tones:
                    continue
                todo.append(("sting", name, f"sting/{name}.mp3", (p, sec)))
        if "whisper" in kinds:
            for k, (text, voice) in enumerate(WHISPER, 1):
                todo.append(("whisper", f"w{k}", f"whisper/w{k}.wav", (text, voice)))
        if "voice" in kinds:
            for name, (text, voice, style) in VOICES.items():
                todo.append(("voice", name, f"voice/{name}.wav", (text, voice, style)))
        if "sfx" in kinds:     # 효과음 세트 · 바탕 소리 — 한 클립에서 여러 파일 (이미 그 세트 파일이 하나라도 있으면 건너뜀)
            from batch_app.media.sfx import AMBIENCE, SFX_SETS
            for name in SFX_SETS:
                if not tones or name in tones:
                    todo.append(("sfx", name, f"sfx/{name}/", None))
            for name in AMBIENCE:
                if not tones or f"amb-{name}" in tones:
                    todo.append(("amb", name, f"amb/{name}.mp3", None))
        return [x for x in todo if force or not (any(h.startswith(x[2]) for h in have) if x[2].endswith("/") else x[2] in have)]

    async def _save(self, rel: str, data: bytes) -> None:
        if self.out:
            path = self.out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        else:
            await store_sound(self.catalog, rel, data)

    async def run(self, todo: List[tuple], *, concurrency: int = 3) -> Dict[str, str]:
        sem = asyncio.Semaphore(concurrency)
        report: Dict[str, str] = {}

        async def one(kind, name, rel, arg):
            async with sem:
                try:
                    if kind == "bgm":
                        data = shrink_loop((await self.music(LOOP + "\n" + arg, self.music_model))[0], self.bitrate)
                    elif kind == "sting":
                        data = shape_sting((await self.music(arg[0], self.music_model))[0], arg[1])
                    elif kind in ("sfx", "amb"):
                        from batch_app.media.sfx import SfxStudio
                        sfx = SfxStudio(self.client, self.types)
                        raw_dir = self.out / "_raw" if self.out else None     # 생성 원본 — 다시 자를 때 무료
                        files = await (sfx.make_set(name, raw_dir) if kind == "sfx" else sfx.make_ambience(name, raw_dir))
                        if not files:
                            raise MediaError("쓸 만한 조각이 없습니다")
                        for r, d in files.items():
                            await self._save(r, d)
                        report[rel] = f"{len(files)}개: " + ", ".join(sorted(r.rsplit("/", 1)[1][:-4] for r in files))
                        return
                    elif kind == "voice":
                        data = await self.whisper(*arg)
                    else:
                        data = await self.whisper(*arg)
                    await self._save(rel, data)
                    dur = mp3_duration(data) if rel.endswith(".mp3") else 0
                    report[rel] = f"{len(data) // 1024}KB" + (f" {dur:.1f}s" if dur else "")
                except MediaError as e:
                    report[rel] = f"실패: {e}"

        await asyncio.gather(*(one(*x) for x in todo))
        if self.out:
            write_manifest(self.out)
        elif any(not r.startswith("실패") for r in report.values()):
            from makgan_contract.events import CAST_UPDATED
            await self.catalog.events.emit(CAST_UPDATED)
        return report


async def store_sound(catalog, rel: str, data: bytes) -> str:
    """소리 파일 하나를 미디어 저장소(S3)에 넣고 고정 자산 표에 등록 → /api/media/{id}"""
    from batch_app.catalog.base import MediaAsset
    ext = Path(rel).suffix
    if ext not in MIMES:
        raise MediaError(f"소리 파일이 아닙니다: {rel}")
    key = rel[: -len(ext)]
    asset = MediaAsset(id=MediaAsset.make_id(data), mime=MIMES[ext], data=data, kind="audio",
                       meta={"target": f"{SOUND_ROLE}:{key}", "seconds": round(mp3_duration(data), 1) if ext == ".mp3" else None})
    await catalog.put_asset(asset)
    await catalog.set_cast_sprite(SOUND_ROLE, key, asset.id)
    return asset.id


def read_sound_files(source) -> Dict[str, bytes]:
    """폴더 또는 tar 바이트(원격 실행 시 stdin) → {상대 경로: 바이트} (bgm/ · sting/ · whisper/ 아래 소리만)"""
    out: Dict[str, bytes] = {}
    ok = re.compile(r"^(bgm|sting|whisper|voice|amb|sfx/[a-z]{1,20})/[a-z0-9_-]{1,40}\.(mp3|wav)$")
    if isinstance(source, (bytes, bytearray)):
        with tarfile.open(fileobj=io.BytesIO(source)) as tar:
            for m in tar.getmembers():
                name = m.name[2:] if m.name.startswith("./") else m.name
                if m.isfile() and ok.match(name):
                    out[name] = tar.extractfile(m).read()
        return out
    root = Path(source)
    for p in root.rglob("*"):
        rel = str(p.relative_to(root)).replace("\\", "/")
        if p.is_file() and ok.match(rel):
            out[rel] = p.read_bytes()
    return out


async def upload_sounds(catalog, files: Dict[str, bytes], *, force: bool = False) -> Dict[str, str]:
    """만들어 둔 공용 소리를 저장소에 올린다 — 같은 내용이 이미 등록돼 있으면 건너뜀"""
    from makgan_contract.catalog import asset_id_of
    from makgan_contract.events import CAST_UPDATED
    from batch_app.catalog.base import MediaAsset
    current = (await catalog.cast()).get(SOUND_ROLE, {})
    report = {}
    for rel, data in sorted(files.items()):
        key = rel.rsplit(".", 1)[0]
        if not force and asset_id_of(current.get(key)) == MediaAsset.make_id(data):
            report[rel] = "skip: 같은 파일이 이미 있음"
            continue
        report[rel] = f"올림 {await store_sound(catalog, rel, data)} ({len(data) // 1024}KB)"
    if any(r.startswith("올림") for r in report.values()):
        await catalog.events.emit(CAST_UPDATED)
    return report


def write_manifest(out: Path) -> dict:
    """로컬 폴더용 목록 (검수 · 업로드 전 확인용). 게임은 /api/cast 의 sound 로 읽는다"""
    out = Path(out)
    man = {"version": 1, "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"), "bgm": {}, "sting": {},
           "whisper": []}
    for f in sorted((out / "bgm").glob("*.mp3")) if (out / "bgm").exists() else []:
        man["bgm"].setdefault(f.stem.rsplit("-", 1)[0], []).append(f"bgm/{f.name}")
    for f in sorted((out / "sting").glob("*.mp3")) if (out / "sting").exists() else []:
        man["sting"][f.stem] = f"sting/{f.name}"
    for f in sorted((out / "whisper").glob("*.wav")) if (out / "whisper").exists() else []:
        man["whisper"].append(f"whisper/{f.name}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return man


def estimate_usd(todo: List[tuple], model: str = MUSIC_MODEL) -> float:
    from batch_app.costs import audio_price
    from batch_app.media.sfx import estimate_sfx_usd
    return (sum(audio_price(model) for k, *_ in todo if k in ("bgm", "sting"))
            + 0.001 * sum(1 for k, *_ in todo if k in ("whisper", "voice"))
            + estimate_sfx_usd([n for k, n, *_ in todo if k == "sfx"], [n for k, n, *_ in todo if k == "amb"]))


# ----------------------------------------------------------------------------- 사건 전용 배경음
#   court  사건의 주제곡 — 소개 시네마틱 · 조사 · 법정 내내 같은 곡. 분위기(tone) · 제목 · 줄거리에 맞춘 약 2분 연주곡
#   behind '사건의 진실' 시네마틱 곡 — 비하인드 분위기(mood)의 30초 곡 (시네마틱이 짧다 — 화면이 끝에서 부드럽게 줄인다)
#   주제곡 Lyria 3.5 풀곡 $0.08 + 진실 Lyria 3 Clip $0.04 → 사건당 $0.12 (+ 듣기 검사 약 $0.002, 다시 만들면 그만큼 더)
CASE_MODEL = os.getenv("CASE_MUSIC_MODEL", "lyria-3.5")
BEHIND_MODEL = os.getenv("CASE_MUSIC_BEHIND_MODEL", "lyria-3-clip-preview")
VERIFY_MODEL = os.getenv("CASE_MUSIC_VERIFY_MODEL", "gemini-3.5-flash")
NO_VOCALS = ("STRICTLY INSTRUMENTAL: absolutely no vocals, no singing, no humming, no choir, no spoken words, no lyrics, "
             "no vocal chops. Modern high-end film/game score production, not retro, not chiptune.")
CASE_LOOP = ("About 2 minutes long. Background underscore for a courtroom mystery game that will loop: steady energy, "
             "no big intro, no ending, no fade-in, no fade-out. Leave space in the mid-range for dialogue.")
TONE_STYLE = {
    "serious": "Sober modern legal-thriller underscore: low string ostinato, felt piano motif, subtle ticking percussion, "
               "deep synth pulse, focused and restrained.",
    "thriller": "Dark psychological thriller underscore: heartbeat-like low pulse, nervous staccato strings, detuned piano "
                "clusters, metallic textures, tension that never resolves.",
    "horror": "Terrifying horror underscore, pure dread: sub-bass drone, dissonant sul ponticello string clusters, bowed "
              "metal and waterphone, a detuned music box far away, irregular near-silences, no melody, very slow.",
    "dramatic": "Emotional courtroom drama underscore: flowing piano, conflicted swelling strings, solo cello, bittersweet "
                "and tense at the same time.",
    "touching": "Tender courtroom underscore with hidden warmth: gentle piano, warm strings and soft horn under quiet "
                "tension, hopeful harmonies.",
    "sad": "Melancholic courtroom underscore: slow piano with long reverb, mournful cello, quiet grief under the tension.",
    "humorous": "Quirky comedic mystery underscore: pizzicato strings, bassoon and clarinet, light brushed percussion, "
                "sneaky walking bass, witty but tasteful.",
    "absurd": "Whimsical surreal mystery underscore: playful pizzicato, celesta, odd-meter woodwinds, light percussion, "
              "slightly off-kilter but tasteful.",
}
BEHIND_STYLE = {
    "sad": "sorrowful solo piano and cello, quiet and heartbreaking",
    "warm": "warm tender strings and piano, gentle and loving",
    "bitter": "bittersweet piano and strings, regret and acceptance",
    "tense": "dark tense strings and low pulses, an unsettling revelation",
    "hopeful": "hopeful rising strings and piano, light after darkness",
}


def _story(case) -> str:
    bits = [f"The case is called '{case.title}'", case.tagline, (case.summary or "")[:280]]
    if case.location:
        bits.append(f"Setting: {case.location}")
    return " — ".join(b for b in bits if b) + "."


def case_prompt(case, part: str, *, with_story: bool = True) -> str:
    story = ("Inspired by this story (Korean, for mood only; do not sing it): " + _story(case)) if with_story else ""
    if part == "behind":
        mood = (case.behind.mood if case.behind else "bitter")
        return (f"{NO_VOCALS}\nA 30-second cinematic score for the short epilogue in which the true story behind a "
                f"court case is finally revealed scene by scene: {BEHIND_STYLE.get(mood, BEHIND_STYLE['bitter'])}. "
                f"Begins softly, builds gently, ends with a soft resolution.\n{story}")
    style = TONE_STYLE.get(case.tone, TONE_STYLE["serious"])     # 난이도(지옥)와 상관없이 사건 분위기대로
    return f"{NO_VOCALS}\n{CASE_LOOP}\n{style}\n{story}"


VOCAL_SCHEMA = {"type": "object", "properties": {
    "vocals": {"type": "boolean", "description": "사람의 노래 · 허밍 · 합창 · 말소리가 조금이라도 들리는가"},
    "note": {"type": "string"}}, "required": ["vocals"]}


class CaseMusicStudio(_Gemini):
    def __init__(self, catalog, *, api_key: str, model: str = CASE_MODEL, behind_model: str = BEHIND_MODEL,
                 verify_model: str = VERIFY_MODEL, bitrate: int = 128, timeout_sec: float = 300):
        super().__init__(api_key=api_key, timeout_sec=timeout_sec)
        self.catalog, self.model, self.behind_model, self.verify_model = catalog, model, behind_model, verify_model
        self.bitrate = bitrate

    async def has_vocals(self, data: bytes) -> Optional[str]:
        """비전(듣기) 모델로 목소리 검사 — 들리면 이유, 아니면 None. 검사 자체가 실패하면 통과(기록만)"""
        if not self.verify_model:
            return None
        t = self.types
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=self.verify_model,
                contents=[t.Part.from_bytes(data=data, mime_type="audio/mpeg"),
                          "Listen to the whole track. Is there ANY human voice: singing, humming, choir, chanting, "
                          "whispering or spoken words? Instrument sounds that merely resemble voices do not count."],
                config=t.GenerateContentConfig(response_mime_type="application/json", response_json_schema=VOCAL_SCHEMA,
                                               temperature=0)), timeout=120)
            LEDGER.text(self.verify_model, "music-verify", getattr(res, "usage_metadata", None), int((time.perf_counter() - t0) * 1000))
            out = json.loads(res.text or "{}")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"음악 목소리 검사 실패 → 통과 error={type(e).__name__}: {str(e)[:120]}")
            return None
        return (out.get("note") or "목소리가 들림")[:160] if out.get("vocals") else None

    async def compose(self, case, part: str) -> Tuple[bytes, str]:
        """연주곡 한 곡 — 가사(글) · 목소리가 있으면 버리고 다시 (최대 2번). 이야기 때문에 거부되면 이야기 없이"""
        model = self.behind_model if part == "behind" else self.model
        problem, with_story = "", True
        for attempt in range(2):
            try:
                data, texts = await self.music(case_prompt(case, part, with_story=with_story), model)
            except MediaError as e:
                if not with_story:
                    raise
                logger.warning(f"사건 음악 거부 → 이야기 없이 다시 case={case.id} part={part} error={e}")
                with_story = False
                continue
            words = lyric_words(texts)
            problem = f"가사가 붙어 옴: {words[:80]}" if words else (await self.has_vocals(data) or "")
            if not problem:
                return shrink_loop(data, self.bitrate), model
            logger.warning(f"사건 음악에 목소리 → 다시 case={case.id} part={part} attempt={attempt + 1} {problem}")
        raise MediaError(f"연주곡을 얻지 못함 ({part}): {problem or '생성 실패'}")

    async def attach(self, case_id: str, *, parts=("court", "behind"), force: bool = False) -> str:
        """사건에 전용 음악을 만들어 붙인다 (미디어 필드만 바꾼다) → 한 줄 결과"""
        from makgan_contract.catalog import content_of, media_url
        from makgan_contract.models import Case
        from batch_app.catalog.base import CatalogError, MediaAsset
        rec = await self.catalog.record(case_id)
        if not rec:
            raise CatalogError(f"없는 사건: {case_id}")
        from batch_app.media.sfx import pick_sfx_set
        case = rec.case
        have = case.music.model_dump() if case.music else {}
        todo = [p for p in parts if force or not have.get(p)]
        sfx_set = None if have.get("sfx_set") else pick_sfx_set(case)     # 효과음 세트 고르기 (생성 없음 · 무료)
        if not todo and not sfx_set:
            return "skip: 이미 음악 있음"
        made, failed = {}, []
        for part in todo:
            try:
                data, model = await self.compose(case, part)
            except MediaError as e:
                failed.append(f"{part}: {e}")
                logger.warning(f"사건 음악 실패 case={case_id} part={part} error={e}")
                continue
            asset = await self.catalog.put_asset(MediaAsset(
                id=MediaAsset.make_id(data), mime="audio/mpeg", data=data, kind="audio", case_id=case_id,
                meta={"target": f"music:{part}", "model": model, "seconds": round(mp3_duration(data), 1)}))
            made[part] = (media_url(asset.id), model, mp3_duration(data))
        if made or sfx_set:
            # 만드는 동안 사건이 바뀌었을 수 있으니 다시 읽어서 음악 필드만
            content = content_of((await self.catalog.record(case_id)).case)
            music = dict(content.get("music") or {})
            for part, (src, model, _) in made.items():
                music[part] = src
            if made:
                music["model"] = made.get("court", next(iter(made.values())))[1]
            if sfx_set and not music.get("sfxSet"):
                music["sfxSet"] = sfx_set
            content["music"] = music
            await self.catalog.update_media(case_id, Case.model_validate(content))
        ok = ", ".join(f"{p} {d:.0f}s" for p, (_, _, d) in made.items())
        return ((f"ok: {ok}" if ok else "") + (f" · 효과음 {sfx_set}" if sfx_set else "")
                + (f" · 실패 {'; '.join(failed)}" if failed else "")).strip(" ·") or "변화 없음"


def estimate_case_usd(parts=("court", "behind")) -> float:
    from batch_app.costs import audio_price
    return sum(audio_price(BEHIND_MODEL if p == "behind" else CASE_MODEL) for p in parts)


def create_case_music(catalog, api_key: str = "") -> Optional[CaseMusicStudio]:
    """일 배치 · 미디어 보강에서 자동으로 — CASE_MUSIC=off 이거나 키가 없으면 None"""
    key = api_key or os.getenv("GEMINI_API_KEY", "")
    if not key or os.getenv("CASE_MUSIC", "on").lower() in ("off", "0", "false", "no"):
        return None
    return CaseMusicStudio(catalog, api_key=key)
