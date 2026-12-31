# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which units go on which section of a switchboard (issue 37, step 2)."""

import dataclasses
import itertools
import math

import numpy as np
import pytest

from services.adequacy import board_faults as bf
from services.adequacy import board_split as bs
from services.adequacy.copt import CoptUnit
from services.integrated_design.known_effects import BAD_END
from tests.test_adequacy_board_faults import COOLING, OFFICES, data_centre, templates

RATES = bf.Rates(650.0, trip_hours=0.27, load_breaker_hours=0.80)
SUN = np.array([0.0, 0.0, 4.0, 2.0])
#: Load less sun, MW, and how many hours each stands for.
RESIDUAL, WEIGHTS = np.array([44.0, 49.0, 49.0, 46.0]), np.array([1.0, 2.0, 1.0, 4.0])


def site(engines=6, q=0.05, feeders=1, sun=True):
    """A grid connection of 40 MW, engines of 10 MW, the sun, and one load with a feeder from each section."""
    names = [f"engine_{k}" for k in range(engines)]
    on = ["grid", *names, *(["sun"] if sun else []), "load"]
    on += [f"feeder_{k}" for k in range(feeders)]
    connections = [bf.Connection(x, "main") for x in on]
    connections += [bf.Connection(f"feeder_{k}", "far") for k in range(feeders)]
    layout = bf.Layout(
        {"main": ("main",), "far": ("far",)},
        (*connections, bf.Connection("far load", "far")),
        frozenset({"grid", *names, *(["sun"] if sun else [])}),
        frozenset({"load", "far load"}),
    )
    units = {x: CoptUnit(x, 10.0, q) for x in names} | {
        "grid": CoptUnit("grid", 40.0, 0.0)
    }
    supply = bs.Supply(units, RESIDUAL, {"sun": SUN} if sun else {}, WEIGHTS)
    return layout, supply


def beside_the_grid(found):
    pair = found.layout.boards["main"]
    (section,) = [s for s in pair if "grid" in found.layout.on(s)]
    return set(found.layout.on(section))


def test_the_share_of_a_section_fault_is_exact():
    _, supply = site()
    none_out = 0.95**5
    # Without the grid, the sun and one engine: 50 MW if all five run, and 53 MW needed in the third hour.
    short = [1 - none_out, 1 - none_out, 1.0, 1 - none_out]
    expected = np.dot(short, WEIGHTS) / WEIGHTS.sum()
    assert supply.short_share({"grid", "sun", "engine_0"}) == pytest.approx(expected)
    # With the sun left, the third hour needs 49 MW like the second.
    assert supply.short_share({"grid", "engine_0"}) == pytest.approx(1 - none_out)
    assert supply.short_share(()) < 1e-6


def test_the_grid_connection_carries_no_more_than_its_rating():
    """By hand (issue 38): 40 MW out 18.4 h a year, a load of 45 MW, two engines of 10 MW each out 10 %."""
    units = {
        "grid": CoptUnit("grid", 40.0, 18.4 / 8760),
        "a": CoptUnit("a", 10.0, 0.1),
        "b": CoptUnit("b", 10.0, 0.1),
    }
    supply = bs.Supply(units, np.full(4, 45.0), {}, WEIGHTS)
    assert supply.short_share(()) * 8760 == pytest.approx(105.8, abs=0.05)
    assert supply.short_share({"a", "b"}) == pytest.approx(1.0)


def test_a_unit_that_follows_the_weather_counts_with_its_output():
    _, supply = site(engines=0, sun=False)
    wind = CoptUnit("wind", 20.0, 0.1, profile=np.array([1.0, 0.2, 1.0, 1.0]))
    supply = dataclasses.replace(supply, units={**supply.units, "wind": wind})
    short = [0.1, 1.0, 0.1, 0.1]
    assert supply.short_share(()) == pytest.approx(np.dot(short, WEIGHTS) / 8)


def test_one_engine_beside_the_grid_beats_three_and_three():
    layout, supply = site(feeders=2)
    found = bs.best_split(layout, "main", supply, second_feeds={"load"}, rates=RATES)
    assert found.all_tried
    assert sum(x.startswith("engine") for x in beside_the_grid(found)) == 1
    held = {f"engine_{k}": int(k > 2) for k in range(6)} | {"grid": 0}
    even = bs.best_split(
        layout, "main", supply, second_feeds={"load"}, rates=RATES, fixed=held
    )
    # Three engines never carry the load, so every hour of the grid's section counts.
    section = next(s for s, x in even.shares.items() if "grid" in even.layout.on(s))
    assert even.shares[section] == pytest.approx(1.0)
    assert even.hours > found.hours + 0.3


@pytest.mark.parametrize("seed", range(6))
def test_no_split_of_a_small_site_is_better_than_the_one_found(seed):
    """Against every split there is, with unequal units, three sources that follow the weather and three loads: a pair that is
    wrongly taken as equal shows nothing, since the sections can be swapped."""
    rng = np.random.default_rng(seed)
    sizes = {"e0": 30.0, "e1": 10.0, "e2": 10.0, "e3": 20.0, "e4": 15.0, "e5": 10.0}
    order = [*sizes, "sun", "wind", "river", "homes", "works", "pumps"]
    rng.shuffle(order)
    layout = bf.Layout(
        {"main": ("main",)},
        tuple(bf.Connection(x, "main") for x in order),
        frozenset({*sizes, "sun", "wind", "river"}),
        frozenset({"homes", "works", "pumps"}),
    )
    units = {x: CoptUnit(x, mw, 0.05 if mw > 10 else 0.2) for x, mw in sizes.items()}
    units["e5"] = CoptUnit("e5", 10.0, 0.4)
    out = {"sun": rng.uniform(0, 8, 4), "wind": rng.uniform(5, 25, 4)}
    out["river"] = rng.uniform(0, 12, 4)
    load = rng.uniform(5, 50, 4)
    if seed % 2:  # the same three with outages of their own
        load = load + sum(out.values())
        units |= {x: CoptUnit(x, 1.0, 0.1, profile=v) for x, v in out.items()}
        out = {}
    supply = bs.Supply(units, load, out, WEIGHTS)
    feeds = [set(), {"homes"}, {"homes", "works", "pumps"}][seed % 3]
    found = bs.best_split(layout, "main", supply, second_feeds=feeds, rates=RATES)
    every = []
    for k in range(1, len(order)):
        for second in itertools.combinations(order, k):
            two = bf.in_two(layout, "main", second, feeds)
            shares = {
                s: supply.short_share(set(two.on(s)) & layout.sources)
                for s in two.boards["main"]
            }
            every.append(bf.hours_of(bf.board_faults(two, RATES, shares)))
    assert found.hours == pytest.approx(min(every), abs=1e-9)


def test_at_a_tie_the_more_balanced_split_is_taken():
    layout, supply = site(engines=4, feeders=2, sun=False)
    supply = dataclasses.replace(supply, residual=np.zeros(4))
    found = bs.best_split(layout, "main", supply, second_feeds={"load"}, rates=RATES)
    a, b = (len(found.layout.on(s)) for s in found.layout.boards["main"])
    assert abs(a - b) <= 1


def test_feeders_to_the_same_place_end_on_different_sections():
    layout, supply = site(feeders=2)
    found = bs.best_split(layout, "main", supply, second_feeds={"load"}, rates=RATES)
    for s in found.layout.boards["main"]:
        assert sum(x.startswith("feeder") for x in found.layout.on(s)) == 1


def test_an_element_that_is_held_stays():
    layout, supply = site(feeders=2)
    held = {"engine_0": 1, "engine_1": 0, "sun": 1}
    found = bs.best_split(layout, "main", supply, rates=RATES, fixed=held)
    first, second = found.layout.boards["main"]
    assert {"engine_0", "sun"} <= set(found.layout.on(second))
    assert "engine_1" in found.layout.on(first)
    with pytest.raises(bf.LayoutError, match="is not on main"):
        bs.best_split(layout, "main", supply, fixed={"far load": 1}, rates=RATES)


def test_a_search_that_stops_early_says_so():
    layout, supply = site()
    found = bs.best_split(layout, "main", supply, rates=RATES, most=10)
    assert not found.all_tried


def test_names_change_nothing():
    layout, supply = site(feeders=2)
    new = {
        x: f"z{k}"
        for k, x in enumerate(sorted({c.element for c in layout.connections}))
    }
    renamed = dataclasses.replace(
        layout,
        connections=tuple(
            bf.Connection(new[c.element], c.section) for c in layout.connections
        ),
        sources=frozenset(new[x] for x in layout.sources),
        loads=frozenset(new[x] for x in layout.loads),
    )
    other = dataclasses.replace(
        supply,
        units={new[x]: u for x, u in supply.units.items()},
        must_take={new[x]: v for x, v in supply.must_take.items()},
    )
    a = bs.best_split(layout, "main", supply, rates=RATES)
    b = bs.best_split(renamed, "main", other, rates=RATES)
    assert a.hours == pytest.approx(b.hours, abs=1e-12)


def test_a_board_with_one_infeed_is_refused():
    layout, supply = site()
    with pytest.raises(bf.LayoutError, match="fewer than two infeeds"):
        bs.best_split(layout, "far", supply, rates=RATES)


def test_engines_that_differ_only_in_their_outages_are_not_equal():
    layout, supply = site(engines=3, sun=False)
    units = {**supply.units, "engine_1": CoptUnit("engine_1", 10.0, 0.4)}
    supply = dataclasses.replace(supply, units=units)
    groups = bs._groups(layout, "main", supply, set(), {})
    assert ["engine_0", "engine_2"] in groups and ["engine_1"] in groups


def test_a_plant_on_a_board_that_stays_fed_is_not_lost():
    layout, supply = site(feeders=1, sun=False)
    layout = dataclasses.replace(
        layout,
        connections=(*layout.connections, bf.Connection("sun", "far")),
        sources=layout.sources | {"sun"},
    )
    supply = dataclasses.replace(supply, must_take={"sun": SUN})
    held = {"grid": 0, "engine_0": 0, "feeder_0": 1, "load": 1}
    held |= {f"engine_{k}": 1 for k in range(1, 6)}
    found = bs.best_split(layout, "main", supply, rates=RATES, fixed=held)
    without = supply.short_share({"grid", "engine_0"})
    assert found.shares["main"] == pytest.approx(without)
    assert without < supply.short_share({"grid", "engine_0", "sun"})


def two_circuits(**kw):
    """Two circuits of 40 MW, out 10 and 20 %, one engine of 10 MW out 10 %, and a load of 45 MW."""
    units = {
        "c1": CoptUnit("c1", 40.0, 0.1),
        "c2": CoptUnit("c2", 40.0, 0.2),
        "engine": CoptUnit("engine", 10.0, 0.1),
    }
    limits = (bs.SharedLimit(frozenset({"c1", "c2"}), 40.0, **kw),)
    return bs.Supply(units, np.full(4, 45.0), {}, WEIGHTS, limits)


def test_two_circuits_give_no_more_than_their_connection():
    supply = two_circuits()
    # One circuit and the engine carry the load; both circuits without the engine do not.
    assert supply.short_share(()) == pytest.approx(1 - 0.98 * 0.9)
    assert supply.short_share({"c1"}) == pytest.approx(1 - 0.8 * 0.9)
    assert supply.short_share({"engine"}) == pytest.approx(1.0)
    assert supply.short_share({"c1", "c2"}) == pytest.approx(1.0)
    free = dataclasses.replace(supply, limits=())
    assert free.short_share({"engine"}) == pytest.approx(1 - 0.9 * 0.8)


def test_one_cause_takes_both_circuits():
    supply = two_circuits(q=0.05)
    assert supply.short_share(()) == pytest.approx(1 - 0.95 * 0.98 * 0.9)
    assert supply.short_share({"c1"}) == pytest.approx(1 - 0.95 * 0.8 * 0.9)


def test_one_circuit_on_each_section_is_best():
    layout, supply = site(engines=4, feeders=2, sun=False)
    layout = dataclasses.replace(
        layout,
        connections=(*layout.connections, bf.Connection("grid 2", "main")),
        sources=layout.sources | {"grid 2"},
    )
    units = {**supply.units, "grid 2": CoptUnit("grid 2", 40.0, 0.01)}
    units["grid"] = CoptUnit("grid", 40.0, 0.01)
    both = (bs.SharedLimit(frozenset({"grid", "grid 2"}), 40.0),)
    supply = dataclasses.replace(supply, units=units, limits=both)
    found = bs.best_split(layout, "main", supply, second_feeds={"load"}, rates=RATES)
    assert "grid 2" not in beside_the_grid(found)


def test_a_wrong_shared_limit_is_refused():
    supply = two_circuits()
    pair = supply.limits[0]
    for limits in [
        (bs.SharedLimit(frozenset({"c3"}), 40.0),),
        (pair, bs.SharedLimit(frozenset({"c1"}), 10.0)),
    ]:
        with pytest.raises(bf.LayoutError):
            dataclasses.replace(supply, limits=limits)
    wind = CoptUnit("c1", 40.0, 0.1, profile=np.ones(4))
    with pytest.raises(bf.LayoutError, match="one capacity"):
        dataclasses.replace(supply, units={**supply.units, "c1": wind})
    for bad in [{"limit_mw": -1.0}, {"limit_mw": float("nan")}]:
        with pytest.raises(bf.LayoutError):
            bs.SharedLimit(frozenset({"c1"}), **bad)
    with pytest.raises(bf.LayoutError):
        bs.SharedLimit(frozenset({"c1"}), 40.0, q=1.0)


def test_a_unit_behind_a_shared_limit_is_not_equal_to_one_without():
    layout, supply = site(engines=3, sun=False)
    limit = (bs.SharedLimit(frozenset({"engine_0"}), 5.0),)
    supply = dataclasses.replace(supply, limits=limit)
    groups = bs._groups(layout, "main", supply, set(), {})
    assert ["engine_0"] in groups and ["engine_1", "engine_2"] in groups


def test_the_result_names_the_units_and_the_loss_of_each_section():
    layout, supply = site(engines=3, sun=True)
    layout = dataclasses.replace(
        layout, connections=(*layout.connections, bf.Connection("battery", "main"))
    )
    two = bf.in_two(layout, "main", {"engine_1", "engine_2", "battery", "feeder_0"})
    shares = {"main": 0.4, "main (2)": 0.1}
    kinds = {"engine_0": "gas", "engine_1": "gas", "engine_2": "diesel"}
    kinds["battery"] = "battery"
    first, second = bs.section_results(two, "main", shares, kinds)
    assert (first.section, first.share) == ("main", 0.4)
    assert first.units == {"gas": 1, "grid": 1, "sun": 1}
    assert set(first.elements) == {"grid", "engine_0", "sun", "load"}
    assert first.loss.lost == set(first.elements)
    assert (second.section, second.share) == ("main (2)", 0.1)
    assert second.units == {"battery": 1, "diesel": 1, "gas": 1}
    assert second.loss.lost >= {"engine_1", "engine_2", "battery", "far load"}
    with pytest.raises(KeyError):
        bs.section_results(two, "main", {"main": 0.4})


def test_the_data_centre_one_engine_beside_the_grid_and_five_on_the_other_section():
    """GK A2's figures for the main board: 0.70 h/yr with one engine of six beside the grid connection, 1.39 with
    three and three. A grid connection of 40 MW, engines of 10 MW each out 5 %, cooling and offices fed twice."""
    n = templates.BUILDERS["eh_datacenter"]()
    layout = data_centre()
    pv = n.generators_t.p_max_pu["rooftop_pv"] * n.generators.p_nom["rooftop_pv"]
    load = n.loads_t.p_set.reindex(columns=n.loads.index).fillna(n.loads.p_set)
    engines = [f"generators/genset_{k}" for k in range(1, 7)]
    units = {x: CoptUnit(x, 10.0, 0.05) for x in engines}
    units["links/grid_import"] = CoptUnit("grid", 40.0, 0.0)
    supply = bs.Supply(
        units,
        (load.sum(axis=1) - pv).to_numpy(),
        {"generators/rooftop_pv": pv.to_numpy()},
        n.snapshot_weightings.generators.to_numpy(),
    )
    held = {x: int(k > 2) for k, x in enumerate(engines)} | {"links/grid_import": 0}
    for fixed, beside, hours in ((None, 1, 0.70), (held, 3, 1.39)):
        found = bs.best_split(
            layout,
            "dc_mv",
            supply,
            rates=BAD_END,
            second_feeds={COOLING, OFFICES},
            fixed=fixed,
        )
        pair = found.layout.boards["dc_mv"]
        with_grid = next(s for s in pair if "links/grid_import" in found.layout.on(s))
        assert sum(x in engines for x in found.layout.on(with_grid)) == beside
        parts = bf.board_faults(found.layout, BAD_END, found.shares)
        main = bf.hours_of(p for p in parts if p.where in (*pair, "dc_mv"))
        assert main == pytest.approx(hours, abs=0.02)


def test_one_of_two_circuits_of_half_the_load_leaves_the_site_short():
    """GK A2: a connection that carries only part of the load is not "grid lost" for the whole grid. Each circuit
    carries 25 MW of a load of 50 MW and is out 1 % of the time."""
    units = {x: CoptUnit(x, 25.0, 0.01) for x in ("a", "b")}
    supply = bs.Supply(
        units,
        np.full(4, 50.0),
        {},
        WEIGHTS,
        (bs.SharedLimit(frozenset(units), 50.0),),
    )
    assert supply.short_share(()) == pytest.approx(1 - 0.99**2)
    assert supply.short_share({"a"}) == pytest.approx(1.0)


def test_the_elements_that_are_dealt_together():
    """Equal units and feeders to the same place are interchangeable; a load, a source without outage data, a unit
    with its own series, units behind a shared limit and elements held or fed twice are not mixed with them."""
    on = ["a", "b", "c", "d", "e", "f", "sun", "river", "g", "h", "i", "j", "k", "l"]
    loads = {"j", "k"}
    far = {"g": "far", "h": "far", "i": "other"}
    layout = bf.Layout(
        {"main": ("main",), "far": ("far",), "other": ("other",)},
        (
            *(bf.Connection(x, "main") for x in on),
            *(bf.Connection(x, where) for x, where in far.items()),
        ),
        frozenset({"a", "b", "c", "d", "e", "f", "sun", "river"}),
        frozenset(loads),
    )
    units = {x: CoptUnit(x, 10.0, 0.1) for x in "abcd"}
    units |= {x: CoptUnit(x, 10.0, 0.1, capacity_series=np.full(4, 10.0)) for x in "ef"}
    supply = bs.Supply(
        units,
        RESIDUAL,
        {},
        WEIGHTS,
        (bs.SharedLimit(frozenset({"c", "d"}), 15.0),),
    )
    found = bs._groups(layout, "main", supply, {"k"}, {"l": 0})
    assert sorted(map(sorted, found)) == sorted(
        [
            ["a", "b"],
            ["c", "d"],
            ["e"],
            ["f"],
            ["sun"],
            ["river"],
            ["g", "h"],
            ["i"],
            ["j"],
        ]
    )


def test_elements_named_with_their_table_are_not_mixed_by_it():
    """Loads and sources without outage data stay apart though their names share a table; a stub goes by its table,
    and a feeder goes by where it leads."""
    on = ["loads/a", "loads/b", "generators/sun", "generators/river"]
    on += ["lines/x", "links/y", "lines/feeder"]
    layout = bf.Layout(
        {"main": ("main",), "far": ("far",)},
        (
            *(bf.Connection(x, "main") for x in on),
            bf.Connection("lines/feeder", "far"),
        ),
        frozenset({"generators/sun", "generators/river"}),
        frozenset({"loads/a", "loads/b"}),
    )
    supply = bs.Supply({}, RESIDUAL, {}, WEIGHTS)
    found = bs._groups(layout, "main", supply, set(), {})
    assert sorted(found) == sorted([[x] for x in on])


def test_a_held_element_that_is_not_on_the_board_is_refused():
    layout, supply = site()
    with pytest.raises(bf.LayoutError, match="nowhere is not on main"):
        bs.best_split(layout, "main", supply, rates=RATES, fixed={"nowhere": 0})


def test_a_board_whose_elements_are_all_held_on_one_section_is_refused():
    layout, supply = site()
    held = {x: 0 for x in layout.on("main")}
    with pytest.raises(bf.LayoutError, match="cannot be split"):
        bs.best_split(layout, "main", supply, rates=RATES, fixed=held)
    # The one choice there is was tried: the held elements are the reason, not the limit.
    with pytest.raises(bf.LayoutError, match="cannot be split"):
        bs.best_split(layout, "main", supply, rates=RATES, fixed=held, most=1)


def test_a_search_that_tries_every_split_says_so():
    layout, supply = site(engines=2, sun=False, feeders=1)
    count = math.prod(len(g) + 1 for g in bs._groups(layout, "main", supply, set(), {}))
    found = bs.best_split(layout, "main", supply, rates=RATES, most=count)
    assert found.all_tried


def test_a_search_that_stops_early_has_seen_the_balanced_split():
    engines = [f"engine_{k}" for k in range(6)]
    layout = bf.Layout(
        {"main": ("main",)},
        tuple(bf.Connection(x, "main") for x in [*engines, "load"]),
        frozenset(engines),
        frozenset({"load"}),
    )
    units = {x: CoptUnit(x, 10.0, 0.05) for x in engines}
    supply = bs.Supply(units, RESIDUAL, {}, WEIGHTS)
    found = bs.best_split(layout, "main", supply, rates=RATES, most=1)
    assert not found.all_tried
    pair = found.layout.boards["main"]
    assert [sum(x in engines for x in found.layout.on(s)) for s in pair] == [3, 3]


@pytest.mark.parametrize("limit", [float("inf"), float("nan"), -1.0])
def test_a_limit_that_is_no_number_of_mw_is_refused(limit):
    with pytest.raises(bf.LayoutError):
        bs.SharedLimit(frozenset({"a"}), limit)


def test_a_limit_of_no_mw_holds_everything_back():
    units = {"a": CoptUnit("a", 25.0, 0.0)}
    limit = bs.SharedLimit(frozenset(units), 0.0)
    supply = bs.Supply(units, np.full(4, 1.0), {}, WEIGHTS, (limit,))
    assert supply.short_share(()) == pytest.approx(1.0)


@pytest.mark.parametrize("order", [("b1", "b2", "s1", "s2"), ("b1", "s1", "b2", "s2")])
def test_feeders_of_different_ratings_are_not_dealt_as_equals(order):
    """Two feeders of 30 MW and two of 5 MW to one board that needs 35 MW: a big one belongs on each section, however
    they are listed."""
    layout = bf.Layout(
        {"main": ("main",), "far": ("far",)},
        (
            *(bf.Connection(x, "main") for x in ("grid", "g", *order)),
            *(bf.Connection(x, "far") for x in (*order, "L")),
        ),
        frozenset({"grid", "g"}),
        frozenset({"L"}),
        power={"grid": 100, "g": 100, "b1": 30, "b2": 30, "s1": 5, "s2": 5},
        needs={"L": 35.0},
    )
    units = {x: CoptUnit(x, 100.0, 0.0) for x in ("grid", "g")}
    supply = bs.Supply(units, np.array([30.0]), {}, np.array([1.0]))
    found = bs.best_split(
        layout, "main", supply, rates=RATES, fixed={"grid": 0, "g": 1}
    )
    for section in found.layout.boards["main"]:
        assert len({"b1", "b2"} & set(found.layout.on(section))) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"power": {"lines/a": 5.0}},
        {"back": {"lines/a": 5.0}},
        {"off": frozenset({"lines/a"})},
        {"both_ways": frozenset({"lines/a"})},
        {"reversed": True},
    ],
)
def test_feeders_that_are_wired_differently_are_not_equal(change):
    change = dict(change)
    a = [bf.Connection("lines/a", "main"), bf.Connection("lines/a", "far")]
    if change.pop("reversed", False):
        a.reverse()
    layout = bf.Layout(
        {"main": ("main",), "far": ("far",)},
        (
            bf.Connection("grid", "main"),
            *a,
            bf.Connection("lines/b", "main"),
            bf.Connection("lines/b", "far"),
            bf.Connection("L", "main"),
        ),
        frozenset({"grid"}),
        frozenset({"L"}),
        **change,
    )
    supply = bs.Supply({}, RESIDUAL, {}, WEIGHTS)
    found = bs._groups(layout, "main", supply, set(), {"grid": 0, "L": 0})
    assert sorted(found) == [["lines/a"], ["lines/b"]]


@pytest.mark.parametrize(
    "change",
    [{"joint": "diesels"}, {"shares": (0.5, 0.5)}, {"builds_up": True}],
)
def test_units_that_fail_differently_are_not_equal(change):
    layout, supply = site(engines=2, sun=False)
    units = dict(supply.units)
    units["engine_1"] = dataclasses.replace(units["engine_1"], **change)
    supply = dataclasses.replace(supply, units=units)
    groups = bs._groups(layout, "main", supply, set(), {})
    assert ["engine_0"] in groups and ["engine_1"] in groups


@pytest.mark.parametrize("section", [2, -1, "0", None])
def test_an_element_is_held_on_section_0_or_1(section):
    layout, supply = site()
    with pytest.raises(bf.LayoutError, match="0 or 1"):
        bs.best_split(layout, "main", supply, rates=RATES, fixed={"engine_0": section})


@pytest.mark.parametrize(
    "residual, weights, sun",
    [
        (RESIDUAL, WEIGHTS[:3], SUN),
        (RESIDUAL, WEIGHTS, SUN[:3]),
        (RESIDUAL, np.zeros(4), SUN),
    ],
)
def test_hours_that_do_not_match_are_refused(residual, weights, sun):
    with pytest.raises(bf.LayoutError, match="hours"):
        bs.Supply({}, residual, {"sun": sun}, weights)


def test_a_source_without_a_unit_or_an_output_is_refused():
    layout, supply = site()
    units = {x: u for x, u in supply.units.items() if x != "engine_0"}
    with pytest.raises(bf.LayoutError, match="engine_0"):
        bs.best_split(
            layout, "main", dataclasses.replace(supply, units=units), rates=RATES
        )


def test_a_search_that_stops_before_any_split_says_how_far_it_came():
    layout, supply = site()
    on = layout.on("main")
    held = {x: 0 for x in on if x != "engine_0"}
    with pytest.raises(bf.LayoutError, match="first 0"):
        bs.best_split(layout, "main", supply, rates=RATES, fixed=held, most=0)


def _beside(**limits):
    """A plant of 30 MW in three units and a unit of 30 MW, each out 5 % of the time, and a load of 25 MW."""
    units = {
        "g": CoptUnit("g", 30.0, 0.05, shares=(1 / 3, 1 / 3, 1 / 3)),
        "h": CoptUnit("h", 30.0, 0.05),
    }
    return bs.Supply(units, np.full(4, 25.0), {}, WEIGHTS, **limits)


@pytest.mark.parametrize("lost", [(), ("h",), ("g",)])
def test_a_limit_that_never_binds_changes_nothing_for_a_plant_of_several_units(lost):
    """Behind a limit the plant was one machine, all or nothing: 0.05 with `h` lost, where one unit of three out
    already leaves the site short (1 - 0.95 ** 3 = 0.1426)."""
    free = _beside()
    behind = _beside(limits=(bs.SharedLimit(frozenset({"g", "h"}), 1000.0),))
    assert behind.short_share(lost) == pytest.approx(free.short_share(lost), abs=1e-12)
    by_hand = {(): 0.05 * (1 - 0.95**3), ("h",): 1 - 0.95**3, ("g",): 0.05}
    assert behind.short_share(lost) == pytest.approx(by_hand[lost])


@pytest.mark.parametrize("load, short", [(10.0, 0.19), (5.0, 0.01)])
def test_two_halves_behind_a_limit_count_as_two(load, short):
    units = {"p": CoptUnit("p", 10.0, 0.1, shares=(0.5, 0.5))}
    limit = bs.SharedLimit(frozenset({"p"}), 100.0)
    supply = bs.Supply(units, np.full(4, load), {}, WEIGHTS, (limit,))
    assert supply.short_share(()) == pytest.approx(short)


@pytest.mark.parametrize("lost", [(), ("c1",), ("engine",), ("c1", "c2")])
def test_a_limit_that_never_binds_changes_nothing_for_plain_units(lost):
    supply = two_circuits()
    wide = dataclasses.replace(
        supply, limits=(bs.SharedLimit(frozenset({"c1", "c2"}), 1000.0),)
    )
    free = dataclasses.replace(supply, limits=())
    assert wide.short_share(lost) == pytest.approx(free.short_share(lost), abs=1e-12)


def test_joint_failures_behind_a_shared_limit_are_refused_by_name():
    units = {
        "g": CoptUnit("g", 30.0, 0.05, shares=(0.5, 0.5), joint="mean"),
        "h": CoptUnit("h", 30.0, 0.05),
    }
    limit = bs.SharedLimit(frozenset({"g", "h"}), 40.0)
    with pytest.raises(bf.LayoutError, match="^g fails together"):
        bs.Supply(units, np.full(4, 25.0), {}, WEIGHTS, (limit,))


def test_a_lost_unit_that_is_no_source_of_the_layout_is_out_of_the_supply():
    """A grid connection of 40 MW, two engines of 10 MW and a unit of 30 MW that the layout does not call a source
    (a battery, a feeder with outage data), none of them ever out, and a load of 55 MW. The section with that unit and
    one engine leaves 50 MW behind when it is lost."""
    on = ["grid", "engine_0", "engine_1", "store", "load"]
    layout = bf.Layout(
        {"main": ("main",)},
        tuple(bf.Connection(x, "main") for x in on),
        frozenset({"grid", "engine_0", "engine_1"}),
        frozenset({"load"}),
    )
    units = {x: CoptUnit(x, mw, 0.0) for x, mw in (("grid", 40.0), ("engine_0", 10.0), ("engine_1", 10.0), ("store", 30.0))}  # fmt: skip
    supply = bs.Supply(units, np.full(4, 55.0), {}, WEIGHTS)
    two = bf.in_two(layout, "main", {"store", "engine_1"}, {"load"})
    first, second = two.boards["main"]
    assert bs._share(two, second, supply, {}) == pytest.approx(1.0)
    assert bs._share(two, first, supply, {}) == pytest.approx(1.0)  # 40 MW are left
    whole = dataclasses.replace(supply, residual=np.full(4, 35.0))
    assert bs._share(two, second, whole, {}) == pytest.approx(0.0)


def test_feeders_that_are_units_and_lead_to_different_boards_are_not_equal():
    layout = bf.Layout(
        {"main": ("main",), "a": ("a",), "b": ("b",)},
        (
            bf.Connection("grid", "main"),
            bf.Connection("lines/fa", "main"),
            bf.Connection("lines/fa", "a"),
            bf.Connection("lines/fb", "main"),
            bf.Connection("lines/fb", "b"),
            bf.Connection("L", "main"),
        ),
        frozenset({"grid"}),
        frozenset({"L"}),
    )
    feeders = {x: CoptUnit(x, 20.0, 0.01) for x in ("lines/fa", "lines/fb")}
    held = {"grid": 0, "L": 0}
    as_units = bs.Supply(feeders, RESIDUAL, {}, WEIGHTS)
    assert sorted(bs._groups(layout, "main", as_units, set(), held)) == [
        ["lines/fa"],
        ["lines/fb"],
    ]
    plain = bs.Supply({}, RESIDUAL, {}, WEIGHTS)
    assert sorted(bs._groups(layout, "main", plain, set(), held)) == [
        ["lines/fa"],
        ["lines/fb"],
    ]


def test_at_a_tie_between_two_kinds_the_more_balanced_split_is_taken():
    """Three engines of 10 MW and two of 20 MW beside the grid, and no load to keep supplied, so every split has the
    same hours. The search starts with one engine of each kind on the second section, four elements against two."""
    layout, supply = site(engines=3, feeders=2, sun=False)
    big = ["big_0", "big_1"]
    layout = dataclasses.replace(
        layout,
        connections=(*layout.connections, *(bf.Connection(x, "main") for x in big)),
        sources=layout.sources | set(big),
    )
    units = dict(supply.units) | {x: CoptUnit(x, 20.0, 0.05) for x in big}
    supply = dataclasses.replace(supply, units=units, residual=np.zeros(4))
    found = bs.best_split(layout, "main", supply, second_feeds={"load"}, rates=RATES)
    a, b = (len(found.layout.on(s)) for s in found.layout.boards["main"])
    assert abs(a - b) <= 1
