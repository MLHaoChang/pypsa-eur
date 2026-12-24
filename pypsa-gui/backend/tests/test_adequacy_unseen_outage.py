# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How often one outage nobody drew could interrupt the load (integrated design, issue
04, part 3).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import mc, mc_zonal
from services.adequacy import outage_frequency as of
from services.adequacy.mc import PocketSpec
from services.adequacy.unseen_outage import _most, most_by_one_outage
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


def test_a_grid_area_short_of_supply_brings_its_own_load():
    day = DAY[:168]
    hub, areas = _behind_a_grid([_unit("plant", 30.0)])
    assert _one(hub, areas=areas) == pytest.approx(WEEK_W)
    grid = replace(areas[0].grid, residual=day)
    assert _one(hub, areas=(replace(areas[0], grid=grid),)) == pytest.approx(365.0)
    firm = replace(areas[0], firm_import_mw=day)
    assert _one(hub, areas=(firm,)) == pytest.approx(365.0)


def _pocket(load, **kw):
    return PocketSpec("it", (("feeder", 0.01, 100.0),), load, **kw)


def test_a_pocket_cut_off_has_a_load_of_its_own():
    day = DAY[:168]
    assert _one(_inputs([], load=day, pockets=(_pocket(day),))) == pytest.approx(365.0)
    # The hub's load is flat, so what is outside the pocket peaks by night: eight
    # nights, as the week begins and ends with one.
    assert _one(_inputs([], pockets=(_pocket(day),))) == pytest.approx(8 * WEEK_W)
    flat = _pocket(np.full(168, 5.0))
    assert _one(_inputs([], pockets=(flat,))) == pytest.approx(WEEK_W)
    narrow = _pocket(np.full(168, 5.0), feeder_mw=(day / 5.0,), back_mw=(FULL,))
    assert _one(_inputs([], pockets=(narrow,))) == pytest.approx(8 * WEEK_W)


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
