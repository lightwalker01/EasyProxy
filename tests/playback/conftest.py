"""Filmati, fonti finte ed EasyProxy vero, avviati una volta sola per tutte le prove."""
import base64
import json
import os
import pathlib
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from .easyproxy import PASSWORD
from .media import Media
from .sources import Sources

HERE = pathlib.Path(__file__).parent
# Un'altra copia di EasyProxy da provare, per esempio una versione già pubblicata
EASYPROXY = pathlib.Path(os.environ.get("PLAYBACK_EASYPROXY") or HERE.parent.parent)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="session")
def work(tmp_path_factory) -> pathlib.Path:
    """Filmati e librerie si riusano da una volta all'altra se PLAYBACK_WORK indica una cartella."""
    chosen = os.environ.get("PLAYBACK_WORK")
    path = pathlib.Path(chosen) if chosen else tmp_path_factory.getbasetemp().parent / "playback"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(scope="session")
def sources(work):
    if not shutil.which("ffmpeg"):
        pytest.skip("serve ffmpeg")
    sources = Sources(Media(work / "media"))
    yield sources
    sources.server.shutdown()


class Proxy:
    def __init__(self, url: str, sources: Sources):
        self.url, self.sources = url, sources

    def link(self, case) -> str:
        data = base64.urlsafe_b64encode(json.dumps(self.sources.link(case)).encode()).decode()
        return f"{self.url}/dual/manifest.m3u8?d={data}&api_password={PASSWORD}"


@pytest.fixture(scope="session")
def proxy(sources, tmp_path_factory):
    port, folder = free_port(), tmp_path_factory.mktemp("easyproxy")
    environment = {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}
    environment |= {"PORT": str(port), "CONFIG_DIR": str(folder), "API_PASSWORD": PASSWORD,
                    "ADMIN_PASSWORD": f"{PASSWORD}-admin", "ALLOW_PRIVATE_NETWORKS": "1", "DUAL_OFFSET_URL": sources.url}
    log = (folder / "easyproxy.log").open("wb")
    process = subprocess.Popen([sys.executable, str(HERE / "easyproxy.py")], cwd=EASYPROXY, env=environment,
                               stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            urllib.request.urlopen(f"{url}/health", timeout=2).close()
            break
        except (urllib.error.URLError, OSError):
            assert process.poll() is None, f"EasyProxy non parte: {log.name}"
            time.sleep(0.25)
    print(f"EasyProxy: {url}, registro in {log.name}")
    yield Proxy(url, sources)
    # Chiusura secca: quella ordinata chiude anche i browser con il profilo in /tmp, cioè quelli delle altre prove.
    os.killpg(process.pid, signal.SIGKILL)
    process.wait()
