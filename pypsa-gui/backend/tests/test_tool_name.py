"""The tool is called GridSpine (owner decision NAME-1).

The older names must not come back into text a person can read. They stay
where they name something on disk or on the wire that existing data depends
on; each of those places is listed in `TECHNICAL`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

# "pypsa-gui" in lower case is the folder and the package; "PyPSA GUI" with
# capitals was the tool's name.
OLD_NAME = re.compile(r"(?i:pypsa(?:[ _-]|%20)?studio)|PyPSA(?:[ _-]|%20)GUI")

# What can reach a screen, a file the app writes, or a build. Tests are not.
SHIPPED = ("pypsa-gui/", "gridspine/", ".github/", "README.md")
NOT_SHIPPED = re.compile(
    r"(^|/)(tests?|docs|__snapshots__|__fixtures__)/|\.test\.tsx?$|^pypsa-gui/[A-Z_]+\.md$"
)
# Developer notes beside the code; the app never shows them.
DEVELOPER = {
    "pypsa-gui/tool-error-kinds.d/claude-excel-input-workbook-s2.json",
    "pypsa-gui/scripts/auto_push.ps1",
    "pypsa-gui/scripts/scaffold_dc_heatpump.py",
}
COMMENT = re.compile(r"^\s*(#|//|\*|/\*)")

# The data folders keep their names wherever a path to one is written out.
FOLDER_PATH = re.compile(
    r"(Documents|Application Support|\.local/share|%LOCALAPPDATA%)[/\\]PyPSA (Studio|GUI)"
)

# (file, text on the line): folder constants, file formats, lock keys and hashes.
TECHNICAL = [
    ("pypsa-gui/backend/app_paths.py", 'DATA_DIR_NAME = "PyPSA Studio"'),
    ("pypsa-gui/backend/app_paths.py", 'LEGACY_APP_NAME = "PyPSA GUI"'),
    ("pypsa-gui/backend/app_paths.py", "stale empty `PyPSA GUI` folder"),
    ("pypsa-gui/backend/services/postgres_store_lock.py", "'pypsa-studio-server:'"),
    ("pypsa-gui/backend/services/reports/figures.py", '"pypsa-studio-report"'),
    (
        "pypsa-gui/backend/services/site_scene/export.py",
        '"pypsa-studio.site-scene-export"',
    ),
    ("pypsa-gui/backend/services/undo_service.py", "undo stack for the PyPSA GUI"),
    ("pypsa-gui/pypsa-gui.spec", "PyInstaller spec for the PyPSA GUI"),
    ("pypsa-gui/pypsa-gui.spec", "PyPSAStudio.icns"),
    ("pypsa-gui/build-macos.sh", 'Upgrading from "PyPSA Studio" or "PyPSA GUI"'),
    ("pypsa-gui/frontend/scripts/dev-credentials.mjs", "'PyPSA Studio',"),
]


def _shipped_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True
        ).stdout.decode()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [
        f
        for f in out.split("\0")
        if f.startswith(SHIPPED) and not NOT_SHIPPED.search(f) and f not in DEVELOPER
    ]


def test_no_shipped_text_uses_an_old_name() -> None:
    offenders = []
    for name in _shipped_files():
        try:
            text = (REPO / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if not OLD_NAME.search(FOLDER_PATH.sub("", line)) or (
                COMMENT.match(line) and not name.endswith(".md")
            ):
                continue
            if any(name == path and part in line for path, part in TECHNICAL):
                continue
            offenders.append(f"{name}:{number}: {line.strip()[:120]}")
    assert not offenders, "the tool is called GridSpine:\n" + "\n".join(offenders)


def test_every_technical_exception_is_still_needed() -> None:
    for path, part in TECHNICAL:
        text = (REPO / path).read_text(encoding="utf-8")
        assert any(
            part in line and OLD_NAME.search(line) for line in text.splitlines()
        ), (path, part)


def test_the_pattern_catches_every_spelling_and_spares_the_folder() -> None:
    for old in (
        "PyPSA Studio",
        "PyPSA%20Studio",
        "pypsa_studio",
        "pypsa-studio",
        "PyPSAStudio",
        "PyPSA GUI",
        "PyPSA-GUI",
    ):
        assert OLD_NAME.search(old), old
    for kept in ("pypsa-gui/backend", "PyPSA network", "PyPSA-Eur"):
        assert not OLD_NAME.search(kept), kept
