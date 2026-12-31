"""E6-18: a smoothing battery kept as a StorageUnit counts against the load swing and flicker as a split Store does,
and a limit no marked battery can meet is named instead of handed on as a cut that leaves the next round without a
plan."""

from __future__ import annotations

import logging
import math
import pathlib
import queue
from types import SimpleNamespace

import pandas as pd
import pytest

from project_templates import eh_templates as T
from services.adequacy.sizing_loop_runner import SizingInputs, run_sizing
from services.dc_load_profile import dynamic_envelope
from services.solver import envelope_floors as EF
from services.solver.pcs_statcom import tag_pq_link
from services.solver.split_storage import (
    _wrap_with_split_storage,
    add_split_storage,
)
from services.solver_service import SolverConfig
from tests.test_envelope_floors import _flat, _peaks, _sol

#: cos(atan 4): what one MW of residual swing adds to the voltage-form step at X/R 4.
COS_PSI = 1 / math.sqrt(17)


@pytest.fixture(autouse=True)
def _quiet():
    logging.disable(logging.WARNING)
    yield
    logging.disable(logging.NOTSET)


# ── the rows ────────────────────────────────────────────────────────────────


def _unit(n, name="fast", role="both", mark=True, **kw):
    n.add(
        "StorageUnit",
        name,
        bus="ac",
        carrier="battery",
        **{
            "p_nom_extendable": True,
            "max_hours": 1.0,
            "efficiency_store": 0.95,
            "efficiency_dispatch": 0.9,
            "cyclic_state_of_charge": True,
            "capital_cost": 70.0,
            **kw,
        },
    )
    n.storage_units.loc[name, "eh_bess_role"] = role
    n.storage_units.loc[name, "smoothing_tier"] = float(mark)


def _solve(n, **floors):
    from types import SimpleNamespace

    from services.solver.bess_roles import _wrap_with_bess_roles

    fn = _wrap_with_bess_roles(n, _wrap_with_split_storage(n, None))
    fn = EF._wrap_with_envelope_floors(n, fn, SimpleNamespace(envelope_floors=floors))
    status, cond = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok", cond
    return n


@pytest.mark.parametrize("site", [_flat, _peaks])
@pytest.mark.parametrize(
    "floors",
    [{"power_floor_mw": 40.0}, {"power_floor_mw": 10.0, "energy_floor_mwh": 25.0}],
)
def test_a_storage_unit_smooths_as_the_same_battery_in_a_split_store(site, floors):
    unit, split = site(), site()
    _unit(unit, p_nom_max=60.0)
    add_split_storage(
        split,
        "fast",
        "ac",
        "high_c_bess",
        hours=(1.0, 1.0),
        p_nom_max=60.0,
        power_capital_cost=70.0,
        efficiency_charge=0.95,
        efficiency_discharge=0.9,
        carrier="battery",
    )
    EF.tag_store(split, "fast", smoothing_tier=True)
    _solve(unit, **floors)
    _solve(split, **floors)
    assert unit.objective == pytest.approx(split.objective, rel=1e-9)
    assert unit.storage_units.at["fast", "p_nom_opt"] == pytest.approx(
        split.links.at["fast charger", "p_nom_opt"], rel=1e-6
    )
    for var, floor in (
        ("EnvelopeFloor-p_smooth", "power_floor_mw"),
        ("EnvelopeFloor-e_smooth", "energy_floor_mwh"),
    ):
        if floor in floors:
            assert _sol(unit, var) >= floors[floor] - 1e-6
            assert _sol(split, var) >= floors[floor] - 1e-6


def test_the_smoothing_slice_is_never_sold_and_reads_no_efficiency():
    n = _peaks()
    _unit(n, p_nom_extendable=False, p_nom=60.0, max_hours=2.0)
    _solve(n, power_floor_mw=40.0, energy_floor_mwh=30.0)
    # 60 MW less the 40 MW slice, at the bus, both ways.
    assert n.storage_units_t.p_dispatch["fast"].max() == pytest.approx(20.0)
    assert n.storage_units_t.p_store["fast"].max() == pytest.approx(20.0)
    soc = n.storage_units_t.state_of_charge["fast"]
    assert soc.min() >= 15.0 - 1e-6 and soc.max() <= 120.0 - 15.0 + 1e-6


def test_both_layouts_share_one_floor():
    n = _flat()
    _unit(n, p_nom_extendable=False, p_nom=25.0)
    add_split_storage(n, "split", "ac", "high_c_bess", power_capital_cost=50.0)
    EF.tag_store(n, "split", smoothing_tier=True)
    _solve(n, power_floor_mw=40.0)
    assert n.links.at["split charger", "p_nom_opt"] == pytest.approx(15.0)


def test_a_load_side_battery_still_shifts_no_energy():
    n = _peaks()
    _unit(n, role="load_side")
    _solve(n, power_floor_mw=40.0)
    assert n.storage_units.at["fast", "p_nom_opt"] == pytest.approx(40.0)
    assert n.storage_units_t.p["fast"].abs().max() == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize(
    "role, kw, said",
    [
        ("generation_side", {}, "takes no smoothing"),
        ("", {}, "takes no smoothing"),
        ("load_side", {"standing_loss": 0.001}, "standing loss"),
        ("load_side", {"cyclic_state_of_charge": False}, "starts at 0 MWh"),
        (
            "load_side",
            {
                "cyclic_state_of_charge": False,
                "p_nom_max": 40.0,
                "state_of_charge_initial": 40.0,
            },
            "starts at 40 MWh",
        ),
    ],
)
def test_what_a_marked_battery_cannot_hold_is_refused_by_name(role, kw, said):
    n = _flat()
    _unit(n, role=role, **kw)
    with pytest.raises(EF.EnvelopeFloorsError, match=f"“fast”.*{said}"):
        _solve(n, power_floor_mw=40.0)
    _solve(n)  # an ordinary solve asks for no smoothing and is not refused


def test_an_energy_floor_or_a_flicker_cut_alone_asks_for_smoothing():
    from services.solver.sizing_cuts import tag_cuts

    refused = {"standing_loss": 0.001}
    n = _flat()
    _unit(n, role="load_side", **refused)
    with pytest.raises(EF.EnvelopeFloorsError, match="standing loss"):
        _solve(n, energy_floor_mwh=5.0)
    n.add("Link", "poc", bus0="ac", bus1="ac")
    tag_cuts(n, "poc", {"pst_rhs_mva": 1.752})
    with pytest.raises(EF.EnvelopeFloorsError, match="standing loss"):
        _solve(n)


def test_an_empty_flicker_cut_asks_for_no_smoothing():
    n = _flat()
    _unit(n, role="grid_side")
    n.add("Link", "poc", bus0="ac", bus1="ac")
    n.links["cut_pst_rhs_mva"] = math.nan
    assert not EF._asks_smoothing(n, {}) and EF.refusals(n, {}) == []
    n.links["cut_pst_rhs_mva"] = 1.0
    assert EF._asks_smoothing(n, {})


def test_a_marked_battery_leaves_a_solve_that_asks_for_no_smoothing_as_it_was():
    """The solve gets its own extra function back, not one more that adds nothing; a limit does get
    its rows."""
    n = _flat()
    _unit(n)
    n.add("Bus", "far")
    n.add("Link", "tie", bus0="ac", bus1="far")

    def user(n, snapshots):
        pass

    assert EF._wrap_with_envelope_floors(n, user, SolverConfig()) is user
    n.links["cut_pst_rhs_mva"] = math.nan
    assert EF._wrap_with_envelope_floors(n, user, SolverConfig()) is user
    n.links.loc["tie", "cut_pst_rhs_mva"] = 5.0
    assert EF._wrap_with_envelope_floors(n, user, SolverConfig()) is not user
    n.storage_units["smoothing_tier"] = False
    assert EF._wrap_with_envelope_floors(n, user, SolverConfig()) is user


@pytest.mark.parametrize("floor", ["power_floor_mw", "energy_floor_mwh"])
def test_either_floor_alone_needs_a_marked_battery_that_is_in_service(floor):
    n = _flat()
    _unit(n, mark=False)
    (said,) = EF.refusals(n, {floor: 5.0})
    assert "no battery is marked" in said and "envelope" not in said
    n = _flat()
    _unit(n, active=False)
    with pytest.raises(EF.EnvelopeFloorsError, match="out of service: “fast”"):
        _solve(n, **{floor: 5.0})


def _split_battery(n, name="split", **kw):
    add_split_storage(n, name, "ac", "high_c_bess", hours=(0.5, 1.0), **kw)
    EF.tag_store(n, name, smoothing_tier=True)


def test_a_marked_battery_out_of_service_counts_for_nothing():
    n = _flat()
    _unit(
        n, "off", role="generation_side", active=False
    )  # its role would be refused in service
    for part in ("Store", "charger", "discharger"):
        _split_battery(n, f"no {part}", p_nom_max=30.0)
        if part == "Store":
            n.stores.at["no Store", "active"] = False
        else:
            n.links.at[f"no {part} {part}", "active"] = False
    assert EF.smoothing_reach(n) == (0.0, 0.0) and not EF.has_smoothing_battery(n)
    assert EF.marked_out_of_service(n) == [
        "no Store",
        "no charger",
        "no discharger",
        "off",
    ]
    _unit(n, "on")
    assert EF.has_smoothing_battery(n) and EF.refusals(n, {"power_floor_mw": 5.0}) == []


@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize("way", ["out", "in"])
@pytest.mark.parametrize("hourly", [False, True])
def test_a_battery_at_half_its_availability_smooths_with_half_its_power(
    split, way, hourly
):
    """27 MW of smoothing need 54 MW, whether every hour or a single one has half the power."""
    n = _flat()
    if split:
        _split_battery(n)
        frame, series, attr, half = (
            n.links,
            n.links_t,
            "p_max_pu",
            0.5,
        )
        name = "split discharger" if way == "out" else "split charger"
    else:
        _unit(n)
        frame, series, name = n.storage_units, n.storage_units_t, "fast"
        attr, half = ("p_max_pu", 0.5) if way == "out" else ("p_min_pu", -0.5)
    if hourly:
        full = pd.Series(half * 2, index=n.snapshots)
        full.iloc[3] = half
        series[attr][name] = full
    else:
        frame.at[name, attr] = half
    _solve(n, power_floor_mw=27.0)
    size = (
        n.links.at["split charger", "p_nom_opt"]
        if split
        else n.storage_units.at["fast", "p_nom_opt"]
    )
    assert size == pytest.approx(54.0)
    if split:
        n.links.at["split charger", "p_nom_max"] = 40.0
    else:
        n.storage_units.at["fast", "p_nom_max"] = 40.0
    assert EF.smoothing_reach(n)[0] == pytest.approx(20.0)


def _staged(*years):
    n = _flat()
    n.set_investment_periods(list(years))
    n.investment_period_weightings["objective"] = 1.0
    n.investment_period_weightings["years"] = 5.0
    return n


def _candidate(n, name, split, build_year, cost=70.0, **kw):
    """A marked battery of either layout, 1 h, bought at ``cost`` a MW; ``kw`` goes to every part of it."""
    size = {"p_nom_max": 100.0} if "p_nom" not in kw else {}
    if not split:
        fixed = {"p_nom_extendable": False} if "p_nom" in kw else {}
        years = {"build_year": build_year, **size, **fixed, **kw}
        return _unit(n, name, capital_cost=cost, **years)
    _split_battery(n, name, **size)
    ways = [f"{name} charger", f"{name} discharger"]
    n.links.loc[ways, "build_year"] = n.stores.at[name, "build_year"] = build_year
    n.links.at[ways[0], "capital_cost"] = cost
    if "lifetime" in kw:
        n.links.loc[ways, "lifetime"] = n.stores.at[name, "lifetime"] = kw["lifetime"]
    if "p_nom" in kw:
        n.links.loc[ways, "p_nom_extendable"] = False
        n.links.loc[ways, "p_nom"] = kw["p_nom"]
        n.stores.loc[name, ["e_nom_extendable", "e_nom"]] = [False, kw["p_nom"]]


def _solve_staged(n, **floors):
    fn = EF._wrap_with_envelope_floors(
        n, _wrap_with_split_storage(n, None), SimpleNamespace(envelope_floors=floors)
    )
    done = n.optimize(
        solver_name="highs", multi_investment_periods=True, extra_functionality=fn
    )
    assert done == ("ok", "optimal")


def _bought(n, name, split):
    return (
        n.links.at[f"{name} charger", "p_nom_opt"]
        if split
        else n.storage_units.at[name, "p_nom_opt"]
    )


LAYOUTS = pytest.mark.parametrize("split", [False, True])


@LAYOUTS
@pytest.mark.parametrize("before", [0.0, 0.5])
def test_the_years_before_a_battery_is_built_do_not_hold_it_back(split, before):
    """Built in 2040 for 30 MW and 5 MWh of smoothing; its series say nothing or half for 2030, where it isn't there.
    An older battery smooths 2030 and is gone by 2040."""
    n = _staged(2030, 2040)
    late = pd.Series(1.0, index=n.snapshots)
    late.loc[2030] = before
    _candidate(n, "old", split, 2020, p_nom=30.0, lifetime=15.0)
    _candidate(n, "new", split, 2040)
    if split:
        for way in ("new charger", "new discharger"):
            n.links_t.p_max_pu[way] = late
        n.stores_t.e_max_pu["new"] = late
    else:
        n.storage_units_t.p_max_pu["new"] = late
        n.storage_units_t.p_min_pu["new"] = -late
    power, energy = EF.smoothing_reach(n)
    assert power == pytest.approx(30.0) and energy >= 5.0
    floors = {"power_floor_mw": 30.0, "energy_floor_mwh": 5.0}
    assert EF.refusals(n, floors) == []
    _solve_staged(n, **floors)
    assert _bought(n, "new", split) == pytest.approx(30.0)


@LAYOUTS
def test_a_battery_without_a_build_year_is_read_in_the_years_it_is_there(split):
    """In service from the first period, for its five years (E1-47); its series say nothing for the time after."""
    n = _staged(2030, 2040)
    _candidate(n, "new", split, 0, p_nom=30.0, lifetime=5.0)
    until = pd.Series(1.0, index=n.snapshots)
    until.loc[2040] = 0.0
    if split:
        n.stores_t.e_max_pu["new"] = until
    else:
        n.storage_units_t.p_max_pu["new"] = until
    reach = EF.smoothing_reaches(n)
    assert reach[2030][0] == pytest.approx(30.0) and reach[2030][1] > 0.0
    assert reach[2040] == (0.0, 0.0)


@LAYOUTS
@pytest.mark.parametrize(
    "floors",
    [
        {"power_floor_mw": 30.0},
        {"energy_floor_mwh": 5.0},
        {"power_floor_mw": 30.0, "energy_floor_mwh": 5.0},
    ],
)
def test_a_battery_that_comes_later_smooths_no_earlier_year(split, floors):
    n = _staged(2030, 2040)
    _candidate(n, "new", split, 2040)
    assert EF.smoothing_reach(n) == (0.0, 0.0)
    why = EF.refusals(n, floors)
    assert len(why) == 1 and "none is in service in 2030. Plan one" in why[0]
    with pytest.raises(EF.EnvelopeFloorsError, match="2030"):
        _solve_staged(n, **floors)


@LAYOUTS
def test_the_floor_holds_in_each_period(split):
    """GK A2's example: 40 MW, one candidate for 2027 and a cheaper one for 2035. Before, 0 MW and 40 MW were bought."""
    n = _staged(2027, 2035)
    _candidate(n, "first", split, 2027, cost=100.0)
    _candidate(n, "second", split, 2035, cost=10.0)
    _solve_staged(n, power_floor_mw=40.0)
    assert _bought(n, "first", split) == pytest.approx(40.0)
    assert _bought(n, "second", split) == pytest.approx(0.0, abs=1e-6)


@LAYOUTS
def test_a_battery_that_retires_is_followed_by_another(split):
    n = _staged(2027, 2035)
    _candidate(n, "first", split, 2027, lifetime=8.0)
    _candidate(n, "second", split, 2035)
    _solve_staged(n, power_floor_mw=40.0)
    assert _bought(n, "first", split) == pytest.approx(40.0)
    assert _bought(n, "second", split) == pytest.approx(40.0)


def test_the_reach_is_that_of_the_period_with_the_least():
    n = _staged(2027, 2035)
    _candidate(n, "first", False, 2027, p_nom=10.0)
    _candidate(n, "second", False, 2035, p_nom=30.0)
    assert EF.smoothing_reaches(n) == {2027: (10.0, 10.0), 2035: (40.0, 40.0)}
    assert EF.smoothing_reach(n) == (10.0, 10.0)
    assert EF.least_smoothing(n, {"first": 7.0, "second": 30.0}) == pytest.approx(7.0)


def test_a_plan_whose_batteries_stay_the_same_has_one_row_as_before():
    n = _staged(2027, 2035)
    _candidate(n, "first", False, 2027)
    _solve_staged(n, power_floor_mw=40.0, energy_floor_mwh=5.0)
    rows = [c for c in n.model.constraints if c.startswith("envelope_floors_")]
    assert {"envelope_floors_power", "envelope_floors_energy"} <= set(rows)
    assert not [c for c in rows if c.endswith(("-2027", "-2035"))]


def test_the_flicker_limit_holds_in_each_period_too():
    """A swing of 40 MW of which 10 may stay at X/R 4: the first period needs its 30 MW itself."""
    from services.solver import sizing_cuts as SC

    n = _staged(2027, 2035)
    link = "import"
    n.add("Bus", "grid")
    n.add("Link", link, bus0="grid", bus1="ac", p_nom=200.0)
    n.add("Generator", "supply", bus="grid", p_nom=200.0, marginal_cost=40.0)
    SC.tag_cuts(
        n,
        link,
        {"pst_rhs_mva": 10.0 * COS_PSI},
        swing_mw=40.0,
        tan_phi_swing=0.0,
        xr=4.0,
    )
    _candidate(n, "first", False, 2027, cost=100.0)
    _candidate(n, "second", False, 2035, cost=10.0)
    fn = SC._wrap_with_sizing_cuts(
        n, EF._wrap_with_envelope_floors(n, None, SimpleNamespace(envelope_floors=None))
    )
    done = n.optimize(
        solver_name="highs", multi_investment_periods=True, extra_functionality=fn
    )
    assert done == ("ok", "optimal")
    assert _bought(n, "first", False) == pytest.approx(30.0)
    assert _bought(n, "second", False) == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize(
    ("second", "floors", "old"),
    [
        (2035, {"power_floor_mw": 40.0}, True),
        (2027, {"power_floor_mw": 40.0}, False),
        (2035, {}, False),
    ],
)
def test_a_plan_from_before_reads_out_of_date_where_the_batteries_differ_by_period(
    second, floors, old
):
    from services.solver import solve_rules

    n = _staged(2027, 2035)
    _candidate(n, "first", False, 2027)
    _candidate(n, "second", False, second)
    cfg = SimpleNamespace(envelope_floors=floors)
    assert solve_rules._smoothing_per_period(n, cfg) is old
    assert not solve_rules._smoothing_per_period(_flat(), cfg)


@pytest.mark.parametrize(
    ("batteries", "swings", "old"),
    [
        # GK GridSpine: only 2035 swings and only "second" serves it; the plan from before bought 40 MW of "first".
        ({"first": (2027, 8.0), "second": (2035, 30.0)}, (2035,), True),
        # The same battery in both years that swing, another one in the year without the load.
        ({"always": (2027, 30.0), "between": (2031, 4.0)}, (2027, 2035), True),
        ({"always": (2027, 30.0)}, (2027, 2035), False),
        # Second pass: before, "late" had to hold its slice in 2027 and 2031 too, where its series may leave it no room.
        ({"always": (2027, 30.0), "late": (2035, 30.0)}, (2035,), True),
    ],
)
def test_a_plan_from_before_is_out_of_date_where_a_period_has_fewer_batteries_than_the_plan(
    batteries, swings, old
):
    from services.solver import solve_rules

    n = _staged(2027, 2031, 2035)
    _hall(n, *swings)
    for name, (year, lifetime) in batteries.items():
        _candidate(n, name, False, year, lifetime=lifetime)
    cfg = SimpleNamespace(envelope_floors={"power_floor_mw": 40.0})
    assert solve_rules._smoothing_per_period(n, cfg) is old


def test_a_battery_with_an_hour_without_power_reaches_nothing_however_large():
    n = _flat()
    _unit(n, p_max_pu=0.0)
    assert EF.smoothing_reach(n)[0] == 0.0


def test_a_battery_without_a_build_year_reaches_what_it_can_from_the_first_period_on():
    n = _flat()
    _unit(n, p_nom_max=40.0, lifetime=5.0)
    n.set_investment_periods([2030, 2040])
    n.storage_units_t.p_max_pu["fast"] = 0.5
    n.storage_units_t.p_min_pu["fast"] = -0.5
    n.storage_units_t.p_max_pu.loc[2040, "fast"] = 0.0  # its life has ended
    reach = EF.smoothing_reaches(n)
    assert reach[2030][0] == pytest.approx(20.0) and reach[2040][0] == 0.0


def test_a_marked_store_without_its_charger_adds_no_reach():
    n = _flat()
    n.add("Store", "bare", bus="ac", e_nom=10.0)
    EF.tag_store(n, "bare", smoothing_tier=True)
    assert EF.smoothing_reach(n) == (0.0, 0.0)


def test_a_start_level_inside_the_band_and_a_loss_on_a_battery_that_may_recharge_are_fine():
    n = _flat()
    _unit(
        n,
        role="load_side",
        cyclic_state_of_charge=False,
        p_nom_max=40.0,
        state_of_charge_initial=20.0,
    )
    _solve(n, power_floor_mw=40.0, energy_floor_mwh=30.0)
    assert EF.smoothing_reach(n) == (40.0, 40.0)
    n = _flat()
    _unit(n, role="both", standing_loss=0.001)
    _solve(n, power_floor_mw=40.0, energy_floor_mwh=30.0)


def test_the_batterys_hours_count_in_its_size_its_band_and_its_reach():
    """Two hours: 60 MWh of smoothing needs 30 MW, and a start level of 50 of 80 MWh leaves 60."""
    n = _flat()
    _unit(n, max_hours=2.0)
    _solve(n, energy_floor_mwh=60.0)
    assert n.storage_units.at["fast", "p_nom_opt"] == pytest.approx(30.0)
    n = _flat()
    start = {"cyclic_state_of_charge": False, "state_of_charge_initial": 50.0}
    _unit(n, role="load_side", max_hours=2.0, p_nom_max=40.0, **start)
    assert EF.smoothing_reach(n) == (40.0, 60.0)
    _solve(n, power_floor_mw=40.0, energy_floor_mwh=60.0)
    n = _flat()
    add_split_storage(n, "split", "ac", "high_c_bess", p_nom_max=10.0, hours=(0.5, 0.5))
    EF.tag_store(n, "split", smoothing_tier=True)
    assert EF.smoothing_reach(n) == pytest.approx((10.0, 5.0))


@pytest.mark.parametrize(
    "year, each, reset, fixed",
    [
        (False, True, False, False),  # each period ends as it starts
        (False, True, True, False),  # the cycle comes before the reset
        (True, False, False, False),
        (True, False, True, True),  # every period starts at the given level
        (False, False, False, True),
    ],
)
def test_with_periods_the_per_period_switches_decide_the_start_level(
    year, each, reset, fixed
):
    n = _flat()
    _unit(
        n,
        role="load_side",
        p_nom_max=20.0,
        cyclic_state_of_charge=year,
        cyclic_state_of_charge_per_period=each,
        state_of_charge_initial_per_period=reset,
    )
    # Without periods only the switch of the year counts.
    assert bool(EF.refusals(n, {"power_floor_mw": 5.0})) is not year
    n.set_investment_periods([2030, 2040])
    assert bool(EF.refusals(n, {"power_floor_mw": 5.0})) is fixed
    fn = EF._wrap_with_envelope_floors
    if not fixed:
        n.investment_period_weightings["objective"] = 1.0
        from types import SimpleNamespace

        user = fn(n, None, SimpleNamespace(envelope_floors={"power_floor_mw": 5.0}))
        status, _ = n.optimize(
            solver_name="highs", multi_investment_periods=True, extra_functionality=user
        )
        assert status == "ok"


def test_a_battery_that_may_recharge_starts_where_it_likes():
    n = _flat()
    _unit(n, role="both", cyclic_state_of_charge=False)
    _solve(n, power_floor_mw=40.0, energy_floor_mwh=30.0)
    assert EF.smoothing_reach(n) == (math.inf, math.inf)


def test_the_reach_is_the_largest_size_of_every_marked_battery():
    n = _flat()
    assert EF.smoothing_reach(n) == (0.0, 0.0)
    _unit(n, "new", p_nom_max=19.0)
    _unit(n, "there", p_nom_extendable=False, p_nom=5.0, max_hours=2.0)
    _unit(n, "ups", mark=False, p_nom_extendable=False, p_nom=40.0)
    assert EF.smoothing_reach(n) == (24.0, 29.0)
    n.storage_units.at["new", "p_nom_set"] = 7.0
    assert EF.smoothing_reach(n) == (12.0, 17.0)
    n.storage_units.at["there", "p_nom_set"] = 9.0  # read only where the size is open
    assert EF.smoothing_reach(n) == (12.0, 17.0)
    add_split_storage(n, "split", "ac", "high_c_bess", p_nom_max=10.0, hours=(0.5, 1.0))
    EF.tag_store(n, "split", smoothing_tier=True)
    n.stores.loc["split", ["e_min_pu", "e_max_pu"]] = [0.1, 0.9]
    assert EF.smoothing_reach(n) == pytest.approx((22.0, 25.0))
    _unit(n, "open")
    assert EF.smoothing_reach(n) == (math.inf, math.inf)


def test_the_mark_enters_the_fingerprint_only_when_set():
    from tests.test_sizing_loop_runner import _fingerprints

    n = _flat()
    _unit(n, mark=False)
    del n.storage_units["smoothing_tier"]
    before = _fingerprints(n, SolverConfig())
    n.storage_units["smoothing_tier"] = 0.0
    assert _fingerprints(n, SolverConfig()) == before
    n.storage_units.at["fast", "smoothing_tier"] = 1.0
    after = _fingerprints(n, SolverConfig())
    assert all(a != b for a, b in zip(after, before))


def test_the_mark_goes_with_a_battery_that_is_split():
    from services.solver.split_storage import migrate_storage_unit

    n = _flat()
    _unit(n, p_nom_max=60.0)
    migrate_storage_unit(n, "fast")
    assert EF.smoothing_units(n) == [] and EF.has_smoothing_battery(n)
    _solve(n, power_floor_mw=40.0)
    assert _sol(n, "EnvelopeFloor-p_smooth") == pytest.approx(40.0)


# ── the data centre template ────────────────────────────────────────────────


def _template(**battery):
    """The template with its own training load, as the integrated run gives it to the sizing."""
    from routers.projects import _solver_config_from_dict

    spec, _ = T.dc_load_create("eh_datacenter", {})
    n = T.BUILDERS["eh_datacenter"](load_spec=spec)
    for col, v in battery.items():
        n.storage_units.at["bess_smoothing_new", col] = v
    tag_pq_link(
        n,
        "grid_import",
        x_pu=0.12,
        pf=0.95,
        s_n_mva=40.0,
        p_cap_mw=40.0,
        pf_req=0.95,
        statcom_capital_cost=10_000.0,
    )
    cfg = _solver_config_from_dict(T.solver_config("eh_datacenter"))
    inp = SizingInputs(
        link="grid_import",
        envelope=dynamic_envelope(spec),
        ramp_mw_per_min=4.0,
        sk_mva=250.0,
        pst_limit=1.0,
        transformer_library_mva=(40.0, 63.0, 80.0),
        xr=4.0,
        reduce=False,
    )
    return n, cfg, inp


def _size(**battery):
    """The sizing with the template's own files, as a project made from it has them."""
    return run_sizing(
        *_template(**battery),
        storage_dir=pathlib.Path(T.__file__).parent / "eh_datacenter",
    )


def _check(out, name, k=-1):
    return next(c for c in out["rounds"][k]["checks"] if c["name"] == name)


def test_the_template_marks_its_smoothing_battery_and_never_the_ups():
    for tid in ("eh_datacenter", "eh_datacenter_staged"):
        n = T.BUILDERS[tid]()
        assert EF.smoothing_units(n) == ["bess_smoothing_new"]


def test_the_template_buys_the_battery_its_load_swing_needs():
    """Swing 23.4 + 3.6 = 27 MW. Pst 1.0 at 60 changes a minute and 250 / 1.1 MVA allows a step of 1.752 MVA."""
    out = _size()
    assert out["status"] == "converged", out["verdict"]
    first = _check(out, "pst", 0)
    assert first["cut"]["pst_rhs_mva"] == pytest.approx(1.752, abs=5e-4)
    assert first["value"] > 1.0
    assert out["final"]["sizes"]["p_sm"] == pytest.approx(27.0, abs=1e-6)
    assert _check(out, "pst")["value"] <= 1.0 + 1e-6
    # The battery alone does not pass: 2.7 Mvar of reactive swing is left. The plan buys dynamic
    # reactive power (the STATCOM slice) for it: 2.7 - 1.752 / sin(atan 4) = 0.894 Mvar or more.
    q_dyn = out["final"]["sizes"]["q_dyn"]
    assert 2.7 - 1.7519 / (4 * COS_PSI) == pytest.approx(0.894, abs=1e-3)
    assert q_dyn >= 0.894 - 1e-3
    # What did not judge is named: the project has no campus model.
    assert out["not_run"] == [
        "campus_flow",
        "campus_reactive",
        "grid_readiness",
        "gfm_tuning",
    ]
    assert all(name in out["verdict"] for name in out["not_run"])


def test_an_unmarked_battery_is_named_and_no_cut_is_handed_on():
    out = _size(smoothing_tier=0.0)
    assert out["status"] == "unresolved" and len(out["rounds"]) == 1
    pst = _check(out, "pst")
    assert pst["lever"] == "none" and not pst.get("cut")
    # Not met, never "not judged": it fails with its figure and the limit.
    assert not pst["ok"] and "pst" in out["failing"] and "pst" not in out["not_run"]
    assert pst["value"] == pytest.approx(5.23, abs=0.01) and pst["limit"] == 1.0
    assert "Not counted: reactive power that swings against the load" in pst["note"]
    assert f"{27 * COS_PSI:.4g} MVA" in pst["note"] and "1.752 MVA" in pst["note"]
    for text in (pst["note"], _check(out, "smoothing")["note"], out["verdict"]):
        assert "“bess_smoothing_new”" in text and "not marked" in text


@pytest.mark.parametrize("largest, reaches", [(19.0, False), (21.0, True)])
def test_flicker_hands_on_a_cut_only_when_the_batteries_can_reach_it(largest, reaches):
    """27 - 1.752 x sqrt(17) = 19.78 MW, with the reactive swing covered in full."""
    assert 19.0 < 27 - 1.7519 / COS_PSI < 21.0
    out = _size(p_nom_max=largest)
    pst = _check(out, "pst", 0)
    assert bool(pst.get("cut")) is reaches
    assert (pst["lever"] == "none") is not reaches
    # The smoothing floor needs all 27 MW, which neither reaches.
    smoothing = _check(out, "smoothing", 0)
    assert smoothing["lever"] == "none"
    assert (
        f"27 MW is needed, but the smoothing batteries reach {largest:g} MW at most. Raise their largest size"
        in smoothing["note"]
    )
    assert out["status"] == "unresolved"


def _more(n, **kw):
    n.add(
        "StorageUnit",
        "big",
        bus=n.storage_units.at["bess_smoothing_new", "bus"],
        carrier="battery",
        p_nom_extendable=True,
        p_nom_max=100.0,
        max_hours=1.0,
        cyclic_state_of_charge=True,
        **kw,
    )
    n.storage_units.loc["big", ["eh_bess_role", "smoothing_tier"]] = ["load_side", 1.0]


def test_a_larger_battery_out_of_service_does_not_help_the_sizing():
    n, cfg, inp = _template(p_nom_max=19.0)
    _more(n, active=False)
    out = run_sizing(
        n, cfg, inp, storage_dir=pathlib.Path(T.__file__).parent / "eh_datacenter"
    )
    assert out["status"] == "unresolved" and len(out["rounds"]) == 1
    assert "reach 19 MW at most" in _check(out, "smoothing")["note"]


def test_the_only_battery_out_of_service_is_named_as_such():
    out = _size(active=False)
    for name in ("smoothing", "pst"):
        assert "“bess_smoothing_new” is out of service" in _check(out, name)["note"]


@pytest.mark.parametrize("largest, converges", [(60.0, True), (27.0, False)])
def test_the_sizing_reads_the_availability_of_the_battery(largest, converges):
    out = _size(p_nom_max=largest, p_max_pu=0.5)
    if converges:
        assert out["status"] == "converged", out["verdict"]
        assert out["final"]["sizes"]["p_sm"] == pytest.approx(27.0, abs=1e-6)
    else:
        assert "reach 13.5 MW at most" in _check(out, "smoothing", 0)["note"]
        assert out["status"] == "unresolved" and len(out["rounds"]) == 1


def test_a_flicker_cut_never_asks_for_less_than_the_batteries_can_leave():
    """The limit tightened by an earlier round would fall below the least step of 20.5 MW of batteries."""
    from services.adequacy import sizing_loop_runner as SLR

    n, _, inp = _template(p_nom_max=20.5)
    sizes = {"p_sm": 0.0, "q_dyn": 0.0}
    out = SLR._pst(n, inp, {"cuts": {"pst_rhs_mva": 0.5}}, sizes, {None: 0.0})
    assert out["cut"]["pst_rhs_mva"] == pytest.approx(6.5 * COS_PSI)


def test_two_figures_that_round_alike_get_more_digits():
    from services.adequacy.sizing_loop_runner import _apart

    assert _apart(27.0, 20.0) == ("27", "20")
    assert _apart(27.0012, 27.0009) == ("27.0012", "27.0009")


def test_an_energy_floor_out_of_reach_is_named_too():
    out = _size(max_hours=0.01)
    assert out["status"] == "unresolved"
    assert "MWh is needed" in _check(out, "smoothing", 0)["note"]


def test_the_control_sheet_lists_the_battery():
    from services.control_settings import tiers_from_solved

    n = _flat()
    _unit(n, role="load_side", max_hours=2.0)
    _solve(n, power_floor_mw=40.0, energy_floor_mwh=30.0)
    (tier,) = tiers_from_solved(n)
    assert tier["name"] == "fast" and tier["tier"] and not tier["backup"]
    assert (tier["p_mw"], tier["e_mwh"]) == pytest.approx((40.0, 80.0))
    assert tier["p_sm_mw"] == pytest.approx(40.0)
    assert tier["e_sm_mwh"] >= 30.0 - 1e-6
    assert tier["latency_s"] > 0


@pytest.mark.parametrize("mark", [0.0, math.nan, None])
def test_an_unmarked_battery_is_split_without_a_mark(mark):
    from services.solver.split_storage import migrate_storage_unit

    n = _flat()
    _unit(n, p_nom_max=60.0, mark=False)
    if mark is None:
        del n.storage_units["smoothing_tier"]
    else:
        n.storage_units.loc["fast", "smoothing_tier"] = mark
    migrate_storage_unit(n, "fast")
    assert "fast" in n.stores.index and not EF.has_smoothing_battery(n)


def test_the_control_sheet_names_a_battery_the_solve_did_not_size():
    from services.control_settings import ControlSettingsError, tiers_from_solved

    n = _flat()
    _unit(n)
    with pytest.raises(
        ControlSettingsError, match="^StorageUnit 'fast' .* no solved model"
    ):
        tiers_from_solved(n)
    _solve(n, power_floor_mw=40.0)
    _unit(n, "later")
    with pytest.raises(
        ControlSettingsError, match="^StorageUnit 'later' .* the model has no"
    ):
        tiers_from_solved(n)


def test_the_control_sheet_stays_when_nothing_asks_for_smoothing():
    from services.control_settings import tiers_from_solved

    n = _flat()
    _unit(n, p_nom_extendable=False, p_nom=10.0)
    (row,) = tiers_from_solved(_solve(n))
    assert (row["p_sm_mw"], row["e_sm_mwh"], row["p_mw"]) == (0.0, 0.0, 10.0)


def test_a_storage_units_power_flow_type_is_not_read_as_a_converter_control():
    from services.adequacy.spectrum import store_latency

    n = _flat()
    _unit(n, control="PV")
    alone = store_latency(n, "fast")
    assert alone[1].endswith("assumed for a battery")
    add_split_storage(n, "split", "ac", technology="high_c_bess")
    n.stores["control"] = ""
    assert store_latency(n, "fast") == alone
    n.stores.loc["split", "control"] = "grid_forming"
    assert store_latency(n, "split")[1].endswith(
        "from the store's control grid_forming"
    )
    assert store_latency(n, "fast") == alone


def test_the_sizing_says_which_period_falls_short():
    from services.adequacy import sizing_loop_runner as R

    n = _staged(2027, 2035)
    _candidate(n, "first", False, 2027, p_nom=10.0)
    _candidate(n, "second", False, 2035, p_nom=30.0)
    said = R._out_of_reach(n, 40.0)
    assert (
        "40 MW is needed, but the smoothing batteries reach 10 MW at most in 2027."
        in said
    )
    assert R._out_of_reach(n, 10.0) is None
    n.storage_units.at["first", "build_year"] = 2035
    assert R._out_of_reach(n, 5.0) == (
        "No smoothing battery is in service in 2027. Plan one with a build year of 2027 or earlier and a lifetime "
        "that covers these periods, or lower the load swing. " + EF.SWING_UNKNOWN
    )
    assert R._out_of_reach(n, 0.0) is None
    n.storage_units.at["first", "build_year"] = 2027
    n.storage_units.at["second", "p_nom"] = 0.0
    assert "reach 10 MW at most. Raise" in R._out_of_reach(n, 40.0)


def test_the_solved_smoothing_is_that_of_the_period_with_the_least():
    from services.adequacy import sizing_loop_runner as R

    n = _staged(2027, 2035)
    _candidate(n, "first", False, 2027)
    _candidate(n, "second", False, 2035, p_nom=30.0)
    _solve_staged(n, power_floor_mw=40.0, energy_floor_mwh=5.0)
    held = n.model.variables["EnvelopeFloor-p_smooth"].solution.to_series()
    assert R._smoothed(n, "EnvelopeFloor-p_smooth") == pytest.approx(held["first"])
    assert R._smoothed(n, "EnvelopeFloor-p_smooth") >= 40.0 - 1e-6
    assert R._smoothed(n, "EnvelopeFloor-unknown") == 0.0


def _hall(n, *years):
    """The IT load, 20 MW in these years and nothing in the others."""
    there = n.snapshots.get_level_values(0).isin(years)
    n.add("Load", "it_load", bus="ac", p_set=[20.0 * on for on in there])


@LAYOUTS
@pytest.mark.parametrize(
    ("years", "first"), [((2035,), 0.0), ((2027, 2035), 40.0), ((), 40.0)]
)
def test_a_year_without_the_swinging_load_needs_no_battery(split, years, first):
    """A hall from 2035 on needs its 40 MW then, and one in both years needs them in both. A hall that never takes
    power says nothing about the swing, so every year needs them."""
    n = _staged(2027, 2035)
    n.generators["p_nom"] = n.generators["p_nom"].clip(lower=500.0)
    _hall(n, *years)
    _candidate(n, "early", split, 2027, lifetime=8.0)
    _candidate(n, "late", split, 2035)
    assert EF.swing_note(n) == ("" if years else EF.SWING_UNKNOWN)
    _solve_staged(n, power_floor_mw=40.0)
    assert _bought(n, "early", split) == pytest.approx(first, abs=1e-6)
    assert _bought(n, "late", split) == pytest.approx(40.0)


def test_only_a_year_with_the_swinging_load_is_refused_without_a_battery():
    n = _staged(2027, 2035)
    _candidate(n, "late", False, 2035)
    floors = {"power_floor_mw": 40.0}
    assert EF.refusals(n, floors)[0].endswith(EF.SWING_UNKNOWN)
    _hall(n, 2035)
    assert EF.refusals(n, floors) == [] and EF.smoothing_reach(n)[0] == 100.0
    n.loads.at["it_load", "active"] = False
    assert "2027" in EF.refusals(n, floors)[0]
    n.loads.at["it_load", "active"] = True
    n.loads_t.p_set["it_load"] = 20.0
    why = EF.refusals(n, floors)
    assert "none is in service in 2027" in why[0] and EF.SWING_UNKNOWN not in why[0]


def test_the_flicker_limit_leaves_out_a_year_without_the_swinging_load():
    from services.solver import sizing_cuts as SC

    n = _staged(2027, 2035)
    n.add("Bus", "grid")
    n.add("Link", "import", bus0="grid", bus1="ac", p_nom=200.0)
    n.add("Generator", "supply", bus="grid", p_nom=200.0, marginal_cost=40.0)
    SC.tag_cuts(
        n,
        "import",
        {"pst_rhs_mva": 10.0 * COS_PSI},
        swing_mw=40.0,
        tan_phi_swing=0.0,
        xr=4.0,
    )
    _hall(n, 2035)
    _candidate(n, "early", False, 2027, lifetime=8.0)
    _candidate(n, "late", False, 2035)
    fn = SC._wrap_with_sizing_cuts(
        n, EF._wrap_with_envelope_floors(n, None, SimpleNamespace(envelope_floors=None))
    )
    done = n.optimize(
        solver_name="highs", multi_investment_periods=True, extra_functionality=fn
    )
    assert done == ("ok", "optimal")
    assert _bought(n, "early", False) == pytest.approx(0.0, abs=1e-6)
    assert _bought(n, "late", False) == pytest.approx(30.0)


def test_a_solve_without_a_smallest_smoothing_says_nothing_about_it():
    n = _staged(2027, 2035)
    _candidate(n, "late", False, 2035)
    assert EF.refusals(n, {}) == []
    assert EF.refusals(_staged(2027, 2035), {}) == []


@pytest.mark.parametrize(
    ("hall", "floor", "said"),
    [(False, 40.0, True), (True, 40.0, False), (False, 0.0, False)],
)
def test_the_log_says_when_the_swinging_load_is_not_known(hall, floor, said):
    n = _staged(2027, 2035)
    n.generators["p_nom"] = n.generators["p_nom"].clip(lower=500.0)
    _candidate(n, "both", True, 2027)
    if hall:
        _hall(n, 2027, 2035)
    log = queue.Queue()
    EF.set_run_hours_cap(n, n.generators.index[0], 8760.0)  # rows of another kind
    fn = EF._wrap_with_envelope_floors(
        n,
        _wrap_with_split_storage(n, None),
        SimpleNamespace(envelope_floors={"power_floor_mw": floor}),
        log_queue=log,
    )
    done = n.optimize(
        solver_name="highs", multi_investment_periods=True, extra_functionality=fn
    )
    assert done == ("ok", "optimal")
    assert (EF.SWING_UNKNOWN in " ".join(map(str, log.queue))) is said


def test_a_plan_of_one_period_has_nothing_to_say_about_the_swinging_load():
    n = T.BUILDERS["eh_datacenter"]()
    n.remove("Load", "it_load")
    assert EF.swing_note(n) == ""


@pytest.mark.parametrize("floor", [40.0, 0.0])
def test_a_floor_never_drops_out_of_the_model_without_a_word(monkeypatch, floor):
    """The refusals come first; should one ever miss a period without a battery, building the rows stops as well."""
    n = _staged(2027, 2035)
    n.generators["p_nom"] = n.generators["p_nom"].clip(lower=500.0)
    EF.set_run_hours_cap(n, n.generators.index[0], 8760.0)
    _candidate(n, "late", False, 2035)
    monkeypatch.setattr(EF, "refusals", lambda *_: [])
    if floor:
        with pytest.raises(EF.EnvelopeFloorsError, match="in service in 2027"):
            _solve_staged(n, power_floor_mw=floor)
    else:
        _solve_staged(n, power_floor_mw=floor)


@LAYOUTS
def test_an_older_plan_whose_battery_was_held_back_in_years_without_it_is_out_of_date(
    split,
):
    """Second pass: half the power entered for 2030, built in 2040, the IT load only in 2040. 60 MW before, 30 now."""
    from services.solver import solve_rules

    n = _staged(2030, 2040)
    _hall(n, 2040)
    _candidate(n, "new", split, 2040)
    late = pd.Series(1.0, index=n.snapshots)
    late.loc[2030] = 0.5
    if split:
        for way in ("new charger", "new discharger"):
            n.links_t.p_max_pu[way] = late
    else:
        n.storage_units_t.p_max_pu["new"] = late
        n.storage_units_t.p_min_pu["new"] = -late
    cfg = SimpleNamespace(envelope_floors={"power_floor_mw": 30.0})
    assert solve_rules._smoothing_per_period(n, cfg) is True
    _solve_staged(n, power_floor_mw=30.0)
    assert _bought(n, "new", split) == pytest.approx(30.0)


def _reserve_plan():
    """20 MWh of reserve: R until 2040, S from 2040, which also smooths; S has a lowest charge of a tenth."""
    n = _staged(2030, 2040)
    _candidate(n, "R", True, 2030, lifetime=10.0)
    _candidate(n, "S", True, 2040)
    EF.tag_store(n, "R", smoothing_tier=False, backup_reserve=True)
    EF.tag_store(n, "S", backup_reserve=True)
    n.stores["e_min_pu"] = 0.1
    n.stores.loc[["R", "S"], ["capital_cost", "e_nom_max"]] = [1.0, 500.0]
    n.links.loc[["R discharger", "S discharger"], "efficiency"] = 1.0
    return n


def test_a_battery_out_of_service_takes_nothing_from_the_backup_reserve():
    """0.9 of R's size is usable, so 20 MWh of reserve need 22.2 MWh; what S keeps for itself from 2040 is no loss in
    2030."""
    from services.solver import solve_rules

    n = _reserve_plan()
    n.links.loc[["R charger", "S charger"], "p_nom_max"] = 100.0
    floors = {"backup_mwh": 20.0}
    assert solve_rules._smoothing_per_period(n, SimpleNamespace(envelope_floors=floors))
    _solve_staged(n, **floors)
    assert n.stores.at["R", "e_nom_opt"] == pytest.approx(20.0 / 0.9)
    assert n.stores.at["S", "e_nom_opt"] == pytest.approx(20.0 / 0.9)


@pytest.mark.parametrize("part", ["store", "discharger"])
def test_a_period_without_a_battery_for_the_reserve_is_named(part):
    n = _reserve_plan()
    if part == "store":
        n.stores.at["R", "active"] = False
    else:
        n.links.at["R discharger", "active"] = False
    (why,) = EF.refusals(n, {"backup_mwh": 20.0})
    assert why.startswith("The backup reserve has to be there in every period")
    assert "in service in 2030. Plan one with a build year of 2030 or earlier" in why


def test_a_reserve_that_is_there_all_along_leaves_older_plans_alone():
    from services.solver import solve_rules

    n = _reserve_plan()
    none = SimpleNamespace(envelope_floors={"backup_mwh": 0.0})
    assert solve_rules._smoothing_per_period(n, none) is False  # nothing to hold
    n.links.loc[["R charger", "R discharger"], "lifetime"] = 30.0
    n.stores.at["R", "lifetime"] = 30.0
    EF.tag_store(n, "S", smoothing_tier=False, backup_reserve=False)
    cfg = SimpleNamespace(envelope_floors={"backup_mwh": 20.0})
    assert solve_rules._smoothing_per_period(n, cfg) is False
    assert EF.refusals(n, {"backup_mwh": 20.0}) == []


def _phase(cod, mw, amplitude=0.0):
    return {
        "cod": cod,
        "swing_mw": mw,
        "oscillation": {"amplitude_mw": amplitude, "period_s": 2.0},
    }


def _two_swings(*phases, simulated=None):
    """What the sizing reads: 40 MW from 2027, 100 MW from 2035."""
    phases = phases or (_phase("2027-01-01", 40.0), _phase("2035-01-01", 100.0))
    return SimpleNamespace(
        envelope={"phases": list(phases)},
        ramp_mw_per_min=10.0,
        simulated_floors=simulated,
    )


@pytest.mark.parametrize(
    "cods, periods, running",
    [
        (("2027-01-01", "2035-01-01"), (2027, 2035), ([0], [1])),
        (("2027-01-01", "2035-06-01"), (2027, 2035), ([0], [0, 1])),
        (("2027-01-01", "2030-01-01"), (2027, 2035), ([0, 1], [1])),
        (("2027-01-01", "2030-01-01", "2032-05-01"), (2027, 2035), ([0, 1, 2], [2])),
        (("2020-01-01", "2024-01-01"), (2027, 2035), ([1], [1])),
        (("2027-01-01", "2041-01-01"), (2027, 2035), ([0], [0, 1])),
        (("2030-01-01", "2035-01-01"), (2027, 2035), ([0], [1])),
        (("2036-01-01", "2037-01-01"), (2027, 2035), ([0, 1], [0, 1])),  # not started
        (("2027-01-01", None), (2027, 2035), ([0, 1], [0, 1])),
        (("2027-01-01", "soon"), (2027, 2035), ([0, 1], [0, 1])),
    ],
)
def test_the_load_phases_that_run_in_a_period(cods, periods, running):
    phases = [_phase(cod, k) for k, cod in enumerate(cods)]
    got = EF.phases_by_period(phases, list(periods))
    assert {p: [ph["swing_mw"] for ph in on] for p, on in got.items()} == dict(
        zip(periods, running)
    )


def _plan_for(n, inp, typed=None):
    """The floors that the sizing hands to its next solve."""
    from services.adequacy import sizing_loop_runner as SLR

    needs = SLR._phase_needs(n, inp)
    cuts = SLR._smoothing(n, inp, {"p_sm": 0.0, "e_sm": 0.0})["cut"]
    config = SimpleNamespace(envelope_floors=typed)
    return SLR._config_with_floors(config, cuts, needs).envelope_floors


@LAYOUTS
def test_each_period_is_held_to_the_swing_of_its_own_load_phase(split):
    """GK A2: 40 MW from 2027 and 100 MW from 2035, one battery a year on offer: 40 MW in 2027 and 60 more in 2035.
    Before, 100 MW in 2027 and none in 2035."""
    n = _staged(2027, 2035)
    _candidate(n, "first", split, 2027)
    _candidate(n, "second", split, 2035)
    _solve_staged(n)
    floors = _plan_for(n, _two_swings())
    assert floors["power_floor_mw"] == 100.0
    _solve_staged(
        n,
        **{
            **floors,
            "energy_floor_mwh": 0.0,
            "by_period": {
                p: {"power_floor_mw": need["power_floor_mw"]}
                for p, need in floors["by_period"].items()
            },
        },
    )
    assert _bought(n, "first", split) == pytest.approx(40.0)
    assert _bought(n, "second", split) == pytest.approx(60.0)


def test_the_energy_follows_the_phases_too():
    """Two ramps of 40 MW at 10 MW a minute take 2.67 MWh, of 100 MW 16.7."""
    n = _staged(2027, 2035)
    _candidate(n, "first", True, 2027)
    _candidate(n, "second", True, 2035)
    n.links.loc[["first charger", "second charger"], "p_nom_max"] = 1000.0
    n.stores.loc[["first", "second"], "e_nom_max"] = 1000.0
    _solve_staged(n)
    floors = _plan_for(n, _two_swings())
    want = {p: need["energy_floor_mwh"] for p, need in floors["by_period"].items()}
    assert want[2035] / want[2027] == pytest.approx(6.25)
    _solve_staged(n, **floors)
    held = n.model.variables["EnvelopeFloor-e_smooth"].solution.to_series()
    assert held["first"] >= want[2027] - 1e-6
    assert held.sum() >= want[2035] - 1e-6


@pytest.mark.parametrize(
    "simulated", [None, {"power_floor_mw": 120.0, "energy_floor_mwh": 90.0}]
)
def test_a_phase_replaced_before_the_plan_starts_asks_for_nothing(simulated):
    """GK A2: 100 MW until 2024, 40 from then and 60 from 2035. The plan built 100 MW, and 120 with the simulation."""
    from services.adequacy import sizing_loop_runner as SLR

    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027, p_nom_max=500.0, max_hours=4.0)
    _solve_staged(n)
    phases = (("2020-01-01", 100.0), ("2024-01-01", 40.0), ("2035-01-01", 60.0))
    inp = _two_swings(*(_phase(*ph) for ph in phases), simulated=simulated)
    energy = SLR._phase_needs(n, inp)[2035]["energy_floor_mwh"]
    assert energy == pytest.approx(
        2 * 60.0**2 / 2 / 10.0 / 60.0
    )  # two ramps at 10 MW a minute
    cut = SLR._smoothing(n, inp, {"p_sm": 0.0, "e_sm": 0.0})["cut"]
    assert cut == {"p_floor_mw": 60.0, "e_floor_mwh": energy}
    floors = _plan_for(n, inp)
    assert {p: need["power_floor_mw"] for p, need in floors["by_period"].items()} == {
        2027: 40.0,
        2035: 60.0,
    }
    _solve_staged(n, **floors)
    assert _bought(n, "one", False) == pytest.approx(60.0)


def test_the_same_batteries_hold_the_largest_need_of_their_periods():
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027)
    _solve_staged(
        n,
        power_floor_mw=50.0,
        by_period={2027: {"power_floor_mw": 50.0}, 2035: {"power_floor_mw": 20.0}},
    )
    assert _bought(n, "one", False) == pytest.approx(50.0)


@pytest.mark.parametrize(
    "typed, simulated, want",
    [
        (None, None, {2027: 40.0, 2035: 100.0}),
        # typed for the whole plan: it stays
        ({"power_floor_mw": 60.0}, None, {2027: 60.0, 2035: 100.0}),
        ({"power_floor_mw": 130.0}, None, {2027: 130.0, 2035: 130.0}),
        # simulated for the largest phase: it counts where that one runs
        (None, 120.0, {2027: 40.0, 2035: 120.0}),
    ],
)
def test_what_the_user_typed_stays_and_a_simulation_counts_for_its_phase(
    typed, simulated, want
):
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027, p_nom_max=500.0, max_hours=2.0)
    _solve_staged(n)
    if simulated is not None:
        simulated = {"power_floor_mw": simulated, "energy_floor_mwh": 1.0}
    floors = _plan_for(n, _two_swings(simulated=simulated), typed)
    got = {p: need["power_floor_mw"] for p, need in floors["by_period"].items()}
    assert got == want
    assert floors["power_floor_mw"] == max(want.values())


def test_a_floor_above_every_phase_holds_in_every_period():
    """Handed on from another study, so its load phase isn't known."""
    from services.adequacy import sizing_loop_runner as SLR

    needs = SLR._phase_needs(_staged(2027, 2035), _two_swings())
    config = SimpleNamespace(envelope_floors=None)
    out = SLR._config_with_floors(config, {"p_floor_mw": 101.0}, needs)
    assert out.envelope_floors == {"power_floor_mw": 101.0}


@pytest.mark.parametrize(
    "years, phases",
    [
        ((2027, 2035), [_phase("2027-01-01", 40.0)]),
        ((2027, 2035), [_phase("2027-01-01", 40.0), _phase("2035-01-01", 40.0)]),
        ((), [_phase("2027-01-01", 40.0), _phase("2035-01-01", 100.0)]),
    ],
)
def test_a_plan_with_one_need_keeps_one_floor(years, phases):
    from services.adequacy import sizing_loop_runner as SLR

    n = _staged(*years) if years else _flat()
    assert SLR._phase_needs(n, _two_swings(*phases)) == {}
    config = SimpleNamespace(envelope_floors=None)
    out = SLR._config_with_floors(config, {"p_floor_mw": 40.0}, {})
    assert out.envelope_floors == {"power_floor_mw": 40.0}


def _held(monkeypatch, mw):
    from services.adequacy import sizing_loop_runner as SLR

    monkeypatch.setattr(SLR, "_slices", lambda n, var: var)
    monkeypatch.setattr(
        SLR,
        "smoothing_held",
        lambda n, var: mw if var.endswith("p_smooth") else dict.fromkeys(mw, 1e3),
    )
    return SLR


@pytest.mark.parametrize(
    "mw, ok, value, limit",
    [
        ({2027: 40.0, 2035: 100.0}, True, 40.0, 40.0),
        ({2027: 45.0, 2035: 101.0}, True, 101.0, 100.0),
        ({2027: 39.0, 2035: 100.0}, False, 39.0, 40.0),
        ({2027: 40.0, 2035: 90.0}, False, 90.0, 100.0),
    ],
)
def test_the_smoothing_check_names_the_period_with_the_least_to_spare(
    monkeypatch, mw, ok, value, limit
):
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027, max_hours=4.0)
    SLR = _held(monkeypatch, mw)
    simulated = {"power_floor_mw": 90.0, "energy_floor_mwh": 1.0}
    out = SLR._smoothing(n, _two_swings(simulated=simulated), {"p_sm": 0.0, "e_sm": 0})
    assert (out["ok"], out["value"], out["limit"]) == (ok, value, limit)
    assert out["note"] == (
        "Each period needs the smoothing power of its own load phases: 40 MW in 2027, 100 MW in 2035. "
        "The simulated requirement is for the largest phase, so it counts only in 2035. "
        "The other periods use the calculated one."
    )
    many = {y: {"power_floor_mw": 1.0, "simulated": False} for y in range(2030, 2037)}
    assert SLR._needs_note(many, _two_swings()).endswith("1 MW in 2034 and 2 more.")
    assert (
        "simulated"
        not in SLR._smoothing(n, _two_swings(), {"p_sm": 0.0, "e_sm": 0})["note"]
    )


def test_too_small_a_battery_is_judged_by_its_own_periods_need():
    """One battery of 50 MW from 2027 and one from 2035: 40 and 100 MW are within reach, 60 MW in 2027 are not."""
    from services.adequacy import sizing_loop_runner as SLR

    n = _staged(2027, 2035)
    _candidate(n, "first", False, 2027, p_nom_max=50.0)
    _candidate(n, "second", False, 2035, p_nom_max=50.0)
    needs = {2027: {"power_floor_mw": 40.0}, 2035: {"power_floor_mw": 100.0}}
    assert SLR._out_of_reach(n, 100.0, 0.0, needs) is None
    assert "in 2027" in SLR._out_of_reach(n, 100.0)
    needs[2027]["power_floor_mw"] = 60.0
    assert SLR._out_of_reach(n, 100.0, 0.0, needs).startswith(
        "60 MW is needed, but the smoothing batteries reach 50 MW at most in 2027."
    )


def _torsional(SLR, n, inp, need, state="pass_shaped"):
    band = {"state": state, "machine": "G", "mode_hz": 20.0, "f_lo_hz": 19.0}
    inp.torsional = {
        "state": "current",
        "rows": [
            {**band, "f_hi_hz": 21.0, "limit_mw": 1.0, "reason": "over its limit"}
        ],
        "power_floor_mw": need,
    }
    return SLR._torsional(n, inp, {"p_sm": 0.0})


@pytest.mark.parametrize("state", ["pass_shaped", "pass", "fail", "emt"])
def test_no_torsional_verdict_where_the_simulated_phase_runs_in_no_period(
    monkeypatch, state
):
    """GK GridSpine: the check read "pass, 120 of 120 MW" with 40 and 60 MW of batteries, and nothing was judged."""
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027)
    SLR = _held(monkeypatch, {2027: 40.0, 2035: 60.0})
    for last in (60.0, 40.0):  # also where every period needs the same
        phases = (("2020-01-01", 100.0), ("2024-01-01", 40.0), ("2035-01-01", last))
        simulated = {"power_floor_mw": 120.0, "energy_floor_mwh": 1.0}
        inp = _two_swings(*(_phase(*ph) for ph in phases), simulated=simulated)
        out = _torsional(SLR, n, inp, 120.0, state)
        assert (out["verdict"], out["skipped"]) == ("not_evaluated", True)
        assert (
            out.get("value") is None and "runs in no period of the plan" in out["note"]
        )
        # near a resonance, whatever the size of the swing
        assert ("EMT study needed: G 20 Hz" in out["note"]) is (state == "emt")
        needs = SLR._phase_needs(n, inp)
        assert {p: need["power_floor_mw"] for p, need in needs.items()} == {
            2027: 40.0,
            2035: last,
        }
        assert SLR._needs_note(needs, inp).endswith(
            "which runs in no period of the plan, so every period uses the calculated one."
        )


def test_a_torsional_pass_names_the_periods_it_judged(monkeypatch):
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027)
    SLR = _held(monkeypatch, {2027: 10.0, 2035: 120.0})
    out = _torsional(SLR, n, _two_swings(), 120.0)
    assert (out["ok"], out["skipped"], out["verdict"]) == (True, True, "not_evaluated")
    assert (out["value"], out["limit"]) == (120.0, 120.0)
    assert out["note"] == (
        "pass in 2035; not evaluated in 2027: the smoothing simulation is for the largest load phase, "
        "which does not run then"
    )
    assert _torsional(SLR, n, _two_swings(), 121.0)["verdict"] == "fail"
    same = _two_swings(_phase("2027-01-01", 100.0), _phase("2035-01-01", 100.0))
    assert SLR._phase_needs(n, same) == {}
    out = SLR._torsional(
        n,
        SimpleNamespace(
            **{
                **vars(same),
                "torsional": {"state": "current", "rows": [], "power_floor_mw": 0.0},
            }
        ),
        {"p_sm": 1.0},
    )
    assert out["verdict"] == "pass" and not out.get("skipped")


@pytest.mark.parametrize("late, ok", [(80.0, True), (79.0, False)])
def test_the_torsional_bands_count_where_the_largest_phase_runs(monkeypatch, late, ok):
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027)
    SLR = _held(monkeypatch, {2027: 40.0, 2035: late})
    band = {"state": "pass_shaped", "machine": "G", "mode_hz": 20.0, "f_lo_hz": 19.0}
    inp = _two_swings()
    inp.torsional = {
        "state": "current",
        "rows": [{**band, "f_hi_hz": 21.0, "limit_mw": 1.0}],
        "power_floor_mw": 80.0,
    }
    out = SLR._torsional(n, inp, {"p_sm": 40.0})
    assert (out["ok"], out["value"]) == (ok, late)


def test_a_period_with_too_little_energy_fails_the_smoothing_check(monkeypatch):
    """Enough power in both periods; 2035 holds 1 of the 16.7 MWh that its two ramps of 100 MW take."""
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027, p_nom_max=500.0, max_hours=4.0)
    SLR = _held(monkeypatch, {2027: 100.0, 2035: 100.0})
    assert SLR._smoothing(n, _two_swings(), {"p_sm": 0.0, "e_sm": 0.0})["ok"]
    monkeypatch.setattr(
        SLR,
        "smoothing_held",
        lambda _n, var: {2027: 100.0, 2035: 100.0 if var.endswith("p_smooth") else 1.0},
    )
    out = SLR._smoothing(n, _two_swings(), {"p_sm": 0.0, "e_sm": 0.0})
    assert not out["ok"] and out["cut"]["e_floor_mwh"] == pytest.approx(100 / 6)


@pytest.mark.parametrize(
    "sizes, ok",
    [((40.0, 2.7), True), ((39.0, 2.7), False), ((40.0, 2.6), False)],
)
def test_a_plan_with_one_need_takes_both_its_power_and_its_energy(sizes, ok):
    """40 MW at 10 MW a minute: two ramps take 2.67 MWh."""
    from services.adequacy import sizing_loop_runner as SLR

    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027, p_nom_max=500.0, max_hours=4.0)
    inp = _two_swings(_phase("2027-01-01", 40.0))
    out = SLR._smoothing(n, inp, dict(zip(("p_sm", "e_sm"), sizes)))
    assert out["ok"] is ok


def test_a_period_in_which_the_load_does_not_swing_has_no_need(monkeypatch):
    n = _staged(2027, 2035)
    _candidate(n, "one", False, 2027, p_nom_max=500.0, max_hours=4.0)
    SLR = _held(monkeypatch, {2035: 100.0})
    out = SLR._smoothing(n, _two_swings(), {"p_sm": 0.0, "e_sm": 0.0})
    assert out["ok"] and "2027" not in out["note"]


def test_a_phase_counts_with_its_own_oscillation():
    """30 MW of swing with 15 of oscillation is more than 40 with none: the simulation was made for that one."""
    from services.adequacy import sizing_loop_runner as SLR

    n = _staged(2027, 2035)
    inp = _two_swings(
        _phase("2027-01-01", 30.0, 15.0),
        _phase("2035-01-01", 40.0),
        simulated={"power_floor_mw": 200.0, "energy_floor_mwh": 1.0},
    )
    needs = SLR._phase_needs(n, inp)
    assert {p: need["simulated"] for p, need in needs.items()} == {
        2027: True,
        2035: False,
    }
    assert [need["swing_mw"] for need in needs.values()] == [45.0, 40.0]
    inp.envelope = {}  # an envelope without phases
    assert SLR._phase_needs(n, inp) == {}


def test_a_torsional_need_out_of_reach_names_the_period_it_is_for(monkeypatch):
    """The bands are judged in 2035 only, where the batteries reach 100 MW; the 50 MW of 2027 are no reason."""
    n = _staged(2027, 2035)
    _candidate(n, "first", False, 2027, p_nom_max=50.0)
    _candidate(n, "second", False, 2035, p_nom_max=50.0)
    SLR = _held(monkeypatch, {2027: 40.0, 2035: 60.0})
    out = _torsional(SLR, n, _two_swings(), 90.0)
    assert out["verdict"] == "fail" and out["cut"] == {"p_floor_mw": 90.0}
    out = _torsional(SLR, n, _two_swings(), 120.0)
    assert out["lever"] == "none"
    assert (
        "120 MW is needed, but the smoothing batteries reach 100 MW at most in 2035."
        in out["note"]
    )
