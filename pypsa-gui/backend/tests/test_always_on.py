"""An always-on asset beside an on/off unit keeps its ramp limit from window to window and stage to stage (E1-57)."""

import queue
import threading
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import always_on, solve_rules
from services.solver_service import SolverConfig, run_simulation

LOAD = [4.0, 5.0, 6.0, 6.0, 5.0, 4.0]
#: Dearer than all else, so it never runs.
UNUSED = {"marginal_cost": 900.0, "p_min_pu": 0.0}
BOTH = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2}


def _net(kind="Generator", *, load=LOAD, on_off=True, periods=False, gas=None, **steam):
    n = pypsa.Network()
    n.snapshots = range(len(load))
    if periods:
        half = range(len(load) // 2)
        n.snapshots = pd.MultiIndex.from_product([[2030, 2040], half])
        n.investment_periods = [2030, 2040]
    n.add("Bus", ["b", "fuel"])
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Generator", "source", bus="fuel", p_nom=99.0)
    n.add("Generator", "dear", bus="b", p_nom=50.0, marginal_cost=500.0)
    at = {"bus0": "fuel", "bus1": "b"} if kind == "Link" else {"bus": "b"}
    n.add(kind, "steam", **at, p_nom=10.0, marginal_cost=10.0, **(steam or BOTH))
    unit = {"p_nom": 20.0, "marginal_cost": 60.0, "p_min_pu": 0.1, **(gas or {})}
    n.add(kind, "gas", **at, committable=on_off, **unit)
    return n


def _run(n, **cfg):
    log = queue.SimpleQueue()
    result = run_simulation(
        SolverConfig(**cfg), n, threading.Lock(), threading.Event(), log
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert result == ("ok", "optimal"), "\n".join(lines)[-1500:]
    return n


def _windows(horizon=2, overlap=0):
    return {
        "solve_strategy": "rolling",
        "rolling_horizon": horizon,
        "rolling_overlap": overlap,
    }


def _output(n, name="steam"):
    for kind, attr in (("Generator", "p"), ("Link", "p0")):
        if name in n.c[kind].static.index:
            return n.c[kind].dynamic[attr][name].to_numpy()


@pytest.mark.parametrize("kind", ["Generator", "Link"])
@pytest.mark.parametrize("limits", [BOTH, {"ramp_limit_down": 0.2}])
@pytest.mark.parametrize("horizon, overlap", [(2, 0), (3, 1)])
def test_windows_give_the_plan_of_the_whole_solve(kind, limits, horizon, overlap):
    """The second window had no plan: the row of a start, with a limit downwards, asks for a rise."""
    whole = _run(_net(kind, **limits))
    parts = _run(_net(kind, **limits), **_windows(horizon, overlap))
    np.testing.assert_allclose(_output(parts), LOAD, atol=1e-6)
    np.testing.assert_allclose(_output(parts), _output(whole), atol=1e-6)


@pytest.mark.parametrize("kind", ["Generator", "Link"])
def test_a_limit_upwards_holds_at_the_first_hour_of_a_window(kind):
    """It could rise by its size there."""
    load = [2.0, 2.0, 10.0, 10.0]
    n = _run(_net(kind, load=load, ramp_limit_up=0.2), **_windows())
    np.testing.assert_allclose(_output(n), [2.0, 2.0, 4.0, 6.0], atol=1e-6)


@pytest.mark.parametrize("on_off", [True, False])
def test_period_by_period_too(on_off):
    """Without an on/off unit it was right."""
    n = _net(periods=True, on_off=on_off, gas=UNUSED)
    _run(n, multi_investment_periods=True, solve_strategy="myopic")
    rise = np.diff(_output(n))
    assert np.abs(rise).max() <= 2.0 + 1e-6


@pytest.mark.parametrize("strategy", ["myopic", "full"])
def test_a_plant_built_in_a_later_stage_begins_from_0(strategy):
    n = _net(load=[8.0] * 6, periods=True, gas=UNUSED)
    n.generators.loc["steam", ["build_year", "lifetime"]] = [2040, 20.0]
    _run(n, multi_investment_periods=True, solve_strategy=strategy)
    np.testing.assert_allclose(_output(n), [0, 0, 0, 2, 4, 6], atol=1e-6)


def test_zeros_of_an_earlier_run_do_not_count():
    n = _run(_net(), **_windows())
    assert (n.generators_t.status["steam"] == 0.0).any()
    _run(n, **_windows())
    np.testing.assert_allclose(_output(n), LOAD, atol=1e-6)


@pytest.mark.parametrize("before", [0.0, 12.0], ids=["off", "on"])
def test_the_on_off_unit_keeps_its_own_state(before, monkeypatch):
    """Off or on at the end of the first window, the next one goes on from there as it did before."""
    from pypsa.optimization import optimize

    def solved():
        gas = {"marginal_cost": 1.0, "p_min_pu": 0.5, "start_up_cost": 7.0}
        n = _net(load=[before, before, 12.0, 12.0], gas=gas, ramp_limit_up=1.0)
        n.generators.loc["gas", "up_time_before"] = int(before > 0)
        return _run(n, **_windows())

    n = solved()
    corrected = optimize.define_ramp_limit_constraints
    plain = corrected.__wrapped__
    monkeypatch.setattr(optimize, "define_ramp_limit_constraints", plain)
    m = solved()
    for table in ("p", "status", "start_up", "shut_down"):
        got, want = n.generators_t[table]["gas"], m.generators_t[table]["gas"]
        np.testing.assert_allclose(got, want, atol=1e-6)
    assert n.generators_t.status["gas"].tolist() == [before > 0] * 2 + [1, 1]


def test_a_study_without_an_on_off_unit_is_as_before():
    n = _run(_net(on_off=False, gas=UNUSED), **_windows())
    m = _run(_net(gas=UNUSED), **_windows())
    np.testing.assert_allclose(_output(n), _output(m), atol=1e-6)


def test_the_stored_state_is_left_as_it_was():
    n = _net()
    status = pd.DataFrame({"steam": 0.0, "gas": 1.0}, index=n.snapshots)
    n.generators_t["status"] = status.copy()
    with always_on._unset(n.c.generators):
        assert n.generators_t.status["steam"].isna().all()
        assert (n.generators_t.status["gas"] == 1.0).all()
    pd.testing.assert_frame_equal(n.generators_t.status, status, check_names=False)


def test_installed_once():
    from pypsa.optimization import optimize

    before = optimize.define_ramp_limit_constraints
    always_on.install()
    assert optimize.define_ramp_limit_constraints is before


WINDOWS = {"solve_strategy": "rolling"}


@pytest.mark.parametrize(
    "net, cfg, reached",
    [
        ({}, WINDOWS, True),
        ({}, {"solve_strategy": "myopic"}, True),
        ({"kind": "Link"}, WINDOWS, True),
        ({"ramp_limit_start_up": 0.5}, WINDOWS, True),
        ({}, {"solve_strategy": "full"}, False),
        ({}, {}, False),
        ({"on_off": False}, WINDOWS, False),
        ({"gas": {"active": False}}, WINDOWS, False),
        ({"marginal_quadratic": 0.0}, WINDOWS, False),  # no ramp limit
        ({"gas": BOTH, "marginal_quadratic": 0.0}, WINDOWS, False),  # its own only
    ],
)
def test_which_stored_plans_read_out_of_date(net, cfg, reached):
    n = _net(**net)
    for settings in (cfg, SimpleNamespace(**cfg)):
        assert always_on.touches(n, settings) is reached
        assert (always_on.RULE in solve_rules.touching(n, settings)) is reached


PERIODS = {"multi_investment_periods": True}


#: The method whose plan is checked: with real starts (the default) there is nothing left to check.
RELAXED = {**PERIODS, "process_uc": "linearised"}


def _checked(limits=BOTH, *, periods=True, process=True, **unit):
    """A process unit in a relaxed plan of one piece: checked period by period after it."""
    return _net("Link", periods=periods, gas={"eh_process": process, **unit}, **limits)


@pytest.mark.parametrize("limits", [BOTH, {"ramp_limit_down": 0.2}])
def test_the_check_of_process_units_after_the_plan_too(limits):
    """The second period was "unverified: … infeasible", also after a plan solved in one piece."""
    state = {}
    log = queue.SimpleQueue()
    n = _checked(limits)
    result = run_simulation(
        SolverConfig(**RELAXED),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        lambda **kw: state.update(kw),
    )
    assert result == ("ok", "optimal")
    rows = state["last_process_uc_check"]["periods"]
    assert [(r["period"], r["status"]) for r in rows] == [(2030, "ok"), (2040, "ok")]


@pytest.mark.parametrize(
    "net, cfg, reached",
    [
        ({}, RELAXED, True),
        ({}, PERIODS, False),  # planned with real starts
        ({"limits": {"ramp_limit_up": 0.2}}, RELAXED, True),
        ({}, {**PERIODS, "process_uc": "binary"}, False),  # no relaxed plan, no check
        ({"process": False}, RELAXED, False),
        ({"active": False}, RELAXED, False),
        ({"periods": False}, {}, False),  # checked from the first hour on
    ],
)
def test_which_stored_checks_read_out_of_date(net, cfg, reached):
    assert always_on.touches(_checked(**net), SolverConfig(**cfg)) is reached


@pytest.mark.parametrize("hours, reached", [(8760, True), (168, False)])
def test_the_weeks_that_the_check_samples_from_a_year(hours, reached):
    n = _checked(periods=False)
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    assert always_on.touches(n, SolverConfig()) is reached


def test_a_limit_by_hour_counts():
    n = _net(marginal_quadratic=0.0)
    n.generators_t.ramp_limit_up["steam"] = np.nan
    assert not always_on.touches(n, WINDOWS)
    n.generators_t.ramp_limit_up["steam"] = [0.2] * len(LOAD)
    assert always_on.touches(n, WINDOWS)
