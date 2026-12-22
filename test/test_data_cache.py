# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Which data the Integration job starts from, and what it saves for later runs."""

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/data_cache_key.sh"
STEPS = yaml.safe_load((ROOT / ".github/workflows/test.yaml").read_text())["jobs"][
    "integration-tests"
]["steps"]
KEY = "data-abc-202651"
PARTIAL = f"{KEY}-partial-ubuntu-7-1"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def key(cwd, restored="", status="failure"):
    return subprocess.run(
        ["bash", str(SCRIPT), "data", KEY, restored, status, "marker", "ubuntu-7-1"],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def job(tmp_path):
    """A job's folder: ``old.csv`` was restored, ``new.csv`` downloaded."""
    (tmp_path / "data/v1").mkdir(parents=True)
    (tmp_path / "data/v1/old.csv").write_text("x")
    marker = tmp_path / "marker"
    marker.touch()
    # Until the file system's clock has moved on, a new file is not newer.
    new = tmp_path / "data/v1/new.csv"
    while not new.exists() or new.stat().st_ctime_ns <= marker.stat().st_ctime_ns:
        new.write_text("x")
    os.utime(new, (0, 0))  # snakemake's copy keeps the time of the download
    return tmp_path


@pytest.mark.parametrize("restored", ["", f"{KEY}-partial-macos-5-1"])
def test_only_a_green_job_saves_the_complete_key(job, restored):
    assert key(job, restored, "success") == KEY
    assert key(job, restored, "failure") == PARTIAL
    assert key(job, restored, "cancelled") == ""


@pytest.mark.parametrize("status", ["success", "failure"])
@pytest.mark.parametrize("restored", [KEY, "data-abc-202650", f"{KEY}1"])
def test_complete_or_older_data_is_not_saved_again(job, restored, status):
    assert key(job, restored, status) == ""


def test_a_failed_job_without_a_new_file_saves_nothing(job):
    (job / "data/v1/new.csv").unlink()
    assert key(job) == ""
    shutil.rmtree(job / "data")
    assert key(job) == ""


SNAKEFILE = """
rule all:
    input: "data/bad.txt"
rule ok:
    output: "data/ok.txt"
    shell: "echo x > {output}"
rule bad:
    input: "data/ok.txt"
    output: "data/bad.txt", directory("data/bad")
    run:
        import os, pathlib, signal
        pathlib.Path(output[1]).mkdir()
        pathlib.Path(output[1], "half.csv").write_text("half")
        pathlib.Path(output[0]).write_text("half")
        if config["how"] == "killed":
            os.killpg(0, signal.SIGKILL)
        raise ValueError
"""


@pytest.mark.parametrize(
    "how, files, saved",
    [("fails", {"ok.txt"}, PARTIAL), ("killed", {"ok.txt", "bad.txt", "half.csv"}, "")],
)
def test_half_written_files_are_never_saved(tmp_path, how, files, saved):
    pytest.importorskip("snakemake")
    (tmp_path / "Snakefile").write_text(SNAKEFILE)
    (tmp_path / "marker").touch()
    res = subprocess.run(
        [sys.executable, "-m", "snakemake", "-c1", "--config", f"how={how}"],
        cwd=tmp_path,
        capture_output=True,
        start_new_session=True,
    )
    assert res.returncode == (-signal.SIGKILL if how == "killed" else 1)
    assert {p.name for p in (tmp_path / "data").rglob("*") if p.is_file()} == files
    assert key(tmp_path) == saved


def step(**want):
    return next(s for s in STEPS if want.items() <= s.items())


@pytest.mark.parametrize("name", ["data", "cutouts"])
def test_only_a_pull_request_may_start_from_an_older_folder(name):
    this_period, older = step(id=name)["with"]["restore-keys"].splitlines()
    assert this_period == step(id=name)["with"]["key"] + "-partial-"
    assert older.startswith("${{ github.event_name == 'pull_request' && ")
    assert older.endswith(" || '' }}")
    if name == "data":  # a change of versions.csv, even of one URL, downloads again
        assert "env.VERSIONS_HASH" in older


def test_the_data_is_saved_only_under_the_chosen_keys():
    used = [s for s in STEPS if s.get("uses", "").startswith("actions/cache")]
    assert [s["uses"].split("@")[0] for s in used] == (
        ["actions/cache/restore"] * 2 + ["actions/cache/save"] * 2
    )
    for name, save in zip(["data", "cutouts"], used[2:]):
        assert save["with"]["key"] == f"${{{{ steps.save.outputs.{name} }}}}"
        assert f"steps.save.outputs.{name} != ''" in save["if"]
        assert "always()" not in save["if"]  # a cancelled job can hold half a file
    assert STEPS.index(step(id="save")) > STEPS.index(
        next(s for s in STEPS if "integration-tests" in s.get("run", ""))
    )
