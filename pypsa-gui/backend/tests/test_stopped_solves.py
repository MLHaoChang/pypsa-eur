"""E1-56: a solve that stops at a limit is a plan only with a valid point in hand."""

import queue
import threading
from types import SimpleNamespace

import linopy
import numpy as np
import pandas as pd
import pypsa
import pytest

from services.failure_taxonomy import classify_failure
from services.solver import solve_rules, stopped_solves
from services.solver_service import SolverConfig, run_simulation

#: Stops the simplex method after its first step, on every machine.
STOP = {"simplex_iteration_limit": 1, "presolve": "off", "solver": "simplex"}
LOAD = [40.0, 70.0, 100.0, 90.0, 60.0, 80.0]


def _net(*, sized=True, periods=False, **plant):
    n = pypsa.Network()
    hours = range(len(LOAD))
    n.snapshots = hours
    if periods:
        n.snapshots = pd.MultiIndex.from_product([[2030, 2040], hours])
        n.investment_periods = [2030, 2040]
    times = 2 if periods else 1
    n.add("Bus", ["a", "b"])
    n.add("Line", "ab", bus0="a", bus1="b", x=1e-4, r=1e-7, s_nom=500.0)
    n.add("Load", "l", bus="b", p_set=LOAD * times)
    size = (
        {"p_nom_extendable": True, "p_nom_max": 300.0, "capital_cost": 50.0}
        if sized
        else {"p_nom": 80.0}
    )
    sun = [0.0, 0.5, 1.0, 0.8, 0.2, 0.0] * times
    n.add("Generator", "pv", bus="a", p_max_pu=sun, **size)
    n.add("Generator", "gas", bus="a", marginal_cost=40.0, **{**size, **plant})
    n.add("Generator", "dear", bus="b", p_nom=200.0, marginal_cost=300.0)
    return n


def _run(n, **cfg):
    log = queue.SimpleQueue()
    result = run_simulation(
        SolverConfig(**cfg), n, threading.Lock(), threading.Event(), log
    )
    return result, [str(log.get()) for _ in range(log.qsize())]


# ── every place that solves ──────────────────────────────────────────────────

PLACES = {
    "whole": {},
    "with losses": {"transmission_losses": True},
    "all periods": {"multi_investment_periods": True},
    "period by period": {
        "multi_investment_periods": True,
        "solve_strategy": "myopic",
    },
    "windows": {
        "solve_strategy": "rolling",
        "rolling_horizon": 3,
        "rolling_overlap": 0,
    },
}


@pytest.mark.parametrize("place", PLACES)
def test_a_stop_without_a_plan_is_no_result(place):
    """It read "ok" with a finite cost, although loads were not served."""
    cfg = PLACES[place]
    periods = cfg.get("multi_investment_periods", False)
    n = _net(periods=periods, sized=place != "windows")
    (status, condition), _said = _run(n, solver_options=STOP, **cfg)
    assert (status, condition) == ("warning", "iteration_limit")


@pytest.mark.parametrize("place", PLACES)
def test_a_finished_solve_is_as_before(place):
    cfg = PLACES[place]
    periods = cfg.get("multi_investment_periods", False)
    n = _net(periods=periods, sized=place != "windows")
    result, said = _run(n, **cfg)
    assert result == ("ok", "optimal"), "\n".join(said)[-1500:]
    served = n.generators_t.p.sum(axis=1)
    np.testing.assert_allclose(served, n.loads_t.p_set["l"], atol=0.01)


def test_the_log_says_that_there_is_no_result():
    _result, said = _run(_net(), solver_options=STOP)
    assert any("without a valid plan" in line for line in said)
    card = classify_failure("warning", "iteration_limit")
    assert card["title"] == "Solver iteration limit reached"


def test_a_period_whose_dispatch_stops_is_not_called_infeasible():
    """Nothing to size in the period: the check of the sizes already set stops at the limit."""
    n = _net(sized=False, periods=True)
    cfg = PLACES["period by period"]
    (status, condition), said = _run(n, solver_options=STOP, **cfg)
    assert (status, condition) == ("warning", "iteration_limit")
    assert not any("INFEASIBLE" in line for line in said)


@pytest.mark.parametrize("direct", [False, True], ids=["file", "direct"])
def test_a_solve_outside_run_simulation_too(direct):
    """The studies call PyPSA themselves."""
    n = _net()
    kw = {"io_api": "direct"} if direct else {}
    got = n.optimize(solver_name="highs", solver_options=STOP, **kw)
    assert got == ("warning", "iteration_limit")
    assert n.generators_t.p.empty


def test_a_round_of_the_sizing_loop_says_so_in_its_own_words():
    from services.adequacy import sizing_loop_runner as loop

    n = SimpleNamespace(objective=None)
    cfg = SimpleNamespace(mip_time_limit_s=60)
    info = {"uc": loop.UC_BINARY}
    status, words = loop._classify_mip(n, cfg, "time_limit", info, "warning")
    assert status == "warning"
    assert words == "no feasible solution before the 60 s MIP time limit"


# ── a stop with a plan in hand ───────────────────────────────────────────────


def test_a_whole_number_run_keeps_the_plan_it_has():
    """Stopped at its first plan: valid, but not proven the cheapest."""
    n = _net(sized=False, committable=True, p_min_pu=0.4, start_up_cost=900.0)
    # With presolve HiGHS 1.16.1 has the cheapest plan before it searches.
    options = {"mip_max_improving_sols": 1, "presolve": "off"}
    result, _said = _run(n, solver_options=options, mip_gap=0.0)
    assert result == ("ok", "terminated_by_limit")
    served = n.generators_t.p.sum(axis=1)
    np.testing.assert_allclose(served, n.loads_t.p_set["l"], atol=1e-5)


# ── reading the point ────────────────────────────────────────────────────────


def _model():
    m = linopy.Model()
    x = m.add_variables(lower=0, upper=10, coords=[[0, 1]], name="x")
    k = m.add_variables(integer=True, lower=0, upper=5, name="k")
    m.add_constraints(x.sum() == 12, name="balance")
    m.add_constraints(x.sel(dim_0=0) <= 3 * k, name="size")
    m.add_constraints(x.sel(dim_0=1) >= 2, name="least")
    m.add_objective(x.sum() + k)
    return m


@pytest.mark.parametrize(
    "point, valid",
    [
        ([6, 6, 2], True),
        ([6, 6 + 1e-6, 2], True),  # the solver's rounding
        ([6, 5, 2], False),  # the balance
        ([10.5, 1.5, 4], False),  # a bound, and the least
        ([6, 6, 1], False),  # the size
        ([12, 0, 4], False),
        ([5.4, 6.6, 1.8], False),  # not a whole number
        ([6, np.nan, 2], False),
    ],
)
def test_which_points_hold(point, valid):
    assert stopped_solves.holds(_model(), np.array(point, dtype=float)) is valid


def test_a_row_of_the_kind_at_least_is_checked():
    """No other row and no bound of the point 1 is missed."""
    m = linopy.Model()
    x = m.add_variables(lower=0, upper=10, name="x")
    m.add_constraints(x >= 2, name="least")
    m.add_objective(1 * x)
    held = [stopped_solves.holds(m, np.array([v])) for v in (1.0, 2.0, 3.0)]
    assert held == [False, True, True]


def test_an_on_off_size_is_0_or_at_least_its_minimum():
    m = linopy.Model()
    m.add_variables(lower=4, upper=10, semi_continuous=True, name="size")
    m.add_objective(1 * m["size"])
    held = [stopped_solves.holds(m, np.array([v])) for v in (0.0, 2.0, 4.0, 10.0, 11.0)]
    assert held == [True, False, True, True, False]


def test_a_model_with_rows_on_a_condition_is_not_taken_as_met():
    """An indicator row is not read, so its point counts as no plan."""
    m = linopy.Model()
    on = m.add_variables(binary=True, name="on")
    x = m.add_variables(lower=0, upper=10, name="x")
    m.add_objective(1 * x)
    assert stopped_solves.holds(m, np.array([1.0, 5.0]))
    m.add_indicator_constraints(on, 1, x, "<=", 3, name="cap")
    assert not stopped_solves.holds(m, np.array([1.0, 2.0]))


@pytest.mark.parametrize("cost", [np.nan, np.inf, -np.inf])
def test_a_cost_that_is_no_number_is_no_plan(cost):
    from linopy.constants import Result, Solution, Status

    m, point = _model(), np.array([6.0, 6.0, 2.0])
    result = Result(
        Status.from_termination_condition("time_limit"),
        Solution(point, np.full(3, np.nan), cost),
        solver_model=object(),
    )
    assert m.assign_result(result) == ("warning", "time_limit")


@pytest.mark.parametrize("valid", [True, False])
def test_another_solver_is_read_by_its_point(valid):
    """Only HiGHS says itself whether its point is valid."""
    from linopy.constants import Result, Solution, Status

    point = np.array([6.0, 6.0 if valid else 5.0, 2.0])
    m = _model()
    result = Result(
        Status.from_termination_condition("time_limit"),
        Solution(point, np.full(3, np.nan), 14.0),
        solver_model=object(),
    )
    status, condition = m.assign_result(result)
    assert (status, condition) == ("ok" if valid else "warning", "time_limit")
    assert ("solution" in m.variables["x"].data) is valid


def test_installed_once():
    before = linopy.Model.assign_result
    stopped_solves.install()
    assert linopy.Model.assign_result is before


# ── stored plans ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "plant, cfg, reached",
    [
        ({}, {}, False),
        ({}, {"solver_options": {"time_limit": 60}}, True),
        ({}, {"solver_options": {"simplex_iteration_limit": 60}}, True),
        ({}, {"solver_options": {"presolve": "off", "threads": 2}}, False),
        ({}, {"mip_time_limit_s": 60}, False),  # reaches on/off units only
        ({"committable": True}, {"mip_time_limit_s": 60}, False),  # had a plan
        ({"committable": True}, {"solver_options": {"time_limit": 60}}, False),
        (
            {"committable": True},
            {"mip_time_limit_s": 60, "solver_name": "gurobi"},
            False,
        ),
        # A window or a period can be without the on/off unit: an ordinary solve.
        (
            {"committable": True},
            {"mip_time_limit_s": 60, "solve_strategy": "myopic"},
            True,
        ),
        (
            {"committable": True},
            {"mip_time_limit_s": 60, "solve_strategy": "rolling"},
            True,
        ),
        (
            {"committable": True},
            {"mip_time_limit_s": 60, "island_constraints": True},
            True,
        ),
    ],
)
def test_which_stored_plans_read_out_of_date(plant, cfg, reached):
    n = _net(sized=False, **plant)
    cfg = SimpleNamespace(**cfg)
    assert stopped_solves.touches(n, cfg) is reached
    assert (stopped_solves.RULE in solve_rules.touching(n, cfg)) is reached


@pytest.mark.parametrize(
    "solver, key",
    [
        ("highs", "time_limit"),
        ("gurobi", "TimeLimit"),
        ("glpk", "tmlim"),
        ("cplex", "timelimit"),
        ("scip", "limits/time"),
        ("cbc", "seconds"),
    ],
)
def test_the_time_limit_of_every_solver_the_settings_offer(solver, key):
    cfg = SimpleNamespace(solver_name=solver, solver_options={key: 60})
    assert stopped_solves.touches(_net(sized=False), cfg)


def test_every_name_the_app_gives_a_time_limit_is_known():
    from services.solver.assumptions import _MIP_KEYS_BY_SOLVER

    for _gap, key in _MIP_KEYS_BY_SOLVER.values():
        assert stopped_solves._LIMIT.search(key), key


@pytest.mark.parametrize("now", [{}, {"time_limit": 600}])
def test_a_limit_removed_or_changed_since_reads_out_of_date(now):
    """The settings are part of the plan's fingerprint, so the rule need not know the old ones."""
    from services import workflow_tools
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.build_context()
    ctx.network = _net(sized=False)
    ctx.solver_state["solver_config"] = SolverConfig(solver_options={"time_limit": 60})
    before = workflow_tools._network_input_fingerprint(ctx)
    assert workflow_tools.matching_input_fingerprint(ctx, before) == before
    ctx.solver_state["solver_config"] = SolverConfig(solver_options=now)
    assert workflow_tools.matching_input_fingerprint(ctx, before) != before


def test_a_stopped_interior_point_run_that_misses_demand_is_no_result():
    """It has a finite cost, and no bound on how far its point is from the load."""
    n = _net()
    stop = {"solver": "ipm", "ipm_iteration_limit": 3, "presolve": "off"}
    stop["run_crossover"] = "off"
    seen = []
    checked = stopped_solves._valid

    def valid(model, result):
        m = model.matrices
        off = m.A @ np.asarray(result.solution.primal)[m.vlabels] - m.b
        missed = np.abs(off[m.sense.astype("U1") == "="]).max()
        seen.append((float(result.solution.objective), missed))
        return checked(model, result)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(stopped_solves, "_valid", valid)
        (status, _condition), _said = _run(n, solver_options=stop)
    assert status == "warning"
    [(cost, missed)] = seen
    assert np.isfinite(cost) and missed > 0.1
