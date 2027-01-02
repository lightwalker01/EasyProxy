"""Le due fonti finte (video e audio italiano) e l'archivio degli sfasamenti, con ritardi e guasti a richiesta."""
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .cases import CASES, CODECS, Case
from .media import SECONDS, Media

CUES = "00:00:01.000 --> 00:00:28.000\nProva\n"
VTT = f"WEBVTT\n\n{CUES}".encode()
SRT = f"1\n{CUES.replace('.', ',')}".encode()
TYPES = {"m3u8": "application/vnd.apple.mpegurl", "ts": "video/mp2t", "m4s": "video/iso.segment", "mp4": "video/mp4",
         "vtt": "text/vtt", "srt": "text/plain"}


def rendition(kind: str, language: str, name: str, url: str, default: bool = False) -> str:
    return (f'#EXT-X-MEDIA:TYPE={kind},GROUP-ID="{kind.lower()}",LANGUAGE="{language}",NAME="{name}",'
            f'DEFAULT={"YES" if default else "NO"},AUTOSELECT=YES,URI="{url}"')


class Sources:
    """Indirizzi: /CASO/video.m3u8, /CASO/audio.m3u8, /CASO/sub/N-COME/..., /CASO/media/FLUSSO/PEZZO."""

    def __init__(self, media: Media):
        self.media, self.cases = media, {case.name: case for case in CASES}
        self.asked: set[str] = set()
        sources = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                status, body, kind = sources.answer(self.path.split("?")[0])
                part = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
                if part and status == 200 and sources.cases[self.path.split("/")[1]].ranges:
                    first, last = int(part[1]), min(int(part[2] or len(body)), len(body) - 1)
                    self.reply(206, body[first:last + 1], kind, f"bytes {first}-{last}/{len(body)}")
                else:
                    self.reply(status, body, kind)

            def do_POST(self):  # archivio degli sfasamenti
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                case = sources.cases.get(body.get("media_key"), Case(""))
                self.reply(200, json.dumps({"offset": {
                    "status": "ok", "offset": case.shift, "rate": 1.0, "reference_matches_video": True}}).encode(), "json")

            def reply(self, status, body, kind, position=None):
                self.send_response(status)
                self.send_header("Content-Type", TYPES.get(kind, "application/json" if kind == "json" else "text/html"))
                self.send_header("Content-Length", str(len(body)))
                if position:
                    self.send_header("Content-Range", position)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.handle_error = lambda *_: None  # connessioni chiuse dal player, per esempio dopo un salto
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def video_folder(self, case: Case) -> str:
        voice, _, codec = (case.included or "").partition(":")
        return self.media.stream(case.video, voice or None, codec or "aac", case.clock, case.picture)

    def video_master(self, case: Case) -> str:
        lines = ["#EXTM3U"]
        for voice, language, name in case.separate:
            folder = self.media.stream(voice=voice, clock=case.clock)
            lines.append(rendition("AUDIO", language, name, f"media/{folder}/index.m3u8", voice == case.separate[0][0]))
        for index, (language, name, how) in enumerate(case.subtitles):
            file = "file.vtt" if how == "vtt" else "index.m3u8"
            lines.append(rendition("SUBTITLES", language, name, f"sub/{index}-{how}/{file}"))
        groups = ',AUDIO="audio"' if case.separate else ""
        groups += ',SUBTITLES="subtitles"' if case.subtitles else ""
        groups += f',CODECS="{case.line or CODECS[case.picture]},mp4a.40.2"' if case.declared else ""
        return "\n".join([*lines, f"#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1920x1080{groups}",
                          f"media/{self.video_folder(case)}/index.m3u8", ""])

    def audio_master(self, case: Case) -> str:
        lines = ["#EXTM3U"]
        for voice, language, name in case.italian_others:
            lines.append(rendition("AUDIO", language, name, f"media/{self.media.stream(voice=voice)}/index.m3u8"))
        folder = self.media.stream(voice="ita", codec=case.italian)
        lines.append(rendition("AUDIO", "ita", "Italian", f"media/{folder}/index.m3u8", True))
        lines.append(rendition("SUBTITLES", "ita", "Italian [CC]", "sub/9-playlist/index.m3u8"))
        return "\n".join([*lines, f'#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=1280x720,AUDIO="audio",'
                          f'SUBTITLES="subtitles",CODECS="avc1.64001f,{CODECS[case.italian]}"',
                          f"media/{self.media.stream('ts')}/index.m3u8", ""])

    def subtitle(self, how: str, file: str) -> tuple:
        if how == "502":
            return 502, b"Bad Gateway", "html"
        if how == "html":            # una pagina al posto della playlist
            return 200, b"<html><!-- errore --><body>Not found</body></html>", "html"
        if how in ("vtt", "srt"):    # il file, senza playlist
            return 200, VTT if how == "vtt" else SRT, how
        if file.endswith(".vtt") and how == "late":  # la playlist c'è, il contenuto no
            return 502, b"Bad Gateway", "html"
        if file.endswith(".vtt"):
            return 200, VTT, "vtt"
        segment = "" if how == "empty" else f"#EXTINF:{SECONDS}.0,\nfile.vtt\n"
        return 200, (f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{SECONDS}\n#EXT-X-PLAYLIST-TYPE:VOD\n"
                     f"{segment}#EXT-X-ENDLIST\n").encode(), "m3u8"

    def fault(self, case: Case, path: str) -> bool:
        """flaky: un pezzo su due risponde 500 alla prima richiesta. broken, ruined: alcuni rispondono sempre 500."""
        number = re.search(r"/s(\d+)\.", path)
        if not case.fault or not number:
            return False
        first = path not in self.asked
        self.asked.add(path)
        lost = {"broken": {2}, "ruined": {1, 2, 4, 6}}.get(case.fault)
        return int(number[1]) in lost if lost else first and int(number[1]) % 2 == 0

    def answer(self, path: str) -> tuple:
        name, _, rest = path.lstrip("/").partition("/")
        case = self.cases.get(name)
        if case is None:
            return 404, b"", "html"
        if rest in ("video.m3u8", "audio.m3u8"):
            text = self.video_master(case) if rest == "video.m3u8" else self.audio_master(case)
            return 200, text.encode(), "m3u8"
        kind, _, rest = rest.partition("/")
        if kind == "sub":
            folder, _, file = rest.partition("/")
            return self.subtitle(folder.split("-", 1)[1], file)
        if kind != "media" or ".." in rest:
            return 404, b"", "html"
        if rest.startswith("ita-"):
            time.sleep(case.delay / 1000)
            if self.fault(case, path):
                return 500, b"Internal Server Error", "html"
        return 200, (self.media.root / rest).read_bytes(), rest.rsplit(".", 1)[1]

    def link(self, case: Case) -> dict:
        """Quello che JanuSync mette nel link DUAL."""
        self.video_folder(case)  # si crea adesso: l'HEVC su un Mac lento fa aspettare troppo, ed EasyProxy rinuncia
        return {
            "video": {"d": f"{self.url}/{case.name}/video.m3u8", "subtitles": [
                {"url": f"{self.url}/{case.name}/sub/{index}-{how}/file.srt", "language": language, "name": name}
                for index, (language, name, how) in enumerate(case.external, 20)]},
            "audio": {"d": f"{self.url}/{case.name}/audio.m3u8"},
            "audio_lang": "ita", "resolution": 1080, "media_key": case.name, "original_lang": case.original_lang,
        }
