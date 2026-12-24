"""Accessi, destinazioni ammesse, link e sessioni."""

import asyncio
import re
from contextlib import asynccontextmanager
from urllib.parse import quote

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import app as app_module
import config
from services import sealed_urls, secure_state
from utils import net_guard

API = "api_password=test-api"


@pytest.fixture(autouse=True)
def _clean():
    sealed_urls._failures.clear()
    yield
    sealed_urls._failures.clear()
    net_guard._internal.clear()


def _routes_app():
    """Le rotte vere, senza le attività in background dell'avvio."""
    app = app_module.create_app()
    app.on_startup.clear()
    app.on_shutdown.clear()
    app.on_cleanup.clear()
    return app


@asynccontextmanager
async def running(origin_routes=None):
    origin_app = web.Application()
    for method, path, handler in origin_routes or []:
        origin_app.router.add_route(method, path, handler)
    async with TestServer(origin_app) as origin, TestClient(TestServer(_routes_app())) as client:
        yield client, origin


def run(coro):
    return asyncio.run(coro)


MEDIA_ROUTES = [
    "/license?url={u}", "/segment/a.ts?base_url={u}", "/playlist?url={u}", "/key?key_url={u}",
    "/proxy/hls/manifest.m3u8?d={u}", "/extractor/video?d={u}",
    "/decrypt/segment.mp4?url={u}&init_url={u}&key=00&key_id=00",
]


def test_media_routes_need_password():
    async def main():
        async with running() as (client, _):
            for route in MEDIA_ROUTES:
                resp = await client.get(route.format(u=quote("https://example.com/a.ts", safe="")))
                assert resp.status == 401, route
    run(main())


def test_media_routes_refuse_local_targets():
    async def main():
        hits = []

        async def handler(request):
            hits.append(request.path)
            return web.Response(text="#EXTM3U\n")

        async with running([("*", "/{t:.*}", handler)]) as (client, origin):
            url = quote(str(origin.make_url("/a.ts")), safe="")
            for route in MEDIA_ROUTES:
                resp = await client.get(route.format(u=url) + "&" + API)
                if route.startswith("/playlist"):
                    assert "ERROR" in await resp.text()
                else:
                    assert resp.status == 403, route
        assert hits == []
    run(main())


@pytest.mark.parametrize("url,blocked", [
    ("https://example.com/a", False), ("http://1.1.1.1/a", False), ("https://[2606:4700::1111]/", False),
    ("scorezone://channel/1", False), ("http://127.0.0.1/", True), ("http://localhost:8080/", True),
    ("http://192.168.1.1/", True), ("http://10.0.0.5:81/", True), ("http://169.254.1.1/", True),
    ("http://100.64.0.1/", True), ("http://[::1]/", True), ("http://[::ffff:192.168.1.1]/", True),
    ("http://2130706433/", True), ("http://127.1/", True), ("http://nas.home/", True),
    ("http://router/", True), ("http://0.0.0.0/", True), ("http:///a", True),
])
def test_is_blocked(url, blocked):
    assert net_guard.is_blocked(url) is blocked


def test_allowed_hosts(monkeypatch):
    hosts, networks = net_guard._parse_allowed("nas.home, 192.168.1.10:8080, 10.0.0.0/24")
    monkeypatch.setattr(net_guard, "_ALLOWED_HOSTS", hosts)
    monkeypatch.setattr(net_guard, "_ALLOWED_NETWORKS", networks)
    assert not net_guard.is_blocked("http://nas.home:81/")
    assert not net_guard.is_blocked("http://192.168.1.10:8080/")
    assert net_guard.is_blocked("http://192.168.1.10/")
    assert not net_guard.is_blocked("http://10.0.0.9/")
    assert net_guard.is_blocked("http://10.0.1.9/")


def test_direct_connections_check_redirects():
    async def main():
        async def target(request):
            return web.Response(text="ok")

        async with TestServer(web.Application()) as other:
            async def redirect(request):
                raise web.HTTPFound(str(other.make_url("/")))

            async with running([("GET", "/r", redirect), ("GET", "/ok", target)]) as (_, origin):
                net_guard.register_internal("127.0.0.1", origin.port)
                async with aiohttp.ClientSession(connector=net_guard.PublicTCPConnector()) as session:
                    async with session.get(origin.make_url("/ok")) as resp:
                        assert await resp.text() == "ok"
                    with pytest.raises(net_guard.BlockedTargetError):
                        await session.get(origin.make_url("/r"))
    run(main())


def test_playback_still_works():
    """Segmenti, chiavi e licenze passano con la password o con un link sigillato."""
    async def main():
        async def segment(request):
            return web.Response(body=b"\x47" * 376, content_type="video/mp2t")

        async def key(request):
            return web.Response(body=b"0" * int(request.query.get("n", 16)))

        async def license_(request):
            return web.Response(body=b"lic:" + await request.read())

        async def playlist(request):
            return web.Response(
                text="#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:4\n"
                     '#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n#EXTINF:4,\nseg.ts\n#EXT-X-ENDLIST\n',
                content_type="application/vnd.apple.mpegurl")

        routes = [("GET", "/seg.ts", segment), ("GET", "/key.bin", key),
                  ("POST", "/lic", license_), ("GET", "/index.m3u8", playlist)]
        async with running(routes) as (client, origin):
            net_guard.register_internal("127.0.0.1", origin.port)

            def u(path):
                return quote(str(origin.make_url(path)), safe="")

            resp = await client.get(f"/segment/seg.ts?base_url={u('/seg.ts')}&{API}")
            assert resp.status == 200 and len(await resp.read()) == 376
            for size in (16, 24):
                resp = await client.get(f"/key?key_url={quote(str(origin.make_url('/key.bin')) + f'?n={size}', safe='')}&{API}")
                assert resp.status == 200 and len(await resp.read()) == size
            resp = await client.post(f"/license?url={u('/lic')}&{API}", data=b"challenge")
            assert resp.status == 200 and await resp.read() == b"lic:challenge"
            resp = await client.post(f"/license?url={u('/lic')}&{API}", data=b"x" * 100_001)
            assert resp.status == 413

            # Dalla playlist ai segmenti seguendo gli indirizzi riscritti.
            sealed = sealed_urls.seal_query([("d", str(origin.make_url("/index.m3u8"))), ("direct_hls", "1")])
            for query in (f"d={u('/index.m3u8')}&direct_hls=1&{API}", f"sx={sealed}"):
                resp = await client.get(f"/proxy/hls/manifest.m3u8?{query}")
                text = await resp.text()
                assert resp.status == 200, text
                assert ("test-api" in text) is ("test-api" in query)
                children = re.findall(r'https?://[^\s"]+', text)
                assert len(children) == 2, text
                for child in children:
                    resp = await client.get(re.sub(r"^https?://[^/]+", "", child))
                    assert resp.status == 200, child
    run(main())


def test_sealed_links_only_for_playback():
    async def main():
        async with running() as (client, _):
            token = sealed_urls.seal_query([("d", "https://example.com/a.m3u8")])
            for path in ("/admin", "/api/admin/config", "/url-generator", "/builder", "/playlist",
                         "/api/recordings", "/", "/api/dual/memory"):
                resp = await client.get(f"{path}?sx={token}", allow_redirects=False)
                assert resp.status == 403, path
                assert "test-api" not in await resp.text()
            for path in ("/generate_urls", "/dual/sync/links", "/api/admin/config"):
                resp = await client.post(f"{path}?sx={token}", json={})
                assert resp.status == 403, path
    run(main())


def test_sealed_link_format_is_unchanged():
    # Gli addon creano questi link conoscendo solo API_PASSWORD.
    import hashlib
    expected = hashlib.sha256(b"easyproxy-state-v1:proxy-url-v1:test-api").digest()
    assert secure_state._state_key("proxy-url-v1") == expected == sealed_urls._child_key()


def test_sessions(monkeypatch):
    token = secure_state.seal_state({"scope": "admin"}, "admin-cookie")
    assert secure_state.open_state(token, "admin-cookie") == {"scope": "admin"}
    assert secure_state.open_state(token, "dash") is None
    # Resta valido dopo un riavvio, decade se cambia una password.
    monkeypatch.setattr(secure_state, "_install_secret", None)
    assert secure_state.open_state(token, "admin-cookie")
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "other")
    assert secure_state.open_state(token, "admin-cookie") is None
    monkeypatch.undo()
    # Un'altra installazione con le stesse password non produce sessioni valide.
    monkeypatch.setattr(secure_state, "_install_secret", b"x" * 32)
    assert secure_state.open_state(token, "admin-cookie") is None


def test_login_and_attempt_limit():
    async def main():
        async with running() as (client, _):
            resp = await client.post("/api/admin/login", json={"password": "test-admin"})
            assert resp.status == 200
            assert (await client.get("/api/admin/config")).status == 200
            client.session.cookie_jar.clear()
            for _ in range(sealed_urls.FAIL_LIMIT + 5):
                assert (await client.post("/api/admin/login", json={"password": "same"})).status == 401
            for i in range(sealed_urls.FAIL_LIMIT):
                last = await client.post("/api/admin/login", json={"password": f"wrong-{i}"})
            assert last.status in (401, 429)
            assert (await client.post("/api/admin/login", json={"password": "x"})).status == 429
    run(main())


class _Request:
    def __init__(self, remote, headers):
        self.remote, self.headers = remote, headers


def test_client_ip(monkeypatch):
    headers = {"X-Forwarded-For": "203.0.113.9"}
    assert config.get_client_ip(_Request("192.168.1.20", headers)) == "192.168.1.20"
    assert config.get_client_ip(_Request("127.0.0.1", headers)) == "203.0.113.9"
    monkeypatch.setattr(config, "TRUSTED_PROXIES", config._parse_trusted_proxies("192.168.1.0/24"))
    assert config.get_client_ip(_Request("192.168.1.20", headers)) == "203.0.113.9"
