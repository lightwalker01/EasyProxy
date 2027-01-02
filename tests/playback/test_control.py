import time
from . import players
from .cases import CASES
from .conftest import free_port


def test_control(work, sources, proxy):
    site = players.Site(work, sources.media.reference())
    driver = players.safari(free_port())
    for case in CASES:
        if case.line:
            sources.video_folder(case)
    try:
        for case in CASES:
            if not case.line:
                continue
            for engine in ("native", "stremio"):
                browser = players.Browser(driver, site, engine)
                browser.open(proxy.link(case))
                limit = time.time() + 12
                while time.time() < limit:
                    state = browser.state()
                    if state["errors"] or (state["time"] > 3 and state["width"]):
                        break
                    time.sleep(0.25)
                print(f"ESITO {case.name:20} {engine:8} {state['time']:5.1f}s {state['width']} {state['errors'][:2]}")
                browser.close()
    finally:
        driver.close()
