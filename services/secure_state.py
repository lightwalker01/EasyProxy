import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time

from Crypto.Cipher import AES

import config as _config
import config_store


logger = logging.getLogger(__name__)

_PURPOSE_PREFIX = b"easyproxy-state-v1:"
# I link ?sx= possono essere creati anche dagli addon, che conoscono solo
# API_PASSWORD: per questo scopo la derivazione della chiave deve restare questa.
SHARED_PURPOSES = frozenset({"proxy-url-v1"})

_SECRET_FILE = "secret.key"
_install_secret: bytes | None = None


def _load_install_secret() -> bytes:
    """Segreto casuale dell'installazione, creato al primo uso accanto a config.json.

    Un file vuoto o rovinato viene sostituito: le sessioni aperte si chiudono una volta sola.
    """
    path = os.path.join(config_store.CONFIG_DIR, _SECRET_FILE)
    value = secrets.token_bytes(32)
    try:
        os.makedirs(config_store.CONFIG_DIR, exist_ok=True)
        try:
            with open(path, "r") as handle:
                stored = bytes.fromhex(handle.read().strip())
            if len(stored) >= 32:
                return stored
            logger.warning("%s non valido: lo ricreo", path)
        except FileNotFoundError:
            pass
        except ValueError:
            logger.warning("%s non valido: lo ricreo", path)
        # File temporaneo e sostituzione: un'interruzione non lascia un file a metà.
        temporary = f"{path}.tmp.{os.getpid()}"
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(value.hex())
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        logger.warning("Segreto non salvato (%s): vale fino al riavvio", exc)
    return value


def _secret() -> bytes:
    global _install_secret
    if _install_secret is None:
        _install_secret = _load_install_secret()
    return _install_secret


def _state_key(purpose: str) -> bytes:
    api = str(_config.API_PASSWORD or "")
    if purpose in SHARED_PURPOSES:
        return hashlib.sha256(
            _PURPOSE_PREFIX + purpose.encode("utf-8") + b":" + api.encode("utf-8")
        ).digest()
    # Le password entrano nella chiave: cambiarle chiude le sessioni aperte.
    context = json.dumps([purpose, api, str(_config.ADMIN_PASSWORD or "")])
    return hmac.new(_secret(), _PURPOSE_PREFIX + context.encode("utf-8"), hashlib.sha256).digest()


def seal_state(payload: dict, purpose: str, max_age: int = 6 * 60 * 60) -> str:
    data = dict(payload)
    data["exp"] = int(time.time()) + max(60, int(max_age))
    plaintext = json.dumps(
        data, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    cipher = AES.new(_state_key(purpose), AES.MODE_GCM)
    ciphertext, tag = cipher.encrypt_and_digest(plaintext)
    raw = cipher.nonce + tag + ciphertext
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def open_state(token: str, purpose: str) -> dict | None:
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded)
        if len(raw) < 33:
            return None
        nonce, tag, ciphertext = raw[:16], raw[16:32], raw[32:]
        cipher = AES.new(_state_key(purpose), AES.MODE_GCM, nonce=nonce)
        plaintext = cipher.decrypt_and_verify(ciphertext, tag)
        data = json.loads(plaintext)
        if int(data.get("exp") or 0) < int(time.time()):
            return None
        data.pop("exp", None)
        return data
    except Exception:
        return None
