"""Provvisorio. Cambio di traccia in hls.js dopo un salto: quante volte il filmato muore. BROWSER, CASE, MINUTES, DELAY."""
import collections
import dataclasses
import os
import time

import pytest

from tests.playback import players
from tests.playback.cases import CASES
from tests.playback.conftest import free_port


def until(browser, ready, limit):
    begin, last, moved = time.time(), None, time.time()
    while time.time() - begin < limit:
        state = browser.state()
        if state["errors"]:
            return state, state["errors"][0][:90]
        if ready(state):
            return state, ""
        if state["time"] != last:
            last, moved = state["time"], time.time()
        elif time.time() - moved > 6:
            browser.again()
            moved = time.time()
        time.sleep(0.15)
    return state, f"fermo a {state['time']:.1f}"


def trial(browser, url, seek):
    browser.open(url)
    try:
        state, wrong = until(browser, lambda s: s["time"] > 1.5 and s["width"], 40)
        if wrong:
            return f"avvio: {wrong}"
        if seek:
            browser.seek(90)
            state, wrong = until(browser, lambda s: s["time"] > 91.5, 25)
            if wrong:
                return f"salto: {wrong}"
        browser.choose(1)
        time.sleep(0.3)
        _, wrong = until(browser, lambda s: s["chosen"] == 1 and s["time"] > state["time"] + 3, 25)
        return f"cambio: {wrong}" if wrong else "ok"
    finally:
        browser.close()


@pytest.mark.skipif("CASE" not in os.environ, reason="solo a richiesta")
def test_switch(proxy, sources, work):
    case = next(c for c in CASES if c.name == os.environ["CASE"])
    sources.cases[case.name] = case = dataclasses.replace(case, delay=int(os.environ.get("DELAY", "0")))
    site = players.Site(work, sources.media.reference())
    driver = getattr(players, os.environ.get("BROWSER", "safari"))(free_port())
    browser, url = players.Browser(driver, site, os.environ.get("ENGINE", "stremio")), proxy.link(case)
    counts = {True: collections.Counter(), False: collections.Counter()}
    end, turn = time.time() + 60 * float(os.environ["MINUTES"]), 0
    try:
        while time.time() < end:
            seek = turn % 3 != 2
            outcome = trial(browser, url, seek)
            counts[seek][outcome] += 1
            turn += 1
            print(f"{turn} {'salto+cambio' if seek else 'solo cambio'}: {outcome}", flush=True)
    finally:
        driver.close()
    for seek, found in counts.items():
        print(f"ESITO {case.name} {'salto+cambio' if seek else 'solo cambio'}: {dict(found)}")
