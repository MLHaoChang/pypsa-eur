"""
CI runs this suite in shards: every test in exactly one, and "Gridspine" says so.

The shards are the "gridspine-shards" job of .github/workflows/test.yaml. The
tests here collect the suite with the options that job passes, then hand the
records to the check the "Gridspine" job runs on the records of the real run.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
CHECK = ROOT / "pypsa-gui" / "backend" / "tools" / "check_shards.py"
WORKFLOW = (ROOT / ".github" / "workflows" / "test.yaml").read_text()


def _job(name: str) -> str:
    """The text of one job of the workflow."""
    body = WORKFLOW.split(f"\n  {name}:\n", 1)[1]
    return re.split(r"\n  (?=[#a-z])", body, maxsplit=1)[0]


SHARDS = _job("gridspine-shards")
NUM = int(re.search(r"--num-shards=(\d+)", SHARDS)[1])
TIMES = re.search(r"--shard-times=(\S+)", SHARDS)[1]


def _pytest(*args: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", *args],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _ids(process: subprocess.Popen) -> list[str]:
    out, _ = process.communicate(timeout=600)
    assert process.returncode == 0, out[-4000:]
    return [
        line for line in out.splitlines() if line.startswith("tests/") and "::" in line
    ]


@pytest.fixture(scope="module")
def split(tmp_path_factory):
    """The whole suite's ids, each shard's, and the folder of the shards' records."""
    records = tmp_path_factory.mktemp("shards")
    collect = ("tests/gridspine", "--collect-only")
    whole = _pytest(*collect)
    shards = [
        _pytest(
            *collect,
            f"--num-shards={NUM}",
            f"--shard-id={k}",
            f"--shard-times={TIMES}",
            f"--shard-record={records / str(k) / 'shard-record.json'}",
        )
        for k in range(NUM)
    ]
    return _ids(whole), [_ids(p) for p in shards], records


def test_the_shards_together_are_the_suite_with_no_test_twice(split):
    whole, shards, _ = split
    ran = [n for shard in shards for n in shard]
    assert Counter(ran) == Counter(whole)
    assert len(ran) == len(set(ran))
    assert all(shards)


def _check(records: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CHECK), str(records), "--tests", "tests/gridspine"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _reports(split, tmp_path: Path) -> list[Path]:
    """A copy of the records, each beside a JUnit report of its whole selection."""
    out = []
    for k in range(NUM):
        folder = tmp_path / f"gridspine-shard-{k + 1}-of-{NUM}"
        folder.mkdir()
        record = (split[2] / str(k) / "shard-record.json").read_text()
        (folder / "shard-record.json").write_text(record)
        ran = sum(json.loads(record)["selected"].values())
        (folder / "junit.xml").write_text(f'<testsuite tests="{ran}" time="60">')
        out.append(folder)
    return out


def test_the_summary_check_passes_the_split_ci_uses(split, tmp_path):
    _reports(split, tmp_path)
    done = _check(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "each in one shard" in done.stdout


def test_the_summary_check_fails_when_a_file_is_in_no_shard(split, tmp_path):
    record = _reports(split, tmp_path)[0] / "shard-record.json"
    data = json.loads(record.read_text())
    lost = sorted(data["selected"])[0]
    del data["selected"][lost]
    record.write_text(json.dumps(data))
    done = _check(tmp_path)
    assert done.returncode == 1
    assert f"::error::{lost} is in no shard" in done.stdout


def test_the_summary_check_fails_when_a_report_is_shorter_than_its_selection(
    split, tmp_path
):
    report = _reports(split, tmp_path)[0] / "junit.xml"
    ran = int(re.search(r'tests="(\d+)"', report.read_text())[1])
    report.write_text(f'<testsuite tests="{ran - 1}" time="60">')
    done = _check(tmp_path)
    assert done.returncode == 1
    assert f"selected {ran} tests but reported {ran - 1}" in done.stdout


ONE = "test_the_job_matrix_has_one_job_per_shard"


def test_xdist_workers_get_the_shard_options(tmp_path):
    # A session opened before its start hook installed it has no xdist. CI cannot
    # skip unnoticed: the shards themselves run with `-n`.
    pytest.importorskip("xdist")
    record = tmp_path / "shard-record.json"
    done = _pytest(
        "tests/gridspine",
        *("-k", ONE, "-n", "2", "--dist", "loadfile", "--num-shards=1"),
        f"--shard-record={record}",
    )
    out, _ = done.communicate(timeout=600)
    assert done.returncode == 0, out[-4000:]
    assert "1 passed" in out
    assert json.loads(record.read_text())["selected"]


def test_a_run_of_a_folder_above_this_one_still_works():
    # The conftest that adds the options is then found during collection, not at
    # start-up: the run must work, and CI passes no shard option to such a run.
    done = _pytest("tests", "-k", ONE)
    out, _ = done.communicate(timeout=600)
    assert done.returncode == 0, out[-4000:]
    assert "1 passed" in out


def test_the_job_matrix_has_one_job_per_shard():
    matrix = re.search(r"^ +shard: \[([\d, ]+)\]$", SHARDS, re.M)
    assert [int(k) for k in matrix[1].split(",")] == list(range(1, NUM + 1))
    assert f"name: Gridspine shard ${{{{ matrix.shard }}}}/{NUM}\n" in SHARDS
    assert "--shard-id=$(( ${{ matrix.shard }} - 1 ))" in SHARDS
    assert f"name: gridspine-shard-${{{{ matrix.shard }}}}-of-{NUM}\n" in SHARDS
    assert "fail-fast: false" in SHARDS
    assert "--dist loadfile --no-loadscope-reorder" in SHARDS
    assert (ROOT / TIMES).is_file()


def test_the_gridspine_check_waits_for_every_shard_and_checks_what_ran():
    job = _job("gridspine")
    assert "name: Gridspine\n" in job
    assert WORKFLOW.count("name: Gridspine\n") == 1
    assert "needs: [changes, gridspine-shards]\n" in job
    assert (
        "if: ${{ !cancelled() && needs.changes.outputs.gridspine == 'true' }}\n" in job
    )
    assert "SHARDS: ${{ needs.gridspine-shards.result }}\n" in job
    assert '[ "$SHARDS" = success ]\n' in job
    assert "pattern: gridspine-shard-*\n" in job
    assert 'check_shards.py "$RUNNER_TEMP/shards" --tests tests/gridspine' in job
    assert "continue-on-error" not in job + SHARDS


def test_a_change_to_the_split_or_its_check_runs_the_suite():
    wanted = WORKFLOW.split("\n          gridspine:\n", 1)[1]
    wanted = wanted.split("\n          gui_frontend:\n", 1)[0] + "\n"
    for name in ("tests/_shard.py", "tools/check_shards.py"):
        assert f"- 'pypsa-gui/backend/{name}'\n" in wanted
