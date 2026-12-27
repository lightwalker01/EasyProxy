"""Avviso di nuova versione del fork. EasyProxy non si aggiorna da solo: si cambia l'immagine."""
import logging
import math
import os
import re

import aiohttp

from config import APP_VERSION, FORK_VERSION

logger = logging.getLogger(__name__)

LATEST_RELEASE_URL = "https://api.github.com/repos/lightwalker01/EasyProxy/releases/latest"

# vX.Y.Z, vX.Y.Z-hN, vX.Y.Z-hN-beta.B
_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)(?:-h(\d+)(?:-beta\.(\d+))?)?")


def _parse(version: str):
    match = _VERSION.fullmatch(str(version).strip())
    if not match:
        return None
    base, release, beta = match.groups()
    # Una beta viene prima del rilascio con lo stesso numero.
    fork = (int(release), int(beta) if beta else math.inf) if release else None
    return tuple(int(part) for part in base.split(".")), fork


def is_newer_version(latest: str, current: str = FORK_VERSION) -> bool:
    new, old = _parse(latest), _parse(current)
    if not new or not old:
        return False
    if new[0] != old[0]:
        return new[0] > old[0]
    # Senza il numero del fork (immagine `latest`) non si può dire quale venga prima.
    return bool(new[1] and old[1] and new[1] > old[1])


async def latest_release() -> tuple[str, str]:
    """Versione e note dell'ultimo rilascio del fork; "Unknown" se non si riesce a leggerlo."""
    headers = {"User-Agent": f"EasyProxy/{APP_VERSION}", "Accept": "application/json"}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
            async with session.get(LATEST_RELEASE_URL, headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    tag = str(data.get("tag_name") or "")
                    if _parse(tag):
                        return tag, str(data.get("body") or "")
    except Exception as exc:
        logger.debug("Update check failed: %s", exc)
    return "Unknown", ""


async def check_update_info() -> dict:
    latest, notes = await latest_release()
    return {
        "current_version": FORK_VERSION,
        "latest_version": latest,
        "update_available": is_newer_version(latest),
        "release_notes": notes,
        "is_docker": is_docker(),
    }


def is_docker() -> bool:
    return os.path.exists("/.dockerenv") or os.environ.get("DOCKER_CONTAINER") == "1"
