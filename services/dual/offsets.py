"""Archive of the DUAL measurements, kept on this server.

``DUAL_OFFSET_URL`` adds someone else's archive as a read-only reserve: it is asked
only for what is missing here, and never receives our measurements.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import aiohttp


logger = logging.getLogger("easyproxy.dual.offsets")

# A failed measurement is not a verdict (a source may have been busy), but a
# player that insists must not start the same long work every time.
FAILURE_SECONDS = 600
_RESERVE_TIMEOUT = aiohttp.ClientTimeout(total=5)
_TABLE = """CREATE TABLE IF NOT EXISTS offsets (
    cache_key TEXT PRIMARY KEY, media_key TEXT NOT NULL, resolution INTEGER NOT NULL,
    video_fingerprint TEXT NOT NULL, status TEXT NOT NULL, details TEXT NOT NULL, updated_at REAL NOT NULL
) WITHOUT ROWID"""
_INDEX = "CREATE INDEX IF NOT EXISTS offsets_video ON offsets (media_key, resolution, video_fingerprint)"


class OffsetStore:
    """Measurements by video, quality and audio. If the file cannot be used, titles are simply measured again."""

    def __init__(self, path: str | Path, reserve: str | None = None):
        self.path = Path(path)
        self.reserve = (os.environ.get("DUAL_OFFSET_URL", "") if reserve is None else reserve).strip().rstrip("/")

    @staticmethod
    def key(media_key: str, resolution: int, video_fp: str, audio_fp: str) -> str:
        # v3: offsets measured before the drift fix (2.13.84-86) are not
        # reused; bump again whenever the sync result changes meaning.
        return hashlib.sha1(
            f"v3|{media_key}|{resolution}|{video_fp}|{audio_fp}".encode()
        ).hexdigest()

    @staticmethod
    def failed_recently(entry: dict | None) -> bool:
        return bool(entry) and entry.get("status") != "ok" and time.time() - entry.get("saved", 0) < FAILURE_SECONDS

    async def lookup(self, payload: dict) -> dict | None:
        """The measurement of this exact pair, good or failed."""
        entry = await self._run("SELECT status, details, updated_at FROM offsets WHERE cache_key = ?", payload["cache_key"])
        if self.reserve and (entry is None or entry["status"] != "ok"):
            details = await self._ask_reserve(payload)
            if details:
                await self._save(payload, details)
                return {"status": "ok", "details": details}
        return entry

    async def cache_status(self, payload: dict) -> dict | None:
        """The best measurement of this video, with any audio."""
        return await self._run(
            "SELECT status, details, updated_at FROM offsets WHERE media_key = ? AND resolution = ? AND video_fingerprint = ?"
            " ORDER BY status = 'ok' DESC, updated_at DESC LIMIT 1", *self._video(payload))

    async def report(self, payload: dict, result: dict) -> None:
        await self._save(payload, result)

    @staticmethod
    def _video(payload: dict) -> tuple:
        return (
            str(payload.get("media_key") or payload.get("mediaKey") or ""), int(payload.get("resolution") or 0),
            str(payload.get("video_fingerprint") or payload.get("videoFingerprint") or ""),
        )

    async def _save(self, payload: dict, details: dict) -> None:
        key = payload.get("cache_key") or details.get("cache_key")
        if key:
            await self._run("INSERT OR REPLACE INTO offsets VALUES (?, ?, ?, ?, ?, ?, ?)", key, *self._video(payload),
                            str(details.get("status") or "failed"), json.dumps(details), time.time())

    async def _run(self, query: str, *values) -> dict | None:
        try:
            return await asyncio.to_thread(self._execute, query, values)
        except (OSError, sqlite3.Error, ValueError) as exc:
            logger.warning("[DUAL] offset archive %s not usable: %s", self.path, exc)
            return None

    def _execute(self, query: str, values: tuple) -> dict | None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as database, database:
            database.execute("PRAGMA mmap_size=0")  # as in recording_db.py: Docker Desktop folders do not support it
            database.execute(_TABLE)
            database.execute(_INDEX)
            row = database.execute(query, values).fetchone()
        if row is None:
            return None
        status, details, saved = row
        return {"status": status, "details": json.loads(details), "saved": saved,
                "updated_at": datetime.fromtimestamp(saved, timezone.utc).isoformat(timespec="seconds")}

    async def _ask_reserve(self, payload: dict) -> dict | None:
        """A good measurement from the reserve archive. Only the fields that identify the pair leave this server."""
        fields = ("cache_key", "media_key", "resolution", "video_fingerprint", "audio_fingerprint")
        try:
            async with aiohttp.ClientSession(timeout=_RESERVE_TIMEOUT) as session, session.post(
                f"{self.reserve}/v1/dual/offset/lookup", json={name: payload.get(name) for name in fields},
            ) as response:
                response.raise_for_status()
                answer = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            logger.warning("[DUAL] reserve offset archive not available: %s", type(exc).__name__)
            return None
        entry = answer.get("offset") if isinstance(answer, dict) else None
        if not isinstance(entry, dict):
            return None
        details = entry.get("details") if isinstance(entry.get("details"), dict) else entry
        status = str(details.get("status") or entry.get("status") or "").lower()
        return {**details, "status": "ok"} if status == "ok" else None
