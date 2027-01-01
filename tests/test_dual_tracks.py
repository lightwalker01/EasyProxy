"""Separazione di immagini e audio: le forme che ffmpeg non genera. Quelle comuni sono in tests/playback."""
import pytest

from services.dual.tracks import SplitError, _crc, boxes, mp4_start, split, splitter, ts_start, ts_tracks

PICTURE, SOUND = [b"IMMAGINE-1", b"IMM-2"], [b"voce1", b"v2"]


def box(kind, *parts):
    return (8 + sum(map(len, parts))).to_bytes(4, "big") + kind + b"".join(parts)


def number(value, size=4):
    return value.to_bytes(size, "big")


def fragment(track, samples, offset, *, base=None, sizes=True):
    """Un traf; `base` mette la posizione assoluta, `sizes=False` la dimensione comune nell'intestazione."""
    flags = (1 if base is not None else 0x020000) | (0 if sizes else 0x10)
    header = number(flags) + number(track) + (number(base, 8) if base is not None else b"")
    header += b"" if sizes else number(len(samples[0]))
    run = number(0x201 if sizes else 0x001) + number(len(samples)) + number(offset)
    return box(b"traf", box(b"tfhd", header), box(b"tfdt", number(0), number(7)),
               box(b"trun", run, *(number(len(sample)) for sample in samples if sizes)))


def segment(build, large=False):
    """moof e mdat; `build` riceve la posizione dei campioni, che dipende dalla lunghezza del moof."""
    header = 16 if large else 8
    moof = box(b"moof", *build(0))
    moof = box(b"moof", *build(len(moof) + header))
    data = b"".join((*PICTURE, *SOUND))
    size = number(1) + b"mdat" + number(16 + len(data), 8) if large else number(8 + len(data)) + b"mdat"
    return moof + size + data


def samples(data):
    """Campioni che un player troverebbe, seguendo le posizioni scritte nel pezzo."""
    found = []
    for kind, start, payload, end in boxes(data):
        if kind != b"moof":
            continue
        for _, _, inside, stop in (item for item in boxes(data, payload, end) if item[0] == b"traf"):
            info = {name: at for name, _, at, _ in boxes(data, inside, stop)}
            default = int.from_bytes(data[info[b"tfhd"] + 8:info[b"tfhd"] + 12], "big")
            at = info[b"trun"]
            flags, count, position = (int.from_bytes(data[at + n:at + n + 4], "big") for n in (0, 4, 8))
            position += start
            for index in range(count):
                size = int.from_bytes(data[at + 12 + 4 * index:at + 16 + 4 * index], "big") if flags & 0x200 else default
                found.append(data[position:position + size])
                position += size
    return found


LENGTH = len(b"".join(PICTURE))
SHAPES = {
    "common": segment(lambda at: [fragment(1, PICTURE, at), fragment(2, SOUND, at + LENGTH)]),
    "sound-first": segment(lambda at: [fragment(2, SOUND, at + LENGTH), fragment(1, PICTURE, at)]),
    "absolute": segment(lambda at: [fragment(1, PICTURE, at, base=0), fragment(2, SOUND, LENGTH, base=at)]),
    "large-mdat": segment(lambda at: [fragment(1, PICTURE, at), fragment(2, SOUND, at + LENGTH)], large=True),
}


@pytest.mark.parametrize("name", SHAPES)
@pytest.mark.parametrize("step", [1, 5, 1000])
def test_fmp4_shapes(name, step):
    data = box(b"styp", b"msdh") + SHAPES[name] if name != "absolute" else SHAPES[name]
    for track, wanted in (("1", PICTURE), ("2", SOUND)):
        worker = splitter(track)
        out = b"".join(worker.feed(data[at:at + step]) for at in range(0, len(data), step)) + worker.finish()
        assert samples(out) == wanted
        assert out.count(b"mdat") == 1 and not any(sample in out for sample in {*PICTURE, *SOUND} - set(wanted))


def test_fmp4_many_fragments_and_one_size_for_all():
    one = segment(lambda at: [fragment(1, [PICTURE[0]], at, sizes=False), fragment(2, [SOUND[0]], at + LENGTH)])
    # Le posizioni contano dall'inizio di ogni moof: due di fila restano valide
    assert samples(split(one + box(b"sidx", bytes(24)) + one, "1")) == [PICTURE[0]] * 2
    assert b"sidx" not in split(one + box(b"sidx", bytes(24)), "1")


@pytest.mark.parametrize("data", [
    SHAPES["common"][:-3], SHAPES["common"][:40], segment(lambda at: [fragment(1, PICTURE, at + 9000)]), b"\0\0\0\2moof" * 3,
])
def test_broken_fmp4_is_never_passed_off_as_good(data):
    with pytest.raises(SplitError):
        split(data, "1")


def packet(pid, payload, *, start=False, clock=None, counter=0):
    if clock is None and len(payload) == 184:
        return bytes([0x47, start << 6 | pid >> 8, pid & 255, 0x10 | counter]) + payload
    field = bytes([0x10]) + clock if clock else b"\0"
    field = field.ljust(183 - len(payload), b"\xff")
    return bytes([0x47, start << 6 | pid >> 8, pid & 255, 0x30 | counter, len(field)]) + field + payload


def table(kind, body):
    body = bytes([kind]) + (0xb000 | len(body) + 4).to_bytes(2, "big") + body
    return (b"\0" + body + number(_crc(body))).ljust(184, b"\xff")


CLOCK = bytes(range(6))
ENGLISH = bytes([0x0a, 4]) + b"eng\0"
TS = b"".join((
    packet(0, table(0, b"\0\1\xc1\0\0" + b"\0\1\xe1\0"), start=True),
    packet(0x100, table(2, b"\0\1\xc1\0\0\xe1\2\xf0\0" + b"\x1b\xe1\1\xf0\0" + b"\x0f\xe1\2\xf0\6" + ENGLISH
                        + b"\x15\xe1\3\xf0\0"), start=True),
    packet(0x101, b"V" * 184, start=True), packet(0x102, b"A" * 100, start=True, clock=CLOCK),
    packet(0x103, b"I" * 184), packet(0x101, b"W" * 184, counter=1), packet(0x102, b"B" * 184, counter=1),
))


def packets(data):
    return [data[at:at + 188] for at in range(0, len(data), 188)]


@pytest.mark.parametrize("step", [1, 190, 5000])
def test_mpegts(step):
    worker = splitter("video")
    out = packets(b"".join(worker.feed(TS[at:at + step]) for at in range(0, len(TS), step)) + worker.finish())
    source = packets(TS)
    assert [out[2], out[4], out[5]] == [source[2], source[4], source[5]] and len(out) == 6
    # L'orologio viaggiava con l'audio: resta, da solo
    assert out[3][3] & 0x30 == 0x20 and CLOCK in out[3] and b"A" not in out[3]
    section = out[1][5:5 + 3 + int.from_bytes(out[1][6:8], "big") % 4096]
    assert _crc(section) == 0 and b"\x0f\xe1\2" not in section and b"\x1b\xe1\1" in section

    sound = packets(split(TS, "audio"))
    assert sound[2:] == [source[3], source[6]] and b"\x0f\xe1\2" in sound[1] and b"\x1b\xe1\1" not in sound[1]


def test_mpegts_contents():
    assert [tuple(track) for track in ts_tracks(TS[:1000])] == [("video", "video", "", ""), ("audio", "audio", "mp4a.40.2", "eng")]
    for broken in (TS[:188], b"<html>" * 100):
        with pytest.raises(SplitError):
            ts_tracks(broken)


@pytest.mark.parametrize("selector", ["0", "-1", "altro", "1e3", "99999999999"])
def test_invalid_track(selector):
    with pytest.raises(ValueError):
        splitter(selector)


@pytest.mark.parametrize("edits, wanted", [
    ([], 2.0),                         # 1,5 s più il ritardo della prima immagine
    ([(0, 24000)], 1.5),               # l'intestazione salta quel ritardo
    ([(100, -1), (0, 24000)], 1.6),    # e mette una pausa di un decimo
])
def test_start_of_an_fmp4_video(edits, wanted):
    clock = lambda name, rate: box(name, bytes(12), number(rate), bytes(8))
    table = box(b"elst", bytes(4), number(len(edits)), *(
        number(length) + skipped.to_bytes(4, "big", signed=True) + number(0x10000) for length, skipped in edits))
    header = box(b"moov", clock(b"mvhd", 1000), box(
        b"trak", box(b"tkhd", bytes(12), number(1), bytes(68)), box(b"edts", table),
        box(b"mdia", clock(b"mdhd", 48000), box(b"hdlr", bytes(8), b"vide", bytes(12)))))
    run = number(0xa01) + number(1) + number(0) + number(5) + number(24000)
    first = box(b"moof", box(b"traf", box(b"tfhd", number(0x020000), number(1)), box(b"tfdt", number(0), number(72000)),
                             box(b"trun", run)))
    assert mp4_start(header, box(b"styp", b"msdh") + first + b"\0\0") == pytest.approx(wanted)
    with pytest.raises(SplitError):
        mp4_start(header, first[:40])


def test_start_of_an_mpegts_video():
    def stamp(pid, ticks):
        pts = bytes([0x21 | ticks >> 29 & 14, ticks >> 22 & 255, ticks >> 14 & 255 | 1, ticks >> 7 & 255, ticks << 1 & 255 | 1])
        return packet(pid, b"\0\0\1\xe0\0\0\x80\x80\5" + pts + bytes(20), start=True)

    tables = TS[:376]
    assert ts_start(tables + stamp(0x101, 133500) + stamp(0x102, 131580)) == pytest.approx(1.462)
    assert ts_start(tables + stamp(0x101, 2 ** 33 - 90)) == pytest.approx((2 ** 33 - 90) / 90000)
    assert ts_start(tables) == 0
