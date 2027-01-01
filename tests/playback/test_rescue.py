"""Sonda provvisoria: un avvio bloccato si riprende? E la ripresa da metà film si blocca?"""
import os
import time

import pytest

from . import players
from .cases import CASES
from .test_players import drivers, site  # noqa: F401

NAMES = {case.name: case for case in CASES}
ACTS = {
    "avanti": "v.currentTime += 10",
    "indietro": "v.currentTime = Math.max(0, v.currentTime - 5)",
    "pausa-play": "v.pause(); setTimeout(() => v.play(), 500)",
}


def moves(browser, limit):
    begin, start = time.time(), browser.state()["time"]
    while time.time() - begin < limit:
        now = browser.state()["time"]
        if now > start + 1.5:
            return True
        time.sleep(0.2)
    return False


@pytest.mark.skipif("RIPRESA" not in os.environ, reason="sonda")
def test_rescue(proxy, site, drivers):  # noqa: F811
    browser = players.Browser(drivers(os.environ.get("SONDA_BROWSER", "safari")), site, "stremio")
    order = list(ACTS)
    for turn in range(int(os.environ["RIPRESA"])):
        for name, resume in (("inception", 0), ("inception", 14), ("friends", 14)):
            browser.open(proxy.link(NAMES[name]), resume)
            limit = time.time() + 9
            while (state := browser.state())["time"] < resume + 2 and time.time() < limit and not state["errors"]:
                time.sleep(0.2)
            if state["time"] >= resume + 2:
                print(f"RIPRESA {name} da {resume}: OK", flush=True)
                continue
            result = []
            for act in order:
                browser.driver.script("const v = document.getElementById('v');" + ACTS[act])
                time.sleep(1)
                good = moves(browser, 6)
                result.append(f"{act}={'riparte' if good else 'no'}")
                if good:
                    break
            order = order[1:] + order[:1]
            print(f"RIPRESA {name} da {resume}: FERMO a {state['time']:.2f} {state['errors']} -> {', '.join(result)}", flush=True)
    browser.close()
