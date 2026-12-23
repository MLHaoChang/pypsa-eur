# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-36: a battery behind a Link inside the hub charges and gives back no more
than the Link carries. E4-34: what the Links to such a part, or to a
must-stay-on bus, lose comes from the hub.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy import mc, rare_outages
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec
from tests.test_adequacy_feeder_sizes import _second
from tests.test_adequacy_hub_parts import _gen, _held
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)

NIGHT = np.array([i % 24 < 8 for i in range(168)])

H = 48


def _shop(*, at="side", hub_night=60.0, eff=1.0, link=1.0, rate=1e-9):
    """10 MW of load for 8 h a night and a 10 MW battery behind a Link of
    1 MW. The hub's units have 60 MW, its own load is 30 MW by day and
    ``hub_night`` with the must-stay-on bus's 10 MW at night."""
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [59.0, 1.0]
    n.generators.loc[["gen_a", "gen_b"], "outage_rate_value"] = 1e-9
    n.loads_t.p_set["town"] = np.where(NIGHT, hub_night - 10.0, 20.0)
    n.add("Bus", "side", carrier="AC")
    n.add("StorageUnit", "bat", bus="side", p_nom=10.0, max_hours=10.0)
    n.add("Load", "shop", bus=at)
    n.loads_t.p_set["shop"] = np.where(NIGHT, 10.0, 0.0)
    _second(n, "side_link", bus0="island", bus1="side", p_nom=link, rate=rate)
    n.links.at["side_link", "p_min_pu"] = -1.0
    n.links.at["side_link", "efficiency"] = eff
    return n


@pytest.mark.parametrize(
    "kw, hours, short",
    [
        # The hub has nothing to spare at night: 16 h x 1 MW of the 80 MWh. They
        # carry the first hour alone, without the Link, and a part of the next.
        ({}, 7, 80.0 - 16.0),
        # It has: 1 MW more in each of the 8 hours. The battery's 16 MWh carry
        # the other 9 MW for one hour and a part of the next.
        ({"hub_night": 50.0}, 7, 80.0 - 24.0),
        # The load in the hub: the battery gives back 1 MW.
        ({"at": "island"}, 8, 80.0 - 8.0),
        # 20 % lost on the way in: 12.8 MWh for the 16 the hub gives, 9.2 + 0.8
        # of them in the first hour. In the other seven the hub lacks the 1 MW
        # that brings 0.8 there: 7 x (9.2 + 1) less the 2.8 left.
        ({"eff": 0.8}, 7, 7 * 10.2 - 2.8),
        # A Link for all of it.
        ({"link": 20.0}, 0, 0.0),
    ],
)
def test_a_battery_behind_a_small_link_worked_out_by_hand(kw, hours, short):
    _, payload, note = _held(_shop(**kw))
    assert payload["mc_lole_h"] == pytest.approx(hours * 365, rel=1e-4, abs=0.05)
    assert payload["eue_mwh"] == pytest.approx(short * 365, rel=1e-4, abs=0.5)
    assert payload["verdict"] == ("fail" if hours else "pass"), note


def test_a_link_that_is_out_carries_nothing():
    # Out one hour in five, for two days at a time: more nights without.
    ways, payload, _ = _held(_shop(rate=0.2))
    assert ways == {} and payload["mc_lole_h"] > 7 * 365 * 0.9
    assert payload["eue_mwh"] > (64.0 + 0.1 * 16.0) * 365


def test_the_part_is_named_and_no_longer_not_checked():
    _, payload, note = _held(_shop(link=2.0))
    parts = payload["critical_parts"]
    assert parts["simulated"] == [{"buses": ["side"], "links": ["side_link"]}]
    assert parts["not_checked"] is None
    assert (
        "The storage at “side” is simulated with what “side_link” can carry"
        in payload["critical_feeder_note"]
    )


def test_nothing_changes_where_nothing_charges_slowly(monkeypatch):
    from services.adequacy import hub_parts

    n = _shop(link=20.0)
    new = _run(n, _pack()).sections["certification"].payload
    monkeypatch.setattr(hub_parts, "_apart", None)  # is not even asked
    old = _run(n, _pack()).sections["certification"].payload
    assert new == old and "simulated" not in (new.get("critical_parts") or {})


# ── what stays "not checked" ────────────────────────────────────────────────


def _unchecked(n):
    ways, payload, note = _held(n)
    assert ways == {} and payload["verdict"] != "pass"
    return payload["critical_parts"]


def test_a_part_the_hub_is_connected_through_is_not_simulated():
    n = _shop()
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "hut", bus="far", p_set=0.5)
    _second(n, "far_link", bus0="side", bus1="far", p_nom=1.0, rate=1e-9)
    assert "the batteries at “side” can be emptier" in _unchecked(n)["not_checked"]


def test_two_parts_with_a_link_between_them_are_not_both_simulated():
    # The Link has one outage and one size: it cannot stand in two places.
    n = _shop()
    n.add("Bus", "yard", carrier="AC")
    n.add("StorageUnit", "bat2", bus="yard", p_nom=10.0, max_hours=10.0)
    _second(n, "yard_link", bus0="island", bus1="yard", p_nom=1.0, rate=1e-9)
    _second(n, "tie", bus0="side", bus1="yard", p_nom=1.0, rate=1e-9)
    assert _unchecked(n)["not_checked"]


def test_links_that_can_fail_together_are_not_simulated_one_by_one():
    n = _shop()
    _second(n, "other", bus0="island", bus1="side", p_nom=1.0, rate=1e-9)
    n.links["common_mode_mttr_hours"] = 8.0
    n.links["common_mode_rate"] = [
        1e-9 if x in ("side_link", "other") else 0.0 for x in n.links.index
    ]
    _unchecked(n)
    # One Link with such a rate has nothing to fail with.
    n.links.at["other", "common_mode_rate"] = 0.0
    _, payload, _ = _held(n)
    [row] = payload["critical_parts"]["simulated"]
    assert row["links"] == ["other", "side_link"]


def test_a_link_without_outage_data_carries_nothing_to_a_part():
    n = _shop()
    _second(n, "other", bus0="island", bus1="side", p_nom=1.0, rate=1e-9)
    n.links.at["other", "outage_rate_value"] = np.nan
    _, payload, _ = _held(n)
    [row] = payload["critical_parts"]["simulated"]
    assert row["links"] == ["side_link"]
    assert payload["eue_mwh"] >= 64.0 * 365 * (1 - 1e-4)


# ── a part that supplies the hub ────────────────────────────────────────────


def _plant(bus, *, town=60.0, hub=57.0, plant=5.0, rate=1e-3):
    """8 h a night the hub lacks ``town - hub`` MW, which a plant behind its own
    one-way Link sends; the Link is out for 500 h at a time. A small battery
    there charges with little."""
    n = _hub_with_one_critical_feeder(feeder_rate=1e-9)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [hub - 1.0, 1.0]
    n.generators.loc[["gen_a", "gen_b"], "outage_rate_value"] = 1e-9
    n.loads_t.p_set["town"] = np.where(NIGHT, town - 10.0, 5.0)
    n.add("Bus", bus, carrier="AC")
    _gen(n, "plant", bus, plant)
    n.add("StorageUnit", "bat", bus=bus, p_nom=plant + 3.0, max_hours=1.0)
    _second(n, "plant_link", bus0=bus, bus1="island", p_nom=plant, rate=rate)
    n.links.at["plant_link", "mttr_hours"] = 500.0
    return n


@pytest.mark.parametrize("bus", ["aplant", "zplant"])
def test_a_rare_outage_of_the_link_to_a_plant_counts_for_the_hub(bus):
    # 1e-3 of the 2,920 night hours: 2.92 h, which 200 draws hardly hold. The
    # name of the bus changes nothing.
    n = _plant(bus)
    _, payload, note = _held(n, target=2.0)
    assert payload["critical_parts"]["simulated"][0]["buses"] == [bus]
    assert payload["lole_ci"][1] > 2.92 * 0.95
    assert payload["verdict"] == "inconclusive" and "“plant_link”" in note
    assert _held(n, target=6.0)[1]["verdict"] == "pass"


def _renamed(n, names: dict, *, reverse: bool):
    """The same site with other bus and Link names, listed the other way round."""
    out = n.copy()
    out.buses = out.buses.rename(index=names["buses"])
    out.links = out.links.rename(index=names["links"])
    for table, ends in (
        ("generators", ["bus"]),
        ("loads", ["bus"]),
        ("storage_units", ["bus"]),
        ("links", ["bus0", "bus1"]),
    ):
        df = getattr(out, table)
        for end in ends:
            df[end] = df[end].replace(names["buses"])
    if reverse:
        for table in ("buses", "links", "generators", "storage_units"):
            setattr(out, table, getattr(out, table).iloc[::-1])
    return out


@pytest.mark.parametrize("site", ["plant", "shop"])
def test_other_names_and_another_order_give_the_same_figures(site):
    # The Links are never out here, so no draw hangs on their streams' names.
    n = _plant("side", rate=1e-9) if site == "plant" else _shop()
    link = "plant_link" if site == "plant" else "side_link"
    keep = ("mc_lole_h", "eue_mwh", "verdict", "critical_pocket_bound_h_per_year")
    first = _held(n)[1]
    for side, hub, wire, reverse in (("a", "z", "z1", False), ("z", "a", "a1", True)):
        names = {"buses": {"side": side, "island": hub}, "links": {link: wire}}
        again = _held(_renamed(n, names, reverse=reverse))[1]
        assert again["critical_parts"]["simulated"] == [
            {"buses": [side], "links": [wire]}
        ]
        for key in keep:
            same = first.get(key)
            if isinstance(same, float):
                same = pytest.approx(same, rel=1e-9)
            assert again.get(key) == same, key
        assert again["lole_ci"] == pytest.approx(first["lole_ci"], rel=1e-6)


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


# ── the simulation itself ───────────────────────────────────────────────────


def _part(name, *, link=1.0, eff=1.0, load=0.0, stores=(), extra=None):
    full = np.full(H, 1.0)
    return PocketSpec(
        name=name,
        feeders=((f"link_{name}", 0.0, 1.0),),
        load=full * load,
        stores=tuple(stores),
        feeder_mw=(full * link * eff,),
        back_mw=(full * link,),
        back_eff=(full * eff,),
        in_eff=(full * eff,) if eff < 1.0 else (),
        extra=None if extra is None else full * extra,
    )


def _run_once(parts, stores, residual, supply=10.0, step=None, soc=1.0):
    inputs = MCInputs(
        units=(CoptUnit(name="g", capacity_mw=supply, q=0.0, mttr_hours=1.0),),
        residual=np.asarray(residual, dtype=float),
        weights=np.full(H, step or 1.0),
        periods=(("ALL", 0, H),),
        storage=tuple(stores),
        pockets=tuple(parts),
        step_h=None if step is None else np.full(H, step),
    )
    sizes: dict = {}
    end: dict = {}
    [(lole, eue)] = mc._run_blocks(
        inputs, draws=1, seed=0, initial_soc_frac=soc, end=end, sizes=sizes
    ).values()
    return float(lole[0]), float(eue[0]), end["ALL"][0]


def _bat(name, p=5.0, e=20.0):
    return StorageSpec(name, p, e, 1.0, 1.0)


@pytest.mark.parametrize("step", [None, 1.0])
def test_the_load_behind_a_link_with_losses_takes_more_from_the_hub(step):
    # 8 MW behind a Link that loses a fifth: 10 MW, all the hub has.
    part = _part("p", link=20.0, eff=0.8, load=8.0)
    assert _run_once([part], [], np.full(H, 8.0), 10.0, step)[:2] == (0.0, 0.0)
    lole, eue, _ = _run_once([part], [], np.full(H, 8.0), 9.0, step)
    assert (lole, eue) == (H, pytest.approx(H * 1.0))


def test_a_battery_that_feeds_its_own_load_spares_the_hub_the_losses():
    # Nothing in the hub: 40 MWh behind the Link carry 5 MW for 8 hours, in
    # which nothing crosses it.
    part = _part("p", link=20.0, eff=0.8, load=5.0, stores=["b"])
    lole, eue, _ = _run_once([part], [_bat("b", 5.0, 40.0)], np.full(H, 5.0), 0.0)
    assert lole == H - 8


def test_charging_through_a_link_with_losses():
    # 2 MW to spare for 48 h arrive as 1.6 MW.
    part = _part("p", link=20.0, eff=0.8, stores=["b"])
    *_, soc = _run_once([part], [_bat("b", 5.0, 500.0)], np.full(H, 8.0), soc=0.0)
    assert soc == pytest.approx([48 * 1.6])
    # With 1 MW of its own without outages and 1 MW of the hub's: 1.8 MW at
    # most. What goes back and forth counts with the losses of one way.
    part = _part("p", link=20.0, eff=0.8, stores=["b"], extra=1.0)
    *_, soc = _run_once([part], [_bat("b", 5.0, 500.0)], np.full(H, 8.0), 10.0, soc=0.0)
    assert 48 * 1.6 <= soc[0] <= 48 * 1.8


@pytest.mark.parametrize("eff", [1.0, 0.8])
def test_the_order_of_the_parts_does_not_matter(eff):
    # Two parts with a load and a battery each, the hub too small by day.
    a = _part("a", link=3.0, eff=eff, load=2.0, stores=["x"])
    b = _part("b", link=2.0, eff=eff, load=1.0, stores=["y"])
    stores = [_bat("x", 4.0, 12.0), _bat("y", 6.0, 9.0), _bat("hub", 1.0, 5.0)]
    residual = np.where(np.arange(H) % 24 < 12, 6.0, 13.0)
    one = _run_once([a, b], stores, residual)
    two = _run_once([b, a], stores, residual)
    assert one[0] == two[0] > 0
    assert one[1] == pytest.approx(two[1]) and one[2] == pytest.approx(two[2])


def test_the_surplus_goes_to_the_emptiest_store_wherever_it_stands():
    # 3 MW to spare; both parts have room, the hub's own battery is fullest.
    a, b = _part("a", link=5.0, stores=["x"]), _part("b", link=1.0, stores=["y"])
    stores = [_bat("x", 5.0, 100.0), _bat("y", 5.0, 100.0), _bat("hub", 5.0, 100.0)]
    residual = np.full(H, 10.0)
    residual[0] = 7.0
    *_, soc = _run_once([a, b], stores, residual, soc=0.0)
    assert sum(soc) == pytest.approx(3.0) and soc[1] <= 1.0


def test_one_link_has_one_outage_for_both_ways():
    spec = replace(_part("p", link=4.0), feeders=(("l", 0.3, 10.0),))
    run = mc._PocketRun.sample((spec,), (), H, 200, 1, periods=(("ALL", 0, H),))[1]
    for h in range(H):
        assert np.array_equal(run._carried(0, h) > 0, run._back(0, h)[0] > 0)


# ── must-stay-on buses (E4-34) ──────────────────────────────────────────────


def test_the_feeder_of_a_must_stay_on_bus_takes_its_losses_from_the_hub():
    # 10 MW behind a feeder of 80 %: 12.5 MW, 2.5 more than its load, in every
    # hour in which the feeder is in.
    p = cf.Pocket(
        buses=["crit"],
        feeders=["f", "g"],
        u=0.0,
        load=np.array([10.0, 10.0, 0.0]),
        feeder_mw={"f": np.full(3, 20.0), "g": np.array([0.0, np.inf, 0.0])},
        arrives={"f": np.full(3, 0.8), "g": np.ones(3)},
    )
    # The second hour: a feeder without a size and without losses takes it all.
    assert cf.feeder_losses([p]) == pytest.approx([2.5, 0.0, 0.0], abs=1e-9)
    p.sampled = True  # then the simulation has it
    assert np.all(cf.feeder_losses([p]) == 0.0)


def test_a_site_whose_hub_only_just_carries_the_feeder_without_its_losses():
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [60.0, 1.0]
    n.generators.loc[["gen_a", "gen_b"], "outage_rate_value"] = 1e-9
    assert _held(n)[1]["verdict"] == "pass"
    n.links.at["crit_feeder", "efficiency"] = 0.8
    _, payload, _ = _held(n)
    assert payload["mc_lole_h"] == pytest.approx(8760.0, rel=1e-3)
