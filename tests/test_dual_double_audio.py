"""DUAL: italiano predefinito, originale selezionabile, video mai modificato, formati dichiarati per quello che sono."""
import asyncio
import re
import shutil
import subprocess

import pytest
from tests.test_dual_subtitles import Source, build

from services.dual.audio import AudioStore
from services.dual.video import audio_tracks
from utils.hls_master import attributes

STREAM = "#EXTM3U\n{}#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION=1920x1080{}\nv.m3u8\n"
ENGLISH = '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="o",LANGUAGE="en",NAME="English"{}\n'
ITALIAN = '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="o",LANGUAGE="it",NAME="Italiano",URI="it.m3u8"\n'


def box(kind, *parts):
    body = b"".join(parts)
    return (len(body) + 8).to_bytes(4, "big") + kind + body


def track(handler, codec, language="und", version=0):
    packed = sum((ord(char) - 96) << shift for char, shift in zip(language, (10, 5, 0)))
    mdhd = bytes([version]) + bytes(31 if version else 19) + packed.to_bytes(2, "big") + bytes(2)
    stsd = bytes(7) + b"\1" + box(codec, bytes(28))
    return box(b"trak", box(b"tkhd", bytes(84)), box(
        b"mdia", box(b"mdhd", mdhd), box(b"hdlr", bytes(8) + handler + bytes(12)),
        box(b"minf", box(b"stbl", box(b"stsd", stsd)))))


def init(*tracks):
    return box(b"ftyp", b"iso5") + box(b"moov", box(b"mvhd", bytes(100)), *tracks)


VIDEO = track(b"vide", b"avc1")


def test_tracks_of_an_fmp4_video():
    assert audio_tracks(init(VIDEO)) == []
    assert audio_tracks(init(VIDEO, track(b"soun", b"mp4a", "eng"))) == [("mp4a.40.2", "eng")]
    assert audio_tracks(init(track(b"soun", b"ec-3", "fra", version=1), VIDEO, track(b"soun", b"ac-3"))) == [
        ("ec-3", "fra"), ("ac-3", "")]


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


def play(monkeypatch, tmp_path, video, header=None):
    text = build(monkeypatch, tmp_path, Film(video, header))["m3u8"]
    assert "dual_video_track" not in text, "il video arriva com'è"
    audio = [attributes(line) for line in text.splitlines() if "TYPE=AUDIO" in line]
    assert [item["DEFAULT"] for item in audio] == ["YES"] + ["NO"] * (len(audio) - 1)
    assert audio[0]["LANGUAGE"] == "ita" and len({item["NAME"] for item in audio}) == len(audio)
    codecs = re.search(r'CODECS="([^"]+)"', text)[1]
    return [(item["NAME"], item.get("LANGUAGE"), "URI" in item) for item in audio[1:]], codecs


AAC, AC3, EC3 = (track(b"soun", codec, "eng") for codec in (b"mp4a", b"ac-3", b"ec-3"))
INSIDE = ("Originale", "eng", False)


@pytest.mark.parametrize("header, original, codecs", [
    (init(VIDEO, AAC), [INSIDE], "avc1.640028,mp4a.40.2"),
    (init(VIDEO, AC3), [INSIDE], "avc1.640028,mp4a.40.2,ac-3"),
    (init(VIDEO, EC3), [INSIDE], "avc1.640028,mp4a.40.2,ec-3"),
    (init(VIDEO), [], "avc1.640028,mp4a.40.2"),
    (b"rotto", [("Originale", None, False)], "avc1.640028,mp4a.40.2"),
    (None, [("Originale", None, False)], "avc1.640028,mp4a.40.2"),  # MPEG-TS
])
def test_audio_inside_the_video(monkeypatch, tmp_path, header, original, codecs):
    assert play(monkeypatch, tmp_path, STREAM.format("", ""), header) == (original, codecs)


@pytest.mark.parametrize("media, original", [
    (ENGLISH.format(',URI="en.m3u8"') + ITALIAN, [("English", "en", True)]),
    (ENGLISH.format(',URI="en.m3u8"') + ENGLISH.format(',URI="en2.m3u8"'), [
        ("English", "en", True), ("English 2", "en", True)]),
    (ENGLISH.format(""), [("English", "en", False)]),
])
def test_audio_declared_by_the_video_source(monkeypatch, tmp_path, media, original):
    video = STREAM.format(media, ',CODECS="hvc1.2.4.L153.B0,ec-3",AUDIO="o"')
    assert play(monkeypatch, tmp_path, video) == (original, "hvc1.2.4.L153.B0,mp4a.40.2,ec-3")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="serve ffmpeg")
@pytest.mark.parametrize("codec, entry", [("aac", b"mp4a"), ("ac3", b"ac-3"), ("eac3", b"ec-3")])
def test_every_audio_format_can_be_shifted(monkeypatch, tmp_path, codec, entry):
    source = tmp_path / "voce.ts"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=1000:r=48000:d=2", "-ac", "2",
                    "-c:a", codec, str(source)], check=True)
    store = AudioStore(str(tmp_path / "store"))

    async def download(_hid, _metadata, target, index=None):
        target.write_bytes(source.read_bytes())

    metadata = {"durs": [2.0], "iv": "", "init": ""}
    monkeypatch.setattr(store, "_download_with_refresh", download)
    monkeypatch.setattr(store, "metadata", lambda _hid: metadata)
    monkeypatch.setattr(store, "timeline", lambda *_: [{"idx": 0, "trim": 0.0, "start": 1.5, "duration": 2.0}])

    async def main():
        shared = {"metadata": metadata, "key": b""}
        header, fragment = await store._convert("a" * 8, 0, 1.5, 1.0, shared)

        async def ready(*_):
            return header, fragment

        monkeypatch.setattr(store, "fragment_bytes", ready)
        return header, await store.gap_fragment("a" * 8, 1.5, 1.0, 1.5) + fragment

    header, media = asyncio.run(main())
    assert entry in header
    whole = tmp_path / "tutto.mp4"
    whole.write_bytes(header + media)
    check = subprocess.run(["ffmpeg", "-v", "error", "-i", str(whole), "-f", "null", "-"], capture_output=True, text=True)
    assert check.returncode == 0 and not check.stderr
