# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What a rare outage of a must-stay-on bus's feeders costs the rest of the hub
(E4-37): the smallest sets of them that count, and batteries drained meanwhile."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import mc, rare_outages
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec

H = 48


def _bat(name, p=5.0, e=20.0):
    return StorageSpec(name, p, e, 1.0, 1.0)


@pytest.mark.parametrize(
    "kw, listed",
    [
        # One way in: its unit carries the bus's own load only, hour by hour.
        ({"units": ("own",)}, False),
        ({"units": ("own",), "back": 5.0}, True),
        # A store has given what the hub would have had to give.
        ({"stores": ("b",)}, True),
        ({}, False),
        ({"back": 5.0}, False),  # nothing there to send
    ],
)
def test_which_feeders_can_cost_the_hub_something(kw, listed):
    kw = dict(kw)
    back = np.full(H, kw.pop("back", 0.0))
    pocket = PocketSpec(
        name="p",
        feeders=(("f", 1e-6, 48.0),),
        load=np.full(H, 5.0),
        feeder_mw=(np.full(H, 20.0),),
        back_mw=(back,),
        **kw,
    )
    inputs = MCInputs(
        units=(CoptUnit(name="own", capacity_mw=8.0, q=0.0, mttr_hours=8.0),),
        residual=np.full(H, 5.0),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=(_bat("b"),),
        pockets=(pocket,),
    )
    names = [x.name for x in rare_outages.rare_outages(inputs, 500)]
    assert names == (["f"] if listed else [])


def _two_links(feeder_mw, back_mw, **kw):
    pocket = PocketSpec(
        name="p",
        feeders=(("f", 1e-3, 48.0), ("g", 2e-3, 24.0)),
        load=np.full(H, 5.0),
        stores=("b",),  # 5 MW
        feeder_mw=tuple(np.full(H, x) for x in feeder_mw),
        back_mw=tuple(np.full(H, x) for x in back_mw),
        **kw,
    )
    return MCInputs(
        units=(),
        residual=np.full(H, 5.0),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=(_bat("b"),),
        pockets=(pocket,),
    )


@pytest.mark.parametrize(
    "into, back, kw, names",
    [
        # Load and charging take 10 MW, the store can send 5 MW.
        ((10.0, 10.0), (0.0, 0.0), {}, ["f and g"]),
        ((10.0, 9.0), (0.0, 0.0), {}, ["f"]),
        ((9.0, 9.0), (0.0, 0.0), {}, ["f", "g"]),
        ((10.0, 10.0), (5.0, 5.0), {}, ["f and g"]),
        ((10.0, 10.0), (5.0, 0.0), {}, ["f"]),
        ((10.0, 10.0), (3.0, 0.0), {}, ["f"]),
        # Unlike losses: the other one is no full stand-in.
        (
            (10.0, 10.0),
            (5.0, 5.0),
            {"back_eff": (np.full(H, 0.9), np.ones(H))},
            ["f", "g"],
        ),
    ],
)
def test_a_feeder_beside_one_as_large_counts_only_with_it(into, back, kw, names):
    inputs = _two_links(into, back, **kw)
    lines = rare_outages._chains(inputs, ())
    assert [line[0] for line in lines] == names


@pytest.mark.parametrize("eff, names", [(1.0, ["f", "g"]), (0.5, ["f and g"])])
def test_a_store_sends_no_more_than_it_holds_after_its_losses(eff, names):
    # 5 MW and 6 MWh: 5 MW without losses, 3 MW at half.
    inputs = _two_links((20.0, 20.0), (3.5, 3.5))
    store = replace(_bat("b", 5.0, 6.0), eff_dispatch=eff)
    lines = rare_outages._chains(replace(inputs, storage=(store,)), ())
    assert [line[0] for line in lines] == names


def test_sizes_over_time_and_equal_losses_leave_the_feeders_alike():
    half = np.where(np.arange(H) < H // 2, 0.0, 5.0)
    same = (np.full(H, 0.9), np.full(H, 0.9))
    inputs = _two_links((10.0, 10.0), (0.0, 0.0), back_eff=same, in_eff=same)
    # The store is there in the second half only, and needs 10 MW then.
    store = replace(_bat("b"), capacity_series=half)
    inputs = replace(inputs, storage=(store,))
    assert [x[0] for x in rare_outages._chains(inputs, ())] == ["f and g"]
    [pocket] = inputs.pockets
    small = replace(pocket, feeder_mw=(np.full(H, 9.0),) * 2)
    cuts = rare_outages._feeder_cuts(small, inputs)
    assert [some for some, _ in cuts] == [(0,), (1,), (0, 1)]
    assert np.array_equal(cuts[0][1], np.where(half > 0, 1.0, 0.0))
    # Where one of them costs something, both together are not listed again.
    assert np.array_equal(cuts[2][1], np.where(half > 0, 0.0, 5.0))


@pytest.mark.parametrize("n, listed", [(10, 1), (11, 11)])
def test_many_feeders_are_listed_one_by_one(n, listed):
    inputs = _two_links((10.0, 10.0), (0.0, 0.0))
    [pocket] = inputs.pockets
    pocket = replace(
        pocket,
        feeders=(*((f"f{i}", 1e-3, 48.0) for i in range(n)), ("sure", 0.0, 1.0)),
        feeder_mw=(*(np.full(H, 10.0),) * n, np.zeros(H)),
        back_mw=(np.zeros(H),) * (n + 1),
    )
    assert len(rare_outages._feeder_cuts(pocket, inputs)) == listed


@pytest.mark.parametrize("step, names", [(1.0, ["f and g"]), (0.25, ["f", "g"])])
def test_a_small_store_takes_no_more_than_it_holds(step, names):
    # 5 MW and 1 MWh beside a load of 5 MW, on two feeders of 6 MW.
    inputs = _two_links((6.0, 6.0), (0.0, 0.0))
    inputs = replace(inputs, storage=(_bat("b", 5.0, 1.0),), step_h=np.full(H, step))
    lines = rare_outages._chains(inputs, ())
    assert [line[0] for line in lines] == names


def test_an_outage_of_both_feeders_is_in_every_draw_and_as_likely_as_it_is():
    inputs = _two_links((10.0, 10.0), (0.0, 0.0))
    [(_, _, chain, place, _)] = rare_outages._chains(inputs, ())
    assert chain.q == pytest.approx(2e-6)
    assert 1 / chain.mttr_hours == pytest.approx(1 - (1 - 1 / 48) * (1 - 1 / 24))
    marked, _ = rare_outages._with_certain(inputs, (), place)
    blocks = [("ALL", 0, H)]
    paths, plain = {}, {}
    [cut] = mc._pocket_cuts(marked.pockets, H, 2000, 1, blocks, paths=paths)
    mc._pocket_cuts(inputs.pockets, H, 2000, 1, blocks, paths=plain)
    assert cut.any(axis=0).all()
    # The feeders' own draws stay what they were.
    for now, before in zip(paths["p"], plain["p"]):
        assert np.array_equal(now | cut, before | cut)
    # The chance x the hours is the joint outage's own share of the year.
    chance = rare_outages.touch_probability(chain.q, chain.mttr_hours, H)
    assert chance * cut.sum(axis=0).mean() == pytest.approx(2e-6 * H, rel=0.1)


def test_a_store_drained_behind_its_feeder_is_missing_in_the_hub_later():
    # The hub lacks 1 MW for 480 h, which 500 MWh behind a one-way feeder just
    # spare it. An outage of the feeder (48 h) weeks before takes 240 MWh.
    hours = 1200
    hub = np.full(hours, 10.0)
    hub[700:1180] = 11.0
    pocket = PocketSpec(
        name="crit",
        feeders=(("f", 1e-5, 48.0),),
        load=np.full(hours, 5.0),
        stores=("b",),
        feeder_mw=(np.full(hours, 20.0),),
        back_mw=(np.zeros(hours),),
    )
    inputs = MCInputs(
        units=(CoptUnit(name="a", capacity_mw=15.0, q=0.0, mttr_hours=8.0),),
        residual=hub + 5.0,
        weights=np.ones(hours),
        periods=(("ALL", 0, hours),),
        storage=(_bat("b", 5.0, 500.0),),
        pockets=(pocket,),
    )

    def run(x, _areas, draws):
        return mc.mc_adequacy(x, draws=draws, max_draws=draws, seed=5)

    base = run(inputs, (), 300)
    assert base["lole_hours"] == 0.0
    res = rare_outages.with_rare_outages(base, inputs, run)
    [(*_, place, _)] = [x for x in rare_outages._chains(inputs, ()) if x[0] == "f"]
    marked, _ = rare_outages._with_certain(inputs, (), place)
    chance = rare_outages.touch_probability(1e-5, 48.0, hours)
    truth = chance * mc.simulate(marked, draws=1000, seed=6)[0].mean()
    assert truth > 0.03  # the feeder itself is out 0.012 h
    assert truth < res["lole_ci"][1] < 1.4 * truth


def test_three_hour_steps_charge_a_battery_with_what_the_feeder_has_left():
    """6 MW for a load of 10, 4 and 10 MW, 3 h each. The battery gives its 12 MWh,
    gets back 2 MW for 3 h, and is 6 MWh short of the last 12: 1.5 h without 4 MW."""
    load = np.array([10.0, 4.0, 10.0])
    inputs = MCInputs(
        units=(CoptUnit("gen", 50.0, 0.0, 8.0),),
        residual=np.zeros(3),
        weights=np.full(3, 3.0),
        periods=(("ALL", 0, 3),),
        storage=(_bat("bat", 10.0, 12.0),),
        step_h=np.full(3, 3.0),
        pockets=(
            PocketSpec(
                name="crit",
                feeders=(("f", 0.0, 8.0),),
                load=load,
                stores=("bat",),
                feeder_mw=(np.full(3, 6.0),),
            ),
        ),
    )
    lole, eue = mc.simulate(inputs, draws=2, seed=0)
    assert lole == pytest.approx([1.5, 1.5]) and eue == pytest.approx([6.0, 6.0])
