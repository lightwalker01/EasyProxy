"""DUAL: titoli lenti a prepararsi, rifiuti passeggeri del video; vixcloud come vixsrc."""
import asyncio
import base64
import json

import pytest
from aiohttp import ClientSession, ClientTimeout, web
from aiohttp.test_utils import TestServer

import config
import config_store
from extractors.base import ExtractorError
from extractors.vixsrc import VixSrcExtractor
from services import proxy_dual, proxy_shared
from services.proxy import HLSProxy
from utils import net_guard

LINK = "/dual/manifest.m3u8?d=" + base64.urlsafe_b64encode(json.dumps({"video": "v", "audio": "a"}).encode()).decode()


@pytest.fixture(autouse=True)
def _open(monkeypatch):
    monkeypatch.setattr(proxy_dual, "check_password", lambda _: True)
    monkeypatch.setattr(proxy_dual, "DUAL_STREAM_AFTER_SECONDS", 0.05)


def serve(monkeypatch, build, scenario):
    async def main():
        proxy = HLSProxy()
        monkeypatch.setattr(proxy, "_build_dual_result", build)
        app = web.Application()
        app.router.add_get("/dual/manifest.m3u8", proxy.handle_dual_server_m3u8)
        async with TestServer(app) as server, ClientSession() as client:
            await scenario(proxy, client, str(server.make_url(LINK)))

    asyncio.run(main())


def test_build_survives_the_player_and_is_shared(monkeypatch):
    started, finished = [], []

    async def build(_request, _body, from_player):
        started.append(1)
        await asyncio.sleep(0.5)
        finished.append(1)
        return {"m3u8": "#EXTM3U\nvideo.m3u8\n"}

    async def scenario(proxy, client, link):
        with pytest.raises(asyncio.TimeoutError):  # il player si stanca
            async with client.get(link, timeout=ClientTimeout(total=0.2)) as response:
                await response.read()

        async def play():
            async with client.get(link) as response:
                return response.status, await response.text()

        for status, text in await asyncio.gather(play(), play()):
            assert status == 200 and text.startswith("#EXTM3U\n#") and text.count("#EXTM3U") == 1
            assert "video.m3u8" in text
        assert (len(started), len(finished)) == (1, 1) and not proxy._dual_builds
        await play()
        assert len(started) == 2, "una preparazione finita non si riusa"

    serve(monkeypatch, build, scenario)


def test_quick_answers_do_not_change(monkeypatch):
    async def build(_request, body, from_player):
        if body.get("video") == "v":
            raise proxy_dual.DualLinksError(409, "no sync")

    async def scenario(proxy, client, link):
        async with client.get(link) as response:
            assert response.status == 409 and (await response.json())["detail"] == "no sync"
        assert not proxy._dual_builds

    serve(monkeypatch, build, scenario)


@pytest.mark.parametrize("refusals, dual, status, asked", [(1, True, 200, 2), (9, True, 403, 2), (1, False, 403, 1)])
def test_refused_dual_playlist_is_asked_twice(monkeypatch, refusals, dual, status, asked):
    requests = []

    async def playlist(_request):
        requests.append(1)
        if len(requests) <= refusals:
            return web.Response(status=403)
        return web.Response(text="#EXTM3U\n#EXTINF:4,\n0.ts\n#EXT-X-ENDLIST\n", content_type="application/vnd.apple.mpegurl")

    async def main():
        proxy = HLSProxy()

        async def no(*_, **__):
            return False

        monkeypatch.setattr(proxy, "_waf_impersonation_works", no)
        monkeypatch.setattr(net_guard, "_ALLOW_ALL", True)
        monkeypatch.setattr(config, "_get_dynamic_warp_enabled", lambda: False)
        app = web.Application()
        app.router.add_get("/v.m3u8", playlist)
        app.router.add_get("/proxy/hls/manifest.m3u8", proxy.handle_proxy_request)
        async with TestServer(app) as server, ClientSession() as client:
            query = {"url": str(server.make_url("/v.m3u8")), "warp": "off", "api_password": config.API_PASSWORD or ""}
            if dual:
                query["direct_hls"] = "1"
            async with client.get(server.make_url("/proxy/hls/manifest.m3u8"), params=query) as response:
                assert response.status == status, await response.text()

    asyncio.run(main())
    assert len(requests) == asked


@pytest.mark.parametrize("host", ["vixsrc", "vixcloud", "VixCloud", ""])
def test_vixcloud_follows_the_settings_of_vixsrc(monkeypatch, host):
    routes = []

    async def extract(_self, _url, **_):
        routes.append(proxy_shared.BYPASS_WARP_CONTEXT.get())
        raise ExtractorError("basta")

    async def main():
        proxy = HLSProxy()
        app = web.Application()
        app.router.add_get("/extractor/video", proxy.handle_extractor_request)
        async with TestServer(app) as server, ClientSession() as client:
            query = {"d": f"https://vixsrc.to/tv/{len(host)}{host.isupper():d}/1/{ord((host or 'x')[0])}",
                     "api_password": config.API_PASSWORD or ""}
            if host:
                query["host"] = host
            await client.get(server.make_url("/extractor/video"), params=query)

    monkeypatch.setattr(VixSrcExtractor, "extract", extract)
    real = config_store.get
    monkeypatch.setattr(config_store, "get", lambda name, default=None: ["vixsrc"] if name == "warp_off_extractors" else real(name, default))
    asyncio.run(main())
    assert routes == [True]
    assert proxy_shared.get_extractor_routing_overrides(host or "vixsrc") == (True, False)
