"""Controllo di nuove versioni. EasyProxy non si aggiorna da solo: si cambia l'immagine."""
import logging
import os
import re
import time
import aiohttp
from config import APP_VERSION

logger = logging.getLogger(__name__)

REPO_OWNER = "realbestia1"
REPO_NAME = "EasyProxy"
GITHUB_API_LATEST = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"
GITHUB_RAW_CONFIG = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/main/config.py"


def parse_version_tuple(v_str: str) -> tuple[int, ...]:
    cleaned = re.sub(r"^[^\d]*", "", str(v_str).strip())
    numbers = []
    for part in re.split(r"[^\d]+", cleaned):
        if part.isdigit():
            numbers.append(int(part))
    return tuple(numbers) if numbers else (0,)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    try:
        if str(latest).strip() in ("Checking...", "Unknown", "Error", "", "None"):
            return False
        return parse_version_tuple(latest) > parse_version_tuple(current)
    except Exception:
        return False


async def check_update_info() -> dict:
    """Fetch latest version from GitHub API or raw config fallback."""
    latest_ver = "Unknown"
    release_notes = ""

    headers = {"User-Agent": f"EasyProxy/{APP_VERSION}", "Accept": "application/json"}
    timeout = aiohttp.ClientTimeout(total=5)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            try:
                async with session.get(GITHUB_API_LATEST, headers=headers) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        tag = data.get("tag_name", "").lstrip("v")
                        if tag:
                            latest_ver = tag
                            release_notes = data.get("body", "")
            except Exception as api_err:
                logger.debug("GitHub API release check failed, using raw fallback: %s", api_err)

            # Fallback to config.py if API rate-limited or failed
            if latest_ver == "Unknown":
                cb = int(time.time())
                raw_url = f"{GITHUB_RAW_CONFIG}?t={cb}"
                async with session.get(raw_url, headers=headers) as resp:
                    if resp.status == 200:
                        content = await resp.text()
                        m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', content)
                        if m:
                            latest_ver = m.group(1).lstrip("v")
    except Exception as exc:
        logger.debug("Update check error: %s", exc)

    return {
        "current_version": APP_VERSION,
        "latest_version": latest_ver,
        "update_available": is_newer_version(latest_ver, APP_VERSION) if latest_ver != "Unknown" else False,
        "release_notes": release_notes,
        "is_docker": is_docker(),
    }


def is_docker() -> bool:
    return os.path.exists("/.dockerenv") or os.environ.get("DOCKER_CONTAINER") == "1"
