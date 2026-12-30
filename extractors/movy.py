"""Movy (movy.sx) page -> unlocked HLS extractor.

The site resolves streams through ``api.wecollege.net``: a short-lived seed is
issued per TMDB id, then the sources payload comes back encrypted (base64url,
custom PRNG stream cipher bound to seed + media id). The decrypted payload
carries a ready master playlist, so no Node runner is needed.

``miami`` has most titles and is asked first. When it does not offer at least
1080p the other servers of the site are searched together, and the best quality
wins. Their files can have a different timing, so the result names the page with
the server that answered (``source_page``).

``vidfast.vc`` serves the same catalog, so ``vidfast.py`` reuses
:func:`resolve_movy_stream` and keeps its runner as fallback.
"""

import asyncio
import base64
import json
import logging
import re
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlparse

from extractors.base import BaseExtractor, ExtractorError

logger = logging.getLogger(__name__)

_API = "https://api.wecollege.net"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
)
_API_HEADERS = {
    "user-agent": BROWSER_UA,
    "accept": "application/json, text/plain, */*",
    "accept-language": "it-IT,it;q=0.9,en;q=0.8",
    "origin": "https://www.movy.sx",
    "referer": "https://www.movy.sx/",
    "sec-fetch-site": "cross-site",
    "sec-fetch-mode": "cors",
    "sec-fetch-dest": "empty",
}
_STREAM_HEADERS = {
    "User-Agent": BROWSER_UA,
    "Referer": "https://www.movy.sx/",
    "Origin": "https://www.movy.sx",
}
_HOSTS = {"movy.sx", "www.movy.sx", "vidfast.vc", "www.vidfast.vc"}
_PATH_RE = re.compile(r"/(?:watch/)?(movie|tv)/(\d+)(?:/(\d+)/(\d+))?", re.IGNORECASE)
_MAX_SUBTITLES = 80
_MISSING = "Movy: title not available on any server"
# Most useful first: it decides between servers with the same quality.
_SERVERS = (
    "miami", "boise", "atlanta", "orlando", "phoenix", "seattle", "denver", "portland",
    "dallas", "tampa", "paris", "cancun", "berlin", "austin", "delhi", "munich",
)
_ENOUGH = 1080  # the main server alone is fine from here up
_MINIMUM = 720  # below this another server is not worth it
_SEARCH_SECONDS = 6  # for all the other servers together
_CLASSES = ((3800, 2000, 2160), (1900, 1000, 1080), (1200, 700, 720), (800, 460, 480))
_WIDTHS = {2160: 3840, 1440: 2560, 1080: 1920, 720: 1280, 480: 854, 360: 640}

# --- stream cipher -----------------------------------------------------------
_T = (0x428A2F98, 0x71374491, 0xB5C0FBCF, 0xE9B5DBA5, 0x3956C25B, 0x59F111F1,
      0x923F82A4, 0xAB1C5ED5, 0xD807AA98, 0x12835B01, 0x243185BE, 0x550C7DC3,
      0x72BE5D74, 0x80DEB1FE, 0x9BDC06A7, 0xC19BF174)
_MAGIC = b"mvm1"


def _u32(v: int) -> int:
    return v & 0xFFFFFFFF


def _imul(a: int, b: int) -> int:
    return (a * b) & 0xFFFFFFFF


def _o(e: int) -> int:
    e = _u32(e)
    e ^= e >> 16
    e = _imul(e, 0x85EBCA6B)
    e ^= e >> 13
    e = _imul(e, 0xC2B2AE35)
    e ^= e >> 16
    return _u32(e)


def _rotl(e: int, a: int) -> int:
    e = _u32(e)
    a &= 31
    return e if a == 0 else _u32((e << a) | (e >> (32 - a)))


def _fnv(s: str) -> int:
    a = 0x811C9DC5
    for ch in s:
        a = _imul(a ^ ord(ch), 0x1000193)
    return _o(a)


def _acc(seed: str) -> int:
    a = 0x67452301
    for i, ch in enumerate(seed):
        a = _rotl(_u32(a ^ _imul(ord(ch), _T[15 & i])), 5)
    return _o(a)


def _key_state(seed: str, media_id: str) -> dict:
    # The KSA branch is unreachable for real seeds (len*(len+1) is always even).
    if ((len(seed) * (len(seed) + 1)) & 1) == 1:
        s = list(range(256))
        t = 0
        for i in range(256):
            t = (t + s[i] + ord(seed[i % len(seed)])) & 255
            s[i], s[t] = s[t], s[i]
        return {"S": {i: s[i] for i in range(256)}, "acc": _acc(seed)}
    try:
        n = int(str(media_id)) & 0xFFFFFFFF
    except (TypeError, ValueError):
        n = 0
    n = _o(_fnv(seed) ^ _o(n ^ 0x9E3779B9))
    s = {}
    for e in range(8):
        a = n % 61
        n = _rotl(_u32(n + 0x9E3779B9), 7 + (7 & e))
        s[a] = _u32(n ^ _o(n))
        n = _o(_u32(n + a))
    return {"S": s, "acc": _o(0xA5A5A5A5 ^ n)}


def _prng(st: dict, a: int) -> int:
    s = st["S"]
    l = st["acc"]
    idx = l % 61
    in_s = 0xFFFFFFFF if idx in s else 0
    r = s.get(idx, 0)
    c = _imul(0x9E3779B9, a + 1)
    t = l
    x = _u32(r ^ c)
    b = _u32(_u32(t ^ x) | _u32(t & x & in_s))
    b = _u32(_rotl(_u32(b + l), 31 & idx) ^ _rotl(l, 31 & _imul(idx, 7)))
    l = _o(_u32(b + 0x9E3779B9))
    st["S"][idx] = l
    st["acc"] = l
    return l


def decrypt_movy(body: str, seed: str, media_id: str) -> str:
    """Decrypt a ``/<server>/sources`` body into its JSON plaintext."""
    raw = body.strip()
    b64 = raw.replace("-", "+").replace("_", "/")
    b64 += "=" * ((4 - len(b64) % 4) % 4)
    data = base64.b64decode(b64)
    st = _key_state(seed, media_id)
    out = bytearray(len(data))
    i = ctr = 0
    while i < len(data):
        v = _prng(st, ctr)
        ctr += 1
        out[i] = v & 255
        i += 1
        if i < len(data):
            out[i] = (v >> 8) & 255
            i += 1
        if i < len(data):
            out[i] = (v >> 16) & 255
            i += 1
        if i < len(data):
            out[i] = (v >> 24) & 255
            i += 1
    plain = bytes(a ^ b for a, b in zip(out, data))
    if plain[:4] != _MAGIC:
        raise ExtractorError("Movy: decrypt failed")
    return plain[4:].decode("utf-8")


def _sanitize_subtitles(value: Any) -> list[dict]:
    """Keep the API's subtitle files, in the extractor result shape."""
    if not isinstance(value, list):
        return []
    entries: list[dict] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        language = str(item.get("language") or item.get("lang") or "")
        entries.append({
            "display": language[:80],
            "language": language[:16],
            "url": url,
        })
        if len(entries) >= _MAX_SUBTITLES:
            break
    return entries


def _validate_and_normalize(url: str, **kwargs) -> str:
    """Canonicalize a movy.sx / vidfast.vc page URL (movie or TV)."""
    trimmed = (url or "").strip()
    parsed = urlparse(trimmed if "://" in trimmed else f"https://{trimmed}")
    host = (parsed.hostname or "").lower()
    if host not in _HOSTS:
        raise ExtractorError(
            f"Movy: expected a movy.sx or vidfast.vc URL, got {host or trimmed}"
        )
    match = _PATH_RE.search(parsed.path)
    if match is None:
        raise ExtractorError(
            "Movy: unsupported URL; expected /movie/<id> or /tv/<id>/<season>/<episode>"
        )
    kind, tmdb, season, episode = match.groups()
    kind = kind.lower()
    if kind == "tv" and not (season and episode):
        season = kwargs.get("season") or kwargs.get("s")
        episode = kwargs.get("episode") or kwargs.get("e")
        if not (season and episode):
            raise ExtractorError("Movy: TV URL needs season and episode")
    path = f"/{kind}/{tmdb}"
    if kind == "tv":
        path += f"/{int(season)}/{int(episode)}"
    return f"{parsed.scheme or 'https'}://{host}{path}"


def _page_options(url: str) -> dict[str, str]:
    """Optional hints in the page query: ``server`` pins one, the others help the search."""
    query = parse_qs(urlparse(url or "").query)
    options = {name: query[name][0].strip() for name in ("server", "title", "year", "imdb") if query.get(name)}
    if options.get("server", _SERVERS[0]) not in _SERVERS:
        raise ExtractorError("Movy: unknown server")
    return options


def _quality(value: Any) -> int:
    text = str(value or "").lower()
    found = re.search(r"(\d{3,4})p", text)
    height = 2160 if "4k" in text else int(found.group(1)) if found else 0
    return height if height in _WIDTHS else 0


def _build_master(sources: list[dict]) -> str:
    """Master playlist for a server that only lists one playlist per quality."""
    lines = ["#EXTM3U"]
    for height, url in sorted(((_quality(item.get("quality")), item["url"]) for item in sources), reverse=True):
        if height:
            bandwidth = height * height * 3
            lines += [f"#EXT-X-STREAM-INF:BANDWIDTH={bandwidth},RESOLUTION={_WIDTHS[height]}x{height}", url]
    return "\n".join(lines) + "\n" if len(lines) > 1 else ""


def _master_quality(text: str) -> int:
    """Best quality of a master playlist; a 1920x800 film counts as 1080."""
    sizes = [(int(w), int(h)) for w, h in re.findall(r"RESOLUTION=(\d+)x(\d+)", text)]
    return max((next((name for w, h, name in _CLASSES if width >= w or height >= h), 360) for width, height in sizes), default=0)


async def _ask_server(extractor, server: str, query: dict, seed: str, tmdb: str) -> dict:
    """What one server offers: ``playlist``, ``quality`` (0 if unknown), ``master`` if it had to be built.

    Raises when the server does not have the title or its playlist does not open.
    """
    main = server == _SERVERS[0]
    url = f"{_API}/{server}/sources?{urlencode({**query, 'enc': '2', 'seed': seed})}"
    response = await extractor._make_request(url, headers=dict(_API_HEADERS), retries=2 if main else 1)
    payload = json.loads(decrypt_movy(response.text, seed, tmdb))
    if not isinstance(payload, dict):
        raise ExtractorError("Movy: unexpected payload")
    sources = [
        item for item in payload.get("sources") or []
        if isinstance(item, dict) and re.match(r"https://[^?#]+\.m3u8(?:$|[?#])", str(item.get("url") or ""))
    ]
    sources.sort(key=lambda item: _quality(item.get("quality")), reverse=True)
    playlist = str(payload.get("playlist") or "").strip()
    declared = playlist.startswith("https://")
    if not declared:
        if not sources:
            raise ExtractorError("Movy: no playable playlist")
        playlist = sources[0]["url"]
    found = {"playlist": playlist, "subtitles": payload.get("subtitles"), "quality": _quality(sources[0].get("quality")) if sources else 0}
    if main and declared and found["quality"] >= _ENOUGH:
        return found

    text = ""
    try:
        text = (await extractor._make_request(playlist, headers=dict(_STREAM_HEADERS), retries=1)).text.lstrip()
        if not text.startswith("#EXTM3U"):
            raise ExtractorError("Movy: playlist not reachable")
    except ExtractorError:
        if not (main and declared):
            raise
        return {**found, "quality": 0}  # maybe a passing error: kept as last resort
    if "#EXT-X-STREAM-INF" in text:
        found["quality"] = _master_quality(text)
    else:
        found["master"] = _build_master(sources)
    return found


async def _best_other_server(extractor, query: dict, seed: str, tmdb: str) -> tuple[str, dict] | None:
    """Best answer among the other servers, asked together within a few seconds."""
    tasks = {asyncio.ensure_future(_ask_server(extractor, server, query, seed, tmdb)): server for server in _SERVERS[1:]}
    try:
        await asyncio.wait(tasks, timeout=_SEARCH_SECONDS)
        answers = [(server, task.result()) for task, server in tasks.items()
                   if task.done() and not task.cancelled() and task.exception() is None]
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    # An unknown quality is better than nothing, a declared low one is not. ``max`` keeps the first of equals.
    useful = [item for item in answers if not 0 < item[1]["quality"] < _MINIMUM]
    return max(useful, key=lambda item: item[1]["quality"], default=None)


# Which server to use for a title, so playback does not repeat the search. "" = none has it.
_CHOICES: dict[tuple, tuple[float, str]] = {}
_CHOICE_SECONDS = 6 * 3600
_MISSING_SECONDS = 1800
_MAX_CHOICES = 300


def _remember(key: tuple, server: str) -> None:
    _CHOICES.pop(key, None)
    _CHOICES[key] = (time.monotonic() + (_CHOICE_SECONDS if server else _MISSING_SECONDS), server)
    while len(_CHOICES) > _MAX_CHOICES:
        _CHOICES.pop(next(iter(_CHOICES)))


def _remembered(key: tuple) -> str | None:
    expires, server = _CHOICES.get(key, (0.0, ""))
    return server if expires > time.monotonic() else None


async def _find_server(extractor, key: tuple, query: dict, hints: dict, seed: str, tmdb: str) -> tuple[str, dict]:
    """The main server when it is good enough, otherwise the best one."""
    known = _remembered(key)
    if known == "":
        raise ExtractorError(_MISSING)
    if known:
        try:
            return known, await _ask_server(extractor, known, query if known == _SERVERS[0] else {**query, **hints}, seed, tmdb)
        except (ExtractorError, ValueError) as exc:
            logger.info("Movy: %s no longer works, searching again: %s", known, exc)

    failure = None
    main = None
    try:
        main = await _ask_server(extractor, _SERVERS[0], query, seed, tmdb)
    except (ExtractorError, ValueError) as exc:  # ValueError: unreadable payload
        failure = exc
    if main and main["quality"] >= _ENOUGH:
        return _SERVERS[0], main
    other = await _best_other_server(extractor, {**query, **hints}, seed, tmdb)
    if main and (other is None or other[1]["quality"] <= main["quality"]):
        other = (_SERVERS[0], main)
    if other:
        _remember(key, other[0])
        return other
    # The site answers 500 for a title it does not have. A refusal or an overload may pass: not remembered.
    if re.search(r"\b(?:404|500), message|no playable", str(failure)):
        _remember(key, "")
        raise ExtractorError(_MISSING) from failure
    raise failure


async def resolve_movy_stream(extractor, url: str, **kwargs) -> dict[str, Any]:
    """Resolve a movy.sx / vidfast.vc page through the movy API."""
    extractor._apply_routing_kwargs(url, kwargs)
    options = _page_options(url)
    page = _validate_and_normalize(url, **kwargs)
    kind, tmdb, season, episode = _PATH_RE.search(urlparse(page).path).groups()
    kind = kind.lower()

    seed_resp = await extractor._make_request(
        f"{_API}/seed?mediaId={tmdb}", headers=dict(_API_HEADERS)
    )
    seed = str(json.loads(seed_resp.text)["seed"])

    query = {"mediaType": kind, "tmdbId": tmdb}
    if kind == "tv":
        query |= {"seasonId": str(int(season)), "episodeId": str(int(episode))}
    # Only the other servers use them. The site encodes the title twice.
    hints = {"title": quote(options.get("title", ""), safe=""), "year": options.get("year", ""), "imdbId": options.get("imdb", "")}
    hints = {name: value for name, value in hints.items() if value}

    server = options.get("server")
    if server:
        payload = await _ask_server(extractor, server, query if server == _SERVERS[0] else {**query, **hints}, seed, tmdb)
    else:
        server, payload = await _find_server(extractor, (kind, tmdb, season, episode), query, hints, seed, tmdb)

    playlist = payload["playlist"]
    logger.info("Movy: extracted %s from %s", playlist[:100], server)
    result = extractor._result(playlist, dict(_STREAM_HEADERS))
    result["subtitles"] = _sanitize_subtitles(payload.get("subtitles"))
    result["source_page"] = f"{page}?server={server}"
    if payload.get("master"):
        result["captured_manifest"] = payload["master"]
    return result


class MovyExtractor(BaseExtractor):
    """Resolve ``movy.sx`` (and ``vidfast.vc``) movie/TV pages to HLS."""

    def __init__(self, request_headers: dict | None = None, proxies: list | None = None, bypass_warp: bool = False):
        super().__init__(request_headers or {}, proxies=proxies, extractor_name="movy", bypass_warp=bypass_warp)
        self.mediaflow_endpoint = "hls_proxy"

    @classmethod
    def _validate_and_normalize(cls, url: str, **kwargs) -> str:
        return _validate_and_normalize(url, **kwargs)

    async def extract(self, url: str, **kwargs) -> dict[str, Any]:
        return await resolve_movy_stream(self, url, **kwargs)
