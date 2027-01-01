"""One track out of a video segment that carries picture and sound together.

Players disagree on a film whose video segments also contain the original audio
while another audio is offered apart: hls.js stops on fMP4, or starts with the
wrong voice on MPEG-TS. A video-only and an audio-only stream work everywhere.

Samples are copied as they are and timestamps do not change: only the packaging
does. Segments are converted while they arrive, without waiting for the end and
without keeping them in memory.
"""
from __future__ import annotations

from typing import Iterator, NamedTuple

PICTURE, SOUND = "video", "audio"


class Track(NamedTuple):
    kind: str
    selector: str  # what `splitter` wants to keep this track
    codec: str
    language: str


class SplitError(ValueError):
    """The segment cannot be separated."""


def splitter(selector: str) -> "Mp4Splitter | TsSplitter":
    """`selector`: the number of an fMP4 track, or "video"/"audio" for MPEG-TS."""
    if selector in (PICTURE, SOUND):
        return TsSplitter(selector)
    if selector.isascii() and selector.isdigit() and 0 < int(selector) <= 0xffffffff:
        return Mp4Splitter(int(selector))
    raise ValueError("invalid DUAL track")


def split(data: bytes, selector: str) -> bytes:
    """A whole segment at once."""
    worker = splitter(selector)
    return worker.feed(data) + worker.finish()


# --- fMP4 -------------------------------------------------------------------

def _u32(data, at: int) -> int:
    return int.from_bytes(data[at:at + 4], "big")


def boxes(data, start: int = 0, end: int | None = None) -> Iterator[tuple[bytes, int, int, int]]:
    """(kind, start, payload, end) of every box."""
    end = len(data) if end is None else end
    while start < end:
        size, header = _u32(data, start), 8
        if size == 1:
            size, header = int.from_bytes(data[start + 8:start + 16], "big"), 16
        elif size == 0:
            size = end - start
        if size < header or start + size > end:
            raise SplitError("invalid MP4 box")
        yield bytes(data[start + 4:start + 8]), start, start + header, start + size
        start += size


def _box(kind: bytes, *parts) -> bytes:
    return b"".join(((8 + sum(map(len, parts))).to_bytes(4, "big"), kind, *parts))


def _find(data, span: tuple[int, int], *path: bytes) -> tuple[int, int]:
    """Payload of the first box along `path`; an empty span when it is missing."""
    for name in path:
        span = next(((payload, end) for kind, _, payload, end in boxes(data, *span) if kind == name), (span[1], span[1]))
    return span


def _track_id(data, start: int, end: int) -> int:
    header, limit = _find(data, (start, end), b"tkhd")
    if header == limit:
        raise SplitError("track without header")
    return _u32(data, header + (20 if data[header] == 1 else 12))


def mp4_tracks(init: bytes) -> list[Track]:
    """Every picture and sound track of an fMP4 init segment."""
    tracks = []
    for kind, _, start, end in boxes(init, *_find(init, (0, len(init)), b"moov")):
        if kind != b"trak":
            continue
        media = _find(init, (start, end), b"mdia")
        handler, _ = _find(init, media, b"hdlr")
        name = {b"vide": PICTURE, b"soun": SOUND}.get(init[handler + 8:handler + 12])
        if not name:
            continue
        entry, _ = _find(init, media, b"minf", b"stbl", b"stsd")
        codec = init[entry + 12:entry + 16].decode("latin-1")
        if codec in ("encv", "enca"):
            raise SplitError("encrypted video")
        header, limit = _find(init, media, b"mdhd")
        offset = header + (32 if header < limit and init[header] == 1 else 20)
        packed = int.from_bytes(init[offset:offset + 2], "big")
        language = "".join(chr((packed >> shift & 31) + 96) for shift in (10, 5, 0))
        known = language.isalpha() and language.isascii() and language != "und"
        tracks.append(Track(name, str(_track_id(init, start, end)),
                            "mp4a.40.2" if codec == "mp4a" else codec, language if known else ""))
    return tracks


class Mp4Splitter:
    def __init__(self, track: int):
        self.track = track
        self.buffer = bytearray()
        self.position = 0                            # of buffer[0] inside the segment
        self.wanted: list[tuple[int, int]] = []      # samples still to copy, in order
        self.skip = 0                                # where the current mdat ends

    def feed(self, chunk: bytes) -> bytes:
        self.buffer += chunk
        out: list[bytes] = []
        while self._step(out):
            pass
        return b"".join(out)

    def finish(self) -> bytes:
        if self.buffer or self.wanted or self.position < self.skip:
            raise SplitError("truncated fMP4 segment")
        return b""

    def _drop(self, size: int) -> None:
        del self.buffer[:size]
        self.position += size

    def _step(self, out: list[bytes]) -> bool:
        if self.position < self.skip:
            return self._copy_samples(out)
        if len(self.buffer) < 16 and not (len(self.buffer) >= 8 and _u32(self.buffer, 0) != 1):
            return False
        size, header = _u32(self.buffer, 0), 8
        kind = bytes(self.buffer[4:8])
        if size == 1:
            size, header = int.from_bytes(self.buffer[8:16], "big"), 16
        if size < header:
            raise SplitError("invalid MP4 box")
        if kind == b"mdat":
            self.skip = self.position + size
            self._drop(header)
            return True
        if len(self.buffer) < size:
            return False
        box = bytes(self.buffer[:size])
        if kind == b"moov":
            out.append(self._init(box, header))
        elif kind == b"moof":
            if self.wanted:
                raise SplitError("samples outside the segment")
            out.append(self._fragment(box, header))
        elif kind not in (b"sidx", b"ssix", b"mfra"):  # positions that are no longer valid
            out.append(box)
        self._drop(size)
        return True

    def _copy_samples(self, out: list[bytes]) -> bool:
        if not self.buffer:
            return False
        end = min(self.position + len(self.buffer), self.skip)
        while self.wanted and self.wanted[0][0] < end:
            first, last = self.wanted[0]
            if first < self.position:
                raise SplitError("samples outside the segment")
            stop = min(last, end)
            out.append(bytes(self.buffer[first - self.position:stop - self.position]))
            if stop < last:
                self.wanted[0] = (stop, last)
                break
            self.wanted.pop(0)
        self._drop(end - self.position)
        return True

    def _init(self, box: bytes, header: int) -> bytes:
        parts = []
        for kind, start, payload, end in boxes(box, header):
            if kind == b"trak" and _track_id(box, payload, end) != self.track:
                continue
            if kind == b"mvex":
                parts.append(_box(kind, *(box[first:last] for name, first, inside, last in boxes(box, payload, end)
                                          if name != b"trex" or _u32(box, inside + 4) == self.track)))
                continue
            parts.append(box[start:end])
        return _box(b"moov", *parts)

    def _fragment(self, box: bytes, header: int) -> bytes:
        """The new moof and the header of its mdat; the samples to copy go in `wanted`."""
        children, runs, size = [], [], 8
        for index, (kind, start, payload, end) in enumerate(boxes(box, header)):
            child = box[start:end]
            if kind == b"traf":
                info, _ = _find(box, (payload, end), b"tfhd")
                if _u32(box, info + 4) != self.track:
                    continue
                child, found = self._traf(box, payload, end, first=not any(c[4:8] == b"traf" for c in children))
                runs += [(size + at, begin, stop) for at, begin, stop in found]
            children.append(child)
            size += len(child)
        if not runs:
            return b""  # this fragment has nothing of the wanted track
        out = bytearray(_box(b"moof", *children))
        target = len(out) + 8
        for at, begin, stop in sorted(runs, key=lambda run: run[1]):
            if self.wanted and begin < self.wanted[-1][1]:
                raise SplitError("overlapping samples")
            out[at:at + 4] = target.to_bytes(4, "big")
            self.wanted.append((begin, stop))
            target += stop - begin
        return bytes(out) + (target - len(out)).to_bytes(4, "big") + b"mdat"

    def _traf(self, box: bytes, payload: int, end: int, first: bool) -> tuple[bytes, list[tuple[int, int, int]]]:
        """A track fragment counted from its moof, and its runs: (where the offset is written, first, last byte)."""
        parts, runs, size = [], [], 8
        base = position = self.position
        default = None
        for kind, start, inside, stop in boxes(box, payload, end):
            child = box[start:stop]
            if kind == b"tfhd":
                flags, at = _u32(box, inside) & 0xffffff, inside + 8
                fields = box[at:stop]
                if flags & 1:  # absolute base: no longer needed
                    base, fields, at = int.from_bytes(box[at:at + 8], "big"), fields[8:], at + 8
                elif not flags & 0x020000 and not first:
                    raise SplitError("fragment counted from another track")
                at += 4 * bool(flags & 2) + 4 * bool(flags & 8)
                default = _u32(box, at) if flags & 0x10 else None
                flags = flags & ~1 | 0x020000
                child = _box(kind, box[inside:inside + 1], flags.to_bytes(3, "big"), box[inside + 4:inside + 8], fields)
                position = base
            elif kind == b"trun":
                flags, count, at = _u32(box, inside) & 0xffffff, _u32(box, inside + 4), inside + 8
                fields = box[at:stop]
                if flags & 1:
                    position = base + int.from_bytes(box[at:at + 4], "big", signed=True)
                    fields, at = fields[4:], at + 4
                at += 4 * bool(flags & 4)
                length = self._run_length(box, flags, count, at, stop, default)
                runs.append((size + 16, position, position + length))
                position += length
                child = _box(kind, box[inside:inside + 1], (flags | 1).to_bytes(3, "big"), box[inside + 4:inside + 8],
                             bytes(4), fields)
            parts.append(child)
            size += len(child)
        return _box(b"traf", *parts), runs

    def _run_length(self, box: bytes, flags: int, count: int, at: int, stop: int, default: int | None) -> int:
        if not flags & 0x200:
            if default is None:
                raise SplitError("unknown sample size")
            return default * count
        step = 4 * sum(bool(flags & bit) for bit in (0x100, 0x200, 0x400, 0x800))
        if at + step * count > stop:
            raise SplitError("truncated run")
        return sum(_u32(box, at + 4 * bool(flags & 0x100) + step * index) for index in range(count))


# --- MPEG-TS ----------------------------------------------------------------

PACKET = 188
_TS_PICTURE = {0x01, 0x02, 0x10, 0x1b, 0x24, 0x33}
_TS_SOUND = {0x03: "mp4a.40.34", 0x04: "mp4a.40.34", 0x0f: "mp4a.40.2", 0x11: "mp4a.40.2", 0x81: "ac-3", 0x87: "ec-3"}


def _crc(data: bytes) -> int:
    crc = 0xffffffff
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = (crc << 1 ^ (0x04c11db7 if crc & 0x80000000 else 0)) & 0xffffffff
    return crc


class _Stream(NamedTuple):
    pid: int
    kind: str
    codec: str
    language: str
    entry: bytes


def _streams(section: bytes) -> tuple[int, list[_Stream]]:
    """Where the list begins in a programme map, and what it lists."""
    if len(section) < 16 or section[0] != 2:
        raise SplitError("invalid programme map")
    at = start = 12 + (int.from_bytes(section[10:12], "big") & 0xfff)
    found = []
    while at + 5 <= len(section) - 4:
        size = 5 + (int.from_bytes(section[at + 3:at + 5], "big") & 0xfff)
        entry = section[at:at + size]
        tags, offset = {}, 5
        while offset + 2 <= len(entry):
            tags[entry[offset]] = entry[offset + 2:offset + 2 + entry[offset + 1]]
            offset += 2 + entry[offset + 1]
        codec = _TS_SOUND.get(entry[0], "")
        if entry[0] == 6:  # DVB keeps Dolby among the private streams
            codec = "ac-3" if 0x6a in tags else "ec-3" if 0x7a in tags else ""
        kind = PICTURE if entry[0] in _TS_PICTURE else SOUND if codec else ""
        language = tags.get(0x0a, b"")[:3].decode("latin-1").lower()
        found.append(_Stream(int.from_bytes(entry[1:3], "big") & 0x1fff, kind, codec,
                             language if language.isalpha() and language != "und" else "", entry))
        at += size
    return start, found


class TsSplitter:
    def __init__(self, keep: str):
        self.keep = keep
        self.buffer = b""
        self.map_pid = self.clock_pid = -1
        self.dropped: frozenset[int] = frozenset()
        self.streams: list[_Stream] = []

    def feed(self, chunk: bytes) -> bytes:
        data = self.buffer + chunk
        out: list[bytes] = []
        kept = 0  # start of the packets to copy as they are
        whole = len(data) - len(data) % PACKET
        for at in range(0, whole, PACKET):
            if data[at] != 0x47:
                raise SplitError("lost MPEG-TS alignment")
            pid = (data[at + 1] & 0x1f) << 8 | data[at + 2]
            if pid in self.dropped:
                replacement = self._clock(data[at:at + PACKET]) if pid == self.clock_pid else b""
            elif pid == 0 or pid == self.map_pid:
                replacement = self._table(data[at:at + PACKET], pid)
            else:
                continue
            out += (data[kept:at], replacement)
            kept = at + PACKET
        out.append(data[kept:whole])
        self.buffer = data[whole:]
        return b"".join(out)

    def finish(self) -> bytes:
        if self.buffer or self.map_pid < 0:
            raise SplitError("truncated MPEG-TS segment")
        return b""

    def _table(self, packet: bytes, pid: int) -> bytes:
        start = 4 + (1 + packet[4] if packet[3] & 0x20 else 0)
        if not packet[1] & 0x40 or not packet[3] & 0x10 or start >= PACKET:
            return packet
        start += 1 + packet[start]
        size = 3 + (int.from_bytes(packet[start + 1:start + 3], "big") & 0xfff)
        section = packet[start:start + size]
        if start + size > PACKET or len(section) < 12:
            raise SplitError("table longer than a packet")
        if pid == 0:
            programmes = (section[at:at + 4] for at in range(8, len(section) - 4, 4))
            self.map_pid = next(((item[2] & 0x1f) << 8 | item[3] for item in programmes if item[:2] != b"\0\0"), -1)
            return packet
        first, self.streams = _streams(section)
        sounds = [stream for stream in self.streams if stream.kind == SOUND]
        kept = [stream for stream in self.streams if stream.kind != SOUND] if self.keep == PICTURE else sounds[:1]
        self.dropped = frozenset(stream.pid for stream in self.streams if stream not in kept)
        self.clock_pid = int.from_bytes(section[8:10], "big") & 0x1fff
        if not self.dropped:
            return packet
        body = section[3:first] + b"".join(stream.entry for stream in kept)
        body = section[:1] + (0xb000 | len(body) + 4).to_bytes(2, "big") + body
        body += _crc(body).to_bytes(4, "big")
        return packet[:start] + body + b"\xff" * (PACKET - start - len(body))

    @staticmethod
    def _clock(packet: bytes) -> bytes:
        """The clock travels with a dropped track: a packet with the clock alone."""
        if not packet[3] & 0x20 or not packet[4] or not packet[5] & 0x10:
            return b""
        # Adaptation field only: the packet counter must not advance
        head = packet[:1] + bytes([packet[1] & 0xbf]) + packet[2:3] + bytes([packet[3] & 0x0f | 0x20])
        return (head + bytes([PACKET - 5, packet[5] & 0x90]) + packet[6:12]).ljust(PACKET, b"\xff")


def ts_tracks(start: bytes) -> list[Track]:
    """What an MPEG-TS segment carries, from its first packets."""
    reader = TsSplitter(PICTURE)
    for at in range(0, len(start) - PACKET + 1, PACKET):
        reader.feed(start[at:at + PACKET])
        if reader.streams:
            break
    else:
        raise SplitError("no programme map")
    picture = [Track(PICTURE, PICTURE, "", "") for stream in reader.streams if stream.kind == PICTURE]
    sound = [Track(SOUND, SOUND, stream.codec, stream.language) for stream in reader.streams if stream.kind == SOUND]
    return picture[:1] + sound[:1]


__all__ = ["PICTURE", "SOUND", "SplitError", "Track", "boxes", "mp4_tracks", "split", "splitter", "ts_tracks"]
