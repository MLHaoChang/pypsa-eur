# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Units that are either off or above a minimum load, while machines are out (``product_units``): by hand, against
``process_loss.py``, and against a count of every way to switch them."""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pypsa
import pytest
from tests.test_product_dispatch import _out, _run
from tests.test_product_system import CONTRACT, _hub, _network

from services.adequacy import product_dispatch as P
from services.adequacy.product_system import read_system
from services.adequacy.product_units import State

UNIT = "link:electrolyser"
FULL = CONTRACT / 0.68  # MW for the contract


def _process(**more) -> dict:
    limits = {"committable": True, "p_min_pu": 0.4, "min_up_time": 24}
    return limits | {"min_down_time": 8} | more


def _site(calm=(), store: float = 0.0, hours: int = 480, **unit) -> pypsa.Network:
    """The hub of ``_hub`` behind a cable, with no wind in the hours ``calm``, and a small machine that serves nobody."""
    n = _network(hours)
    n.add("Bus", ["farm", "hub"], carrier="AC")
    n.add("Bus", "h2", carrier="H2", unit="MWh", mwh_per_t=33.33)
    wind = 1.0 - _out(hours, *calm).astype(float)
    n.add("Generator", "wind", bus="farm", p_nom=100.0, p_max_pu=wind)
    n.add("Generator", "spare", bus="farm", p_nom=0.001)
    n.add("Link", "cable", bus0="farm", bus1="hub", p_nom=100.0)
    limits = {"p_nom": 60.0, "efficiency": 0.68, "eh_process": True}
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", **limits, **_process(**unit))
    n.add("Load", "offtake", bus="h2", p_set=CONTRACT)
    if store:
        n.add("Store", "tank", bus="h2", e_nom=store)
    return n


def _hours_lost(account) -> float:
    return account.short["h2"].sum() / CONTRACT


# ── the restart ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("store, missed", [(200.0, 600.0), (0.0, 800.0)])
def test_an_outage_takes_its_repair_and_the_restart_as_in_process_loss(store, missed):
    from services.adequacy.process_loss import outage_loss

    n = _hub(store, **_process())
    account = _run(n, {UNIT: _out(1200, (100, 124))})
    assert account.short["h2"].sum() == pytest.approx(missed, abs=1e-3)
    assert not account.loads[UNIT][100:132].any() and account.loads[UNIT][132] > 0.0

    flow = pd.DataFrame({"electrolyser": FULL}, n.snapshots)
    n.links_t.p0, n.links_t.p1 = flow, -0.68 * flow
    n.loads_t.p = pd.DataFrame({"offtake": CONTRACT}, n.snapshots)
    if store:
        n.stores_t.e = pd.DataFrame({"tank": store}, n.snapshots)
    lost = outage_loss(n, None, 0, 24, units=["electrolyser"])["products"][0]
    assert lost["undelivered_t"] * 33.33 == pytest.approx(missed, abs=1e-3)


def test_an_outage_heeds_neither_the_ramp_nor_the_least_running_time():
    """The unit fails at full load, and again 8 hours after its restart: it stops at once both times."""
    n = _site(ramp_limit_down=0.1)
    account = _run(n, {UNIT: _out(480, (100, 124), (140, 150))}, 480)
    np.testing.assert_array_equal(
        account.loads[UNIT] < 1e-6, _out(480, (100, 132), (140, 158))
    )
    assert _hours_lost(account) == pytest.approx(32 + 18, abs=1e-3)


def test_an_outage_of_its_supply_costs_the_restart_too():
    """The hours to the restart count from the return of the supply, not from the stop."""
    account = _run(_site(), {"link:cable": _out(1200, (100, 124))})
    assert _hours_lost(account) == pytest.approx(24 + 8, abs=1e-3)


@pytest.mark.parametrize(
    "machine, failure, lost",
    [
        ("link:cable", (), 20),  # seen in advance: it runs again as the wind returns
        ("link:cable", (110, 130), 30 + 8),  # the supply returns with the cable
        ("link:cable", (118, 121), 21 + 8),
        ("link:cable", (105, 110), 20),  # repaired in time: nothing is delayed
        ("spare", (105, 130), 20),  # delays nothing
        (
            "spare",
            (95, 130),
            20 + 8,
        ),  # out as it stops: only a plan with every machine running knows the restart
        ("spare", (95, 98), 20),
    ],
)
def test_a_calm_with_and_without_a_failure_in_it(machine, failure, lost):
    spans = (failure,) if failure else ()
    account = _run(_site([(100, 120)]), {machine: _out(480, *spans)}, 480)
    assert _hours_lost(account) == pytest.approx(lost, abs=1e-3)


def test_a_calm_whose_end_is_not_in_sight_costs_the_restart():
    account = _run(_site([(100, 170)]), {}, 480)
    assert _hours_lost(account) == pytest.approx(70 + 8, abs=1e-3)


def test_a_run_can_begin_with_every_unit_stopped():
    system = read_system(_site())
    lost = [
        _hours_lost(P.Dispatch(system).run({}, system.year[:240], stopped=x))
        for x in (False, True)
    ]
    assert lost == pytest.approx([0.0, 8.0], abs=1e-3)


# ── stops ─────────────────────────────────────────────────────────────────


def test_a_unit_never_stops_while_its_minimum_load_can_be_fed():
    """Half of the supply feeds more than the minimum load, a fifth less: only then it stops, whatever its age."""
    for share, stops in ((0.3, False), (0.2, True)):
        n = _site()
        n.generators_t.p_max_pu.loc[n.snapshots[100:130], "wind"] = share
        load = _run(n, {}, 480).loads[UNIT]
        assert (load[100:130].min() < 1e-6) == stops, share


def test_a_small_loss_now_is_taken_before_a_stop():
    """Too little for the contract and enough for the minimum load: the unit runs throttled, although the store could
    serve in full for some hours and leave the unit without its feed after."""
    n = _hub(0.0, CONTRACT, 24.5, **_process(p_nom=60.0))
    n.links.loc["electrolyser", "bus2"] = "gas"
    n.links.loc["electrolyser", "efficiency2"] = -1.0
    n.add("Bus", "gas", carrier="H2")
    n.generators.loc["supply", "p_nom"] = 100.0
    n.add("Generator", "well", bus="gas", p_nom=40.0)
    n.add("Generator", "small well", bus="gas", p_nom=25.0)
    n.add("Store", "gas tank", bus="gas", e_nom=60.0)
    account = _run(n, {"well": _out(480, (100, 140))}, 480)
    load = account.loads[UNIT]
    assert load.min() > 0.4 * 60.0 - 1e-6
    feed_lost = 40 * (FULL - 25.0) - 60.0
    assert account.short["h2"].sum() == pytest.approx(0.68 * feed_lost, abs=1e-2)


def test_a_unit_rises_and_falls_within_its_ramps():
    n = _site([(100, 120)], ramp_limit_up=0.1, ramp_limit_start_up=0.4)
    load = _run(n, {}, 480).loads[UNIT]
    assert load[120] == pytest.approx(24.0, abs=1e-3)
    assert load[121] == pytest.approx(30.0, abs=1e-3)
    n = _site(p_min_pu=0.0, committable=False, ramp_limit_down=0.05, store=600.0)
    n.generators_t.p_max_pu.loc[n.snapshots[100:130], "wind"] = 0.1
    load = _run(n, {}, 480).loads[UNIT]
    assert (
        load[100:130].max() < 10.0 + 1e-2 < load[95]
    )  # it sees the calm and begins before it
    assert np.diff(load).min() >= -0.05 * 60.0 - 1e-6


def test_a_ramp_goes_on_from_plan_to_plan():
    """Up by 1.2 MW an hour from the minimum load at hour 110; a new plan is made at hour 120."""
    n = _site([(100, 110)], ramp_limit_up=0.02, ramp_limit_start_up=0.4)
    load = _run(n, {}, 480).loads[UNIT]
    np.testing.assert_allclose(load[110:121], 24.0 + 1.2 * np.arange(11), atol=1e-3)


def test_a_plan_begins_within_the_ramp_of_the_hour_before():
    """From 36 MW down by 6 MW an hour, with 24 MW of wind: the battery gives the 6 MW that the first hour lacks,
    although the small contract would need neither."""
    n = _site([(0, 480)], ramp_limit_down=0.1)
    n.generators_t.p_max_pu["wind"] = 0.24
    n.loads.loc["offtake", "p_set"] = 5.0
    n.add("StorageUnit", "battery", bus="hub", p_nom=60.0, max_hours=0.2)
    d = P.Dispatch(read_system(n))
    (unit,), (battery,) = d.units.of, d.stores
    one = d.unit[unit.power]
    level, state = 6.0 * d.unit[battery.level], State(True, 0, power=36.0 * one)
    plan, on, _ = d._plan(np.arange(48), (), (level,), (0.0,), ((),), (state,))
    assert on.all()
    assert plan[:2, unit.power] / one == pytest.approx([30.0, 24.0], abs=1e-2)


# ── the state of several units ────────────────────────────────────────────


@pytest.mark.parametrize(
    "stops, hours, waits",
    [
        ((5, 5), 6, (True, True)),
        ((5, 3), 4, (False, True)),
        ((3, 5), 4, (True, False)),
        ((24, 24), 24, (False, False)),  # past the hours that are followed
    ],
)
def test_the_first_stop_that_was_not_foreseen_ends_the_plan(stops, hours, waits):
    units = P.Dispatch(read_system(_two_ranks(100.0))).units
    runs = np.arange(48)[:, None] < np.array(stops)
    states = [State(True, power=u.load) for u in units.of]
    plan = np.zeros((48, units.columns))
    found, out = units.after(states, [None, None], runs, plan, 24, False)
    assert (found, tuple(s.waits for s in out)) == (hours, waits)
    assert [s.on for s in out] == [not w for w in waits]


def test_a_unit_could_run_once_its_waiting_time_is_over():
    units = P.Dispatch(read_system(_two_ranks(100.0))).units
    runs = np.zeros((48, 2), dtype=bool)
    runs[:3, 0] = runs[15:, 0] = True  # stops at 3 and needs 8 hours
    could = units.could_run(runs, [State(True), State(left=5)])
    np.testing.assert_array_equal(np.flatnonzero(could[:, 0]), np.arange(11, 15))
    np.testing.assert_array_equal(np.flatnonzero(could[:, 1]), np.arange(5, 48))


def test_a_unit_has_the_place_of_the_first_load_it_works_for():
    """Through the links behind it, and not through another one that only makes the same product."""
    n = _site()
    n.add("Bus", ["o2", "nh3"], carrier=["O2", "NH3"])
    n.add("Load", ["oxygen", "ammonia"], bus=["o2", "nh3"], p_set=1.0)
    n.add("Link", "other", bus0="hub", bus1="h2", p_nom=10.0, efficiency=0.6)
    n.links["bus2"], n.links["efficiency2"] = "", np.nan
    n.links.loc["other", ["bus2", "efficiency2"]] = ["o2", 0.1]
    n.add("Link", "synthesis", bus0="h2", bus1="nh3", bus2="", p_nom=10.0)
    for order, place in ((("o2", "nh3", "h2"), 1), (("o2", "h2", "nh3"), 1)):
        (unit,) = P.Dispatch(read_system(n, priority=order)).units.of
        assert unit.rank == place


# ── against a count of every way ──────────────────────────────────────────


def _random_plant(rng, hours: int = 8) -> pypsa.Network:
    """Two units, one behind the other or side by side, in front of one contract with a feed that comes and goes."""
    n = _network(24)
    n.add("Bus", ["hub", "mid", "h2"], carrier=["AC", "H2", "H2"])
    share = np.resize(rng.choice([0.0, 0.2, 0.5, 1.0], hours), 24)
    n.add("Generator", "supply", bus="hub", p_nom=60.0, p_max_pu=share)
    n.add("Load", "offtake", bus="h2", p_set=float(rng.uniform(5.0, 25.0)))
    in_row = rng.random() < 0.5
    ways = [("hub", "mid"), ("mid", "h2")] if in_row else [("hub", "h2")] * 2
    for k, (a, b) in enumerate(ways):
        n.add(
            "Link",
            f"unit {k}",
            bus0=a,
            bus1=b,
            p_nom=float(rng.uniform(15.0, 40.0)),
            efficiency=0.8,
            committable=True,
            eh_process=True,
            p_min_pu=float(rng.choice([0.3, 0.6])),
            min_up_time=int(rng.integers(0, 5)),
            min_down_time=int(rng.integers(0, 4)),
            ramp_limit_up=float(rng.choice([0.3, 1.0])),
            ramp_limit_down=float(rng.choice([0.4, 1.0])),
        )
    for bus in ("mid", "h2") if in_row else ("h2",):
        n.add("Store", f"tank {bus}", bus=bus, e_nom=float(rng.uniform(0.0, 40.0)))
    return n


def _start(rng, u) -> State:
    if rng.random() < 0.5:
        return State(left=int(rng.integers(0, u.of.least_off + 1)))
    left = int(rng.integers(0, u.of.least_on + 1))
    return State(True, left, power=float(rng.uniform(u.load, u.size)))


@pytest.mark.parametrize("seed", range(12))
def test_no_other_way_to_switch_them_has_fewer_trips_or_less_loss(seed):
    """Every one of the 65,536 ways to switch two units in 8 hours, the best trips and loss by a linear plan each."""
    rng = np.random.default_rng(seed)
    d = P.Dispatch(read_system(_random_plant(rng)), window=8, step=8)
    idx = np.arange(8)
    levels = tuple(float(d.upper[s.level].max()) * rng.random() for s in d.stores)
    states = tuple(_start(rng, u) for u in d.units.of)
    args = (idx, (), levels, (0.0,), ((),), states)
    plan, runs, _held = d._plan(*args)
    m = d.models[8]
    trips, short = d.units.trip, next(iter(d.short.values()))
    # A restart that outlasts the window counts, at the contract or at what the unit gives.
    after = np.array([[_after(u, d, h) for u in d.units.of] for h in range(8)])
    stops = [u.stop for u in d.units.of]

    def loss(x) -> float:
        return float(x[:, short].sum() + (after * x[:, stops]).sum())

    best = float(plan[:, trips].sum()), loss(plan)

    found = []
    patterns = [_allowed(u, s, 8) for u, s in zip(d.units.of, states)]
    for ways in itertools.product(*patterns):
        on = np.array([w for w, _ in ways], dtype=float).T
        least = sum(t for _, t in ways)
        if least > best[0] + 1e-6:
            continue
        m.begin(*m.begins)
        m.fix(on)
        cost = np.zeros_like(m.costs)
        cost[:, trips] = 1.0
        try:
            few = float(m.solve(cost, cold=True)[:, trips].sum())
        except RuntimeError:
            continue  # nothing feeds the units in one of these hours
        if few > best[0] + 1e-6:
            continue
        cost[:, trips], cost[:, short] = 1e4, 1.0
        found.append((few, loss(m.solve(cost, cold=True))))
    assert min(found) == pytest.approx(best, abs=1e-4)


def _after(u, d, hour: int) -> float:
    in_row = d.system.buses[1] in {
        d.system.buses[f.ports[1][0]] for f in d.system.flows[1:]
    }
    gives = u.of.size * 0.8 * (0.8 if in_row and u.machine == "link:unit 0" else 1.0)
    (contract,) = (float(x.max()) for x in d.system.demand.values())
    return max(0, hour + u.of.least_off - 8) * min(gives / contract, 1.0)


def _plant_of_two_products(rng) -> pypsa.Network:
    """Two units on one feed, each with a contract of its own, that take hours to start again."""
    n = _random_plant(rng)
    n.remove("Store", list(n.stores.index))
    n.add("Bus", "b", carrier="H2")
    n.links.loc["unit 0", ["bus0", "bus1"]] = ["hub", "h2"]
    n.links.loc["unit 1", ["bus0", "bus1"]] = ["hub", "b"]
    n.links["min_down_time"] = rng.integers(2, 6, 2)
    n.add("Load", "offtake b", bus="b", p_set=float(rng.uniform(5.0, 25.0)))
    n.add("Store", "tank b", bus="b", e_nom=float(rng.uniform(0.0, 40.0)))
    n.add("Store", "tank h2", bus="h2", e_nom=float(rng.uniform(0.0, 40.0)))
    return n


@pytest.mark.parametrize("seed", range(6))
def test_no_other_way_serves_the_first_product_better_and_then_the_second(seed):
    """Every way to switch them in 6 hours: trips and loss of the first product, then those of the second."""
    rng = np.random.default_rng(seed)
    order = [("h2", "b"), ("b", "h2")][seed % 2]
    system = read_system(_plant_of_two_products(rng), priority=order)
    d = P.Dispatch(system, window=6, step=6)
    levels = tuple(float(d.upper[s.level].max()) * rng.random() for s in d.stores)
    states = tuple(_start(rng, u) for u in d.units.of)
    plan, _runs, _held = d._plan(np.arange(6), (), levels, (0.0, 0.0), ((), ()), states)
    costs = []
    for bus in order:
        (u,) = (u for u in d.units.of if d.system.ranks[u.rank] == (_bus(d, bus),))
        flow = next(f for f in system.flows if f.machine == u.machine)
        contract = float(system.demand[_bus(d, bus)].max())
        rate = min(u.of.size * float(flow.ports[1][1][0]) / contract, 1.0)
        short = d.short[_bus(d, bus)]
        trips, loss = np.zeros((2, 6, d.columns))
        trips[:, u.trip] = 1.0
        late = np.maximum(np.arange(6) + u.of.least_off - 6, 0)
        loss[:, u.stop] = late * rate * _worth(d, bus)
        loss[:, short] = 1.0
        costs += [trips, loss]
    best = [float((x * plan).sum()) for x in costs]

    m = d.models[6]
    patterns = [_allowed(u, s, 6) for u, s in zip(d.units.of, states)]
    for ways in itertools.product(*patterns):
        m.begin(*m.begins)
        m.fix(np.array([w for w, _ in ways], dtype=float).T)
        kept = np.zeros_like(m.costs)
        for k, x in enumerate(costs):
            try:
                other = m.solve(x + kept, cold=True)
            except RuntimeError:
                break  # nothing feeds the units in one of these hours
            now = float((x * other).sum())
            assert now > best[k] - 1e-4, (ways, k, now, best)
            if now > best[k] + 1e-4:
                break
            kept += 1e3 * x


def _bus(d, name: str) -> int:
    return d.system.buses.index(name)


def _worth(d, bus: str) -> float:
    """What an hour of the contract at ``bus`` counts in the plan."""
    return float(d.system.demand[_bus(d, bus)].max()) * float(d.value[_bus(d, bus)])


def _allowed(u, state: State, hours: int) -> list:
    """``(pattern, trips)`` of every way to switch one unit that keeps to its waiting time; trips by hand."""
    out = []
    for way in itertools.product((False, True), repeat=hours):
        on, left, trips = state.on, state.left, 0
        for now in way:
            if now and not on and left > 0:
                break
            if now != on:
                trips += on and left > 0
                on, left = now, u.of.least_on if now else u.of.least_off
            left = max(0, left - 1)
        else:
            out.append((way, trips))
    return out


def test_no_plan_is_used_that_the_solver_did_not_finish(monkeypatch):
    monkeypatch.setattr(P, "MOST_NODES", 0)
    rng = np.random.default_rng(3)
    d = P.Dispatch(read_system(_random_plant(rng)), window=8, step=8)
    m = P._Model(d, 8)
    x = np.arange(8)
    m.begin(np.zeros_like(m.costs), d.upper[:, x].T, m.low, m.high)
    m.solver.setOptionValue("presolve", "off")
    monkeypatch.setattr(m, "optimal", None)
    with pytest.raises(P.NotDecided, match="could not settle when its units run"):
        m.solve_whole(m.costs, 1e-7)


def test_on_and_off_is_solved_without_presolve():
    """With it HiGHS 1.14 can give a wrong optimum (E1-39), and on one random site the process died."""
    m = P._Model(P.Dispatch(read_system(_site())), 48)
    presolve, run = [], m.solver.run
    m.solver.run = lambda: (
        presolve.append(m.solver.getOptionValue("presolve")[1]) or run()
    )
    m.solve_whole(m.costs, 1e-7)
    m.solve_whole(m.costs, 1e-3, settled=True)
    m.solve(m.costs)
    assert presolve == ["off", "off", "choose"]


def test_a_plan_the_solver_wrongly_denies_is_looked_for_once_more(
    monkeypatch,
):
    m = P._Model(P.Dispatch(read_system(_site())), 48)
    told, run = [], m.solver.run
    m.solver.run = lambda: (
        told.append(m.solver.getOptionValue("mip_feasibility_tolerance")[1]) or run()
    )
    m.solve_whole(m.costs, 1e-7)
    assert told == [1e-9]
    monkeypatch.setattr(m, "answers", ())  # the first answer is refused
    m.solve_whole(m.costs, 1e-7)
    assert told[1:] == [1e-9, 1e-7]
    assert m.solver.getOptionValue("mip_feasibility_tolerance")[1] == 1e-9


@pytest.mark.parametrize("unit, told", [(True, P.NotDecided), (False, P._NoPlan)])
def test_a_plan_that_is_not_found_leaves_one_period_undecided(monkeypatch, unit, told):
    """With units it can be the solver's rounding: the other periods keep their figures. Without, it is our fault."""
    n = _site() if unit else _hub()

    def none(*_args):
        raise P._NoPlan("none found")

    monkeypatch.setattr(P.Dispatch, "_in_steps", none)
    with pytest.raises(told, match="none found"):
        _run(n, {}, 48)


def _in_a_calm(monkeypatch=None, choose=None) -> P.Account:
    n = _site([(100, 170)], store=100.0)
    if choose:
        monkeypatch.setattr(P.Dispatch, "_choose", choose(P.Dispatch._choose))
    return _run(n, {}, 240)


def test_losses_are_found_again_for_the_hours_that_were_chosen(monkeypatch):
    """The solver's states are whole up to its error only, and so is what it says that they lose."""
    right = _in_a_calm().short["h2"]

    def nearly(real):
        def choose(self, m):
            on, plan = real(self, m)
            plan = plan.copy()
            plan[:, self.units.on] = np.abs(on - 5e-7)
            plan[:, [*self.short.values(), *self.units.trip]] = 0.0
            return on, plan

        return choose

    again = _in_a_calm(monkeypatch, nearly).short["h2"]
    assert right.sum() > 10 * CONTRACT
    np.testing.assert_allclose(again, right, atol=1e-3)


def test_the_last_step_may_stop_early_without_losing_more(monkeypatch):
    right = _in_a_calm().short["h2"]
    monkeypatch.setattr(P, "FEW_NODES", 0)
    np.testing.assert_allclose(_in_a_calm().short["h2"], right, atol=1e-3)


@pytest.mark.parametrize(
    "better, power, most", [(1.0, 60.0, False), (10.0, 60.0, False), (1.0, 0.5, True)]
)
def test_what_a_unit_may_give_way_to_rounding(better, power, most):
    """A millionth for every store and one more, at the input that needs most power for it; at most a ten thousandth
    of its size. ``better``: how much more another machine makes of the power, which is worth more then."""
    n = _site(store=100.0)
    n.add("Bus", "gas", carrier="H2")
    n.add("Generator", "well", bus="gas", p_nom=100.0)
    n.add("Link", "other", bus0="hub", bus1="h2", p_nom=1.0, efficiency=0.68 * better)
    n.links["bus2"], n.links["efficiency2"] = "", np.nan
    n.links.loc["electrolyser", ["bus2", "efficiency2"]] = ["gas", -0.5]
    n.links.loc["electrolyser", "p_nom"] = power
    d = P.Dispatch(read_system(n))
    (unit,) = d.units.of
    hub, gas = (d.value[d.system.buses.index(b)] for b in ("hub", "gas"))
    assert 0.5 * gas / hub == pytest.approx(1.0 / better)
    by_input, cap = 2e-6 * better, 1e-4 * unit.size
    assert (by_input > cap) == most
    assert unit.dust == pytest.approx(cap if most else by_input)


# ── the end of the window, ranks, and units held back ─────────────────────


@pytest.mark.parametrize("missing, trips", [(8e-7, 0), (3e-3, 1)])
def test_a_unit_does_not_trip_over_the_rounding_of_a_store(missing, trips):
    """A battery holds what the unit takes at its minimum load in the three hours it still has to run, but for what
    rounding takes from plan to plan (MWh). A thousand times as much is no rounding."""
    n = _site([(0, 480)])
    n.remove("Generator", "spare")
    n.add("StorageUnit", "battery", bus="hub", p_nom=60.0, max_hours=2.0)
    d = P.Dispatch(read_system(n))
    (unit,), (battery,) = d.units.of, d.stores
    level = (3 * 0.4 * 60.0 - missing) * d.unit[battery.level]
    state = State(True, 3, power=unit.load)
    _, on, _ = d._plan(np.arange(48), (), (level,), (0.0,), ((),), (state,))
    assert on[:, 0].sum() == 3 - trips


def test_a_restart_that_outlasts_the_window_is_charged():
    """The feed ends in the last hour of the window. The tank could serve a few hours before in full, or keep the unit
    at its minimum load in that one, for the same loss in the window. A stop would cost 7 more hours after it."""
    n = _site(min_up_time=0)
    n.add("Bus", "gas", carrier="H2")
    n.links.loc["electrolyser", ["bus2", "efficiency2"]] = ["gas", -1.0]
    well = np.full(480, 1.0)
    well[40:47], well[47] = 0.3, 0.0
    n.add("Generator", "well", bus="gas", p_nom=100.0, p_max_pu=well)
    n.add("Store", "gas tank", bus="gas", e_nom=24.0)
    d = P.Dispatch(read_system(n))
    (u,) = d.units.of
    np.testing.assert_allclose(d._after(u)[40:], np.arange(8.0))
    n.links.loc["electrolyser", "p_nom"] = 30.0  # gives less than the contract
    small = P.Dispatch(read_system(n))
    lost = np.arange(8.0) * 0.68 * 30.0 / CONTRACT
    np.testing.assert_allclose(small._after(small.units.of[0])[40:], lost)
    levels = tuple(float(d.upper[s.level].max()) for s in d.stores)
    _plan, runs, _held = d._plan(
        np.arange(48), (), levels, (0.0,), ((),), (State(True, 0, power=0.0),)
    )
    assert runs.all()


def _two_ranks(power: float) -> pypsa.Network:
    n = _site()
    n.add("Bus", "h2 b", carrier="H2", unit="MWh", mwh_per_t=33.33)
    limits = {"p_nom": 60.0, "efficiency": 0.68, "eh_process": True}
    n.add("Link", "second", bus0="hub", bus1="h2 b", **limits, **_process())
    n.add("Load", "offtake b", bus="h2 b", p_set=CONTRACT)
    n.generators_t.p_max_pu.loc[n.snapshots[100:130], "wind"] = power / 100.0
    return n


@pytest.mark.parametrize("first, last", [("h2", "h2 b"), ("h2 b", "h2")])
def test_the_first_product_keeps_its_unit_and_its_contract(first, last):
    """Enough for both minimum loads, or for the first contract in full: the second unit goes, however young it is."""
    system = read_system(_two_ranks(50.0), priority=(first, last))
    account = P.Dispatch(system).run({}, system.year[:480])
    assert account.short[first].sum() == pytest.approx(0.0, abs=1e-3)
    assert account.short[last][100:130] == pytest.approx(np.full(30, CONTRACT))


def test_a_unit_is_held_back_when_it_would_have_to_stop_too_early():
    """Five windy hours between two calm spells: no start for them, and they count as missed and are named."""
    n = _site([(100, 120), (125, 145)], min_down_time=0)
    account = _run(n, {}, 480)
    assert _hours_lost(account) == pytest.approx(45, abs=1e-3)
    held = np.flatnonzero(account.held_back[UNIT])
    np.testing.assert_array_equal(held, np.arange(120, 125))
    assert not _run(_site([(100, 120)]), {}, 480).held_back[UNIT].any()


def test_a_unit_that_works_for_no_load_disturbs_nothing():
    n = _site([(100, 120), (125, 145)], min_down_time=0)
    n.add("Bus", "vent", carrier="H2")
    limits = {"p_nom": 60.0, "efficiency": 0.68, "eh_process": True}
    n.add("Link", "idle", bus0="hub", bus1="vent", **limits, **_process())
    account = _run(n, {}, 240)
    assert _hours_lost(account) == pytest.approx(45, abs=1e-3)
    assert account.held_back[UNIT].any() and not account.held_back["link:idle"].any()
