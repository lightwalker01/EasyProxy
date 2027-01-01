"""Filmati generati con ffmpeg: immagini di prova e, al posto delle voci, un tono per lingua."""
import os
import pathlib
import shutil
import subprocess
import threading

SECONDS = 32
VOICES = {"ita": 1200, "eng": 300, "spa": 700, "kor": 2100}  # Hz, nessuna multipla di un'altra
CODECS = {"aac": "mp4a.40.2", "ac3": "ac-3", "eac3": "ec-3"}


def ffmpeg(*arguments) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, arguments)], check=True)


class Media:
    """Crea ogni flusso la prima volta che serve e lo conserva in `root`."""

    def __init__(self, root: pathlib.Path):
        self.root, self.lock = root, threading.RLock()
        root.mkdir(parents=True, exist_ok=True)

    def _once(self, name: str, build) -> pathlib.Path:
        target = self.root / name
        with self.lock:
            if not target.exists():
                # Più processi insieme: ognuno costruisce la sua copia, la prima che finisce resta.
                draft = self.root / f"{name}.{os.getpid()}"
                shutil.rmtree(draft, ignore_errors=True)
                draft.mkdir()
                build(draft)
                try:
                    draft.rename(target)
                except OSError:
                    shutil.rmtree(draft)
        return target

    def _picture(self) -> pathlib.Path:
        return self._once("picture", lambda out: ffmpeg(
            "-f", "lavfi", "-i", f"testsrc2=s=1280x720:r=24:d={SECONDS}", "-c:v", "libx264", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-g", 96, "-keyint_min", 96, "-sc_threshold", 0, out / "v.mp4")) / "v.mp4"

    def stream(self, video: str | None = None, voice: str | None = None, codec: str = "aac") -> str:
        """Una playlist con il video (fmp4 o ts), una voce, o tutti e due. Restituisce la cartella."""
        name = "-".join(filter(None, (video, voice, voice and codec)))

        def build(out):
            inputs = ["-i", self._picture()] if video else []
            inputs += ["-f", "lavfi", "-i", f"sine={VOICES[voice]}:r=48000:d={SECONDS}"] if voice else []
            maps = [part for index in range(bool(video) + bool(voice)) for part in ("-map", index)]
            audio = ["-c:a", codec, "-b:a", "160k", "-ac", 2] if voice else []
            kind, extra = ("m4s", ["-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4"]) \
                if video == "fmp4" else ("ts", [])
            ffmpeg(*inputs, *maps, *(["-c:v", "copy"] if video else []), *audio, "-f", "hls", "-hls_time", 4,
                   "-hls_playlist_type", "vod", "-hls_list_size", 0, *extra,
                   "-hls_segment_filename", out / f"s%d.{kind}", out / "index.m3u8")

        self._once(name, build)
        return name
