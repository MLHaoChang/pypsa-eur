"""A switched-off asset with on/off operation, modules or ramp limits leaves the plan as it is without the asset
(E1-37). It stopped the solve with an error from PyPSA."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.solver import inactive_parts
from services.solver_service import SolverConfig, run_simulation

UNIT = {"p_nom": 10.0, "marginal_cost": 1.0, "p_min_pu": 0.4}
ON_OFF = {**UNIT, "committable": True, "start_up_cost": 50.0}
MODULES = {"p_nom_extendable": True, "p_nom_mod": 5.0, "p_nom_max": 20.0}
KINDS = {
    "on/off": ON_OFF,
    "on/off with ramps": {**ON_OFF, "ramp_limit_up": 0.5, "ramp_limit_start_up": 0.6},
    "ramps": {**UNIT, "ramp_limit_up": 0.5},
    "on/off modules": {**ON_OFF, "p_nom_mod": 5.0},
    "on/off modules to buy": {**ON_OFF, **MODULES, "capital_cost": 1.0},
    "on/off modules to buy, with ramps": {
        **ON_OFF,
        **MODULES,
        "capital_cost": 1.0,
        "ramp_limit_up": 0.3,
        "ramp_limit_start_up": 0.6,
    },
    "modules to buy": {**UNIT, **MODULES, "capital_cost": 1.0},
}


def _net(unit=None, *, link=False, beside=False, periods=False, **more):
    n = pypsa.Network()
    n.snapshots = range(6)
    if periods:
        n.snapshots = pd.MultiIndex.from_product([[2030, 2040], range(6)])
        n.investment_periods = [2030, 2040]
    n.add("Bus", ["b", "fuel"])
    load = [8.0, 8.0, 0.0, 9.0, 9.0, 3.0] * (2 if periods else 1)
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Generator", "buy", bus="b", p_nom=100.0, marginal_cost=100.0)
    n.add("Generator", "gas", bus="fuel", p_nom=100.0, marginal_cost=1.0)
    if beside:
        n.add("Generator", "other", bus="b", **{**ON_OFF, "p_nom": 6.0})
    if unit:
        at = {"bus0": "fuel", "bus1": "b"} if link else {"bus": "b"}
        n.add("Link" if link else "Generator", "unit", **at, **{**unit, **more})
    return n


def _run(n, **cfg):
    log = queue.SimpleQueue()
    status, condition = run_simulation(
        SolverConfig(**cfg), n, threading.Lock(), threading.Event(), log
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert (status, condition) == ("ok", "optimal"), "\n".join(lines)[-3000:]
    return n


def _same(n, without):
    assert n.objective == pytest.approx(without.objective)
    names = without.generators.index
    pd.testing.assert_frame_equal(n.generators_t.p[names], without.generators_t.p)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("link", [False, True])
@pytest.mark.parametrize("beside", [False, True])
def test_a_switched_off_asset_changes_nothing(kind, link, beside):
    n = _net(KINDS[kind], link=link, beside=beside, active=False)
    table = "links" if link else "generators"
    before = getattr(n, table).copy()
    _same(_run(n), _run(_net(beside=beside)))
    # The inputs are as the user entered them.
    after = getattr(n, table)
    for column in ("committable", "p_nom_mod", "active", "p_nom_extendable"):
        pd.testing.assert_series_equal(after[column], before[column])
    for column in ("ramp_limit_up", "ramp_limit_down"):
        pd.testing.assert_series_equal(after[column], before[column])


@pytest.mark.parametrize("strategy", ["full", "rolling"])
def test_in_windows_too(strategy):
    cfg = {"solve_strategy": strategy, "rolling_horizon": 3, "rolling_overlap": 0}
    n = _net(ON_OFF, beside=True, active=False)
    _same(_run(n, **cfg), _run(_net(beside=True), **cfg))


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("kind", KINDS)
def test_with_several_periods_too(kind, strategy):
    cfg = {"multi_investment_periods": True, "solve_strategy": strategy}
    n = _net(KINDS[kind], beside=True, periods=True, active=False)
    _same(_run(n, **cfg), _run(_net(beside=True, periods=True), **cfg))


def test_a_ramp_limit_by_the_hour_is_put_back():
    n = _net(ON_OFF, active=False)
    limits = pd.DataFrame({"unit": 0.5, "buy": 1.0}, index=n.snapshots)
    n.generators_t.ramp_limit_up = limits.copy()
    _same(_run(n), _run(_net()))
    assert n.generators_t.ramp_limit_up.equals(limits)


@pytest.mark.parametrize("link", [False, True])
@pytest.mark.parametrize("strategy", ["full", "myopic"])
def test_a_unit_that_runs_in_some_periods_only_keeps_its_rules(link, strategy):
    """Built for 2040: nothing in 2030, and in 2040 it covers the hours that its minimum load allows."""
    unit = {**ON_OFF, "start_up_cost": 0.0, "build_year": 2040, "lifetime": 20.0}
    n = _net(unit, link=link, periods=True)
    _run(n, multi_investment_periods=True, solve_strategy=strategy)
    bought = n.generators_t.p["buy"]
    assert bought.loc[2030].tolist() == pytest.approx([8.0, 8.0, 0.0, 9.0, 9.0, 3.0])
    assert bought.loc[2040].tolist() == pytest.approx([0.0, 0.0, 0.0, 0.0, 0.0, 3.0])


def test_a_switched_off_process_unit_leaves_the_plan_and_its_check():
    process = {**ON_OFF, "eh_process": True}
    n = _net(process, link=True, active=False)
    _same(_run(n), _run(_net()))
    # Beside one that runs, whose plan is checked hour by hour after the solve.
    n, without = _net(process, link=True), _net(process, link=True)
    n.add("Link", "off", bus0="fuel", bus1="b", **process, active=False)
    _same(_run(n), _run(without))


@pytest.mark.parametrize("periods", [False, True])
def test_a_plain_switched_off_asset_beside_one_with_a_ramp_limit(periods):
    """No on/off operation is needed: the ramp limit of any other generator was enough to stop the solve."""

    def net(unit=None, **more):
        n = _net(unit, periods=periods, **more)
        ramps = {"ramp_limit_up": 0.3, "ramp_limit_down": 0.3}
        n.add("Generator", "slow", bus="b", p_nom=6.0, marginal_cost=2.0, **ramps)
        return n

    cfg = {"multi_investment_periods": periods}
    _same(_run(net(UNIT, active=False), **cfg), _run(net(), **cfg))


@pytest.mark.parametrize("kind", KINDS)
def test_pypsa_alone_still_stops(kind, monkeypatch):
    """Once this fails, PyPSA leaves the asset out itself and ``inactive_parts._ROWS`` can go."""
    optimize = inactive_parts.optimize
    for name in inactive_parts._ROWS:
        monkeypatch.setattr(optimize, name, getattr(optimize, name).pypsa_original)
    with pytest.raises((KeyError, ValueError)):
        _net(KINDS[kind], active=False).optimize.create_model()


def test_a_failing_row_leaves_the_table_whole():
    def fails(n, component, attr):
        assert list(n.generators.index) == ["buy", "gas"]
        raise RuntimeError(component)

    n = _net(ON_OFF, active=False)
    with pytest.raises(RuntimeError, match="Generator"):
        inactive_parts._of_active_parts(fails)(n, "Generator", "p_nom")
    assert list(n.generators.index) == ["buy", "gas", "unit"]
