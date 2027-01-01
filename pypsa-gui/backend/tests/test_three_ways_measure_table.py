"""Offline checks for the measurement table and the campaign's resume rules."""

import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def measure():
    path = Path(__file__).resolve().parents[3] / ".scratch/three-ways/measure.py"
    spec = importlib.util.spec_from_file_location("three_ways_measure", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def row(template, way, status, *, cost=None, sizes=None, seconds=None):
    return {
        "template": template,
        "way": way,
        "weeks": None,
        "time_base": "week",
        "disabled": None,
        "status": status,
        "wall_seconds": seconds,
        "build_seconds": None,
        "solve_seconds": None,
        "peak_mib": None,
        "total_cost": cost,
        "sizes_by_year": sizes,
        "missed_mwh_by_year": None,
    }


def test_missing_same_template_full_and_failed_runs_have_no_comparison(measure):
    lines = [
        row(
            "dc", "full", "optimal", cost=100, sizes={"2030": {"battery": 3}}, seconds=2
        ),
        row("mg", "full", "refused: yearly_cap"),
        row("mg", "stage", "over 40 min"),
        row(
            "hub",
            "stage",
            "optimal",
            cost=150,
            sizes={"2030": {"battery": 4}},
            seconds=5,
        ),
    ]
    results = measure.compare([json.loads(json.dumps(line)) for line in lines])
    assert [entry["cost_difference_pct"] for entry in results] == [0, None, None, None]
    assert results[2]["wall_seconds"] is None
    report = measure.render({"machine": {}, "commit": "test", "rows": results})
    limit_line = next(line for line in report.splitlines() if "over 40 min" in line)
    assert limit_line.split("|")[7].strip() == "—"


def test_zero_base_size_is_new_in_the_named_year(measure):
    full = row(
        "dc", "full", "optimal", cost=100, sizes={"2030": {"battery": 0, "pv": 10}}
    )
    stage = row(
        "dc", "stage", "optimal", cost=110, sizes={"2030": {"battery": 4, "pv": 12}}
    )
    _, compared = measure.compare([full, stage])
    assert compared["cost_difference_pct"] == pytest.approx(10)
    assert compared["largest_size_difference"] == {
        "year": "2030",
        "asset": "battery",
        "percent": "new",
    }


def test_completed_cells_are_reused_and_limits_stay_visible(measure, tmp_path):
    first = row("dc", "full", "over 6 GB")
    second = row("dc", "stage", "refused: yearly_cap")
    pending = [
        ("dc", "full", None, "week", None),
        ("dc", "stage", None, "week", None),
    ]
    calls = []

    def run(cell):
        calls.append(cell)
        return second

    target = tmp_path / "results.json"
    document = {"machine": {}, "commit": "test", "rows": [first]}
    measure.save(target, document)
    document = json.loads(target.read_text())
    measure.run_cells(document, target, pending, run)
    assert calls == pending[1:]
    persisted = json.loads(target.read_text())
    assert [entry["status"] for entry in persisted["rows"]] == [
        "over 6 GB",
        "refused: yearly_cap",
    ]


def test_shipped_refusals_retry_one_setting_with_a_matched_full(
    measure, tmp_path, monkeypatch
):
    monkeypatch.setattr(measure, "TEMPLATES", ("dc", "concentrator"))
    monkeypatch.setattr(measure, "WAYS", (("full", None), ("stage", None)))
    calls = []

    def run(cell):
        calls.append(cell)
        template, way, _, _, disabled = cell
        if disabled:
            return dict(
                measure.empty_row(cell, "optimal"), wall_seconds=10, total_cost=100
            )
        if template == "dc" and way == "stage":
            return measure.empty_row(
                cell, "error: island_refused: requires the plain solver"
            )
        if template == "concentrator":
            return measure.empty_row(cell, "refused: inventory_cadence_needs_year")
        return dict(measure.empty_row(cell, "optimal"), wall_seconds=10, total_cost=110)

    monkeypatch.setattr(measure, "limited_cell", run)
    path = tmp_path / "results.json"
    measure.all_cells(path)

    for template, field in (
        ("dc", "island_constraints"),
        ("concentrator", "delivery_interval_h"),
    ):
        for way in ("full", "stage"):
            assert (template, way, None, "week", field) in calls
            assert (template, way, None, "year", field) in calls
    rows = json.loads(path.read_text())["rows"]
    native = next(
        row
        for row in rows
        if measure.cell_key(row) == ("dc", "stage", None, "week", None)
    )
    assert native["status"] == "refused: island_refused"
    assert native["reason"] == "requires the plain solver"
    calls.clear()
    measure.all_cells(path)
    assert calls == []


def test_island_retry_disables_solver_setting(measure, monkeypatch, tmp_path):
    from services import solver_service

    def check_solver_config(config, *_args, **_kwargs):
        assert config.island_constraints is False
        assert config.solve_strategy == "myopic"
        return "warning", "stopped before solve"

    monkeypatch.setenv("PROJECTS_ROOT", str(tmp_path))
    monkeypatch.setattr(solver_service, "run_simulation", check_solver_config)
    cell = ("eh_datacenter_staged", "stage", None, "week", "island_constraints")
    assert measure.solve(cell)["status"] == "warning: stopped before solve"


def test_resume_accepts_a_report_commit_but_rejects_changed_inputs(
    measure, monkeypatch, tmp_path
):
    import subprocess

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    model = tmp_path / "model.txt"
    model.write_text("first input")
    git("add", "model.txt")
    git("commit", "-qm", "Measured input")
    monkeypatch.setattr(measure, "ROOT", tmp_path)
    monkeypatch.setattr(measure, "TEMPLATES", ("dc",))
    monkeypatch.setattr(measure, "WAYS", (("full", None),))
    monkeypatch.setattr(
        measure, "limited_cell", lambda cell: measure.empty_row(cell, "unavailable")
    )
    path = tmp_path / ".scratch/three-ways/results.json"
    path.parent.mkdir(parents=True)
    measure.all_cells(path)
    saved = path.read_bytes()
    git("add", ".scratch/three-ways")
    git("commit", "-qm", "Publish measured rows")

    measure.all_cells(path)
    assert path.read_bytes() == saved

    model.write_text("different input")
    git("add", "model.txt")
    git("commit", "-qm", "Change measured input")
    with pytest.raises(ValueError, match="different commit"):
        measure.all_cells(path)
