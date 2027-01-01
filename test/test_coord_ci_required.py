# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""ci_required.py and overlap_tests.py: no early green, and the mapped test (coord-tooling 01)."""

import importlib.util
import subprocess
import sys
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


def test_a_skipped_run_does_not_stand_in_for_the_real_one():
    skipped = [
        ("completed", "skipped", n) for n in ("Changes", "GUI backend", "GUI frontend")
    ]
    real = run("Changes", "GUI frontend")
    assert "GUI backend" in ci.missing(skipped + real)
    assert ci.missing(skipped + real + run(*SUITE)) == []
    no_frontend = skipped + run("Changes", *SUITE)
    assert ci.missing(no_frontend) == ["GUI frontend"]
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


def raw_backend_name():
    """test.yaml's name for the check, as GitHub shows it unevaluated."""
    text = (COORD.parents[1] / ".github/workflows/test.yaml").read_text()
    block = text.split("\n  gui-backend:\n")[1].split("needs:")[0]
    return " ".join(block.split("${{")[1].split("}}")[0].split())


def test_the_raw_name_in_test_yaml_is_read_as_the_backend_check():
    raw = raw_backend_name()
    assert ci.check_name(raw) == "GUI backend"
    assert ci.check_name(ci.AFFECTED_ONLY) == ci.AFFECTED_ONLY
    # A head from before CI-FULL-1.
    old = "needs.changes.outputs.gui_backend == 'true' && 'GUI backend' || 'x'"
    assert ci.check_name(old) == ci.check_name("${{ " + old) == "GUI backend"


def test_after_the_label_comes_off_the_affected_tests_are_the_whole_run():
    cut = rows(("cancelled", raw_backend_name()), ("cancelled", "Integration"))
    skip = rows(("skipped", "Changes"), start=5)
    names = ["Changes", "GUI frontend", "Integration (ubuntu)"]
    later = rows(*[("success", n) for n in [*names, ci.AFFECTED_ONLY]], start=10)
    assert ci.label_skip([*cut, *skip, *later]) == ({1, 2}, False)
    skipped = [
        r if r[2] != ci.AFFECTED_ONLY else (r[0], "skipped", *r[2:]) for r in later
    ]
    assert ci.label_skip([*cut, *skip, *skipped]) == ({1, 2}, True)


@pytest.mark.parametrize("passed", [True, False])
def test_affected_tests_split_over_another_number_of_jobs_clear_a_cut_run(passed):
    def jobs(result, n):
        return [
            (result, f"GUI backend affected tests {i}/{n}") for i in range(1, n + 1)
        ]

    cut = rows(*jobs("cancelled", 3))
    skip = rows(("skipped", "Changes"), start=5)
    names = ["Changes", "GUI frontend"]
    result = ("success" if passed else "failure", ci.AFFECTED_ONLY)
    later = rows(
        *[("success", n) for n in names], *jobs("success", 2), result, start=10
    )
    assert ci.label_skip([*cut, *skip, *later]) == ({1, 2, 3}, not passed)
    # Jobs cancelled after that pass still count as cut.
    again = rows(*jobs("cancelled", 3), start=20)
    assert ci.label_skip([*later, *again]) == (set(), False)


def test_affected_tests_that_passed_later_clear_a_cancelled_backend_check():
    cut = rows(("cancelled", raw_backend_name()))
    passed = rows(("success", ci.AFFECTED_ONLY), start=9)
    assert ci.label_skip([*cut, *passed]) == ({1}, False)
    assert ci.label_skip(
        [
            *rows(("success", ci.AFFECTED_ONLY)),
            *rows(("cancelled", raw_backend_name()), start=9),
        ]
    ) == (set(), False)


def rows(*checks, start=1):
    return [("completed", c, n, str(i)) for i, (c, n) in enumerate(checks, start)]


@pytest.mark.parametrize("gone", [None, "GUI frontend", *SUITE[:1], *SUITE[-2:]])
def test_only_a_later_full_run_clears_a_cut_one(gone):
    # A name no later run has, so only the full-run rule can clear it.
    cut = rows(("cancelled", "GUI backend shard ${{ matrix.shard }}/8"))
    skip = rows(("skipped", "Changes"), start=2)
    names = ["Changes", "GUI frontend", *SUITE]
    later = rows(*[("success", n) for n in names if n != gone], start=10)
    dropped, untested = ci.label_skip([*cut, *skip, *later])
    assert (dropped, untested) == ({1}, gone is not None)


# What a run ended during "Changes" shows (a9896f13), and a full run of the workflow.
JOBS = ["Unit", "Gridspine", "GUI owner journeys (browser)"]
JOBS += ["GUI template journeys (browser)", "GUI frontend", SUITE[-2]]
CUT = ["Changes", "Integration", "GUI backend shard ${{ matrix.shard }}/8", *JOBS]
FULL = ["Changes", "Integration (macos)", "Integration (ubuntu)", *JOBS]


def test_a_full_run_clears_every_name_of_a_run_cut_early():
    cut = rows(*[("cancelled", n) for n in [*CUT, raw_backend_name()]])
    skip = rows(("skipped", "Changes"), start=20)
    full = rows(*[("success", n) for n in {*FULL, *SUITE}], start=31)
    full.append(("completed", "success", "Changes", "30"))
    dropped, untested = ci.label_skip([*cut, *skip, *full])
    assert (dropped, untested) == (set(range(1, 11)), False)


def test_a_job_the_full_run_skipped_for_lack_of_changes_clears_too():
    """It decided about every job of the workflow; Guards is none of them."""
    cut = rows(("cancelled", "Changes"), ("cancelled", "Gridspine"))
    skip = rows(("skipped", "Changes"), ("skipped", "Gridspine"), start=5)
    names = [n for n in [*FULL, *SUITE] if n != "Gridspine"]
    full = rows(*[("success", n) for n in names], ("skipped", "Gridspine"), start=10)
    assert ci.label_skip([*cut, *skip, *full]) == ({1, 2}, False)
    assert ci.label_skip([*cut, *skip]) == ({1, 2}, True)


def test_a_cancelled_check_of_another_workflow_is_not_cleared():
    guards = rows(("cancelled", "Guards"))
    skip = rows(("skipped", "Changes"), start=2)
    full = rows(*[("success", n) for n in [*FULL, *SUITE]], start=10)
    assert ci.label_skip([*guards, *skip, *full]) == ({1}, True)
    again = rows(("success", "Guards"), start=50)
    assert ci.label_skip([*guards, *skip, *full, *again]) == ({1}, False)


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


# The gridspine suite's shards: "Gridspine" sums up "Gridspine shard i/N".
GRIDSPINE = ["Gridspine shard 1/2", "Gridspine shard 2/2", "Gridspine"]


@pytest.mark.parametrize("name", GRIDSPINE)
def test_once_a_gridspine_shard_ran_every_gridspine_check_is_required(name):
    rows = run("Changes", "GUI frontend", *SUITE, *GRIDSPINE)
    assert ci.missing(rows) == []
    left = [r for r in rows if r[2] != name]
    assert ci.missing(left) == [name]
    skipped = [*left, ("completed", "skipped", name)]
    assert ci.missing(skipped) == [name]


@pytest.mark.parametrize(
    "rows",
    [
        [("completed", "success", "Gridspine")],  # a head from before the shards
        [  # nothing for the suite to test
            ("completed", "skipped", "Gridspine"),
            ("completed", "skipped", "Gridspine shard ${{ matrix.shard }}/2"),
        ],
    ],
)
def test_no_gridspine_shard_ran_so_none_is_required(rows):
    assert ci.missing(run("Changes", "GUI frontend", *SUITE) + rows) == []


def test_a_red_gridspine_shard_with_its_summary_skipped_is_refused():
    rows = run("Changes", "GUI frontend", *SUITE, "Gridspine shard 2/2")
    rows += [
        ("completed", "failure", "Gridspine shard 1/2"),
        ("completed", "skipped", "Gridspine"),
    ]
    assert ci.missing(rows) == ["Gridspine"]


def test_a_run_ended_by_the_label_clears_once_the_gridspine_shards_passed():
    raw = "Gridspine shard ${{ matrix.shard }}/2"
    ended = [
        ("completed", "success", "Changes", 1),
        ("completed", "cancelled", raw, 2),
        ("completed", "cancelled", "Gridspine", 3),
        ("completed", "skipped", "Changes", 4),
    ]
    green = ["Changes", "GUI frontend", *SUITE]
    again = [("completed", "success", n, 10 + k) for k, n in enumerate(green)]
    again += [("completed", "success", n, 30 + k) for k, n in enumerate(GRIDSPINE)]
    assert ci.label_skip(ended + again) == ({2, 3}, False)
    # Without the second shard the later run does not stand for the ended one.
    short = [r for r in again if r[2] != "Gridspine shard 2/2"]
    assert ci.label_skip(ended + short)[1] is True


QUICK = ("Quick checks: app build", "Quick checks: lists")


@pytest.mark.parametrize("name", QUICK)
@pytest.mark.parametrize("state", [None, "skipped", "cancelled", "failure", "neutral"])
def test_quick_check_must_run_and_pass(name, state):
    rows = [(*row, i) for i, row in enumerate(run(*QUICK), 1) if row[2] != name]
    if state is not None:
        rows.append(("completed", state, name, 3))
    assert ci.quick_checks_needed(rows, has_workflow=True, landing=False) == [name]


@pytest.mark.parametrize("landing", [False, True])
def test_both_quick_checks_pass(landing):
    rows = [(*row, i) for i, row in enumerate(run(*QUICK), 1)]
    assert ci.quick_checks_needed(rows, has_workflow=True, landing=landing) == []


def test_an_old_member_can_be_ready_but_its_landing_needs_the_workflow():
    rows = [(*row, i) for i, row in enumerate(run(*QUICK), 1)]
    assert ci.quick_checks_needed([], has_workflow=False, landing=False) == []
    assert ci.quick_checks_needed(rows, has_workflow=False, landing=True) == [
        ".github/workflows/quick-checks.yaml"
    ]


def test_a_newer_skip_cannot_use_an_earlier_green_check():
    rows = [(*row, i) for i, row in enumerate(run(*QUICK), 1)]
    rows.append(("completed", "skipped", QUICK[0], 3))
    assert ci.quick_checks_needed(rows, has_workflow=True, landing=False) == [QUICK[0]]


def test_quick_workflow_runs_for_every_master_pr_and_on_dispatch():
    import yaml

    workflow = Path(__file__).parents[1] / ".github/workflows/quick-checks.yaml"
    settings = yaml.load(workflow.read_text(), Loader=yaml.BaseLoader)
    assert settings["on"] == {
        "pull_request": {"branches": ["master"]},
        "workflow_dispatch": "",
    }
    assert settings["permissions"] == {"contents": "read"}
    jobs = settings["jobs"].values()
    assert {job["name"] for job in jobs} == set(QUICK)
    assert all(
        not {"if", "needs", "continue-on-error"} & job.keys()
        and int(job["timeout-minutes"]) > 0
        for job in jobs
    )
    app = next(job for job in jobs if job["name"] == QUICK[0])
    build = next(step for step in app["steps"] if step.get("name") == "Build the app")
    assert build["run"] == "npm run build"
    assert "continue-on-error" not in build


def test_quick_gate_reads_only_the_exact_target_tree(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    git(
        "-c",
        "user.name=Tester",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "old",
    )
    old = git("rev-parse", "HEAD")
    workflow = tmp_path / ".github/workflows/quick-checks.yaml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("name: Quick checks\n")
    git("add", ".")
    git(
        "-c",
        "user.name=Tester",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-q",
        "-m",
        "workflow",
    )
    new = git("rev-parse", "HEAD")
    monkeypatch.chdir(tmp_path)
    assert not ci.head_has_quick_workflow(old)
    assert ci.head_has_quick_workflow(new)
    with pytest.raises(ValueError, match="cannot read"):
        ci.head_has_quick_workflow("0" * 40)

    for base, required, decision in (
        (old, "", "landing allowed"),
        (new, ".github/workflows/quick-checks.yaml\n", "landing blocked"),
    ):
        result = subprocess.run(
            [
                sys.executable,
                str(COORD / "ci_required.py"),
                "--quick-checks",
                "landing",
                "--head",
                old,
                "--adopted-base",
                base,
            ],
            input="",
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout == required
        assert old in result.stderr
        assert base in result.stderr
        assert decision in result.stderr
