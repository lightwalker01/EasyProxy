"""DUAL: sottotitoli scelti per lingua e fonti che rispondono 503 per un momento."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import make_mocked_request

from services import proxy_dual
from services.dual import service
from services.dual import subtitles as dual_subtitles
from services.dual.http_client import AssetFetchError

LANGUAGES = ["ar", "cs", "da", "de", "el", "es", "fi", "fr", "he", "hu", "id", "is",  # 12 prima dell'italiano
             "it", "ja", "en", "ko", "nl", "no", "pl", "pt", "ro", "ru", "sv"]
AES = '#EXT-X-KEY:METHOD=AES-128,URI="{}.key"\n'
VIDEO = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION=1920x1080\nv.m3u8\n"
MEDIA = "#EXTM3U\n{}#EXTINF:4,\n{}0.ts\n#EXT-X-ENDLIST\n"


def master(languages):
    lines = ["#EXTM3U", '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",LANGUAGE="ita",NAME="Italian",URI="ita.m3u8"']
    lines += [f'#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",LANGUAGE="{code}",NAME="{code}",URI="sub-{code}.m3u8"'
              for code in languages]
    return "\n".join([*lines, '#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION=1280x720,AUDIO="a"', "x.m3u8", ""])


class Source:
    """Fonte finta: oltre `room` richieste insieme risponde 503, come quella vera."""

    def __init__(self, languages, room, always_busy=()):
        self.languages, self.room, self.always_busy = languages, room, always_busy
        self.active, self.asked = 0, []

    def body(self, name):
        if name.endswith(".key"):
            return b"k" * 16
        if name in ("video.m3u8", "audio.m3u8"):
            return (VIDEO if name == "video.m3u8" else master(self.languages)).encode()
        stem = name.removesuffix(".m3u8")
        return MEDIA.format("" if stem == "v" else AES.format(stem), stem).encode()

    @asynccontextmanager
    async def get(self, url, **_):
        name = url.rsplit("/", 1)[1]
        self.asked.append(name)
        self.active += 1
        try:
            busy = self.active > self.room or name in self.always_busy
            await asyncio.sleep(0.01)
            body = self.body(name)

            async def read():
                return body

            async def text():
                return body.decode()

            async def first(_limit):
                return body

            yield SimpleNamespace(status=503 if busy else 200, url=url, read=read, text=text,
                                  content=SimpleNamespace(readexactly=first))
        finally:
            self.active -= 1


def build(monkeypatch, tmp_path, source, lookup=None, **extra):
    async def session(*_, **__):
        return source, None

    async def public(*_, **__):
        return True

    async def cached(_payload):
        return {"status": "ok", "offset": 1.0, "rate": 1.0, "reference_matches_video": True}

    async def main():
        service.configure_cache(tmp_path)
        monkeypatch.setattr(service.offsets, "lookup", lookup or cached)
        for module in (service, proxy_dual, dual_subtitles):
            for name in ("resolves_publicly", "valid_public_url"):
                if hasattr(module, name):
                    monkeypatch.setattr(module, name, public if name == "resolves_publicly" else lambda *_, **__: True)
        monkeypatch.setattr(proxy_dual, "_BUSY_DELAYS", (0.02, 0.05), raising=False)
        proxy = type("Proxy", (proxy_dual.HLSProxyDualMixin,), {"_get_proxy_session": staticmethod(session)})()
        return await proxy._build_dual_result(make_mocked_request("GET", "/dual/manifest.m3u8"), {
            "video": {"d": "https://video.example/video.m3u8"},
            "audio": {"d": "https://audio.example/audio.m3u8"},
            "audio_lang": "ita", "resolution": 1080, **extra,
        })

    return asyncio.run(main())


def languages_of(result):
    return [item["language"] for item in result["subtitles"]]


def test_italian_is_found_after_the_first_twelve(monkeypatch, tmp_path):
    source = Source(LANGUAGES, room=99)
    assert languages_of(build(monkeypatch, tmp_path, source)) == ["it", "en"]
    assert {name for name in source.asked if name.startswith("sub-")} == {
        "sub-it.m3u8", "sub-it.key", "sub-en.m3u8", "sub-en.key"}
    first_subtitle = next(index for index, name in enumerate(source.asked) if name.startswith("sub-"))
    assert source.asked.index("ita.key") < first_subtitle, "prima l'audio"


def test_crowded_source_does_not_lose_anything(monkeypatch, tmp_path):
    for _ in range(10):
        assert languages_of(build(monkeypatch, tmp_path, Source(LANGUAGES, room=2))) == ["it", "en"]


def test_other_audio_language_and_no_useful_subtitles(monkeypatch, tmp_path):
    result = build(monkeypatch, tmp_path, Source(["de", "fr"], room=9))
    assert languages_of(result) == ["de", "fr"], "senza lingue utili restano le altre"


def test_broken_subtitle_does_not_stop_the_video(monkeypatch, tmp_path):
    source = Source(LANGUAGES, room=9, always_busy=("sub-it.m3u8",))
    result = build(monkeypatch, tmp_path, source)
    assert languages_of(result) == ["en"] and result["status"] == "ok"
    assert source.asked.count("sub-it.m3u8") == 3


def test_source_that_stays_busy_is_reported(monkeypatch, tmp_path):
    with pytest.raises(proxy_dual.DualLinksError, match="503"):
        build(monkeypatch, tmp_path, Source(LANGUAGES, room=9, always_busy=("ita.key",)))


@pytest.mark.parametrize("name, code, wanted", [
    ("Italian", "", True), ("Italiano (forced)", "", True), ("x", "it-IT", True), ("English [CC]", "", True),
    ("French", "fr", False), ("Polish", "pl", False), ("Swedish", "", False),
])
def test_language_names(name, code, wanted):
    entries = [{"name": name, "language": code}, {"name": "Italian", "language": "ita"}]
    picked = proxy_dual._pick_subtitles(entries, "ita", others=False)
    assert (entries[0] in picked) is wanted
    assert len(proxy_dual._pick_subtitles(entries, "ita", others=True)) == 2


@pytest.mark.parametrize("status, tries", [(503, 3), (429, 3), (404, 1)])
def test_subtitle_file_is_asked_again_only_when_busy(monkeypatch, status, tries):
    asked = []

    async def download(url, *_args, **_kwargs):
        asked.append(url)
        raise AssetFetchError("no", upstream_status=status)

    monkeypatch.setattr(dual_subtitles, "download_asset", download)
    monkeypatch.setattr(dual_subtitles, "BUSY_DELAYS", (0, 0))
    with pytest.raises(AssetFetchError):
        asyncio.run(dual_subtitles.SubtitleStore()._fetch({}, "https://video.example/a.srt"))
    assert len(asked) == tries


def test_subtitles_follow_the_clock_of_the_video():
    cue = "00:01.000 --> 00:02.000\nciao\n"
    mapped = "WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:{},LOCAL:00:00:00.000\n\n" + cue
    plain = "WEBVTT\n\n" + cue
    assert dual_subtitles.on_clock(plain, 1.4) == mapped.format(126000)
    assert dual_subtitles.on_clock(plain, 0) == plain
    assert dual_subtitles.on_clock(mapped.format(900), 1.4) == mapped.format(900)
    assert "MPEGTS:216900," in dual_subtitles.shift_webvtt(mapped.format(900), 1.0, 1.0, 1.4)
