"""Movy: ricerca del titolo sugli altri server, con un'API simulata."""
import asyncio
import json
import time
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from extractors import movy
from extractors.base import ExtractorError
from services.proxy_dual import HLSProxyDualMixin
from utils import net_guard

SIZES = {"uhd": "3840x1600", "fhd": "1920x800", "hd": "1280x690", "sd": "640x360"}
MEDIA = "#EXTM3U\n#EXTINF:4,\n0.ts\n"
PAGE = "https://www.movy.sx/movie/7"


def extract(monkeypatch, servers, url=PAGE):
    """`servers`: nome -> dati del server. Gli altri rispondono 500, come il sito vero."""
    asked = []

    async def main():
        async def seed(request):
            return web.json_response({"seed": "s"})

        async def sources(request):
            asked.append((request.match_info["server"], dict(request.query)))
            data = servers.get(request.match_info["server"])
            if data == "slow":
                await asyncio.sleep(30)
            if isinstance(data, int):
                return web.Response(status=data)
            return web.Response(status=500) if data is None else web.Response(text=json.dumps(data))

        async def playlist(request):
            kind = request.match_info["kind"]
            text = MEDIA if kind == "media" else None
            if kind in SIZES:
                text = f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION={SIZES[kind]}\na.m3u8\n"
            return web.Response(status=404) if text is None else web.Response(text=text)

        app = web.Application()
        app.router.add_get("/seed", seed)
        app.router.add_get("/{server}/sources", sources)
        app.router.add_get("/cdn/{kind}/{name}", playlist)
        async with TestServer(app) as server:
            base = str(server.make_url("")).rstrip("/")
            monkeypatch.setattr(movy, "_API", base)
            monkeypatch.setattr(movy, "decrypt_movy", lambda body, *_: body)
            monkeypatch.setattr(net_guard, "_ALLOW_ALL", True)
            real = movy.MovyExtractor._make_request

            async def local(self, address, *args, **kwargs):
                return await real(self, address.replace("https://cdn.example", f"{base}/cdn"), *args, **kwargs)

            monkeypatch.setattr(movy.MovyExtractor, "_make_request", local)
            monkeypatch.setattr("extractors.base.asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": _no_wait}))
            extractor = movy.MovyExtractor({}, bypass_warp=True)
            try:
                return await extractor.extract(url)
            except ExtractorError as exc:
                return str(exc)
            finally:
                await extractor.close()

    return asyncio.run(main()), asked


async def _no_wait(_seconds):
    return None


@pytest.fixture(autouse=True)
def _forget():
    movy._CHOICES.clear()


def offer(kind, name="a"):
    return {"playlist": f"https://cdn.example/{kind}/{name}.m3u8"}


def server_of(result):
    return result["source_page"].split("server=")[1]


@pytest.mark.parametrize("main", [
    offer("fhd"), offer("uhd"),
    {**offer("dead"), "sources": [{"url": "https://cdn.example/x/1.m3u8", "quality": "1080p"}]},  # qualità già dichiarata
])
def test_main_server_with_1080p_is_enough(monkeypatch, main):
    result, asked = extract(monkeypatch, {"miami": main, "boise": offer("uhd")})
    assert server_of(result) == "miami" and result["destination_url"] == main["playlist"]
    assert [name for name, _ in asked] == ["miami"] and "captured_manifest" not in result


@pytest.mark.parametrize("servers,expected", [
    ({"boise": offer("hd"), "tampa": offer("uhd"), "delhi": offer("fhd")}, "tampa"),       # la qualità migliore
    ({"atlanta": offer("dead"), "phoenix": offer("fhd"), "seattle": offer("fhd")}, "phoenix"),  # a parità, l'ordine
    ({"miami": offer("hd"), "dallas": offer("fhd")}, "dallas"),                            # il principale ha poco
    ({"miami": offer("hd"), "dallas": offer("hd")}, "miami"),                              # a parità resta il principale
    ({"miami": offer("sd"), "dallas": offer("sd")}, "miami"),                              # sotto i 720p gli altri non contano
    ({"portland": offer("sd"), "seattle": offer("media")}, "seattle"),                     # qualità ignota: ultima risorsa
    ({"miami": offer("dead")}, "miami"),                                                   # forse un errore passeggero
])
def test_choice_between_servers(monkeypatch, servers, expected):
    result, asked = extract(monkeypatch, servers)
    assert server_of(result) == expected
    assert {name for name, _ in asked} == set(movy._SERVERS)


def test_slow_servers_do_not_hold_the_search(monkeypatch):
    monkeypatch.setattr(movy, "_SEARCH_SECONDS", 0.3)
    started = time.monotonic()
    result, _ = extract(monkeypatch, {"boise": "slow", "berlin": offer("fhd")})
    assert server_of(result) == "berlin" and time.monotonic() - started < 3


def test_choice_is_remembered(monkeypatch):
    servers = {"dallas": offer("fhd")}
    extract(monkeypatch, servers)
    result, asked = extract(monkeypatch, servers)
    assert server_of(result) == "dallas" and [name for name, _ in asked] == ["dallas"]
    result, asked = extract(monkeypatch, {"tampa": offer("fhd")})
    assert server_of(result) == "tampa", "il server ricordato non funziona più: si cerca di nuovo"
    for number in range(movy._MAX_CHOICES + 5):
        movy._remember(("movie", str(number), None, None), "boise")
    assert len(movy._CHOICES) == movy._MAX_CHOICES


def test_hints_only_for_the_other_servers(monkeypatch):
    page = f"https://www.movy.sx/tv/7/1/2?title={quote('Sì & no')}&year=1994&imdb=tt1"
    result, asked = extract(monkeypatch, {"phoenix": offer("fhd")}, page)
    assert result["source_page"] == "https://www.movy.sx/tv/7/1/2?server=phoenix"
    assert "title" not in asked[0][1]
    hints = asked[-1][1]
    assert (hints["title"], hints["year"], hints["imdbId"], hints["seasonId"], hints["episodeId"]) == (
        quote("Sì & no", safe=""), "1994", "tt1", "1", "2")


def test_one_playlist_per_quality_becomes_a_master(monkeypatch):
    sources = [{"url": f"https://cdn.example/media/{q}.m3u8", "quality": q} for q in ("720p", "4K", "1080p")]
    sources.append({"url": "https://cdn.example/film.mp4", "quality": "1080p"})
    result, _ = extract(monkeypatch, {"boise": {"sources": sources}})
    assert result["destination_url"].endswith("/4K.m3u8")
    pick = HLSProxyDualMixin._pick_video
    for wanted, name in ((2160, "4K"), (1080, "1080p"), (720, "720p")):
        url, resolution, *_ = pick(result["captured_manifest"], result["destination_url"], wanted)
        assert (url, resolution) == (f"https://cdn.example/media/{name}.m3u8", wanted)


def test_pinned_server_is_never_replaced(monkeypatch):
    servers = {"miami": offer("uhd"), "dallas": offer("hd", "d")}
    result, asked = extract(monkeypatch, servers, f"{PAGE}?server=dallas")
    assert result["destination_url"].endswith("/d.m3u8") and [name for name, _ in asked] == ["dallas"]
    message, asked = extract(monkeypatch, {"miami": servers["miami"]}, f"{PAGE}?server=dallas")
    assert "500" in message and [name for name, _ in asked] == ["dallas"]
    message, asked = extract(monkeypatch, servers, f"{PAGE}?server=../x")
    assert message == "Movy: unknown server" and not asked


@pytest.mark.parametrize("servers", [{}, {"miami": {"playlist": ""}}, {"boise": {"sources": []}}, {"portland": offer("sd")}])
def test_missing_title(monkeypatch, servers):
    message, asked = extract(monkeypatch, servers)
    assert message == "Movy: title not available on any server"
    assert {name for name, _ in asked} == set(movy._SERVERS)
    message, asked = extract(monkeypatch, servers)
    assert message == "Movy: title not available on any server" and not asked


@pytest.mark.parametrize("status", [403, 429, 503])
def test_passing_errors_are_not_remembered(monkeypatch, status):
    message, _ = extract(monkeypatch, {"miami": status})
    assert str(status) in message
    result, _ = extract(monkeypatch, {"miami": offer("fhd")})
    assert server_of(result) == "miami"
