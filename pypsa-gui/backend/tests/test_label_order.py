"""A ramp limit holds for its own generator or link, whatever the order of the list (E1-54)."""

from __future__ import annotations

import itertools
import queue
import threading

import pandas as pd
import pypsa
import pytest
import xarray as xr
from linopy import expressions

from services.failure_taxonomy import classify_failure
from services.solver import inactive_parts, label_order, ramp_limits, solve_rules
from services.solver_service import SolverConfig, run_simulation

#: A cost for the eight hours of the study, as the cost per year that the app takes.
YEAR = 8760 / 8
UNITS = {
    "buy": {"p_nom": 100.0, "marginal_cost": 50.0},
    "steam": {
        "p_nom": 10.0,
        "marginal_cost": 10.0,
        "ramp_limit_up": 0.1,
        "ramp_limit_down": 0.1,
    },
    "pv": {
        "p_nom_extendable": True,
        "p_nom_max": 16.0,
        "capital_cost": 200.0 * YEAR,
        "marginal_cost": 0.0,
    },
}
SLOW = {"ramp_limit_up": 0.25, "ramp_limit_down": 0.25}
LOAD = [4.0, 2.0, 8.0, 8.0, 14.0, 8.0, 3.0, 8.0]
KINDS = pytest.mark.parametrize("kind", ["Generator", "Link"])


def _net(units, order=None, *, kind="Generator", periods=False):
    n = pypsa.Network()
    hours = range(len(LOAD))
    n.snapshots = hours
    if periods:
        n.snapshots = pd.MultiIndex.from_product([[2030, 2040], hours])
        n.investment_periods = [2030, 2040]
    n.add("Bus", ["b", "fuel"])
    n.add("Load", "l", bus="b", p_set=LOAD * (2 if periods else 1))
    if kind == "Link":
        n.add("Generator", "supply", bus="fuel", p_nom=1e3)
    at = {"bus0": "fuel", "bus1": "b"} if kind == "Link" else {"bus": "b"}
    for name in order or units:
        n.add(kind, name, **at, **units[name])
    return n


def _run(n, **cfg):
    log = queue.SimpleQueue()
    result = run_simulation(
        SolverConfig(**cfg), n, threading.Lock(), threading.Event(), log
    )
    return result, [str(log.get()) for _ in range(log.qsize())]


def _solved(n, **cfg):
    result, said = _run(n, **cfg)
    assert result == ("ok", "optimal"), "\n".join(said)[-2000:]
    return n


def _output(n, kind):
    return n.links_t.p0 if kind == "Link" else n.generators_t.p


@KINDS
def test_the_order_of_the_list_does_not_change_the_plan(kind):
    """The limit of `steam` read the size of `pv`: the plan cost 710, 1,070 or 1,360 by the order of the list."""
    costs = set()
    for order in itertools.permutations(UNITS):
        n = _net(UNITS, order, kind=kind)
        _solved(n)
        costs.add(round(float(n.objective), 4))
        assert _output(n, kind)["steam"].diff().abs().max() <= 1.0 + 1e-5
        assert ramp_limits.steps_above(n) == []
    assert len(costs) == 1


@KINDS
@pytest.mark.parametrize(
    "limits",
    [
        {"ramp_limit_up": 0.1},
        {"ramp_limit_down": 0.1},
        {"ramp_limit_up": [0.1, 0.1, 0.3, 0.1, 0.1, 0.1, 0.1, 0.2]},
        {"ramp_limit_down": [0.1, 0.4, 0.1, 0.1, 0.1, 0.2, 0.1, 0.1]},
    ],
    ids=["up", "down", "up-by-hour", "down-by-hour"],
)
def test_one_direction_and_limits_by_hour(kind, limits):
    """`steam` moves by no more than its own limit of that hour, whatever comes before it in the list."""
    ((which, share),) = limits.items()
    allowed = 10.0 * pd.Series(share, index=range(len(LOAD)), dtype=float)
    steam = {"p_nom": 10.0, "marginal_cost": 10.0, **limits}
    costs = set()
    for order in itertools.permutations(UNITS):
        n = _solved(_net({**UNITS, "steam": steam}, order, kind=kind))
        costs.add(round(float(n.objective), 4))
        step = _output(n, kind)["steam"].diff().iloc[1:]
        step = step if which == "ramp_limit_up" else -step
        assert (step <= allowed.iloc[1:] + 1e-5).all()
        assert step.max() > 0.9  # the limit was at work
    assert len(costs) == 1


@KINDS
def test_an_asset_with_a_ramp_limit_and_a_size_to_choose(kind):
    """It may move by a quarter of the size it gets, and no other asset by its size."""
    units = {**UNITS, "engine": {**UNITS["pv"], **SLOW, "capital_cost": 20.0 * YEAR}}
    costs = set()
    for order in itertools.islice(itertools.permutations(units), 0, None, 5):
        n = _solved(_net(units, order, kind=kind))
        costs.add(round(float(n.objective), 4))
        built = n.c[kind].static.at["engine", "p_nom_opt"]
        assert built > 0
        moved = _output(n, kind)["engine"].diff().abs().max()
        assert moved <= built / 4 + 1e-5
    assert len(costs) == 1


@KINDS
def test_beside_an_on_off_unit(kind):
    """The row of `steam` or `pv` took over the on/off terms of another unit."""
    on_off = {
        "p_nom": 6.0,
        "marginal_cost": 8.0,
        "committable": True,
        "p_min_pu": 0.5,
        "start_up_cost": 20.0,
        **SLOW,
    }
    units = {**UNITS, "gas": on_off}
    costs = set()
    for order in itertools.islice(itertools.permutations(units), 0, None, 5):
        n = _solved(_net(units, order, kind=kind), mip_gap=0.0)
        costs.add(round(float(n.objective), 3))
        assert _output(n, kind)["steam"].diff().abs().max() <= 1.0 + 1e-5
    assert len(costs) == 1


@pytest.mark.parametrize(
    "cfg",
    [
        {"multi_investment_periods": True},
        {"multi_investment_periods": True, "solve_strategy": "myopic"},
        {"solve_strategy": "rolling", "rolling_horizon": 4, "rolling_overlap": 0},
        {"transmission_losses": True},
    ],
    ids=["periods", "myopic", "windows", "losses"],
)
def test_in_every_kind_of_solve(cfg):
    periods = cfg.get("multi_investment_periods", False)
    for order in itertools.permutations(UNITS):
        n = _solved(_net(UNITS, order, periods=periods), **cfg)
        assert ramp_limits.steps_above(n) == []


# ── the correction of linopy ─────────────────────────────────────────────────


def test_only_the_same_names_in_another_order_are_moved():
    first = xr.DataArray([1.0, 2.0, 3.0], coords={"name": ["c", "a", "b"]})
    other = xr.DataArray([10.0, 20.0, 30.0], coords={"name": ["a", "b", "c"]})
    assert label_order._in_order_of(first, other).values.tolist() == [30.0, 10.0, 20.0]
    # Hours moved by one, as PyPSA joins an hour to the one before, and any other name.
    for names in (["b", "c", "d"], ["a", "b", "b"], ["c", "a", "b"]):
        same = other.assign_coords(name=names)
        assert label_order._in_order_of(first, same) is same


def test_numbers_and_expressions_go_by_name():
    n = _net(UNITS, ["steam", "buy", "pv"])
    n.optimize.create_model()
    p = n.model["Generator-p"].isel(snapshot=0, drop=True)
    turned = p.sel(name=["buy", "pv", "steam"])
    size = xr.DataArray([1.0, 2.0, 3.0], coords={"name": ["buy", "pv", "steam"]})
    for expr in (p + 1.0 * turned, 1.0 * p + turned, 1.0 * p - (-1.0 * turned)):
        labels = expr.data["vars"].sel(name="steam").values
        assert len(set(labels.tolist())) == 1
    assert (1.0 * p + size).const.sel(name="steam") == 3.0
    assert (1.0 * p * size).coeffs.sel(name="steam").squeeze() == 3.0


def test_installed_once_and_everywhere():
    before = expressions.merge
    label_order.install()
    inactive_parts.install()
    assert expressions.merge is before
    from pypsa.optimization import constraints, global_constraints, optimize

    for module in (constraints, global_constraints, optimize):
        assert module.merge is before


# ── the check after the solve and the mark on stored plans ───────────────────


@KINDS
def test_a_plan_that_breaks_a_ramp_limit_is_no_result(kind, monkeypatch):
    """Linopy without the correction. Once this fails, linopy or PyPSA goes by the names itself and ``label_order``
    can go."""
    monkeypatch.setattr(
        label_order, "_in_order_of", lambda first, other, skip=(): other
    )
    (status, why), said = _run(_net(UNITS, ["steam", "buy", "pv"], kind=kind))
    assert (status, why) == ("error", ramp_limits.BROKEN)
    line = next(x for x in said if "breaks a ramp limit" in x)
    assert f"{kind.lower()} “steam” rises by" in line
    assert "its ramp limit allows 1 MW" in line
    assert classify_failure(status, why)["title"] == "Ramp limit not held"


def _one(load, step_h=1.0, kind="Generator", **unit):
    """A bus with one asset, a dear one beside it, and hours of another length."""
    n = pypsa.Network()
    n.snapshots = pd.date_range("2030-01-01", periods=len(load), freq=f"{step_h}h")
    n.snapshot_weightings.loc[:, :] = step_h
    n.add("Bus", ["b", "far"])
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Generator", "dear", bus="b", p_nom=100.0, marginal_cost=500.0)
    n.add(
        "Generator",
        "sink",
        bus="b",
        p_nom=100.0,
        p_min_pu=-1,
        p_max_pu=0,
        marginal_cost=-1.0,
    )
    if kind == "Link":
        n.add("Generator", "market", bus="far", p_nom=99.0, p_min_pu=-1)
        n.add("Link", "unit", bus0="far", bus1="b", **unit)
    else:
        n.add("Generator", "unit", bus="b", **unit)
    return n


def test_a_direction_or_an_hour_without_a_limit_has_none():
    """PyPSA writes no row there; the check took one size per step."""
    n = _one([10.0, -10.0, 10.0, 10.0], kind="Link", p_nom=10.0, p_min_pu=-1.0)
    n.links_t.ramp_limit_down["unit"] = [float("nan")] * 3 + [0.5]
    n.generators.loc["sink", "marginal_cost"] = -50.0  # taking away costs
    _solved(n)
    assert n.links_t.p0["unit"].diff().max() == pytest.approx(20.0)
    n = _one([0.0, 14.0, 14.0], p_nom=10.0, p_max_pu=1.4, ramp_limit_down=0.5)
    _solved(n)
    assert n.generators_t.p["unit"].diff().max() == pytest.approx(14.0)


@pytest.mark.parametrize("step_h, rises", [(0.5, 16.67), (1.0, 18.33), (2.0, 19.17)])
def test_a_ramp_per_minute_counts_on_every_step_length(step_h, rises):
    """The simple-cycle turbine of the data center: 0.3 per minute, 5 minutes to start, modules of 20 MW."""
    unit = {
        "p_nom": 20.0,
        "committable": True,
        "p_min_pu": 0.4,
        "marginal_cost": 10.0,
        "up_time_before": 0,
        "ramp_limit_up": 1.0,
        "ramp_limit_down": 1.0,
        "ramp_limit_start_up": 55 / 60,
    }
    n = _one([0.0, 20.0, 20.0, 0.0], step_h, **unit)
    n.remove("Generator", "sink")  # so that it has to start in the second hour
    n.generators["eh_ramp_pu_per_min"] = 0.3
    n.generators["eh_start_time_h"] = 5 / 60
    n.generators.loc["dear", ["eh_ramp_pu_per_min", "eh_start_time_h"]] = float("nan")
    _solved(n, mip_gap=0.0)
    p = n.generators_t.p["unit"]
    assert p.diff().max() == pytest.approx(rises, abs=0.01)
    # One that starts faster than this step length allows is still found.
    n.generators_t.p.loc[n.snapshots[1], "unit"] = rises + 0.1
    assert "rises" in ramp_limits.steps_above(n)[0]


@pytest.mark.parametrize("edges", [{}, {"ramp_limit_start_up": 0.6}])
def test_an_islands_genset_may_start(edges, monkeypatch):
    """It is switched on and off for the solve only: after it, the table no longer says so."""
    from services import solver_service
    from services.solver import island

    unit = {"p_nom": 12.0, "marginal_cost": 10.0, "p_min_pu": 0.0, **edges}
    n = _one([0.0, 5.0, 8.0, 8.0], ramp_limit_up=0.3, ramp_limit_down=0.3, **unit)
    # Something to size: a solve that only dispatches switches nothing.
    n.add("Generator", "pv", bus="b", p_nom_extendable=True, p_nom_max=1.0)
    n.generators.loc["pv", "capital_cost"] = 1.0
    n.generators.loc["pv", "p_max_pu"] = 0.0
    config = {
        "requirements": {"linearised_uc": True},
        "units": {"unit": {"kind": "genset", "values": {"p_min_pu": 0.4}}},
    }
    monkeypatch.setattr(island, "load_project_island", lambda: config)
    monkeypatch.setattr(solver_service, "_wrap_with_island", lambda n, fn, *a, **k: fn)
    monkeypatch.setattr(island, "dispatch_only", lambda n, island: None)
    _solved(n, island_constraints=True)
    assert not n.generators.at["unit", "committable"]
    assert n.generators_t.p["unit"].diff().max() > 0.3 * 12.0 + 0.1


def test_the_solvers_own_count_of_starts_is_not_read():
    """In the first hour of a window it is free: a unit that stays off, or on, can be marked as started."""
    unit = {"p_nom": 10.0, "committable": True, "p_min_pu": 0.4, "marginal_cost": 10.0}
    limits = {"ramp_limit_up": 0.8, "ramp_limit_down": 0.8, "ramp_limit_start_up": 0.4}
    n = _solved(_one([4.0, 10.0, 10.0, 10.0], **unit, **limits), mip_gap=0.0)
    assert ramp_limits.steps_above(n) == []
    n.generators_t.start_up["unit"] = 1.0
    assert ramp_limits.steps_above(n) == []


def test_the_check_knows_starts_stops_periods_and_limits_by_hour():
    unit = {"p_nom": 10.0, "committable": True, "ramp_limit_start_up": 0.6, **SLOW}
    n = _net({"gas": unit, "steam": UNITS["steam"]})
    d = n.generators_t
    d.p = pd.DataFrame({"gas": [0, 6, 8.5, 6, 0, 0, 0, 0], "steam": 0.0}, dtype=float)
    d.status = pd.DataFrame({"gas": [0, 1, 1, 1, 0, 0, 0, 0]}, dtype=float)
    d.start_up = pd.DataFrame({"gas": [0.0, 1.0] + [0.0] * 6})
    assert ramp_limits.steps_above(n) == []  # a stop has no limit of its own: 1
    d.p.loc[2, "gas"] = 8.7
    (text,) = ramp_limits.steps_above(n)[:1]
    assert "rises by 2.7 MW in one step, and its ramp limit allows 2.5 MW" in text
    d.p.loc[2, "gas"], d.p.loc[1, "gas"] = 8.5, 6.5
    assert "allows 6 MW" in ramp_limits.steps_above(n)[0]
    d.p["gas"], d.p["steam"] = 0.0, [0.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0]
    assert "“steam” rises by 3 MW" in ramp_limits.steps_above(n)[0]
    d.ramp_limit_up = pd.DataFrame({"steam": [0.1, 0.3] + [0.1] * 6})
    assert ramp_limits.steps_above(n) == []
    n = _net({"steam": UNITS["steam"]}, periods=True)
    n.generators_t.p = pd.DataFrame({"steam": [0.0] * 8 + [9.0] * 8}, index=n.snapshots)
    assert ramp_limits.steps_above(n) == []


@KINDS
@pytest.mark.parametrize(
    "units, reached",
    [
        (UNITS, True),
        ({"pv": UNITS["pv"], "buy": UNITS["buy"]}, False),
        ({"steam": UNITS["steam"], "buy": UNITS["buy"]}, False),
        ({"engine": {**UNITS["pv"], **SLOW}}, True),
        ({"pv": UNITS["pv"], "gas": {**UNITS["steam"], "committable": True}}, False),
        ({"pv": UNITS["pv"], "steam": {**UNITS["steam"], "active": False}}, False),
        (
            {"pv": UNITS["pv"], "start": {"p_nom": 5.0, "ramp_limit_start_up": 0.5}},
            True,
        ),
    ],
)
def test_which_stored_plans_read_out_of_date(kind, units, reached):
    n = _net(units, kind=kind)
    cfg = SolverConfig()
    assert ramp_limits.touches(n, cfg) is reached
    assert (ramp_limits.RULE in solve_rules.touching(n, cfg)) is reached


def test_a_link_does_not_reach_a_generator():
    n = _net({"steam": UNITS["steam"]})
    n.add("Link", "line", bus0="fuel", bus1="b", p_nom_extendable=True)
    assert not ramp_limits.touches(n)
