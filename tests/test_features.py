"""Estrattori e servizi attivi."""

import asyncio
import re
from pathlib import Path
from urllib.parse import quote

import pytest

import config_store
from extractors import registry_resolver
from services import features, flaresolverr, tor_proxy, turnstile_cdp, wg_tunnels
from tests.test_access import API, running

ROOT = Path(__file__).resolve().parent.parent
REMOVED = {"ppv", "ntv", "vidfast", "embedst", "timstreams"}
ADMIN = {"x-admin-password": "test-admin"}
DEFAULT = {"ads", "cinejoy", "mixdrop", "movy", "partite", "raiplay", "streamhg",
           "streamtape", "uqload", "vidxgo", "vixsrc"}


@pytest.fixture(autouse=True)
def _restore():
    before = config_store.get_all()
    yield
    config_store.replace_all(before)


def run(coro):
    return asyncio.run(coro)


def test_defaults():
    assert set(features.enabled_extractors()) == DEFAULT
    known = set(features.all_extractors())
    assert DEFAULT < known and {"voe", "vavoo", "sportsonline"} <= known
    assert not REMOVED & known
    # Un estrattore nuovo dell'originale non è nell'elenco, quindi resta spento.
    assert not features.is_extractor_enabled("nuovo")


def test_every_entry_has_a_switch():
    known = set(features.all_extractors())
    for entry in registry_resolver._ENTRIES:
        assert entry.cls is None or features.extractor_name(entry.cls) in known, entry.name


@pytest.mark.parametrize("query,allowed", [
    ("host=voe&d=https://voe.sx/e/1", False), ("d=https://voe.sx/e/1", False),
    ("host=vavoo&d=https://vavoo.to/x", False), ("host=vixcloud&d=https://vixcloud.co/embed/1", True),
    ("host=vixsrc&d=https://vixsrc.to/movie/1", True), ("d=https://uqload.cx/a.html", True),
])
def test_disabled_extractors_are_not_used(monkeypatch, query, allowed):
    async def fake(self, url, **kwargs):
        raise registry_resolver.ExtractorError("reached")

    for entry in registry_resolver._ENTRIES:
        if entry.cls is not None:
            monkeypatch.setattr(entry.cls, "extract", fake)

    async def main():
        async with running() as (client, _):
            for _ in range(3):  # nessuna pausa forzata dopo un rifiuto
                resp = await client.get(f"/extractor/video?{query}&{API}")
                text = await resp.text()
                if allowed:
                    assert "turned off" not in text
                    break
                assert resp.status == 403 and "turned off" in text
            url = quote(query.split("d=", 1)[1], safe="")
            host = "&host=voe" if "host=voe" in query else ""
            if "voe.sx" in query:
                resp = await client.get(f"/proxy/hls/manifest.m3u8?d={url}{host}&{API}")
                assert resp.status == 403 and "turned off" in await resp.text()
    run(main())


def test_switch_from_the_panel():
    async def main():
        async with running() as (client, _):
            async def save(**values):
                resp = await client.post("/api/admin/config", json=values, headers=ADMIN)
                assert resp.status == 200

            async def state():
                return await (await client.get("/api/admin/config", headers=ADMIN)).json()

            assert set((await state())["available_extractors"]) == DEFAULT
            await save(enabled_extractors=["VOE", "vixsrc", "inventato"])
            current = await state()
            assert current["available_extractors"] == ["vixsrc", "voe"]
            assert set(current["default_extractors"]) == DEFAULT
            hosts = (await (await client.get(f"/extractor?{API}")).json())["available_hosts"]
            assert "voe" in hosts and "movy" not in hosts
            await save(enabled_extractors="voe")  # forma sbagliata: ignorata
            assert (await state())["available_extractors"] == ["vixsrc", "voe"]
            await save(enabled_extractors=[])
            assert (await state())["available_extractors"] == []
            assert (await client.post("/api/admin/config", json={"enabled_extractors": ["voe"]})).status == 401
    run(main())


@pytest.mark.parametrize("host,url,expected", [
    ("vidfast", "https://vidfast.vc/movie/603", "movy"), (None, "https://www.vidfast.vc/tv/1396/1/1", "movy"),
    ("ppv", "https://ppv.st/live/x", None), (None, "https://ppv.st/live/x", None),
    ("ntv", "https://ntv.cx/watch/a/b", None), (None, "https://ntvs.cx/watch/a/b", None),
    ("embedst", "https://embed.st/embed/a/b/1", None), (None, "https://streamed.pk/watch/a", None),
    ("timstreams", "https://tim-streams.com/channel/a", None), (None, "https://ehgembxe.cfd/a", None),
    # Nome sconosciuto: resta il generico, come per CinemaCity in StreamViX.
    ("city", "https://cdn.example.com/x", "generichls"), (None, "https://example.com/ppv.st/x", "generichls"),
])
def test_links_of_removed_extractors(host, url, expected):
    async def main():
        async with running() as (client, _):
            proxy = client.app["proxy"]
            if expected is None:
                with pytest.raises(features.ExtractorDisabledError, match="removed from this fork"):
                    await proxy.get_extractor(url, {}, host=host)
                query = f"d={quote(url, safe='')}" + (f"&host={host}" if host else "")
                resp = await client.get(f"/extractor/video?{query}&{API}")
                assert resp.status == 403 and "removed" in await resp.text()
            else:
                extractor = await proxy.get_extractor(url, {}, host=host)
                assert features.extractor_name(type(extractor)) == expected
    run(main())


def test_dual_accepts_vidfast(monkeypatch):
    from extractors.movy import MovyExtractor

    async def extract(self, url, **kwargs):
        return {"destination_url": "https://cdn.example.com/a.m3u8", "request_headers": {}, "seen": url}

    monkeypatch.setattr(MovyExtractor, "extract", extract)

    async def public(*args, **kwargs):
        return True

    monkeypatch.setattr("services.proxy_dual.resolves_publicly", public)

    async def main():
        async with running() as (client, _):
            result = await client.app["proxy"]._resolve_dual_spec({"extractor": "vidfast", "d": "https://vidfast.vc/movie/603"})
            assert "cdn.example.com" in str(result)
    run(main())


def test_direct_links_always_work():
    async def main():
        from aiohttp import web
        from utils import net_guard

        async def playlist(request):
            return web.Response(text="#EXTM3U\n#EXTINF:1,\na.ts\n#EXT-X-ENDLIST\n",
                                content_type="application/vnd.apple.mpegurl")

        config_store.set("enabled_extractors", [])
        async with running([("GET", "/a.m3u8", playlist)]) as (client, origin):
            net_guard.register_internal("127.0.0.1", origin.port)
            try:
                url = quote(f"http://127.0.0.1:{origin.port}/a.m3u8", safe="")
                resp = await client.get(f"/proxy/hls/manifest.m3u8?d={url}&{API}")
                assert resp.status == 200 and "#EXTM3U" in await resp.text()
            finally:
                net_guard.unregister_internal("127.0.0.1", origin.port)
    run(main())


def test_dual_reports_a_disabled_extractor():
    from services.proxy_dual import DualLinksError

    async def main():
        config_store.set("enabled_extractors", ["vixsrc"])
        async with running() as (client, _):
            proxy = client.app["proxy"]
            with pytest.raises(DualLinksError, match="turned off") as caught:
                await proxy._resolve_dual_spec({"extractor": "movy", "d": "https://www.movy.sx/movie/1"})
            assert caught.value.status == 403
    run(main())


# --- Servizi

def test_services_in_use_stay_available():
    assert features.enabled_services() == []
    config_store.update({"tor_enabled": True, "wg_custom_enabled": True})
    assert set(features.enabled_services()) == {"wireguard", "torproxy"}
    assert tor_proxy.is_enabled()
    config_store.set("enabled_services", [])
    assert features.enabled_services() == []
    assert not tor_proxy.is_enabled()
    config_store.update({"nordvpn_enabled": True, "wg_custom_enabled": True})
    assert not wg_tunnels.is_enabled("nordvpn") and not wg_tunnels.is_enabled("custom")


def test_browser_is_off_until_turned_on(monkeypatch):
    calls = []

    async def solve(*args):
        calls.append("flaresolverr")

    monkeypatch.setattr(flaresolverr._MANAGER, "solve", solve)
    monkeypatch.setattr(turnstile_cdp, "find_chrome", lambda: calls.append("chrome"))
    with pytest.raises(flaresolverr.FlareSolverrError, match="turned off"):
        run(flaresolverr.solve_cloudflare("https://vixsrc.to/movie/1", None, allow_direct=True))
    assert run(turnstile_cdp.launch_browser()) is None
    assert calls == []
    config_store.set("enabled_services", ["browser"])
    run(flaresolverr.solve_cloudflare("https://vixsrc.to/movie/1", None, allow_direct=True))
    run(turnstile_cdp.launch_browser())
    assert calls == ["flaresolverr", "chrome"]


def test_turning_a_service_off_stops_it(monkeypatch):
    stopped = []

    async def stop(*args):
        stopped.append(args)

    monkeypatch.setattr(tor_proxy, "stop", stop)
    monkeypatch.setattr(wg_tunnels, "stop", stop)

    async def main():
        config_store.update({"tor_enabled": True, "nordvpn_enabled": True})
        async with running() as (client, _):
            resp = await client.post("/api/admin/config", json={"enabled_services": ["wireguard", "x"]}, headers=ADMIN)
            assert resp.status == 200
            assert config_store.get("enabled_services") == ["wireguard"]
            assert not config_store.get("tor_enabled") and not config_store.get("nordvpn_enabled")
            assert len(stopped) == 2
            for path in ("/admin/torproxy", "/admin/nordvpn"):
                resp = await client.get(path, headers=ADMIN, allow_redirects=False)
                assert resp.status == 302 and resp.headers["Location"] == "/admin", path
            for path in ("/api/admin/tor/status", "/api/admin/wg/nordvpn/servers"):
                assert (await client.get(path, headers=ADMIN)).status == 404, path
            assert (await client.post("/api/admin/tor/start", headers=ADMIN)).status == 404
            assert (await client.get("/admin/wireguard", headers=ADMIN)).status == 200
    run(main())


def test_pages_show_only_what_is_on():
    async def main():
        async with running() as (client, _):
            async def page(path):
                resp = await client.get(f"{path}?{API}", headers=ADMIN)
                assert resp.status == 200, path
                return await resp.text()

            html = await page("/url-generator")
            select = html[html.index('id="extractorHostSelect"'):]
            values = set(re.findall(r'<option value="([a-z0-9]+)"', select[:select.index("</select>")]))
            assert values == DEFAULT | {"vixcloud"}
            for option in ("nordvpn", "torproxy", "cwg"):
                assert f'value="{option}"' not in html
            assert 'value="/proxy/stream"' in html
            assert '"/admin/torproxy"' in html and '"/recordings"' in html
            config_store.update({"enabled_extractors": ["voe"], "enabled_services": ["torproxy"], "dvr_enabled": True})
            html = await page("/url-generator")
            assert 'value="voe"' in html and 'value="vixsrc"' not in html and 'value="vixcloud"' not in html
            assert 'value="torproxy"' in html and 'value="nordvpn"' not in html and 'value="cwg"' not in html
            assert '"/recordings"' not in html
            assert 'value="voe"' in await page("/recordings")
            assert 'value="nordvpn"' not in await page("/builder")
            assert 'id="features-card"' in await page("/admin")
    run(main())


def test_removed_parts_are_gone():
    """Un cherry-pick dall'originale non deve riportare ciò che è stato tolto."""
    gone = [f"extractors/{name}.py" for name in REMOVED] + [
        "easyproxy.apk", "easyproxy.spec", "Dockerfile-hf", "termux_setup.sh",
        "scripts/build_windows_dist.py", "scripts/ppv", "services/ppv_bridge.py",
        "services/cloudflared_tunnel.py", "routes/cloudflared.py",
    ]
    assert [path for path in gone if (ROOT / path).exists()] == []
    assert [path.name for path in (ROOT / "scripts").glob("*.mjs")] == ["cinejoy_runner.mjs"]
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert not re.search(r"happy-dom|cloudflared|\bnpm\b", dockerfile)


def test_no_self_update():
    from services import updater

    assert not hasattr(updater, "apply_self_update")

    async def main():
        async with running() as (client, _):
            assert (await client.post("/api/admin/update/apply", headers=ADMIN)).status in (404, 405)
            for path in ("/", "/info", "/admin"):
                resp = await client.get(f"{path}?{API}", headers=ADMIN)
                text = await resp.text()
                assert resp.status == 200 and "{{" not in text and "checkOrApplyUpdate" not in text, path
    run(main())
