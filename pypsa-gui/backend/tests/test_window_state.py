"""The state of the on/off units at the start of a window (`services.solver.window_state`, E1-36)."""

from __future__ import annotations

import random
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from services.solver import committable_ramp as R
from services.solver import module_stages, window_state
from tests.test_module_units import _net

OPTIONS = {
    "solver_name": "highs",
    "solver_options": {"output_flag": False, "presolve": "off", "mip_rel_gap": 0.0},
}
KINDS = pytest.mark.parametrize("kind", ["Generator", "Link"])


def _windows(n, horizon, overlap=0):
    """Solved in windows, or as a whole without a ``horizon``: the units on by hour."""
    how = {**OPTIONS, "extra_functionality": R.wrap_lp(n, None)}
    if horizon:
        n.optimize.optimize_with_rolling_horizon(
            horizon=horizon, overlap=overlap, **how
        )
    else:
        assert n.optimize(**how)[1] == "optimal"
    return _of(n).status.sum(axis=1).round().astype(int).tolist()


def _of(n):
    return n.links_t if len(n.links) else n.generators_t


def _booked(n, unit):
    """What the plan costs, with the starts and stops that the solve booked."""
    d = _of(n)
    made = d["p0"] if len(n.links) else d.p.filter(like="u").drop(columns="buy")
    cost = 100.0 * n.generators_t.p["buy"].sum() + made.to_numpy().sum()
    for moved in ("start_up", "shut_down"):
        cost += unit.get(f"{moved}_cost", 0.0) * d[moved].to_numpy().sum()
    return cost


@KINDS
@pytest.mark.parametrize("plant", [None, "fixed"])
@pytest.mark.parametrize("least", [0, 1, 3])
def test_a_unit_that_keeps_running_pays_its_start_once(kind, plant, least):
    """8 MW for 6 hours at 1 and one start of 500: 548. In three windows it was 1,548 without a minimum up time."""
    unit = {"start_up_cost": 500.0, "min_up_time": least}
    for horizon, overlap in ((None, 0), (2, 0), (3, 1)):
        n = _net([8.0] * 6, unit, kind=kind, modules=1, plant=plant)
        assert _windows(n, horizon, overlap) == [1] * 6
        assert _booked(n, unit) == pytest.approx(548.0)


@KINDS
def test_a_stop_in_the_first_hour_of_a_window_is_paid(kind):
    unit = {"shut_down_cost": 40.0}
    for horizon in (None, 2):
        n = _net([8.0, 8.0, 0.0, 0.0], unit, kind=kind, modules=1)
        assert _windows(n, horizon) == [1, 1, 0, 0]
        assert _booked(n, unit) == pytest.approx(56.0)


@KINDS
@pytest.mark.parametrize("plant", [None, "fixed"])
def test_a_unit_that_stops_in_a_window_s_first_hour_stays_off(kind, plant):
    """No load in hour 4, the first of the second window, and a minimum down time of 3: back in hour 7. It came back
    in hour 5."""
    load = [8.0, 8.0, 8.0, 0.0, 8.0, 8.0, 8.0, 8.0, 8.0]
    for horizon in (None, 3):
        n = _net(load, {"min_down_time": 3}, kind=kind, modules=1, plant=plant)
        on = _windows(n, horizon)
        assert _booked(n, {}) == pytest.approx(1648.0)  # two hours of 8 MW bought
        # One solve of all hours may as well stop earlier: any three hours off with hour 4 among them cost the same.
        assert on[3] == 0 and sum(on) == 6
        assert horizon is None or on == [1, 1, 1, 0, 0, 0, 1, 1, 1]


def test_a_minimum_time_longer_than_a_window_reaches_over_several():
    """It stops in hour 3 and must stay off for 5, over two borders; started in hour 1 it must run for 5 at 200."""
    n = _net([8.0, 8.0, 0.0] + [8.0] * 6, {"min_down_time": 5}, modules=1)
    assert _windows(n, 2) == [1, 1, 0, 0, 0, 0, 0, 1, 1]
    unit = {"min_up_time": 5, "marginal_cost": 200.0}
    n = _net([8.0] * 8, unit, modules=1)
    n.generators.loc["buy", "p_max_pu"] = 1.0
    n.generators_t.p_max_pu["buy"] = [0.0] + [1.0] * 7
    assert _windows(n, 2) == [1] * 5 + [0] * 3


def test_the_hours_before_the_study_count_in_a_later_window():
    """It ran for an hour before the study and must run for 4: off from hour 4. The second window took the 2 hours of
    the study alone and kept it on for one more."""
    unit = {"min_up_time": 4, "up_time_before": 1, "marginal_cost": 200.0}
    n = _net([8.0] * 6, unit, modules=1)
    assert _windows(n, 2) == [1, 1, 1, 0, 0, 0]


def test_a_status_just_below_1_is_on():
    n = _net([8.0] * 4, {"start_up_cost": 500.0, "min_up_time": 3}, modules=1)
    how = {**OPTIONS, "extra_functionality": R.wrap_lp(n, None)}
    n.optimize(n.snapshots[:2], **how)
    n.generators_t.status.iloc[:2] = 0.9999999
    n.optimize(n.snapshots[2:], **how)
    assert n.generators_t.start_up["u0"].tolist()[2:] == [0.0, 0.0]


def test_a_unit_that_the_plan_needs_no_more_stops_in_a_later_window():
    """Nine hours in windows of three, a case of the gatekeeper: in hour 7 the always-on lines carry all of the load,
    and the on/off line stands still. It pays each start once and keeps its two hours."""
    import pypsa

    load = [38.31284939745215, 40.89438003898863, 76.99580184159962]
    load += [26.434115949456782, 62.00703681759578, 70.99923687682562]
    load += [33.15307513566224, 23.860263913314775, 39.24785575342267]
    n = pypsa.Network()
    n.set_snapshots(range(9))
    n.add("Bus", ["f", "b"], carrier="AC")
    n.add("Generator", "src", bus="f", p_nom=1000.0)
    n.add("Generator", "shed", bus="b", p_nom=1000.0, marginal_cost=500.0)
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Link", ["on0", "on1", "on2", "uc"], bus0="f", bus1="b")
    g = n.links
    g["p_nom"] = [36.86796988341284, 32.683540198103834, 31.748744992400784] + [
        43.26691827418068
    ]
    g["marginal_cost"] = [13.253424481793486, 39.8251419600764, 15.298891334605393] + [
        22.49806303384559
    ]
    g["ramp_limit_up"] = [0.27305231632191485, 0.4869743809974707] + [
        0.23838426622869324,
        np.nan,
    ]
    g.loc["on2", "ramp_limit_down"] = 0.4564837638002317
    g.loc["uc", ["committable", "p_min_pu", "start_up_cost", "min_up_time"]] = [
        True,
        0.3,
        831.7952068561417,
        2,
    ]
    g["committable"] = g["committable"].astype(bool)
    options = {"output_flag": False, "presolve": "off", "mip_rel_gap": 1e-9}
    n.optimize.optimize_with_rolling_horizon(
        horizon=3,
        solver_name="highs",
        solver_options=options,
        extra_functionality=R.wrap_lp(n, None),
    )
    on = n.links_t.status["uc"].round().astype(int).tolist()
    assert on[7] == 0
    starts = [int(a > b) for a, b in zip(on, [n.links.up_time_before["uc"] > 0, *on])]
    assert n.links_t.start_up["uc"].round().astype(int).tolist() == starts
    assert n.links_t.p0.sum(axis=1).add(n.generators_t.p["shed"]).tolist() == (
        pytest.approx(load)
    )


@KINDS
@pytest.mark.parametrize("state", [0.9999999999999992, 1.0000000000000002])
@pytest.mark.parametrize(
    "unit, load",
    [
        # Dearer than buying: it runs no longer than it must.
        ({"min_up_time": 4, "marginal_cost": 200.0, "up_time_before": 1}, [8.0] * 6),
        ({"min_down_time": 3}, [8.0, 8.0, 8.0, 0.0, 8.0, 8.0, 8.0, 8.0, 8.0]),
    ],
)
def test_the_minimum_times_hold_with_a_status_beside_1(
    kind, unit, load, state, monkeypatch
):
    """The solver returns such values for a unit that is on (E1-61)."""
    from pypsa.optimization.optimize import OptimizationAccessor as Solve

    clean = _windows(_net(load, unit, kind=kind, modules=1), None)
    n, plain, seen = _net(load, unit, kind=kind, modules=1), Solve.assign_solution, []

    def assign(self, *args, **kwargs):
        plain(self, *args, **kwargs)
        status = _of(n).status
        status[status > 0.5] = state
        seen.append(status["u0"].max())

    monkeypatch.setattr(Solve, "assign_solution", assign)
    assert _windows(n, 2) == clean
    assert len(seen) > 1 and seen[0] == state


@KINDS
@pytest.mark.parametrize("ramp", [{}, {"ramp_limit_up": 0.5, "ramp_limit_down": 0.5}])
def test_a_relaxed_unit_goes_on_from_its_part(kind, ramp):
    """At 0.4 at the end of a window it pays 0.6 of a start to run fully, as in the solve in one piece."""
    unit = {"start_up_cost": 5.0, "min_up_time": 2, **ramp}
    booked = {}
    for horizon in (None, 2):
        n = _net([4.0, 4.0, 10.0, 10.0], unit, kind=kind, modules=1)
        how = {**OPTIONS, "linearized_unit_commitment": True}
        how["extra_functionality"] = R.wrap_lp(n, None)
        if horizon:
            n.optimize.optimize_with_rolling_horizon(horizon=horizon, **how)
        else:
            assert n.optimize(**how)[1] == "optimal"
        d = _of(n)
        booked[horizon] = d.status["u0"].tolist(), d.start_up["u0"].tolist()
    np.testing.assert_allclose(booked[2], booked[None], atol=1e-6)
    np.testing.assert_allclose(booked[2][0], [0.4, 0.4, 1.0, 1.0], atol=1e-6)
    np.testing.assert_allclose(booked[2][1], [0.4, 0.0, 0.6, 0.0], atol=1e-6)


def _relaxed(n, hours, given=None):
    """Solve these hours of a relaxed plan, with the units' state and output ``given`` in the first of them."""
    comp, wrap = "Link" if len(n.links) else "Generator", R.wrap_lp(n, None)

    def extra(n, sns):
        wrap(n, sns)
        for part, values in (given or {}).items():
            variable = n.model[f"{comp}-{part}"]
            at = {"snapshot": values.index, "name": values.columns}
            fixed = values.rename_axis(index="snapshot", columns="name")
            n.model.add_constraints(variable.sel(at) == fixed, name=f"given-{part}")

    how = {**OPTIONS, "linearized_unit_commitment": True}
    return n.optimize(hours, extra_functionality=extra, **how)[1]


def _paid(n, hours, unit):
    d = _of(n)
    names = ["u0", "u1"]
    made = d["p0"] if len(n.links) else d.p
    cost = made.loc[hours, names].to_numpy().sum()
    cost += 100.0 * n.generators_t.p.reindex(columns=["buy"]).loc[hours].sum().sum()
    for moved in ("start_up", "shut_down"):
        cost += unit[f"{moved}_cost"] * d[moved].loc[hours].to_numpy().sum()
    return cost


_LIMITS = {"ramp_limit_start_up": 0.6, "ramp_limit_shut_down": 0.6}


@KINDS
@pytest.mark.parametrize(
    "unit, load",
    [
        # Started one hour before the border, at a part: it stays on for the rest of its 4 hours.
        ({"min_up_time": 4, "marginal_cost": 200.0}, [0, 0, 0, 5, 0, 5, 0, 0]),
        # Stopped a part one hour before the border.
        ({"min_down_time": 3}, [10, 10, 10, 4, 10, 10, 10, 10]),
        # PyPSA's rows for a part that starts or stops have no first hour in a window.
        ({**_LIMITS}, [5, 5, 10, 10, 2, 8, 0, 10]),
        ({**_LIMITS, "ramp_limit_up": 0.6, "ramp_limit_down": 0.6}, [10, 9, 8, 7] * 2),
        # Only a part of the size is there at the border.
        ({**_LIMITS, "power": 0.7}, [5, 5, 14, 14, 2, 8, 0, 10]),
        (
            {**_LIMITS, "power": [1, 1, 1, 0.8, 0.7, 1, 1, 1]},
            [5, 5, 16, 16, 2, 8, 0, 9],
        ),
    ]
    + [(seed, None) for seed in range(12)],
)
def test_a_relaxed_window_costs_what_one_solve_does(kind, unit, load):
    """Against the same hours in one solve, with the state and the output of the first window given."""
    if load is None:
        r = random.Random(unit)
        load = [round(r.uniform(0, 22), 1) for _ in range(8)]
        cost = r.choice([0.0, 5.0, 60.0])
        unit = {
            "p_min_pu": r.choice([0.0, 0.3, 0.6]),
            "start_up_cost": cost,
            "shut_down_cost": r.choice([cost, 30.0]),
            "min_up_time": r.choice([0, 2, 4]),
            "min_down_time": r.choice([0, 1, 3]),
            "ramp_limit_up": r.choice([0.3, 0.6, 1.0]),
            "ramp_limit_down": r.choice([0.3, 0.6, 1.0]),
            **r.choice([{}, _LIMITS]),
        }
    unit = {"start_up_cost": 5.0, "shut_down_cost": 5.0, "p_min_pu": 0.3, **unit}
    power = unit.pop("power", None)
    cut, whole = (_net(load, unit, kind=kind, modules=2, power=power) for _ in range(2))
    first, later = cut.snapshots[:4], cut.snapshots[4:]
    assert _relaxed(cut, first) == "optimal"
    d = _of(cut)
    state = d.status.loc[first, ["u0", "u1"]].astype(float)
    made = (d["p0"] if kind == "Link" else d.p).loc[first, state.columns]
    ended = _relaxed(cut, later)
    assert ended == _relaxed(whole, whole.snapshots, {"status": state, "p": made})
    if ended == "optimal":
        paid = [_paid(n, later, unit) for n in (cut, whole)]
        assert paid[0] == pytest.approx(paid[1], abs=1e-3)


@pytest.mark.parametrize("p, on", [(3.0, 0.0), (5.0, 1.0)])
def test_the_check_of_a_relaxed_plan_starts_both_solves_alike(p, on):
    """A whole unit cannot be at 0.5: below its minimum load of 4 MW it is off, else on."""
    n = _net([5.0] * 4, {}, kind="Link", modules=1)
    n.links_t.p0["u0"], n.links_t.status["u0"] = p, 0.5
    n._linearized_uc = True
    window_state.whole_before(n, n.c.links, "p0", n.links.index, 2)
    assert n.links_t.status["u0"].tolist() == [on, on, 0.5, 0.5]
    # The hour before starts the ramp: there it keeps its own output. The network's kind of solve is untouched.
    assert n.links_t.p0["u0"].tolist() == [10.0 * on, p * on, p, p]
    assert n._linearized_uc


def test_a_relaxed_state_beside_a_whole_number_is_that_number():
    n = _net([5.0] * 4, {}, kind="Link", modules=1)
    n.links_t.p0["u0"], n._linearized_uc = 5.0, True
    n.links_t.status["u0"] = [0.9999999999, 1e-10, 0.5, 1.0]
    on = window_state.on_and_output(n, n.c.links, "p0", n.links.index, slice(0, 4))[0]
    assert on["u0"].tolist() == [1.0, 0.0, 0.5, 1.0]


@pytest.mark.parametrize(
    "least, status, on",
    [(0.0, [1.0, 0.9999999999, 0.0], [1.0, 1.0, 0.0]), (0.4, [1.0] * 3, [0.0] * 3)],
)
def test_a_unit_at_no_output_is_on_only_without_a_minimum_load(least, status, on):
    """Its status says so there, also one just below 1."""
    n = _net([5.0] * 3, {}, kind="Link", modules=1)
    n.links.loc["u0", "p_min_pu"] = least
    n.links_t.p0["u0"], n.links_t.status["u0"] = 0.0, status
    found = window_state.on_and_output(n, n.c.links, "p0", n.links.index, slice(0, 3))
    assert found[0]["u0"].tolist() == on


def test_a_module_may_start_after_exactly_its_minimum_down_time():
    off = np.zeros(2, dtype=bool)
    assert window_state.Carried.of(off, None, np.array([2, 3]), 3).held == 1


@pytest.mark.parametrize("ran, stood", [(0, 1), (1, 0)])
def test_the_last_move_before_the_study_is_a_stop_or_a_start(ran, stood):
    """Hour 0 is the second hour since then."""
    n = _net([5.0] * 2, {}, kind="Link", modules=1)
    n.links.loc["u0", ["up_time_before", "down_time_before"]] = ran, stood
    n.links_t.p0["u0"] = n.links_t.status["u0"] = float(ran)
    n.links.loc["u0", "p_min_pu"] = 0.0
    moves = window_state._moves(n, n.c.links, "p0", n.links.index, 0, 3)
    assert [m["u0"].tolist() for m in moves] == [[0, ran, 0], [0, stood, 0]]


@pytest.mark.parametrize("status", [True, False])  # a plain plan has none
@pytest.mark.parametrize("seed", range(12))
def test_whole_units_can_go_on_from_any_state_of_a_relaxed_plan(seed, status):
    """The output of a relaxed plan crosses the minimum load at any hour, also within the minimum times."""
    pick = random.Random(seed)
    unit = {"min_up_time": pick.randint(0, 5), "min_down_time": pick.randint(0, 5)}
    n = _net([5.0] * 16, unit, kind="Link", modules=1)
    n.add("Generator", "beside", bus="b", p_nom=1e3, marginal_cost=50.0)
    n.add("Generator", "dump", bus="b", p_nom=1e3, marginal_cost=-50.0)
    n.generators.loc["dump", ["p_min_pu", "p_max_pu"]] = [-1.0, 0.0]
    part = [pick.random() for _ in range(8)] + [0.0] * 8
    n.links_t.p0["u0"] = np.multiply(part, 10.0)
    if status:
        n.links_t.status["u0"] = part
    window_state.whole_before(n, n.c.links, "p0", n.links.index, 8)
    on = n.links_t.status["u0"][:8]
    assert on.iloc[-1] == (part[7] >= 0.4)
    assert (on.diff().iloc[1:] != 0).sum() <= 1
    later = n.snapshots[8:]
    for relaxed in (True, False):
        rows = R.wrap_lp(n, None)
        given = {"linearized_unit_commitment": True} if relaxed else {}
        ended = n.optimize(later, extra_functionality=rows, **given, **OPTIONS)
        assert ended[1] == "optimal"


def test_the_check_of_a_later_period_s_first_week_has_the_network_s_own_start():
    """As in the first period: neither its stores nor its units go on from the years before."""
    from services.solver import process_uc

    n = _net([5.0] * 4, {}, kind="Link", modules=1, periods=True)
    n.links["eh_process"] = True
    n.links_t.p0["u0"], n.links_t.status["u0"] = 5.0, 1.0
    for period in n.investment_periods:
        m = process_uc.window_copy(n, period, 0)
        assert m.snapshots[0] == n.snapshots[n.snapshots.get_loc(period)][0]
        later = process_uc.window_copy(n, period, 1)
        assert later.snapshots.equals(n.snapshots)


@pytest.mark.parametrize("ramp", [None, 0.3])
@pytest.mark.parametrize(
    "load, whole, cut",
    [
        ([20, 20, 20, 20, 8, 20, 20, 20], [2, 2, 2, 2, 1, 1, 1, 2], None),
        # Stopping early costs the same for the whole study; a window does not see the gain, and pays the same.
        ([20, 20, 20, 8, 20, 20, 20, 20], None, [2, 2, 2, 1, 1, 1, 2, 2]),
    ],
)
def test_a_module_stays_off_over_the_border(load, whole, cut, ramp):
    """The gatekeeper's two cases on #3333: two modules, minimum load 60 %, minimum down time 3, windows of 4 hours.
    The module came back too early and the plan cost 148."""
    unit = {"p_min_pu": 0.6, "min_up_time": 1, "min_down_time": 3}
    if ramp:
        unit |= {"ramp_limit_up": ramp, "ramp_limit_down": ramp}
    for horizon, on in ((None, None if ramp else whole), (4, cut or whole)):
        n = _net([float(x) for x in load], unit, plant="fixed")
        found = _windows(n, horizon)
        assert on is None or found == on
        assert _booked(n, unit) == pytest.approx(2128.0)


@KINDS
@pytest.mark.parametrize("ramp", [None, 0.3])
def test_a_module_that_stood_long_starts_while_another_must_stay_off(kind, ramp):
    """One of three modules stops in hour 4 and must stay off for 4 hours. The third can start in hour 5, the first of
    the next window, and stop again before the other one may. Without a cost for starts, the third could take a turn in
    hour 3 already, and then both must stay off."""
    unit = {"p_min_pu": 0.6, "min_down_time": 4, "start_up_cost": 5.0}
    if ramp:
        unit |= {"ramp_limit_up": ramp, "ramp_limit_down": ramp}
    load = [20.0, 20.0, 20.0, 10.0, 20.0, 20.0, 10.0, 10.0]
    n = _net(load, unit, kind=kind, modules=3, plant="fixed")
    assert _windows(n, 4) == [2, 2, 2, 1, 2, 2, 1, 1]
    assert _booked(n, unit) == pytest.approx(145.0)


@KINDS
@pytest.mark.parametrize("ramp", [None, 0.3])
@pytest.mark.parametrize("modules, on", [(2, [1, 1, 2, 2]), (3, [2, 2, 2, 2])])
def test_a_plant_that_a_later_solve_sizes_keeps_its_modules_off_too(
    kind, ramp, modules, on
):
    """One of two modules stops in hour 4 and must stay off until hour 7. With room for a third the solve builds it."""
    unit = {"p_min_pu": 0.6, "min_down_time": 3, "start_up_cost": 5.0}
    if ramp:
        unit |= {"ramp_limit_up": ramp, "ramp_limit_down": ramp}
    load = [20.0, 20.0, 20.0, 10.0, 20.0, 20.0, 20.0, 20.0]
    n = _net(load, unit, kind=kind, modules=modules, plant="built")
    for hours in (n.snapshots[:4], n.snapshots[4:]):
        rows = R.wrap_lp(n, None)
        assert n.optimize(hours, extra_functionality=rows, **OPTIONS)[1] == "optimal"
    assert _of(n).status["u"].tolist() == [2, 2, 2, 1, *on]


def test_the_modules_that_must_stay_off_come_before_those_that_may_start():
    on = np.array([False, True, False, False])
    hours = np.array([window_state.LONG, 5, 2, 3])
    state = window_state.Carried.of(on, None, hours, 3)
    assert state.on.tolist() == [True, False, False, False]
    assert state.hours.tolist() == [5, 2, window_state.LONG, 3]
    assert state.held == 1


def test_the_kept_modules_count_only_while_the_plan_is_that_of_their_solve():
    """The plan of the hours before may be another one by now: a plan read from a file, for example."""
    unit = {"p_min_pu": 0.6, "min_down_time": 3, "ramp_limit_up": 0.3}
    n = _net([20.0] * 8, unit, plant="fixed")
    rows = R.wrap_lp(n, None)
    assert n.optimize(n.snapshots[:4], extra_functionality=rows, **OPTIONS)
    status = n.generators_t.status
    var = SimpleNamespace(indexes={"snapshot": n.snapshots[4:]})
    for on in (2.0, 1.0):
        status.loc[3, "u"], n.generators_t.p.loc[3, "u"] = on, 10.0 * on
        before = module_stages.carried(n, "Generator", "p", status.loc[3, ["u"]], var)
        assert before["u"].on.sum() == on
        # Only what a solve planned one by one tells the output of each module.
        assert (before["u"].p is None) == (on == 1.0)
    R.wrap_lp(n, None)  # the next run starts from nothing that was kept
    status.loc[3, "u"], n.generators_t.p.loc[3, "u"] = 2.0, 20.0
    before = module_stages.carried(n, "Generator", "p", status.loc[3, ["u"]], var)
    assert before["u"].p is None


# ── every window against separate units in the same state ─────────────────────


def _case(seed):
    pick = random.Random(seed)
    modules, horizon = pick.choice([2, 3, 4]), pick.choice([3, 4, 5])
    levels = [0, 4, 8, 10, 14, 20, 27, 33]
    load = [
        round(pick.choice(levels) * modules / 3 + pick.random(), 2)
        for _ in range(3 * horizon)
    ]
    few = {
        "p_min_pu": [0.3, 0.4, 0.6],
        "start_up_cost": [0, 7, 40],
        "shut_down_cost": [0, 3],
        "min_up_time": [0, 1, 2, 4, 6],
        "min_down_time": [0, 1, 2, 4, 6],
        "up_time_before": [0, 1, 3],
        "ramp_limit_up": [0.1, 0.2, 0.4],
        "ramp_limit_down": [0.1, 0.2, 0.4],
        "ramp_limit_start_up": [0.6, 0.8, 1.0],
        "ramp_limit_shut_down": [0.6, 0.8, 1.0],
    }
    unit = {k: pick.choice(v) for k, v in few.items()}
    how = {"modules": modules, "kind": pick.choice(["Generator", "Link"])}
    return load, unit, how, horizon, pick.choice([0, 1])


def _case_net(load, unit, how, **kw):
    n = _net(load, unit, **how, **kw)
    # A module that must stay on can always give away what it makes.
    n.add("Generator", "dump", bus="b", p_nom=1e3, marginal_cost=-50.0)
    n.generators.loc["dump", ["p_min_pu", "p_max_pu"]] = [-1.0, 0.0]
    return n


@pytest.mark.parametrize("seed", range(8))
def test_every_window_costs_what_separate_units_in_the_same_state_do(seed):
    load, unit, how, horizon, overlap = _case(seed)
    n = _case_net(load, unit, how, plant="fixed")
    kind, attr = how["kind"], R.COMPONENTS[how["kind"]]
    rows, checked = R.wrap_lp(n, None), 0
    for start in range(0, len(load) - overlap, horizon - overlap):
        sns = n.snapshots[start : start + horizon]
        if start:
            on = n.c[kind].dynamic["status"].iloc[start - 1].round()
            var = SimpleNamespace(indexes={"snapshot": sns})
            state = module_stages.carried(n, kind, attr, on, var)["u"]
            before = state.modules(how["modules"])
        assert n.optimize(sns, extra_functionality=rows, **OPTIONS)[1] == "optimal"
        if not start:
            continue
        # The same window for separate units, after 12 hours that leave them in the state of the modules.
        still = {"up_time_before": 0, "down_time_before": 0}
        apart = _case_net([0.0] * 12 + load[start : start + horizon], unit | still, how)
        d = apart.c[kind].dynamic
        names = [f"u{k}" for k in range(how["modules"])]
        d["status"] = pd.DataFrame(0.0, index=apart.snapshots, columns=names)
        d[attr] = d["status"].copy()
        for u, was, gave, hours in zip(names, *before, strict=True):
            last = np.arange(12) >= 12 - hours
            d["status"].loc[:11, u] = np.where(last, was, not was).astype(float)
            d[attr].loc[:11, u] = 10.0 * d["status"].loc[:11, u]
            d[attr].loc[11, u] = gave
        status = apart.optimize(
            apart.snapshots[12:], extra_functionality=R.wrap_lp(apart, None), **OPTIONS
        )
        assert status[1] == "optimal"
        assert n.objective == pytest.approx(apart.objective, abs=1e-2)
        checked += 1
    assert checked


@pytest.mark.parametrize(
    "unit, cfg, reached",
    [
        ({"start_up_cost": 1.0}, "rolling", True),
        ({"shut_down_cost": 1.0}, "rolling", True),
        ({"min_up_time": 1}, "rolling", True),
        ({"min_down_time": 1}, "rolling", True),
        ({"ramp_limit_start_up": 0.5}, "rolling", True),
        ({}, "rolling", False),
        ({"start_up_cost": 1.0}, "full", False),
        ({"start_up_cost": 1.0, "committable": False}, "rolling", False),
        ({"start_up_cost": 1.0}, "myopic", True),
    ],
)
@KINDS
def test_which_stored_plans_read_out_of_date(kind, unit, cfg, reached):
    from services.solver_service import SolverConfig

    many = {"multi_investment_periods": cfg == "myopic"}
    cfg = SolverConfig(solve_strategy=cfg, **many)
    n = _net(
        [8.0] * 4, {}, kind=kind, modules=1, periods=many["multi_investment_periods"]
    )
    for key, value in unit.items():
        n.c[kind].static.loc["u0", key] = value
    assert window_state.touches(n, cfg) is reached
    assert window_state.touches(n) is False  # no settings, nothing to judge by


@pytest.mark.parametrize(
    "process, periods, uc, reached",
    [
        (True, True, "auto", True),
        (True, False, "auto", False),  # checked from the first hour on
        (True, True, "binary", False),  # no relaxed plan, no check
        (False, True, "auto", False),
    ],
)
def test_which_stored_checks_of_process_units_read_out_of_date(
    process, periods, uc, reached
):
    """The plan was solved in one piece; the check after it solves each period on its own."""
    from services.solver_service import SolverConfig

    n = _net([8.0] * 4, {}, kind="Link", modules=1, periods=periods)
    n.links["eh_process"] = process
    cfg = SolverConfig(multi_investment_periods=periods, process_uc=uc)
    assert not window_state.touches(n, cfg)
    n.links.loc["u0", "start_up_cost"] = 1.0
    assert window_state.touches(n, cfg) is reached


@pytest.mark.live_solve
@pytest.mark.parametrize("template", ["eh_ammonia_staged", "eh_concentrator_staged"])
def test_the_check_of_a_shipped_template_solves_every_week(
    template, client, session_state, monkeypatch
):
    import time

    from services import site_location

    monkeypatch.setattr(site_location, "active_refusal", lambda *a, **k: None)
    monkeypatch.setattr(site_location, "refusal", lambda *a, **k: None)
    for call, given in (
        (f"projects/from_template/{template}", {"params": {"name": "Shipped"}}),
        ("projects/Shipped", {}),
        ("simulation/run", {}),
    ):
        answer = client.post(f"/api/{call}", **given)
        assert answer.status_code < 300, answer.text
    until = time.monotonic() + 600
    while client.get("/api/simulation/status").json()["status"] in (
        "running",
        "queued",
    ):
        assert time.monotonic() < until
        time.sleep(0.2)
    check = session_state(client)["last_process_uc_check"]
    assert check["status"] == "ok", check["message"]
    assert all(row["status"] == "ok" for row in check["periods"])


@pytest.mark.parametrize("plant", [None, "fixed"])
@pytest.mark.parametrize(
    "limit, times, cost, runs",
    [
        ({}, {"min_up_time": 30, "min_down_time": 30}, 1.0, True),
        ({}, {"min_down_time": 30}, 1.0, True),
        ({}, {"min_up_time": 30}, 200.0, False),
        # Planned one by one, for their ramp limit.
        ({"ramp_limit_up": 0.3}, {"min_up_time": 30, "min_down_time": 30}, 1.0, True),
        ({"ramp_limit_up": 0.3}, {"min_down_time": 30}, 1.0, True),
    ],
)
@KINDS
def test_a_unit_built_in_a_later_period_has_no_hours_before_it(
    kind, plant, limit, times, cost, runs
):
    """PyPSA's default says that every unit ran in the hour before the study; one not built yet did not."""
    unit = {**limit, **times, "marginal_cost": cost, "build_year": 2040}
    unit |= {"up_time_before": 1}
    modules = 3 if plant else 1
    n = _net(
        [8.0 * modules] * 48,
        unit,
        kind=kind,
        modules=modules,
        plant=plant,
        periods=True,
    )
    how = {**OPTIONS, "extra_functionality": R.wrap_lp(n, None)}
    for period in n.investment_periods:
        sns = n.snapshots[n.snapshots.get_loc(period)]
        ended = n.optimize(sns, multi_investment_periods=True, **how)
        assert ended[1] == "optimal"
    on = _of(n).status.sum(axis=1).loc[2040]
    # None waits for a stop that never was.
    assert on.round().tolist() == [modules * runs] * 24


@KINDS
def test_a_first_window_that_reaches_the_later_period_books_no_stop(kind):
    """The modules planned one by one hand their hours on: here 6 off hours in service, and none before it."""
    unit = {"min_down_time": 35, "ramp_limit_up": 0.3, "build_year": 2040}
    unit |= {"up_time_before": 1}
    n = _net(
        [0.0] * 30 + [24.0] * 18,
        unit,
        kind=kind,
        modules=3,
        plant="fixed",
        periods=True,
    )
    how = {**OPTIONS, "extra_functionality": R.wrap_lp(n, None)}
    for sns in (n.snapshots[:30], n.snapshots[30:]):
        ended = n.optimize(sns, multi_investment_periods=True, **how)
        assert ended[1] == "optimal"
    assert _of(n).status["u"].round().tolist() == [0] * 30 + [3] * 18
