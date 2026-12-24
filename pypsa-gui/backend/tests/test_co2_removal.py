"""A CO2 price is paid for removed CO2 only when the project says so (owner decision CO2-REMOVAL-1).

Off by default: the solve and its costs are what they were, and the check names the plants that earn nothing.
On: a plant on a carrier with negative emissions earns the price, and what it earns is a line of its own beside
the cost of the emitters, never netted with it. The oracle is the solve's objective, as in
`test_co2_in_the_total.py`."""

from __future__ import annotations

import re
from dataclasses import asdict

import pandas as pd
import pytest

from services import fuel_curve
from services.co2_override import (
    OVERRIDE_ATTR,
    SOLVED_PRICE,
    co2_cost_items,
    co2_removal_items,
)
from services.cost_totals import horizon_cost_cells
from services.reliability_goal import goal_free_config
from services.results.cost_breakdown import (
    CO2_COMPONENT,
    CO2_REMOVAL_COMPONENT,
    compute_cost_breakdown,
)
from services.solver_service import SolverConfig
from services.validation_service import _check_modelling_assumptions
from tests.test_co2_in_the_total import (
    FUEL_T,
    HOURS,
    PER_PERIOD,
    _network,
    _reconciled,
    _solve,
)

REMOVED_T = 0.3  # t CO2 removed per MWh of fuel
NOT_PAID = "co2_removal_not_paid"


def _with_removal(periods=()):
    """Gas at 50 EUR/MWh emitting 0.4 t/MWh, and 5 MW at 100 EUR/MWh that removes 0.75 t/MWh."""
    n = _network(periods)
    n.add("Carrier", "Biogas", co2_emissions=-REMOVED_T)
    n.add(
        "Generator",
        "r",
        bus="b",
        carrier="Biogas",
        p_nom=5.0,
        marginal_cost=100.0,
        efficiency=0.4,
    )
    return n


def _energy(n, name):
    return float((n.generators_t.p[name] * n.snapshot_weightings.generators).sum())


def _codes(n, **cfg):
    return {i.code: i for i in _check_modelling_assumptions(n, SolverConfig(**cfg))}


def test_off_nothing_is_paid():
    n = _with_removal()
    cfg, _, log = _solve(n, co2_price=100.0)
    assert SolverConfig().co2_price_pays_removal is False
    assert _energy(n, "r") == pytest.approx(0.0)  # 100 EUR/MWh against 50 + 40
    cb = _reconciled(n, cfg)
    assert cb["co2_removal_credit"] == 0.0 and co2_removal_items(n, cfg) == []
    assert CO2_REMOVAL_COMPONENT not in [r["component"] for r in cb["by_component"]]
    assert "not paid for removed CO2: 1 plant earns nothing" in log


def test_off_a_plant_that_runs_anyway_earns_nothing():
    n = _with_removal()
    n.loads.loc["l", "p_set"] = 12.0
    cfg, _, _ = _solve(n, co2_price=100.0)
    assert _energy(n, "r") > 0
    assert _reconciled(n, cfg)["co2_removal_credit"] == 0.0


@pytest.mark.parametrize("per_period", [False, True])
def test_off_an_hourly_figure_below_0_earns_nothing_either(per_period):
    """Such a plant was paid whatever the project said, because the solve priced its figure as it stood."""
    n = _with_removal((2030, 2035) if per_period else ())
    n.carriers.loc["Biogas", "co2_emissions"] = 0.0
    hours = [-0.9, -0.9, 0.1, 0.0] * (2 if per_period else 1)
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"r": hours}, index=n.snapshots)
    n.generators.loc["r", "p_min_pu"] = 0.5
    price = PER_PERIOD if per_period else {"co2_price": 100.0}
    held = n.copy()
    cfg, _, log = _solve(n, **price)
    # 100 EUR/MWh against 50 + 40 (and 50 + 16): it only runs at its minimum.
    assert n.generators_t.p["r"].tolist() == pytest.approx([2.5] * len(hours))
    assert _reconciled(n, cfg)["co2_cost"] > 0
    assert all(v > 0 for _c, _p, v in co2_cost_items(n, cfg))
    assert co2_removal_items(n, cfg) == []
    assert "not paid for removed CO2: 1 plant earns nothing" in log
    cfg, _, _ = _solve(held, co2_price_pays_removal=True, **price)
    assert held.generators_t.p["r"].iloc[0] == pytest.approx(5.0)
    assert _reconciled(held, cfg)["co2_removal_credit"] < 0


@pytest.mark.parametrize("per_period", [False, True])
def test_on_an_hourly_figure_is_paid_without_any_emitting_carrier(per_period):
    """The solve leaves hourly figures alone when no carrier has one, but not a removal it is to pay."""
    n = _with_removal((2030, 2035) if per_period else ())
    n.carriers["co2_emissions"] = 0.0
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"r": -0.9}, index=n.snapshots)
    price = PER_PERIOD if per_period else {"co2_price": 100.0}
    off, _, _ = _solve(held := n.copy(), **price)
    assert _energy(held, "r") == pytest.approx(0.0)
    assert _reconciled(held, off)["co2_removal_credit"] == 0.0
    cfg, _, log = _solve(n, co2_price_pays_removal=True, **price)
    assert _energy(n, "r") > 0
    assert _reconciled(n, cfg)["co2_removal_credit"] < 0
    assert "paid for removed CO2: 1 plant earns it" in log
    assert "fossil generator" not in log
    scalar = {"co2_price": 100.0}
    assert "co2_price_no_fossil" in _codes(n, **scalar)
    assert "co2_price_no_fossil" not in _codes(n, co2_price_pays_removal=True, **scalar)


def test_a_plan_that_was_paid_by_the_hour_keeps_its_own_figures():
    """It is out of date, but until it is solved again its total is what its solve paid."""
    n = _with_removal()
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame(
        {"r": [-0.9, -0.9, 0.1, 0.0]}, index=n.snapshots
    )
    cfg, _, _ = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    paid = compute_cost_breakdown(n, cfg)["co2_removal_credit"]
    assert paid < 0
    off = SolverConfig(co2_price=100.0)
    del n.meta[SOLVED_PRICE]["co2_price_pays_removal"]
    assert compute_cost_breakdown(n, off)["co2_removal_credit"] == pytest.approx(paid)
    del n.meta[SOLVED_PRICE]
    old = compute_cost_breakdown(n, off)
    assert old["co2_removal_credit"] == pytest.approx(paid)
    assert old["co2_removal_unpaid"] == []


def test_stand_by_fuel_that_emits_is_not_netted_with_an_hour_that_removes():
    n = _with_removal()
    n.carriers.loc["Biogas", "co2_emissions"] = FUEL_T
    _curve(n)
    n.generators.loc["r", "p_min_pu"] = 1.0
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"r": -0.9}, index=n.snapshots)
    cfg, _, _ = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    _reconciled(n, cfg)
    credit = {c: v for c, _p, v in co2_removal_items(n, cfg)}["Biogas"]
    cost = {c: v for c, _p, v in co2_cost_items(n, cfg)}["Biogas"]
    assert credit == pytest.approx(-_energy(n, "r") * 0.9 * 100.0)
    assert cost > 0


def test_a_plant_whose_hourly_figures_all_emit_does_not_remove():
    n = _with_removal()
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"r": 0.1}, index=n.snapshots)
    assert NOT_PAID not in _codes(n, co2_price=100.0)
    n.generators_t[OVERRIDE_ATTR].iloc[0, 0] = None  # its carrier's figure again
    assert NOT_PAID in _codes(n, co2_price=100.0)


def test_only_a_plan_that_was_paid_by_the_hour_reads_out_of_date():
    from services.solver import solve_rules

    def outdated(n, **cfg):
        return "hourly_removal_unpaid" in solve_rules.outdated(n, SolverConfig(**cfg))

    n = _with_removal()
    assert not outdated(n, co2_price=100.0)  # by its carrier: never paid
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame(
        {"r": [0.1, None, 0.0, 0.2]}, index=n.snapshots, dtype=float
    )
    assert not outdated(n, co2_price=100.0)
    n.generators_t[OVERRIDE_ATTR].loc[n.snapshots[0], "r"] = -0.9
    assert outdated(n, co2_price=100.0)
    assert not outdated(n)
    assert not outdated(n, co2_price=100.0, co2_price_pays_removal=True)
    solve_rules.record(n, SolverConfig(co2_price=100.0))
    assert not outdated(n, co2_price=100.0)
    n.meta.clear()
    n.generators.loc["r", "active"] = False
    assert not outdated(n, co2_price=100.0)
    n.generators.loc["r", "active"] = True
    n.carriers["co2_emissions"] = (
        0.0  # nothing was priced then, an hourly figure included
    )
    assert not outdated(n, co2_price=100.0)


def test_on_the_credit_by_hand_beside_the_cost():
    n = _with_removal()
    cfg, _, log = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    cb = _reconciled(n, cfg)
    removed, gas = 5.0 * HOURS * 7.0, 3.0 * HOURS * 7.0
    assert cb["co2_removal_credit"] == pytest.approx(-removed * REMOVED_T / 0.4 * 100.0)
    assert cb["co2_cost"] == pytest.approx(gas * FUEL_T / 0.5 * 100.0)
    assert cb["total"] == pytest.approx(removed * 25.0 + gas * 90.0)
    rows = {r["component"]: r["opex"] for r in cb["by_component"]}
    assert rows[CO2_COMPONENT] == cb["co2_cost"]
    assert rows[CO2_REMOVAL_COMPONENT] == cb["co2_removal_credit"]
    assert "paid for removed CO2: 1 plant earns it" in log
    # The price is off the network again.
    assert n.generators.marginal_cost.to_dict() == {"g": 50.0, "r": 100.0}


def test_on_without_a_removing_plant_nothing_changes():
    n = _network()
    cfg, _, log = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    cb = _reconciled(n, cfg)
    assert cb["co2_cost"] > 0 and cb["co2_removal_credit"] == 0.0
    assert "removed CO2" not in log


def _hourly_efficiency(n):
    n.generators_t.efficiency["r"] = [0.4, 0.3, 0.25, 0.4]


def _some_hours_emit(n):
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame(
        {"r": [-0.9, None, 0.1, 0.0]}, index=n.snapshots, dtype=float
    )
    n.generators.loc["r", "p_min_pu"] = 0.5


def _curve(n):
    n.generators.loc["r", "committable"] = True
    for column, value in (
        (fuel_curve.SLOPE, 2.2),
        (fuel_curve.NO_LOAD, 0.3),
        (fuel_curve.PRICE, 20.0),
    ):
        n.generators.loc["r", column] = value


@pytest.mark.parametrize("per_period", [False, True])
@pytest.mark.parametrize("change", [_hourly_efficiency, _some_hours_emit, _curve])
def test_every_way_the_solve_prices_a_plant_pays_what_it_removes(change, per_period):
    n = _with_removal((2030, 2035) if per_period else ())
    if per_period and change is not _curve:
        four = _with_removal()
        change(four)
        for attr in ("efficiency", OVERRIDE_ATTR):
            t = four.generators_t.get(attr)
            if t is not None and "r" in t.columns:
                n.generators_t[attr] = pd.DataFrame(
                    {"r": list(t["r"]) * 2}, index=n.snapshots, dtype=float
                )
        n.generators.loc["r", "p_min_pu"] = four.generators.loc["r", "p_min_pu"]
    else:
        change(n)
    price = PER_PERIOD if per_period else {"co2_price": 100.0}
    cfg, _, _ = _solve(n, co2_price_pays_removal=True, **price)
    cb = _reconciled(n, cfg)
    assert cb["co2_removal_credit"] < 0 < cb["co2_cost"]


def test_an_hour_that_emits_is_a_cost_and_never_nets_the_credit():
    n = _with_removal()
    _some_hours_emit(n)
    cfg, _, _ = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    p = n.generators_t.p["r"].to_numpy()
    costs = {c: v for c, _p, v in co2_cost_items(n, cfg)}
    credit = {c: v for c, _p, v in co2_removal_items(n, cfg)}
    assert costs["Biogas"] == pytest.approx(p[2] * 0.1 * 7.0 * 100.0) != 0
    assert credit == {
        "Biogas": pytest.approx(-(p[0] * 0.9 + p[1] * 0.75) * 7.0 * 100.0)
    }


def test_each_period_pays_its_own_price():
    n = _with_removal((2030, 2035))
    n.generators.loc["r", "p_min_pu"] = 1.0
    cfg, _, _ = _solve(n, co2_price_pays_removal=True, **PER_PERIOD)
    cb = _reconciled(n, cfg)
    tonnes = 5.0 * HOURS * 7.0 * REMOVED_T / 0.4
    assert {p["period"]: p["co2_removal_credit"] for p in cb["by_period"]} == {
        2030: pytest.approx(-tonnes * 100.0 * 5),
        2035: pytest.approx(-tonnes * 40.0 * 3),
    }


# ── stored results and the switch ─────────────────────────────────────────


def test_the_credit_is_the_solves_not_an_edited_switch():
    for paid in (True, False):
        n = _with_removal()
        n.generators.loc["r", "p_min_pu"] = 1.0
        cfg, _, _ = _solve(n, co2_price=100.0, co2_price_pays_removal=paid)
        want = compute_cost_breakdown(n, cfg)["co2_removal_credit"]
        assert (want < 0) is paid
        other = SolverConfig(co2_price=100.0, co2_price_pays_removal=not paid)
        assert compute_cost_breakdown(n, other)["co2_removal_credit"] == want


def test_a_price_kept_before_the_switch_existed_paid_nothing():
    n = _with_removal()
    n.generators.loc["r", "p_min_pu"] = 1.0
    _solve(n, co2_price=100.0)
    del n.meta[SOLVED_PRICE]["co2_price_pays_removal"]
    cfg = SolverConfig(co2_price=100.0, co2_price_pays_removal=True)
    assert co2_removal_items(n, cfg) == []


def test_only_turning_it_on_changes_the_inputs_a_result_is_matched_with():
    off, on = SolverConfig(), SolverConfig(co2_price_pays_removal=True)
    before = {k: v for k, v in asdict(off).items() if k != "co2_price_pays_removal"}
    assert goal_free_config(off) == goal_free_config(before)
    assert goal_free_config(on) != goal_free_config(off)


# ── the check ─────────────────────────────────────────────────────────────


def test_the_check_names_the_plants_that_earn_nothing():
    n = _with_removal()
    issue = _codes(n, co2_price=100.0)[NOT_PAID]
    assert issue.severity == "warning"
    assert "“r” removes CO₂ and earns nothing" in issue.message
    for i in range(6):
        n.add("Generator", f"r{i}", bus="b", carrier="Biogas", p_nom=1.0)
    message = _codes(n, co2_price=100.0)[NOT_PAID].message
    assert "and 2 more remove CO₂ and earn nothing" in message


def test_the_check_names_a_plant_that_removes_by_the_hour():
    n = _with_removal()
    n.carriers.loc["Biogas", "co2_emissions"] = 0.0
    assert NOT_PAID not in _codes(n, co2_price=100.0)
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame(
        {"r": [-0.9, 0.0, 0.1, 0.0]}, index=n.snapshots
    )
    assert "“r” removes CO₂" in _codes(n, co2_price=100.0)[NOT_PAID].message


def test_the_check_is_quiet_without_a_price_a_plant_or_with_the_switch_on():
    n = _with_removal()
    assert NOT_PAID not in _codes(n)
    assert NOT_PAID not in _codes(n, co2_price=100.0, co2_price_pays_removal=True)
    assert NOT_PAID not in _codes(_network(), co2_price=100.0)
    n.generators.loc["r", "active"] = False
    assert NOT_PAID not in _codes(n, co2_price=100.0)


def test_a_price_that_only_pays_is_not_called_a_price_on_nothing():
    n = _with_removal()
    n.carriers.loc["Gas", "co2_emissions"] = 0.0
    assert "co2_price_no_fossil" in _codes(n, co2_price=100.0)
    paid = _codes(n, co2_price=100.0, co2_price_pays_removal=True)
    assert "co2_price_no_fossil" not in paid


# ── where the CO2 cost is shown ───────────────────────────────────────────


def test_the_report_and_the_assistant_say_when_removal_earns_nothing():
    from harness.emissions_calculations import _removal
    from services.reports.network_chapters import _headline

    n = _with_removal()
    n.generators.loc["r", "p_min_pu"] = 1.0
    cfg, _, _ = _solve(n, co2_price=100.0)
    cb = compute_cost_breakdown(n, cfg)
    assert _headline({"cost_breakdown": cb}, None)["co2_removal_unpaid"] == "“r”"
    assert _removal(n, cfg) == "not_paid"
    cfg, _, _ = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    cb = compute_cost_breakdown(n, cfg)
    assert "co2_removal_unpaid" not in _headline({"cost_breakdown": cb}, None)
    assert _removal(n, cfg) == "paid"
    cfg, _, _ = _solve(n)
    assert compute_cost_breakdown(n, cfg)["co2_removal_unpaid"] == []
    assert _removal(n, cfg) is None


def test_a_periods_carrier_rows_do_not_net_the_credit():
    n = _with_removal((2030, 2035))
    n.generators.loc["r", "p_min_pu"] = 1.0
    cfg, _, _ = _solve(n, co2_price_pays_removal=True, **PER_PERIOD)
    for period in compute_cost_breakdown(n, cfg)["by_period"]:
        rows = {r["carrier"]: r["opex"] for r in period["by_carrier"]}
        assert rows["biogas"] > 0
        assert rows[f"biogas ({CO2_REMOVAL_COMPONENT})"] == period["co2_removal_credit"]


def test_every_reader_has_the_credit_on_its_own_line():
    from services.reports.network_chapters import _headline
    from services.results_workbook.overview import overview_figures

    n = _with_removal((2030, 2035))
    cfg, _, _ = _solve(n, co2_price_pays_removal=True, **PER_PERIOD)
    cb = compute_cost_breakdown(n, cfg)
    credit = pytest.approx(cb["co2_removal_credit"])
    cells = {}
    for c in horizon_cost_cells(n, cfg):
        for _part, v in c.parts:
            cells[c.technology] = cells.get(c.technology, 0.0) + v
    assert cells["co2_removed:Biogas"] < 0 < cells["co2:Gas"]
    figures = overview_figures(
        n, cfg, None, lambda n_, comp, attr, *_: getattr(getattr(n_, comp), attr)
    )
    line = next(x for x in figures.lines if x.key == "co2_removal_credit")
    assert line.total * 1e6 == credit
    assert sum(line.by_period.values()) == pytest.approx(line.total)
    assert (
        _headline({"cost_breakdown": cb}, None)["cost_eur"]["co2_removal_credit"]
        == credit
    )
    plain = _headline({"cost_breakdown": {**cb, "co2_removal_credit": 0.0}}, None)
    assert "co2_removal_credit" not in plain["cost_eur"]


def test_a_price_record_that_cannot_be_read_leaves_the_credit_unknown():
    n = _with_removal()
    cfg, _state, _log = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    whole = compute_cost_breakdown(n, cfg)
    assert whole["co2_removal_credit"] < 0
    n.meta[SOLVED_PRICE] = {"co2_price": "dear", "co2_price_pays_removal": True}
    cb = compute_cost_breakdown(n, cfg)
    assert cb["co2_removal_credit"] is None and cb["co2_cost"] is None
    assert cb["co2_removal_unpaid"] == []
    assert cb["total"] == pytest.approx(
        whole["total"] - whole["co2_cost"] - whole["co2_removal_credit"]
    )
    assert horizon_cost_cells(n, cfg) is None


def test_an_emitter_with_hourly_figures_in_some_hours_does_not_remove():
    n = _network()
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"g": 0.1}, index=n.snapshots)
    n.generators_t[OVERRIDE_ATTR].iloc[0, 0] = None  # its carrier's figure
    assert NOT_PAID not in _codes(n, co2_price=100.0)


@pytest.mark.parametrize("paid", [False, True])
def test_the_total_charges_no_hourly_figure_the_solve_left_unpriced(paid):
    """Without an emitting carrier the solve prices no figure above 0, whatever the switch says."""
    n = _network()
    n.carriers["co2_emissions"] = 0.0
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"g": 0.5}, index=n.snapshots)
    cfg, _, log = _solve(n, co2_price=100.0, co2_price_pays_removal=paid)
    assert "Applied CO2 price" not in "\n".join(log)
    assert _reconciled(n, cfg)["co2_cost"] == 0.0


@pytest.mark.parametrize(
    ("kept", "plant", "credit"),
    [
        ({"co2_price": "dear"}, True, None),  # can't be told
        ({"co2_price": "dear", "co2_price_pays_removal": False}, True, 0.0),
        ({"co2_price": "dear"}, False, 0.0),
        (None, True, None),
    ],
)
def test_an_unreadable_price_only_hides_a_credit_there_could_be(kept, plant, credit):
    from services.results_workbook.overview import overview_figures

    n = _with_removal() if plant else _network()
    cfg, _, _ = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    n.meta[SOLVED_PRICE] = kept
    cb = compute_cost_breakdown(n, cfg)
    assert cb["co2_cost"] is None and cb["co2_removal_credit"] == credit
    figures = overview_figures(
        n, cfg, None, lambda n_, comp, attr, *_: getattr(getattr(n_, comp), attr)
    )
    note = next(x for x in figures.lines if x.key == "co2_cost").note
    assert ("pays for removed CO2" in note) == (credit is None)


def test_the_report_names_five_plants_at_most():
    from services.reports.network_chapters import _headline

    cost = {"total": 1.0, "co2_removal_unpaid": list("abcdefg")}
    names = _headline({"cost_breakdown": cost}, None)["co2_removal_unpaid"]
    assert names == "“a”, “b”, “c”, “d”, “e” and 2 more"


def _logged(log):
    """The solve log's cost line in EUR: {figure: value}, printed in M€ with two decimals."""
    line = next(x for x in log.splitlines() if "[COST-DECOMP] ALL" in x)
    return {k: float(v) * 1e6 for k, v in re.findall(r"([\w()]+)=(-?[\d.]+)M€", line)}


@pytest.mark.parametrize("change", [lambda n: None, _curve])
def test_the_solve_log_has_the_same_cost_and_credit(change):
    n = _with_removal()
    n.snapshot_weightings.loc[:, :] = 1e6  # the log prints 0.01 M€ at the finest
    change(n)
    cfg, _, log = _solve(n, co2_price=100.0, co2_price_pays_removal=True)
    cb, said = compute_cost_breakdown(n, cfg), _logged(log)
    assert cb["co2_removal_credit"] < -1e8 < 1e8 < cb["co2_cost"]
    assert said["CO2_surcharge"] == pytest.approx(cb["co2_cost"], abs=1e4)
    assert said["CO2_removal"] == pytest.approx(cb["co2_removal_credit"], abs=1e4)
    parts = sum(v for k, v in said.items() if k != "total")
    assert said["total"] == pytest.approx(parts, abs=5e4)


def test_the_solve_log_has_no_surcharge_when_nothing_was_priced():
    n = _network()
    n.snapshot_weightings.loc[:, :] = 1e6
    n.carriers["co2_emissions"] = 0.0
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"g": 0.5}, index=n.snapshots)
    _, _, log = _solve(n, co2_price=100.0)
    assert _logged(log)["CO2_surcharge"] == 0.0
