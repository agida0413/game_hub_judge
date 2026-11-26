"""사운드 스튜디오 — MP3 자르기 · 공용 소리 올리기 · 사건 전용 음악 붙이기 (네트워크 없이, 음악 모델은 가짜)"""
import io
import json
import tarfile
import wave

import pytest

from makgan_contract.catalog import content_of, referenced_assets, strip_media, without_generated_media
from makgan_contract.models import Case
from batch_app.costs import Ledger, audio_price
from batch_app.media.provider import MediaError
from batch_app.media.sound import (BGM, SOUND_ROLE, STING, CaseMusicStudio, SoundStudio, case_prompt, estimate_case_usd,
                                   lyric_words, mp3_duration, mp3_frames, mp3_trim, pcm_to_wav, read_sound_files,
                                   upload_sounds, write_manifest)
from batch_app.media.studio import MediaStudio
from test_batch import KINDS, MEDIA, FakeBlobs, run


def fake_mp3(seconds: float, xing: bool = True, fill: int = 0) -> bytes:
    """MPEG-1 Layer III 128kbps 44.1kHz 프레임만 이어 붙인 가짜 MP3"""
    header = bytes([0xFF, 0xFB, 0x90, 0x00])          # 128kbps · 44100 · 패딩 없음
    n = 144000 * 128 // 44100                          # 417 바이트
    frames = int(seconds * 44100 / 1152)
    first = header + (b"\x00" * 32 + b"Xing" + b"\x00" * (n - 40)) if xing else b""
    body = [header + bytes([fill]) * (n - 4) for _ in range(frames)]
    id3 = b"ID3\x03\x00\x00\x00\x00\x00\x0a" + b"\x00" * 10
    return id3 + first + b"".join(body)


# ----------------------------------------------------------------------------- 파일 손질
def test_mp3_frames_and_trim():
    data = fake_mp3(10)
    assert abs(mp3_duration(data) - 10) < 0.1
    cut = mp3_trim(data, 3)
    assert cut.startswith(b"ID3") and b"Xing" not in cut
    assert abs(mp3_duration(cut) - 3) < 0.1
    assert mp3_trim(b"not an mp3", 3) == b"not an mp3"
    assert mp3_frames(b"") == []


def test_pcm_to_wav():
    w = wave.open(io.BytesIO(pcm_to_wav(b"\x00\x00" * 2400, 24000)))
    assert w.getframerate() == 24000 and w.getnframes() == 2400 and w.getnchannels() == 1


def test_lyric_words_only_flags_real_lyrics():
    assert lyric_words(["[[A0]]\n[[B1]]\n[[C2]]"]) == ""
    assert lyric_words(["<instrumental>"]) == ""
    assert lyric_words(["[Verse 1]", "(Instrumental)"]) == ""
    assert "moon" in lyric_words(["[[A0]] Under the moon I wait"])
    assert lyric_words(["달빛 아래 기다려"])


# ----------------------------------------------------------------------------- 공용 소리
def test_plan_skips_existing_and_filters_tone():
    all_bgm = SoundStudio.plan(["bgm"], [], set(), False)
    assert len(all_bgm) == sum(len(v) for v in BGM.values())
    horror = SoundStudio.plan(["bgm", "sting"], ["horror", "scare"], set(), False)
    assert [x[2] for x in horror] == ["bgm/horror-1.mp3", "bgm/horror-2.mp3", "sting/scare.mp3"]
    assert [x[2] for x in SoundStudio.plan(["bgm"], ["horror"], {"bgm/horror-1.mp3"}, False)] == ["bgm/horror-2.mp3"]
    assert len(SoundStudio.plan(["bgm"], ["horror"], {"bgm/horror-1.mp3"}, True)) == 2
    assert set(STING) >= {"scare", "twist", "lie", "win", "lose"}


def test_manifest_lists_existing_files(tmp_path):
    for f in ("bgm/horror-1.mp3", "bgm/horror-2.mp3", "bgm/tense-1.mp3", "sting/scare.mp3", "whisper/w1.wav"):
        (tmp_path / f).parent.mkdir(exist_ok=True)
        (tmp_path / f).write_bytes(b"x")
    m = write_manifest(tmp_path)
    assert m["bgm"] == {"horror": ["bgm/horror-1.mp3", "bgm/horror-2.mp3"], "tense": ["bgm/tense-1.mp3"]}
    assert m["sting"] == {"scare": "sting/scare.mp3"} and m["whisper"] == ["whisper/w1.wav"]


def test_read_sound_files_from_dir_and_tar(tmp_path):
    (tmp_path / "bgm").mkdir()
    (tmp_path / "bgm" / "horror-1.mp3").write_bytes(b"a")
    (tmp_path / "manifest.json").write_text("{}")
    (tmp_path / "evil.sh").write_text("x")
    assert set(read_sound_files(tmp_path)) == {"bgm/horror-1.mp3"}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        tar.add(tmp_path, arcname=".")
    assert read_sound_files(buf.getvalue()) == {"bgm/horror-1.mp3": b"a"}


@pytest.mark.parametrize("kind", KINDS)
def test_upload_sounds_registers_role_sound_on_s3(kind):
    blobs = FakeBlobs()

    async def body(cat):
        files = {"bgm/horror-1.mp3": fake_mp3(2), "sting/scare.mp3": fake_mp3(1, fill=1),
                 "whisper/w1.wav": pcm_to_wav(b"\x00\x00" * 10)}
        report = await upload_sounds(cat, files)
        assert all(r.startswith("올림") for r in report.values()), report
        sound = (await cat.cast())[SOUND_ROLE]
        assert set(sound) == {"bgm/horror-1", "sting/scare", "whisper/w1"}
        assert all(src.startswith("/api/media/") for src in sound.values())
        assert any(k.startswith("media/") for k in blobs.objects)          # 바이트는 S3 에
        again = await upload_sounds(cat, files)                             # 다시 돌려도 안전
        assert all(r.startswith("skip") for r in again.values())
    run(kind, body, blobs)


# ----------------------------------------------------------------------------- 사건 전용 음악
def _case():
    from makgan_contract.seeds import seed_case
    return seed_case("pudding")


def test_contract_music_is_media():
    c = content_of(Case.model_validate({**content_of(_case()), "music": {"court": "/api/media/" + "a" * 24, "model": "lyria-3.5"}}))
    assert c["music"]["court"].endswith("a" * 24)
    assert "music" not in strip_media(c)                                    # 미디어만 바뀐 것으로 본다
    assert "a" * 24 in referenced_assets(c)
    assert "music" not in without_generated_media(c)
    assert "music" in Case.model_validate(c).public_view()                  # 화면이 재생한다


def test_case_prompt_enforces_instrumental_and_tone():
    case = _case()
    p = case_prompt(case, "court")
    assert "STRICTLY INSTRUMENTAL" in p and "no singing" in p and case.title in p and "2 minutes" in p
    horror = case.model_copy(update={"tone": "horror"})
    assert "dread" in case_prompt(horror, "court")
    assert case.title not in case_prompt(case, "court", with_story=False)
    assert "30-second" in case_prompt(case, "behind") and "epilogue" in case_prompt(case, "behind")
    assert abs(estimate_case_usd() - 0.12) < 1e-9 and abs(estimate_case_usd(["court"]) - 0.08) < 1e-9


class FakeMusic(CaseMusicStudio):
    """음악 모델 대역 — 차례대로 (바이트, 글) 을 돌려준다. vocals: 듣기 검사 결과 차례"""

    def __init__(self, catalog, outputs, vocals=()):
        self.catalog, self.model, self.behind_model, self.verify_model, self.bitrate = (
            catalog, "lyria-3.5", "lyria-3-clip-preview", "v", 0)
        self.outputs, self.vocals, self.prompts = list(outputs), list(vocals), []

    async def music(self, prompt, model):
        self.prompts.append((model, prompt))
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    async def has_vocals(self, data):
        return self.vocals.pop(0) if self.vocals else None


@pytest.mark.parametrize("kind", KINDS)
def test_case_music_attach_is_safe_and_idempotent(kind):
    async def body(cat):
        studio = FakeMusic(cat, [(fake_mp3(120), ["[[A0]]"]), (fake_mp3(30, fill=1), ["<instrumental>"])])
        result = await studio.attach("pudding")
        assert result.startswith("ok: court 120s, behind 30s") and "효과음" in result, result
        rec = await cat.record("pudding")
        assert rec.case.music.court.startswith("/api/media/") and rec.case.music.behind and rec.case.music.model == "lyria-3.5"
        assert [m for m, _ in studio.prompts] == ["lyria-3.5", "lyria-3-clip-preview"] and "epilogue" in studio.prompts[1][1]
        assets = {a.meta.get("target"): a for a in await cat.assets("pudding")}
        assert assets["music:court"].kind == "audio" and assets["music:court"].mime == "audio/mpeg"
        assert await studio.attach("pudding") == "skip: 이미 음악 있음"          # 다시 돌려도 생성하지 않음
        assert studio.outputs == []
    run(kind, body)


def test_case_music_rejects_lyrics_and_vocals_then_gives_up():
    async def body(cat):
        # 1) 가사가 붙어 옴 → 2) 듣기 검사에서 목소리 → 실패 (사건은 그대로)
        studio = FakeMusic(cat, [(fake_mp3(5), ["la la love you"]), (fake_mp3(5, fill=2), [])], vocals=["humming"])
        result = await studio.attach("pudding", parts=["court"])
        assert "실패" in result and "humming" in result
        music = (await cat.record("pudding")).case.music
        assert music.court is None and music.sfx_set        # 곡은 없고 효과음 세트만 (무료)
        # 이야기 때문에 거부 → 이야기 없이 다시 → 성공
        studio = FakeMusic(cat, [MediaError("blocked"), (fake_mp3(60), [])])
        assert (await studio.attach("pudding", parts=["court"])).startswith("ok")
        assert "Inspired by" in studio.prompts[0][1] and "Inspired by" not in studio.prompts[1][1]
    run("memory", body)


def test_enrich_adds_music_after_photos_and_survives_failure():
    from test_batch import FakeMedia

    class Boom:
        async def attach(self, case_id, force=False):
            raise RuntimeError("lyria down")

    async def body(cat):
        studio = MediaStudio(cat, FakeMedia(), MEDIA, music=FakeMusic(cat, [(fake_mp3(60), []), (fake_mp3(20, fill=3), [])]))
        report = await studio.enrich("piano", only=["cover", "music"], force=True)
        assert report["music"].startswith("ok") and (await cat.record("piano")).case.music.court
        report = await MediaStudio(cat, FakeMedia(), MEDIA, music=Boom()).enrich("pudding", only=["cover"])
        assert "music" not in report                                       # 고른 대상에 music 이 없으면 건너뜀
        report = await MediaStudio(cat, FakeMedia(), MEDIA, music=Boom()).enrich("pudding", only=["music"])
        assert report["music"].startswith("failed")                         # 실패해도 사건 · 사진은 그대로
    run("memory", body)


def test_audio_price_and_ledger():
    assert audio_price("lyria-3-clip-preview") == 0.04
    assert audio_price("lyria-3.5") == 0.08
    ledger = Ledger()
    ledger.audio("gemini", "lyria-3-clip-preview")
    assert ledger.images == 1 and abs(ledger.image_usd - 0.04) < 1e-9


def test_json_schema_hides_music():
    from batch_app.generator import case_json_schema
    assert "music" not in case_json_schema()["properties"]
    json.dumps(case_json_schema())


# ----------------------------------------------------------------------------- 효과음 세트
def test_pick_sfx_set_by_place_then_stable_hash():
    from batch_app.media.sfx import HORROR_SETS, pick_sfx_set
    base = _case()
    assert pick_sfx_set(base.model_copy(update={"tone": "serious"})) == "city"
    hosp = base.model_copy(update={"tone": "horror", "location": "폐쇄된 요양 병원 3층"})
    assert pick_sfx_set(hosp) == "hospital"
    plain = base.model_copy(update={"tone": "horror", "location": "", "title": "그 밤", "tagline": "", "summary": ""})
    assert pick_sfx_set(plain) in HORROR_SETS and pick_sfx_set(plain) == pick_sfx_set(plain)


def test_sfx_segments_use_relative_floor():
    from batch_app.media.sfx import segments
    # 바닥 잡음 -50dB, 소리 -20dB (0.05초 창) — 고정 -55dB 기준이면 한 덩어리지만 상대 기준으로는 셋
    env = [-50] * 10 + [-20] * 8 + [-50] * 20 + [-20] * 4 + [-50] * 20 + [-22] * 30 + [-50] * 10
    segs = segments(env, 0.05)
    assert len(segs) == 3 and abs(segs[0][0] - 0.5) < 1e-9 and abs(segs[1][1] - segs[1][0] - 0.2) < 1e-9
