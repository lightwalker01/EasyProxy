"""DUAL: archivio locale delle misure, riserva in sola lettura, misure fallite."""
import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from services import proxy_dual
from services.dual import offsets
from services.dual.offsets import OffsetStore
from tests.test_dual_subtitles import LANGUAGES, Source, build

GOOD = {"status": "ok", "offset": 1.5, "rate": 1.0, "reference_matches_video": True}
BAD = {"status": "incompatible", "message": "no match"}


def pair(audio="a", resolution=1080):
    fields = {"media_key": "film", "resolution": resolution, "video_fingerprint": "video", "audio_fingerprint": audio}
    return {**fields, "cache_key": OffsetStore.key("film", resolution, "video", audio), "token": "segreto"}


def run(scenario):
    return asyncio.run(scenario())


def test_measures_survive_a_restart_and_stay_apart(tmp_path):
    async def scenario():
        await OffsetStore(tmp_path / "dual/offsets.db", "").report(pair(), GOOD)
        store = OffsetStore(tmp_path / "dual/offsets.db", "")
        assert (await store.lookup(pair()))["details"] == GOOD
        assert await store.lookup(pair("altro audio")) is None
        assert await store.lookup(pair(resolution=2160)) is None
        # Senza sapere l'audio vale la misura migliore di quel video, anche con i nomi di Toast.
        await store.report(pair("altro audio"), BAD)
        assert (await store.cache_status({"mediaKey": "film", "resolution": "1080", "videoFingerprint": "video"}))["status"] == "ok"
        assert await store.cache_status({"media_key": "film", "resolution": 720, "video_fingerprint": "video"}) is None
        # Una misura riuscita prende il posto di quella fallita.
        await store.report(pair("altro audio"), GOOD)
        assert (await store.lookup(pair("altro audio")))["status"] == "ok"

    run(scenario)
    assert b"segreto" not in (tmp_path / "dual/offsets.db").read_bytes()


def test_unusable_archive_does_not_stop_the_film(tmp_path):
    (tmp_path / "offsets.db").write_bytes(b"non un archivio" * 100)
    (tmp_path / "file").write_text("")

    async def scenario():
        for path in (tmp_path / "offsets.db", tmp_path / "file/offsets.db"):
            store = OffsetStore(path, "")
            await store.report(pair(), GOOD)
            assert await store.lookup(pair()) is None

    run(scenario)


def test_reserve_only_reads_and_is_asked_once(tmp_path):
    asked = []

    async def answer(request):
        asked.append((request.path, await request.json()))
        if asked[-1][1]["audio_fingerprint"] == "guasto":
            return web.Response(status=500)
        found = asked[-1][1]["audio_fingerprint"] == "a"
        return web.json_response({"offset": {"status": "ok", "details": GOOD} if found else None})

    async def scenario():
        app = web.Application()
        app.router.add_post("/{path:.*}", answer)
        async with TestServer(app) as server:
            store = OffsetStore(tmp_path / "offsets.db", str(server.make_url("/")))
            assert [(await store.lookup(pair()))["details"] for _ in range(2)] == [GOOD, GOOD]
            assert await store.lookup(pair("sconosciuto")) is None
            assert await store.lookup(pair("guasto")) is None
            await store.report(pair("nuovo"), GOOD)
        assert (await store.lookup(pair("nuovo")))["details"] == GOOD

    run(scenario)
    assert [body["audio_fingerprint"] for _, body in asked] == ["a", "sconosciuto", "guasto"]
    assert {path for path, _ in asked} == {"/v1/dual/offset/lookup"}
    assert all("token" not in body for _, body in asked)


def test_nobody_is_asked_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("DUAL_OFFSET_URL", raising=False)
    assert OffsetStore(tmp_path / "offsets.db").reserve == ""


@pytest.mark.parametrize("from_player, age, measured", [(True, 0, False), (False, 0, True), (True, 601, True)])
def test_failed_measure_is_not_repeated_by_an_insistent_player(monkeypatch, tmp_path, from_player, age, measured):
    asked = []

    async def sync(*_):
        asked.append(1)
        return BAD

    async def failed(_payload):
        return {"status": "incompatible", "details": BAD, "saved": offsets.time.time() - age}

    monkeypatch.setattr(proxy_dual.HLSProxyDualMixin, "_dual_sync_json", sync)
    original = proxy_dual.HLSProxyDualMixin._build_dual_result
    monkeypatch.setattr(proxy_dual.HLSProxyDualMixin, "_build_dual_result",
                        lambda self, request, body: original(self, request, body, from_player=from_player))
    with pytest.raises(proxy_dual.DualLinksError) as error:
        build(monkeypatch, tmp_path, Source(LANGUAGES, room=99), lookup=failed)
    assert error.value.status == 409 and bool(asked) is measured
