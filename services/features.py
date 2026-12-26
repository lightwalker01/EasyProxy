"""Estrattori e servizi attivi, scelti in Settings → Active Features.

Gli estrattori non elencati in `enabled_extractors` non vengono mai usati, né con
`?host=` né riconosciuti dall'indirizzo. L'elenco è di quelli ammessi: un estrattore
nuovo, in arrivo dall'originale, resta spento finché non lo si accende.

Un servizio spento non parte, le sue pagine non rispondono e sparisce dai menu.
"""

import logging
import re

from aiohttp import web

import config_store
from extractors.base import ExtractorError

logger = logging.getLogger(__name__)

# Servizio: etichetta, chiave che lo mette in funzione, rotte.
SERVICES = {
    "nordvpn": ("NordVPN", "nordvpn_enabled", ("/admin/nordvpn", "/api/admin/wg/nordvpn")),
    "wireguard": ("Custom WireGuard", "wg_custom_enabled", ("/admin/wireguard", "/api/admin/wg/custom")),
    "torproxy": ("Tor", "tor_enabled", ("/admin/torproxy", "/api/admin/tor")),
    # Chromium e FlareSolverr: partono da soli quando un sito chiede una verifica.
    "browser": ("Browser solver", None, ()),
}
BROWSER_OFF = "Browser solver is turned off in Settings, Active Features"
# Valori delle opzioni "Proxy route" nelle pagine.
_PROXY_OPTIONS = {"torproxy": "torproxy", "nordvpn": "nordvpn", "cwg": "wireguard"}
_OPTION = re.compile(r'[ \t]*<option value="([a-z0-9]+)"[^>]*>[^<]*</option>[ \t]*\r?\n?')


class ExtractorDisabledError(ExtractorError):
    """L'estrattore richiesto è spento."""


# --- Estrattori

def extractor_name(cls) -> str:
    """Nome usato nel pannello: `VixSrcExtractor` → `vixsrc`."""
    return cls.__name__.removesuffix("Extractor").lower() if cls is not None else ""


def all_extractors() -> list[str]:
    from extractors import registry_imports
    classes = (getattr(registry_imports, name, None) for name in registry_imports.__all__)
    return sorted({extractor_name(cls) for cls in classes if isinstance(cls, type)})


def _configured_extractors() -> set[str]:
    values = config_store.get("enabled_extractors", None)
    if not isinstance(values, (list, tuple)):
        values = config_store.DEFAULT_CONFIG["enabled_extractors"]
    return {str(value).strip().lower() for value in values}


def enabled_extractors() -> list[str]:
    configured = _configured_extractors()
    return [name for name in all_extractors() if name in configured]


def is_extractor_enabled(name: str) -> bool:
    return name in _configured_extractors()


def require_extractor(cls) -> None:
    name = extractor_name(cls)
    if name and not is_extractor_enabled(name):
        raise ExtractorDisabledError(f"Extractor '{name}' is turned off in Settings, Active Features")


# --- Servizi

def _known_services(values) -> list[str]:
    values = {str(value).strip().lower() for value in values}
    return [name for name in SERVICES if name in values]


def enabled_services() -> list[str]:
    values = config_store.get("enabled_services", None)
    if isinstance(values, (list, tuple)):
        return _known_services(values)
    # Prima scelta non ancora fatta: resta disponibile solo ciò che era già in uso.
    return [name for name, (_, key, _) in SERVICES.items() if key and config_store.get(key, False)]


def is_service_enabled(name: str) -> bool:
    return name in enabled_services()


async def _stop_service(name: str) -> None:
    from services import tor_proxy, wg_tunnels
    if name == "browser":
        return  # si chiude da solo alla fine di ogni verifica
    config_store.set(SERVICES[name][1], False)
    if name == "torproxy":
        await tor_proxy.stop()
    else:
        await wg_tunnels.disconnect("nordvpn" if name == "nordvpn" else "custom")


async def apply(updates: dict) -> dict:
    """Convalida le scelte in arrivo dal pannello e ferma i servizi appena spenti."""
    updates = dict(updates)
    if "enabled_extractors" in updates:
        values = updates["enabled_extractors"]
        known = set(all_extractors())
        chosen = {str(v).strip().lower() for v in values} if isinstance(values, list) else None
        if chosen is None:
            del updates["enabled_extractors"]
        else:
            updates["enabled_extractors"] = sorted(chosen & known)
    if "enabled_services" in updates:
        values = updates["enabled_services"]
        if not isinstance(values, list):
            del updates["enabled_services"]
        else:
            updates["enabled_services"] = _known_services(values)
            for name in enabled_services():
                if name not in updates["enabled_services"]:
                    try:
                        await _stop_service(name)
                    except Exception as exc:  # noqa: BLE001 - il servizio resta comunque spento
                        logger.warning("%s: arresto non riuscito: %s", SERVICES[name][0], exc)
    return updates


def admin_state() -> dict:
    enabled = set(enabled_services())
    return {
        "all_extractors": all_extractors(),
        "available_extractors": enabled_extractors(),
        "default_extractors": sorted(config_store.DEFAULT_CONFIG["enabled_extractors"]),
        "services": [
            {"name": name, "label": label, "enabled": name in enabled}
            for name, (label, _, _) in SERVICES.items()
        ],
    }


# --- Pagine

def _service_for(path: str) -> str | None:
    for name, (_, _, prefixes) in SERVICES.items():
        if any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes):
            return name
    return None


@web.middleware
async def service_middleware(request, handler):
    name = _service_for(request.path)
    if name and not is_service_enabled(name):
        if request.path.startswith("/api/"):
            return web.json_response(
                {"error": f"{SERVICES[name][0]} is turned off in Settings, Active Features"}, status=404
            )
        raise web.HTTPFound("/admin")
    return await handler(request)


def filter_page(html: str) -> str:
    """Toglie da una pagina le opzioni e le voci di menu di ciò che è spento."""
    known, extractors = set(all_extractors()), set(enabled_extractors())
    services = set(enabled_services())

    def option(match):
        value = match.group(1)
        service = _PROXY_OPTIONS.get(value)
        if service:
            return match.group(0) if service in services else ""
        name = "vixsrc" if value == "vixcloud" else value
        return "" if name in known and name not in extractors else match.group(0)

    html = _OPTION.sub(option, html)
    hidden = [prefix for name, (_, _, prefixes) in SERVICES.items() if name not in services
              for prefix in prefixes if prefix.startswith("/admin/")]
    if not config_store.get("dvr_enabled", False):
        hidden.append("/recordings")
    links = ",".join(f'"{path}"' for path in hidden)
    return html.replace('<script src="/static/ep-nav.js', f'<script>window.EP_HIDDEN=[{links}]</script>\n<script src="/static/ep-nav.js', 1)


__all__ = [
    "BROWSER_OFF", "ExtractorDisabledError", "SERVICES", "admin_state", "all_extractors", "apply",
    "enabled_extractors", "enabled_services", "filter_page", "is_extractor_enabled",
    "is_service_enabled", "require_extractor", "service_middleware",
]
