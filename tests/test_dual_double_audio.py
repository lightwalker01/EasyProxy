"""DUAL: italiano predefinito, lingua originale selezionabile, audio incluso nel video offerto a parte."""
import asyncio
import re
import shutil
import subprocess

import pytest

import config_store
from tests.test_dual_subtitles import Source, build

from services.dual import audio
from services.dual.audio import AudioStore
from services.dual.http_client import AssetFetchError
from services.dual.languages import language_code, rendition_language
from services.dual.tracks import SplitError, Track, mp4_tracks
from utils.hls_master import attributes

STREAM = "#EXTM3U\n{}#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION=1920x1080{}\nv.m3u8\n"
ENGLISH = '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="o",LANGUAGE="en",NAME="English"{}\n'
ITALIAN = '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="o",LANGUAGE="it",NAME="Italiano",URI="it.m3u8"\n'


def box(kind, *parts):
    body = b"".join(parts)
    return (len(body) + 8).to_bytes(4, "big") + kind + body


def track(handler, codec, language="und", version=0, number=2):
    packed = sum((ord(char) - 96) << shift for char, shift in zip(language, (10, 5, 0)))
    mdhd = bytes([version]) + bytes(31 if version else 19) + packed.to_bytes(2, "big") + bytes(2)
    stsd = bytes(7) + b"\1" + box(codec, bytes(28))
    return box(b"trak", box(b"tkhd", bytes(12) + number.to_bytes(4, "big") + bytes(68)), box(
        b"mdia", box(b"mdhd", mdhd), box(b"hdlr", bytes(8) + handler + bytes(12)),
        box(b"minf", box(b"stbl", box(b"stsd", stsd)))))


def init(*tracks):
    return box(b"ftyp", b"iso5") + box(b"moov", box(b"mvhd", bytes(100)), *tracks)


VIDEO = track(b"vide", b"avc1", number=1)


def test_tracks_of_an_fmp4_video():
    picture = Track("video", "1", "avc1", "")
    assert mp4_tracks(init(VIDEO)) == [picture]
    assert mp4_tracks(init(VIDEO, track(b"soun", b"mp4a", "eng"))) == [picture, Track("audio", "2", "mp4a.40.2", "eng")]
    assert mp4_tracks(init(track(b"soun", b"ec-3", "fra", version=1), VIDEO, track(b"soun", b"ac-3", number=3))) == [
        Track("audio", "2", "ec-3", "fra"), picture, Track("audio", "3", "ac-3", "")]
    with pytest.raises(SplitError):
        mp4_tracks(init(track(b"vide", b"encv")))


@pytest.mark.parametrize("language, name, code", [
    ("ita", "", "it"), ("it-IT", "", "it"), ("Spanish", "", "es"), ("chi", "", "zh"), ("fil", "", "tl"), ("xx", "", "xx"),
    ("", "British English", "en"), ("", "Japanese", "ja"), ("fr", "French", "fr"), ("und", "Italian 5.1 (DD+)", "it"),
    ("Unknown", "Unknown", ""), ("", "Traccia 1", ""),
])
def test_language_of_a_track(language, name, code):
    assert rendition_language(language, name) == code
    assert language_code(code) == code


class Film(Source):
    """Fonte finta con il video a scelta: playlist principale e, se fMP4, la sua intestazione."""

    def __init__(self, video, header=None):
        super().__init__([], room=99)
        self.video, self.header = video, header

    def body(self, name):
        if name == "video.m3u8":
            return self.video.encode()
        if name == "init.mp4":
            return self.header
        body = super().body(name)
        if name == "v.m3u8" and self.header is not None:
            body = body.replace(b"#EXTINF", b'#EXT-X-MAP:URI="init.mp4"\n#EXTINF', 1)
        return body


def play(monkeypatch, tmp_path, video, header=None, **extra):
    """(nome, lingua, parte del video) di ogni audio originale, formati di ogni variante, parte del video per le immagini."""
    text = build(monkeypatch, tmp_path, Film(video, header), **extra)["m3u8"]
    lines = text.splitlines()
    variants = [(attributes(line), url) for line, url in zip(lines, lines[1:]) if "STREAM-INF" in line]
    audio = [attributes(line) for line in lines if "TYPE=AUDIO" in line]
    audio = [item for item in audio if item["GROUP-ID"] == variants[0][0]["AUDIO"]]
    assert [item["DEFAULT"] for item in audio] == ["YES"] + ["NO"] * (len(audio) - 1)
    assert audio[0]["LANGUAGE"] == "ita" and len({item["NAME"] for item in audio}) == len(audio)

    def part(url):
        return (re.search(r"dual_track=(\w+)", url) or ["", ""])[1]

    return ([(item["NAME"], item.get("LANGUAGE"), part(item["URI"]) if "URI" in item else None) for item in audio[1:]],
            [attributes["CODECS"] for attributes, _ in variants], part(variants[0][1]))


AAC, AC3, EC3 = (track(b"soun", codec, "eng") for codec in (b"mp4a", b"ac-3", b"ec-3"))
INSIDE = ("Originale", "eng", "2")
PLAIN = "avc1.640028,mp4a.40.2"


@pytest.mark.parametrize("header, expected", [
    (init(VIDEO, AAC), ([INSIDE], [PLAIN], "1")),
    (init(VIDEO, AC3), ([INSIDE], [f"{PLAIN},ac-3", PLAIN], "1")),
    (init(VIDEO, EC3), ([INSIDE], [f"{PLAIN},ec-3", PLAIN], "1")),
    (init(VIDEO), ([], [PLAIN], "")),
    (b"rotto", ([("Originale", None, None)], [PLAIN], "")),  # non si legge: il video resta com'è
])
def test_audio_inside_the_video(monkeypatch, tmp_path, header, expected):
    assert play(monkeypatch, tmp_path, STREAM.format("", ""), header) == expected


DECLARED = ("hvc1.2.4.L153.B0,mp4a.40.2,ec-3", "hvc1.2.4.L153.B0,mp4a.40.2")


@pytest.mark.parametrize("media, original", [
    (ENGLISH.format(',URI="en.m3u8"') + ITALIAN, [("English", "en", "")]),
    (ENGLISH.format(',URI="en.m3u8"') + ENGLISH.format(',URI="en2.m3u8"'), [
        ("English", "en", ""), ("English 2", "en", "")]),
    (ENGLISH.format(""), [("English", "en", "2")]),
])
def test_audio_declared_by_the_video_source(monkeypatch, tmp_path, media, original):
    video = STREAM.format(media, ',CODECS="hvc1.2.4.L153.B0,ec-3",AUDIO="o"')
    assert play(monkeypatch, tmp_path, video, init(VIDEO, EC3)) == (original, list(DECLARED), "1")


@pytest.mark.parametrize("original_lang, names", [
    ("", ["English", "French"]), ("fr", ["French"]), ("ja", ["English", "French"]), ("it", []),
])
def test_only_the_original_language(monkeypatch, tmp_path, original_lang, names):
    french = ENGLISH.replace('"en"', '"fr"').replace("English", "French")
    video = STREAM.format(ENGLISH.format(',URI="en.m3u8"') + french.format(',URI="fr.m3u8"'), ',AUDIO="o"')
    original, _, _ = play(monkeypatch, tmp_path, video, init(VIDEO), original_lang=original_lang)
    assert [name for name, _, _ in original] == names


def test_separation_turned_off_in_the_panel(monkeypatch, tmp_path):
    get = config_store.get
    monkeypatch.setattr(config_store, "get", lambda key, *default: key != "dual_separate_audio" and get(key, *default))
    assert play(monkeypatch, tmp_path, STREAM.format("", ""), init(VIDEO, AAC)) == (
        [("Originale", "eng", None)], [PLAIN], "")


@pytest.mark.parametrize("line", ['#EXT-X-KEY:METHOD=AES-128,URI="k.key"', "#EXT-X-BYTERANGE:100@0"])
def test_video_that_cannot_be_separated(monkeypatch, tmp_path, line):
    class Locked(Film):
        def body(self, name):
            body = super().body(name)
            return body.replace(b"#EXTINF", line.encode() + b"\n#EXTINF", 1) if name == "v.m3u8" else body

    monkeypatch.setitem(globals(), "Film", Locked)
    assert play(monkeypatch, tmp_path, STREAM.format("", ""), init(VIDEO, AAC)) == (
        [("Originale", None, None)], [PLAIN], "")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="serve ffmpeg")
@pytest.mark.parametrize("codec, entry", [("aac", b"mp4a"), ("ac3", b"ac-3"), ("eac3", b"ec-3")])
def test_every_audio_format_can_be_shifted(monkeypatch, tmp_path, codec, entry):
    source = tmp_path / "voce.ts"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=1000:r=48000:d=2", "-ac", "2",
                    "-c:a", codec, str(source)], check=True)
    store, hid = AudioStore(str(tmp_path / "store")), "a" * 16

    async def download(url, _headers, target, *_, **__):
        if url.endswith("rotto"):
            raise AssetFetchError("upstream HTTP 500", upstream_status=500)
        target.write_bytes(source.read_bytes())

    monkeypatch.setattr(audio, "download_asset", download)
    monkeypatch.setattr(audio, "RETRY_DELAYS", (0,))
    store._remember(hid, {"segs": ["https://x/buono", "https://x/rotto"], "durs": [2.0, 2.0], "starts": [0.0, 2.0],
                          "iv": "", "init": ""}, b"")

    async def main():
        return (await store.init_bytes(hid, 1.5, 1.0) + await store.gap_fragment(hid, 1.5, 1.0, 1.5)
                + await store.fragment_or_silence(hid, 0, 1.5, 1.0) + await store.fragment_or_silence(hid, 1, 1.5, 1.0))

    media = asyncio.run(main())
    assert entry in media
    whole = tmp_path / "tutto.mp4"
    whole.write_bytes(media)
    check = subprocess.run(["ffmpeg", "-v", "error", "-i", str(whole), "-f", "null", "-"], capture_output=True, text=True)
    assert check.returncode == 0 and not check.stderr
    times = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(whole)],
                           capture_output=True, text=True, check=True).stdout.split()
    assert 5.3 < float(times[-1].strip(",")) < 5.6  # the silence sits where the voice was


@pytest.mark.parametrize("answers, tries, opens", [
    ([500, None], 2, True), ([None, None], 1, True), ([429, 503, None], 3, True),
    ([500] * 9, 3, False), ([404] * 9, 1, False)])
def test_voice_is_asked_again_when_the_server_fails(monkeypatch, tmp_path, answers, tries, opens):
    asked = []

    async def download(*_, **__):
        asked.append(answers[len(asked)])
        if asked[-1]:
            raise AssetFetchError("no", upstream_status=asked[-1])
        return 1

    monkeypatch.setattr(audio, "download_asset", download)
    monkeypatch.setattr(audio, "RETRY_DELAYS", (0, 0))
    request = AudioStore(str(tmp_path))._download("https://x/a", {}, tmp_path / "a")
    if opens:
        assert asyncio.run(request) == 1
    else:
        with pytest.raises(AssetFetchError):
            asyncio.run(request)
    assert len(asked) == tries


def test_lost_segments_are_not_asked_forever(monkeypatch, tmp_path):
    """Three segments get every attempt, the others one; none is asked again right after."""
    store, hid, asked = AudioStore(str(tmp_path)), "a" * 16, []

    async def download(url, *_, **__):
        asked.append(url[-1])
        raise AssetFetchError("no", upstream_status=500)

    monkeypatch.setattr(audio, "download_asset", download)
    monkeypatch.setattr(audio, "RETRY_DELAYS", (0, 0))
    store._remember(hid, {"segs": [f"https://x/{n}" for n in range(5)], "durs": [4.0] * 5,
                          "starts": [4.0 * n for n in range(5)], "iv": "", "init": ""}, b"")

    async def main():
        for index in (0, 1, 2, 3, 4, 0, 3):
            with pytest.raises(AssetFetchError):
                await store.fragment_bytes(hid, index, 0.0, 1.0)

    asyncio.run(main())
    assert "".join(asked) == "00011122234"
