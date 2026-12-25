"""Lettura di XML ricevuto da siti terzi.

`xml.etree` non carica entità esterne, ma espande quelle dichiarate nel
documento: poche righe possono occupare moltissima memoria. Manifest DASH e SMIL
non ne hanno bisogno, quindi un documento che le dichiara viene rifiutato.
"""

import xml.etree.ElementTree as ET

MAX_XML_SIZE = 32 * 1024 * 1024


def fromstring(text):
    if len(text) > MAX_XML_SIZE:
        raise ET.ParseError("XML document too large")
    if (b"<!ENTITY" if isinstance(text, (bytes, bytearray)) else "<!ENTITY") in text:
        raise ET.ParseError("XML entity declarations are not allowed")
    return ET.fromstring(text)


__all__ = ["MAX_XML_SIZE", "fromstring"]
