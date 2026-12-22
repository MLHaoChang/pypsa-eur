# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E8-15: the peak check and the readiness facts read a grid connection at its solved size where the run sizes it,
and say "not known yet" before that run."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import dispatch_status as DS
from services import workflow_tools as WT
from services.adequacy import eh_readiness as ER
from services.adequacy import grid_readiness as G
from services.adequacy import site_peak as SP
from services.adequacy.copt import solved_size

logging.getLogger("pypsa").setLevel(logging.ERROR)


def _site(
    load=28.0,
    *,
    extendable=True,
    entered=0.0,
    genset=0.0,
    grid_price=1.0,
    periods=None,
    **link,
):
    """A site bus behind one import Link, with an expensive local supply."""
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    if periods:
        n.set_snapshots(
            pd.MultiIndex.from_product([periods, hours], names=["period", "timestep"])
        )
        n.investment_periods = periods
    else:
        n.set_snapshots(hours)
    n.add("Bus", ["grid", "site"], carrier="AC")
    n.add("Generator", "market", bus="grid", p_nom=1000.0, marginal_cost=grid_price)
    n.add("Generator", "local", bus="site", p_nom=1000.0, marginal_cost=500.0)
    n.add("Generator", "genset", bus="site", p_nom=genset, marginal_cost=900.0)
    level = n.snapshots.get_level_values(0) if periods else None
    p = np.array([load[x] for x in level]) if periods else np.full(4, float(load))
    n.add("Load", "it", bus="site", p_set=pd.Series(p, index=n.snapshots))
    n.add(
        "Link",
        "grid_import",
        bus0="grid",
        bus1="site",
        p_nom=entered,
        p_nom_extendable=extendable,
        capital_cost=1.0,
        eh_role="grid_import",
        **link,
    )
    return n


def _solve(n):
    n.optimize(
        solver_name="highs",
        log_to_console=False,
        multi_investment_periods=n._multi_invest,
    )
    DS.note_zero_sizes(n)
    return n


ISLAND = {
    "units": {"genset": {"kind": "genset"}},
    "requirements": {"genset_redundancy_n": 0},
}


def _reload(n, tmp_path):
    n.export_to_netcdf(tmp_path / "n.nc")
    return pypsa.Network(tmp_path / "n.nc")


def test_a_solved_connection_counts_at_its_solved_size():
    n = _solve(_site())
    (row,) = SP.peak_check(n, None)
    assert row["energized_mw"] == pytest.approx(28.0)
    assert row["headroom_mw"] == pytest.approx(0.0, abs=1e-6) and row["unsized"] == []


def test_before_the_run_the_size_is_unknown_and_not_zero():
    n = _site(entered=50.0)
    assert solved_size(n, "Link", "grid_import") is None
    (row,) = SP.peak_check(n, None)
    assert row["headroom_mw"] is None and row["unsized"] == ["grid_import"]
    assert SP.total_connection_mw(n, ["grid_import"]) is None


def test_own_units_that_cover_the_peak_pass_and_the_connection_is_not_counted():
    (row,) = SP.peak_check(_site(genset=30.0), ISLAND)
    assert row["headroom_mw"] == pytest.approx(2.0)
    assert "grid_import not counted: the run sizes it and has not yet" in SP.describe(
        row
    )


def test_a_fixed_connection_is_its_own_size_solved_or_not():
    n = _site(extendable=False, entered=30.0)
    before = SP.peak_check(n, None)
    assert before[0]["headroom_mw"] == pytest.approx(2.0)
    n.links["p_nom_opt"] = 99.0
    assert SP.peak_check(n, None) == before


def test_a_link_added_after_the_solve_is_not_solved():
    n = _solve(_site())
    n.add(
        "Link",
        "second",
        bus0="grid",
        bus1="site",
        p_nom_extendable=True,
        eh_role="grid_import",
    )
    assert solved_size(n, "Link", "second") is None
    assert solved_size(n, "Link", "grid_import") == pytest.approx(28.0)


@pytest.mark.parametrize("remainder", [0.0, -0.0, 1e-7])
def test_a_connection_the_plan_does_not_build_is_a_solved_zero_also_after_a_save(
    tmp_path, remainder
):
    n = _solve(_site(grid_price=5000.0))
    n.links.at["grid_import", "p_nom_opt"] = remainder
    assert solved_size(n, "Link", "grid_import") == 0.0
    back = _reload(n, tmp_path)
    assert (
        "grid_import" not in back.links_t.p0.columns
    )  # the save drops a column of zeros
    assert solved_size(back, "Link", "grid_import") == 0.0
    back.remove("Link", "grid_import")
    back.add("Link", "grid_import", bus0="grid", bus1="site", p_nom_extendable=True)
    assert (
        solved_size(back, "Link", "grid_import") is None
    )  # another asset of the same name


def test_an_edit_that_clears_the_size_makes_it_unknown():
    n = _solve(_site())
    DS.note_size_cleared(n, "Link", "grid_import", 28.0, True, True)
    n.links.at["grid_import", "p_nom_opt"] = 0.0
    assert solved_size(n, "Link", "grid_import") is None


def test_a_solve_records_the_zero_sizes(monkeypatch):
    n = _solve(_site(grid_price=5000.0))
    n.meta.pop(DS.ZERO_SIZED_KEY)
    monkeypatch.setattr(WT, "_network_input_fingerprint", lambda *a, **k: "x")
    from services.solver_service import SolverConfig

    WT._record_solve_inputs(n, SolverConfig(solver_name="highs"))
    assert len(n.meta[DS.ZERO_SIZED_KEY]) == 1


def test_schedule_availability_and_efficiency_still_cut_the_solved_size():
    n = _solve(_site())
    n.links.at["grid_import", "p_max_pu"] = 0.5
    n.links.at["grid_import", "efficiency"] = 0.9
    (row,) = SP.peak_check(n, None)
    assert row["energized_mw"] == pytest.approx(14.0)
    assert row["delivered_mw"] == pytest.approx(12.6)
    (row,) = SP.peak_check(_schedule(n, 10.0), None)
    assert row["energized_mw"] == pytest.approx(10.0)


STAGES = {2030: 8.0, 2040: 28.0}


def _staged_sizes(first=10.0, second=20.0):
    n = _solve(_site(STAGES, periods=[2030, 2040]))
    n.links.at["grid_import", "p_nom_opt"] = first + second
    n.meta["vintage_results"] = {
        "Link": {
            "grid_import": {
                "initial_capacity": 0.0,
                "periods": [
                    {"build_year": 2030, "p_nom_opt": first, "lifetime": 40.0},
                    {"build_year": 2040, "p_nom_opt": second, "lifetime": 40.0},
                ],
            }
        }
    }
    return n


def test_each_period_is_checked_with_its_own_size_and_its_own_peak():
    rows = {r["period"]: r for r in SP.peak_check(_staged_sizes(), None)}
    assert rows["2030"]["energized_mw"] == pytest.approx(10.0)
    assert rows["2040"]["energized_mw"] == pytest.approx(30.0)
    assert [r["headroom_mw"] for r in rows.values()] == pytest.approx([2.0, 2.0])


def test_the_first_stage_too_small_fails_in_its_own_period():
    rows = {r["period"]: r for r in SP.peak_check(_staged_sizes(5.0, 25.0), None)}
    assert rows["2030"]["headroom_mw"] == pytest.approx(-3.0)
    assert rows["2040"]["headroom_mw"] == pytest.approx(2.0)


def test_a_connection_counts_only_while_it_is_in_service():
    n = _site(
        STAGES,
        periods=[2030, 2040],
        extendable=False,
        entered=30.0,
        build_year=2040,
        lifetime=30.0,
    )
    rows = {r["period"]: r for r in SP.peak_check(n, None)}
    assert rows["2030"]["energized_mw"] == 0.0 and rows["2040"]["energized_mw"] == 30.0


def _schedule(n, mw):
    n.links_t["eh_energization_mw"] = pd.DataFrame(
        {"grid_import": mw}, index=n.snapshots
    )
    return n


def test_the_firm_import_is_the_smallest_period_and_names_it():
    got = ER._import_firm(_schedule(_staged_sizes(), 25.0), ["grid_import"])
    assert got == {"import_firm_mw": pytest.approx(10.0), "import_firm_period": "2030"}


def test_the_firm_import_is_unknown_before_the_run():
    got = ER._import_firm(_schedule(_site(), 25.0), ["grid_import"])
    assert got == {"import_firm_mw": None, "import_unsized": ["grid_import"]}


def _row(n, tmp_path, rid="energization_peak"):
    inp = G._Inputs(tmp_path, n, None, None, None, None)
    return next(r for r in G._peak_rows(inp) if r["id"].startswith(rid))


def test_the_readiness_row_says_why_there_is_no_verdict(tmp_path):
    row = _row(_site(), tmp_path)
    assert row["verdict"] == "unknown"
    assert "The size of grid_import is not known yet: the run decides it" in row["note"]
    row = _row(_solve(_site(grid_price=5000.0)), tmp_path)
    assert row["verdict"] == "unknown" and row["note"].startswith(
        "The plan builds no grid connection"
    )
    row = _row(_site(extendable=False, entered=30.0, p_max_pu=0.0), tmp_path)
    assert row["note"].startswith("The grid connection is normally open")
    assert _row(_solve(_site()), tmp_path)["verdict"] == "pass"


def _inputs(tmp_path, n, *phases, limit=1.0):
    """The scorecard's inputs for load phases ``(cod year, MW peak to peak)`` and an oscillation limit in %."""
    inp = G._Inputs(tmp_path, n, None, None, None, None)
    rows = [
        {
            "cod": f"{y}-01-01",
            "swing_mw": 0.0,
            "oscillation": {"amplitude_mw": pp / 2, "period_s": 1.0},
        }
        for y, pp in phases
    ]
    worst = max(pp for _, pp in phases) / 2
    inp.envelope = {
        "phases": rows,
        "max": {"oscillation_amplitude_mw": worst, "oscillation_period_s": 1.0},
    }
    inp.user_limits = {"oscillation": {"value": limit, "source": "test"}}
    return inp


def _swing(*args):
    return G._oscillation_row(_inputs(*args))


def test_one_swing_for_a_connection_built_in_stages_is_not_decided(tmp_path):
    """0.2 MW is 2 % of the first 10 MW and 0.67 % of the full 30 MW, limit 1 %."""
    row = _swing(tmp_path, _staged_sizes(), (2030, 0.2))
    assert row["verdict"] == "unknown" and row["project_value"] == pytest.approx(2.0)
    assert "10 MW connection of 2030" in row["note"]
    assert "0.667 % of the full 30 MW" in row["note"]
    assert "the swing in each stage is not known" in row["note"]


def test_a_swing_known_to_be_in_the_first_stage_fails(tmp_path):
    row = _swing(tmp_path, _staged_sizes(), (2030, 0.2), (2040, 0.2))
    assert row["verdict"] == "fail" and row["project_value"] == pytest.approx(2.0)


def test_a_swing_that_grows_with_the_connection_is_judged_in_its_own_stage(tmp_path):
    row = _swing(tmp_path, _staged_sizes(), (2030, 0.05), (2040, 0.27))
    assert row["verdict"] == "pass" and row["project_value"] == pytest.approx(0.9)
    assert "30 MW connection of 2040" in row["note"]


@pytest.mark.parametrize(("swing", "verdict"), [(0.08, "pass"), (0.4, "fail")])
def test_one_swing_is_decided_where_every_stage_agrees(tmp_path, swing, verdict):
    assert _swing(tmp_path, _staged_sizes(), (2030, swing))["verdict"] == verdict


def test_one_swing_that_starts_in_the_last_stage_reads_the_full_connection(tmp_path):
    row = _swing(tmp_path, _staged_sizes(), (2040, 0.2))
    assert row["verdict"] == "pass" and row["project_value"] == pytest.approx(0.6667)


@pytest.mark.parametrize(
    ("phases", "verdict"),
    [(((2030, 0.4),), "unknown"), (((2030, 0.4), (2040, 0.4)), "fail")],
)
def test_after_the_battery_the_swing_is_read_against_its_own_stage_too(
    tmp_path, monkeypatch, phases, verdict
):
    """The battery leaves 0.2 MW peak to peak of 0.4: 2 % of 10 MW, 0.67 % of 30 MW, limit 1 %."""
    from services.adequacy import smoothing

    asked = {}

    def screen(_n, _island, envelope, *, connection_mw, **_kw):
        asked.update({ph["cod"]: connection_mw(ph["cod"]) for ph in envelope["phases"]})
        rows = [
            {"cod": ph["cod"], "units": ["bess"], "verdict": "covered", "note": ""}
            for ph in envelope["phases"]
        ]
        return {"phases": rows}

    after = {
        "step_mw": 0.0,
        "residual_step_mw": 0.0,
        "residual_amplitude_mw": 0.1,
        "period_s": 1.0,
        "covered_battery_mw": 0.0,
        "covered_ups_mw": 0.0,
        "ups_ramp_mw_per_min": 0.0,
        "ups_walk_in_s": 0.0,
    }
    monkeypatch.setattr(smoothing, "smoothing_screen", screen)
    monkeypatch.setattr(smoothing, "after_mitigation", lambda _ph: after)
    inp = _inputs(tmp_path, _staged_sizes(), *phases)
    inp.island_raw = {"units": {}}
    osc = G._oscillation_row(inp)
    ramp = {"id": "ramp_rate", "limit": 5.0, "project_value": 1.0}
    G._after_battery(inp, [ramp, osc])
    assert osc["after_battery"]["value"] == pytest.approx(2.0)
    assert osc["after_battery"]["verdict"] == verdict
    assert asked["2030-01-01"] == pytest.approx(10.0)
