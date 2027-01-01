"""Languages as sources write them: a code, a name, or a name with something around it."""
from __future__ import annotations

import re

# ISO 639-1, every ISO 639-2 code, names in English, Italian and in the language itself
_TABLE = """
ar ara|arabic arabo العربية
bg bul|bulgarian bulgaro български
bn ben|bengali bengalese বাংলা
ca cat|catalan catalano català
cs ces cze|czech ceco čeština
da dan|danish danese dansk
de deu ger|german tedesco deutsch
el ell gre|greek greco ελληνικά
en eng|english inglese
es spa|spanish spagnolo español castilian castellano
et est|estonian estone eesti
fa fas per|persian persiano farsi فارسی
fi fin|finnish finlandese suomi
fr fra fre|french francese français
he heb iw|hebrew ebraico עברית
hi hin|hindi हिन्दी
hr hrv|croatian croato hrvatski
hu hun|hungarian ungherese magyar
id ind in|indonesian indonesiano bahasa
is isl ice|icelandic islandese íslenska
it ita|italian italiano
ja jpn|japanese giapponese 日本語
ko kor|korean coreano 한국어
lt lit|lithuanian lituano lietuvių
lv lav|latvian lettone latviešu
ms msa may|malay malese melayu
nl nld dut|dutch olandese nederlands flemish
no nor nb nob nn nno|norwegian norvegese norsk
pl pol|polish polacco polski
pt por|portuguese portoghese português
ro ron rum|romanian rumeno română
ru rus|russian russo русский
sk slk slo|slovak slovacco slovenčina
sl slv|slovenian sloveno slovenščina
sr srp|serbian serbo српски srpski
sv swe|swedish svedese svenska
ta tam|tamil தமிழ்
te tel|telugu తెలుగు
th tha|thai thailandese ไทย
tl tgl fil|tagalog filipino
tr tur|turkish turco türkçe
uk ukr|ukrainian ucraino українська
ur urd|urdu اردو
vi vie|vietnamese vietnamita tiếng
zh zho chi cmn yue cn|chinese cinese mandarin cantonese 中文 普通话
"""
_CODES: dict[str, str] = {}
_NAMES: dict[str, str] = {}
for _line in _TABLE.strip().splitlines():
    _codes, _names = (part.split() for part in _line.split("|"))
    _CODES.update(dict.fromkeys(_codes, _codes[0]))
    _NAMES.update(dict.fromkeys(_names, _codes[0]))


def language_code(value: object) -> str:
    """ISO 639-1 code ("ita", "it-IT", "Italiano" -> "it"); another well-formed code as it is, otherwise ""."""
    text = str(value or "").strip().lower()
    code = re.split(r"[-_]", text)[0]
    if code in _CODES:
        return _CODES[code]
    if text in _NAMES:
        return _NAMES[text]
    return code if re.fullmatch(r"[a-z]{2,3}", code) and code != "und" else ""


def rendition_language(language: object, name: object = "") -> str:
    """Language of a track; its name counts only when the code says nothing.

    Names are compared word by word and the last language wins: "British
    English" is English, and "Japanese" has nothing to do with "es".
    """
    words = re.findall(r"[^\W\d_]+", str(name or "").lower())
    return language_code(language) or next((_NAMES[word] for word in reversed(words) if word in _NAMES), "")


__all__ = ["language_code", "rendition_language"]
