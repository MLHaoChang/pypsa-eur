# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What a rare outage of a must-stay-on bus's feeders costs the rest of the hub
(E4-37): the smallest sets of them that count, and batteries drained meanwhile."""

from __future__ import annotations

import itertools
from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import critical_feeders as cf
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
        ((10.0, 9.0), (0.0, 0.0), {}, ["f", "f and g"]),
        ((9.0, 9.0), (0.0, 0.0), {}, ["f", "g", "f and g"]),
        ((10.0, 10.0), (5.0, 5.0), {}, ["f and g"]),
        ((10.0, 10.0), (5.0, 0.0), {}, ["f", "f and g"]),
        ((10.0, 10.0), (3.0, 0.0), {}, ["f", "f and g"]),
        # Unlike losses: the one that loses more is no full stand-in.
        (
            (10.0, 10.0),
            (5.0, 5.0),
            {"back_eff": (np.full(H, 0.9), np.ones(H))},
            ["g", "f and g"],
        ),
    ],
)
def test_a_feeder_beside_one_as_large_counts_only_with_it(into, back, kw, names):
    inputs = _two_links(into, back, **kw)
    lines = rare_outages._chains(inputs, ())
    assert [line[0] for line in lines] == names


@pytest.mark.parametrize(
    "eff, names", [(1.0, ["f", "g", "f and g"]), (0.5, ["f and g"])]
)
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
    # Both together cost more than either alone, in every hour.
    assert np.array_equal(cuts[2][1], np.where(half > 0, 10.0, 5.0))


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


@pytest.mark.parametrize(
    "step, names", [(1.0, ["f and g"]), (0.25, ["f", "g", "f and g"])]
)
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
    # The feeder's own line; ``joint_line`` comes on top (E4-39).
    res = rare_outages._with_lines(base, inputs, run)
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


def test_a_set_that_costs_no_more_than_one_of_it_is_not_listed():
    # "f" is the only way out and in; "g" carries nothing.
    inputs = _two_links((10.0, 0.0), (5.0, 0.0))
    [(some, lost)] = rare_outages._feeder_cuts(inputs.pockets[0], inputs)
    assert some == (0,) and (lost == 10.0).all()


def test_what_the_hub_gets_over_links_with_unlike_losses():
    """4 MW sent over 3 MW at 0.8 and 2 MW at 0.5; what comes in has no loss."""
    inputs = _two_links(
        (20.0, 20.0), (3.0, 2.0), back_eff=(np.full(H, 0.8), np.full(H, 0.5))
    )
    inputs = replace(inputs, storage=(_bat("b", 4.0, 20.0),))
    cuts = rare_outages._feeder_cuts(inputs.pockets[0], inputs)
    got = {some: float(lost[0]) for some, lost in cuts}
    # Both: 3 x 0.8 + 1 x 0.5 = 2.9; "g" alone 1.0, "f" alone 2.4. Both out: the
    # 9 MW of load and charging.
    assert got == pytest.approx({(0,): 1.9, (1,): 0.5, (0, 1): 9.0})


def test_what_the_hub_loses_more_over_the_feeders_that_are_left():
    """10 MW of load and charging. Over both feeders the hub gives 1.625 MW per MW, so 6.25 MW are lost; over "g" alone
    10 MW, over "f" alone 2.5 MW. So "f" out costs the hub 3.75 MW, and "g" out nothing."""
    share = (np.full(H, 0.8), np.full(H, 0.5))

    def costs(**kw):
        inputs = _two_links((10.0, kw.pop("g", 10.0)), (0.0, 0.0), in_eff=share)
        cuts = rare_outages._feeder_cuts(inputs.pockets[0], inputs)
        return {some: float(lost[0]) for some, lost in cuts}

    assert costs() == pytest.approx({(0,): 3.75, (0, 1): 10.0})
    # "g" of 4 MW: 6 MW no longer arrive, and what is lost on the way is less.
    assert costs(g=4.0) == pytest.approx({(0,): 6.0, (0, 1): 10.0})


@pytest.mark.parametrize("eff", [None, (0.99, 0.98, 0.97)])
def test_two_feeders_out_count_though_one_alone_costs_something(eff):
    """Second pass (18) on #3270: 60 MW behind three feeders of 20 MW for 50 MW with
    20 MW of its own. One out is fine and drawn often; two out leave 10 MW short,
    2.61 h/yr, and most runs hold none of it."""
    hours = 8760
    pocket = PocketSpec(
        name="p",
        feeders=tuple((f, 0.01, 3000.0) for f in "fgh"),
        load=np.full(hours, 10.0),
        units=("big",),
        feeder_mw=(np.full(hours, 20.0),) * 3,
        back_mw=(np.full(hours, 20.0),) * 3,
        back_eff=() if eff is None else tuple(np.full(hours, x) for x in eff),
    )
    inputs = MCInputs(
        units=(
            CoptUnit(name="big", capacity_mw=60.0, q=0.0, mttr_hours=8.0),
            CoptUnit(name="own", capacity_mw=20.0, q=0.0, mttr_hours=8.0),
        ),
        residual=np.full(hours, 60.0),
        weights=np.ones(hours),
        periods=(("ALL", 0, hours),),
        pockets=(pocket,),
    )
    blind = 0
    for seed in range(1, 7):
        res = mc.mc_adequacy(inputs, draws=500, max_draws=500, seed=seed)
        out = rare_outages.against_goal(res, inputs, 2.0, seed=seed)
        blind += res["lole_ci"][1] < 2.0
        assert out["lole_ci"][1] > 2.0
    assert blind


def test_the_outage_of_a_link_that_only_leads_out_has_a_line():
    inputs = _two_links((20.0, 20.0), (0.0, 0.0))
    [pocket] = inputs.pockets
    pocket = replace(
        pocket, outlets=(("o", 1e-3, 48.0),), back_mw=(*pocket.back_mw, np.full(H, 5.0))
    )
    lines = list(rare_outages._chains(replace(inputs, pockets=(pocket,)), ()))
    assert [x[0] for x in lines] == ["o", "f and g"]
    assert lines[0][3] == ("pockets", 0, (("o",), 1e-3, 48.0))


@pytest.mark.parametrize(
    "step, names", [(1.0, ["f", "g", "f and g"]), (4.0, ["f and g"])]
)
def test_a_store_sends_what_it_holds_over_the_whole_step(step, names):
    # 5 MW and 12 MWh: 5 MW for an hour, 3 MW for four. 3.5 MW a way out.
    inputs = _two_links((20.0, 20.0), (3.5, 3.5))
    inputs = replace(inputs, storage=(_bat("b", 5.0, 12.0),), step_h=np.full(H, step))
    assert [x[0] for x in rare_outages._chains(inputs, ())] == names


def test_a_loss_one_way_does_not_hide_what_two_cost_the_other_way():
    """The gatekeeper (14) on #3270: "f" alone costs 13 MW inward, which the hub does
    not miss; "f" and "o" cost 10 MW on the way back, and it is 5 MW short."""
    hours = 8760

    def flat(mw):
        return np.full(hours, mw)

    pocket = PocketSpec(
        name="p",
        feeders=(("f", 0.04, 3000.0),),
        outlets=(("o", 0.01, 3000.0),),
        load=flat(8.0),
        units=("big",),
        stores=("b",),
        feeder_mw=(flat(20.0),),
        back_mw=(flat(5.0), flat(5.0)),
    )
    inputs = MCInputs(
        units=(
            CoptUnit(name="big", capacity_mw=18.0, q=0.0, mttr_hours=8.0),
            CoptUnit(name="own", capacity_mw=20.0, q=0.0, mttr_hours=8.0),
        ),
        residual=flat(33.0),
        weights=np.ones(hours),
        periods=(("ALL", 0, hours),),
        storage=(_bat("b", 5.0, 5.0),),
        pockets=(pocket,),
    )
    cuts = {some: lost[0] for some, lost in rare_outages._feeder_cuts(pocket, inputs)}
    assert cuts == {(0,): 13.0, (1,): 5.0, (0, 1): 10.0}
    empty = 0
    for seed in range(12):
        res = mc.mc_adequacy(inputs, draws=500, max_draws=500, seed=seed)
        out = rare_outages.against_goal(res, inputs, 2.0, seed=seed)
        empty += res["lole_ci"][1] == 0.0
        assert out["lole_ci"][1] > 3.5
    assert empty


def test_the_sets_are_those_that_cost_more_than_every_smaller_one():
    """Random buses against the definition itself, each way for itself."""
    rng = np.random.default_rng(7)
    for _ in range(60):
        n, extra = int(rng.integers(1, 4)), int(rng.integers(0, 3))
        size = rng.choice([0.0, 5.0, 10.0, 20.0], (2, n + extra))
        lossy = rng.random() < 0.5
        eff = rng.choice([0.8, 0.9, 1.0], n + extra) if lossy else np.ones(n + extra)
        base = _two_links((1.0, 1.0), (1.0, 1.0))
        pocket = replace(
            base.pockets[0],
            feeders=tuple((f"f{i}", 0.01, 48.0) for i in range(n)),
            outlets=tuple((f"o{i}", 0.01, 48.0) for i in range(extra)),
            feeder_mw=tuple(np.full(H, x) for x in size[0, :n]),
            back_mw=tuple(np.full(H, x) for x in size[1]),
            back_eff=tuple(np.full(H, x) for x in eff) if lossy else (),
        )
        store = _bat("b", float(rng.choice([5.0, 12.0])), 100.0)
        inputs = replace(base, pockets=(pocket,), storage=(store,))

        def through(names):
            back, sent = 0.0, store.p_nom_mw
            for j in sorted(names, key=lambda j: -eff[j]):
                mw = min(sent, size[1, j])
                back, sent = back + mw * eff[j], sent - mw
            into = sum(size[0, j] for j in names if j < n)
            return np.array([back, min(into, 5.0 + store.p_nom_mw)])

        every = range(n + extra)
        cost = {
            some: through(every) - through([j for j in every if j not in some])
            for k in range(n + extra + 1)
            for some in itertools.combinations(every, k)
        }
        want = {
            some
            for some, lost in cost.items()
            if some
            and any(
                all(
                    lost[w] > less[w] + 1e-6
                    for x, less in cost.items()
                    if set(x) < set(some)
                )
                for w in (0, 1)
            )
        }
        assert {x for x, _ in rare_outages._feeder_cuts(pocket, inputs)} == want


def _pocket(**kw):
    kw = {"buses": ["p"], "feeders": ["f", "g"], "u": 1e-4, **kw}
    return cf.Pocket(load=np.full(H, 5.0), **kw)


def test_what_a_line_holds_is_not_added_again():
    """Two periods; the line of "f" stands in the second only. It holds what the bus lacks without "f", not what it
    lacks without both."""
    lines = {"p": [(frozenset({"f"}), (False, True))]}
    states = [("f",), ("g",), ("f", "g")]
    pocket = _pocket(feeder_mw={"f": flat, "g": flat}, only_out=states)
    assert cf._without_lines([pocket], lines, 0) == [pocket]
    [left] = cf._without_lines([pocket], lines, 1)
    assert left.only_out == [("g",), ("f", "g")]
    # Without sizes the bus is cut off with both out only.
    plain = _pocket()
    assert cf._without_lines([plain], lines, 1) == [plain]
    both = {"p": [(frozenset({"g", "f"}), (True, True))]}
    assert cf._without_lines([plain], both, 1) == []
    # A line of an outlet says nothing of the feeders alone.
    other = {"p": [(frozenset({"o"}), (True, True))]}
    assert cf._without_lines([_pocket()], other, 1) != []
    # Sizes, but no list of the combinations: it stays.
    whole = _pocket(feeder_mw={"f": flat, "g": flat})
    assert cf._without_lines([whole], lines, 1) == [whole]


def test_the_lines_of_a_pocket_with_the_periods_they_stand_in():
    inputs = _two_links((10.0, 10.0), (0.0, 0.0))
    inputs = replace(inputs, periods=((2030, 0, 24), (2040, 24, H)))
    both = frozenset({"f", "g"})
    assert rare_outages.lines_of_pockets(inputs, 500) == {"p": [(both, (True, True))]}
    # Load and battery in the second period only.
    late = replace(
        inputs,
        storage=(replace(_bat("b"), capacity_series=late_mw),),
        pockets=(replace(inputs.pockets[0], load=late_mw),),
    )
    assert rare_outages.lines_of_pockets(late, 500) == {"p": [(both, (False, True))]}
    bare = replace(inputs, pockets=(replace(inputs.pockets[0], stores=()),))
    assert rare_outages.lines_of_pockets(bare, 500) == {}


flat = np.full(H, 10.0)
late_mw = np.where(np.arange(H) < H // 2, 0.0, 5.0)
