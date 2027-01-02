import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import players
from .cases import CASES
from .conftest import free_port


def variants(text):
    """Le forme da provare della stessa playlist."""
    video = [line for line in text.splitlines() if line and line[0] != "#"][-1]
    clean = re.sub(r',CODECS="[^"]*"', "", text)
    alone = "\n".join(line for line in text.splitlines() if "EXT-X-MEDIA:" not in line) + "\n"
    alone = re.sub(r',(AUDIO|SUBTITLES)="[^"]*"', "", alone)
    nosubs = re.sub(r',SUBTITLES="[^"]*"', "", "\n".join(line for line in text.splitlines() if "TYPE=SUBTITLES" not in line) + "\n")
    yield "com'e'", text
    yield "senza-codecs", clean
    yield "senza-codecs-pq", clean.replace(",AUDIO=", ",VIDEO-RANGE=PQ,AUDIO=")
    yield "pq-e-frame-rate", text.replace(",AUDIO=", ",FRAME-RATE=24.000,VIDEO-RANGE=PQ,AUDIO=")
    yield "solo-video-master", alone.replace(",mp4a.40.2", "")
    yield "solo-video-senza-codecs", re.sub(r',CODECS="[^"]*"', "", alone)
    yield "senza-sottotitoli", nosubs
    yield "senza-risoluzione", re.sub(r",RESOLUTION=\w+", "", text)
    yield "detto-main", text.replace("hvc1.2.4.L93.B0", "hvc1.1.6.L93.B0")
    yield "detto-h264", text.replace("hvc1.2.4.L93.B0", "avc1.640028")
    yield "playlist-del-video", urllib.request.urlopen(video).read().decode()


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
        for film in ("dieci-bit", "pq-muto"):
            sources.video_folder(cases[film])
            text = urllib.request.urlopen(proxy.link(cases[film])).read().decode()
            for number, (name, page) in enumerate(variants(text)):
                if film == "dieci-bit" and number not in (0, 1, 10):
                    continue
                pages[f"/{film}-{number}.m3u8"] = page
                browser = players.Browser(driver, site, "native")
                browser.open(f"http://127.0.0.1:{server.server_port}/{film}-{number}.m3u8")
                limit = time.time() + 12
                while time.time() < limit:
                    state = browser.state()
                    if state["errors"] or (state["time"] > 2 and state["width"]):
                        break
                    time.sleep(0.25)
                print(f"ESITO {film:10} {name:24} {state['time']:5.1f}s {state['width']} {state['errors'][:2]}")
                browser.close()
    finally:
        driver.close()
