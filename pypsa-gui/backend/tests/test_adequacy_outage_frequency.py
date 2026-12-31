# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How often the load is interrupted (``outage_frequency``, integrated design,
issue 04), against formulas, by hand, and against the hours of the same draws.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import mc, run_up
from services.adequacy import outage_frequency as of
from services.adequacy.battery_relief import ReliefControl, Split
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec, mc_adequacy

WEEK_W = 8760.0 / 168.0
EVERY = (of.ALL_LOAD, of.CUT_LAST, of.CUT_FIRST)


def _unit(name, mw, q=0.0, mttr=72.0, **kw):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr, **kw)


def _rare(mw, per_year, mttr):
    """A unit that fails ``per_year`` times in a year of running."""
    return _unit("gen", mw, mttr / (mttr + 8760.0 / per_year), mttr)


def _inputs(units, storage=(), load=10.0, hours=168, weight=WEEK_W, **kw):
    return MCInputs(
        units=tuple(units),
        residual=np.resize(np.asarray(load, dtype=float), hours),
        weights=np.full(hours, float(weight)),
        periods=kw.pop("periods", (("ALL", 0, hours),)),
        storage=tuple(storage),
        **kw,
    )


def _battery(hours, mw=10.0):
    return StorageSpec("bat", mw, 10.0 * hours, 1.0, 1.0)


def _outage(*spans, hours=168):
    """A unit of 10 MW that never fails and is out in ``spans``."""
    up = np.ones(hours)
    for a, b in spans:
        up[a:b] = 0.0
    return _unit("sun", 10.0, profile=up)


def _count(inputs, draws=1, seed=0, critical=None, label="ALL"):
    """``(result of the period, the counter's yearly figure and its error)``."""
    got = of.interruptions(inputs, draws=draws, seed=seed, critical=critical)
    return got["by_period"][label]


def _drawn(inputs, draws, seed):
    count = of.Count()
    mc._simulate_blocks(inputs, draws=draws, seed=seed, count=count)
    x = count.draws("ALL", "events")[of.ALL_LOAD]
    return float(x.mean()), 1.96 * float(x.std(ddof=1)) / draws**0.5


def _formula(per_year, mttr, battery=0):
    """Exact where the battery is full when an outage starts: the outages a year
    that last longer than it."""
    up = 1.0 - mttr / (mttr + 8760.0 / per_year)
    return up * per_year * (1.0 - 1.0 / mttr) ** battery


@pytest.mark.parametrize("seed", [1, 2])
@pytest.mark.parametrize(
    "per_year, mttr, battery, draws",
    [
        (6.0, 24.0, 0, 20_000),
        (6.0, 24.0, 4, 20_000),
        (0.5, 48.0, 4, 60_000),
        # The transformer's repair, far longer than the week.
        (2.0, 1178.5, 4, 8_000),
        # A battery that lasts longer than most outages.
        (0.5, 48.0, 120, 180_000),
    ],
)
def test_a_week_counts_what_the_formula_says(per_year, mttr, battery, draws, seed):
    week = _inputs(
        [_rare(20.0, per_year, mttr)], [_battery(battery)] if battery else ()
    )
    mean, half = _drawn(week, draws, seed)
    assert abs(mean - _formula(per_year, mttr, battery)) < 1.6 * half
    assert half < 0.2 * mean


def test_an_outage_longer_than_the_week_is_not_counted_at_its_start():
    """1 in 65 years, 1,178.5 h: counting the ones running at hour 0 gives 0.12."""
    week = _inputs([_rare(20.0, 1 / 65, 1178.5)])
    mean, half = _drawn(week, 200_000, 1)
    assert abs(mean - _formula(1 / 65, 1178.5)) < 1.6 * half
    assert mean < 0.03


def test_a_week_with_a_battery_has_one_figure_for_the_hours():
    """Its hours start with what the weeks before left, as its count does."""
    got = of.interruptions(_inputs([_outage((10, 20))], [_battery(2)]), draws=1)
    assert "hours_per_year_carried" not in got["by_period"]["ALL"][of.ALL_LOAD]
    assert of.AS_THE_YEAR_BEFORE not in got["notes"]


def test_without_a_battery_only_the_step_before_the_week_is_needed():
    """Out in the week's last and first hours: one interruption a week, not two."""
    row = _count(_inputs([_outage((0, 5), (160, 168))]))[of.ALL_LOAD]
    assert row["per_year"] == pytest.approx(WEEK_W)
    assert row["hours_per_year"] == pytest.approx(13 * WEEK_W)


@pytest.mark.parametrize("battery", [0, 2])
def test_a_full_year_has_its_own_last_hours_before_it(battery):
    """Out over New Year and once in summer. With a battery the hours start full,
    as the study's do, the count with what the outage left."""
    year = _inputs(
        [
            replace(
                _outage((0, 5), (4000, 4006), (8750, 8760), hours=8760),
                capacity_mw=20.0,
            )
        ],
        [_battery(battery)] if battery else (),
        hours=8760,
        weight=1.0,
    )
    got = of.interruptions(year, draws=1)
    row = got["by_period"]["ALL"][of.ALL_LOAD]
    assert row["per_year"] == 2
    assert row["hours_per_year"] == 21 - 3 * battery
    # What the outage over New Year left in the battery: 2 h more.
    assert row.get("hours_per_year_carried") == (21 - 2 * battery if battery else None)
    assert (of.AS_THE_YEAR_BEFORE in got["notes"]) == bool(battery)


@pytest.mark.parametrize("battery", [0, 4])
def test_a_full_year_counts_what_the_formula_says(battery):
    year = _inputs(
        [_rare(20.0, 2.0, 600.0)],
        [_battery(battery)] if battery else (),
        hours=8760,
        weight=1.0,
    )
    mean, half = _drawn(year, 1500, 3)
    assert abs(mean - _formula(2.0, 600.0, battery)) < 1.6 * half


def test_two_units_that_must_both_be_out_against_the_exact_chain():
    a, b = _unit("a", 10.0, 0.1, 20.0), _unit("b", 10.0, 0.05, 10.0)
    week = _inputs([a, b])
    states = [(x, y) for x in (0, 1) for y in (0, 1)]  # 1: out

    def step(u, now, then):
        t = mc.transition_probs(u.q, u.mttr_hours)
        go = t.p_repair if now else t.p_fail
        return go if now != then else 1.0 - go

    chance = {
        s: (a.q if s[0] else 1 - a.q) * (b.q if s[1] else 1 - b.q) for s in states
    }
    exact = 8760 * sum(
        chance[s] * step(a, s[0], 1) * step(b, s[1], 1) for s in states if s != (1, 1)
    )
    mean, half = _drawn(week, 20_000, 4)
    assert abs(mean - exact) < 1.6 * half
    assert half < 0.05 * mean


def test_two_nights_in_one_outage_are_two_interruptions():
    night = [(h, h + 12) for h in (24, 48)]
    assert _count(_inputs([_outage(*night)]))[of.ALL_LOAD]["per_year"] == pytest.approx(
        2 * WEEK_W
    )


def test_a_battery_that_empties_inside_a_step_begins_one_interruption():
    """Two 3 h steps without supply, 4 h of battery: short in the last 2 of 6 h."""
    unit = replace(_outage((10, 12), hours=56), capacity_mw=20.0)
    week = _inputs(
        [unit], [_battery(4)], hours=56, weight=3 * WEEK_W, step_h=np.full(56, 3.0)
    )
    row = _count(week)[of.ALL_LOAD]
    assert row["per_year"] == pytest.approx(WEEK_W)
    assert row["hours_per_year"] == pytest.approx(2 * WEEK_W)


def test_an_interruption_goes_on_over_the_end_of_a_step():
    week = _inputs(
        [_outage((10, 13), hours=56)],
        hours=56,
        weight=3 * WEEK_W,
        step_h=np.full(56, 3.0),
    )
    row = _count(week)[of.ALL_LOAD]
    assert row["per_year"] == pytest.approx(WEEK_W)
    assert row["hours_per_year"] == pytest.approx(9 * WEEK_W)


def test_a_state_of_no_length_is_no_change():
    count = of.Count()
    count.new_batch((("ALL", 0, 1),), 1, [0])
    count.begin(1)
    on, off = np.array([[True]]), np.array([[False]])
    count.see("ALL", on, 1.0, 1.0, np.array([0.5]))
    count.see("ALL", off, 1.0, 1.0, np.array([1e-12]))
    count.see("ALL", on, 1.0, 1.0, np.array([0.5]))
    assert count.draws("ALL", "events")[of.ALL_LOAD].tolist() == [1.0]
    assert count.draws("ALL", "hours")[of.ALL_LOAD].tolist() == [1.0]


def test_two_sampled_weeks_each_have_the_step_before_them():
    """Out in the last hours of the first week and the first of the second: the
    second week's own last hour is supplied, so there an interruption begins."""
    unit = _outage((160, 168), (168, 172), hours=336)
    two = _inputs([unit], hours=336, weight=WEEK_W / 2, stretches=(168,))
    assert _count(two)[of.ALL_LOAD]["per_year"] == pytest.approx(WEEK_W)
    # Out at the end of the second week too: it was running when that began.
    unit = _outage((160, 168), (168, 172), (330, 336), hours=336)
    assert _count(replace(two, units=(unit,)))[of.ALL_LOAD][
        "per_year"
    ] == pytest.approx(WEEK_W)


def test_an_outage_running_at_the_start_of_the_second_week_is_not_counted():
    two = _inputs(
        [_rare(20.0, 0.5, 600.0)],
        [_battery(4)],
        hours=336,
        weight=WEEK_W / 2,
        stretches=(168,),
    )
    mean, half = _drawn(two, 10_000, 5)
    assert abs(mean - _formula(0.5, 600.0, 4)) < 1.6 * half


def test_periods_are_counted_apart_and_per_year():
    """The second stands for ten years."""
    weights = np.repeat([WEEK_W, 10 * WEEK_W], 168)
    both = _inputs(
        [_outage((10, 12), (200, 201), (220, 221), hours=336)],
        hours=336,
        periods=((2030, 0, 168), (2040, 168, 336)),
    )
    both = replace(both, weights=weights)
    got = of.interruptions(both, draws=1)["by_period"]
    assert got[2030][of.ALL_LOAD]["per_year"] == pytest.approx(WEEK_W)
    assert got[2040][of.ALL_LOAD]["per_year"] == pytest.approx(2 * WEEK_W)
    assert got[2040][of.ALL_LOAD]["hours_per_year"] == pytest.approx(2 * WEEK_W)


# -- the hours beside the count --


def _pocket(load, mw=10.0, hours=168, **kw):
    full = np.full(hours, mw)
    return PocketSpec(
        "it",
        (("feeder", 0.05, 30.0),),
        np.resize(load, hours).astype(float),
        feeder_mw=(full,),
        back_mw=(full,),
        **kw,
    )


def _fleet(**kw):
    return _inputs(
        [_unit("a", 8.0, 0.05, 30.0), _unit("b", 8.0, 0.1, 60.0)],
        load=[10.0, 12.0, 9.0],
        **kw,
    )


@pytest.mark.parametrize(
    "inputs",
    [
        _fleet(),
        _fleet(storage=[_battery(6)]),
        _fleet(storage=[_battery(6)], pockets=(_pocket([5.0], stores=("bat",)),)),
        _fleet(storage=[_battery(6)], step_h=np.full(168, 2.0), weight=WEEK_W),
        _fleet(hours=8760, weight=1.0),
        _fleet(hours=8760, weight=1.0, storage=[_battery(6)]),
        replace(
            _fleet(storage=[_battery(6)]),
            planned_states=((0.25, ((0, np.arange(168) < 48),)), (0.75, ())),
            planned_year=(0, 1, 1, 1),
        ),
        # The count splits the copies by their past: thirds of 0.7 round.
        replace(
            _fleet(),
            planned_states=((0.3, ((0, np.arange(168) < 48),)), (0.7, ())),
            planned_year=(0, 1, 1, 0, 1, 1, 1, 0, 1, 1),
        ),
    ],
    ids=[
        "week",
        "battery",
        "pocket",
        "steps of 2 h",
        "year",
        "year, battery",
        "windows",
        "windows, no battery",
    ],
)
def test_the_count_changes_no_figure(inputs):
    kw = dict(draws=60, max_draws=60, seed=11)
    plain = mc_adequacy(inputs, **kw)
    count = of.Count()
    assert mc_adequacy(inputs, count=count, **kw) == plain
    hours = count.draws("ALL", "hours")[of.ALL_LOAD]
    assert hours.mean() == pytest.approx(plain["lole_hours"], rel=1e-12)
    assert plain["lole_hours"] > 0
    got = of.interruptions(inputs, draws=60, seed=11)
    assert {**got["run"], "converged": None} == {**plain, "converged": None}
    row = got["by_period"]["ALL"][of.ALL_LOAD]
    assert row["hours_per_year"] == pytest.approx(plain["lole_hours"], rel=1e-12)
    assert 0 < row["per_year"] < row["hours_per_year"]


@pytest.mark.parametrize("hours", [168, 8760])
@pytest.mark.parametrize("storage", [[], [_battery(6)]], ids=["no store", "battery"])
@pytest.mark.parametrize("where", ["unit", "pocket"])
def test_the_count_changes_no_figure_of_a_rare_outage(hours, storage, where):
    """Every draw holds the outage, somewhere in the hours looked at: with other
    hours before them it would lie elsewhere (its upper end moved by 0.6 %)."""
    from services.adequacy.mc import with_certain_outage

    inputs = _fleet(hours=hours, weight=8760.0 / hours, storage=storage)
    if where == "unit":
        first, *rest = inputs.units
        inputs = replace(inputs, units=(with_certain_outage(first), *rest))
    else:
        pocket = _pocket([5.0], hours=hours)
        inputs = replace(
            inputs, pockets=(replace(pocket, certain=((("feeder",), 0.05, 30.0),)),)
        )
    kw = dict(draws=40, max_draws=40, seed=11)
    plain = mc_adequacy(inputs, **kw)
    assert plain["lole_hours"] > 0
    assert mc_adequacy(inputs, count=of.Count(), **kw) == plain


@pytest.mark.parametrize("hours", [600, 900], ids=["counting", "the hours"])
def test_a_batch_stopped_on_the_way_is_not_counted(hours):
    class Stop:
        """Read every hour: 336 of a batch for the count, then 168 for its hours."""

        looks = 0

        def is_set(self):
            self.looks += 1
            return self.looks > hours

    count = of.Count()
    got = mc_adequacy(
        _fleet(),
        draws=5,
        max_draws=50,
        batch=5,
        seed=1,
        cov_target=-1.0,
        stop_event=Stop(),
        count=count,
    )
    assert count.draws("ALL", "events")[of.ALL_LOAD].size == got["n_samples"] == 5


def test_a_maintenance_window_over_the_weeks_end_is_one_interruption():
    """Out in the last 8 h of the first of four weeks and the first 6 h of the
    second: 14 h, once in four weeks."""
    end, start = np.arange(168) >= 160, np.arange(168) < 6
    week = replace(
        _inputs([_unit("gen", 10.0)]),
        planned_states=((0.25, ((0, end),)), (0.25, ((0, start),)), (0.5, ())),
        planned_year=(0, 1, 2, 2),
    )
    row = _count(week)[of.ALL_LOAD]
    assert row["per_year"] == pytest.approx(WEEK_W / 4)
    assert row["hours_per_year"] == pytest.approx(14 * WEEK_W / 4)


def test_a_full_year_keeps_its_windows_in_the_hours_before_it():
    year = replace(
        _inputs([_unit("gen", 10.0)], hours=8760, weight=1.0),
        planned_out=((0, (np.arange(8760) < 6) | (np.arange(8760) >= 8752)),),
    )
    row = _count(year)[of.ALL_LOAD]
    assert (row["per_year"], row["hours_per_year"]) == (1, 14)


def test_the_hours_before_a_period_on_its_own():
    x = _inputs(
        [_unit("gen", 10.0)],
        load=np.arange(5.0),
        hours=5,
        weight=1.0,
        step_h=np.array([1.0, 2.0, 1.0, 2.0, 1.0]),
    )
    assert run_up.behind(x, 1, run_up.SPAN).tolist() == [4, 0, 1, 2, 3, 4]
    assert run_up.behind(x, 1, 2.0).tolist() == [3, 4, 0, 1, 2, 3, 4]
    assert run_up.behind(x, 1, 7.0).tolist() == [*range(5), *range(5)]
    assert run_up.behind(x, 1, 8.0).tolist() == [4, *range(5), *range(5)]
    longer = run_up.extend(x, 1, alone=2.0)
    assert longer.run_up == ((0, 2),)
    assert longer.weights.tolist() == [0, 0, 1, 1, 1, 1, 1]


def test_a_period_on_its_own_beside_one_that_is_repeated():
    """A full year, then a week for the year: each has its own kind of run-up."""
    x = _inputs(
        [_unit("gen", 10.0)],
        hours=8760 + 168,
        weight=1.0,
        periods=((2030, 0, 8760), (2035, 8760, 8928)),
    )
    x = replace(x, weights=np.repeat([1.0, WEEK_W], [8760, 168]))
    assert run_up.behind(x, 2, run_up.SPAN).tolist() == [
        8759,
        *range(8760),
        *[*range(8760, 8928)] * 3,
    ]
    longer = run_up.extend(x, 2, alone=run_up.SPAN)
    assert longer.run_up == ((0, 1), (8761, 8761 + 336))
    assert longer.periods == ((2030, 0, 8761), (2035, 8761, 8761 + 504))
    # Without ``alone`` the year has none, as before.
    assert run_up.extend(x, 2).run_up == ((8760, 8760 + 336),)


def test_a_shortfall_of_the_hub_in_long_steps_beside_a_pocket_that_is_supplied():
    up = np.ones(56)
    up[10:12] = 0.0
    full = np.full(56, 20.0)
    p = PocketSpec(
        "it",
        (("feeder", 0.0, 1.0),),
        np.full(56, 5.0),
        units=("own",),
        feeder_mw=(full,),
        back_mw=(full,),
    )
    x = _inputs(
        [_unit("own", 5.0), _unit("base", 10.0, profile=up)],
        load=15.0,
        hours=56,
        weight=3 * WEEK_W,
        step_h=np.full(56, 3.0),
        pockets=(p,),
    )
    row = _count(x)[of.ALL_LOAD]
    assert row["per_year"] == pytest.approx(WEEK_W)
    assert row["hours_per_year"] == pytest.approx(6 * WEEK_W)


# -- the critical load --


def _critical(hub=0.0, other=0.0, hours=168, **pockets):
    full = lambda x: np.resize(np.asarray(x, dtype=float), hours)  # noqa: E731
    return of.CriticalLoad(
        full(hub),
        full(other),
        {k: full(v[0]) for k, v in pockets.items()},
        {k: full(v[1]) for k, v in pockets.items()},
    )


def test_critical_load_cut_last_is_short_once_the_other_load_is_off():
    """4 MW missing of 10, 4 MW is other load: only the every-shortfall count."""
    x = _inputs([_unit("base", 6.0), replace(_outage((10, 20)), capacity_mw=4.0)])
    got = _count(x, critical=_critical(6.0, 4.0))
    assert got[of.CUT_LAST] == {"per_year": 0, "hours_per_year": 0, "draws_with_one": 0}
    assert got[of.CUT_FIRST]["per_year"] == pytest.approx(WEEK_W)
    assert got[of.CUT_FIRST]["hours_per_year"] == pytest.approx(10 * WEEK_W)
    assert got["critical"] == {"counts": [of.CUT_LAST, of.CUT_FIRST]}
    got = _count(x, critical=_critical(6.5, 3.5))
    assert got[of.CUT_LAST]["per_year"] == pytest.approx(WEEK_W)


def test_either_of_the_two_counts_can_be_the_larger_one():
    """Short through 48 h, beyond the other load only in the two nights."""
    load = np.where(np.arange(168) % 24 < 12, 10.0, 6.0)
    x = _inputs([_unit("base", 4.0), _outage((24, 72))], load=load)
    got = _count(x, critical=_critical(load - 5.0, 5.0))
    assert got[of.CUT_FIRST]["per_year"] == pytest.approx(WEEK_W)
    assert got[of.CUT_LAST]["per_year"] == pytest.approx(2 * WEEK_W)
    assert of.against_goal(got, WEEK_W) == {
        "state": of.NOT_DECIDED,
        "reason": of.ORDER_DECIDES,
    }
    assert of.against_goal(got, 2.01 * WEEK_W) == {"state": of.REACHED}
    assert of.against_goal(got, 0.99 * WEEK_W) == {"state": of.MISSED}
    # Exactly the goal reaches it.
    assert of.against_goal(got, got[of.CUT_LAST]["per_year"]) == {"state": of.REACHED}


def test_a_stated_order_leaves_one_count():
    load = np.where(np.arange(168) % 24 < 12, 10.0, 6.0)
    x = _inputs([_unit("base", 4.0), _outage((24, 72))], load=load)
    kw = dict(draws=1, critical=_critical(load - 5.0, 5.0))
    got = of.interruptions(x, cut_last=True, **kw)
    assert of.OTHER_ORDERS in of.interruptions(x, **kw)["notes"]
    assert of.OTHER_ORDERS not in got["notes"]
    row = got["by_period"]["ALL"]
    assert of.CUT_FIRST not in row
    assert row["critical"] == {"counts": [of.CUT_LAST]}
    assert of.against_goal(row, WEEK_W) == {"state": of.MISSED}


def _cut(hours=((10, 20),), load=5.0, hub=10.0, **kw):
    """A pocket whose feeder has 0 MW in ``hours``."""
    mw = np.full(168, 20.0)
    for a, b in hours:
        mw[a:b] = 0.0
    p = PocketSpec(
        "it",
        (("feeder", 0.0, 1.0),),
        np.full(168, float(load)),
        feeder_mw=(mw,),
        back_mw=(mw,),
        **kw,
    )
    return _inputs([_unit("base", 10.0)], load=hub, pockets=(p,))


@pytest.mark.parametrize(
    "critical, last, first",
    [
        (_critical(0.0, 5.0, it=(5.0, 0.0)), 1, 1),  # the pocket itself
        (_critical(5.0, 0.0, it=(0.0, 5.0)), 0, 0),  # only the other load in it
        (_critical(0.0, 5.0, it=(0.0, 5.0)), 0, 0),  # none is critical
        (_critical(0.0, 5.0, it=(1.0, 4.0)), 1, 1),  # part of it: all of it is missing
    ],
)
def test_a_pocket_of_its_own_counts_when_it_is_short(critical, last, first):
    got = _count(_cut(), critical=critical)
    assert got[of.ALL_LOAD]["per_year"] == pytest.approx(WEEK_W)
    assert got[of.CUT_LAST]["per_year"] == pytest.approx(last * WEEK_W)
    assert got[of.CUT_FIRST]["per_year"] == pytest.approx(first * WEEK_W)


def test_a_pocket_that_is_partly_supplied_loses_its_other_load_first():
    """5 MW behind a feeder with 3 MW left: 2 MW missing."""
    x = _cut()
    mw = np.where(x.pockets[0].feeder_mw[0] > 0, 20.0, 3.0)
    x = replace(x, pockets=(replace(x.pockets[0], feeder_mw=(mw,), back_mw=(mw,)),))
    got = _count(x, critical=_critical(0.0, 5.0, it=(3.0, 2.0)))
    assert (got[of.CUT_LAST]["per_year"], got[of.CUT_FIRST]["per_year"]) == (
        0,
        pytest.approx(WEEK_W),
    )
    got = _count(x, critical=_critical(0.0, 5.0, it=(3.5, 1.5)))
    assert got[of.CUT_LAST]["per_year"] == pytest.approx(WEEK_W)


def test_a_shortfall_of_the_hub_reaches_only_a_pocket_that_is_joined():
    """The hub lacks 5 MW throughout; the pocket has its own unit."""

    def site(q):
        full = np.full(168, 20.0)
        p = PocketSpec(
            "it",
            (("feeder", q, 1e6),),
            np.full(168, 5.0),
            units=("own",),
            feeder_mw=(full,),
            back_mw=(full,),
        )
        up = np.ones(168)
        up[10:20] = 0.0
        return _inputs(
            [_unit("own", 5.0), _unit("base", 10.0, profile=up)],
            load=15.0,
            pockets=(p,),
        )

    crit = _critical(0.0, 10.0, it=(5.0, 0.0))
    got = _count(site(0.0), critical=crit)
    assert got[of.CUT_FIRST]["per_year"] == pytest.approx(WEEK_W)
    assert got[of.CUT_LAST]["per_year"] == 0
    got = _count(site(0.999), draws=20, seed=1, critical=crit)  # cut off in all draws
    assert got[of.ALL_LOAD]["per_year"] == pytest.approx(WEEK_W)
    assert got[of.CUT_FIRST]["per_year"] == 0


def _joined(into, back, *, eff=(), own=5.0, stores=(), base=5.0, step=1.0, load=5.0):
    """``base`` MW of critical load in the hub without supply for 10 h, beside a
    pocket of ``load`` MW with ``own`` MW and a feeder of these sizes."""
    n = int(160 / step)
    up = np.ones(n)
    up[int(10 / step) : int(20 / step)] = 0.0
    pocket = PocketSpec(
        "it",
        (("feeder", 0.0, 1.0),),
        np.full(n, load),
        units=("own",),
        stores=tuple(s.name for s in stores),
        feeder_mw=(np.full(n, into),),
        back_mw=(np.full(n, back),),
        back_eff=eff and (np.full(n, eff[0]),),
    )
    # The surplus of the base unit charges the battery.
    unit = _unit("base", 40.0, profile=up)
    return _inputs(
        [_unit("own", own), unit],
        stores,
        load=base + load,
        hours=n,
        weight=step * 8760.0 / 160,
        pockets=(pocket,),
        **({} if step == 1.0 else {"step_h": np.full(n, step)}),
    )


@pytest.mark.parametrize("step", [1.0, 2.0])
@pytest.mark.parametrize(
    "site, short",
    [
        (dict(into=20.0, back=20.0), 0),
        (dict(into=2.0, back=0.0), 1),
        (dict(into=0.0, back=0.0), 1),
        (dict(into=20.0, back=4.9), 1),
        # It draws 3 MW, which it leaves to the hub, and sends 2 MW more.
        (dict(into=20.0, back=2.0, own=2.0, base=2.0), 0),
        (dict(into=20.0, back=1.9, own=2.0, base=2.0), 1),
        # It sends 3 MW of its own surplus as it is.
        (dict(into=20.0, back=5.0, own=8.0), 0),
        (dict(into=20.0, back=4.9, own=8.0), 1),
        # Ten percent lost on the way back: 5 MW cut are 4.5 MW there.
        (dict(into=20.0, back=20.0, eff=(0.9,), base=4.5), 0),
        (dict(into=20.0, back=20.0, eff=(0.9,), base=4.6), 1),
        # A battery that gives 2 MW fills that much of the way back.
        (dict(into=20.0, back=5.0, stores=(_battery(40, 2.0),)), 0),
        (dict(into=20.0, back=5.0, stores=(_battery(40, 2.0),), base=5.1), 1),
        (
            dict(
                into=20.0, back=5.0, eff=(0.9,), stores=(_battery(40, 2.0),), base=4.5
            ),
            0,
        ),
        (
            dict(
                into=20.0, back=5.0, eff=(0.9,), stores=(_battery(40, 2.0),), base=4.6
            ),
            1,
        ),
    ],
)
def test_other_load_in_a_pocket_helps_the_hub_by_what_gets_there(site, short, step):
    n = int(160 / step)
    critical = _critical(site.get("base", 5.0), 0.0, hours=n, it=(0.0, 5.0))
    got = _count(_joined(**site, step=step), critical=critical)
    assert got[of.ALL_LOAD]["per_year"] == pytest.approx(8760.0 / 160)
    assert got[of.CUT_LAST]["per_year"] == pytest.approx(short * 8760.0 / 160)
    assert got[of.CUT_FIRST]["per_year"] == pytest.approx(8760.0 / 160)


@pytest.mark.parametrize("step", ["whole step", "moment"])
@pytest.mark.parametrize("eff, left", [((), 1.0), ((0.9,), 0.9)])
def test_a_way_back_is_filled_by_both_parts_of_the_dispatch(eff, left, step):
    """5 MW may leave the pocket. Both batteries (2 MW each) serve the first
    3 MW, then the free one gives its last MW for the rest: 1 MW is left."""
    stores = (_battery(40, 2.0), replace(_battery(20, 2.0), name="free"))
    x = _joined(20.0, 5.0, eff=eff, stores=stores)
    _, run = mc._PocketRun.sample(x.pockets, x.units, 160, 1, 0)
    run.start_block(stores, 0, 160, any_series=False)
    need = run.split(12, np.array([9.0]))
    halves = Split(
        np.array([3.0 if not eff else 2.7]),
        need - 3.0,
        np.array([[False], [True]]),
        np.array([True]),
    )
    soc, one = np.array([[400.0], [200.0]]), np.ones(2)
    args = (12, need, soc, np.array([2.0, 2.0]), np.array([400.0, 200.0]), one, one)
    if step == "moment":
        run.flow(*args, halves)
    else:
        run.dispatch(*args, np.array([[1], [0]]), halves)
    assert run.frees(0, np.array([5.0])) == pytest.approx(left)


@pytest.mark.parametrize("back, first", [(0.0, 0), (20.0, 1)])
def test_a_pocket_that_gives_the_hub_nothing_is_not_cut_for_it(back, first):
    critical = _critical(0.0, 5.0, hours=160, it=(5.0, 0.0))
    got = _count(_joined(20.0, back), critical=critical)
    assert got[of.CUT_FIRST]["per_year"] == pytest.approx(first * 8760.0 / 160)
    assert got[of.CUT_LAST]["per_year"] == 0


@pytest.mark.parametrize("own, short", [(5.0, 0), (2.0, 1)])
def test_critical_load_that_draws_from_the_hub_is_short_with_it(own, short):
    """The hub has no supply and no critical load; the pocket has only that."""
    critical = _critical(0.0, 5.0, hours=160, it=(5.0, 0.0))
    got = _count(_joined(20.0, 20.0, own=own), critical=critical)
    assert got[of.CUT_LAST]["per_year"] == pytest.approx(short * 8760.0 / 160)


def test_two_pockets_without_a_store_both_help_the_hub():
    """5 MW critical in the hub; 2.5 MW of other load in each pocket."""
    x = _joined(20.0, 20.0, own=2.5, load=2.5)
    feeder = (("feeder b", 0.0, 1.0),)
    twin = replace(x.pockets[0], name="b", feeders=feeder, units=("own b",))
    x = replace(
        x,
        units=(*x.units, _unit("own b", 2.5)),
        residual=x.residual + 2.5,
        pockets=(*x.pockets, twin),
    )
    critical = _critical(5.0, 0.0, hours=160, it=(0.0, 2.5), b=(0.0, 2.5))
    got = _count(x, critical=critical)
    assert got[of.CUT_LAST]["per_year"] == 0
    got = _count(replace(x, residual=x.residual + 0.1), critical=critical)
    assert got[of.CUT_LAST]["per_year"] == pytest.approx(8760.0 / 160)


@pytest.mark.parametrize("step", [1.0, 2.0])
def test_the_critical_load_changes_no_figure_beside_a_way_back_with_losses(step):
    x = _joined(20.0, 5.0, eff=(0.9,), stores=(_battery(40, 2.0),), step=step)
    critical = _critical(5.0, 0.0, hours=int(160 / step), it=(0.0, 5.0))
    kw = dict(draws=1, max_draws=1, seed=1)
    plain = mc_adequacy(x, **kw)
    assert plain["eue_mwh"] == pytest.approx((5.0 - 0.9 * 2.0) * 10 * 8760.0 / 160)
    assert mc_adequacy(x, count=of.Count(critical), **kw) == plain


def test_a_pocket_is_followed_inside_a_step_too():
    """3 h steps, 4 h of battery in the pocket, 6 h cut off."""
    mw = np.full(56, 20.0)
    mw[10:12] = 0.0
    p = PocketSpec(
        "it",
        (("feeder", 0.0, 1.0),),
        np.full(56, 10.0),
        stores=("bat",),
        feeder_mw=(mw,),
        back_mw=(mw,),
    )
    x = _inputs(
        [_unit("base", 30.0)],
        [_battery(4)],
        load=20.0,
        hours=56,
        weight=3 * WEEK_W,
        step_h=np.full(56, 3.0),
        pockets=(p,),
    )
    got = _count(x, critical=_critical(0.0, 10.0, hours=56, it=(10.0, 0.0)))
    for s in EVERY:
        assert got[s]["per_year"] == pytest.approx(WEEK_W)
        assert got[s]["hours_per_year"] == pytest.approx(2 * WEEK_W)


def test_no_critical_load_does_not_apply():
    got = _count(_inputs([_outage((1, 2))]))
    assert got["critical"] == {"does_not_apply": of.NO_CRITICAL}
    assert of.CUT_LAST not in got


def test_less_than_a_year_on_its_own_has_no_yearly_figure():
    got = _count(_inputs([_outage((1, 2))], weight=1.0))
    assert got == {"not_judged": of.LESS_THAN_A_YEAR}


@pytest.mark.parametrize(
    "controls, grid, carried",
    [
        ((True, False), {"import_idx": (0,)}, True),
        ((True, True), {"import_idx": (0,)}, True),
        ((True, False), {"import_firm": (("cable", np.ones(168)),)}, True),
        ((True, False), {}, True),  # off the grid none is held
        ((False, False), {"import_idx": (0,)}, False),
        # Without knowing the connection all are held.
        ((True, False), {"import_idx": (0,), "connection_unknown": ("x",)}, False),
    ],
)
def test_batteries_do_not_take_turns_at_an_interruption(controls, grid, carried):
    """E4-60: two level batteries, of which one may serve what a failure leaves
    missing. Taking turns, the first and third site had 60 interruptions a year in
    outages that the batteries carry. Held, each day of an outage is one: 21."""
    control = ReliefControl(("cable",), 1.0, 0.0)
    stores = [
        replace(_battery(100, 5.0), name=f"b{i}", control=control if c else None)
        for i, c in enumerate(controls)
    ]
    # By day 5 MW from the batteries with nothing out, 8 MW with the unit out.
    load = np.repeat([13.0, 0.0], 12)
    x = _inputs([_unit("cable", 5.0), _rare(3.0, 12, 24)], stores, load=load, **grid)
    row = _count(x, draws=200)[of.ALL_LOAD]
    if carried:
        assert row["per_year"] == 0.0
    else:
        # Each lasts the twelve hours of a day, or what the outage has of them.
        assert 12 < row["per_year"] < 30
        assert row["hours_per_year"] / row["per_year"] == pytest.approx(9, abs=3)


def test_short_interruptions_are_not_judged_never_zero():
    got = of.interruptions(_inputs([_unit("gen", 20.0)]), draws=2)
    assert got["short_interruptions"] == {"not_judged": of.SHORT_NOT_JUDGED}
    assert got["n_samples"] == 2


def test_the_critical_load_is_read_from_the_network():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Carrier", ["AC", "heat"])
    n.add("Bus", ["hub", "it", "warm"], carrier=["AC", "AC", "heat"])
    n.add("Load", "server", bus="it", p_set=[5.0, 6.0, 7.0])
    n.add("Load", "fans", bus="it", p_set=1.0)
    n.add("Load", "office", bus="hub", p_set=2.0)
    n.add("Load", "gate", bus="hub", p_set=0.5)
    n.add("Load", "radiator", bus="warm", p_set=3.0)
    got = of.critical_load(n, ["server", "gate"], pocket_buses={"it": ["it"]})
    assert got.hub.tolist() == [0.5] * 3
    assert got.hub_other.tolist() == [2.0] * 3
    assert got.pockets["it"].tolist() == [5.0, 6.0, 7.0]
    assert got.pockets_other["it"].tolist() == [1.0] * 3
    got = of.critical_load(n, ["server"])
    assert got.hub.tolist() == [5.0, 6.0, 7.0]
    assert got.hub_other.tolist() == [3.5] * 3
    assert of.critical_load(n, ["radiator"]) is None
    assert of.critical_load(n, []) is None
    with pytest.raises(ValueError, match="nobody"):
        of.critical_load(n, ["nobody"])


def test_a_genset_that_is_out_when_the_grid_fails_against_a_count_by_hand():
    """The grid is away for 4 h and later for 3 h; a genset that is out one hour in ten
    has to take over. It is out at the start of each time with 0.1, and in each of the
    other five hours it can fail while it runs."""
    q, mttr = 0.1, 8.0
    week = _inputs([_outage((10, 14), (30, 33)), _unit("genset", 10.0, q, mttr)])
    fails = (1.0 - q) * mc.transition_probs(q, mttr).p_fail
    got = of.interruptions(week, draws=60_000, seed=4)
    row = got["by_period"]["ALL"][of.ALL_LOAD]
    assert row["per_year"] == pytest.approx((2 * q + 5 * fails) * WEEK_W, rel=0.02)
    assert row["hours_per_year"] == pytest.approx(7 * q * WEEK_W, rel=0.02)
    assert got["run"]["eue_mwh"] == pytest.approx(10.0 * 7 * q * WEEK_W, rel=0.02)


@pytest.mark.parametrize(
    "genset, battery, a_day",
    [
        # Per day: interruptions, hours short and MWh. The load is 60 MW.
        ((50.0, True), None, (2, 9, 90.0)),
        ((50.0, False), None, (2, 9, 540.0)),
        ((60.0, True), None, (0, 0, 0.0)),
        # Two hours of a battery beside the load shorten each time; behind the shut
        # cable it does nothing for the load.
        ((50.0, False), "grid", (2, 5, 300.0)),
        ((50.0, False), "windfarm", (2, 9, 540.0)),
    ],
    ids=["runs", "does not start", "large", "battery at the load", "battery cut off"],
)
def test_a_farm_behind_a_shut_cable_and_a_genset_by_hand(genset, battery, a_day):
    """Wind of 70 MW behind a cable that is shut for 6 h and later for 3 h a day (E4-38):
    the genset is all the load has then."""
    from services.adequacy.link_supply import sampled_fleet
    from tests.test_supply_connected import HOURS, hand_case

    shut = [*range(6, 12), *range(15, 18)]
    n = hand_case(np.where(np.isin(np.arange(HOURS), shut), 0.0, 1.0))
    size, starts = genset
    n.generators.at["diesel", "p_nom"] = size
    n.generators.at["diesel", "active"] = starts
    if battery:
        n.generators.at["wind", "p_nom"] = 130.0
        n.links["p_nom"] = 130.0
        n.add(
            "StorageUnit",
            "battery",
            bus=battery,
            p_nom=60.0,
            max_hours=2.0,
            carrier="battery",
        )
    for units in (n.generators, n.links, n.storage_units):
        units["outage_rate_value"], units["outage_rate_basis"] = 0.0, "FOR"
        units["mttr_hours"] = 24.0
    n.snapshot_weightings.loc[:, :] = 365.0
    got = of.interruptions(sampled_fleet(n), draws=2, seed=1)
    row = got["by_period"]["ALL"][of.ALL_LOAD]
    times, hours, mwh = a_day
    assert row["per_year"] == pytest.approx(365.0 * times)
    assert row["hours_per_year"] == pytest.approx(365.0 * hours)
    assert got["run"]["eue_mwh"] == pytest.approx(365.0 * mwh)
