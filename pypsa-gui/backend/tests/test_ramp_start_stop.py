"""E1-32: a unit with a ramp limit starts and stops at its minimum load, and keeps its ramp limit beside a
plant whose size the solve chooses."""

from __future__ import annotations

import itertools
import random

import numpy as np
import pypsa
import pytest
from scipy.optimize import linprog

from services.solver import committable_ramp as R
from services.solver import solve_rules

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


def test_a_fixed_plant_of_modules_ramps_per_module():
    # 2 x 10 MW with one on: 10 % of a module is 1 MW an hour, not 2. The idle one could start in its place;
    # that costs a start.
    n = _net([8.0, 10.0, 10.0], p_nom=2 * P, p_nom_mod=P, ramp_limit_up=0.1)
    n.generators["start_up_cost"] = [0.0, 1000.0]
    assert _solve(n)[1] == [8.0, 9.0, 10.0]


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
        (
            {**ONE, "p_max_pu": [1.0, 0.5, 1.0]},
            True,
        ),  # a relaxed plan read the wrong hour's availability
        ({**ONE, "modules": 1}, False),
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


def test_a_gas_turbine_candidate_reads_out_of_date_only_where_the_ramp_is_slow():
    # 30 % a minute is the whole module within an hour; a start of 5 minutes leaves 55. At one an hour,
    # nothing changed. A turbine of 1 % a minute had to stop from 40 % load or more.
    n = _net([5.0] * 3, modules=1)
    for rate, reached in ((0.30, False), (0.01, True)):
        n.generators.loc["u", [R.RATE, R.START_H]] = [rate, 5 / 60]
        assert R.touches(n) is reached
