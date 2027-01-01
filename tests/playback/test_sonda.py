"""Sonda provvisoria."""
import os
import time

import pytest

from . import players
from .cases import CASES
from .test_players import drivers, site  # noqa: F401

NAMES = {case.name: case for case in CASES}


def look(browser, url, sound, limit=12):
    browser.open(url)
    begin, first, seen = time.time(), None, []
    while time.time() - begin < limit:
        state = browser.state()
        if not seen or seen[-1] != state["chosen"]:
            seen.append(state["chosen"])
        if state["time"] > 3 or state["errors"]:
            break
        time.sleep(0.2)
    return time.time() - begin, state, seen


@pytest.mark.skipif("SONDA" not in os.environ, reason="sonda")
def test_sonda(proxy, site, drivers):  # noqa: F811
    driver = drivers(os.environ.get("SONDA_BROWSER", "safari"))
    engine, names, sounds, rounds = os.environ["SONDA"].split("|")
    browser = players.Browser(driver, site, engine)
    shown = 0
    for turn in range(int(rounds)):
        for name in names.split(","):
            for sound in sounds.split(","):
                took, state, seen = look(browser, proxy.link(NAMES[name]), sound)
                good = state["time"] > 3
                print(f"SONDA {os.environ.get('SONDA_NOTE', '')} {turn} {name} suono={sound} {'OK' if good else 'FERMO'}"
                      f" {took:.1f}s a {state['time']:.3f} tracce {state['tracks']} attiva {seen} {state['detail']} {state['errors']}", flush=True)
                if not good and shown < 3 and engine != "native":
                    shown += 1
                    for line in driver.script("return bench.notes()")[:400]:
                        if any(word in line for word in ("hole", "nudge", "stuck", "stall", "tart")):
                          print("   NOTA", line[:230], flush=True)
    browser.close()
