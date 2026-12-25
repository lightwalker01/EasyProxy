"""Destinazioni di rete ammesse per gli indirizzi che arrivano dall'esterno.

`is_blocked` esamina solo la forma dell'indirizzo (nessuna richiesta DNS), quindi
vale anche per le richieste che escono da un proxy. `PublicTCPConnector` ripete
il controllo sugli IP risolti e su ogni redirect delle connessioni dirette;
`utils/curl_guard.py` fa lo stesso per `curl_cffi`.

Variabili d'ambiente:
  ALLOW_PRIVATE_NETWORKS=1   ammette tutte le reti locali
  ALLOWED_PRIVATE_HOSTS      elenco separato da virgole di host, host:porta o
                             reti (es. "nas.home,192.168.1.10:8080,10.0.0.0/24")
"""

import ipaddress
import logging
import os
import re
import socket
from urllib.parse import urlsplit

import aiohttp
from aiohttp import TCPConnector, web

logger = logging.getLogger(__name__)

_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
# `schema:/…`; un indirizzo senza schema, come `host:8080/x`, non corrisponde.
_SCHEME = re.compile(r"[\x00-\x20]*([a-z][a-z0-9+.-]*):[/\\]", re.IGNORECASE)
# Schemi propri degli estrattori: nessuno li apre come indirizzi di rete.
_EXTRACTOR_SCHEMES = frozenset({"scorezone", "matchora", "htsport"})

# Servizi locali avviati da EasyProxy stesso: (host, porta).
_internal: set[tuple[str, int]] = set()


class BlockedTargetError(aiohttp.ClientConnectionError):
    """La destinazione è un indirizzo di rete locale non ammesso."""


def _parse_allowed(raw: str):
    hosts, networks = set(), []
    for item in (part.strip().lower() for part in (raw or "").split(",")):
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            hosts.add(item)
    return hosts, networks


_ALLOW_ALL = os.environ.get("ALLOW_PRIVATE_NETWORKS", "").strip().lower() in {"1", "true", "yes", "on"}
_ALLOWED_HOSTS, _ALLOWED_NETWORKS = _parse_allowed(os.environ.get("ALLOWED_PRIVATE_HOSTS", ""))


def register_internal(host: str, port: int) -> None:
    _internal.add((host.lower(), int(port)))


def unregister_internal(host: str, port: int) -> None:
    _internal.discard((host.lower(), int(port)))


def _as_ip(host: str):
    """IP letterale, comprese le forme numeriche abbreviate di IPv4."""
    host = host.split("%", 1)[0]
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    if host and host[0].isdigit():
        try:
            return ipaddress.IPv4Address(socket.inet_aton(host))
        except (OSError, ValueError):
            pass
    return None


def _is_public(ip) -> bool:
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip.sixtofour is not None:
            ip = ip.sixtofour
    return ip.is_global and not ip.is_multicast


def _is_allowed(host: str, port: int | None, ip=None) -> bool:
    if _ALLOW_ALL or (host, port) in _internal:
        return True
    if host in _ALLOWED_HOSTS or f"{host}:{port}" in _ALLOWED_HOSTS:
        return True
    return ip is not None and any(
        ip.version == net.version and ip in net for net in _ALLOWED_NETWORKS
    )


def is_configured_host(host: str) -> bool:
    """True se `ALLOWED_PRIVATE_HOSTS` cita questo host, con o senza porta."""
    return bool(host) and any(
        item == host or item.startswith(f"{host}:") for item in _ALLOWED_HOSTS
    )


def is_ip_allowed(ip, port: int | None, host: str = "") -> bool:
    """True se ci si può collegare a questo IP, raggiunto tramite `host`."""
    return _is_public(ip) or _is_allowed(str(ip), port, ip) or _is_allowed(host, port, ip)


def is_blocked(url: str | None) -> bool:
    """True se lo schema non è ammesso o l'indirizzo punta in modo evidente alla rete locale."""
    value = str(url or "")
    scheme = _SCHEME.match(value)
    if scheme and scheme.group(1).lower() not in ("http", "https"):
        return scheme.group(1).lower() not in _EXTRACTOR_SCHEMES
    try:
        parts = urlsplit(value.strip())
        if parts.scheme.lower() not in ("http", "https"):
            return False
        host = (parts.hostname or "").rstrip(".").lower()
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    except ValueError:
        return True
    if not host:
        return True
    ip = _as_ip(host)
    if _is_allowed(host, port, ip):
        return False
    if ip is not None:
        return not _is_public(ip)
    return "." not in host or host.endswith(_LOCAL_SUFFIXES)


def reject_local_targets(*urls: str | None) -> web.Response | None:
    """Risposta 403 se uno degli indirizzi non è ammesso, altrimenti None."""
    for url in urls:
        if url and is_blocked(url):
            logger.warning("Destinazione locale non ammessa")
            return web.json_response({"detail": "Target not allowed"}, status=403)
    return None


class PublicTCPConnector(TCPConnector):
    """TCPConnector che rifiuta gli host risolti in indirizzi locali."""

    async def _resolve_host(self, host, port, traces=None):
        results = await super()._resolve_host(host, port, traces=traces)
        name = host.rstrip(".").lower()
        for item in results:
            ip = _as_ip(item["host"])
            if ip is not None and not is_ip_allowed(ip, port, name):
                raise BlockedTargetError("Target not allowed")
        return results


__all__ = [
    "BlockedTargetError",
    "PublicTCPConnector",
    "is_blocked",
    "is_configured_host",
    "is_ip_allowed",
    "register_internal",
    "reject_local_targets",
    "unregister_internal",
]
