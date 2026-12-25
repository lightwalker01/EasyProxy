"""Dimensione massima dei log che i processi esterni scrivono su disco.

Tor, cloudflared, wireproxy e Chromium tengono il file aperto in aggiunta: il
file si accorcia sul posto, conservando la parte finale, senza riavviarli.
"""

import asyncio
import logging
import os

import config_store
from services import cloudflared_tunnel, tor_proxy, wg_tunnels

logger = logging.getLogger(__name__)

MAX_BYTES = 2 * 1024 * 1024
KEEP_BYTES = 256 * 1024
INTERVAL_SECONDS = 10 * 60


def log_files() -> list[str]:
    return [
        os.getenv("WG_LOG_FILE") or "/var/log/wireproxy.log",
        *(wg_tunnels.log_path(slot) for slot in wg_tunnels.SLOTS),
        str(cloudflared_tunnel.LOG_PATH),
        tor_proxy.TOR_LOG_PATH,
        os.path.join(config_store.CONFIG_DIR, "chrome-solver.log"),
    ]


def trim(path: str, max_bytes: int = MAX_BYTES, keep_bytes: int = KEEP_BYTES) -> bool:
    try:
        if os.path.getsize(path) <= max_bytes:
            return False
        with open(path, "r+b") as handle:
            handle.seek(-keep_bytes, os.SEEK_END)
            tail = handle.read(keep_bytes)
            tail = tail[tail.find(b"\n") + 1:]
            handle.seek(0)
            handle.write(tail)
            handle.truncate()
        return True
    except OSError as exc:
        if os.path.exists(path):
            logger.debug("Log non accorciato %s: %s", path, exc)
        return False


async def maintenance_loop() -> None:
    while True:
        for path in log_files():
            await asyncio.to_thread(trim, path)
        await asyncio.sleep(INTERVAL_SECONDS)
