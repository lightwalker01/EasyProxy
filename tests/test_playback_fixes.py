"""Correzioni di riproduzione prese dall'originale: VixSrc, Cinejoy, flussi senza fine."""
import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

import config
from extractors import vixsrc
from extractors.base import ExtractorError
from services.proxy_streaming import HLSProxyStreamingMixin, _ClientDisconnected
from utils import net_guard

ROOT = Path(__file__).resolve().parent.parent
PLAYER = """<html><body><script>window.masterPlaylist = { params: { 'token': 'tok', 'expires': '99', },
 url: 'https://vixsrc.to/playlist/7?b=1' }
window.canPlayFHD = true</script></body></html>"""
REJECTED = "<html><body>Per ricevere accesso agli embed contattare @vixsrc_bot</body></html>"
BLOCKED = "<html><title>Attention Required! | Cloudflare</title>Sorry, you have been blocked. Ray ID</html>"


def _is_curl(request):
    return "sec-ch-ua" in request.headers


async def _extract(monkeypatch, answer):
    """Estrae da un finto VixSrc; `answer(request)` decide la risposta della pagina del player."""
    seen = []

    async def api(request):
        return web.json_response({"src": "/embed/7?token=a"})

    async def embed(request):
        seen.append("curl_cffi" if _is_curl(request) else "aiohttp")
        status, text = answer(request)
        return web.Response(status=status, text=text, content_type="text/html")

    async def nothing(self):
        return None

    async def browser(*args, **kwargs):
        seen.append("browser")
        raise RuntimeError("browser")

    app = web.Application()
    app.router.add_get("/api/tv/1/2/3", api)
    app.router.add_get("/embed/7", embed)
    monkeypatch.setattr(net_guard, "_ALLOW_ALL", True)
    monkeypatch.setattr(config, "_get_dynamic_warp_enabled", lambda: False)
    monkeypatch.setattr(vixsrc.VixSrcExtractor, "_refresh_vixsrc_domain", nothing)
    monkeypatch.setattr(vixsrc, "solve_cloudflare", browser)
    async with TestServer(app) as server:
        extractor = vixsrc.VixSrcExtractor({})
        try:
            return seen, await extractor.extract(str(server.make_url("/tv/1/2/3")))
        except ExtractorError as exc:
            return seen, exc
        finally:
            await extractor.close()


def test_vixsrc_uses_aiohttp_first(monkeypatch):
    seen, result = asyncio.run(_extract(
        monkeypatch, lambda request: (403, REJECTED) if _is_curl(request) else (200, PLAYER)))
    assert not isinstance(result, Exception), result
    assert result["destination_url"].startswith("https://vixsrc.to/playlist/7?b=1&token=tok&expires=99&h=1")
    assert seen == ["aiohttp"]


@pytest.mark.parametrize("page, message", [(REJECTED, "client rejected"), (BLOCKED, "blocks this IP")])
def test_vixsrc_refusals_do_not_start_the_browser(monkeypatch, page, message):
    seen, result = asyncio.run(_extract(monkeypatch, lambda request: (403, page)))
    assert isinstance(result, ExtractorError) and message in str(result)
    assert "browser" not in seen


def test_cinejoy_output_is_not_truncated(tmp_path):
    source = (ROOT / "scripts/cinejoy_runner.mjs").read_text(encoding="utf-8")
    script = tmp_path / "tail.mjs"
    script.write_text(
        "const debug = false; let proxyDispatcher = null; const describeError = String;\n"
        "async function resolve() { return { subtitles: 'x'.repeat(2_000_000) }; }\n"
        + source[source.index("let outPayload"):], encoding="utf-8")
    done = subprocess.run(["bash", "-c", 'node "$1" | (sleep 1; cat)', "_", str(script)],
                          capture_output=True, timeout=30)
    assert len(json.loads(done.stdout)["subtitles"]) == 2_000_000


def test_body_is_dropped_when_the_client_leaves():
    async def chunks():
        for _ in range(3):
            yield b"abc"

    response = SimpleNamespace(content=SimpleNamespace(iter_any=chunks))
    here = SimpleNamespace(transport=SimpleNamespace(is_closing=lambda: False))
    gone = SimpleNamespace(transport=None)
    assert asyncio.run(HLSProxyStreamingMixin._read_body(here, response)) == b"abcabcabc"
    with pytest.raises(_ClientDisconnected):
        asyncio.run(HLSProxyStreamingMixin._read_body(gone, response))
