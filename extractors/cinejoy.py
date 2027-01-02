"""Cinejoy page -> unlocked HLS extractor.

Cinejoy gates its stream resolution behind a client-side WebAssembly module
(crush.wasm) and AES-GCM encryption. The extractor resolves streams via the
headless runner in ``scripts/cinejoy_runner.mjs``. ``?server=`` in the page pins one
server; ``source_page`` is the page with the server that answered, as for Movy.
"""

import json
import logging

from aiohttp import ClientConnectionError
import os
import re
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse

from extractors.base import BaseExtractor, ExtractorError
from extractors.node_runner import run_node_runner
from services.socks_bridge import get_http_bridge_for_proxy

logger = logging.getLogger(__name__)

_RUNNER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts",
    "cinejoy_runner.mjs",
)

_CINEJOY_HOST_PATTERN = re.compile(r"^(?:www\.)?cinejoy\.[a-z]{2,}$")
_MAX_SUBTITLES = 80
_SERVER_PATTERN = re.compile(r"[\w .-]{1,40}")
# The runner executes code of the site, in WebAssembly: our passwords stay out of it.
_RUNNER_ENV = ("PATH", "HOME", "LANG", "TZ", "NODE_PATH", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SYSTEMROOT")


def _pinned_server(url: str) -> str:
    server = (parse_qs(urlparse(url).query).get("server") or [""])[0].strip()
    if server and not _SERVER_PATTERN.fullmatch(server):
        raise ExtractorError("Cinejoy: unknown server")
    return server


def _page_of(url: str, server: str) -> str:
    page = urlparse(url)
    query = [(name, value) for name, value in parse_qsl(page.query) if name != "server"]
    return page._replace(query=urlencode([*query, ("server", server)])).geturl()


def _sanitize_subtitles(value: Any) -> list[dict]:
    """Keep the runner's video-source subtitle files, in the same shape."""
    if not isinstance(value, list):
        return []
    entries: list[dict] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        entries.append({
            "display": str(item.get("display") or "")[:80],
            "language": str(item.get("language") or "")[:16],
            "url": url,
        })
        if len(entries) >= _MAX_SUBTITLES:
            break
    return entries


class CinejoyExtractor(BaseExtractor):
    """Resolve ``cinejoy.to`` movie/TV pages to a playable HLS URL."""

    curl_only = True
    REQUEST_TIMEOUT_TOTAL = 60

    def __init__(self, request_headers: dict | None = None, proxies: list | None = None, bypass_warp: bool = False):
        super().__init__(request_headers or {}, proxies=proxies, extractor_name="cinejoy", bypass_warp=bypass_warp)
        self.mediaflow_endpoint = "hls_manifest_proxy"
        self._init_bypass_warp = bool(bypass_warp)
        self.bypass_warp_active = bool(bypass_warp)
        self._last_computed_bypass_warp = self.bypass_warp_active
        self.last_used_proxy = None

    @classmethod
    def _validate_and_normalize(cls, url: str, **kwargs) -> str:
        trimmed = (url or "").strip()
        if not trimmed:
            raise ExtractorError("Cinejoy: URL cannot be empty")

        if trimmed.startswith("{"):
            return trimmed

        if re.fullmatch(r"\d+", trimmed):
            # Pure ID, assume movie unless season/episode given in kwargs
            s = kwargs.get("season") or kwargs.get("s")
            e = kwargs.get("episode") or kwargs.get("e")
            if s and e:
                return json.dumps({"type": "tv", "tmdbId": int(trimmed), "season": int(s), "episode": int(e)})
            return json.dumps({"type": "movie", "tmdbId": int(trimmed)})

        parsed = urlparse(trimmed if "://" in trimmed else f"https://{trimmed}")
        host = (parsed.hostname or "").lower()
        if host and not _CINEJOY_HOST_PATTERN.fullmatch(host):
            raise ExtractorError(f"Cinejoy: expected cinejoy.* URL, got {host}")

        # If season/episode passed as kwargs, merge with URL query
        qs = parse_qs(parsed.query)
        s = kwargs.get("season") or kwargs.get("s") or (qs.get("season", [None])[0]) or (qs.get("s", [None])[0])
        e = kwargs.get("episode") or kwargs.get("e") or (qs.get("episode", [None])[0]) or (qs.get("e", [None])[0])

        path = parsed.path.rstrip("/")
        if s and e and not re.search(r"/\d+/\d+/?$", path):
            # Append season and episode if needed
            id_match = re.search(r"/(\d+)(?:-[^/]+)?/?$", path)
            if id_match:
                tmdb_id = int(id_match.group(1))
                return json.dumps({"type": "tv", "tmdbId": tmdb_id, "season": int(s), "episode": int(e)})

        return trimmed

    async def extract(self, url: str, **kwargs) -> dict[str, Any]:
        normalized = self._validate_and_normalize(url, **kwargs)
        pinned = _pinned_server(url)

        self._apply_routing_kwargs(url, kwargs)
        try:
            proxy = await self._resolve_proxy(url)
        except ClientConnectionError as exc:
            raise ExtractorError(
                "Cinejoy: direct fallback disabled; no proxy route available") from exc
        self.last_used_proxy = proxy
        runner_proxy = await get_http_bridge_for_proxy(proxy)
        if proxy and not runner_proxy:
            raise ExtractorError(
                f"Cinejoy: failed to create HTTP bridge for proxy ({proxy})")
        logger.info(
            "Cinejoy routing: proxy=%s warp_off=%s direct=%s",
            proxy or "DIRECT",
            self.bypass_warp_active,
            proxy is None,
        )

        env = {name: os.environ[name] for name in _RUNNER_ENV if name in os.environ}
        if runner_proxy:
            env["CINEJOY_PROXY"] = str(runner_proxy)
        if kwargs.get("background_refresh") or kwargs.get("force_refresh"):
            env["CINEJOY_DEBUG"] = "1"

        payload = await run_node_runner(_RUNNER, [normalized, pinned], env,
                                      timeout=45, label="Cinejoy")

        stream_url = str(payload.get("url") or "").strip()
        if not stream_url.startswith(("http://", "https://")):
            raise ExtractorError("Cinejoy: resolver returned no playable URL")

        headers = payload.get("headers") if isinstance(payload.get("headers"), dict) else {}
        headers.setdefault("Referer", "https://cinejoy.to/")
        headers.setdefault("Origin", "https://cinejoy.to")

        logger.info("Cinejoy: extracted stream %s", stream_url[:100])
        result = self._result(stream_url, headers)
        result["subtitles"] = _sanitize_subtitles(payload.get("subtitles"))
        server = str(payload.get("server") or "")
        if _SERVER_PATTERN.fullmatch(server) and _CINEJOY_HOST_PATTERN.fullmatch(urlparse(url).hostname or ""):
            result["source_page"] = _page_of(url, server)
        return result

