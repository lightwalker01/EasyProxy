"""Sessione di `curl_cffi` con gli stessi limiti di rete delle connessioni aiohttp.

Va usata al posto di `curl_cffi.requests.AsyncSession`:
  - solo http e https, anche dopo un redirect;
  - indirizzi locali rifiutati prima della richiesta;
  - nelle connessioni dirette libcurl chiede qui il permesso per ogni IP a cui sta
    per collegarsi. Il controllo vale quindi per i nomi risolti e per ogni redirect,
    e l'IP controllato è lo stesso a cui ci si collega.

Con un proxy il nome lo risolve il proxy: resta il controllo sull'indirizzo richiesto.

Il controllo sugli IP usa parti interne di `curl_cffi`, che per questo ha una versione
fissa in requirements.txt. Se smettono di funzionare le richieste falliscono, non passano.
"""

import ipaddress
import logging
import os
import socket
import struct
import urllib.request
from contextvars import ContextVar
from urllib.parse import urlsplit

from curl_cffi import CurlOpt
from curl_cffi._wrapper import ffi, lib
from curl_cffi.requests import AsyncSession as _AsyncSession

from utils import net_guard

logger = logging.getLogger(__name__)

_SOCKET_BAD = -1
# struct curl_sockaddr: family, socktype, protocol, addrlen, poi struct sockaddr.
_HEADER = struct.Struct("iiiI")
_CALLBACK_TYPE = f"{'intptr_t' if os.name == 'nt' else 'int'}(void *, int, void *)"

# Host richiesto, None se la connessione passa da un proxy.
_direct_host: ContextVar[str | None] = ContextVar("curl_direct_host", default="")
# I callback devono restare in vita quanto le connessioni: uno per host ammesso, più quello generico.
_callbacks: dict[str, object] = {}


def _peer(address):
    """IP e porta di una struct sockaddr, None se non è IPv4 o IPv6."""
    family, _, _, length = _HEADER.unpack(ffi.buffer(address, _HEADER.size))
    raw = bytes(ffi.buffer(ffi.cast("char *", address) + _HEADER.size, min(length, 28)))
    if family == socket.AF_INET and len(raw) >= 8:
        packed = raw[4:8]
    elif family == socket.AF_INET6 and len(raw) >= 24:
        packed = raw[8:24]
    else:
        return None
    return ipaddress.ip_address(packed), int.from_bytes(raw[2:4], "big")


def _open_socket_for(host: str):
    def open_socket(_client, _purpose, address):
        peer = _peer(address)
        if peer is None or not net_guard.is_ip_allowed(peer[0], peer[1], host):
            logger.warning("Destinazione locale non ammessa")
            return _SOCKET_BAD
        family, socktype, protocol, _ = _HEADER.unpack(ffi.buffer(address, _HEADER.size))
        try:
            return socket.socket(family, socktype, protocol).detach()
        except OSError:  # per esempio IPv6 non disponibile
            return _SOCKET_BAD

    return ffi.callback(_CALLBACK_TYPE, open_socket, error=_SOCKET_BAD)


def _callback(host: str):
    key = host if net_guard.is_configured_host(host) else ""
    if key not in _callbacks:
        _callbacks[key] = _open_socket_for(key)
    return _callbacks[key]


def _uses_proxy(parts, proxy, proxies) -> bool:
    if proxy:
        return True
    if proxies:
        return bool(proxies.get(parts.scheme.lower()) or proxies.get("all"))
    # libcurl legge da sé HTTPS_PROXY e simili.
    env = urllib.request.getproxies()
    return bool(env.get(parts.scheme.lower()) or env.get("all")) and not urllib.request.proxy_bypass(parts.hostname or "")


class AsyncSession(_AsyncSession):
    async def pop_curl(self):
        # Le opzioni valgono per una richiesta: curl_cffi le azzera quando restituisce l'handle.
        curl = await super().pop_curl()
        try:
            curl.setopt(CurlOpt.PROTOCOLS_STR, "http,https")
            curl.setopt(CurlOpt.REDIR_PROTOCOLS_STR, "http,https")
            host = _direct_host.get()
            if host is not None and lib._curl_easy_setopt(
                curl._curl, CurlOpt.OPENSOCKETFUNCTION, _callback(host)
            ):
                raise net_guard.BlockedTargetError("Target check not available")
        except BaseException:
            curl.close()
            self.push_curl(None)
            raise
        return curl

    async def request(self, method, url, *args, **kwargs):
        parts = urlsplit(str(url).strip())
        if parts.scheme.lower() not in ("http", "https") or net_guard.is_blocked(url):
            logger.warning("Destinazione non ammessa")
            raise net_guard.BlockedTargetError("Target not allowed")
        proxies = kwargs.get("proxies")
        proxied = _uses_proxy(parts, kwargs.get("proxy"), self.proxies if proxies is None else proxies)
        token = _direct_host.set(None if proxied else (parts.hostname or "").rstrip(".").lower())
        try:
            return await super().request(method, url, *args, **kwargs)
        finally:
            _direct_host.reset(token)


__all__ = ["AsyncSession"]
