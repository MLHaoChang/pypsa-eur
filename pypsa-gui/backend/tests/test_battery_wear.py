"""
Battery wear in the sizing (REAL-RATE issue 05).

WHAT THIS PINS. The LP charges a battery's cells for the larger of two yearly costs: over their stated life
(already in `capital_cost`) and over the life the finance step's curve gives at this use. The expected numbers are
worked out here from the curve's definition: at full depth a cycle uses 1 / (6000 · 0.8^1.5) of the cells and a
year at rest 0.005 / 0.2, so 1/life = 0.025 + cycles / 4293.25.
"""

from __future__ import annotations

import dataclasses
import queue

import pandas as pd
import pypsa
import pytest

from services.solver import battery_wear as W
from services.solver_service import SolverConfig, build_lp_chain
from services.solver.periodized_costs import fill_periodized_cost_defaults

RATE = 0.05
CELLS = 200_000.0  # EUR/MWh
STATED = 25.0


def crf(rate, years):
    return rate / (1 - (1 + rate) ** -years)


def cfg(rule="part_lifetimes", **kw):
    return SolverConfig(
        discount_rate=RATE, finance={"replacement_rule": rule}, **kw
    )


def net(days=1, price_gap=300.0, fixed=None, hours=None, cells=CELLS):
    """Cheap power for 4 h a day, dear power for 4 h, no other source: one full cycle a day pays."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24 * days, freq="h"))
    n.snapshot_weightings.loc[:, :] = hours or 8760.0 / (24 * days)
    n.snapshot_weightings["stores"] = 1.0
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[1.0 if 4 <= h % 24 < 8 else 0.0 for h in range(24 * days)])
    n.add("Generator", "cheap", bus="b", p_nom=10.0, marginal_cost=10.0,
          p_max_pu=[1.0 if h % 24 < 4 else 0.0 for h in range(24 * days)])
    n.add("Generator", "dear", bus="b", p_nom=10.0, marginal_cost=10.0 + price_gap)
    n.add("StorageUnit", "bat", bus="b", max_hours=4.0, cyclic_state_of_charge=True,
          p_nom_extendable=fixed is None, p_nom=fixed or 0.0)
    for col, v in {"inv_power_overnight": 100_000.0, "inv_power_lifetime": 10.0,
                   "inv_energy_overnight": cells, "inv_energy_lifetime": STATED}.items():
        n.storage_units[col] = v
    return n


def solve(n, c):
    revert = fill_periodized_cost_defaults(n, c)
    try:
        status, cond = n.optimize(solver_name="highs", extra_functionality=build_lp_chain(n, c, queue.SimpleQueue()))
    finally:
        revert()
    assert (status, cond) == ("ok", "optimal")
    return n


def by_hand(mwh, use, cells=CELLS):
    life = 1 / (0.025 + (use / mwh) / (6000 * 0.8**1.5))
    return mwh * cells * (crf(RATE, min(life, STATED)) - crf(RATE, STATED)), life


def test_the_cells_are_charged_over_the_life_their_use_leaves():
    n = solve(net(), cfg())
    (w,) = W.charged(n)
    assert w["mwh"] == pytest.approx(4.0)
    assert w["mwh_per_year"] == pytest.approx(4 * 365)
    want, life = by_hand(4.0, 4 * 365)
    assert life == pytest.approx(9.09, abs=0.01)
    assert w["life_years"] == pytest.approx(life)
    assert w["eur_per_year"] == pytest.approx(want, rel=0.003)
    assert w["eur_per_year"] <= want  # tangents lie below a convex cost


def test_the_objective_is_the_plain_costs_plus_the_wear():
    n = solve(net(), cfg())
    (w,) = W.charged(n)
    p = n.storage_units.at["bat", "p_nom_opt"]
    invest = p * (100_000 * crf(RATE, 10) + 4 * CELLS * crf(RATE, STATED))
    energy = 365 * 4 * 10.0
    assert n.objective == pytest.approx(invest + energy + w["objective_eur"], rel=1e-6)


def test_a_battery_that_only_pays_over_the_stated_life_is_not_built():
    """400 EUR/kW-year less energy: between the cost over 25 years and the cost over 9."""
    cost_25 = 100_000 * crf(RATE, 10) + 4 * CELLS * crf(RATE, STATED)
    cost_9 = 100_000 * crf(RATE, 10) + 4 * CELLS * crf(RATE, 9.09)
    gap = (cost_25 + cost_9) / 2 / (365 * 4)
    plain = solve(net(price_gap=gap), cfg("fixed"))
    assert plain.storage_units.at["bat", "p_nom_opt"] == pytest.approx(1.0)
    worn = solve(net(price_gap=gap), cfg())
    assert worn.storage_units.at["bat", "p_nom_opt"] < 1.0


@pytest.mark.parametrize("cycles", [0.0, 50.0, 160.0, 365.0, 900.0])
def test_the_rows_give_the_larger_of_the_two_costs(cycles):
    lines = W.wear_lines(CELLS, RATE, STATED)
    got = max(0.0, *(a * 1.0 + b * cycles for a, b in lines))
    want = max(0.0, by_hand(1.0, cycles)[0]) if cycles else 0.0
    total = CELLS * crf(RATE, STATED)
    assert got + total == pytest.approx(want + total, rel=0.004)
    assert got <= want + 1e-6


def test_no_wear_row_where_the_finance_step_replaces_nothing_by_wear():
    for c in (cfg("fixed"), dataclasses.replace(cfg(), finance=None)):
        n = net()
        assert W.wrap_lp(n, None, c) is None
        solve(n, c)
        assert W.META_KEY not in n.meta and W.charged(n) == []


def test_cells_without_a_price_change_nothing():
    n = net()
    n.storage_units["inv_energy_overnight"] = float("nan")
    assert W.wrap_lp(n, None, cfg()) is None


def test_a_fixed_battery_is_charged_for_its_use():
    n = solve(net(fixed=1.0), cfg())
    (w,) = W.charged(n)
    assert w["eur_per_year"] == pytest.approx(by_hand(4.0, 4 * 365)[0], rel=0.003)
    idle = solve(net(fixed=1.0, price_gap=20.0), cfg())
    assert W.charged(idle)[0]["mwh_per_year"] < 4 * 365


def test_one_week_and_the_same_week_repeated_to_a_year_give_the_same_battery():
    a = solve(net(days=7), cfg())
    b = solve(net(days=7, hours=1.0), cfg())  # 168 h: a horizon of 168/8760 of a year
    wa, wb = W.charged(a)[0], W.charged(b)[0]
    assert wb["mwh"] == pytest.approx(wa["mwh"])
    assert wb["eur_per_year"] == pytest.approx(wa["eur_per_year"])
    assert wb["objective_eur"] == pytest.approx(wa["objective_eur"] * 168 / 8760)


def test_a_new_solve_without_wear_forgets_the_last_one():
    n = solve(net(), cfg())
    assert W.charged(n)
    solve(n, cfg("fixed"))
    assert W.charged(n) == []


def test_each_period_is_charged_with_its_own_weight():
    def two():
        n = net()
        n.set_investment_periods([2030, 2035])
        n.investment_period_weightings["objective"] = [5.0, 3.0]
        n.investment_period_weightings["years"] = [5.0, 5.0]
        n.storage_units[["build_year", "lifetime"]] = [2030, 25.0]
        return n

    n, c = two(), cfg(multi_investment_periods=True)
    revert = fill_periodized_cost_defaults(n, c)
    try:
        n.optimize(multi_investment_periods=True, solver_name="highs",
                   extra_functionality=build_lp_chain(n, c, queue.SimpleQueue()))
    finally:
        revert()
    a, b = W.charged(n)
    assert (a["period"], b["period"]) == (2030, 2035)
    assert a["eur_per_year"] == pytest.approx(b["eur_per_year"]) and a["eur_per_year"] > 0
    assert a["objective_eur"] / b["objective_eur"] == pytest.approx(5 / 3)
    used = n.model.variables[W.VARIABLE].solution.to_series() if n.model is not None else None
    if used is not None:
        assert used.iloc[0] == pytest.approx(a["eur_per_year"], rel=1e-6)


def test_the_objective_breakdown_names_the_wear_and_leaves_no_gap():
    from services.cost_totals import horizon_system_cost
    from services.results.objective_decomposition import compute_objective_decomposition

    c = cfg()
    n = solve(net(), c)
    (w,) = W.charged(n)
    paid = horizon_system_cost(n, c)
    assert paid == pytest.approx(n.objective - w["objective_eur"], rel=1e-6)  # no wear in the money paid
    got = compute_objective_decomposition(n, {"total": paid, "opex": 365 * 4 * 10.0, "by_period": []}, c)
    assert got["battery_wear_eur"] == pytest.approx(w["objective_eur"])
    assert got["residual_gap_eur"] == pytest.approx(0.0, abs=1.0)
    plain = solve(net(), cfg("fixed"))
    assert "battery_wear_eur" not in compute_objective_decomposition(
        plain, {"total": plain.objective, "opex": 0.0, "by_period": []}, cfg("fixed"))
