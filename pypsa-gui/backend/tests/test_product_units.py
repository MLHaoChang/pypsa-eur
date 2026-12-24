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
    plan, runs = d._plan(*args)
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
