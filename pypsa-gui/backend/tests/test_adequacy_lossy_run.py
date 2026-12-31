"""The losses inside a site, hour by hour (E4-41). GK A2 (14)'s hand cases: a part behind a feeder of 95 %."""

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import outage_frequency
from services.adequacy.copt import CoptUnit
from services.adequacy.lossy_run import LossyPart
from services.adequacy.mc import MCInputs, StorageSpec, _simulate_blocks

H = 6


def _unit(name, mw, q=0.0):
    return CoptUnit(
        name=name, capacity_mw=mw, q=q, basis="EFORd", mttr_hours=10.0, source="user"
    )


def _store(name, mw, mwh):
    return StorageSpec(
        name=name, p_nom_mw=mw, e_nom_mwh=mwh, eff_store=1.0, eff_dispatch=1.0
    )


def _inputs(load_it, load_mv=0.0, *, units, inside=(), stores=(), step_h=None, back=0.95, **kw):  # fmt: skip
    here = np.broadcast_to(np.asarray(load_it, dtype=float), (H,)).copy()
    part = LossyPart(
        name="it",
        load=here,
        units=tuple(x for x in inside if x in {u.name for u in units}),
        stores=tuple(x for x in inside if x in {s.name for s in stores}),
        into=np.full(H, 0.95),
        back=np.full(H, back),
    )
    return MCInputs(
        units=tuple(units),
        residual=here + load_mv,
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=tuple(stores),
        parts=(part,),
        step_h=None if step_h is None else np.full(H, float(step_h)),
        **kw,
    )


def _lacks(inputs, **kw):
    """MWh short per hour of the horizon, the same in every draw here."""
    [(lole, eue)] = _simulate_blocks(inputs, draws=3, seed=1, **kw).values()
    assert np.ptp(lole) == np.ptp(eue) == 0.0
    return lole[0], eue[0]


@pytest.mark.parametrize("step", [None, 2.0])
@pytest.mark.parametrize(
    "supply, short", [(10.52, True), (10.53, False), (12.0, False)]
)
def test_ten_mw_behind_95_percent_need_10_526(supply, short, step):
    hours, _mwh = _lacks(_inputs(10.0, units=[_unit("hub", supply)], step_h=step))
    assert (hours > 0) == short


@pytest.mark.parametrize("step", [None, 2.0])
@pytest.mark.parametrize("own, hub, short", [(10.0, 0.0, False), (6.0, 4.22, False), (6.0, 4.2, True)])  # fmt: skip
def test_a_set_beside_the_load_covers_it_without_loss(own, hub, short, step):
    units = [_unit("own", own), _unit("hub", hub)]
    hours, _ = _lacks(_inputs(10.0, units=units, inside=["own"], step_h=step))
    assert (hours > 0) == short


@pytest.mark.parametrize("elsewhere, short", [(6.64, False), (6.66, True)])
def test_what_a_part_has_left_brings_95_percent(elsewhere, short):
    x = _inputs(5.0, elsewhere, units=[_unit("own", 12.0)], inside=["own"])
    assert (_lacks(x)[0] > 0) == short
    none = _inputs(5.0, 0.01, units=[_unit("own", 12.0)], inside=["own"], back=0.0)
    assert _lacks(none)[0] == H


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_beside_the_load_covers_it_without_loss(step):
    x = _inputs(10.0, units=[], stores=[_store("b", 10.0, 40.0)], inside=["b"], step_h=step)  # fmt: skip
    hours, mwh = _lacks(x)
    # Four hours of six; the other two lack what the hub would have to send.
    assert hours == 2.0 and mwh == pytest.approx(2 * 10 / 0.95)
    # At the hub the same battery lasts for 38 MWh behind the feeder.
    away = replace(x, parts=(replace(x.parts[0], stores=()),))
    assert _lacks(away)[1] == pytest.approx(6 * 10 / 0.95 - 40.0)


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_charged_over_the_feeder_costs_the_loss(step):
    # Empty at first: three hours of 5.2 MW from the hub store 14.82 MWh, for three hours of 5 MW: 0.18 short.
    load = np.r_[np.zeros(3), np.full(3, 5.0)]
    supply = replace(_unit("hub", 5.2), profile=np.r_[np.ones(3), np.zeros(3)])
    x = _inputs(load, units=[supply], stores=[_store("b", 9.0, 40.0)], inside=["b"], step_h=step)  # fmt: skip
    _hours, mwh = _lacks(x, initial_soc_frac=0.0)
    assert mwh == pytest.approx((15.0 - 3 * 5.2 * 0.95) / 0.95)


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_takes_its_own_parts_surplus_without_loss_and_sends_it_with(step):
    load = np.r_[np.zeros(3), np.full(3, 0.0)]
    there = np.r_[np.zeros(3), np.full(3, 4.0)]
    own = replace(_unit("own", 5.0), profile=np.r_[np.ones(3), np.zeros(3)])
    x = _inputs(load, there, units=[own], stores=[_store("b", 9.0, 40.0)], inside=["own", "b"], step_h=step)  # fmt: skip
    _hours, mwh = _lacks(x, initial_soc_frac=0.0)
    assert mwh == pytest.approx(0.0)
    more = replace(x, residual=load + there * 5.0 / 4.0)
    assert _lacks(more, initial_soc_frac=0.0)[1] == pytest.approx(15.0 - 15 * 0.95)


def test_without_a_loss_a_part_changes_nothing():
    rng = np.random.default_rng(4)
    for _ in range(20):
        units = [_unit(f"g{k}", float(rng.uniform(2, 8)), 0.3) for k in range(3)]
        stores = [_store("a", 3.0, 9.0), _store("b", 2.0, 8.0)]
        load = rng.uniform(0, 12, H)
        x = _inputs(load, 4.0, units=units, inside=["g0"], stores=stores)
        one = np.ones(H)
        lossless = replace(x, parts=(replace(x.parts[0], into=one, back=one),))
        for a, b in zip(
            _simulate_blocks(lossless, draws=50, seed=3)["ALL"],
            _simulate_blocks(replace(x, parts=()), draws=50, seed=3)["ALL"],
        ):
            assert np.allclose(a, b, atol=1e-9)


def test_the_loss_never_makes_a_site_better():
    rng = np.random.default_rng(5)
    for _ in range(20):
        units = [_unit(f"g{k}", float(rng.uniform(2, 8)), 0.3) for k in range(3)]
        stores = [_store("a", 3.0, 9.0), _store("b", 2.0, 8.0)]
        x = _inputs(rng.uniform(0, 12, H), 4.0, units=units, inside=["g0", "a"], stores=stores)  # fmt: skip
        lossy = _simulate_blocks(x, draws=200, seed=3)["ALL"][1]
        plain = _simulate_blocks(replace(x, parts=()), draws=200, seed=3)["ALL"][1]
        assert np.all(lossy.sum() >= plain.sum() - 1e-9)


def _best_case(parents, load, own, store, into, back):
    """MW short at least, by a linear program: per part what it takes and sends."""
    from scipy.optimize import linprog

    k = len(parents)
    # take (at the outer end), send (at the inner end), stores, short
    cost = np.r_[np.zeros(3 * k + 1), 1.0]
    rows, right = [], []
    for j in range(k + 1):  # the last: the reference
        row = np.zeros(3 * k + 2)
        if j < k:
            row[j], row[k + j], row[2 * k + j] = -into[j], 1.0, -1.0
        else:
            row[3 * k], row[3 * k + 1] = -1.0, -1.0
        for c, up in enumerate(parents):
            if (k if up is None else up) == j:
                row[c], row[k + c] = 1.0, -back[c]
        rows.append(row)
        right.append(own[j] - load[j])
    bounds = [(0, None)] * 2 * k + [(0, s) for s in store] + [(0, None)]
    got = linprog(cost, A_ub=rows, b_ub=right, bounds=bounds)
    assert got.status == 0
    return got.fun


@pytest.mark.parametrize("step", [None, 2.0])
def test_nested_parts_are_never_short_of_more_than_the_best_run_would_be(step):
    """Random sites up to three feeders deep, with stores in every part, against a linear program."""
    rng = np.random.default_rng(5)
    short = 0
    for _ in range(120):
        k = int(rng.integers(2, 6))
        parents = [
            None if j == k - 1 or rng.random() < 0.3 else int(rng.integers(j + 1, k))
            for j in range(k)
        ]
        load, own = rng.uniform(0, 10, k + 1), rng.uniform(0, 9, k + 1)
        store = np.where(rng.random(k + 1) < 0.6, rng.uniform(0.1, 4, k + 1), 0.0)
        into = rng.uniform(0.8, 1.0, k)
        back = np.where(rng.random(k) < 0.3, 0.0, rng.uniform(0.8, 1.0, k))
        x = MCInputs(
            units=tuple(_unit(f"u{j}", own[j]) for j in range(k + 1)),
            residual=np.full(1, load.sum()),
            weights=np.full(1, step or 1.0),
            periods=(("ALL", 0, 1),),
            storage=tuple(_store(f"s{j}", store[j], 100.0) for j in range(k + 1) if store[j]),
            parts=tuple(
                LossyPart(
                    f"p{j}", load[j : j + 1], (f"u{j}",), (f"s{j}",) if store[j] else (),
                    into[j : j + 1], back[j : j + 1], parent=parents[j],
                )
                for j in range(k)
            ),
            step_h=None if step is None else np.full(1, step),
        )  # fmt: skip
        least = _best_case(parents, load, own, store, into, back)
        _hours, mwh = _lacks(x)
        assert mwh == pytest.approx(least * (step or 1.0), abs=1e-3)
        short += least > 1e-6
    assert 20 < short < 110


def test_the_store_of_a_must_stay_on_section_waits_for_the_others():
    """The hub lacks power for two hours, then the section's feeder is out for two: its battery must still be full."""
    from services.adequacy.mc import PocketSpec, with_pockets

    load = np.r_[np.full(4, 4.0), 0.0, 0.0]
    x = _inputs(
        load, np.r_[1.0, 1.0, np.zeros(4)], units=[], inside=["ups"],
        stores=[_store("ups", 5.0, 8.0), _store("hub", 6.0, 60.0)],
    )  # fmt: skip
    x = replace(x, parts=(replace(x.parts[0], buses=frozenset({"it"})),))
    pocket = PocketSpec(
        name="ward", feeders=(("feeder", 0.0, 1.0),), load=load, stores=("ups",),
        buses=("it",), feeder_mw=(np.r_[30.0, 30.0, np.zeros(4)],), back_mw=(np.zeros(6),),
    )  # fmt: skip
    x = with_pockets(x, (pocket,))
    assert x.parts[0].pockets == ("ward",)
    assert _lacks(x)[0] == 0.0
    # Without the hub's battery nothing else can give in the first two hours.
    assert _lacks(replace(x, storage=x.storage[:1]))[0] > 0.0


def _least_with_section(parents, load, own, store, into, back, sec, top, feeder, back_mw):  # fmt: skip
    """MW short at least, by a linear program, where the parts ``sec`` are a section of its own that takes at most
    ``feeder`` MW at its part ``top`` and sends at most ``back_mw`` from there. The last part is the reference."""
    from scipy.optimize import linprog

    k, at = len(parents), {}
    up = [k if x is None else x for x in parents]
    rows, right, bounds = [], [], {("in",): (0, feeder), ("out",): (0, back_mw)}

    def tree(tag, nodes, own_nodes, end, sign):
        for j in nodes:
            row = {}
            if j in own_nodes:
                row[tag, "store", j] = -1.0
                bounds[tag, "store", j] = (0, store[j])
            for c in nodes:
                if c < k and up[c] in nodes and up[c] == j:
                    row[tag, "take", c], row[tag, "send", c] = 1.0, -back[c]
                if c == j and c < k and up[c] in nodes:
                    row[tag, "take", c], row[tag, "send", c] = -into[c], 1.0
            if j == end:
                row[tag, "short"] = -1.0
            if j == top:
                row["in",], row["out",] = sign, -sign
            rows.append(row)
            right.append(own[j] - load[j] if j in own_nodes else 0.0)

    every = set(range(k + 1))
    tree("hub", every, every - sec, k, 1.0)
    tree("section", sec, sec, top, -1.0)
    names = sorted({x for row in rows for x in row}, key=str)
    at = {x: i for i, x in enumerate(names)}
    matrix = np.zeros((len(rows), len(names)))
    for i, row in enumerate(rows):
        for x, share in row.items():
            matrix[i, at[x]] = share
    got = linprog(
        [float("short" in x) for x in names], A_ub=matrix, b_ub=right,
        bounds=[bounds.get(x, (0, None)) for x in names],
    )  # fmt: skip
    assert got.status == 0
    return got.fun


@pytest.mark.parametrize("step", [None, 2.0])
@pytest.mark.parametrize("feeders", ["in", "out", "one way", "small"])
def test_a_must_stay_on_section_over_several_parts(feeders, step):
    """Random sites whose section has losses inside. Its feeders all in or all out: short of exactly what a linear
    program finds. Limited feeders: never of less."""
    from services.adequacy.mc import PocketSpec, with_pockets

    rng, one = np.random.default_rng(7), np.ones(1)
    several = short = 0
    for _ in range(90):
        k = int(rng.integers(2, 6))
        parents = [
            None if j == k - 1 or rng.random() < 0.3 else int(rng.integers(j + 1, k))
            for j in range(k)
        ]
        up = [k if x is None else x for x in parents]
        top = int(rng.integers(1, k + 1))
        sec = {top}
        for j in reversed(range(k)):
            if up[j] in sec and rng.random() < 0.7:
                sec.add(j)
        load, own = rng.uniform(0, 10, k + 1), rng.uniform(0, 9, k + 1)
        store = np.where(rng.random(k + 1) < 0.6, rng.uniform(0.1, 4, k + 1), 0.0)
        into = rng.uniform(0.8, 1.0, k)
        back = np.where(rng.random(k) < 0.3, 0.0, rng.uniform(0.8, 1.0, k))
        feeder, back_mw = {
            "in": (1e3, 1e3), "out": (0.0, 0.0), "one way": (1e3, 0.0), "small": rng.uniform(0, 5, 2),
        }[feeders]  # fmt: skip
        x = MCInputs(
            units=tuple(_unit(f"u{j}", own[j]) for j in range(k + 1)),
            residual=np.full(1, load.sum()),
            weights=np.full(1, step or 1.0),
            periods=(("ALL", 0, 1),),
            storage=tuple(_store(f"s{j}", store[j], 100.0) for j in range(k + 1) if store[j]),
            parts=tuple(
                LossyPart(
                    f"p{j}", load[j : j + 1], (f"u{j}",), (f"s{j}",) if store[j] else (),
                    into[j : j + 1], back[j : j + 1], parent=parents[j], buses=frozenset({f"b{j}"}),
                )
                for j in range(k)
            ),
            step_h=None if step is None else np.full(1, step),
        )  # fmt: skip
        pocket = PocketSpec(
            name="ward", feeders=(("f", 0.0, 1.0),), load=sum(load[j] for j in sec) * one,
            units=tuple(f"u{j}" for j in sec), stores=tuple(f"s{j}" for j in sec if store[j]),
            buses=tuple(f"b{j}" for j in sec), loads=tuple((f"b{j}", load[j] * one) for j in sec),
            feeder_mw=(feeder * one,), back_mw=(back_mw * one,),
        )  # fmt: skip
        mwh = _lacks(with_pockets(x, (pocket,)))[1] / (step or 1.0)
        free = _best_case(parents, load, own, store, into, back)
        least = _least_with_section(
            parents, load, own, store, into, back, sec, top, feeder, back_mw
        )
        if feeders == "in":
            assert mwh == pytest.approx(free, abs=1e-3)
        elif feeders == "out":
            assert mwh == pytest.approx(least, abs=1e-3)
        else:
            # Its own shortfall counts at its bus, so only whether anything is short compares.
            assert mwh > 1e-6 or free < 1e-3
            # What hangs on the section can feed it without its feeders, which the program doesn't know.
            if not any(up[j] in sec for j in set(range(k)) - sec):
                assert mwh >= least - 1e-3
        several += len(sec) > 1
        short += least > 1e-6
    assert several > 30 and 20 < short


# ── how often the load is interrupted (issue 04) ────────────────────────────


@pytest.mark.parametrize("step", [None, 1.0])
@pytest.mark.parametrize(
    "feeder, hub, hours, last, first",
    [
        # Cut off for four hours: the battery inside lasts for two, then all of the section is short.
        ([30, 30, 0, 0, 0, 0], [30, 30, 30, 30, 30, 30], 2, 1, 1),
        # The hub has 8 MW of 10 / 0.95 for two hours: 4 MW of other load can go first.
        ([30, 30, 30, 30, 30, 30], [30, 30, 8, 8, 30, 30], 2, 0, 1),
        # It has 3: less than the critical 6 MW.
        ([30, 30, 30, 30, 30, 30], [30, 30, 3, 3, 30, 30], 2, 1, 1),
    ],
)
def test_interruptions_of_a_section_behind_a_feeder_with_losses(feeder, hub, hours, last, first, step):  # fmt: skip
    from services.adequacy.mc import PocketSpec, with_pockets

    alone = min(feeder) == 0
    stores = [_store("ups", 10.0, 20.0)] if alone else []
    supply = replace(_unit("hub", 30.0), profile=np.array(hub) / 30.0)
    x = _inputs(10.0, units=[supply], inside=["ups"], stores=stores, step_h=step)
    x = replace(
        x, weights=np.full(H, 8760.0 / H),
        parts=(replace(x.parts[0], buses=frozenset({"it"})),),
    )  # fmt: skip
    mw = np.array(feeder, dtype=float)
    pocket = PocketSpec(
        name="ward", feeders=(("feeder", 0.0, 1.0),), load=np.full(H, 10.0), buses=("it",),
        stores=("ups",) if alone else (), feeder_mw=(mw,), back_mw=(np.zeros(H),),
    )  # fmt: skip
    critical = outage_frequency.CriticalLoad(
        np.zeros(H), np.zeros(H), {"ward": np.full(H, 6.0)}, {"ward": np.full(H, 4.0)}
    )
    got = outage_frequency.interruptions(
        with_pockets(x, (pocket,)), draws=3, seed=1, critical=critical
    )
    year, often = got["by_period"]["ALL"], 8760.0 / H
    assert year["all_load"]["per_year"] == pytest.approx(often)
    assert year["all_load"]["hours_per_year"] == pytest.approx(hours * often)
    assert year["critical_cut_last"]["per_year"] == pytest.approx(last * often)
    assert year["critical_cut_first"]["per_year"] == pytest.approx(first * often)
    assert outage_frequency.LOSSES_NOT_IN_IT in got["notes"]
