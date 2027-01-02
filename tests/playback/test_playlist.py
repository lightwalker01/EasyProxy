"""Livello 1, senza player: che cosa riceve chi apre un filmato, pezzo per pezzo."""
import json
import re
import subprocess
import time
import urllib.error
import urllib.request

import pytest

from utils.hls_master import attributes

from .cases import CASES, CODECS, known


def parameters(test: str):
    return [pytest.param(case, id=case.name, marks=[pytest.mark.xfail(
        reason=reason, strict=True, raises=AssertionError)] if (reason := known(test, case.name)) else [])
        for case in CASES]


def read(url: str) -> bytes:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=60) as answer:
            return answer.read()
    except urllib.error.HTTPError as error:
        raise AssertionError(f"HTTP {error.code} da {url.split('?')[0]}") from error


class Master:
    def __init__(self, text: str):
        lines = text.splitlines()
        media = [attributes(line) for line in lines if line.startswith("#EXT-X-MEDIA:")]
        self.subtitles = [item for item in media if item["TYPE"] == "SUBTITLES"]
        # (formati, tracce audio, video) di ogni variante, nell'ordine in cui si offrono
        self.variants = []
        for line, url in zip(lines, lines[1:]):
            if line.startswith("#EXT-X-STREAM-INF:"):
                variant = attributes(line)
                self.variants.append((variant.get("CODECS", "").split(","), [
                    item for item in media if item["TYPE"] == "AUDIO" and item["GROUP-ID"] == variant["AUDIO"]], url))


def playlist(url: str) -> tuple[list[str], list[str]]:
    """Intestazione (se c'è) e pezzi."""
    text = read(url).decode()
    assert text.startswith(("#EXTM3U", "\ufeff#EXTM3U")), "non è una playlist"
    return re.findall(r'#EXT-X-MAP:URI="([^"]+)"', text), [line for line in text.splitlines() if line.startswith("http")]


def packets(data: bytes, kind: str) -> list[dict]:
    """Immagini ("v") o campioni audio ("a") di un pezzo: tempi, dimensione e impronta del contenuto."""
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_data_hash", "md5", "-of", "json",
                             "-show_entries", "packet=pts,dts,size,data_hash", "-"], input=data, capture_output=True)
    assert not result.stderr, result.stderr.decode()
    return json.loads(result.stdout).get("packets", [])


@pytest.fixture
def master(proxy, case):
    return Master(read(proxy.link(case)).decode())


@pytest.mark.parametrize("case", parameters("opens"))
def test_opens(master, case):
    """Tutto ciò che la playlist elenca si apre: a Safari basta un sottotitolo rotto per rinunciare al film."""
    videos = [{"NAME": "video", "URI": url} for _, _, url in master.variants]
    for item in [*videos, *(track for _, tracks, _ in master.variants for track in tracks), *master.subtitles]:
        try:
            header, segments = playlist(item["URI"])
            assert segments, "playlist senza pezzi"
            for url in [*header, segments[0], segments[-1]]:
                assert read(url), "pezzo vuoto"
        except AssertionError as error:
            raise AssertionError(f"{item.get('TYPE', '')} {item['NAME']}: {error}") from error


@pytest.mark.parametrize("case", parameters("subtitles"))
def test_subtitles(master, case):
    """I sottotitoli buoni ci sono tutti; le playlist rotte nessuna."""
    names = {item["NAME"] for item in master.subtitles}
    wanted = {name for _, name, _ in (*case.subtitles, *case.external)} - set(case.lost)
    assert wanted <= names and not names & set(case.lost), names
    for item in master.subtitles:
        assert re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]+)*", item.get("LANGUAGE", "und")), item["LANGUAGE"]


@pytest.mark.parametrize("case", parameters("languages"))
def test_languages(master, case):
    """Solo italiano, predefinito, e lingua originale; il Dolby resta fuori dall'ultima variante, per chi non lo legge."""
    dolby = ":" in (case.included or "")
    assert [tuple(item.get("LANGUAGE", "") for item in tracks) for _, tracks, _ in master.variants] == (
        [case.tracks, case.tracks[:1]] if dolby else [case.tracks])
    for codecs, tracks, _ in master.variants:
        assert [item["DEFAULT"] for item in tracks] == ["YES"] + ["NO"] * (len(tracks) - 1)
        if case.picture == "hevc" and not case.declared:
            assert codecs == [""]  # meglio niente che un formato sbagliato
            continue
        assert codecs[:2] == [CODECS[case.picture] if case.declared else "avc1.640028", CODECS[case.italian]]
    assert not dolby or set(master.variants[0][0]) - set(master.variants[1][0]) == {CODECS[case.included.split(":")[1]]}


@pytest.mark.parametrize("case", parameters("tracks"))
def test_tracks(master, sources, case):
    """Immagini e audio incluso arrivano in due flussi, identici alla fonte campione per campione."""
    folder = sources.media.root / sources.video_folder(case)
    kind = "m4s" if case.video == "fmp4" else "ts"
    wanted = [(folder / name).read_bytes() for name in (["init.mp4"] if kind == "m4s" else []) + [
        f"s{index}.{kind}" for index in range(len(list(folder.glob(f"s*.{kind}"))))]]

    def received(url: str) -> list[bytes]:
        header, segments = playlist(url)
        return [read(address) for address in (*header, *segments)]

    _, tracks, url = master.variants[0]
    picture = received(url)
    assert len(picture) == len(wanted)
    if not case.included:
        assert [a == b for a, b in zip(picture, wanted)] == [True] * len(wanted), "il video non andava toccato"
        return
    streams = [("v", "a", picture)]
    if not case.separate:
        streams.append(("a", "v", received(tracks[1]["URI"])))
    start = wanted[0] if kind == "m4s" else b""
    for mine, other, parts in streams:
        header = parts[0] if start else b""
        for index in (1, len(wanted) - 1):
            source = start + wanted[index]
            assert packets(header + parts[index], mine) == packets(source, mine)
            assert packets(header + parts[index], other) == [], "due tracce nello stesso flusso"
            # Nascosto non basta: Safari rifiuta i pezzi in cui l'audio è ancora presente
            extra = sum(int(packet["size"]) for packet in packets(source, other))
            assert len(wanted[index]) - len(parts[index]) > extra * 0.9, "l'altra traccia è nascosta, non tolta"


@pytest.mark.parametrize("case", parameters("clock"))
def test_clock(master, case):
    """La voce italiana e quella originale segnano la stessa ora nello stesso punto del film, e così i sottotitoli."""
    def first(url: str, kind: str) -> float:
        header, segments = playlist(url)
        data = b"".join(map(read, [*header, segments[0]]))
        result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-read_intervals", "%+#1", "-of",
                                 "csv=p=0", "-show_entries", "packet=pts_time", "-"], input=data, capture_output=True)
        return float(result.stdout.split(b",")[0])

    _, tracks, video = master.variants[0]
    begin = first(tracks[1]["URI"], "a") if len(tracks) > 1 else first(video, "v")
    assert abs(first(tracks[0]["URI"], "a") - begin) < 0.03
    for item in master.subtitles:
        text = read(playlist(item["URI"])[1][0]).decode()
        mark = re.search(r"MPEGTS:(\d+),LOCAL:00:00:00.000", text)
        assert "-->" not in text or abs(int(mark[1]) / 90000 - begin) < 0.03, item["NAME"]


@pytest.mark.parametrize("case", [case for case in CASES if case.fault], ids=lambda case: case.name)
def test_does_not_wait(master, case):
    """Un server che perde pezzi non fa aspettare il film: il player chiede un pezzo ogni 4 secondi, e deve averlo molto prima."""
    _, segments = playlist(master.variants[0][1][0]["URI"])
    waits = []
    for url in segments:
        begin = time.time()
        assert read(url)
        waits.append(round(time.time() - begin, 1))
    assert max(waits) < 2, waits
