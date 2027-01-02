"""Livelli 2 e 3: il filmato si riproduce davvero, e si ascolta quale lingua esce.

Si scelgono con PLAYERS, per esempio PLAYERS=chrome-stremio,chrome-native,vlc. Senza, queste prove si saltano.
"""
import os
import statistics
import time

import pytest

from . import players
from .cases import CASES, known
from .conftest import free_port

CHOSEN = [name for name in os.environ.get("PLAYERS", "").split(",") if name]
SYNC = ("inception", "fmp4-separate", "fmp4-resume", "friends", "ts-clock", "ts-clock-separate", "ts-separate")
DOLBY = {"safari-native"}  # gli altri, nelle versioni usate qui, non decodificano AC-3 ed E-AC-3
PROGRAMS = {"vlc": players.vlc, "mpv": players.mpv}
DOLBY |= set(PROGRAMS)


def cases(test: str):
    for player in CHOSEN:
        for case in CASES:
            if case.picture == "hevc" and player.startswith("chrome"):
                continue  # Chrome lo legge solo con una scheda video adatta
            if case.italian in case.codecs and player not in DOLBY:
                continue  # l'italiano in un formato che il player non conosce: niente da provare
            reason = known(test, case.name, player)
            marks = [pytest.mark.xfail(reason=reason, strict=True, raises=AssertionError)] if reason else []
            yield pytest.param(case, player, id=f"{case.name}-{player}", marks=marks)


@pytest.fixture(scope="session")
def site(work, sources):
    return players.Site(work, sources.media.reference())


@pytest.fixture(scope="session")
def drivers():
    opened = {}

    def get(name):
        if name not in opened:
            opened[name] = getattr(players, name)(free_port())
            print("Browser:", opened[name].version)
        return opened[name]

    yield get
    for driver in opened.values():
        driver.close()


class Listener:
    """Ascolta un browser e controlla che cosa esce."""

    def __init__(self, browser):
        self.browser = browser

    def state(self) -> dict:
        state = self.browser.state()
        assert not state["errors"], state["errors"]
        return state

    def start(self, voice: str, seconds: float = 3, patience: float = 20):
        """Dal primo suono, per `seconds` secondi: deve sentirsi solo `voice`, nemmeno un attimo di altro."""
        limit = time.time() + patience
        while True:
            state = self.state()
            sound = [(at, names) for at, names in state["heard"] if names]
            if sound and state["now"] - sound[0][0] > seconds:
                break
            assert time.time() < limit, f"nessun suono, filmato a {state['time']:.1f} s"
            time.sleep(0.25)
        assert {names for _, names in sound} == {voice}, self.story(sound)
        assert state["width"], "nessuna immagine"

    def becomes(self, voice: str, hold: float = 1, patience: float = 10):
        """Entro `patience` secondi si sente solo `voice`, per almeno `hold` secondi di fila."""
        begin = self.state()["now"]
        while True:
            state = self.state()
            recent = {names for at, names in state["heard"] if names and at > max(begin, state["now"] - hold)}
            if recent == {voice} and state["now"] - begin > hold:
                return
            assert state["now"] - begin < patience, f"atteso {voice}: {self.story(state['heard'], begin)}"
            time.sleep(0.25)

    @staticmethod
    def story(heard, begin=0.0) -> str:
        """Per esempio: eng 1.2s, ita 0.9s"""
        parts = []
        for at, names in heard:
            if at >= begin:
                if not parts or parts[-1][0] != names:
                    parts.append([names, at, at])
                parts[-1][2] = at
        return ", ".join(f"{names or 'silenzio'} {end - start:.1f}s" for names, start, end in parts)


class Watcher:
    """Safari: la pagina non riesce a sentire, quindi si guarda che il film avanzi e quale traccia è attiva.

    Con hls.js l'avvio può restare fermo sulla prima immagine: è un difetto di Safari (hls.js, segnalazione 8177).
    Si fa come farebbe una persona, pausa e play, e il film deve ripartire.
    """

    def __init__(self, browser, name: str):
        self.browser, self.name = browser, name

    def advances(self, track: str, beyond: float, patience: float = 30):
        """Entro `patience` secondi il film supera `beyond` con la traccia `track`."""
        begin, last, moved = time.time(), None, time.time()
        while True:
            state = self.browser.state()
            active = state["tracks"][state["chosen"]] if 0 <= state["chosen"] < len(state["tracks"]) else None
            assert not state["errors"], state["errors"]
            if state["time"] > beyond and state["width"] and track == active:
                return state
            assert time.time() - begin < patience, f"a {state['time']:.1f} s, attiva {active} di {state['tracks']}"
            if state["time"] != last:
                last, moved = state["time"], time.time()
            elif self.browser.engine != "native" and state["time"] and time.time() - moved > 8:
                print(f"FERMO {self.name} a {last:.1f} s: pausa e play")
                self.browser.again()
                moved = time.time()
            time.sleep(0.25)


def back_or_forth(case) -> float:
    """Dove saltare: avanti o, se la visione riprende da metà, indietro di poco. Più indietro, con la fine del filmato
    già scaricata, l'hls.js di Stremio lascia un buco: difetto suo, vedi il README."""
    return case.resume - 5 if case.resume else 20


def watch(browser, url: str, case, dolby: bool):
    watcher = Watcher(browser, case.name)
    try:
        browser.open(url, case.resume)
        state = watcher.advances("Italian", case.resume + 3, 60)  # il primo avvio su un Mac virtuale è lento
        others = [name for name in state["tracks"] if name != "Italian"]
        readable = dolby or ":" not in (case.included or "")
        assert len(others) == (len(case.tracks) - 1 if readable else 0), state["tracks"]
        if others:
            browser.choose(state["tracks"].index(others[0]))
            watcher.advances(others[0], state["time"] + 2)
        browser.seek(back_or_forth(case))
        state = watcher.advances(others[0] if others else "Italian", back_or_forth(case) + 2)
        if others:  # il cambio dopo un salto
            browser.choose(state["tracks"].index("Italian"))
            watcher.advances("Italian", state["time"] + 2)
    finally:
        browser.close()


@pytest.mark.parametrize("case, player", cases("plays"))
def test_plays(case, player, proxy, request):
    """Parte in italiano; si sceglie l'originale, si salta, si torna all'italiano."""
    if player in PROGRAMS:
        if player == "vlc" and case.fault:  # il pezzo guasto va da 8 a 12 secondi: dopo, la voce deve tornare
            heard = players.vlc(proxy.link(case), 18)
            assert {names for at, names in heard if at > 13 and names} == {"ita"}
        else:
            heard = PROGRAMS[player](proxy.link(case))
        assert {names for _, names in heard if names} == {"ita"}
        if player == "mpv" and case.original:
            heard = {names for _, names in players.mpv(proxy.link(case), 1) if names}
            assert heard == {case.original}
        return
    name, engine = player.split("-")
    if name == "safari":
        return watch(players.Browser(request.getfixturevalue("drivers")(name), request.getfixturevalue("site"), engine),
                     proxy.link(case), case, player in DOLBY)
    browser = players.Browser(request.getfixturevalue("drivers")(name), request.getfixturevalue("site"), engine)
    listener = Listener(browser)
    try:
        browser.open(proxy.link(case), case.resume)
        listener.start("ita")
        tracks = listener.state()["tracks"]
        readable = not case.included or ":" not in case.included or player in DOLBY
        if case.original and readable and tracks:
            browser.choose(1)
            listener.becomes(case.original)
            browser.seek(back_or_forth(case))
            listener.becomes(case.original)
            browser.choose(0)
            listener.becomes("ita")
        else:  # senza scelta della traccia, come nel lettore interno di Chrome
            browser.seek(20)
            listener.becomes("ita")
    finally:
        browser.close()


def drift(browser, url: str) -> float:
    """Di quanti millisecondi la voce è in ritardo sulle immagini; negativo se è in anticipo."""
    browser.open(url)
    for _ in range(100):
        time.sleep(0.2)
        state = browser.state()
        assert not state["errors"], state["errors"]
        gaps = [min((at - flash for at in state["silent"]), key=abs) for flash in state["white"] if state["silent"]]
        gaps = [gap for gap in gaps if abs(gap) < 1800]
        if len(gaps) == 3:
            browser.close()
            return statistics.median(gaps)
    raise AssertionError(f"sincrono non misurabile: {state['white']} {state['silent']}")


@pytest.mark.parametrize("case, player", [item for item in cases("sync") if item.values[1].startswith("chrome")
                                          and item.values[0].name in SYNC])
def test_sync(case, player, proxy, site, drivers):
    """La voce italiana segue le labbra: lo scarto si misura rispetto a un unico file con le due cose insieme."""
    name, engine = player.split("-")
    driver = drivers(name)
    right = drift(players.Browser(driver, site, "native"), f"{site.url}/film.mp4")
    found = drift(players.Browser(driver, site, engine), proxy.link(case)) - right
    print(f"SINCRONO {case.name} {player}: {found:+.0f} ms (taratura {right:+.0f})")
    assert -45 < found < 125  # da quando si nota: ITU-R BT.1359
