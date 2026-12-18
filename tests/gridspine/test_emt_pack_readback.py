# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
GC-27 M1: the EMT pack is written as UTF-8 and hashed from its bytes on disk,
so read-back checks every file of a version-2 pack whatever the platform's
default encoding; a version-1 pack (written before) keeps master's check, its
battery and ratings only.
"""

import json
import os
import pathlib
import subprocess
import sys

import pytest

from gridspine.handoff.test_battery import file_sha256, files_hash
from gridspine.readback import pack as RB
from gridspine.readback.pack import judge_pack
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_emt_pack import pack
from tests.gridspine.test_pack import PROFILE, RATINGS

REPO = pathlib.Path(__file__).resolve().parents[2]
NON_ASCII = ("README.md", "thevenin_set.csv")


def _bytes_match_the_manifest(out):
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    for name, sha in m["files"].items():
        assert sha == file_sha256((out / name).read_bytes()), name
    assert m["data_hash"] == files_hash(m["files"])
    return m


def test_the_pack_versions_are_pinned(tmp_path):
    assert RB.KNOWN_PACKS == {"pscad_emt": ("1", "2"), "psse": ("1",)}
    assert RB.LEGACY_PACKS == {("pscad_emt", "1")}
    m = pack(tmp_path).manifest
    assert (m["pack"], m["pack_version"]) == ("pscad_emt", "2")


def test_a_cp1252_default_still_writes_utf8_that_reads_back(tmp_path, monkeypatch):
    # Path.write_text with no encoding takes io.text_encoding's answer: make it cp1252
    import pathlib as pl

    monkeypatch.setattr(pl.io, "text_encoding", lambda enc, *a: enc or "cp1252")
    out = pack(tmp_path).path
    monkeypatch.undo()
    for name in NON_ASCII:
        data = (out / name).read_bytes()
        assert not data.isascii(), name  # the case M1 is about
        data.decode("utf-8")  # written as UTF-8, not cp1252
    _bytes_match_the_manifest(out)
    j = judge_pack(out, PROFILE, RATINGS)
    assert j["header"]["pack_version"] == "2" and j["cases"]


def test_a_non_utf8_locale_writes_a_pack_that_reads_back(tmp_path):
    # a real interpreter whose default encoding is not UTF-8 (ASCII under LC_ALL=C)
    env = {
        **os.environ,
        "PYTHONUTF8": "0",
        "PYTHONCOERCECLOCALE": "0",
        "LC_ALL": "C",
        "LANG": "C",
        "PYTHONPATH": str(REPO),
    }
    code = (
        "import locale, pathlib, sys\n"
        "assert 'utf' not in locale.getpreferredencoding(False).lower()\n"
        "from tests.gridspine.test_emt_pack import pack\n"
        "pack(pathlib.Path(sys.argv[1]))\n"
    )
    r = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", code, str(tmp_path)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    out = tmp_path / "emt"
    assert all(not (out / n).read_bytes().isascii() for n in NON_ASCII)
    _bytes_match_the_manifest(out)
    assert judge_pack(out, PROFILE, RATINGS)["cases"]


def _as_cp1252(path):
    path.write_bytes(path.read_bytes().decode("utf-8").encode("cp1252"))


def _version_1(out):
    """The pack as version 1 (master's writer): only the version differs."""
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    m["pack_version"] = "1"
    (out / "manifest.json").write_text(json.dumps(m), encoding="utf-8")


def test_a_version_1_pack_written_on_cp1252_is_still_judged(tmp_path):
    out = pack(tmp_path).path
    _version_1(out)
    for name in NON_ASCII:  # as master's writer wrote them on Windows
        _as_cp1252(out / name)
        m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert m["files"][name] != file_sha256((out / name).read_bytes())
    j = judge_pack(out, PROFILE, RATINGS)
    assert j["header"]["pack_version"] == "1"
    assert [c["case_id"] for c in j["cases"]] == m["case_ids"]
    # its battery is still bound: one byte changed is refused by name
    battery = out / "battery.json"
    data = bytearray(battery.read_bytes())
    data[len(data) // 2] ^= 0x01
    battery.write_bytes(bytes(data))
    with pytest.raises(ContractError, match="battery.json's SHA-256"):
        judge_pack(out, PROFILE, RATINGS)


@pytest.mark.parametrize("name", NON_ASCII)
def test_a_version_2_pack_with_a_cp1252_file_is_refused_by_name(tmp_path, name):
    out = pack(tmp_path).path
    _as_cp1252(out / name)
    with pytest.raises(ContractError, match=f"{name}'s SHA-256 is not the manifest's"):
        judge_pack(out, PROFILE, RATINGS)
