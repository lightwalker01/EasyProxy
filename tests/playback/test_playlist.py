"""Livello 1, senza player: che cosa riceve chi apre un filmato, pezzo per pezzo."""
import json
import re
import subprocess
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from .cases import CASES, known

# Come si presentano uno script (hls.js) e un lettore interno (Safari, VLC)
ASKERS = {"hls.js": {"Origin": "https://web.stremio.com", "Sec-Fetch-Dest": "empty"}, "native": {}}


def parameters(test: str):
    return [pytest.param(case, who, id=f"{case.name}-{who}", marks=[pytest.mark.xfail(
        reason=reason, strict=True, raises=AssertionError)] if (reason := known(test, case.name, who)) else [])
        for case in CASES for who in ASKERS]


def read(url: str, who: str) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=ASKERS[who]), timeout=60) as answer:
            return answer.read()
    except urllib.error.HTTPError as error:
        raise AssertionError(f"HTTP {error.code} da {url.split('?')[0]}") from error


def attributes(line: str) -> dict:
    return {key: value.strip('"') for key, value in re.findall(r'([A-Z-]+)=("[^"]*"|[^,]*)', line.split(":", 1)[1])}


class Master:
    def __init__(self, text: str):
        lines = text.splitlines()
        media = [attributes(line) for line in lines if line.startswith("#EXT-X-MEDIA:")]
        self.audio = [item for item in media if item["TYPE"] == "AUDIO"]
        self.subtitles = [item for item in media if item["TYPE"] == "SUBTITLES"]
        self.videos = [line for line in lines if line.startswith("http")]


def playlist(url: str, who: str) -> tuple[list[str], list[str]]:
    """Intestazione (se c'è) e pezzi."""
    text = read(url, who).decode()
    assert text.startswith(("#EXTM3U", "\ufeff#EXTM3U")), "non è una playlist"
    return re.findall(r'#EXT-X-MAP:URI="([^"]+)"', text), [line for line in text.splitlines() if line.startswith("http")]


def packets(data: bytes, kind: str) -> list[dict]:
    """Immagini ("v") o campioni audio ("a") di un pezzo: tempi, dimensione e impronta del contenuto."""
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_data_hash", "md5", "-of", "json",
                             "-show_entries", "packet=pts,dts,size,data_hash", "-"], input=data, capture_output=True)
    assert not result.stderr, result.stderr.decode()
    return json.loads(result.stdout).get("packets", [])


@pytest.fixture
def master(proxy, case, who):
    return Master(read(proxy.link(case), who).decode())


@pytest.mark.parametrize("case, who", parameters("opens"))
def test_opens(master, case, who):
    """Tutto ciò che la playlist elenca si apre: a Safari basta un sottotitolo rotto per rinunciare al film."""
    for item in [*master.audio, *master.subtitles, *({"URI": url, "NAME": "video"} for url in master.videos)]:
        if "URI" not in item:
            continue
        try:
            header, segments = playlist(item["URI"], who)
            assert segments, "playlist senza pezzi"
            for url in [*header, segments[0], segments[-1]]:
                assert read(url, who), "pezzo vuoto"
        except AssertionError as error:
            raise AssertionError(f"{item.get('TYPE', '')} {item['NAME']}: {error}") from error


@pytest.mark.parametrize("case, who", parameters("subtitles"))
def test_subtitles(master, case, who):
    """I sottotitoli buoni ci sono tutti, quelli rotti nessuno."""
    names = {item["NAME"] for item in master.subtitles}
    wanted = {name for _, name, _ in (*case.subtitles, *case.external)} - set(case.lost)
    assert wanted <= names and not names & set(case.lost), names
    for item in master.subtitles:
        assert re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]+)*", item.get("LANGUAGE", "und")), item["LANGUAGE"]


@pytest.mark.parametrize("case, who", parameters("languages"))
def test_languages(master, case, who):
    """Solo italiano, predefinito, e lingua originale."""
    assert tuple(item.get("LANGUAGE", "") for item in master.audio) == case.tracks
    assert [item["DEFAULT"] for item in master.audio] == ["YES"] + ["NO"] * (len(case.tracks) - 1)


@pytest.mark.parametrize("case, who", parameters("video"))
def test_video(master, sources, case, who):
    """I lettori interni ricevono il video com'è; hls.js un flusso per traccia, se l'audio era incluso."""
    header, segments = playlist(master.videos[0], who)
    folder = sources.media.root / sources.video_folder(case)
    names = [*(["init.mp4"] if header else []), *(f"s{n}.{'m4s' if header else 'ts'}" for n in range(len(segments)))]
    received = [read(url, who) for url in (*header, *segments)]
    wanted = [(folder / name).read_bytes() for name in names]
    if who == "native" or not case.included:
        assert [a == b for a, b in zip(received, wanted, strict=True)] == [True] * len(names)
        return
    start, source_start = (received.pop(0), wanted.pop(0)) if header else (b"", b"")
    for index in (0, 3):
        mine, source = start + received[index], source_start + wanted[index]
        assert packets(mine, "a") == [], "c'è ancora l'audio incluso"
        assert packets(mine, "v") == packets(source, "v"), "immagini diverse dalla fonte"
        # Safari rifiuta i pezzi in cui l'audio è nascosto ma ancora presente
        audio = sum(int(packet["size"]) for packet in packets(source, "a"))
        assert len(source) - len(mine) > audio * 0.9, "l'audio è nascosto, non tolto"


def test_two_players_together(proxy):
    """Chi apre lo stesso film nello stesso momento riceve la versione adatta a sé, non quella dell'altro."""
    url = proxy.link(next(case for case in CASES if case.name == "inception"))
    alone = {who: len(re.findall("dual_video_track", read(url, who).decode())) for who in ASKERS}
    with ThreadPoolExecutor() as pool:
        both = dict(zip(ASKERS, pool.map(lambda who: read(url, who).decode(), ASKERS)))
    assert {who: len(re.findall("dual_video_track", text)) for who, text in both.items()} == alone
