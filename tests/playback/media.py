"""Filmati generati con ffmpeg: immagini di prova e, al posto delle voci, un tono per lingua.

Ogni 4 secondi lo schermo diventa bianco e la voce tace, nello stesso istante: così si misura il sincrono.
"""
import os
import pathlib
import shutil
import subprocess
import threading

SECONDS = 32
MARK = "between(mod(t\\,4)\\,2\\,2.25)"
VOICES = {"ita": 1200, "eng": 300, "spa": 700, "kor": 2100}  # Hz, nessuna multipla di un'altra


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

    def _picture(self, codec: str = "h264") -> pathlib.Path:
        # Apple vuole l'HEVC con il nome "hvc1", e ffmpeg di suo scrive "hev1". Con le immagini B, scritto da ffmpeg in fMP4,
        # Safari non lo apre nemmeno senza EasyProxy: l'esempio di Apple invece sì
        encoder = ["libx264"] if codec == "h264" else ["libx265", "-tag:v", "hvc1", "-x265-params", "log-level=error:bframes=0" + (":colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1:repeat-headers=0:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):max-cll=1000,400" if codec == "pq" else "")] + (["-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc"] if codec == "pq" else [])
        return self._once("picture" if codec == "h264" else f"picture-{codec}", lambda out: ffmpeg(
            "-f", "lavfi", "-i", f"testsrc2=s=1280x720:r=24:d={SECONDS},drawbox=color=white:t=fill:enable='{MARK}'", "-c:v", *encoder, "-preset", "veryfast",
            "-pix_fmt", "yuv420p" if codec in ("h264", "hevc") else "yuv420p10le", "-g", 96, "-keyint_min", 96, "-sc_threshold", 0, out / "v.mp4")) / "v.mp4"

    def reference(self) -> pathlib.Path:
        """Un solo file con immagini e voce italiana: il sincrono giusto, per tarare la misura."""
        return self._once("reference", lambda out: ffmpeg(
            "-i", self._picture(), "-f", "lavfi", "-i", f"sine={VOICES['ita']}:r=48000:d={SECONDS},volume=0:enable='{MARK}'",
            "-map", 0, "-map", 1, "-c:v", "copy", "-c:a", "aac", "-ac", 2, "-movflags", "+faststart", out / "film.mp4")) / "film.mp4"

    def stream(self, video: str | None = None, voice: str | None = None, codec: str = "aac",
               clock: float = 0.0, picture: str = "h264") -> str:
        """Una playlist con il video (fmp4 o ts), una voce, o tutti e due. Restituisce la cartella."""
        name = "-".join(filter(None, (video, picture != "h264" and picture, voice, voice and codec, clock and f"{clock:g}s")))

        def build(out):
            inputs = ["-i", self._picture(picture)] if video else []
            inputs += ["-f", "lavfi", "-i", f"sine={VOICES[voice]}:r=48000:d={SECONDS},volume=0:enable='{MARK}'"] if voice else []
            maps = [part for index in range(bool(video) + bool(voice)) for part in ("-map", index)]
            audio = ["-c:a", codec, "-b:a", "160k", "-ac", 2] if voice else []
            kind, extra = ("m4s", ["-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4"]) \
                if video == "fmp4" else ("ts", [])
            # Il video comincia due immagini dopo lo zero (le immagini B): una voce da sola,
            # e l'HEVC che non le ha, devono fare lo stesso: altrimenti la fonte sarebbe già fuori sincrono
            late = ["-output_ts_offset", f"{clock or (0 if video and picture == "h264" else 2 / 24):.6f}"]
            ffmpeg(*inputs, *maps, *(["-c:v", "copy"] if video else []), *(["-tag:v", "hvc1"] if picture != "h264" and video == "fmp4" else []), *audio, "-muxdelay", 0, "-muxpreload", 0, *late,
                   "-f", "hls", "-hls_time", 4,
                   "-hls_playlist_type", "vod", "-hls_list_size", 0, *extra,
                   "-hls_segment_filename", out / f"s%d.{kind}", out / "index.m3u8")

        self._once(name, build)
        return name
