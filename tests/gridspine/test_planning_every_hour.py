"""
The N-1 screen judges every hour of the solved project (E9-01, PR 2).

The hub fixture with one unit that stands at the highest and at the lowest
import and gives power in between: the case the two-hour pick passed.
"""

import json

import numpy as np
import pandas as pd
import pytest

from gridspine.drivers import campus_study
from gridspine.drivers.campus_study import (
    LF_PCC_CSV,
    PLANNING_CSV,
    campus_tables,
    draft_from_project,
    planning_campus,
    prepare_campus,
    rank_campus,
    size_campus,
)
from gridspine.schema.campus import HOURLY_CSV
from gridspine.schema.contracts import ContractError
from gridspine.static import parallel
from gridspine.static.planning_hours import INTACT_UNSOLVED, hour_ranges, outage_table
from tests.gridspine.test_campus_hourly import solved_hub

H = len(solved_hub().snapshots)


@pytest.mark.parametrize(
    "hours, text",
    [([], ""), ([4], "4"), ([1, 2], "1-2"), ([7, 1, 5, 6, 6], "1, 5-7")],
)
def test_hours_are_named_as_ranges(hours, text):
    assert hour_ranges(hours) == text


def test_a_long_list_of_hours_names_the_first_and_counts_the_rest():
    """Every second hour of a year: 20 named, 4,360 counted."""
    text = hour_ranges(range(0, 8760, 2))
    assert text.startswith("0, 2, 4, ") and text.endswith(", 38 and 4360 more hours")
    assert hour_ranges(range(0, 40, 2)).endswith(", 36, 38")
    assert hour_ranges(range(0, 42, 2)).endswith(", 38 and 1 more hour")


def _case(hour, loading=50.0, period=2030, **kw):
    row = dict(
        period=period,
        contingency_id="G",
        kind="unit",
        hour=hour,
        converged=True,
        islanded=False,
        load_lost_mw=0.0,
        stage2_loading_pct=loading,
        stage2_branch=f"T{hour}",
        stage2_verdict="pass",
        stage2_excursion_pu=0.0,
        angle_deg=float("nan"),
        angle_verdict="pass",
        verdict="pass",
        note="",
    )
    return {**row, **kw}


def _bad(hour, loading=50.0, **kw):
    return _case(hour, loading, verdict="fail", **kw)


NONE = dict(
    converged=False, stage2_loading_pct=float("nan"), stage2_verdict="not_solved"
)


def _row(cases, due=4):
    table = outage_table(cases, {2030: list(range(due))})
    assert len(table) == 1
    return table.iloc[0]


def test_every_kind_of_failure_names_its_own_worst_hour():
    row = _row(
        [
            _bad(0, **NONE, intact=True),
            _bad(1, 107.0, stage2_verdict="fail"),
            _bad(2, 60.0, stage2_verdict="fail", stage2_excursion_pu=0.03),
            _bad(3, 101.0, angle_deg=41.0, angle_verdict="fail"),
        ]
    )
    assert row["verdict"] == "fail" and row["failing_hours"] == "0-3"
    assert row["hours_failed"] == row["hours_judged"] == row["hours_due"] == 4
    assert (row["worst_unsolved_hour"], row["worst_unsolved_cause"]) == (
        0,
        INTACT_UNSOLVED,
    )
    assert (row["worst_loading_hour"], row["worst_loading_pct"]) == (1, 107.0)
    assert row["worst_loading_branch"] == "T1"
    assert (row["worst_voltage_hour"], row["worst_voltage_excursion_pu"]) == (2, 0.03)
    assert (row["worst_angle_hour"], row["worst_angle_deg"]) == (3, 41.0)


def test_load_cut_off_by_the_outage_comes_before_an_hour_unsolved_without_it():
    lost = dict(islanded=True, stage2_loading_pct=float("nan"))
    row = _row(
        [
            _bad(0, **NONE, intact=True),
            _bad(1, **{**NONE, **lost}, load_lost_mw=3.0),
            _bad(2, **{**NONE, **lost}, load_lost_mw=9.0),
        ],
        due=3,
    )
    assert row["worst_unsolved_hour"] == 2 and "cuts" in row["worst_unsolved_cause"]


def test_an_outage_that_holds_at_every_hour_passes_and_still_names_its_worst():
    row = _row([_case(0, 40.0), _case(1, 90.0), _case(2, 80.0), _case(3, 10.0)])
    assert row["verdict"] == "pass" and row["failing_hours"] == ""
    assert (row["hour"], row["worst_loading_hour"]) == (1, 1)
    assert pd.isna(row["worst_unsolved_hour"]) and pd.isna(row["worst_voltage_hour"])


def test_an_hour_that_was_not_judged_is_never_a_pass():
    row = _row([_case(0), _case(1), _case(3)])
    assert (row["verdict"], row["hours_judged"]) == ("not_judged", 3)
    assert _row([_case(0), _bad(1)])["verdict"] == "fail"  # a failing hour stays one


def test_nothing_screened_is_an_empty_table_with_its_columns():
    table = outage_table([], {2030: [0]})
    assert not len(table) and {"verdict", "failing_hours", "worst_loading_pct"} <= set(
        table.columns
    )


# --------------------------------------------------------------------------
# the campus run
# --------------------------------------------------------------------------


def _run(tmp_path, mid_mw=20.0):
    """
    PV stands at the highest import (hour 0) and at the lowest (hour 1,
    where the load is small) and gives ``mid_mw`` in between, so its loss only
    counts in hours the two-hour pick left out.
    """
    n = solved_hub(periods=[2030, 2040])
    k = np.arange(len(n.snapshots)) % H
    load = np.where(k == 0, 41.0, np.where(k == 1, 5.0, 40.0 + mid_mw / 2))
    pv = np.where(k < 2, 0.0, mid_mw)
    n.loads_t.p["dc_load"] = load
    n.generators_t.p["pv"] = pv
    n.storage_units_t.p["bess"] = 0.0
    n.generators_t.p["grid_supply"] = load - pv
    n.links_t.p0["grid_import"] = (load - pv) / 0.99
    n.links_t.p1["grid_import"] = -(load - pv)
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    run = tmp_path / "run"
    spec = draft_from_project(path).spec
    for t in spec["campus"]["transformers"].values():
        t["sn_mva"] = {"value": 46.0, "source": "assumed"}
    prepare_campus(run, spec, path)
    rank_campus(run, k=1)
    size_campus(run)
    return run


@pytest.fixture
def run(tmp_path):
    return _run(tmp_path)


def _table(run):
    return pd.read_csv(run / PLANNING_CSV).set_index(["period", "contingency_id"])


def _pv(run):
    return next(i for _, i in _table(run).index if "PV" in i)


def test_the_loss_of_a_unit_that_stands_at_both_extremes_is_found(run):
    out = planning_campus(run)
    row = _table(run).loc[(2030, _pv(run))]
    assert out["verdict"] == "fail" and row["verdict"] == "fail"
    assert row["failing_hours"] == f"2-{H - 1}" and row["hours_failed"] == H - 2
    assert row["worst_loading_hour"] >= 2 and row["worst_loading_pct"] > 100
    assert out["hours_total"] == out["hours_judged"] == 2 * H


def test_a_plant_without_loads_is_screened(tmp_path):
    """A plant that only exports has no load in its tables; its outages are judged all the same."""
    n = solved_hub(periods=[2030, 2040])
    n.remove("Load", list(n.loads.index))
    n.generators_t.p["pv"] = 30.0
    n.storage_units_t.p["bess"] = 0.0
    n.generators_t.p["grid_supply"] = -30.0
    n.links_t.p0["grid_import"] = -30.0 / 0.99
    n.links_t.p1["grid_import"] = 30.0
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(path).spec, path)
    rank_campus(run, k=1)
    size_campus(run)
    out = planning_campus(run)
    assert out["hours_total"] == out["hours_judged"] == 2 * H and out["cases"] > 0
    assert (_table(run)["load_lost_mw"] == 0).all()


def test_hours_run_once_for_their_like_change_nothing(run, monkeypatch):
    planning_campus(run)
    text = (run / PLANNING_CSV).read_bytes()
    screened = []
    orig = campus_study._planning_hour
    monkeypatch.setattr(
        campus_study, "_planning_hour", lambda c, at: screened.append(at) or orig(c, at)
    )
    planning_campus(run)
    once = len(screened)
    monkeypatch.setattr(
        campus_study, "alike_hours", lambda hours, *_: {h: h for h in hours}
    )
    planning_campus(run)
    assert (
        once < 2 * H == len(screened) - once
        and (run / PLANNING_CSV).read_bytes() == text
    )


def test_several_processes_give_the_same_file(run):
    seen = []
    one = planning_campus(run)
    text = (run / PLANNING_CSV).read_bytes()
    two = planning_campus(run, workers=2, progress=lambda i, n: seen.append((i, n)))
    assert two == one and (run / PLANNING_CSV).read_bytes() == text
    assert seen and seen[-1][0] == seen[-1][1]


def test_a_stop_leaves_the_earlier_result(run):
    planning_campus(run)
    text = (run / PLANNING_CSV).read_bytes()
    with pytest.raises(parallel.Stopped):
        planning_campus(run, should_stop=lambda: True)
    assert (run / PLANNING_CSV).read_bytes() == text


@pytest.mark.parametrize("error", [ContractError, ZeroDivisionError])
def test_an_error_names_its_hour_and_writes_nothing(run, monkeypatch, error):
    orig = campus_study._gc03_hour_net

    def broken(campus, rows, hour):
        if hour == 1:
            raise error("no such thing")
        return orig(campus, rows, hour)

    monkeypatch.setattr(campus_study, "_gc03_hour_net", broken)
    kind = ContractError if error is ContractError else RuntimeError
    with pytest.raises(kind, match="period 2030 hour 1: .*no such thing"):
        planning_campus(run)
    assert not (run / PLANNING_CSV).exists()


def test_an_hour_missing_from_the_tables_is_not_judged_and_never_a_pass(
    run, monkeypatch
):
    monkeypatch.setattr(campus_study, "_gc03_case_verdict", lambda r: "pass")
    assert planning_campus(run)["verdict"] == "pass"
    hourly = campus_tables(run)[0]
    hourly = hourly[(hourly["period"] != 2030) | (hourly["hour"] != 3)]
    hourly.to_csv(run / HOURLY_CSV, index=False)
    out = planning_campus(run)
    assert out["verdict"] == "incomplete"
    assert out["hours_missing"] == ["period 2030 hour 3"]
    assert (out["hours_total"], out["hours_judged"]) == (2 * H, 2 * H - 1)
    table = _table(run)
    assert (table.loc[2030]["verdict"] == "not_judged").all()
    assert (table.loc[2040]["verdict"] == "pass").all()


def test_hours_the_project_does_not_have_are_refused(run):
    hourly = campus_tables(run)[0]
    more = hourly[hourly["hour"] == 0].assign(hour=H)
    pd.concat([hourly, more]).to_csv(run / HOURLY_CSV, index=False)
    with pytest.raises(ContractError, match="prepare the run again"):
        planning_campus(run)


def test_an_hour_the_sizing_could_not_solve_fails_and_says_why(run):
    pcc = pd.read_csv(run / LF_PCC_CSV)
    hour = int(pcc[pcc["period"] == 2030]["hour"].iloc[0])
    at = (pcc["period"] == 2030) & (pcc["hour"] == hour) & (pcc["case"] == "intact")
    pcc.loc[at, "converged"] = False
    pcc.to_csv(run / LF_PCC_CSV, index=False)
    out = planning_campus(run)
    assert out["not_converged"] == [f"period 2030 hour {hour}"]
    table = _table(run).loc[2030]
    assert (table["verdict"] == "fail").all()
    solved = table[table["worst_loading_pct"].notna()]
    assert (solved["worst_unsolved_cause"] == INTACT_UNSOLVED).all() and len(solved)
    json.dumps(out)
