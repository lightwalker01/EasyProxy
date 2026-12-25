"""Credenziali nascoste nei log.

Il controllo sta nel formatter, sul testo finale: vale per ogni modulo, per i
messaggi delle eccezioni e per i traceback.
"""

import logging
import re

_NAMES = (
    "api_password", "admin_password", "password", "sx",
    "token", "access_token", "auth_token", "auth", "authorization",
    "h_authorization", "h_cookie", "hdnts", "hdnea", "hdntl",
    "sig", "signature", "sign", "policy", "key-pair-id",
)
# `nome=valore` in una query, anche se l'URL è a sua volta codificato dentro un altro
# (una o più volte: %3D, %253D). Il valore finisce al parametro o al testo successivo.
_QUERY = re.compile(
    r"(?P<name>(?<![A-Za-z0-9_-])(?:" + "|".join(map(re.escape, _NAMES)) + r")(?:=|%(?:25)*3D))"
    r"(?:(?!%(?:25)*26)[^\s&\"'<>\\#,;)\]}])+",
    re.IGNORECASE,
)
# `%26token%3D…`: qui il nome segue un separatore codificato, che finisce con un carattere alfanumerico.
_NESTED = re.compile(
    r"(?P<name>%(?:25)*(?:26|3F)(?:" + "|".join(map(re.escape, _NAMES)) + r")%(?:25)*3D)"
    r"(?:(?!%(?:25)*26)[^\s&\"'<>\\#,;)\]}])+",
    re.IGNORECASE,
)
_USERINFO = re.compile(r"(?P<name>\b[a-z][a-z0-9+.-]*://)[^\s/@:\"'<>]+:[^\s/@\"'<>]+@", re.IGNORECASE)


def redact(text: str) -> str:
    if "=" not in text and "@" not in text and "%" not in text:
        return text
    text = _NESTED.sub(r"\g<name>***", text)
    text = _QUERY.sub(r"\g<name>***", text)
    return _USERINFO.sub(r"\g<name>***@", text)


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def install(fmt: str) -> None:
    """Applica il formatter a tutti gli handler del logger principale."""
    formatter = RedactingFormatter(fmt)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(formatter)


__all__ = ["RedactingFormatter", "install", "redact"]
