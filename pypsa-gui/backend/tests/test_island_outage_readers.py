"""Issue 50: every reader of the frequency judgement says so when the check of the
time asked, or of the fuel for it, fails or is not judged. None of them reads
such a run as a pass."""

# ruff: noqa: F811 — pytest fixtures imported by name
from __future__ import annotations

import json

import pandas as pd
import pytest
from fastapi import HTTPException
from gridspine.static.outage_check import COLUMNS, RULE

from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import campus_island_verdict as civ
from services import control_strategy_loss as csl
from services.campus_island_report import _fuel_text, _outage_text, island_report
from tests.test_campus_island_cuts import D, _event, _propose, saved  # noqa: F401
from tests.test_campus_island_service import project, user_and_db  # noqa: F401

FUEL_PASS = {"verdict": "pass", "why": None, "hours": 24.0}


def _outage(hour, verdict, mw=0.0, mwh=0.0, window=4.0, why=None):
    return {
        "period": 2030,
        "hour": hour,
        "scenario": "seamless",
        "verdict": verdict,
        "mw_short": mw,
        "mwh_short": mwh,
        "start_mwh": 10.0,
        "window_h": window,
        "cause": None,
        "why": why,
    }


def _run(project, rows, fuel=FUEL_PASS):
    """A campus run that passes every frequency event, with ``rows`` of the check of the time asked."""
    _propose(project, [], events=[_event("E1", hour=h, ok=True) for h in (0, 1)])
    run = ce.campus_dir(project) / "run"
    pd.DataFrame(rows, columns=list(COLUMNS)).to_csv(
        run / D.ISLAND_OUTAGE_CSV, index=False
    )
    summary = json.loads((run / D.FREQ_SUMMARY_JSON).read_text())
    failing = [
        [r["period"], r["hour"], r["scenario"], r["mw_short"], r["mwh_short"], None]
        for r in rows
        if r["verdict"] == "fail"
    ]
    unjudged = [
        [
            r["period"],
            r["hour"],
            r["scenario"],
            f"how long the site lasts is not judged: {r['why']}",
        ]
        for r in rows
        if r["verdict"] == "not judged"
    ]
    summary.update(
        {
            "outage_failing_hours": [[r[0], r[1]] for r in failing],
            "outage": {
                "sustained_h": 4.0,
                "scenarios": ["seamless"],
                "shorter_hours": 0,
                "failing": failing,
            },
            "fuel": fuel,
            "outage_rule": RULE,
            "not_judged_hours": unjudged,
            "failing_hours": [],
            "bridge_failing_hours": [],
            "planned_infeasible_hours": [],
        }
    )
    (run / D.FREQ_SUMMARY_JSON).write_text(json.dumps(summary))
    return run


PASSING = [_outage(0, "pass"), _outage(1, "pass")]


def test_a_run_that_lasts_the_time_asked_passes(saved):
    found = civ.judge(_run(saved, PASSING))
    assert (
        found.passes
        and not found.short
        and civ.outage_left(ce.campus_dir(saved) / "run") is None
    )


@pytest.mark.parametrize(
    "rows, fuel, says",
    [
        (
            [_outage(0, "fail", mwh=0.175), _outage(1, "pass")],
            FUEL_PASS,
            "short by up to 0.175 MWh",
        ),
        (
            [_outage(0, "fail", mw=0.2), _outage(1, "pass")],
            FUEL_PASS,
            "short by up to 0.2 MW;",
        ),
        (
            [
                _outage(0, "not judged", why="the stored energy is unknown"),
                _outage(1, "pass"),
            ],
            FUEL_PASS,
            "the stored energy is unknown",
        ),
        (
            PASSING,
            {
                "verdict": "fail",
                "why": "the tank holds 40 MWh of 80 MWh",
                "hours": 24.0,
            },
            "the tank holds 40 MWh",
        ),
        (
            PASSING,
            {
                "verdict": "not judged",
                "why": "the tank content is unknown",
                "hours": 24.0,
            },
            "the tank content is unknown",
        ),
    ],
)
def test_the_verdict_never_passes_what_failed_or_was_not_judged(
    saved, rows, fuel, says
):
    run = _run(saved, rows, fuel)
    found = civ.judge(run)
    assert not found.passes
    assert says in found.verdict
    assert civ.outage_left(run)
    # no cut answers a time that cannot be carried
    assert cic._judge(saved, [], []).record["passes"] is False


def test_an_open_fuel_check_hides_nothing_else_that_was_not_judged(saved):
    fuel = {
        "verdict": "not judged",
        "why": "The gensets have no fuel bus",
        "hours": 24.0,
    }
    rows = [
        _outage(0, "not judged", why="the stored energy is unknown"),
        _outage(1, "pass"),
    ]
    found = civ.judge(_run(saved, rows, fuel))
    assert not found.gaps and found.verdict.startswith(civ.ALL_JUDGED)
    assert (
        "the stored energy is unknown" in found.verdict
        and "no fuel bus" in found.verdict
    )
    assert "only the fuel is open" not in found.verdict
    alone = civ.judge(_run(saved, PASSING, fuel))
    assert not alone.passes and "only the fuel is open" in alone.verdict


def test_a_failed_fuel_check_is_a_failure_and_not_a_gap(saved):
    found = civ.judge(
        _run(saved, PASSING, {"verdict": "fail", "why": "too small", "hours": 24.0})
    )
    assert found.short and found.verdict.startswith("fails") and not found.gaps


def test_the_refusal_of_a_fuel_failure_does_not_blame_the_calculation(saved):
    _run(saved, PASSING, {"verdict": "fail", "why": "too small", "hours": 24.0})
    with pytest.raises(HTTPException) as exc:
        cic._cuts_to_apply(saved, [])
    said = str(exc.value.detail)
    assert "too small" in said and civ.NEXT_STEP in said
    assert civ.CALCULATION_FAILED not in said


def test_a_time_that_cannot_be_carried_counts_its_hours(saved):
    found = civ.judge(
        _run(saved, [_outage(0, "fail", mwh=1.0), _outage(1, "fail", mwh=2.0)])
    )
    assert len(found.fails) == 2
    assert "short by up to 2 MWh" in found.verdict


def test_an_hour_whose_window_stops_at_the_period_end_is_said(saved):
    found = civ.judge(_run(saved, [_outage(0, "pass"), _outage(1, "pass", window=2.0)]))
    assert found.passes and any(
        "only the time left was tried" in s for s in found.beside
    )


def test_a_run_without_the_table_of_the_check_is_not_a_pass(saved):
    run = _run(saved, PASSING)
    (run / D.ISLAND_OUTAGE_CSV).unlink()
    assert not civ.judge(run).passes


def test_the_loss_of_a_line_leaves_the_time_asked_open(saved):
    run = _run(saved, [_outage(0, "fail", mwh=0.175), _outage(1, "pass")])
    found = civ.judge(run, only=csl.SUDDEN)
    assert found.passes, "the loss of a line is about the moment of the loss"
    assert "does not last the 4 h asked in 1 hour" in civ.outage_left(run)


def test_the_report_names_the_failing_hours_first_and_the_fuel(saved):
    run = _run(
        saved,
        [_outage(0, "pass"), _outage(1, "fail", mwh=0.175)],
        {"verdict": "not judged", "why": "the tank content is unknown", "hours": 24.0},
    )
    assert run
    tables = {t["id"]: t for t in island_report(saved)["tables"]}
    table = tables["freq_outage"]
    assert "1 rows fail, 0 not judged" in table["title"]
    assert table["rows"][0][table["columns"].index("verdict")] == "fail"
    said = dict(tables["freq_summary"]["rows"])
    assert said["outage_failing_hours"] == "p2030 h1"
    assert said["fuel"] == "not judged for 24 h: the tank content is unknown"
    assert said["outage"] == "4 h asked, checked for seamless"
    assert "outage_rule" not in said


def test_the_summary_texts():
    assert (
        _outage_text({"sustained_h": None, "scenarios": [], "shorter_hours": 0})
        == "no time was asked"
    )
    assert "in 2 hours the period ends" in _outage_text(
        {"sustained_h": 4.0, "scenarios": ["planned"], "shorter_hours": 2}
    )
    assert (
        _fuel_text({"verdict": "not asked", "why": None, "hours": None}) == "not asked"
    )


def test_a_shortage_is_why_the_loop_ends_and_is_refused(saved):
    found = civ.judge(
        _run(saved, PASSING, {"verdict": "fail", "why": "too small", "hours": 24.0})
    )
    assert "too small" in found.stopped and civ.ALL_JUDGED not in found.stopped
    assert found.refusal.startswith(". It fails") and civ.NEXT_STEP in found.refusal
    assert found.dead_end == civ.NO_CUT_PROPOSED


def test_a_window_as_long_as_the_time_asked_says_nothing_of_the_period_end(saved):
    found = civ.judge(_run(saved, PASSING))
    assert found.passes
    assert not any("only the time left was tried" in s for s in found.beside)


@pytest.mark.parametrize(
    "rows",
    [
        [_outage(0, "fail", mwh=1.0), _outage(1, "pass")],
        [_outage(0, "not judged", why="unknown"), _outage(1, "pass")],
    ],
)
def test_the_fuel_is_not_the_only_open_point_beside_an_hour_that_is(saved, rows):
    fuel = {
        "verdict": "not judged",
        "why": "The gensets have no fuel bus",
        "hours": 24.0,
    }
    found = civ.judge(_run(saved, rows, fuel))
    assert "no fuel bus" in found.verdict
    assert "only the fuel is open" not in found.verdict


def test_a_summary_without_the_time_asked_and_the_fuel_is_judged(saved):
    run = _run(saved, PASSING)
    path = run / D.FREQ_SUMMARY_JSON
    summary = json.loads(path.read_text())
    del summary["outage"], summary["fuel"]
    path.write_text(json.dumps(summary))
    found = civ.judge(run)
    assert not any("only the time left was tried" in s for s in found.beside)
