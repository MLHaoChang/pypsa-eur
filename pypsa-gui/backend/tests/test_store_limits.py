# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-38, option A of GK A2 (14): stores that reach only some loads give together
at most what the study counts for those, so a UPS behind a one-way feeder no
longer seems to supply the rest of the site.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import PocketSpec, simulate, with_pockets

H = 12
RATED = dict(outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=24.0)  # fmt: skip


def _site(loads, hours=H, **feeders):
    """A main bus and one bus per feeder ``name=(MW in, MW back)``; ``loads``
    ``{bus: MW}``."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Carrier", ["gas", "battery", "AC"])
    n.add("Bus", ["main", *feeders], carrier="AC")
    for name, (into, back) in feeders.items():
        n.add("Link", f"to {name}", bus0="main", bus1=name, p_nom=into, p_min_pu=-back / into, carrier="AC")  # fmt: skip
    n.links["eh_role"] = ""
    for bus, mw in loads.items():
        n.add("Load", f"load {bus}", bus=bus, p_set=mw)
    return n


def _unit(n, name, bus, mw):
    n.add("Generator", name, bus=bus, p_nom=mw, carrier="gas", **(RATED | {"outage_rate_value": 1e-9}))  # fmt: skip


def _store(n, name, bus, mw, hours=100.0):
    n.add("StorageUnit", name, bus=bus, p_nom=mw, max_hours=hours, carrier="battery", **RATED)  # fmt: skip


def _eue(fleet, **kw) -> float:
    lole, eue = simulate(fleet, draws=4, seed=1, **kw)
    assert np.ptp(eue) == np.ptp(lole) == 0.0
    return float(eue[0])


@pytest.mark.parametrize("by_time", [False, True])
def test_a_ups_takes_its_own_load_off_the_shortfall_and_no_more(by_time):
    """GK A2: a UPS of 3.3 MW for 1 MW, and 5 MW missing elsewhere."""
    n = _site({"main": 5.0, "hall": 1.0}, hall=(20.0, 0.0))
    _store(n, "ups", "hall", 3.3)
    fleet = sampled_fleet(n)
    if by_time:
        fleet = dataclasses.replace(fleet, step_h=np.ones(H))
    assert _eue(fleet) == pytest.approx(5.0 * H, rel=1e-6)
    assert fleet.hidden is None and not fleet.fleet_notes
    n.links["p_min_pu"] = -1.0  # it can get back
    assert _eue(sampled_fleet(n)) == pytest.approx((6.0 - 3.3) * H, rel=1e-6)


@pytest.mark.parametrize("by_time", [False, True])
def test_what_one_store_cannot_give_the_next_one_may(by_time):
    """Two UPS for 4 MW: the first holds 6 MWh, so the second serves the rest, never more than 4 MW together."""
    n = _site({"main": 5.0, "hall": 4.0}, hall=(20.0, 0.0))
    _store(n, "small", "hall", 6.0, hours=1.0)
    _store(n, "large", "hall", 6.0, hours=7.0)
    fleet = sampled_fleet(n)
    if by_time:
        fleet = dataclasses.replace(fleet, step_h=np.ones(H))
    # 48 MWh for 12 h at 4 MW: just enough.
    assert _eue(fleet) == pytest.approx(5.0 * H, abs=1e-3)


def test_what_a_bus_sends_away_is_limited_by_its_branches_in_each_hour():
    n = _site({"main": 5.0, "hall": 1.0}, hall=(20.0, 2.0))
    back = np.where(np.arange(H) < 6, -0.1, 0.0)
    n.links_t.p_min_pu["to hall"] = back
    _store(n, "ups", "hall", 10.0)
    fleet = sampled_fleet(n)
    # 1 MW at home and 2 MW over the feeder in the first six hours, then 1 MW.
    assert _eue(fleet) == pytest.approx(6 * 3.0 + 6 * 5.0, rel=1e-6)


def test_a_unit_and_a_store_that_serve_the_same_load_are_named():
    """GK A2: load, unit and battery of 10 MW each on one bus, and 10 MW missing elsewhere."""
    n = _site({"main": 10.0, "hall": 10.0}, hall=(20.0, 0.0))
    _unit(n, "unit", "hall", 10.0)
    _store(n, "battery", "hall", 10.0)
    hidden = sampled_fleet(n).hidden
    assert hidden.hours.all() and hidden.mw.max() == 10.0
    assert hidden.phrase == "leads from “unit” and “battery” to “load main”"
    n.remove("Generator", "unit")
    assert sampled_fleet(n).hidden is None


def test_stores_whose_loads_only_partly_overlap_are_named():
    """GK A2: one battery reaches a, the other a and b. Each is held to its own loads, but both may count for a."""
    n = _site({"main": 5.0, "a": 5.0, "b": 4.0}, a=(20.0, 0.0), b=(20.0, 0.0))
    n.add("Link", "b to a", bus0="b", bus1="a", p_nom=20.0, carrier="AC", eh_role="")
    _store(n, "at a", "a", 8.0)
    _store(n, "at b", "b", 9.0)
    fleet = sampled_fleet(n)
    most = {s.name: {float(m.max()) for _group, m in s.limits} for s in fleet.storage}
    assert most == {"at a": {5.0}, "at b": set()}
    assert fleet.hidden.hours.all()
    assert fleet.hidden.phrase == "leads from “at a” and “at b” to “load main”"


def test_where_no_store_is_too_large_nothing_changes():
    """Bit for bit: no limit is kept, so the dispatch gets the power it always got."""
    n = _site({"main": 5.0, "hall": 4.0}, hall=(20.0, 0.0))
    _store(n, "ups", "hall", 4.0, hours=3.0)
    _unit(n, "unit", "main", 3.0)
    fleet = sampled_fleet(n)
    assert all(s.limits == () for s in fleet.storage)
    from services.adequacy.mc import store_gate

    # Larger than all loads together, but it reaches them all: no limit either.
    n.links["p_min_pu"] = -1.0
    n.storage_units["p_nom"] = 15.0
    assert all(s.limits == () for s in sampled_fleet(n).storage)

    power = np.array([4.0])
    gate = store_gate(fleet.storage, 0, H, any_series=False)
    assert gate(0, power, np.ones(3), np.ones((1, 3))) is power


def test_a_run_that_cuts_the_bus_off_reads_the_same():
    """The certification with the hall on its own and the loops without it agree (GK A2's condition 5)."""
    n = _site({"main": 5.0, "hall": 1.0}, hall=(20.0, 0.0))
    _store(n, "ups", "hall", 3.3)
    fleet = sampled_fleet(n)
    pocket = PocketSpec("hall", (("to hall", 0.0, 8.0),), np.full(H, 1.0), stores=("ups",),
                        feeder_mw=(np.full(H, 20.0),), back_mw=(np.zeros(H),))  # fmt: skip
    alone = with_pockets(fleet, (pocket,))
    assert _eue(alone) == pytest.approx(_eue(fleet), rel=1e-9)


def test_stores_on_two_buses_that_reach_the_same_load_share_one_limit():
    n = _site(
        {"main": 5.0, "hall": 4.0}, one=(20.0, 0.0), two=(20.0, 0.0), hall=(20.0, 0.0)
    )
    for bus in ("one", "two"):
        n.add(
            "Link",
            f"{bus} to hall",
            bus0=bus,
            bus1="hall",
            p_nom=20.0,
            carrier="AC",
            eh_role="",
        )
        _store(n, f"at {bus}", bus, 3.0)
    assert _eue(sampled_fleet(n)) == pytest.approx(5.0 * H, rel=1e-6)


def _spec(name, mw, *limits, energy=100.0):
    from services.adequacy.mc import StorageSpec

    return StorageSpec(name=name, p_nom_mw=mw, e_nom_mwh=energy, eff_store=1.0, eff_dispatch=1.0,
                       limits=tuple((group, np.asarray(most, dtype=float)) for group, most in limits))  # fmt: skip


def _gate(stores, soc, h=1, start=0, need=1.0, **kw):
    from services.adequacy.mc import store_gate

    gate = store_gate(stores, start, 2, any_series=False)
    power = np.array([s.p_nom_mw for s in stores])
    if kw:
        kw = {k: np.asarray(v, dtype=float)[:, None] for k, v in kw.items()}
    got = gate(h, power, np.full(1, need), np.asarray(soc, dtype=float)[:, None], **kw)
    return got[:, 0].tolist()


def test_the_fullest_store_of_a_group_gives_first():
    both = ("reach 0", [9.0, 4.0])
    stores = [_spec("a", 3.0, both), _spec("b", 3.0, both)]
    assert _gate(stores, [10.0, 50.0]) == [1.0, 3.0]
    assert _gate(stores, [50.0, 10.0]) == [3.0, 1.0]
    assert _gate(stores, [50.0, 10.0], start=1) == [3.0, 1.0]  # a period of its own
    assert _gate(stores, [50.0, 10.0], need=-1.0) == [
        3.0,
        3.0,
    ]  # charging is not limited
    assert _gate(stores, [50.0, 10.0], given=[2.0, 0.0]) == [
        2.0,
        0.0,
    ]  # 2 of 4 MW are gone


def test_the_limit_of_a_bus_comes_before_that_of_a_reach():
    """The fuller one can give 1 MW from its bus, so the other gives the 3 MW that are left."""
    stores = [
        _spec("a", 5.0, ("bus 0", [1.0, 1.0]), ("reach 0", [4.0, 4.0])),
        _spec("b", 5.0, ("reach 0", [4.0, 4.0])),
    ]
    assert _gate(stores, [50.0, 10.0]) == [1.0, 3.0]


def test_a_grid_store_does_not_use_its_limit_twice_in_one_hour():
    """6 MW at most: 5 MW for the grid's own shortfall, so 1 MW is left for the hub, which lacks 10 MW."""
    from services.adequacy.copt import CoptUnit
    from services.adequacy.mc import MCInputs
    from services.adequacy.mc_zonal import GridArea, ZonalInputs, simulate_zonal_blocks

    def side(units, load, storage=()):
        return MCInputs(units=units, residual=np.full(2, load), weights=np.ones(2),
                        periods=(("all", 0, 2),), storage=storage)  # fmt: skip

    def unit(name, mw):
        return CoptUnit(name=name, capacity_mw=mw, q=0.0, basis="FOR", mttr_hours=24.0)

    store = _spec("battery", 8.0, ("bus 0", [6.0, 6.0]))
    area = GridArea(grid=side((unit("idle", 0.0),), 5.0, (store,)), import_idx=(0,),
                    firm_import_mw=np.zeros(2), delivery_ratio=np.ones(2))  # fmt: skip
    z = ZonalInputs(hub=side((unit("link:import", 60.0),), 10.0), areas=(area,))
    _lole, eue = simulate_zonal_blocks(z, draws=2, seed=1)["all"]
    assert np.asarray(eue).tolist() == [18.0, 18.0]


def test_a_store_that_is_too_large_for_its_loads_marks_older_studies_and_keys():
    from services.adequacy.coupling import snapshot_hash
    from services.adequacy.elcc import baseline_key
    from services.adequacy.link_supply import reach_matters
    from services.adequacy.rare_outages import _stores_alike

    n = _site({"main": 5.0, "hall": 1.0}, hall=(20.0, 0.0))
    _unit(n, "unit", "main", 3.0)
    _store(n, "ups", "hall", 3.3)
    now = sampled_fleet(n)
    (ups,) = now.storage
    assert ups.limits and ups.chargeable is None and now.hidden is None
    assert reach_matters(n)
    without = dataclasses.replace(ups, limits=())
    was = dataclasses.replace(now, storage=(without,))
    kw = dict(draws=10, seed=1, cov_target=0.05, max_draws=10, batch=10)
    assert baseline_key(now, **kw) != baseline_key(was, **kw)
    assert snapshot_hash(now) != snapshot_hash(was)
    assert _stores_alike([ups, ups]) and not _stores_alike([ups, without])
    n.storage_units.loc["ups", "p_nom"] = 1.0
    assert not reach_matters(n)


def test_the_hours_before_a_week_that_stands_for_the_year_keep_every_series():
    """E4-35 repeats the week before it counts it: what a store may give, and what may be hidden, repeats with it."""
    from services.adequacy.run_up import extend

    n = _site({"main": 5.0, "hall": 1.0}, hall=(20.0, 0.0))
    n.snapshot_weightings.loc[:] = 8760.0 / H
    n.loads_t.p_set["load hall"] = 1.0 + np.arange(H) / H
    _unit(n, "unit", "hall", 4.0)
    _unit(n, "more", "main", 3.0)
    _store(n, "ups", "hall", 3.3, hours=2.0)
    fleet = sampled_fleet(n)
    long = extend(fleet, 2)
    (now,), (was,) = long.storage, fleet.storage
    assert len(now.limits) == len(was.limits) == 2
    for (group, most), (same, week) in zip(now.limits, was.limits):
        assert group == same and np.array_equal(most, np.tile(week, 3))
    assert np.array_equal(long.hidden.hours, np.tile(fleet.hidden.hours, 3))
    assert np.array_equal(long.hidden.mw, np.tile(fleet.hidden.mw, 3))
    assert np.array_equal(long.demand, np.tile(fleet.demand, 3))


def test_what_is_lost_on_the_way_back_counts_where_the_run_counts_it():
    """The hub needs 5 MW and 80 % arrive: the store gives 1 MW at home and 6.25 MW for the hub."""
    n = _site({"main": 5.0, "hall": 1.0}, hall=(20.0, 20.0))
    n.links["efficiency"] = 0.8
    n.add("Bus", "apart", carrier="AC")
    n.add(
        "Load", "load apart", bus="apart", p_set=3.0
    )  # or nothing would be out of its reach
    _unit(n, "own unit", "apart", 3.0)
    _store(n, "ups", "hall", 9.0)
    fleet = sampled_fleet(n)
    hall = dict(load=np.full(H, 1.0), feeder_mw=(np.full(H, 20.0),), back_mw=(np.full(H, 20.0),),
                back_eff=(np.full(H, 0.8),))  # fmt: skip
    pocket = PocketSpec("hall", (("to hall", 0.0, 8.0),), stores=("ups",), **hall)
    assert _eue(with_pockets(fleet, (pocket,))) == pytest.approx(0.0, abs=1e-6)
    # The fleet's limit holds it (E4-41), so no section adds it again, whether the store is in it or not.
    for stores in (("ups",), ()):
        (kept,) = with_pockets(
            fleet, (dataclasses.replace(pocket, stores=stores),)
        ).storage
        limits = [
            most.max() for group, most in kept.limits if group.startswith("reach")
        ]
        assert limits == [7.25]


# ── random small sites against a linear program ───────────────────────────


def _least_unserved(n, demand, avail) -> float:
    """The least MWh unserved with full knowledge of every hour, over the
    connections as they are: no study may come out below it."""
    from scipy.optimize import linprog

    buses, T = list(n.buses.index), len(n.snapshots)  # noqa: N806
    cost, bounds = [], []
    rows: dict = {}

    def var(c, lo, hi, terms):
        for key, x in terms:
            rows.setdefault(key, {})[len(cost)] = x
        cost.append(c)
        bounds.append((lo, hi))

    for t in range(T):
        for b in buses:
            var(1.0, 0.0, demand[b][t], [((b, t), 1.0)])
            var(0.0, 0.0, None, [((b, t), -1.0)])  # power nobody takes
        for g, r in n.generators.iterrows():
            var(0.0, 0.0, r.p_nom * avail[g][t], [((r.bus, t), 1.0)])
        for _k, r in n.links.iterrows():
            var(0.0, r.p_min_pu * r.p_nom, r.p_nom, [((r.bus0, t), -1.0), ((r.bus1, t), 1.0)])  # fmt: skip
        for s, r in n.storage_units.iterrows():
            var(0.0, 0.0, r.p_nom, [((r.bus, t), 1.0), ((s, t), -1.0)])
            var(0.0, 0.0, r.p_nom, [((r.bus, t), -1.0), ((s, t), 1.0)])
            nxt = [((s, t), -1.0)] + ([((s, t + 1), 1.0)] if t + 1 < T else [])
            var(0.0, 0.0, r.p_nom * r.max_hours, nxt)
    keys = list(rows)
    A = np.zeros((len(keys), len(cost)))  # noqa: N806
    for i, key in enumerate(keys):
        for j, x in rows[key].items():
            A[i, j] = x
    full = {(s, 0): r.p_nom * r.max_hours for s, r in n.storage_units.iterrows()}
    b = [demand[k[0]][k[1]] if k[0] in demand else -full.get(k, 0.0) for k in keys]
    done = linprog(cost, A_eq=A, b_eq=b, bounds=bounds, method="highs")
    assert done.status == 0, done.message
    return float(done.fun)


@pytest.mark.parametrize("seed", range(60))
def test_no_random_site_reads_less_than_the_best_dispatch(seed):
    """One-way and two-way feeders, one store or several with the same reach, outages as hours a unit is not there.
    Where nothing is named the shortfall is never below that of a linear program with full knowledge."""
    rng = np.random.default_rng(seed)
    spots = ["a", "b", "c"][: rng.integers(1, 4)]
    feeders = {x: (30.0, float(rng.choice([0.0, 0.0, 3.0, 30.0]))) for x in spots}
    n = _site({}, **feeders)
    demand = {}
    for bus in n.buses.index:
        demand[bus] = rng.integers(0, 9, H).astype(float)
        n.add("Load", f"load {bus}", bus=bus)
        n.loads_t.p_set[f"load {bus}"] = demand[bus]
    avail = {}
    for i in range(rng.integers(1, 3)):
        name = f"unit {i}"
        _unit(n, name, "main", float(rng.integers(2, 14)))
        avail[name] = (rng.random(H) > 0.35).astype(float)
        n.generators_t.p_max_pu[name] = avail[name]
    for i in range(rng.integers(1, 5)):
        _store(n, f"store {i}", str(rng.choice(spots)), float(rng.integers(1, 9)), float(rng.integers(1, 7)))  # fmt: skip
    fleet = sampled_fleet(n)
    got = _eue(fleet) + (0.0 if fleet.hidden is None else float(fleet.hidden.mw.sum()))
    assert got >= _least_unserved(n, demand, avail) - 1e-4
