"""Schemi e destinazioni ammesse con curl_cffi, IP del client, credenziali e chiavi."""

import asyncio
import os
import re
import stat
from pathlib import Path
from urllib.parse import quote

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from curl_cffi import CurlOpt
from curl_cffi.requests.exceptions import RequestException
from multidict import CIMultiDict

import config
import config_store
from extractors import provider_hooks
from services import cloudflared_tunnel, flaresolverr, sealed_urls, secure_state, wg_tunnels
from tests.test_access import API, MEDIA_ROUTES, running
from utils import net_guard
from utils.curl_guard import AsyncSession
from utils.log_redact import redact

ROOT = Path(__file__).resolve().parent.parent
# Contiene un dominio che passa da curl_cffi, ma non esiste: lo risolve solo RESOLVE.
NAME = "cdn.d2b.you.invalid"


@pytest.fixture(autouse=True)
def _clean():
    sealed_urls._failures.clear()
    yield
    net_guard._internal.clear()


def run(coro):
    return asyncio.run(coro)


def _resolve(*ports):
    return {CurlOpt.RESOLVE: [f"{NAME}:{port}:127.0.0.1" for port in ports]}


def _server(*routes):
    app = web.Application()
    for path, handler in routes:
        app.router.add_get(path, handler)
    return TestServer(app)


# --- Schemi

ROUTES = MEDIA_ROUTES + [
    "/proxy/stream?d={u}", "/proxy/manifest.m3u8?url={u}", "/proxy/hls/segment.ts?d={u}",
    "/proxy/hls/segment.mp4?d={u}", "/proxy/mpd/manifest.m3u8?d={u}",
]


@pytest.mark.parametrize("target", [
    "file:///a.ts", "FILE:///a.ts", "file:/a.ts", "ftp://example.com/a.ts", "gopher://example.com/a",
])
def test_only_http_targets(target):
    async def main():
        async with running() as (client, _):
            for route in ROUTES:
                resp = await client.get(route.format(u=quote(target, safe="")) + "&" + API)
                if route.startswith("/playlist"):
                    assert b"ERROR" in await resp.read()
                else:
                    assert resp.status == 403, (route, resp.status)
    run(main())


@pytest.mark.parametrize("url,blocked", [
    ("scorezone://iptv/1", False), ("matchora://1", False), ("htsport://x", False),
    ("example.com:8080/a", False), ("premium51", False), ("https://a.b/?u=file:///x", False),
    ("file:///a", True), (" file:///a", True), ("\x01file:///a", True), ("dict://a.b/", True),
    ("smb://a.b/c", True),
])
def test_schemes(url, blocked):
    assert net_guard.is_blocked(url) is blocked


def test_impersonation_depends_on_the_host():
    use = provider_hooks.should_use_curl_cffi
    assert use("https://a.d2b.you/x.ts", False, True)
    assert not use("https://example.com/x.ts?ref=d2b.you", False, True)
    assert use("https://torrentio.strem.fun/a.m3u8", False, True)
    assert not use("https://torrentio.strem.fun/a.mp4", False, True)


def test_browser_solver_refuses_local_targets():
    for url in ("file:///a", "http://127.0.0.1:9/"):
        with pytest.raises(flaresolverr.FlareSolverrError, match="not allowed"):
            run(flaresolverr.solve_cloudflare(url, None, allow_direct=True))


# --- curl_cffi

def test_curl_refuses_before_connecting():
    async def main():
        async with AsyncSession() as session:
            for url in ("file:///a", "http://127.0.0.1:9/", "http://192.168.1.1/", "ftp://example.com/"):
                with pytest.raises(net_guard.BlockedTargetError):
                    await session.get(url)
    run(main())


def test_curl_checks_resolved_addresses_and_redirects():
    async def main():
        hits = []

        async def private(request):
            hits.append(request.path)
            return web.Response(text="internal")

        async with _server(("/{t:.*}", private)) as internal:
            async def redirect(request):
                raise web.HTTPFound({
                    "ip": f"http://127.0.0.1:{internal.port}/ip",
                    "name": f"http://{NAME}:{internal.port}/name",
                    "file": "file:///a",
                }[request.query["to"]])

            async with _server(("/r", redirect)) as origin:
                options = _resolve(origin.port, internal.port)
                async with AsyncSession(impersonate="chrome124", curl_options=options) as session:
                    with pytest.raises(RequestException):
                        await session.get(f"http://{NAME}:{internal.port}/direct", timeout=5)
                    net_guard.register_internal("127.0.0.1", origin.port)
                    for target in ("ip", "name", "file"):
                        for stream in (False, True):
                            with pytest.raises(RequestException):
                                await session.get(f"http://{NAME}:{origin.port}/r?to={target}", timeout=5, stream=stream)
        assert hits == []
    run(main())


def test_curl_still_works():
    """Redirect ammessi, cookie, flusso di dati, richieste contemporanee e proxy."""
    async def main():
        async def start(request):
            response = web.HTTPFound("/end")
            response.set_cookie("sid", "42")
            raise response

        async def end(request):
            return web.Response(text=f"cookie={request.cookies.get('sid')}")

        async def data(request):
            return web.Response(body=b"\x47" * 300_000)

        async with _server(("/start", start), ("/end", end), ("/data", data)) as origin:
            net_guard.register_internal("127.0.0.1", origin.port)
            base = f"http://{NAME}:{origin.port}"
            async with AsyncSession(impersonate="chrome124", curl_options=_resolve(origin.port)) as session:
                resp = await session.get(f"{base}/start", timeout=5)
                assert (resp.status_code, resp.text, resp.url) == (200, "cookie=42", f"{base}/end")
                resp = await session.get(f"{base}/data", timeout=5, stream=True)
                assert len(b"".join([chunk async for chunk in resp.aiter_content()])) == 300_000
                await resp.aclose()
                many = await asyncio.gather(*(session.get(f"{base}/data", timeout=5) for _ in range(20)))
                assert all(len(r.content) == 300_000 for r in many)

        async def proxied(request):
            return web.Response(text=f"via proxy {request.host}")

        async with _server(("/{t:.*}", proxied)) as proxy:
            url = f"http://127.0.0.1:{proxy.port}"
            async with AsyncSession() as session:
                resp = await session.get("http://public.invalid/x", proxies={"http": url, "https": url}, timeout=5)
                assert resp.text == "via proxy public.invalid"
            async with AsyncSession(proxy=url, curl_options=_resolve(proxy.port)) as session:
                assert (await session.get("http://public.invalid/x", timeout=5)).status_code == 200
                # Un dizionario vuoto toglie il proxy: torna il controllo sulle connessioni dirette.
                with pytest.raises(RequestException):
                    await session.get(f"http://{NAME}:{proxy.port}/x", proxies={}, timeout=5)
    run(main())


def test_allowed_host_by_name(monkeypatch):
    async def main():
        async def ok(request):
            return web.Response(text="ok")

        async with _server(("/", ok)) as origin:
            async with AsyncSession(curl_options=_resolve(origin.port)) as session:
                url = f"http://{NAME}:{origin.port}/"
                with pytest.raises(RequestException):
                    await session.get(url, timeout=5)
                monkeypatch.setattr(net_guard, "_ALLOWED_HOSTS", {NAME})
                assert (await session.get(url, timeout=5)).text == "ok"
    run(main())


def test_stream_route_through_curl(monkeypatch):
    async def main():
        hits = []

        async def private(request):
            hits.append(request.path)
            return web.Response(text="internal", content_type="video/mp2t")

        async with running([("GET", "/{t:.*}", private)]) as (client, origin):
            original = config.get_curl_ipv4_options

            def options(proxy_url=None):
                return {"curl_options": {**original(proxy_url)["curl_options"], **_resolve(origin.port)}}

            monkeypatch.setattr(config, "get_curl_ipv4_options", options)
            path = f"/proxy/stream?d={quote(f'http://{NAME}:{origin.port}/a.ts', safe='')}&{API}"
            resp = await client.get(path)
            assert resp.status >= 400 and b"internal" not in await resp.read()
            assert hits == []
            net_guard.register_internal("127.0.0.1", origin.port)
            resp = await client.get(path)
            assert resp.status == 200 and await resp.read() == b"internal"
    run(main())


def test_no_unchecked_connections():
    """Anche il codice che arriverà dall'originale deve passare dalle versioni controllate."""
    raw_curl = re.compile(r"(?:from|import) curl_cffi[\w.]*(?: import .*\b(?:AsyncSession|Session|requests)\b)")
    raw_connector = re.compile(r"(?<![A-Za-z.])TCPConnector\(")
    problems = []
    for folder in ("extractors", "routes", "services"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if raw_curl.search(line) or raw_connector.search(line):
                    problems.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    # Indirizzi fissi nel codice, non scelti da chi chiama.
    allowed = ("services/proxy_core.py", "services/proxy_pages.py")
    assert [item for item in problems if not item.startswith(allowed)] == []
    assert len(problems) == 2, problems


# --- IP del client

class _Request:
    def __init__(self, remote, *headers):
        self.remote, self.headers = remote, CIMultiDict(headers)


@pytest.mark.parametrize("remote,headers,expected", [
    ("192.168.1.5", [("X-Forwarded-For", "198.51.100.1, 203.0.113.9")], "203.0.113.9"),
    ("192.168.1.5", [("X-Forwarded-For", "198.51.100.1"), ("X-Forwarded-For", "203.0.113.9")], "203.0.113.9"),
    ("192.168.1.5", [("X-Forwarded-For", "203.0.113.9, 192.168.1.5")], "203.0.113.9"),
    ("192.168.1.5", [("X-Forwarded-For", "203.0.113.9:5123")], "203.0.113.9"),
    ("192.168.1.5", [("X-Forwarded-For", "[2001:db8::1]:443")], "2001:db8::1"),
    ("192.168.1.5", [("X-Forwarded-For", "spazzatura")], "192.168.1.5"),
    ("192.168.1.5", [("CF-Connecting-IP", "198.51.100.1"), ("X-Forwarded-For", "203.0.113.9")], "203.0.113.9"),
    ("192.168.1.5", [("True-Client-IP", "198.51.100.1")], "192.168.1.5"),
    ("127.0.0.1", [("CF-Connecting-IP", "198.51.100.1")], "127.0.0.1"),
    ("192.168.1.5", [("X-Real-IP", "203.0.113.9")], "203.0.113.9"),
    ("192.168.1.9", [("X-Forwarded-For", "203.0.113.9")], "192.168.1.9"),
])
def test_client_ip_cannot_be_chosen(monkeypatch, remote, headers, expected):
    monkeypatch.setattr(config, "TRUSTED_PROXIES", config._parse_trusted_proxies("192.168.1.5"))
    assert config.get_client_ip(_Request(remote, *headers)) == expected


def test_client_ip_through_integrated_tunnel(monkeypatch):
    monkeypatch.setattr(cloudflared_tunnel, "_is_running", lambda: True)
    headers = [("CF-Connecting-IP", "203.0.113.9"), ("X-Forwarded-For", "198.51.100.1")]
    assert config.get_client_ip(_Request("127.0.0.1", *headers)) == "203.0.113.9"
    monkeypatch.setattr(config, "TRUSTED_PROXIES", config._parse_trusted_proxies("192.168.1.5"))
    assert config.get_client_ip(_Request("192.168.1.5", *headers)) == "198.51.100.1"


@pytest.mark.parametrize("header", ["CF-Connecting-IP", "True-Client-IP", "X-Forwarded-For"])
def test_attempt_limit_behind_a_proxy(header):
    async def main():
        async with running() as (client, _):
            statuses = []
            for i in range(35):
                value = f"198.51.100.{i}"
                headers = {"X-Forwarded-For": "203.0.113.9"}
                headers[header] = f"{value}, 203.0.113.9" if header == "X-Forwarded-For" else value
                resp = await client.post("/api/admin/login", json={"password": f"wrong{i}"}, headers=headers)
                statuses.append(resp.status)
            assert statuses[0] == 401 and statuses[-1] == 429
    run(main())


# --- Credenziali e chiavi

@pytest.mark.parametrize("text,secret", [
    ('{"api_password": "s3cret", "x": 1}', "s3cret"),
    ("{'Cookie': 'sid=s3cret; b=2', 'Accept': '*/*'}", "s3cret"),
    ("{'X-Api-Key': 's3cret'}", "s3cret"), ("Cookie: a=1; sid=s3cret", "s3cret"),
    ("Authorization: Bearer s3cret", "s3cret"), ("https://a.b/x?clearkey=aa:s3cret&b=1", "s3cret"),
    ("https://a.b/x?md5=s3cret", "s3cret"), ("https://a.b/x?jwt=s3cret", "s3cret"),
    ("/x?h_x-api-key=s3cret", "s3cret"), ("/key?key=s3cret&x=1", "s3cret"),
    ("/extractor/video?d=aHR0cHM6Ly9hLmIvP3Rva2VuPXMzY3JldA==&x=1", "aHR0cHM6Ly9hLmI"),
])
def test_redact_more_forms(text, secret):
    assert secret not in redact(text)


@pytest.mark.parametrize("text", [
    "monkey=1 keyword: x hotkey=2", "https://a.b/x?expires=1", "status: 200, keys: 3",
    "{'Accept': '*/*', 'Referer': 'https://a.b/'}",
])
def test_redact_keeps_the_rest(text):
    assert redact(text) == text


def test_headers_are_not_logged():
    for name in ("services/proxy_streaming.py", "extractors/dlstreams.py"):
        source = (ROOT / name).read_text(encoding="utf-8")
        live = [line for line in source.splitlines() if not line.lstrip().startswith("#")]
        assert not [line for line in live if re.search(r"logger\.\w+\(.*\b(?:curl_)?headers\b\s*[})]", line)], name


def test_imported_tunnel_bind_is_local():
    before = config_store.get_all()
    try:
        for value in ("0.0.0.0:1099", "192.168.1.5:1082", "127.0.0.1:1082\nBindAddress = 0.0.0.0:1", "127.0.0.1:99999"):
            config_store.replace_all({"wg_custom_bind": value, "nordvpn_bind": value})
            assert wg_tunnels.get_bind("custom") == "127.0.0.1:1082"
            assert wg_tunnels.get_bind("nordvpn") == "127.0.0.1:1081"
        config_store.replace_all({"wg_custom_bind": "127.0.0.1:2000"})
        assert wg_tunnels.get_bind("custom") == "127.0.0.1:2000"
    finally:
        config_store.replace_all(before)


@pytest.mark.parametrize("content", ["", "abcd", "non esadecimale", "00" * 8])
def test_damaged_secret_is_replaced(tmp_path, monkeypatch, content):
    monkeypatch.setattr(config_store, "CONFIG_DIR", str(tmp_path))
    path = tmp_path / "secret.key"
    path.write_text(content)
    first = secure_state._load_install_secret()
    assert len(first) == 32 and secure_state._load_install_secret() == first
    assert os.listdir(tmp_path) == ["secret.key"]
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_valid_secret_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(config_store, "CONFIG_DIR", str(tmp_path))
    (tmp_path / "secret.key").write_text("ab" * 32 + "\n")
    assert secure_state._load_install_secret() == b"\xab" * 32


@pytest.mark.parametrize("api,admin,expected", [
    ("long-random-api", "long-random-admin", None), ("", "x" * 12, "not set"),
    ("long-random-api", "", "ADMIN_PASSWORD is not set"), ("same-value-1", "same-value-1", "the same"),
    ("change_me", "long-random-admin", "example"), ("long-random-api", "short", "too short"),
])
def test_password_notice_cases(monkeypatch, api, admin, expected):
    monkeypatch.setattr(config, "API_PASSWORD", api)
    monkeypatch.setattr(config, "ADMIN_PASSWORD", admin)
    notice = config.password_notice()
    assert notice is None if expected is None else expected in notice
