# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""ci_required.py and overlap_tests.py: no early green, and the mapped test (coord-tooling 01)."""

import importlib.util
import subprocess
from pathlib import Path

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
    assert ci.missing(run("Changes", "GUI backend")) == ["GUI frontend"]


def test_all_present():
    assert ci.missing(run("Changes", "GUI backend", "GUI frontend")) == []


def test_a_skipped_run_does_not_stand_in_for_the_real_one():
    skipped = [
        ("completed", "skipped", n) for n in ("Changes", "GUI backend", "GUI frontend")
    ]
    real = run("Changes", "GUI frontend")
    assert ci.missing(skipped + real) == ["GUI backend"]
    assert ci.missing(skipped + real + run("GUI backend")) == []
    assert ci.missing(skipped) == []


def test_label_skip_drops_only_cancelled_runs():
    rows = [
        ("completed", "cancelled", "Unit", "1"),
        ("completed", "failure", "Gridspine", "2"),
        ("completed", "skipped", "Changes", "3"),
    ]
    assert ci.label_skip(rows) == ({1}, True)
    assert ci.label_skip(rows[:2]) == (set(), False)
    # A later pass of the same check supersedes the cancelled one, never a failure.
    assert ci.label_skip([*rows[:2], ("completed", "success", "Gridspine", "9")]) == (
        set(),
        False,
    )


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
