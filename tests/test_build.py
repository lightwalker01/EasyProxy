"""Versioni fissate e avviso di nuova versione."""
import re
from pathlib import Path

import pytest

from services import updater

ROOT = Path(__file__).resolve().parent.parent
LOCKS = ("requirements.txt", "docker/flaresolverr/requirements.txt")


def _name(line):
    return re.split(r"[=<>;\s\[]", line, maxsplit=1)[0].lower().replace("_", "-")


@pytest.mark.parametrize("lock", LOCKS)
def test_python_libraries_are_pinned(lock):
    path = ROOT / lock
    entries = re.split(r"\n(?=[A-Za-z0-9])", path.read_text(encoding="utf-8").split("\n#\n")[-1])
    entries = [entry for entry in entries if re.match(r"[A-Za-z0-9]", entry)]
    assert entries
    for entry in entries:
        assert re.match(r"[\w.-]+==[\w.]+ ", entry), entry[:60]
        assert "--hash=sha256:" in entry, entry[:60]

    wanted = path.with_suffix(".in").read_text(encoding="utf-8").splitlines()
    locked = {_name(entry) for entry in entries}
    assert {_name(line) for line in wanted if line and not line.startswith("#")} <= locked


def test_downloads_are_pinned():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    bases = re.findall(r"^FROM (\S+)", dockerfile, re.M)
    assert len(bases) == 2 and all(re.search(r"@sha256:[0-9a-f]{64}$", base) for base in bases)
    installs = re.findall(r"pip install .*", dockerfile)
    assert installs and all("--require-hashes" in line for line in installs)

    for workflow in (ROOT / ".github/workflows").glob("*.yml"):
        for action in re.findall(r"uses: (\S+)", workflow.read_text(encoding="utf-8")):
            assert re.search(r"@[0-9a-f]{40}$", action), f"{workflow.name}: {action}"


@pytest.mark.parametrize("latest, current, expected", [
    ("v2.15.21-h4", "v2.15.21-h3", True),
    ("v2.15.21-h10", "v2.15.21-h9", True),
    ("v2.15.22-h1", "v2.15.21-h4", True),
    ("v2.15.21-h4", "v2.15.21-h4-beta.30", True),
    ("v2.15.21-h3", "v2.15.21-h4-beta.30", False),
    ("v2.15.21-h4", "v2.15.21-h4", False),
    ("v2.15.21-h4", "v2.15.21", False),  # immagine `latest`: numero del fork non noto
    ("v2.15.22-h1", "v2.15.21", True),
    ("Unknown", "v2.15.21-h3", False),
    ("Checking...", "v2.15.21-h3", False),
])
def test_version_order(latest, current, expected):
    assert updater.is_newer_version(latest, current) is expected


def test_update_notice_follows_the_fork():
    assert "/lightwalker01/EasyProxy/" in updater.LATEST_RELEASE_URL
    for path in ("services/updater.py", "services/proxy_core.py"):
        assert "realbestia1" not in (ROOT / path).read_text(encoding="utf-8")
