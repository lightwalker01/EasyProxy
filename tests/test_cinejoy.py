"""Cinejoy: server indicato e fissato, nessuna password al programma che esegue il codice del sito."""
import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from extractors import cinejoy
from extractors.base import ExtractorError

RUNNER = Path(__file__).resolve().parent.parent / "scripts/cinejoy_runner.mjs"
PAGE = "https://cinejoy.pk/watch/tv/1668?season=1&episode=2"


def extract(monkeypatch, url, server="Nebula"):
    calls = []

    async def runner(_path, args, env, **_):
        calls.append((args, env))
        return {"url": "https://cdn.example/master.m3u8", "server": server}

    async def direct(self, _url):
        return None

    monkeypatch.setattr(cinejoy, "run_node_runner", runner)
    monkeypatch.setattr(cinejoy.CinejoyExtractor, "_resolve_proxy", direct)
    return asyncio.run(cinejoy.CinejoyExtractor({}).extract(url)), *calls[0]


def test_answering_server_is_reported_and_can_be_pinned(monkeypatch):
    result, args, _ = extract(monkeypatch, PAGE)
    assert args[1] == "" and result["source_page"] == f"{PAGE}&server=Nebula"
    result, args, _ = extract(monkeypatch, result["source_page"])
    assert args[1] == "Nebula" and result["source_page"] == f"{PAGE}&server=Nebula"
    assert json.loads(args[0]) == {"type": "tv", "tmdbId": 1668, "season": 1, "episode": 2}


def test_strange_servers_and_bare_ids(monkeypatch):
    with pytest.raises(ExtractorError):
        extract(monkeypatch, PAGE + "&server=../x")
    assert "source_page" not in extract(monkeypatch, "1668")[0]
    assert "source_page" not in extract(monkeypatch, PAGE, server="")[0]


def test_runner_does_not_get_the_passwords(monkeypatch):
    for name in ("API_PASSWORD", "ADMIN_PASSWORD", "CINEJOY_PROXY"):
        monkeypatch.setenv(name, "segreto")
    env = extract(monkeypatch, PAGE)[2]
    assert "PATH" in env and "segreto" not in env.values()


@pytest.mark.parametrize("pinned, chosen", [("", "Quattro"), ("Nebula", "Nebula"), ("Spento", None)])
def test_runner_uses_only_the_pinned_server(tmp_path, pinned, chosen):
    source = RUNNER.read_text(encoding="utf-8")
    for name in ("getServers", "encryptedRequest", "mergeSubtitles"):
        assert f"async function {name}(" in source
        source = source.replace(f"async function {name}(", f"async function _{name}(")
    script = tmp_path / "runner.mjs"
    script.write_text(source.replace("let outPayload", """
        async function getServers() { return [{ name: "Nebula" }, { name: "Altro" }, { name: "Quattro", "4k": true }]; }
        async function encryptedRequest(path) { return { stream: [{ playlist: `https://cdn.example/${path.split("/")[1]}.m3u8` }] }; }
        async function mergeSubtitles() { return []; }
        fetchImpl = async () => new Response("#EXTM3U");
        let outPayload""", 1), encoding="utf-8")
    done = subprocess.run(["node", str(script), "https://cinejoy.pk/watch/movie/1", pinned], capture_output=True, timeout=30)
    answer = json.loads(done.stdout)
    assert answer.get("server") == chosen and ("error" in answer) is (chosen is None)
