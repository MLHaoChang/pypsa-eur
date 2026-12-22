# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""ci_required.py and overlap_tests.py: no early green, and the mapped test (coord-tooling 01)."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

COORD = Path(__file__).parents[1] / "scripts" / "coord"


def load(name):
    spec = importlib.util.spec_from_file_location(name, COORD / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ci = load("ci_required")
overlap = load("overlap_tests")


def run(*names, status="completed"):
    return [(status, "success", n) for n in names]


SHARDS = [f"GUI backend shard {i}/8" for i in range(1, 9)]
SUITE = [*SHARDS, "GUI backend pilot gate and QA drivers", "GUI backend"]


def with_row(name, status, conclusion):
    """A full green set, with one check's row changed."""
    rows = run("Changes", "GUI frontend", *SUITE)
    return [(status, conclusion, n) if n == name else (s, c, n) for s, c, n in rows]


def test_no_runs_requires_nothing():
    assert ci.missing([]) == []


def test_quick_checks_only_is_missing_changes():
    assert ci.missing(run("reuse")) == ["Changes"]


def test_changes_running_requires_gui_checks():
    assert ci.missing(run("Changes", status="in_progress")) == [
        "GUI backend",
        "GUI frontend",
    ]


def test_changes_done_without_gui_checks():
    assert ci.missing(run("Changes", *SUITE)) == ["GUI frontend"]


def test_all_present():
    assert ci.missing(run("Changes", "GUI frontend", *SUITE)) == []


def test_a_green_backend_check_whose_shards_were_all_skipped_is_refused():
    # The checks of #3062 @d57a0a4e, a gridspine change, before CI ran the suite for it.
    skipped = [
        "GUI backend pilot gate and QA drivers",
        "GUI backend shard ${{ matrix.shard }}/8",
        "GUI frontend",
    ]
    runs = run("Changes", "GUI backend", "Guards", "Unit")
    runs += [("completed", "skipped", n) for n in skipped]
    assert ci.missing(runs) == [
        "GUI backend shards",
        "GUI backend pilot gate and QA drivers",
    ]


@pytest.mark.parametrize("name", SUITE)
def test_one_missing_or_skipped_backend_check_is_refused(name):
    full = run("Changes", "GUI frontend", *SUITE)
    assert ci.missing([r for r in full if r[2] != name]) == [name]
    assert ci.missing(with_row(name, "completed", "skipped")) == [name]


@pytest.mark.parametrize("name", SUITE)
def test_a_failed_or_running_backend_check_is_not_missing(name):
    # premerge and ciwait report it as failed or running.
    assert ci.missing(with_row(name, "completed", "failure")) == []
    assert ci.missing(with_row(name, "in_progress", "-")) == []


def test_the_affected_tests_stand_in_for_the_suite_on_a_member_pr():
    assert ci.missing(run("Changes", "GUI frontend", ci.AFFECTED_ONLY)) == []
    skipped = [("completed", "skipped", ci.AFFECTED_ONLY)]
    assert ci.missing(run("Changes", "GUI frontend") + skipped) == ["GUI backend"]
    # Never for a merge: batch_check.py asks backend_missing.
    assert "GUI backend" in ci.backend_missing({ci.AFFECTED_ONLY})
    unknown = "GUI backend (not run: changes unknown)"
    assert "GUI backend" in ci.missing(run("Changes", "GUI frontend", unknown))


def test_the_template_copies_are_the_same_files():
    root = Path(__file__).parents[1]
    copy = root / "templates/agent-coordination/files/scripts/coord"
    for name in ("ci_required.py", "ciwait.sh"):
        assert (copy / name).read_text() == (COORD / name).read_text()


def test_cli_reads_tsv():
    out = subprocess.run(
        ["python3", str(COORD / "ci_required.py")],
        input="completed\tsuccess\treuse\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out == "Changes\n"


def test_workflow_tools_maps_exact_frame_parity():
    root = Path(__file__).parents[1]
    runner, tests = overlap.tests_for(
        root, "pypsa-gui/backend/services/workflow_tools.py"
    )
    assert runner == "pytest"
    assert "tests/test_exact_frame_json_parity.py" in tests
