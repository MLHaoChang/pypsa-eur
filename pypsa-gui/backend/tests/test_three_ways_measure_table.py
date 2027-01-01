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


@pytest.mark.parametrize("existing_report", [None, "stale report"])
def test_resume_repairs_report_from_completed_rows(
    measure, monkeypatch, tmp_path, existing_report
):
    monkeypatch.setattr(measure, "TEMPLATES", ("dc",))
    monkeypatch.setattr(measure, "WAYS", (("full", None),))
    monkeypatch.setattr(
        measure, "limited_cell", lambda cell: measure.empty_row(cell, "unavailable")
    )
    path = tmp_path / "results.json"
    measure.all_cells(path)
    saved = path.read_bytes()
    report = path.with_suffix(".md")
    expected = report.read_bytes()
    if existing_report is None:
        report.unlink()
    else:
        report.write_text(existing_report)

    def unexpected_solve(cell):
        pytest.fail(f"completed cell was rerun: {cell}")

    monkeypatch.setattr(measure, "limited_cell", unexpected_solve)
    measure.all_cells(path)
    assert path.read_bytes() == saved
    assert report.read_bytes() == expected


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


def test_missed_load_distinguishes_missing_dispatch_from_measured_zero(measure):
    from types import SimpleNamespace

    import pandas as pd

    snapshots = pd.MultiIndex.from_tuples([(2030, 0), (2035, 0)])
    network = SimpleNamespace(
        snapshots=snapshots,
        snapshot_weightings=pd.DataFrame({"generators": [2, 3]}, index=snapshots),
        investment_periods=pd.Index([2030, 2035]),
        investment_period_weightings=pd.DataFrame(
            {"years": [5, 2]}, index=[2030, 2035]
        ),
    )
    assert measure.missed_load(network, {}) is None
    dispatch = pd.DataFrame({"unserved": [0, 4]}, index=snapshots)
    captured = {"last_lost_load": {"lost_load_t": dispatch}}
    assert measure.missed_load(network, captured) == {"2030": 0, "2035": 24}


def test_report_identifies_requested_weeks_and_exact_summary_cells(measure):
    entry = row("dc", "ahead", "optimal", cost=100, seconds=2)
    entry.update(weeks=8, disabled="island_constraints", cost_difference_pct=0)
    document = {"machine": {}, "commit": "test", "rows": measure.compare([entry])}
    document["rows"][0]["cost_difference_pct"] = 0
    report = measure.render(document)
    assert "Requested weeks" in report
    assert "one available week" in report
    assert (
        report.count("dc, ahead, week, island_constraints off, 8 requested weeks") == 2
    )


def test_period_sizes_excludes_retired_myopic_initial_capacity(measure):
    import pandas as pd
    import pypsa

    from services.solver.myopic import _record_myopic_build_period

    network = pypsa.Network()
    network.set_snapshots(pd.date_range("2025-01-01", periods=1, freq="h"))
    network.set_investment_periods([2025, 2030])
    network.add("Bus", "bus")
    network.add(
        "Generator",
        "plant",
        bus="bus",
        p_nom=10,
        p_nom_extendable=True,
        build_year=2025,
        lifetime=5,
    )
    _record_myopic_build_period(
        network,
        "Generator",
        "p_nom",
        ["plant"],
        pd.Series({"plant": 10.0}),
        pd.Series({"plant": 20.0}),
        2025,
    )

    assert measure.period_sizes(network) == {
        "2025": {"Generator/plant": 20.0},
        "2030": {"Generator/plant": 0.0},
    }
