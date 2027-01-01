"""I player: browser guidati con WebDriver (Chrome, Safari) e programmi che scrivono l'audio in un file (VLC, mpv)."""
import array
import hashlib
import http.server
import io
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

from .media import VOICES

HERE = pathlib.Path(__file__).parent
# Versioni fisse, così un risultato diverso dipende dal codice. La prima è quella che usa Stremio Web.
LIBRARIES = {
    "stremio": ("https://github.com/Stremio/hls.js/releases/download/v1.5.4-patch2/hls.js-1.5.4-patch2.tgz",
                "534f287dc536ab10f6b708448f03bd6086442cf68f63b32572e2d59e5091e049"),
    "hlsjs": ("https://registry.npmjs.org/hls.js/-/hls.js-1.7.5.tgz",
              "abcddc768851c45d70afb3edade9b3e5a2307e2d8380232446b0d51073e1a14e"),
}


def library(engine: str, folder: pathlib.Path) -> bytes:
    url, digest = LIBRARIES[engine]
    file = folder / f"{digest[:16]}.tgz"
    if not file.exists():
        with urllib.request.urlopen(url, timeout=60) as answer:
            data = answer.read()
        file.write_bytes(data)
    data = file.read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest, f"{url}: contenuto diverso dal previsto"
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        return archive.extractfile("package/dist/hls.min.js").read()


class Site:
    """Serve la pagina di prova: un sito diverso da EasyProxy, come web.stremio.com."""

    def __init__(self, folder: pathlib.Path, film: pathlib.Path):
        files = {"/": (HERE / "page.html").read_bytes(), "/film.mp4": film.read_bytes()}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.split("?")[0]
                name = path.strip("/").removesuffix(".js")
                if path not in files and name in LIBRARIES:
                    files[path] = library(name, folder)
                body = files.get(path)
                part = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
                self.send_response(404 if not body else 206 if part else 200)
                if body and part:  # Safari non apre un filmato da chi non accetta richieste parziali
                    first, last = int(part[1]), min(int(part[2] or len(body)), len(body) - 1)
                    self.send_header("Content-Range", f"bytes {first}-{last}/{len(body)}")
                    body = body[first:last + 1]
                self.send_header("Content-Length", str(len(body or b"")))
                self.send_header("Content-Type", {"js": "text/javascript", "mp4": "video/mp4"}.get(path.split(".")[-1], "text/html"))
                self.end_headers()
                self.wfile.write(body or b"")

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://localhost:{self.server.server_port}"


class Driver:
    """Il poco di WebDriver che serve."""

    def __init__(self, command: list[str], capabilities: dict, port: int):
        self.process = subprocess.Popen([*command, f"--port={port}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = f"http://127.0.0.1:{port}"
        for _ in range(60):
            try:
                self.call("GET", "/status")
                break
            except OSError:
                time.sleep(0.25)
        session = self.call("POST", "/session", {"capabilities": {"alwaysMatch": capabilities}})
        self.base += f"/session/{session['sessionId']}"
        self.version = f"{session['capabilities']['browserName']} {session['capabilities']['browserVersion']}"

    def call(self, method: str, path: str, body: dict | None = None):
        data = None if method != "POST" else json.dumps(body or {}).encode()
        request = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"}, method=method)
        try:
            # Senza il proxy di sistema: il browser è su questa macchina
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=90) as answer:
                return json.load(answer)["value"]
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"WebDriver {path}: {error.read().decode()[:500]}") from error

    def script(self, text: str, *arguments):
        return self.call("POST", "/execute/sync", {"script": text, "args": list(arguments)})

    def close(self):
        try:
            self.call("DELETE", "")
        finally:
            self.process.terminate()
            self.process.wait()


class Browser:
    """Un filmato in una pagina. `engine`: stremio, hlsjs o native (il lettore interno)."""

    def __init__(self, driver: Driver, site: Site, engine: str):
        self.driver, self.site, self.engine = driver, site, engine
        self.listens = not driver.version.lower().startswith("safari")  # in Safari la pagina sente solo silenzio

    def open(self, url: str, resume: float = 0):
        query = urllib.parse.urlencode({"url": url, "engine": self.engine, "resume": resume, "voices": json.dumps(VOICES),
                                        "listen": "1" if self.listens else ""})
        self.driver.call("POST", "/url", {"url": f"{self.site.url}/?{query}"})
        if self.engine != "native":
            self.driver.call("POST", "/execute/async", {"args": [f"/{self.engine}.js"], "script": """
                const script = document.createElement('script');
                script.src = arguments[0]; script.onload = script.onerror = arguments[1];
                document.head.append(script);"""})
            assert self.driver.script("return !!window.Hls"), "hls.js non caricato"
        button = self.driver.call("POST", "/element", {"using": "css selector", "value": "#go"})
        self.driver.call("POST", f"/element/{next(iter(button.values()))}/click")

    def state(self) -> dict:
        return self.driver.script("return bench.state()")

    def choose(self, index: int):
        self.driver.script("bench.choose(arguments[0])", index)

    def seek(self, seconds: float):
        self.driver.script("bench.seek(arguments[0])", seconds)

    def again(self):
        """Pausa e play."""
        self.driver.script("bench.again()")

    def close(self):
        self.driver.call("POST", "/url", {"url": "about:blank"})


def chrome(port: int) -> Driver:
    binary = os.environ.get("CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
    options = {"args": ["--headless=new", "--no-sandbox", "--no-proxy-server"], "binary": binary}
    folder = os.environ.get("CHROMEWEBDRIVER")
    command = f"{folder}/chromedriver" if folder else shutil.which("chromedriver")
    return Driver([command], {"browserName": "chrome", "goog:chromeOptions": options}, port)


def safari(port: int) -> Driver:
    return Driver(["safaridriver"], {"browserName": "safari"}, port)


def tones(file: pathlib.Path, step: float = 0.1) -> list[tuple[float, str]]:
    """Voci in un file WAV, un pezzetto alla volta."""
    with wave.open(str(file)) as audio:
        rate, channels = audio.getframerate(), audio.getnchannels()
        assert audio.getsampwidth() == 2
        samples = array.array("h", audio.readframes(audio.getnframes()))[::channels]
    size, found = int(rate * step), []
    for start in range(0, len(samples) - size, size):
        block = samples[start:start + size]
        names = []
        for name, frequency in VOICES.items():
            angle = 2 * math.pi * frequency / rate
            real = sum(value * math.cos(angle * n) for n, value in enumerate(block))
            imaginary = sum(value * math.sin(angle * n) for n, value in enumerate(block))
            if math.hypot(real, imaginary) / size > 150:
                names.append(name)
        found.append((start / rate, "+".join(names)))
    return found


def run(command: list[str], sound: pathlib.Path, limit: float) -> list:
    """Esegue un programma che scrive l'audio in `sound` e dice quali voci contiene."""
    environment = {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}
    if os.geteuid() == 0:  # VLC si rifiuta di partire come root
        sound.parent.chmod(0o777)
        command = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "env", f"HOME={sound.parent}", *command]
    result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=limit)
    assert sound.exists(), f"nessun suono: {result.stderr[-1500:]}"
    return tones(sound)


def vlc(url: str, seconds: int = 5) -> list:
    """Voci dei primi secondi in VLC. La scelta di un'altra traccia da riga di comando lo blocca: si prova a mano."""
    with tempfile.TemporaryDirectory() as folder:
        sound = pathlib.Path(folder) / "vlc.wav"
        output = f"#transcode{{acodec=s16l,channels=2,samplerate=48000}}:std{{access=file,mux=wav,dst={sound}}}"
        return run(["cvlc", "--intf", "dummy", "--play-and-exit", f"--run-time={seconds}", "--no-spu", "--no-sout-video",
                    "--no-sout-all", "--sout", output, url], sound, 40)


def mpv(url: str, track: int | None = None) -> list:
    """Voci che escono da mpv, con la traccia audio che sceglie lui o con quella indicata (0, 1...)."""
    with tempfile.TemporaryDirectory() as folder:
        sound = pathlib.Path(folder) / "mpv.wav"
        return run(["mpv", "--no-config", "--vo=null", "--ao=pcm", f"--ao-pcm-file={sound}", "--audio-format=s16",
                    "--untimed", "--length=5", "--sid=no", *([] if track is None else [f"--aid={track + 1}"]), url],
                   sound, 40)
