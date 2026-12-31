# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How often one outage nobody drew could interrupt the load (integrated design, issue
04, part 3).
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from services.adequacy import mc, mc_zonal
from services.adequacy import outage_frequency as of
from services.adequacy.mc import PocketSpec, StorageSpec
from services.adequacy.unseen_outage import _most, most_by_one_outage, too_many_sets
from tests.test_adequacy_outage_frequency import (
    WEEK_W,
    _battery,
    _critical,
    _inputs,
    _rare,
    _unit,
)
from tests.test_adequacy_outage_frequency_areas import _behind_a_grid

YEAR = {"hours": 8760, "weight": 1.0}
HOUR = np.arange(8760) % 24
DAY = np.where((HOUR > 8) & (HOUR < 18), 10.0, 5.0)
SUN = np.where((HOUR > 9) & (HOUR < 15), 1.0, 0.0)
FULL = np.full(168, 20.0)


def _one(inputs, subject=of.ALL_LOAD, label="ALL", **kw):
    return most_by_one_outage(inputs, **kw)[label][subject]


@pytest.mark.parametrize(
    "load, most",
    [
        (10.0, 1),
        (DAY, 365),
        (np.where((HOUR == 8) | (HOUR == 19), 10.0, 5.0), 730),
        # Rounding is no crossing.
        (10.0 + 1e-12 * np.random.default_rng(0).random(8760), 1),
    ],
)
def test_the_most_one_outage_gives_in_a_year(load, most):
    assert _one(_inputs([_unit("a", 5.0)], load=load, **YEAR)) == most


def test_a_week_counts_for_the_weeks_it_stands_for():
    assert _one(_inputs([])) == pytest.approx(WEEK_W)
    assert _one(_inputs([], load=DAY[:168])) == pytest.approx(365.0)


def test_steps_of_two_hours_count_once_each():
    """A day of 12 steps, load in one of them, 365 days a year."""
    x = _inputs([], load=np.repeat([5.0, 10.0, 5.0], [4, 1, 7]), hours=12, weight=730.0)
    assert _one(replace(x, step_h=np.full(12, 2.0))) == pytest.approx(365.0)


def test_against_every_level_one_by_one():
    """Two stretches with weights of their own, against a plain loop."""
    r = np.random.default_rng(3)
    for _ in range(200):
        x, w = r.integers(-2, 4, 12).astype(float), np.repeat([2.0, 5.0], [5, 7])
        want = 0.0
        for level in np.arange(0.5, 4.0):
            # An outage from each hour on, to the end of the last stretch.
            for begin in range(12):
                total, was = 0.0, False
                for a, b in ((0, 5), (5, 12)):
                    if begin <= a:
                        # It ran through the time before, which is its own end.
                        was = x[b - 1] > level if begin < a else False
                    for h in range(a, b):
                        now = h >= begin and x[h] > level
                        total += w[h] * (now and not was)
                        was = now
                want = max(want, total)
        got = _most(x, w, [0, 5])
        assert got >= want - 1e-9
        assert got <= want + 5.0


def test_sun_makes_two_a_day_of_one():
    """The day's peak with the noon taken out: a morning and an evening one."""
    sun = _unit("pv", 8.0, profile=SUN)
    assert _one(_inputs([], load=DAY, **YEAR)) == 365
    assert _one(_inputs([sun], load=DAY, **YEAR)) == 730
    # A unit whose size changes counts the same way.
    fading = _unit("ct", 8.0, capacity_series=8.0 * SUN)
    assert _one(_inputs([fading], load=DAY, **YEAR)) == 730


def test_supply_is_never_below_nothing():
    """Sun beyond the load all day: how the surplus changes interrupts nothing."""
    surplus = 20.0 + 5.0 * (HOUR % 2)
    load = np.where(HOUR < 6, 5.0, -surplus)
    assert _one(_inputs([], load=load, **YEAR)) == 365


def _simulated(inputs, out):
    """The interruptions of a year with the units in ``out`` gone throughout."""
    gone = replace(inputs, units=tuple(u for u in inputs.units if u.name not in out))
    return of.interruptions(gone, draws=1)["by_period"]["ALL"][of.ALL_LOAD]["per_year"]


def test_one_changing_unit_gone_while_the_others_stay():
    """Sun by day, another supply by night, a flat load."""
    day = np.where((HOUR >= 8) & (HOUR < 18), 1.0, 0.0)
    sun, night = _unit("sun", 10.0, profile=day), _unit("night", 10.0, profile=1 - day)
    x = _inputs([sun, night], **YEAR)
    assert _simulated(x, {"sun"}) == 365
    assert _one(x) == 366  # the night supply gone: the year begins and ends with one
    # Behind a grid area the same.
    hub, areas = _behind_a_grid([sun, night], **YEAR)
    assert _one(hub, areas=areas) >= 365


def _plant(x, name, left):
    """``x`` with the part ``left`` of the unit ``name`` in service throughout."""
    units = tuple(
        replace(
            u,
            capacity_mw=u.capacity_mw * left,
            capacity_series=None
            if u.capacity_series is None
            else u.capacity_series * left,
            shares=(),
        )
        if u.name == name
        else u
        for u in x.units
    )
    got = of.interruptions(replace(x, units=units), draws=1)["by_period"]
    return {label: p[of.ALL_LOAD]["per_year"] for label, p in got.items()}


#: MW through the day, 6 h each. All or none of 4 MW x WIND leaves one peak a day to the
#: others, half of it two: 5.5 + [1, 0, 1, 0] MW.
WIND = np.array([0.0, 1.0, 1.0, 0.0])[HOUR // 6]
CALLED = np.array([6.0, 7.0, 8.0, 5.0])[HOUR // 6]


@pytest.mark.parametrize("size", [None, "series"])
def test_a_plant_of_two_units_with_one_gone(size):
    """E4-56: one of two alike units out leaves half of what changes by the hour."""
    kw = {} if size is None else {"capacity_series": np.full(8760, 4.0)}
    wind = _unit("wind", 4.0, profile=WIND, shares=(0.5, 0.5), **kw)
    x = _inputs([_unit("base", 5.5), wind], load=CALLED, **YEAR)
    assert _plant(x, "wind", 1.0) == _plant(x, "wind", 0.0) == {"ALL": 365}
    assert _plant(x, "wind", 0.5) == {"ALL": 730}
    assert _one(x) >= 730
    whole = replace(x, units=(x.units[0], replace(wind, shares=())))
    assert _one(whole) < 730
    # Behind a grid area and at a bus with feeders of its own the same.
    hub, areas = _behind_a_grid(list(x.units), **{**YEAR, "load": CALLED})
    assert _one(hub, areas=areas) >= 730


def test_a_plant_of_two_units_on_a_flat_load():
    """The second pass's case: two units of 10 MW, at 60 % from 12 to 18 h, for 8 MW."""
    dip = np.where((HOUR >= 12) & (HOUR < 18), 0.6, 1.0)
    x = _inputs(
        [_unit("plant", 20.0, profile=dip, shares=(0.5, 0.5))], load=8.0, **YEAR
    )
    assert _plant(x, "plant", 1.0) == {"ALL": 0}
    assert _plant(x, "plant", 0.5) == {"ALL": 365}
    assert _one(x) >= 365
    pocket = PocketSpec(
        "it", (("feeder", 0.0, 50.0),), np.full(8760, 8.0), units=("plant",)
    )
    assert _one(replace(x, residual=np.zeros(8760), pockets=(pocket,))) >= 365
    # Planned maintenance of another unit, all the time, changes nothing in it.
    also = replace(x, units=(*x.units, _unit("other", 1.0)))
    planned = (("night", ((1, HOUR < 6),)),)
    assert _one(replace(also, planned_states=planned)) >= 365


def test_a_plant_that_is_built_up_has_its_own_units_in_each_period():
    """One unit in the first period, two in the second: only there one can be left."""
    built = np.repeat([2.0, 4.0], 4380)
    wind = _unit(
        "wind",
        4.0,
        profile=WIND,
        capacity_series=built,
        shares=(0.5, 0.5),
        builds_up=True,
    )
    periods = (("a", 0, 4380), ("b", 4380, 8760))
    x = _inputs(
        [_unit("base", 5.5), wind], load=CALLED, periods=periods, hours=8760, weight=2.0
    )
    a, b = (_one(x, label=k) for k in "ab")
    # In the first period all that stands is 2 MW, and with it the two peaks are seen.
    assert a >= 730 and b >= 730
    alone = replace(x, units=(x.units[0], replace(wind, shares=(), builds_up=False)))
    assert _one(alone, label="b") < 730


def test_a_unit_of_a_plant_that_stands_alone_is_not_halved():
    """Two units of 4 MW, the second from the second period on. In the first, 4 MW are
    there or gone, 365 either way; half of them, which cannot be, would give 730."""
    wind = _unit(
        "wind",
        8.0,
        profile=WIND,
        capacity_series=np.repeat([4.0, 8.0], 4380),
        shares=(0.5, 0.5),
        builds_up=True,
    )
    periods = (("a", 0, 4380), ("b", 4380, 8760))
    x = _inputs(
        [_unit("base", 5.5), wind], load=CALLED, periods=periods, hours=8760, weight=2.0
    )
    assert _one(x, label="a") < 730
    half = replace(x, units=(x.units[0], replace(wind, builds_up=False)))
    assert _one(half, label="a") >= 730


def test_a_large_plant_beside_another_changing_unit_is_not_tried_in_every_way():
    def site(n):
        wind = _unit("wind", 4.0, profile=WIND, shares=(1 / n,) * n)
        sun = _unit("sun", 1.0, profile=1.0 * (HOUR == 12))
        return _inputs([_unit("base", 5.5), wind, sun], load=CALLED, **YEAR)

    assert not too_many_sets(site(63)) and too_many_sets(site(64))
    assert _one(site(64)) >= 730  # half of the plant is tried all the same


def _shifts(n):
    """``n`` supplies, one after the other through the day."""
    turn = HOUR * n // 24
    return [_unit(f"u{k}", 10.0, profile=1.0 * (turn == k)) for k in range(n)]


def test_two_of_three_changing_units_gone():
    """GK A2: one supply has two gaps a day, and either of two others fills both."""
    gap = np.isin(HOUR, [3, 4, 15, 16])
    fills = np.where(gap, 1.0, 0.5)
    profiles = {"a": fills, "b": fills, "c": 1.0 * ~gap}
    units = [_unit(k, 10.0, profile=x) for k, x in profiles.items()]
    x = _inputs(units, **YEAR)
    assert [_simulated(x, k) for k in ("a", "b", "c", "abc")] == [0] * 4
    assert _simulated(x, "ab") == 730
    assert _one(x) == 731  # with the one that begins in the first gap
    hub, areas = _behind_a_grid(units, **YEAR)
    assert _one(hub, areas=areas) >= 730
    load = np.full(8760, 10.0)
    feeders = (("feeder", 0.0, 50.0),)
    pocket = PocketSpec("it", feeders, load, units=("a", "b", "c"))
    # The hub has no load of its own.
    assert _one(replace(x, pockets=(pocket,))) >= 2 * 730


def test_with_many_changing_units_the_result_says_not_every_set_was_tried():
    seven, eight = (
        of.interruptions(_inputs(_shifts(n), load=0.0, **YEAR), draws=1) for n in (7, 8)
    )
    assert of.NOT_EVERY_SET not in seven["notes"]
    assert of.NOT_EVERY_SET in eight["notes"]
    # So no goal is taken as reached there.
    assert of.NOT_EVERY_SET in eight["by_period"]["ALL"]["upper_end_lacks"]
    assert too_many_sets(*_behind_a_grid(_shifts(8), **YEAR))
    assert not too_many_sets(*_behind_a_grid(_shifts(7), **YEAR))
    # Of seven every set: two that don't follow each other gone.
    assert _one(_inputs(_shifts(7), **YEAR)) >= 730


def test_changing_units_a_shared_event_takes_down_together():
    """Eight supplies, too many to try every set: with the first and the third gone a flat
    load is short twice a day, with one or all of them gone once at most."""
    units = _shifts(8)
    event = SimpleNamespace(name="both", q=0.001, mttr_hours=50.0, members=(0, 2))
    x = _inputs(units, **YEAR)
    assert _simulated(x, {"u0", "u2"}) == 730
    assert _one(x) == 365
    assert _one(replace(x, common_cause=(event,))) == 730


@pytest.mark.parametrize("batteries", [1, 2])
def test_a_battery_that_runs_empty_on_the_way(batteries):
    """It carries the hours just above the level, so the peaks alone are short, and
    then it is empty and the rest is short as well."""
    day = [2.0] * 10 + [9.0, 6.0, 9.0] + [6.0] * 5 + [2.0] * 6
    stay, gone = _unit("a", 4.0), _unit("b", 10.0)
    bats = [
        StorageSpec(f"bat{k}", 4.0 / batteries, 14.0 / batteries, 1.0, 1.0)
        for k in range(batteries)
    ]
    x = _inputs([stay, gone], bats, load=day, **YEAR)
    assert _simulated(x, {"b"}) == 1095
    # Each of two can run empty on its own: 2 x 365, and 730 for one and for both.
    assert _one(x) == (1095 if batteries == 1 else 2190)
    assert _one(replace(x, storage=())) == 730


@pytest.mark.parametrize(
    "battery, supply, most",
    [
        # Short, carried for two hours, and short again once the battery is empty.
        ((5.0, 7.0), [0.0, 9.0, 9.0, 9.0, 9.0], 2),
        # Carried in the middle, where less is missing. Were it to run empty in both of
        # the two times that more than 4 MW are missing, it would be four.
        ((3.0, 12.0), [0.0, 5.0, 9.0, 9.0, 5.0, 0.0], 4),
    ],
)
def test_a_battery_that_splits_one_outage(battery, supply, most):
    """The load is what the supply leaves missing, once a year."""
    load = np.zeros(8760)
    load[100 : 100 + len(supply)] = 10.0 - np.array(supply)
    bat = StorageSpec("bat", *battery, 1.0, 1.0)
    x = _inputs([_unit("a", 20.0), _unit("little", 0.1)], [bat], load=load, **YEAR)
    assert _simulated(replace(x, storage=()), {"a"}) == 1
    assert _simulated(x, {"a"}) == 2
    assert _one(x) == most


def test_which_battery_is_empty_first_differs_from_shortage_to_shortage():
    """Batteries of 1 and 5 MW, 1 MW of supply left, two shortages in one outage. With
    the small one alone (2 MW) the first is short twice and the second once, with the
    large one alone (6 MW) none and twice. So one battery left: 2 + 2, more than either
    has in both. With both (7 MW) twice; and each runs empty once in each: 4."""
    load = np.zeros(48)
    load[5:10] = [2.0, 4.0, 2.0, 4.0, 2.0]
    load[20:25] = [5.0, 8.0, 5.0, 8.0, 5.0]
    assert _most(load, np.ones(48), [0], [1.0, 5.0]) == 4 + (2 + 2) + 2


def test_batteries_that_may_give_less_or_are_many_count_at_every_level():
    """Two shortages with two peaks each."""
    load = np.zeros(48)
    load[5:10] = [2.0, 4.0, 2.0, 4.0, 2.0]
    load[20:25] = [5.0, 8.0, 5.0, 8.0, 5.0]
    w = np.ones(48)
    # A supply just above 2 MW: short three times without a battery, and with 5 MW from
    # it at the two peaks of 8 MW, or with less at all four peaks.
    assert _most(load, w, [0], [5.0]) == 3 + 2
    assert _most(load, w, [0], [5.0], limited=True) == 3 + 4
    assert _most(load, w, [0], [5.0] * 4) == 4 * (3 + 4)
    # Up to three are told apart: with one battery left two peaks are short, whichever
    # of the equal ones it is, and with two left none.
    assert _most(load, w, [0], [5.0] * 3) == 3 * 3 + 2


def test_a_battery_behind_a_link_or_a_feeder_may_give_less():
    """Two peaks a day of 10 MW on 5 MW: a battery of 6 MW in the hub carries the peaks
    or splits the day, one behind something else can do both."""
    load = np.where((HOUR == 8) | (HOUR == 19), 10.0, 5.0)
    battery = _battery(4, mw=6.0)
    assert _one(_inputs([], [battery], load=load, **YEAR)) == 731
    hub, areas = _behind_a_grid([], [battery], load=load, **YEAR)
    assert _one(hub, areas=areas) == 2 * 730
    inside = replace(_pocket(np.zeros(8760)), stores=(battery.name,))
    x = _inputs([], [battery], load=load, pockets=(inside,), **YEAR)
    assert _one(x) == 2 * 730


def _blocks(r, high):
    """A series of 48 hours in 2 to 12 blocks of whole MW."""
    cuts = np.sort(r.choice(np.arange(1, 48), r.integers(1, 12), replace=False))
    sizes = np.diff([0, *cuts, 48])
    return np.repeat(r.integers(0, high + 1, sizes.size), sizes).astype(float)


@pytest.mark.parametrize("batteries", [0, 1, 2])
def test_no_outage_of_a_built_site_gives_more(batteries):
    """Blocks of load and of sources that are there for a part of the time, one unit
    out from the start to the end."""
    r = np.random.default_rng(batteries)
    nearest = 0.0
    for _ in range(60):
        units = [_unit(f"u{k}", float(r.integers(2, 12))) for k in range(2)]
        units += [
            _unit(f"v{k}", float(r.integers(2, 12)), profile=_blocks(r, 2) / 2)
            for k in range(2)
        ]
        bats = [
            StorageSpec(
                f"b{k}", float(r.integers(1, 6)), float(r.integers(1, 25)), 1, 1
            )
            for k in range(batteries)
        ]
        x = _inputs(units, bats, load=2 + _blocks(r, 12), hours=48, weight=182.5)
        most = _one(x)
        for u in units:
            seen = _simulated(x, {u.name})
            assert seen <= most + 1e-6
            nearest = max(nearest, seen / most)
    # And not far too high.
    assert nearest >= (0.999, 0.6, 0.25)[batteries]


def test_maintenance_changes_the_level():
    out = np.zeros(168, dtype=bool)
    out[[20, 60, 100]] = True
    x = _inputs([_unit("a", 5.0)])
    assert _one(replace(x, planned_out=((0, out),))) == pytest.approx(3 * WEEK_W)
    state = replace(x, planned_states=((0.5, ()), (0.5, ((0, out),))))
    assert _one(state) == pytest.approx(3 * WEEK_W)


def test_maintenance_adds_the_size_of_the_unit():
    """4 MW with 9 in three hours of maintenance, then 6 MW with three peaks of 10: a
    level between 6 and 9 is crossed six times."""
    load, out = np.repeat([4.0, 6.0], 84), np.zeros(168, dtype=bool)
    out[[20, 40, 60]] = True
    load[[100, 120, 140]] = 10.0
    x = _inputs([_unit("a", 5.0)], load=load)
    assert _one(replace(x, planned_out=((0, out),))) == pytest.approx(6 * WEEK_W)


def _windows(*days):
    """Hours out for a day each, of a year."""
    out = np.zeros(8760, dtype=bool)
    for d in days:
        out[24 * d : 24 * d + 24] = True
    return out


def test_maintenance_of_a_unit_whose_size_changes():
    """Second pass: four windows a year of a unit that carries the load alone when the
    other is gone."""
    fading = _unit("ct", 10.0, capacity_series=np.where(HOUR < 12, 10.0, 11.0))
    windows = ((0, _windows(50, 120, 200, 300)),)
    x = _inputs([fading, _unit("b", 10.0)], **YEAR)
    x = replace(x, planned_out=windows)
    assert _simulated_with(x, "b") == 4
    assert 4 <= _one(x) <= 5


def test_maintenance_of_a_unit_in_a_pocket():
    """Cut off, the pocket is short in each window of its own unit, beside the hub."""
    x = replace(
        _inputs([_unit("own", 10.0), _unit("b", 10.0)], **YEAR),
        planned_out=((0, _windows(50, 120, 200, 300)),),
    )
    feeders = (("feeder", 0.0, 50.0),)
    pocket = PocketSpec("it", feeders, np.full(8760, 10.0), units=("own",))
    assert _one(replace(x, pockets=(pocket,))) >= 2 * 4


def test_maintenance_of_two_units_that_follow_each_other():
    """While both are there one long time is short; with the first gone the windows of
    the second stand alone."""
    a, b = _windows(10, 12, 14), _windows(11, 13)
    units = [_unit("a", 5.0), _unit("b", 5.0)]
    x = replace(_inputs(units, **YEAR), planned_out=((0, a), (1, b)))
    # Level 0 to 5 MW: short in the three windows of the first, with the second gone.
    assert _one(x) == 3


def _simulated_with(x, out):
    """As ``_simulated`` for a site with maintenance: the unit stays, with no size."""
    units = tuple(
        replace(u, capacity_mw=0.0, capacity_series=None) if u.name in out else u
        for u in x.units
    )
    got = of.interruptions(replace(x, units=units), draws=1)
    return got["by_period"]["ALL"][of.ALL_LOAD]["per_year"]


def test_the_other_load_of_a_pocket_is_cut_before_its_critical_load():
    """Critical load flat, other load with two peaks a day, in one pocket: with the
    other load off the critical one is short once."""
    peaks = np.where((HOUR == 8) | (HOUR == 19), 5.0, 0.0)
    x = _inputs([], load=5.0 + peaks, **YEAR)
    x = replace(x, pockets=(_pocket(5.0 + peaks),))
    critical = of.CriticalLoad(
        np.zeros(8760), np.zeros(8760), {"it": np.full(8760, 5.0)}, {"it": peaks}
    )
    got = most_by_one_outage(x, critical=critical)["ALL"]
    assert got[of.CUT_FIRST] - got[of.CUT_LAST] >= 729


def test_a_grid_area_short_of_supply_brings_its_own_load():
    day = DAY[:168]
    hub, areas = _behind_a_grid([_unit("plant", 30.0)])
    assert _one(hub, areas=areas) == pytest.approx(WEEK_W)
    grid = replace(areas[0].grid, residual=day)
    assert _one(hub, areas=(replace(areas[0], grid=grid),)) == pytest.approx(365.0)
    # A flat load there, but more of it is lost on the way by day.
    lossy = replace(areas[0], delivery_ratio=day / 10.0)
    flat = replace(grid, residual=np.full(168, 8.0))
    assert _one(hub, areas=(replace(lossy, grid=flat),)) == pytest.approx(365.0)
    firm = replace(areas[0], firm_import_mw=day)
    assert _one(hub, areas=(firm,)) == pytest.approx(365.0)


def _pocket(load, **kw):
    return PocketSpec("it", (("feeder", 0.01, 100.0),), load, **kw)


def test_a_pocket_adds_the_interruptions_of_its_own_load():
    day, flat = DAY[:168], np.full(168, 5.0)
    assert _one(_inputs([], load=day, pockets=(_pocket(day),))) == pytest.approx(730.0)
    # The hub's load is flat, so what is outside the pocket peaks by night: eight
    # nights, as the week begins and ends with one.
    assert _one(_inputs([], pockets=(_pocket(day),))) == pytest.approx(365 + 8 * WEEK_W)
    assert _one(_inputs([], pockets=(_pocket(flat),))) == pytest.approx(2 * WEEK_W)
    # The feeder leaves 4 MW missing by night and 3 MW by day, which the hub keeps.
    narrow = _pocket(flat, feeder_mw=(day / 5.0,), back_mw=(FULL,))
    got = _one(_inputs([], pockets=(narrow,)))
    assert got == pytest.approx(365 + 8 * WEEK_W)


def test_a_pocket_and_the_hub_are_short_at_other_times_of_one_outage():
    """Sun in the pocket carries its load by day and the hub's peak at noon. With the
    feeder out the pocket is short by night and the hub at noon."""
    by_day = np.where((HOUR >= 8) & (HOUR < 18), 1.0, 0.0)
    load = np.where((HOUR >= 11) & (HOUR < 14), 10.0, 5.0)
    units = [
        _unit("sun", 10.0, profile=by_day),
        _unit("base", 5.0),
        _unit("night", 5.0, profile=1.0 - by_day),
    ]

    def site(feeder_mw):
        size = (np.full(8760, feeder_mw),)
        p = PocketSpec(
            "it",
            (("feeder", 0.0, 50.0),),
            np.full(8760, 5.0),
            units=("sun",),
            feeder_mw=size,
            back_mw=size,
        )
        return _inputs(units, load=load + 5.0, pockets=(p,), **YEAR)

    x = site(20.0)
    assert _simulated(x, ()) == 0
    assert _simulated(site(0.0), ()) == 730
    assert 730 <= _one(x) <= 1097


def test_the_critical_load_has_a_number_of_its_own():
    day = DAY[:168]
    x = _inputs([], load=day)
    got = most_by_one_outage(x, critical=_critical(3.0, day - 3.0))["ALL"]
    assert got[of.CUT_FIRST] == pytest.approx(365.0)
    # What is on by night alone is reached by night alone, whoever is short.
    night = np.where(np.arange(168) % 24 < 6, 3.0, 0.0)
    flat = _inputs([])
    got = most_by_one_outage(flat, critical=_critical(night, 10.0 - night))["ALL"]
    assert got[of.ALL_LOAD] == pytest.approx(WEEK_W)
    assert got[of.CUT_FIRST] == got[of.CUT_LAST] == pytest.approx(365.0)


def test_hours_without_critical_load_are_none_of_its_interruptions():
    """On by night alone; the two peaks of the other load by day are not its own."""
    hour = np.arange(168) % 24
    night = np.where(hour < 6, 3.0, 0.0)
    other = np.where((hour == 10) | (hour == 15), 9.0, 1.0)
    x = _inputs([], load=night + other)
    got = most_by_one_outage(x, critical=_critical(night, other))["ALL"]
    assert got[of.ALL_LOAD] == pytest.approx(3 * 365.0)
    assert got[of.CUT_FIRST] == got[of.CUT_LAST] == pytest.approx(365.0)
    # The same load behind a feeder: once by the feeder and once by the hub.
    x = replace(x, pockets=(_pocket(night + other),))
    got = most_by_one_outage(x, critical=_critical(it=(night, other)))["ALL"]
    assert got[of.CUT_FIRST] == got[of.CUT_LAST] == pytest.approx(2 * 365.0)


@pytest.mark.parametrize("battery", [0, 4])
@pytest.mark.parametrize("where", ["hub", "sun", "grid", "pocket"])
def test_no_simulated_outage_gives_more(where, battery):
    """One long outage in most draws, over loads that go up and down at random."""
    stores = [_battery(battery, mw=3.0)] if battery else []
    long = replace(_rare(12.0, 0.5, 5000.0), name="long")
    most = 0.0
    for seed in range(3):
        r = np.random.default_rng(seed)
        load = r.uniform(4.0, 10.0, 168).round(1)
        areas = ()
        if where == "grid":
            hub, areas = _behind_a_grid(
                [long, _unit("rest", 9.0)], hub_units=[_unit("own", 3.0)], load=load
            )
            hub = replace(hub, storage=tuple(stores))
            area = replace(areas[0].grid, residual=r.uniform(0.0, 6.0, 168).round(1))
            areas = (replace(areas[0], grid=area),)
        elif where == "pocket":
            p = PocketSpec("it", (("feeder", long.q, 5000.0),), load, units=("own",))
            hub = _inputs(
                [_unit("own", 6.0), _unit("b", 9.0)], stores, load, pockets=(p,)
            )
        else:
            pv = _unit("pv", 5.0, profile=r.random(168).round(2))
            units = [long, _unit("own", 5.0), *([pv] if where == "sun" else [])]
            hub = _inputs(units, stores, load)
        count = of.Count()
        if areas:
            z = mc_zonal.ZonalInputs(hub, areas)
            mc_zonal.simulate_zonal_blocks(z, draws=150, seed=seed, count=count)
        else:
            mc._simulate_blocks(hub, draws=150, seed=seed, count=count)
        seen = count.draws("ALL", "events")[of.ALL_LOAD].max()
        assert seen <= _one(hub, areas=areas) + 1e-6
        most = max(most, seen)
    assert most > WEEK_W + 1.0


def test_a_flat_load_that_is_never_short_reaches_a_low_figure():
    """None in 2,000 years of 1 in 10,000: 3.69 / 2,000 a year at most."""
    x = _inputs([_unit("a", 20.0, 1e-9, 1.0)], **YEAR)
    got = of.interruptions(x, draws=2000, seed=1)["by_period"]["ALL"][of.ALL_LOAD]
    assert got["most_by_one_outage"] == 1
    assert got["range"][0] == 0.0
    assert got["range"][1] == pytest.approx(3.689 / 2000, rel=0.01)


def test_a_grid_that_fills_a_changing_link_in_part_is_named():
    """A grid of 4 MW behind a Link of 100 MW that is out for the second half of the
    week. With 30 MW of the hub out, 6 MW of its own are left in that half and 10 MW
    in the first, each amid a load that swings every hour: 84 interruptions a week.
    The upper end holds one of the halves, so it has to say that it lacks something."""
    second = np.arange(168) >= 84
    swing = np.where(np.arange(168) % 2, 1.0, -1.0)
    load = np.where(second, 6.0 + swing / 2, 10.0 + swing)

    def site(other, planned=((0, second),)):
        hub, areas = _behind_a_grid(
            [_unit("plant", 4.0)],
            hub_units=[_unit("own", 6.0), _unit("other", other)],
            link=100.0,
            load=load,
        )
        return replace(hub, planned_out=planned), areas

    def count(hub, areas):
        got = of.interruptions(hub, areas=areas, draws=1)
        return got["by_period"]["ALL"]

    out = count(*site(0.0))[of.ALL_LOAD]["per_year"]
    assert out == pytest.approx(84 * WEEK_W)
    there = site(30.0)
    assert most_by_one_outage(*there)["ALL"][of.ALL_LOAD] < out
    assert of.GRID_LINK_CHANGES in count(*there)["upper_end_lacks"]
    # A Link of one size is taken as it is.
    assert of.GRID_LINK_CHANGES not in count(*site(30.0, ()))["upper_end_lacks"]
