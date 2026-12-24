"""E1-32: a unit with a ramp limit starts and stops at its minimum load, and keeps its ramp limit beside a
plant whose size the solve chooses."""

from __future__ import annotations

import itertools
import queue
import random
import threading

import numpy as np
import pypsa
import pytest
from scipy.optimize import linprog

from services.solver import committable_ramp as R
from services.solver import solve_rules
from services.solver_service import SolverConfig, run_simulation

P = 10.0
BUY = 100.0


def _net(load, *, kind="Generator", pv=False, modules=0, **unit):
    """A 10 MW unit (40 % minimum, 20 % an hour, cost 1) beside bought power at 100."""
    n = pypsa.Network(snapshots=range(len(load)))
    n.add("Bus", ["b", "fuel"])
    n.add("Load", "l", bus="b", p_set=list(load))
    n.add("Generator", "buy", bus="b", p_nom=1000.0, marginal_cost=BUY)
    kw = {
        "p_nom": P,
        "committable": True,
        "p_min_pu": 0.4,
        "marginal_cost": 1.0,
        "ramp_limit_up": 0.2,
        "ramp_limit_down": 0.2,
        "up_time_before": 0,
        **unit,
    }
    if modules:
        kw |= {
            "p_nom": 0.0,
            "p_nom_extendable": True,
            "p_nom_mod": P,
            "p_nom_max": modules * P,
        }
    if kind == "Link":
        n.add("Generator", "gas", bus="fuel", p_nom=1000.0)
        n.add("Link", "u", bus0="fuel", bus1="b", **kw)
    else:
        n.add("Generator", "u", bus="b", **kw)
    if pv:  # a plant the solve may size, of no use here
        n.add(
            "Generator",
            "pv",
            bus="b",
            p_nom_extendable=True,
            p_nom_max=4.0,
            capital_cost=1e3,
            p_max_pu=0.0,
        )
    return n


def _solve(n, **kw):
    status = n.optimize(
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
        **kw,
    )
    assert status[1] == "optimal"
    p = n.generators_t.p if "u" in n.generators.index else n.links_t.p0
    return n.objective, p["u"].round(6).tolist()


SHAPES = {
    "generator": {},
    "link": {"kind": "Link"},
    "beside PV": {"pv": True},
    "gas turbine candidate": {"modules": 1},
}


@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES)
def test_a_unit_starts_at_a_part_load(shape):
    # 5 MW for 6 hours at cost 1; with the start held at 80 % the unit never ran: 3,000.
    assert _solve(_net([5.0] * 6, **shape)) == (pytest.approx(30.0), [5.0] * 6)


@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES)
def test_a_unit_stops_from_a_part_load(shape):
    # Three hours at 5 MW, then nothing: 15. A stop had needed 80 % the hour before.
    n = _net([5.0, 5.0, 5.0, 0.0, 0.0, 0.0], **shape)
    assert _solve(n) == (pytest.approx(15.0), [5.0] * 3 + [0.0] * 3)


def test_the_limits_of_the_start_and_the_stop_still_hold():
    # At most 60 % in the first hour and in the last, and 20 % an hour between.
    n = _net(
        [10.0, 10.0, 10.0, 10.0, 0.0],
        ramp_limit_start_up=0.6,
        ramp_limit_shut_down=0.6,
    )
    cost, p = _solve(n)
    assert p == [6.0, 8.0, 8.0, 6.0, 0.0]
    assert cost == pytest.approx(28.0 + BUY * 12.0)


@pytest.mark.parametrize("pv", [False, True])
def test_a_fixed_unit_keeps_its_ramp_limit_beside_a_plant_the_solve_sizes(pv):
    # 4 MW, then 10: at 2 MW an hour the unit gets there in three hours. It ran 4, 10 beside the PV plant.
    n = _net([4.0, 10.0, 10.0, 10.0], pv=pv, ramp_limit_start_up=0.4)
    assert _solve(n)[1] == [4.0, 6.0, 8.0, 10.0]


def test_two_modules_start_one_after_the_other():
    # 8 MW from one module; the second starts at 4 MW and more while the first ramps by 2.
    cost, p = _solve(_net([8.0, 13.0, 18.0, 18.0], modules=2, ramp_limit_start_up=0.8))
    assert p == [8.0, 13.0, 17.0, 18.0]
    assert cost == pytest.approx(56.0 + BUY)


def test_a_module_already_running_cannot_be_started_again_to_ramp_faster():
    # One module of 10 MW on: only the ramp of 2 MW an hour, however cheap a start is.
    _, p = _solve(_net([4.0, 10.0, 10.0], modules=1, ramp_limit_start_up=0.4))
    assert p == [4.0, 6.0, 8.0]


def test_a_module_running_before_the_study_cannot_be_started_again_in_its_first_hour():
    n = _net(
        [10.0, 10.0],
        modules=1,
        up_time_before=1,
        p_init=4.0,
        ramp_limit_start_up=0.8,
    )
    assert _solve(n)[1] == [6.0, 8.0]


def test_a_fixed_plant_of_modules_ramps_per_module():
    # 2 x 10 MW with one on: 10 % of a module is 1 MW an hour, not 2. The idle one could start in its place;
    # that costs a start.
    n = _net([8.0, 10.0, 10.0], p_nom=2 * P, p_nom_mod=P, ramp_limit_up=0.1)
    n.generators["start_up_cost"] = [0.0, 1000.0]
    assert _solve(n)[1] == [8.0, 9.0, 10.0]


def _apart(load, count, **unit):
    """The cost with each module as a unit of its own."""
    n = _net(load, **unit)
    row = n.generators.loc["u"]
    keep = [c for c in row.index if c.startswith("ramp_limit") or c == "start_up_cost"]
    for k in range(1, count):
        n.add(
            "Generator",
            f"u{k}",
            bus="b",
            p_nom=P,
            committable=True,
            p_min_pu=0.4,
            marginal_cost=1.0,
            up_time_before=0,
            **row[keep],
        )
    return _solve(n)[0]


SLOW = {
    "ramp_limit_up": 0.1,
    "ramp_limit_down": 0.1,
    "ramp_limit_start_up": 0.4,
    "ramp_limit_shut_down": 0.6,
}


def test_a_module_that_stops_or_starts_hides_no_ramp_of_the_others():
    """One of two modules stops in the second hour and takes at least its minimum of 4 MW along; the one that
    stays on rises by 1 MW an hour, not by those 4 on top."""
    load = [10.0, 4.0, 16.0, 18.0, 6.0]
    cost, plan = _solve(_net(load, modules=2, **SLOW))
    assert cost == pytest.approx(1638.0) == pytest.approx(_apart(load, 2, **SLOW))
    assert plan[1:3] == [4.0, 9.0]


@pytest.mark.parametrize("seed", range(12))
def test_a_plant_of_modules_costs_what_its_modules_cost_apart(seed):
    pick = random.Random(seed).choice
    count = pick([2, 3])
    load = [float(pick(range(10 * count + 1))) for _ in range(5)]
    limits = {
        "ramp_limit_up": pick([0.1, 0.2, 0.4]),
        "ramp_limit_down": pick([0.1, 0.2, 0.4]),
        "ramp_limit_start_up": pick([0.4, 0.6]),
        "ramp_limit_shut_down": pick([0.4, 0.6]),
    }
    plant, apart = (
        _solve(_net(load, modules=count, **limits))[0],
        _apart(load, count, **limits),
    )
    if (
        seed == 3
    ):  # its running modules swap load among each other, which the rows on their sum cannot see
        assert plant < apart
    else:
        assert plant == pytest.approx(apart)


def test_a_module_that_stops_gave_no_more_than_its_stop_limit():
    """2 x 10 MW give 14 MW at most in the hour before one stops at 4, not 16 (974 then). Apart they cost 1,568: the
    one that stops could not come down from 8 to 4 in an hour, which the rows on the sum cannot see."""
    load = [18.0, 20.0, 10.0, 20.0, 16.0, 8.0]
    limits = {
        "ramp_limit_up": 0.1,
        "ramp_limit_down": 0.2,
        "ramp_limit_start_up": 1.0,
        "ramp_limit_shut_down": 0.4,
        "start_up_cost": 30.0,
    }
    cost, plan = _solve(_net(load, modules=2, **limits))
    assert plan[1] == 14.0
    assert cost == pytest.approx(1172.0)
    assert _apart(load, 2, **limits) == pytest.approx(1568.0)


def test_a_module_that_starts_gives_no_more_than_its_start_limit():
    """One module at 10 MW; the second starts at 6 at most, so 16 of the 18 MW, whatever the first could ramp."""
    edges = {"ramp_limit_start_up": 0.6, "ramp_limit_shut_down": 0.6}
    n = _net(
        [6.0, 10.0, 18.0],
        modules=2,
        **edges,
        p_min_pu=0.6,
        ramp_limit_up=1.0,
        ramp_limit_down=1.0,
    )
    assert _solve(n)[1] == [6.0, 10.0, 16.0]


def test_a_module_that_starts_hides_no_ramp_down_of_the_other():
    """7 MW, 8, then nothing; a module stops from 4 MW at most. So the first runs at 5, goes down to 4 as the
    second starts at 4, and 2 MW are bought. From 7 MW it could not get to 4 in the hour the second one starts."""
    load = [7.0, 8.0, 0.0]
    limits = {**SLOW, "ramp_limit_start_up": 1.0, "ramp_limit_shut_down": 0.4}
    cost, plan = _solve(_net(load, modules=2, **limits))
    assert cost == pytest.approx(213.0) == pytest.approx(_apart(load, 2, **limits))
    assert plan == [5.0, 8.0, 0.0]


def test_no_more_modules_start_than_are_on():
    """5 MW, then 9: the module rises to 6, or one starts at 8 in its place. A second one on needs 10 MW."""
    n = _net(
        [5.0, 9.0], modules=3, p_min_pu=0.5, ramp_limit_up=0.1, ramp_limit_start_up=0.8
    )
    assert _solve(n)[0] == pytest.approx(5 + 8 + 100)


def _from_hour_two(load, before, status, **unit):
    """The first hour of a window that goes on from ``before`` MW with ``status`` units on."""
    n = _net([before, before, *load], **unit)
    hours = range(2)
    n.generators_t.p = n.loads_t.p_set.rename(columns={"l": "u"}) * 1.0
    n.generators_t.status = n.generators_t.p * 0.0
    n.generators_t.status.loc[hours, "u"] = status
    _solve(n, snapshots=n.snapshots[2:])
    return n.generators_t.p["u"].iloc[2]


def test_a_start_in_the_first_hour_of_a_window_keeps_the_start_limit():
    start = {"ramp_limit_up": 0.6, "ramp_limit_start_up": 0.4}
    assert _from_hour_two([6.0], 0.0, 0.0, **start) == pytest.approx(4.0)


TWO = {"p_nom": 20.0, "p_nom_mod": P, "p_min_pu": 0.2}


def test_a_module_started_in_the_first_hour_of_a_window_is_paid_for():
    """4 to 8 MW needs a module to start in place of the running one: 1,000 for a start, or 200 to buy 2 MW."""
    unit = {**TWO, "min_up_time": 1, "ramp_limit_start_up": 0.8}
    assert _from_hour_two(
        [8.0], 4.0, 1.0, **unit, start_up_cost=1000.0
    ) == pytest.approx(6.0)
    assert _from_hour_two([8.0], 4.0, 1.0, **unit) == pytest.approx(8.0)


def test_a_module_below_its_minimum_before_a_window_may_stop():
    """1 MW of a relaxed plan is a module on; it stops though it never held its minimum of 2 MW."""
    assert _from_hour_two([0.0], 1.0, 0.1, **TWO) == pytest.approx(0.0)


def test_a_part_of_a_module_before_a_window_counts_as_a_module_that_runs():
    """12 MW of a relaxed plan is two modules on, so each rises by 2; not one on and one free to start."""
    assert _from_hour_two([20.0], 12.0, 1.2, **TWO) == pytest.approx(16.0)


def _cheapest(load, up, down, start, stop):
    """The cheapest plan by trying every on/off pattern, each one a small LP written by hand."""
    hours = range(len(load))
    best = None
    for on in itertools.product((0, 1), repeat=len(load)):
        bounds = [(0.4 * P * s, min(P * s, d)) for s, d in zip(on, load)]
        if any(low > high for low, high in bounds):
            continue
        rows, rhs = [], []
        for t in hours:
            was = on[t - 1] if t else 0
            row = np.zeros(len(load))
            row[t] = 1.0
            if t:
                row[t - 1] = -1.0
                rows.append(-row)
                rhs.append((down if on[t] else stop) * P)
            rows.append(row)
            rhs.append((up if was else start) * P)
        got = linprog([1.0 - BUY] * len(load), A_ub=rows, b_ub=rhs, bounds=bounds)
        if got.status == 0:
            cost = got.fun + BUY * sum(load)
            best = cost if best is None else min(best, cost)
    return best


@pytest.mark.parametrize("seed", range(6))
def test_the_solve_finds_the_cheapest_of_all_on_off_patterns(seed):
    rnd = random.Random(seed)
    load = [float(rnd.choice([0, 3, 5, 6, 8, 10, 12])) for _ in range(5)]
    up, down = (rnd.choice([0.1, 0.2, 0.5, 1.0]) for _ in range(2))
    start, stop = (rnd.choice([0.4, 0.6, 1.0]) for _ in range(2))
    limits = {
        "ramp_limit_up": up,
        "ramp_limit_down": down,
        "ramp_limit_start_up": start,
        "ramp_limit_shut_down": stop,
    }
    want = pytest.approx(_cheapest(load, up, down, start, stop), abs=1e-4)
    for name, shape in SHAPES.items():
        assert _solve(_net(load, **shape, **limits))[0] == want, name


ONE = {"ramp_limit_start_up": 0.2, "ramp_limit_shut_down": 0.2}


@pytest.mark.parametrize(
    "unit, reached",
    [
        ({}, True),  # no limit typed for the start: 100 %, not 20 %
        (ONE, False),  # one limit for all: PyPSA's rows were right
        ({**ONE, "pv": True}, True),
        ({**ONE, "modules": 1}, False),
        ({**ONE, "modules": 2}, True),
        ({**ONE, "p_nom": 20.0, "p_nom_mod": 10.0}, True),
        ({"committable": False}, False),
        ({"p_nom_extendable": True, "p_nom": 0.0}, False),  # PyPSA's big-M rows
        ({"kind": "Link"}, True),
        ({"ramp_limit_up": float("nan"), "ramp_limit_down": float("nan")}, False),
    ],
)
def test_which_stored_plans_read_out_of_date(unit, reached):
    n = _net([5.0] * 3, **unit)
    rule = R.RULE
    assert (rule in solve_rules.outdated(n, None)) is reached
    solve_rules.record(n, None)
    assert rule not in solve_rules.outdated(n, None)


def _process(**unit):
    """A process link, so that the app plans it relaxed."""
    n = _net([5.0] * 3, kind="Link", **unit)
    n.links["eh_process"] = True
    return n


NO_LIMIT = {"ramp_limit_up": float("nan"), "ramp_limit_down": float("nan")}
SIZED = {"p_nom_extendable": True, "p_nom": 0.0, "p_nom_max": P}


@pytest.mark.parametrize(
    "unit, reached",
    [
        (ONE, True),  # the start term of PyPSA's row
        (NO_LIMIT, False),
        ({**NO_LIMIT, "p_max_pu": [1.0, 0.5, 1.0]}, True),
        ({**NO_LIMIT, **SIZED}, True),
        (
            {**NO_LIMIT, **SIZED, "start_up_cost": 1.0},
            False,
        ),  # PyPSA writes no such row
    ],
)
def test_which_relaxed_plans_read_out_of_date(unit, reached):
    from services.solver.solve_rules import RULES
    from services.solver_service import SolverConfig

    n = _process(**unit)
    assert R.touches(n, SolverConfig(process_uc="linearised")) is reached
    assert R.touches(n, SolverConfig(process_uc="binary")) is False
    # The default plans with real starts, and every plan from before that reads out of date by its own rule.
    assert RULES["real_starts"][1](n, SolverConfig()) is True


@pytest.mark.parametrize("extendable, reached", [(False, True), (True, False)])
def test_an_island_plan_with_availability_by_hour_reads_out_of_date(
    extendable, reached
):
    from services.solver_service import SolverConfig

    unit = {**NO_LIMIT, "p_max_pu": [1.0, 0.5, 1.0]}
    n = _net([5.0] * 3, **unit, committable=False, p_nom_extendable=extendable)
    assert R.touches(n, SolverConfig()) is False
    assert R.touches(n, SolverConfig(island_constraints=True)) is reached


@pytest.mark.parametrize("extendable, reached", [(False, True), (True, False)])
def test_an_island_plan_with_a_generator_on_a_ramp_limit_reads_out_of_date(
    extendable, reached
):
    """The island commits its generators of a fixed size for the solve only."""
    from services.solver_service import SolverConfig

    n = _net([5.0] * 3, **ONE, committable=False, p_nom_extendable=extendable)
    assert R.touches(n, SolverConfig()) is False
    assert R.touches(n, SolverConfig(island_constraints=True)) is reached


def test_a_limit_that_varies_by_hour_reaches_the_plan():
    n = _net([5.0] * 3, **ONE)
    n.generators_t.ramp_limit_up["u"] = [0.2, 0.2, 0.3]
    assert R.touches(n)


@pytest.mark.parametrize("horizon", [1, 2, 3])
def test_solved_in_windows_the_unit_keeps_its_limits_between_them(horizon):
    """A window's first hour goes on from the hour before: no second start, no missing limit."""
    n = _net([4.0, 10.0, 10.0, 10.0, 8.0, 8.0], ramp_limit_start_up=0.4)
    n.optimize.optimize_with_rolling_horizon(
        horizon=horizon,
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
    )
    assert n.generators_t.p["u"].round(6).tolist() == [4.0, 6.0, 8.0, 10.0, 8.0, 8.0]


@pytest.mark.parametrize(
    "before, load, want",
    [
        (
            3.0,
            8.0,
            8.0,
        ),  # a part of the unit, below its minimum of 4: off, so it may start
        (3.0, 0.0, 0.0),
        (4.0, 8.0, 6.0),  # running: up by its ramp
        (4.0, 0.0, 0.0),
    ],
)
def test_a_window_after_a_relaxed_plan_starts_as_the_start_and_stop_check_says(
    before, load, want
):
    n = _net([before, before, load, load])
    n.generators_t.p = n.loads_t.p_set.rename(columns={"l": "u"}) * 1.0
    n.generators_t.status = 0.2 * n.generators_t.p
    _solve(n, snapshots=n.snapshots[2:])
    assert n.generators_t.p["u"].iloc[2] == pytest.approx(want)


def test_the_start_and_stop_check_solves_with_the_rows():
    from services.solver import process_uc
    from services.solver_service import SolverConfig

    n = _net([5.0] * 6, kind="Link")
    status, _, cost = process_uc._solve_window(
        n, n.snapshots, False, SolverConfig(), {"output_flag": False}, {}
    )
    assert status == "ok" and cost == pytest.approx(30.0)


RELAXED = {"linearized_unit_commitment": True}
EDGE = {"ramp_limit_start_up": 0.4, "ramp_limit_shut_down": 0.4}


@pytest.mark.parametrize("kind", ["Generator", "Link"])
@pytest.mark.parametrize("cost, relaxed", [(0.0, 25.0), (1.0, 25.5)])
def test_a_relaxed_plan_starts_the_unit_too(kind, cost, relaxed):
    """Load 0, then 5 MW for 5 hours: 25 in energy, and a start of half the unit. PyPSA's row wanted
    2 x (10 - 2) - 4 = 12 MW at the start, more than the unit has: 2,500, all of it bought."""
    n = _net([0.0] + [5.0] * 5, kind=kind, start_up_cost=cost)
    assert _solve(n, **RELAXED)[0] == pytest.approx(relaxed)


def test_a_relaxed_plan_reads_the_availability_of_its_own_hour():
    """10 MW, then 5 because no more is available. Both hours can be served without a stop: 15."""
    n = _net(
        [10.0, 5.0],
        p_max_pu=[1.0, 0.5],
        up_time_before=1,
        p_init=10.0,
        ramp_limit_down=0.5,
        start_up_cost=50.0,
        shut_down_cost=50.0,
    )
    assert _solve(n, **RELAXED)[0] == pytest.approx(15.0)


def test_a_relaxed_plan_stops_from_the_minimum_of_the_hour_it_leaves():
    """The unit must run in the first hour, at its minimum of 2 MW, and stops as the minimum rises to 6."""
    n = _net(
        [2.0, 0.0], p_min_pu=[0.2, 0.6], up_time_before=1, min_up_time=2, p_init=4.0
    )
    assert _solve(n, **RELAXED)[0] == pytest.approx(2.0)


@pytest.mark.parametrize("seed", range(20))
def test_a_relaxed_plan_is_never_dearer_than_the_on_off_plan(seed):
    pick = random.Random(seed).choice
    cost = pick([0.0, 20.0])
    unit = {
        "kind": pick(["Generator", "Link"]),
        "start_up_cost": cost,
        "shut_down_cost": cost,
        "min_up_time": pick([0, 2]),
        "ramp_limit_up": pick([0.2, 0.4]),
        "ramp_limit_down": pick([0.2, 0.4]),
        "ramp_limit_start_up": pick([0.4, 0.6, float("nan")]),
        "ramp_limit_shut_down": pick([0.4, 0.6, float("nan")]),
    }
    if seed % 2:
        unit["p_max_pu"] = [pick([0.6, 0.8, 1.0]) for _ in range(6)]
    if seed % 3 == 0:
        unit["p_min_pu"] = [pick([0.2, 0.3, 0.4]) for _ in range(6)]
    load = [pick([0.0, 3.0, 4.0, 5.0, 8.0, 10.0]) for _ in range(6)]
    on_off, relaxed = (_solve(_net(load, **unit), **kw)[0] for kw in ({}, RELAXED))
    assert relaxed <= on_off + 1e-6


def test_a_part_that_stops_in_a_relaxed_plan_hides_no_ramp_of_the_rest():
    """5, 4, 8 MW from standstill, a start or stop at 4 MW and 2 MW an hour. In the second hour a third stops
    from 4/3 MW while the rest goes from 8/3 up to 4. In the third the rest goes up by 4/3 and the third starts at
    4/3: 20/3 MW. So 1 + 4/3 MW are bought: 44/3 + 700/3 = 248 (on or off as a whole: 4, 4, 6 MW, 314)."""
    unit = {"ramp_limit_up": 0.2, "ramp_limit_down": 0.2, **EDGE}
    n = _net([5.0, 4.0, 8.0], **unit)
    assert _solve(n, **RELAXED)[0] == pytest.approx(248.0)


def test_a_part_that_stops_in_a_relaxed_plan_gave_no_more_than_its_stop_limit():
    """1 MW keeps at most a quarter of the unit on (minimum 4). So the hour before gives 10 from that quarter and
    4 from the rest: 2.5 + 3 = 5.5 MW, whatever the unit could ramp down."""
    limits = {"ramp_limit_up": 1.0, "ramp_limit_down": 1.0, "ramp_limit_shut_down": 0.4}
    cost, plan = _solve(_net([10.0, 1.0], **limits), **RELAXED)
    assert plan == [5.5, 1.0]
    assert cost == pytest.approx(6.5 + 4.5 * BUY)


def test_a_relaxed_plan_runs_a_unit_the_solve_sizes():
    """E1-34: PyPSA's rows read its size as 0, so it never ran: 1,500 for bought power."""
    n = _net([5.0] * 3, **NO_LIMIT, **SIZED, capital_cost=1.0)
    assert _solve(n, **RELAXED)[0] == pytest.approx(5.0 + 15.0)


def test_a_unit_without_a_ramp_limit_reads_the_availability_of_its_own_hour():
    """GK A on #3259: 10 MW, then 5 because no more is available. On/off 75, relaxed 125."""
    unit = {
        **NO_LIMIT,
        "p_max_pu": [1.0, 1.0, 0.5, 0.5, 0.5],
        "start_up_cost": 50.0,
        "shut_down_cost": 50.0,
    }
    load = [0.0, 10.0, 5.0, 5.0, 5.0]
    assert _solve(_net(load, **unit))[0] == pytest.approx(75.0)
    assert _solve(_net(load, **unit), **RELAXED)[0] <= 75.0 + 1e-6


@pytest.mark.parametrize("path", ["island study", "survival check", "project solve"])
def test_every_island_solve_has_the_rows(path, monkeypatch):
    """The generator is on or off for the solve only; 0, then 5 MW for five hours costs 25 with the rows."""
    import queue

    from services.adequacy import island_survival
    from services import solver_service
    from services.solver import island

    n = _net([0.0] + [5.0] * 5)
    if (
        path == "project solve"
    ):  # its rows are chained before the generator is committed
        n.generators["committable"] = False
        monkeypatch.setattr(
            solver_service, "_wrap_with_island", lambda n, fn, cfg, **kw: fn
        )
        cfg = solver_service.SolverConfig(island_constraints=True)
        rows = solver_service.build_lp_chain(n, cfg, queue.SimpleQueue())
        n.generators.loc["u", "committable"] = True
        n.optimize(solver_name="highs", extra_functionality=rows, **RELAXED)
    else:
        solve = (
            island._default_solve if path == "island study" else island_survival._solve
        )
        solve(n, None, **RELAXED)
    assert n.objective == pytest.approx(25.0)


def test_a_gas_turbine_candidate_reads_out_of_date_only_where_the_ramp_is_slow():
    # 30 % a minute is the whole module within an hour; a start of 5 minutes leaves 55. At one an hour,
    # nothing changed. A turbine of 1 % a minute had to stop from 40 % load or more.
    n = _net([5.0] * 3, modules=1)
    for rate, reached in ((0.30, False), (0.01, True)):
        n.generators.loc["u", [R.RATE, R.START_H]] = [rate, 5 / 60]
        assert R.touches(n) is reached
    # A start of half an hour leaves 50 %, less than the 60 % an hour: the stop, without a limit, still counts.
    n.generators.loc["u", [R.RATE, R.START_H]] = [0.01, 0.5]
    assert R.touches(n)


@pytest.mark.parametrize("kind", ["Generator", "Link"])
@pytest.mark.parametrize("beside", [True, False])
@pytest.mark.parametrize("strategy", ["full", "myopic"])
def test_a_unit_built_in_a_later_stage_ramps_in_its_own_stages(strategy, beside, kind):
    """Solved stage by stage, the first stage has no ramp rows for it, and needs none."""
    n = _net([4.0, 6.0, 8.0], kind=kind)
    n.set_investment_periods([2030, 2040])
    c = n.c[kind]
    if beside:
        old = {
            k: c.static.at["u", k]
            for k in c.static
            if k not in ("control", "sub_network", "p_nom_opt")
        }
        n.add(kind, "old", **{**old, "build_year": 2030, "lifetime": 5.0})
    c.static.loc["u", ["build_year", "lifetime"]] = [2040, 20.0]
    log = queue.SimpleQueue()
    status = run_simulation(
        SolverConfig(multi_investment_periods=True, solve_strategy=strategy),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **_: None,
    )
    assert tuple(status) == ("ok", "optimal")
    p = n.generators_t.p["u"] if kind == "Generator" else n.links_t.p0["u"]
    assert p.loc[2030].tolist() == [0.0] * 3
    assert p.loc[2040].round(6).tolist() == [4.0, 6.0, 8.0]
    if beside:
        p = n.generators_t.p["old"] if kind == "Generator" else n.links_t.p0["old"]
        assert p.loc[2030].round(6).tolist() == [4.0, 6.0, 8.0]
