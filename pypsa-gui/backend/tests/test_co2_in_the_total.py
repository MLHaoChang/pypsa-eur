"""The total system cost holds what a CO2 price costs (owner decision CO2-TOTAL-1).

The oracle is the solve's own objective: with the CO2 cost in the total, what is left
between the two is the penalty for unserved energy, and nothing when none is unserved."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services import fuel_curve
from services.co2_override import OVERRIDE_ATTR, co2_cost_items
from services.cost_totals import horizon_cost_cells, horizon_system_cost
from services.results.cost_breakdown import CO2_COMPONENT, compute_cost_breakdown
from services.results.objective_decomposition import compute_objective_decomposition
from services.solver_service import SolverConfig

FUEL_T = 0.2  # t CO2 per MWh of fuel
HOURS = 4


def _network(periods=()) -> pypsa.Network:
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=HOURS, freq="h")
    if periods:
        idx = pd.MultiIndex.from_product([periods, hours], names=["period", "timestep"])
        n.set_snapshots(idx)
        n.investment_periods = list(periods)
        n.investment_period_weightings["years"] = [5.0, 3.0]
        n.investment_period_weightings["objective"] = [5.0, 3.0]
    else:
        n.set_snapshots(hours)
    n.snapshot_weightings.loc[:, :] = 7.0  # no hour counts once
    n.add("Carrier", "Gas", co2_emissions=FUEL_T)
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=8.0)
    n.add(
        "Generator",
        "g",
        bus="b",
        carrier="Gas",
        p_nom=10.0,
        marginal_cost=50.0,
        efficiency=0.5,
    )
    return n


def _solve(n, **cfg):
    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    PyPSAService.set_network(n)
    state: dict = {}
    logs: queue.SimpleQueue = queue.SimpleQueue()
    config = SolverConfig(**cfg)
    status, condition = run_simulation(
        config,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        logs,
        state_update=lambda **kw: state.update(kw),
    )
    assert status in ("ok", "optimal"), (status, condition)
    lines = []
    while not logs.empty():
        lines.append(str(logs.get()))
    return config, state, "\n".join(lines)


def _reconciled(n, cfg) -> dict:
    """The breakdown, after checking that both totals agree and nothing is unexplained."""
    cb = compute_cost_breakdown(n, cfg)
    assert horizon_system_cost(n, cfg) == pytest.approx(cb["total"], rel=1e-12)
    dec = compute_objective_decomposition(n, cb, cfg)
    assert dec["residual_gap_eur"] == pytest.approx(0.0, abs=1e-4)
    return cb


def test_the_cost_by_hand():
    n = _network()
    cfg, _, _ = _solve(n, co2_price=100.0)
    cb = _reconciled(n, cfg)
    energy = 8.0 * HOURS * 7.0
    assert cb["co2_cost"] == pytest.approx(energy * FUEL_T / 0.5 * 100.0)
    assert cb["total"] == pytest.approx(energy * (50.0 + 40.0))
    row = next(r for r in cb["by_component"] if r["component"] == CO2_COMPONENT)
    assert (row["capex"], row["opex"]) == (0.0, cb["co2_cost"])
    assert sum(r["total"] for r in cb["by_component"]) == pytest.approx(cb["total"])


def test_without_a_price_nothing_is_added():
    n = _network()
    cfg, _, _ = _solve(n)
    cb = _reconciled(n, cfg)
    assert cb["co2_cost"] == 0.0
    assert CO2_COMPONENT not in [r["component"] for r in cb["by_component"]]


def _hourly_efficiency(n):
    n.generators_t.efficiency["g"] = [0.5, 0.4, 0.25, 0.5]


def _override(n):
    n.generators_t[OVERRIDE_ATTR] = pd.DataFrame(
        {"g": [0.1, None, 0.3, 0.2]}, index=n.snapshots, dtype=float
    )


def _fuel_curve(n):
    n.generators.loc["g", "committable"] = True
    for column, value in (
        (fuel_curve.SLOPE, 2.2),
        (fuel_curve.NO_LOAD, 0.3),
        (fuel_curve.PRICE, 20.0),
    ):
        n.generators.loc["g", column] = value


@pytest.mark.parametrize("change", [_hourly_efficiency, _override, _fuel_curve])
def test_every_way_the_solve_prices_an_emitter(change):
    n = _network()
    change(n)
    cfg, _, _ = _solve(n, co2_price=100.0)
    cb = _reconciled(n, cfg)
    assert cb["co2_cost"] > 0


def test_the_price_is_the_solves_not_an_edited_one():
    n = _network()
    cfg, _state, _log = _solve(n, co2_price=100.0)
    before = compute_cost_breakdown(n, cfg)
    assert before["co2_cost"] > 0
    for price in (0.0, 200.0):
        after = compute_cost_breakdown(n, SolverConfig(co2_price=price))
        assert (after["co2_cost"], after["total"]) == (
            before["co2_cost"],
            before["total"],
        )
    # A solve without a price keeps that too: one typed later costs nothing.
    n = _network()
    _solve(n)
    assert compute_cost_breakdown(n, SolverConfig(co2_price=100.0))["co2_cost"] == 0.0


@pytest.mark.parametrize("ending", ["infeasible", "stopped", "crashed", "solved"])
def test_only_a_new_dispatch_changes_the_price_it_is_read_with(ending, monkeypatch):
    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    n = _network()
    cfg, _state, _log = _solve(n, co2_price=100.0)
    before = compute_cost_breakdown(n, cfg)["co2_cost"]
    dearer, stop = SolverConfig(co2_price=200.0), threading.Event()
    if ending == "infeasible":
        n.loads.loc["l", "p_set"] = 50.0  # more than the plant can serve
    elif ending in ("stopped", "crashed"):

        def optimize(*_args, **_kwargs):
            if ending == "crashed":
                raise RuntimeError("the solver broke")
            stop.set()
            raise KeyboardInterrupt

        monkeypatch.setattr(type(n.optimize), "__call__", optimize)
    status, _condition = run_simulation(
        dearer,
        n,
        PyPSAService.get_lock(),
        stop,
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    after = compute_cost_breakdown(n, dearer)["co2_cost"]
    if ending == "solved":
        assert status in ("ok", "optimal")
        assert after == pytest.approx(2 * before)
    else:
        assert status not in ("ok", "optimal")
        assert after == before > 0


@pytest.mark.parametrize(
    "damaged",
    [
        [],
        "100",
        None,
        {},
        {"co2_price": "dear", "co2_price_per_period": {}},
        {"co2_price": float("nan"), "co2_price_per_period": {}},
        {"co2_price": 1.0, "co2_price_per_period": [5]},
        {"co2_price": 1.0, "co2_price_per_period": {"soon": 5}},
    ],
)
def test_a_damaged_price_record_makes_the_cost_unknown_not_zero(damaged):
    from services.co2_override import SOLVED_PRICE
    from services.results_workbook.overview import overview_figures

    n = _network()
    cfg, _state, _log = _solve(n, co2_price=100.0)
    whole = compute_cost_breakdown(n, cfg)
    n.meta[SOLVED_PRICE] = damaged
    cb = compute_cost_breakdown(n, cfg)
    assert cb["co2_cost"] is None
    assert cb["total"] == pytest.approx(whole["total"] - whole["co2_cost"])
    assert horizon_system_cost(n, cfg) is None
    figures = overview_figures(
        n, cfg, None, lambda n_, comp, attr, *_: getattr(getattr(n_, comp), attr)
    )
    line = next(x for x in figures.lines if x.key == "co2_cost")
    assert line.total is None and "can't be read" in line.note


def test_a_network_solved_before_the_price_was_kept_reads_the_settings():
    from services.co2_override import SOLVED_PRICE

    n = _network()
    cfg, _state, _log = _solve(n, co2_price=100.0)
    want = compute_cost_breakdown(n, cfg)["co2_cost"]
    del n.meta[SOLVED_PRICE]
    assert compute_cost_breakdown(n, cfg)["co2_cost"] == want > 0


def test_a_gensets_no_load_co2_counts_without_an_efficiency():
    n = _network()
    _fuel_curve(n)
    cfg, _state, _log = _solve(n, co2_price=100.0)
    n.generators["efficiency"] = 0.0
    n.generators["fuel_curve_slope"] = 0.0
    no_load = fuel_curve.no_load_fuel_t(n)["g"]
    paid = float((no_load * n.snapshot_weightings.objective).sum()) * FUEL_T * 100.0
    assert sum(v for *_, v in co2_cost_items(n, cfg)) == pytest.approx(paid) != 0


def test_an_emitter_the_solve_leaves_unpriced_costs_nothing():
    n = _network()
    cfg, _, _ = _solve(n, co2_price=100.0)
    n.generators.loc["g", "efficiency"] = 0.0
    assert co2_cost_items(n, cfg) == []


def test_an_override_is_priced_only_beside_an_emitting_carrier():
    """The solve prices an overridden generator of any carrier, once one carrier emits."""
    for emitting in (True, False):
        n = _network()
        n.add("Carrier", "import")
        n.generators.loc["g", "carrier"] = "import"
        n.generators_t[OVERRIDE_ATTR] = pd.DataFrame({"g": 0.3}, index=n.snapshots)
        if not emitting:
            n.carriers.loc["Gas", "co2_emissions"] = 0.0
        cfg, _state, _log = _solve(n, co2_price=100.0)
        paid = float((n.generators_t.p["g"] * 7.0).sum()) * 0.3 * 100.0
        got = {carrier: v for carrier, _period, v in co2_cost_items(n, cfg)}
        assert got == ({"import": pytest.approx(paid)} if emitting else {})
        _reconciled(n, cfg)


PER_PERIOD = {
    "co2_price": 40.0,
    "co2_price_per_period": {2030: 100.0},  # 2035 falls back to the single price
    "multi_investment_periods": True,
    "investment_periods": [2030, 2035],
}


def test_each_period_pays_its_own_price():
    n = _network((2030, 2035))
    cfg, _, _ = _solve(n, **PER_PERIOD)
    cb = _reconciled(n, cfg)
    tonnes = 8.0 * HOURS * 7.0 * FUEL_T / 0.5
    paid = {
        p["period"]: next(
            c["opex"] for c in p["by_component"] if c["component"] == CO2_COMPONENT
        )
        for p in cb["by_period"]
    }
    assert paid == {
        2030: pytest.approx(tonnes * 100.0 * 5),
        2035: pytest.approx(tonnes * 40.0 * 3),
    }
    assert cb["co2_cost"] == pytest.approx(sum(paid.values()))


def test_a_period_by_period_solve_reports_the_same_total_in_its_log():
    n = _network((2030, 2035))
    cfg, _, log = _solve(n, solve_strategy="myopic", **PER_PERIOD)
    total = horizon_system_cost(n, cfg)
    assert compute_cost_breakdown(n, cfg)["total"] == pytest.approx(total)
    assert f"€{total:,.2f} (myopic horizon total" in log


def test_the_penalty_for_unserved_energy_stays_outside():
    n = _network()
    n.loads.loc["l", "p_set"] = 12.0
    cfg, state, _ = _solve(n, co2_price=100.0, voll=1000.0)
    cb = compute_cost_breakdown(n, cfg)
    unserved = 2.0 * HOURS * 7.0 * 1000.0
    assert state["last_lost_load"]["lost_load_cost_eur"] == pytest.approx(unserved)
    assert cb["total"] == pytest.approx(10.0 * HOURS * 7.0 * 90.0)
    assert cb["total"] + unserved == pytest.approx(float(n.objective), rel=1e-6)


def test_the_lifecycle_cost_counts_it_as_operation():
    n = _network()
    cfg, _, _ = _solve(n, co2_price=100.0)
    cell = next(c for c in horizon_cost_cells(n, cfg) if c.technology == "co2:Gas")
    assert cell.parts == (
        ("variable_opex", pytest.approx(compute_cost_breakdown(n, cfg)["co2_cost"])),
    )


def test_the_workbook_names_it_inside_the_total():
    from services.results_workbook.overview import overview_figures

    n = _network((2030, 2035))
    cfg, _, _ = _solve(n, **PER_PERIOD)
    cb = compute_cost_breakdown(n, cfg)
    figures = overview_figures(
        n, cfg, None, lambda n_, comp, attr, *_: getattr(getattr(n_, comp), attr)
    )
    line = next(x for x in figures.lines if x.key == "co2_cost")
    assert line.total * 1e6 == pytest.approx(cb["co2_cost"])
    assert sum(line.by_period.values()) == pytest.approx(line.total)
