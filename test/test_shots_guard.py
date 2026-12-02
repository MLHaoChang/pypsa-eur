# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Screenshot guard (``.github/scripts/shots_guard.py``, SHOTS-SMALL-1)."""

import importlib.util
import struct
import subprocess
import zlib
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "shots_guard",
    Path(__file__).resolve().parents[1] / ".github/scripts/shots_guard.py",
)
shots_guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shots_guard)


def png(w, h):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    raw = b"".join(b"\0" + b"\0" * w for _ in range(h))
    return (
        shots_guard.PNG_MAGIC
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def repo(tmp_path, monkeypatch):
    def git(*a):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    old = tmp_path / ".scratch" / "old" / "full.png"
    old.parent.mkdir(parents=True)
    old.write_bytes(png(1600, 900))  # grandfathered on master
    git("init", "-q", "-b", "master")
    git("add", ".")
    git("commit", "-qm", "base")
    git("checkout", "-qb", "pr")
    monkeypatch.chdir(tmp_path)
    return git


def add(tmp_path, git, name, w, h):
    f = tmp_path / ".scratch" / "f" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(png(w, h))
    git("add", ".")
    git("commit", "-qm", name)


def test_passes_on_small_png_and_grandfathered_full_size(tmp_path, monkeypatch):
    git = repo(tmp_path, monkeypatch)
    add(tmp_path, git, "a.small.png", 800, 450)
    assert shots_guard.main(["master"]) == 0


def test_fails_on_full_size_name_or_large_small(tmp_path, monkeypatch, capsys):
    git = repo(tmp_path, monkeypatch)
    add(tmp_path, git, "b.png", 400, 300)
    add(tmp_path, git, "c.small.png", 801, 100)
    assert shots_guard.main(["master"]) == 1
    out = capsys.readouterr().out
    assert "b.png" in out and "c.small.png" in out and "801x100" in out


def test_modified_grandfathered_png_is_checked(tmp_path, monkeypatch):
    git = repo(tmp_path, monkeypatch)
    (tmp_path / ".scratch" / "old" / "full.png").write_bytes(png(1601, 900))
    git("add", ".")
    git("commit", "-qm", "touch")
    assert shots_guard.main(["master"]) == 1
