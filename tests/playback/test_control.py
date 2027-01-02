import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import players
from .cases import CASES
from .conftest import free_port


def variants(text):
    yield "pq-e-frame-rate", text.replace(",AUDIO=", ",FRAME-RATE=24.000,VIDEO-RANGE=PQ,AUDIO=")
    yield "pq-misure-giuste", text.replace(",AUDIO=", ",FRAME-RATE=24.000,VIDEO-RANGE=PQ,AUDIO=").replace("1920x1080", "1280x720")


def apple():
    """I filmati di Apple: come sono, e con una sola variante HDR."""
    root = "https://devstreaming-cdn.apple.com/videos/streaming/examples/"
    for name in ("adv_dv_atmos/main.m3u8", "bipbop_adv_example_hevc/master.m3u8"):
        try:
            text = urllib.request.urlopen(root + name, timeout=15).read().decode()
        except Exception as error:
            print("ESITO", name, error)
            continue
        base = (root + name).rsplit("/", 1)[0] + "/"
        full = lambda url: url if url.startswith("http") else base + url
        text = re.sub(r'URI="([^"]+)"', lambda found: f'URI="{full(found[1])}"', text)
        lines = [line.strip() for line in text.splitlines()]
        pairs = [(line, full(lines[index + 1])) for index, line in enumerate(lines) if line.startswith("#EXT-X-STREAM-INF")]
        kinds = {}
        for line, url in pairs:
            codec = re.search(r'CODECS="([^"]+)"', line)[1].split(",")[0]
            kind = (codec[:6], (re.search(r"VIDEO-RANGE=(\w+)", line) or [0, "-"])[1])
            kinds.setdefault(kind, (line, url))
        print("ESITO", name, sorted(kinds))
        yield "apple-intera", "\n".join(["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS", *[l for l in lines if l.startswith("#EXT-X-MEDIA:")], *[part for pair in pairs for part in pair], ""])
        for kind, (line, url) in sorted(kinds.items()):
            alone = re.sub(r',(AUDIO|SUBTITLES|CLOSED-CAPTIONS)=("[^"]*"|NONE)', "", line)
            alone = re.sub(r'CODECS="([^",]+)[^"]*"', r'CODECS="\1"', alone)
            yield "apple-" + "-".join(kind), f"#EXTM3U\n#EXT-X-VERSION:7\n{alone}\n{url}\n"
            if kind[1] == "PQ":
                silent = alone.replace(",VIDEO-RANGE=PQ", "")
                yield "apple-senza-range-" + kind[0], f"#EXTM3U\n#EXT-X-VERSION:7\n{silent}\n{url}\n"


def test_control(work, sources, proxy):
    pages = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = pages[self.path].encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = players.Site(work, sources.media.reference())
    driver = players.safari(free_port())
    cases = {case.name: case for case in CASES}
    try:
        sources.video_folder(cases["pq-muto"])
        text = urllib.request.urlopen(proxy.link(cases["pq-muto"])).read().decode()
        jobs = [*variants(text), *apple()]
        for number, (name, page) in enumerate(jobs):
            pages[f"/{number}.m3u8"] = page
            browser = players.Browser(driver, site, "native")
            browser.open(f"http://127.0.0.1:{server.server_port}/{number}.m3u8")
            limit = time.time() + 12
            while time.time() < limit:
                state = browser.state()
                if state["errors"] or (state["time"] > 2 and state["width"]):
                    break
                time.sleep(0.25)
            print(f"ESITO {name:30} {state['time']:5.1f}s {state['width']} {state['errors'][:2]}")
            browser.close()
    finally:
        driver.close()
