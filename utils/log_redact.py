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
    "sig", "signature", "sign", "policy", "key-pair-id", "jwt", "md5",
    "key", "clearkey", "api_key", "apikey", "h_x-api-key", "h_x-auth-token", "h_x-channel-key",
)
# Nomi nascosti anche come `"nome": "valore"` (JSON e dizionari Python) e `Nome: valore`.
_FIELDS = (
    "api_password", "admin_password", "password", "token", "access_token", "auth_token",
    "authorization", "proxy-authorization", "cookie", "set-cookie", "jwt", "clearkey",
    "api_key", "apikey", "x-api-key", "x-api-password", "x-admin-password",
    "x-auth-token", "x-channel-key", "x-bt",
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
_FIELD = re.compile(
    r"(?P<name>(?P<q>[\"'])(?:" + "|".join(map(re.escape, _FIELDS)) + r")(?P=q)\s*:\s*b?)"
    r"(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')",
    re.IGNORECASE,
)
_HEADER = re.compile(
    r"(?P<name>(?<![A-Za-z0-9_-])(?:cookie|set-cookie|authorization|proxy-authorization|x-[a-z-]*(?:key|token|password)):[ \t]*)"
    r"[^\r\n\"'<>]+",
    re.IGNORECASE,
)
# Un indirizzo http in base64 comincia sempre così: può contenere token.
_BASE64_URL = re.compile(r"(?<![A-Za-z0-9+/_-])aHR0c[A-Za-z0-9+/_-]{8,}(?:=|%3D){0,2}")
_USERINFO = re.compile(r"(?P<name>\b[a-z][a-z0-9+.-]*://)[^\s/@:\"'<>]+:[^\s/@\"'<>]+@", re.IGNORECASE)


def redact(text: str) -> str:
    if not any(mark in text for mark in ("=", "@", "%", ":", "aHR0c")):
        return text
    text = _BASE64_URL.sub("***", text)
    text = _FIELD.sub(r"\g<name>'***'", text)
    text = _HEADER.sub(r"\g<name>***", text)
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
