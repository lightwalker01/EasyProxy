"""Pannello, configurazione, log, XML e registratore."""

import asyncio
import io
import logging
import os
import re
import stat
import subprocess
import sys

import pytest

import config
import config_store
from services import log_maintenance, sealed_urls
from services.recording_manager import RecordingManager
from tests.test_access import API, run, running
from utils import safe_xml
from utils.log_redact import RedactingFormatter, redact


@pytest.mark.parametrize("text,expected", [
    ("https://a.b/p.m3u8?token=abc123&expires=1", "https://a.b/p.m3u8?token=***&expires=1"),
    ("GET /key?key_url=x&api_password=s3cr%21t HTTP/1.1", "GET /key?key_url=x&api_password=*** HTTP/1.1"),
    ("d=https%3A%2F%2Fa.b%2Fp%3Ftoken%3Dabc123%26h%3D1", "d=https%3A%2F%2Fa.b%2Fp%3Ftoken%3D***%26h%3D1"),
    ("u=a%253Fx%253D1%2526token%253Dabc%2526h%253D1", "u=a%253Fx%253D1%2526token%253D***%2526h%253D1"),
    ("socks5://user:pass@10.0.0.1:1080 down", "socks5://***@10.0.0.1:1080 down"),
    ("http://127.0.0.1:7860/proxy/hls/manifest.m3u8?sx=AbC-_9", "http://127.0.0.1:7860/proxy/hls/manifest.m3u8?sx=***"),
    ("design=blue tokens=3 monkey=1", "design=blue tokens=3 monkey=1"),
    ("nothing to hide", "nothing to hide"),
])
def test_redact(text, expected):
    assert redact(text) == expected


def test_root_logger_redacts_messages_and_tracebacks():
    assert all(isinstance(h.formatter, RedactingFormatter)
               for h in logging.getLogger().handlers if type(h) is logging.StreamHandler)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter("%(message)s"))
    logger = logging.getLogger("redact-test")
    logger.addHandler(handler)
    try:
        raise ValueError("failed https://a.b/?token=abc123")
    except ValueError:
        logger.exception("source %s", "https://a.b/?sig=zzz999")
    finally:
        logger.removeHandler(handler)
    assert "abc123" not in stream.getvalue() and "zzz999" not in stream.getvalue()
    assert "ValueError" in stream.getvalue()


@pytest.mark.skipif(os.name == "nt", reason="permessi POSIX")
def test_config_file_is_private():
    path = config_store._CONFIG_FILE
    os.chmod(path, 0o644)
    config_store._load()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    config_store.set("log_level", "WARNING")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_info_needs_password():
    async def main():
        async with running() as (client, _):
            assert (await client.get("/api/info")).status == 401
            assert (await client.get(f"/api/info?{API}")).status == 200
            assert (await client.get("/health")).status == 200
    run(main())


def test_password_notice(monkeypatch):
    async def page():
        async with running() as (client, _):
            resp = await client.get("/admin?admin_password=test-admin")
            assert resp.status == 200
            return await resp.text()

    text = run(page())
    assert "{{" not in text.split("<script")[0] and 'class="security-notice"' not in text
    monkeypatch.setattr(config, "API_PASSWORD", "ep")
    assert 'class="security-notice"' in run(page())
    monkeypatch.setattr(config, "API_PASSWORD", "")
    assert "not set" in config.password_notice()


def test_external_scripts_are_pinned():
    async def main():
        async with running() as (client, _):
            for path in ("/docs", "/redoc", f"/url-generator?{API}"):
                text = await (await client.get(path)).text()
                tags = re.findall(r'<(?:script|link)[^>]*https://(?:unpkg\.com|cdn\.jsdelivr\.net)[^>]*>', text)
                assert tags, path
                for tag in tags:
                    assert re.search(r'@\d+\.\d+\.\d+/', tag) and 'integrity="sha384-' in tag, tag
    run(main())


def test_xml_limits(monkeypatch):
    assert safe_xml.fromstring("<!DOCTYPE smil><smil><a/></smil>").tag == "smil"
    with pytest.raises(safe_xml.ET.ParseError):
        safe_xml.fromstring('<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>')
    monkeypatch.setattr(safe_xml, "MAX_XML_SIZE", 10)
    with pytest.raises(safe_xml.ET.ParseError):
        safe_xml.fromstring("<abcdefghij/>")


def test_log_trim_while_open(tmp_path):
    path = tmp_path / "x.log"
    with open(path, "a") as writer:
        for i in range(2000):
            writer.write(f"riga {i}\n")
        writer.flush()
        assert log_maintenance.trim(str(path), max_bytes=5000, keep_bytes=1000)
        writer.write("dopo\n")
        writer.flush()
    text = path.read_text()
    assert len(text) < 1100 and text.startswith("riga ") and text.endswith("riga 1999\ndopo\n")
    assert not log_maintenance.trim(str(path), max_bytes=5000)
    assert not log_maintenance.trim(str(tmp_path / "manca.log"))


# --- registratore

def _entry(manager, rec_id, url, path, pid):
    assert manager.db.create_starting_entry(rec_id, rec_id, url)
    manager.db.update_to_recording(recording_id=rec_id, file_path=str(path), headers=None, pid=pid)


def test_ffmpeg_command_has_no_password(tmp_path):
    manager = RecordingManager(str(tmp_path))
    config_ = manager._prepare_hls_config("https://example.com/live.m3u8", manager._detect_stream_type("x"))
    command = " ".join(manager._build_ffmpeg_command(config_, "out.ts", 60))
    assert "test-api" not in command and "example.com" not in command
    token = config_.video_url.split("sx=")[1]
    assert dict(sealed_urls.open_query(token))["d"] == "https://example.com/live.m3u8"


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="serve /proc")
def test_interrupted_recordings_never_touch_other_processes(tmp_path):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        manager = RecordingManager(str(tmp_path))
        video = tmp_path / "a.ts"
        video.write_bytes(b"x" * 10)
        _entry(manager, "con-file", "https://e.com/1", video, other.pid)
        _entry(manager, "senza-file", "https://e.com/2", tmp_path / "b.ts", other.pid)
        assert not manager.get_recording("con-file")["is_active"]
        assert asyncio.run(manager.stop_recording("con-file"))
        assert other.poll() is None

        _entry(manager, "aperta", "https://e.com/3", video, other.pid)
        restarted = RecordingManager(str(tmp_path))
        assert restarted.get_recording("aperta")["status"] == "stopped"
        assert restarted.get_recording("senza-file")["status"] == "failed"
        assert restarted.db.create_starting_entry("nuova", "nuova", "https://e.com/3")
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


def test_state_changing_get_needs_explicit_password():
    async def main():
        config_store.set("dvr_enabled", True)
        try:
            async with running() as (client, _):
                assert (await client.post("/api/admin/login", json={"password": "test-admin"})).status == 200
                assert (await client.get("/api/recordings")).status == 200
                for path in ("/api/recordings/x/delete", "/record", "/record/stop/x"):
                    assert (await client.get(path)).status == 401, path
                    assert (await client.get(f"{path}?{API}")).status in (400, 404), path
        finally:
            config_store.set("dvr_enabled", False)
    run(main())
