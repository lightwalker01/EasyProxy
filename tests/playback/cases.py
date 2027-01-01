"""I filmati da provare. Un problema nuovo diventa una riga qui, e da lì resta controllato.

Le voci sono toni: italiano, inglese, spagnolo e coreano hanno ognuno la sua frequenza (media.VOICES).
Il risultato atteso si ricava dal filmato: parte in italiano, l'originale si può scegliere, niente errori.
I difetti noti stanno in KNOWN: quando uno è corretto la sua prova "passa" e il banco chiede di togliere la riga.
"""
from dataclasses import dataclass, field

# Sottotitoli della fonte video: (lingua, nome, com'è). `com'è` è spiegato in sources.Sources.subtitle
GOOD = (("en", "English", "playlist"),)


@dataclass(frozen=True)
class Case:
    name: str
    video: str = "fmp4"                 # fmp4 o ts
    included: str | None = None         # audio dentro i pezzi del video: voce o voce:formato
    separate: tuple = ()                # audio a parte dichiarati dalla fonte video: (voce, LANGUAGE, NAME)
    italian: str = "aac"                # formato dell'audio italiano
    italian_others: tuple = ()          # altre tracce della fonte italiana: (voce, LANGUAGE, NAME)
    subtitles: tuple = GOOD
    external: tuple = ()                # file di sottotitoli a parte: (lingua, nome, com'è)
    delay: int = 0                      # ritardo di ogni risposta dell'audio italiano, in millisecondi
    shift: float = 0.0                  # sfasamento dell'italiano, in secondi
    resume: float = 0.0                 # da dove riprende la visione
    original_lang: str = "en"           # lingua originale secondo TMDB, aggiunta al link da JanuSync
    original: str | None = "eng"        # voce che deve uscire scegliendo l'originale
    tracks: tuple = ("ita", "")         # LANGUAGE delle tracce attese; "" = lingua non dichiarata
    lost: tuple = field(default=())     # nomi dei sottotitoli da non offrire, perché non si aprono

    @property
    def codecs(self) -> set[str]:
        return {self.italian, *(self.included or "").split(":")[1:]} - {"aac"}


FRIENDS = {"video": "ts", "included": "spa", "separate": (("spa", "es", "Español"), ("eng", "en", "English")),
           "tracks": ("ita", "en")}

CASES = (
    # I due film veri dell'31/12/2026
    Case("inception", included="eng", subtitles=(("eng", "eng", "playlist"),)),
    Case("friends", **FRIENDS, delay=300, lost=("Spanish", "Unknown"), subtitles=(
        ("Spanish", "Spanish", "502"), ("Unknown", "Unknown", "502"))),
    # Video
    Case("fmp4-separate", separate=(("eng", "en", "English"),), tracks=("ita", "en")),
    Case("fmp4-silent", original=None, tracks=("ita",)),
    Case("fmp4-slow-italian", included="eng", delay=800),
    Case("fmp4-resume", included="eng", resume=14),
    Case("fmp4-shifted", included="eng", shift=2.3),
    Case("ts-included", video="ts", included="eng"),
    Case("ts-slow-italian", video="ts", included="eng", delay=300),
    Case("ts-separate", video="ts", separate=(("eng", "en", "English"),), delay=300, tracks=("ita", "en")),
    # Dolby
    Case("fmp4-eac3", included="eng:eac3"),
    Case("ts-ac3", video="ts", included="eng:ac3"),
    Case("italian-eac3", italian="eac3", separate=(("eng", "en", "English"),), tracks=("ita", "en")),
    # Sottotitoli
    Case("subs-html", separate=(("eng", "en", "English"),), tracks=("ita", "en"), lost=("Rotto",),
         subtitles=(*GOOD, ("fr", "Rotto", "html"))),
    Case("subs-empty", separate=(("eng", "en", "English"),), tracks=("ita", "en"), lost=("Rotto",),
         subtitles=(*GOOD, ("fr", "Rotto", "empty"))),
    Case("subs-direct-file", separate=(("eng", "en", "English"),), tracks=("ita", "en"),
         subtitles=(*GOOD, ("fr", "Diretto", "vtt"))),
    Case("subs-external", separate=(("eng", "en", "English"),), tracks=("ita", "en"), lost=("Rotto",),
         external=(("fr", "Esterno", "srt"), ("de", "Rotto", "502"))),
    Case("subs-rescued", separate=(("eng", "en", "English"),), tracks=("ita", "en"),
         subtitles=(("en", "English", "502"),), external=(("en", "English", "srt"),)),
    # Lingue
    Case("original-korean", original_lang="ko", original="kor", tracks=("ita", "kor"), separate=(
        ("eng", "en", "English"), ("kor", "kor", "Korean"))),
    Case("original-missing", original_lang="ja", tracks=("ita", "en", "es"), separate=(
        ("eng", "en", "English"), ("spa", "es", "Español"))),
    Case("original-unknown", original_lang="", original="spa", tracks=("ita", "es", "en"), separate=(
        ("spa", "es", "Español"), ("eng", "en", "English"))),
    Case("original-italian", original_lang="it", original=None, tracks=("ita",), separate=(
        ("eng", "en", "English"),)),
    Case("french-not-english", tracks=("ita", "en"), separate=(
        ("spa", "fr", "French"), ("eng", "en", "English"))),
    Case("british-not-italian", tracks=("ita", "en"), separate=(("eng", "en", "British English"),),
         italian_others=(("eng", "en", "British English"),)),
)

# Difetti noti: (prova, chi la fa) -> correzione che li risolve. Le prove sono in test_playlist.py e test_players.py;
# chi la fa è un player, oppure "hls.js" o "native" per la playlist.
KNOWN: dict[tuple[str, str, str], str] = {}


def known(test: str, case: str, who: str) -> str | None:
    return KNOWN.get((test, case, who))
