"""Movy: ricerca del titolo sugli altri server, con un'API simulata."""
import asyncio
import json
from urllib.parse import quote

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from extractors import movy
from extractors.base import ExtractorError
from services.proxy_dual import HLSProxyDualMixin
from utils import net_guard

MASTER = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION=1920x1080\na.m3u8\n"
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
            return web.Response(status=500) if data is None else web.Response(text=json.dumps(data))

        async def playlist(request):
            text = {"master": MASTER, "media": MEDIA}.get(request.match_info["kind"])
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
            monkeypatch.setattr(movy.asyncio, "sleep", _no_wait)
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


def test_main_server_answers_alone(monkeypatch):
    result, asked = extract(monkeypatch, {"miami": {"playlist": "https://cdn.example/master/a.m3u8"}, "boise": {}})
    assert result["destination_url"] == "https://cdn.example/master/a.m3u8"
    assert result["source_page"] == f"{PAGE}?server=miami"
    assert [name for name, _ in asked] == ["miami"]
    assert "captured_manifest" not in result


def test_other_servers_when_the_main_one_fails(monkeypatch):
    servers = {
        "atlanta": {"playlist": "https://cdn.example/dead/a.m3u8"},  # indicato ma non raggiungibile
        "phoenix": {"playlist": "https://cdn.example/master/p.m3u8"},
        "seattle": {"playlist": "https://cdn.example/master/s.m3u8"},
    }
    page = f"https://www.movy.sx/tv/7/1/2?title={quote('Sì & no')}&year=1994&imdb=tt1"
    result, asked = extract(monkeypatch, servers, page)
    assert result["destination_url"].endswith("/p.m3u8"), "il primo nell'ordine, non il più veloce"
    assert result["source_page"] == "https://www.movy.sx/tv/7/1/2?server=phoenix"
    names = [name for name, _ in asked]
    assert names[:3] == ["miami", "miami", "boise"] and len(names) == 7, "si ferma al gruppo che risponde"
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
    servers = {"miami": {"playlist": "https://cdn.example/master/m.m3u8"}, "dallas": {"playlist": "https://cdn.example/master/d.m3u8"}}
    result, asked = extract(monkeypatch, servers, f"{PAGE}?server=dallas")
    assert result["destination_url"].endswith("/d.m3u8") and [name for name, _ in asked] == ["dallas"]
    message, asked = extract(monkeypatch, {"miami": servers["miami"]}, f"{PAGE}?server=dallas")
    assert "500" in message and [name for name, _ in asked] == ["dallas"]
    message, asked = extract(monkeypatch, servers, f"{PAGE}?server=../x")
    assert message == "Movy: unknown server" and not asked


@pytest.mark.parametrize("servers", [{}, {"miami": {"playlist": ""}}, {"boise": {"sources": []}}])
def test_missing_title(monkeypatch, servers):
    message, asked = extract(monkeypatch, servers)
    assert message == "Movy: title not available on any server"
    assert {name for name, _ in asked} == set(movy._SERVERS)
