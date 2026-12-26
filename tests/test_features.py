"""Estrattori e servizi attivi."""

import asyncio
import re
from pathlib import Path
from urllib.parse import quote

import pytest

import config_store
from extractors import registry_resolver
from services import cloudflared_tunnel, features, tor_proxy, wg_tunnels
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
    assert features.enabled_services() == ["nordvpn", "wireguard"]
    config_store.update({"tor_enabled": True, "cloudflared_auto_start": True})
    assert set(features.enabled_services()) == {"nordvpn", "wireguard", "torproxy", "cloudflared"}
    assert tor_proxy.is_enabled()
    config_store.set("enabled_services", [])
    assert features.enabled_services() == []
    assert not tor_proxy.is_enabled()
    config_store.update({"nordvpn_enabled": True, "wg_custom_enabled": True})
    assert not wg_tunnels.is_enabled("nordvpn") and not wg_tunnels.is_enabled("custom")


def test_cloudflared_does_not_start_when_off(monkeypatch):
    started = []

    async def start():
        started.append(1)

    monkeypatch.setattr(cloudflared_tunnel, "start", start)
    config_store.update({"cloudflared_auto_start": True, "enabled_services": []})
    run(cloudflared_tunnel.ensure_running())
    assert started == []
    config_store.set("enabled_services", ["cloudflared"])
    run(cloudflared_tunnel.ensure_running())
    assert started == [1]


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
            for path in ("/api/admin/tor/status", "/api/admin/wg/nordvpn/servers", "/api/admin/tunnel/status"):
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
            assert 'value="nordvpn"' in html and 'value="torproxy"' not in html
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
    ]
    assert [path for path in gone if (ROOT / path).exists()] == []
    assert [path.name for path in (ROOT / "scripts").glob("*.mjs")] == ["cinejoy_runner.mjs"]
    assert "happy-dom" not in (ROOT / "Dockerfile").read_text(encoding="utf-8")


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
