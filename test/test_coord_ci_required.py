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


def test_a_skipped_backend_check_is_missing():
    runs = run("Changes", "GUI frontend") + [("completed", "skipped", "GUI backend")]
    assert ci.missing(runs) == ["GUI backend"]


def test_a_failed_backend_check_is_present():
    # premerge and ciwait report it as failed; it must not also read as missing.
    runs = run("Changes", "GUI frontend") + [("completed", "failure", "GUI backend")]
    assert ci.missing(runs) == []


def test_not_needed_stands_in_for_the_backend_suite():
    assert ci.missing(run("Changes", "GUI frontend", ci.NOT_NEEDED)) == []
    unknown = "GUI backend (not run: changes unknown)"
    assert ci.missing(run("Changes", "GUI frontend", unknown)) == ["GUI backend"]


def test_the_template_copy_is_the_same_file():
    copy = (
        Path(__file__).parents[1] / "templates/agent-coordination/files/scripts/coord"
    )
    assert (copy / "ci_required.py").read_text() == (
        COORD / "ci_required.py"
    ).read_text()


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
