"""E8-12: a connection schedule in MW limits a link the solve sizes, not a fraction of the size it picks.

The network of the issue: 60 EUR/MWh on the grid, 90 EUR/MWh on site, a 100 MW load, an import link the solve
may size up to 100 MW at 50,000 EUR/MW a year. Import is always worth its link, so only the schedule limits it.
"""
from __future__ import annotations

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import energization as en
from services.solver_service import SolverConfig, run_simulation

LINK = "import"


def network(schedule=30.0, periods=None, hours=24, **link):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    if periods:
        n.set_snapshots(pd.MultiIndex.from_product([periods, n.snapshots], names=["period", "timestep"]))
        n.investment_periods = periods
        n.investment_period_weightings["years"] = 10.0
        n.investment_period_weightings["objective"] = 10.0
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760.0 / hours
    for bus in ("grid", "site"):
        n.add("Bus", bus)
    n.add("Generator", "market", bus="grid", p_nom=1000.0, marginal_cost=60.0)
    n.add("Generator", "onsite", bus="site", p_nom=1000.0, marginal_cost=90.0)
    n.add("Load", "load", bus="site", p_set=100.0)
    kw = {"p_nom_extendable": True, "p_nom": 0.0, "p_nom_max": 100.0, "capital_cost": 50_000.0, **link}
    n.add("Link", LINK, bus0="grid", bus1="site", **kw)
    n.links["eh_role"] = "grid_import"
    if schedule is not None:
        n.links_t[en.ATTR] = pd.DataFrame({LINK: np.broadcast_to(schedule, len(n.snapshots))}, index=n.snapshots)
    return n


def solve(n, **cfg):
    status, condition = run_simulation(SolverConfig(**cfg), n, threading.Lock(), threading.Event(),
                                       queue.SimpleQueue(), state_update=lambda **kw: None)
    assert status in ("ok", "optimal"), condition
    return n.links_t.p0[LINK]


@pytest.mark.parametrize("link", [{"p_nom": 0.0}, {"p_nom": 20.0}, {"p_nom": 60.0}, {"p_nom_min": 80.0},
                                  {"p_nom_extendable": False, "p_nom": 100.0}])
def test_the_import_peaks_at_the_schedule(link):
    flow = solve(network(**link))
    assert flow.max() == pytest.approx(30.0) and flow.min() == pytest.approx(30.0)


def test_the_links_own_limit_still_binds_below_the_schedule():
    n = network(p_nom_min=100.0, p_max_pu=0.2)
    assert solve(n).max() == pytest.approx(20.0)


def test_an_hour_without_a_schedule_value_is_free():
    e = np.full(24, 30.0)
    e[5] = np.nan
    flow = solve(network(e, p_nom_min=100.0))
    assert flow.iloc[5] == pytest.approx(100.0)
    assert np.allclose(np.delete(flow.to_numpy(), 5), 30.0)


def test_reverse_flow_is_not_scheduled():
    """The schedule is an import limit: with power cheaper on site, the link exports past it, as a fixed link does."""
    flows = {}
    for ext in (True, False):
        n = network(p_nom_extendable=ext, p_nom=0.0 if ext else 100.0, p_nom_min=100.0 if ext else 0.0, p_min_pu=-1.0)
        n.generators.loc["market", "marginal_cost"], n.generators.loc["onsite", "marginal_cost"] = 90.0, 60.0
        n.add("Load", "town", bus="grid", p_set=80.0)
        flows[ext] = solve(n).to_numpy()
    assert np.allclose(flows[True], -80.0) and np.allclose(flows[True], flows[False])


@pytest.mark.parametrize("strategy", ["full", "myopic"])
def test_each_period_has_its_own_limit(strategy):
    # 100 MW from the start: a myopic run would else build the 30 MW of its first period and keep them.
    e = np.repeat([30.0, 70.0], 24)
    flow = solve(network(e, p_nom_min=100.0, periods=[2030, 2040], lifetime=50.0, build_year=2030),
                 multi_investment_periods=True, solve_strategy=strategy)
    assert flow.loc[2030].max() == pytest.approx(30.0) and flow.loc[2040].max() == pytest.approx(70.0)


@pytest.mark.parametrize("entered", [0.0, 40.0])
def test_the_steps_of_a_link_are_held_to_the_schedule_together(entered):
    """10 MW in 2030 and 20 MW in 2040 (each step its own link in the solve) beside what is there, with a schedule
    below their sum in 2040. A step alone may use its whole size."""
    e = np.repeat([entered + 10.0, entered + 25.0], 24)
    n = network(e, periods=[2030, 2040], p_nom=entered, lifetime=50.0, build_year=2030)
    n.meta["vintage_bounds"] = {"Link": {LINK: {"2030": {"p_nom_min": 10.0, "p_nom_max": 10.0},
                                                "2040": {"p_nom_min": 20.0, "p_nom_max": 20.0}}}}
    seen = {}
    real = en.schedule_rows

    def spy(m, snapshots):
        real(m, snapshots)
        seen["steps"] = [x for x in m.links.index if x.startswith(f"{LINK}@")]

    en.schedule_rows = spy
    try:
        solve(n, multi_investment_periods=True)
    finally:
        en.schedule_rows = real
    assert seen["steps"] == [f"{LINK}@2030", f"{LINK}@2040"]
    # The site load less its own generation is what came through the parent and its steps.
    total = 100.0 - n.generators_t.p["onsite"]
    assert total.loc[2030].max() == pytest.approx(entered + 10.0)
    assert total.loc[2040].max() == pytest.approx(entered + 25.0)


def test_a_rolling_run_holds_the_schedule_in_every_window():
    e = np.tile([30.0, 45.0], 12)
    n = network(e, p_nom_extendable=False, p_nom=100.0)
    flow = solve(n, solve_strategy="rolling", rolling_horizon=8, rolling_overlap=2)
    assert np.allclose(flow, e)


def test_the_rows_are_in_mw_under_an_objective_scale():
    assert solve(network(p_nom_min=100.0), user_objective_scale=1e-3).max() == pytest.approx(30.0)


def test_a_link_is_limited_once():
    """An extendable link by the row and never through p_max_pu; a fixed link through p_max_pu and never by a row."""
    for ext in (True, False):
        n = network(p_nom_extendable=ext, p_nom=60.0)
        undo = en.apply_energization(n)
        assert (LINK in n.links_t.p_max_pu.columns) is not ext
        n.optimize.create_model()
        en.schedule_rows(n, n.snapshots)
        assert (f"{en.ROW}-{LINK}" in n.model.constraints) is ext
        undo()
        assert LINK not in n.links_t.p_max_pu.columns


def test_the_emergency_dispatch_holds_the_schedule():
    """The co-optimised contingency dispatch has its own import variable. With the diesel out, a 4 MW schedule on a
    20 MW link leaves 6 of the 10 MW critical load unserved, whether the solve sizes the link or not."""
    from services.solver import contingency_dispatch as cd
    from tests.test_contingency_dispatch import VOLL, _site

    loss = cd.Scenario("diesel out", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    for ext in (True, False):
        n = _site()
        n.links.loc["import", ["p_nom_extendable", "p_nom_min", "p_nom_max", "efficiency"]] = [ext, 20.0, 20.0, 0.8]
        n.links_t[en.ATTR] = pd.DataFrame({"import": 5.0}, index=n.snapshots)
        en.apply_energization(n)
        fn = en.wrap_lp(n, cd.wrap(n, None, [loss], critical_loads=["dc"], voll=VOLL))
        status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
        assert status == "ok"
        out = cd.result(n, [loss], critical_loads=["dc"], voll=VOLL)["scenarios"]["diesel out"]
        assert out["expected_shortfall_mwh_per_yr"] == pytest.approx(8 * 6.0), ext


def test_the_hours_the_schedule_binds_have_a_shadow_price_on_a_sized_link():
    """A fixed link's schedule is in PyPSA's own limit, so its dual is in mu_upper; a sized link reads the same."""
    mu = {}
    for ext in (True, False):
        n = network(np.repeat([30.0, 200.0], 12), p_nom=100.0, p_nom_min=100.0, p_nom_extendable=ext)
        n.loads.loc["load", "p_set"] = 80.0
        solve(n, user_objective_scale=1e-2)
        mu[ext] = n.links_t.mu_upper[LINK].to_numpy()
    # One more MW of the schedule saves 30 EUR/MWh for the 365 hours each snapshot stands for.
    assert np.allclose(np.abs(mu[True][:12]), 30.0 * 365.0) and np.allclose(mu[True][12:], 0.0)
    assert np.allclose(mu[True], mu[False])


def test_the_island_study_solves_its_copies_with_the_rows():
    from services.solver import island as I

    peaks = []

    def solve_copy(c, extra, **kw):
        status = c.optimize(solver_name="highs", extra_functionality=extra, **kw)
        peaks.append(float(c.links_t.p0[LINK].max()))
        return status

    I.island_study(network(), {"requirements": {"scenarios": [], "values": {}}}, scenarios=[], solve=solve_copy)
    assert peaks == [pytest.approx(30.0)]


def test_the_template_check_solves_with_the_rows(monkeypatch):
    import pathlib
    import sys

    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "project_templates"))
    import _build

    seen = []
    real = en.schedule_rows
    monkeypatch.setattr(en, "schedule_rows", lambda n, s: (seen.append(LINK), real(n, s)))
    _build._verify_feasible(network(), "test")
    assert seen == [LINK]
