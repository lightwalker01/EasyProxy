"""Livelli 2 e 3: il filmato si riproduce davvero, e si ascolta quale lingua esce.

Si scelgono con PLAYERS, per esempio PLAYERS=chrome-stremio,chrome-native,vlc. Senza, queste prove si saltano.
"""
import os
import time

import pytest

from . import players
from .cases import CASES, known
from .conftest import free_port

CHOSEN = [name for name in os.environ.get("PLAYERS", "").split(",") if name]
DOLBY = {"safari-native"}  # gli altri, nelle versioni usate qui, non decodificano AC-3 ed E-AC-3
PROGRAMS = {"vlc": players.vlc, "mpv": players.mpv}
DOLBY |= set(PROGRAMS)


def cases(test: str):
    for player in CHOSEN:
        for case in CASES:
            if case.italian in case.codecs and player not in DOLBY:
                continue  # l'italiano in un formato che il player non conosce: niente da provare
            reason = known(test, case.name, player)
            marks = [pytest.mark.xfail(reason=reason, strict=True, raises=AssertionError)] if reason else []
            yield pytest.param(case, player, id=f"{case.name}-{player}", marks=marks)


@pytest.fixture(scope="session")
def site(work):
    return players.Site(work)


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
            recent = {names for at, names in state["heard"] if at > max(begin, state["now"] - hold)}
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


@pytest.mark.parametrize("case, player", cases("plays"))
def test_plays(case, player, proxy, request):
    """Parte in italiano; si sceglie l'originale, si salta, si torna all'italiano."""
    if player in PROGRAMS:
        assert {names for _, names in PROGRAMS[player](proxy.link(case)) if names} == {"ita"}
        if player == "mpv" and case.original:
            heard = {names for _, names in players.mpv(proxy.link(case), 1) if names}
            assert heard == {case.original}
        return
    name, engine = player.split("-")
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
            browser.seek(20 if not case.resume else 4)
            listener.becomes(case.original)
            browser.choose(0)
            listener.becomes("ita")
        else:  # senza scelta della traccia, come nel lettore interno di Chrome
            browser.seek(20)
            listener.becomes("ita")
    finally:
        browser.close()
