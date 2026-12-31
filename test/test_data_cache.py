# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Which data the Integration job starts from, and what it saves for later runs."""

import os
import shutil
import signal
import subprocess
import sys
from base64 import urlsafe_b64encode
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/data_cache_key.sh"
STEPS = yaml.safe_load((ROOT / ".github/workflows/test.yaml").read_text())["jobs"][
    "integration-tests"
]["steps"]
KEY = "data-202651-abc"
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
@pytest.mark.parametrize("restored", [KEY, "data-202650-abc", f"{KEY}1"])
def test_complete_or_older_data_is_not_saved_again(job, restored, status):
    assert key(job, restored, status) == ""


def test_a_failed_job_without_a_new_file_saves_nothing(job):
    (job / "data/v1/new.csv").unlink()
    assert key(job) == ""
    shutil.rmtree(job / "data")
    assert key(job) == ""


SNAKEFILE = """
LONG = "data/" + "l" * 200  # snakemake splits the name of its entry
rule all:
    input: "data/bad.txt"
rule ok:
    output: "data/ok.txt"
    shell: "echo x > {output}"
rule bad:
    input: "data/ok.txt"
    output: "data/bad.txt", directory("data/bad"), LONG
    run:
        import os, pathlib, signal
        pathlib.Path(output[1]).mkdir()
        pathlib.Path(output[1], "half.csv").write_text("half")
        pathlib.Path(output[0]).write_text("half")
        pathlib.Path(output[2]).write_text("half")
        if config["how"] == "killed":
            os.killpg(0, signal.SIGKILL)
        raise ValueError
"""


def files(folder):
    return {p.name for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("how, left", [("fails", 1), ("killed", 4)])
def test_half_written_files_are_never_saved(tmp_path, how, left):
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
    assert len(files(tmp_path / "data")) == left
    assert key(tmp_path) == PARTIAL
    assert files(tmp_path / "data") == {"ok.txt"}


def test_only_unfinished_outputs_in_the_folder_are_removed(job):
    """A failed download ends snakemake while other jobs run: their entries stay."""
    incomplete = job / ".snakemake/incomplete"
    incomplete.mkdir(parents=True)
    (job / "other.csv").write_text("x")
    for output in ["data/v1/late.csv", "other.csv"]:
        (incomplete / urlsafe_b64encode(output.encode()).decode()).touch()
    (job / "data/v1/late.csv").write_text("x")
    assert key(job) == PARTIAL
    assert files(job / "data") == {"old.csv", "new.csv"}
    assert (job / "other.csv").exists()

    (job / "data/v1/new.csv").unlink()
    (job / "data/v1/late.csv").write_text("x")
    assert key(job) == ""  # the only new file was unfinished


@pytest.mark.parametrize("output", ["{job}/data/v1/new.csv", "x/../data/v1/new.csv"])
def test_nothing_is_saved_when_an_unfinished_path_cannot_be_matched(job, output):
    incomplete = job / ".snakemake/incomplete"
    incomplete.mkdir(parents=True)
    entry = urlsafe_b64encode(output.format(job=job).encode()).decode()
    path = incomplete.joinpath(
        *(["@" + entry[:200], entry[200:]] if entry[200:] else [entry])
    )
    path.parent.mkdir(exist_ok=True)
    path.touch()
    assert key(job) == ""
    assert files(job / "data") == {"old.csv", "new.csv"}


def step(**want):
    return next(s for s in STEPS if want.items() <= s.items())


@pytest.mark.parametrize("name, older", [("data", 2), ("cutouts", 1)])
def test_only_a_pull_request_may_start_from_an_older_folder(name, older):
    this_period, *rest = step(id=name)["with"]["restore-keys"].splitlines()
    assert this_period == step(id=name)["with"]["key"] + "-partial-"
    assert len(rest) == older
    for line in rest:
        assert line.startswith("${{ github.event_name == 'pull_request' && ")
        assert line.endswith(" || '' }}")
        if name == "data":  # a change of versions.csv, even of one URL, downloads again
            assert "env.VERSIONS_HASH" in line


def test_the_data_is_saved_only_under_the_chosen_keys():
    used = [s for s in STEPS if s.get("uses", "").startswith("actions/cache")]
    assert [s["uses"].split("@")[0] for s in used] == (
        ["actions/cache/restore"] * 3 + ["actions/cache/save"] * 3
    )
    for name, save in zip(["data", "cutouts"], used[3:5]):
        assert save["with"]["key"] == f"${{{{ steps.save.outputs.{name} }}}}"
        assert f"steps.save.outputs.{name} != ''" in save["if"]
        assert "always()" not in save["if"]  # a cancelled job can hold half a file
    assert STEPS.index(step(id="save")) > STEPS.index(
        next(s for s in STEPS if "integration-tests" in s.get("run", ""))
    )


def swiss_env():
    return yaml.safe_load((ROOT / ".github/workflows/test.yaml").read_text())["jobs"][
        "integration-tests"
    ]["env"]


def test_the_swiss_file_is_the_one_the_rule_writes():
    import csv

    with open(ROOT / "data/versions.csv", newline="") as f:
        (row,) = [
            r
            for r in csv.DictReader(f)
            if r["dataset"] == "swiss_energy_balances"
            and r["source"] == "primary"
            and "latest" in r["tags"].split()
        ]
    version = row["version"]
    assert swiss_env()["SWISS_FILE"] == (
        f"data/swiss_energy_balances/primary/{version}/"
        f"12361-VWZ_Webtabellen_{version}.xlsx"
    )
    rule = (ROOT / "rules/retrieve.smk").read_text()
    rule = rule[rule.index("rule retrieve_swiss_energy_balances:") :]
    assert "retries: 2" in rule[: rule.index("run:")]


def test_the_swiss_file_is_kept_under_its_md5_and_only_when_it_matches(tmp_path):
    restore, save = step(id="swiss"), STEPS[STEPS.index(step(id="swiss-check")) + 1]
    assert restore["with"]["key"] == "swiss-energy-balances-${{ env.SWISS_MD5 }}"
    assert "restore-keys" not in restore["with"]  # never another edition's file
    assert restore["with"]["path"] == save["with"]["path"] == "${{ env.SWISS_FILE }}"
    assert save["with"]["key"] == "${{ steps.swiss.outputs.cache-primary-key }}"
    assert "steps.swiss-check.outputs.keep == 'true'" in save["if"]
    assert (
        "always()" not in save["if"] and "always()" not in step(id="swiss-check")["if"]
    )
    assert STEPS.index(restore) < STEPS.index(
        next(s for s in STEPS if "touch" in s.get("run", ""))
    )  # a restored file is not "new" for the week's data folder

    def keep(contents, md5):
        file, output = tmp_path / "file.xlsx", tmp_path / "output"
        output.write_text("")
        if contents is not None:
            file.write_bytes(contents)
        subprocess.run(
            ["bash", "-euo", "pipefail", "-c", step(id="swiss-check")["run"]],
            check=True,
            capture_output=True,
            env=os.environ
            | {"SWISS_FILE": str(file), "SWISS_MD5": md5, "GITHUB_OUTPUT": str(output)},
        )
        file.unlink(missing_ok=True)
        return output.read_text()

    def restored(contents, md5):
        file = tmp_path / "restored.xlsx"
        file.write_bytes(contents)
        subprocess.run(
            ["bash", "-euo", "pipefail", "-c", step(id="swiss-restored")["run"]],
            check=True,
            capture_output=True,
            env=os.environ | {"SWISS_FILE": str(file), "SWISS_MD5": md5},
        )
        return file.exists()

    md5 = "5d41402abc4b2a76b9719d911017c592"  # of b"hello"
    assert restored(b"hello", md5)
    assert not restored(b"hell", md5)  # downloaded again
    assert (
        STEPS.index(restore)
        < STEPS.index(step(id="swiss-restored"))
        < STEPS.index(next(s for s in STEPS if "integration-tests" in s.get("run", "")))
    )
    assert keep(b"hello", md5) == "keep=true\n"
    assert keep(b"hell", md5) == ""  # half a download
    assert keep(None, md5) == ""  # no download
