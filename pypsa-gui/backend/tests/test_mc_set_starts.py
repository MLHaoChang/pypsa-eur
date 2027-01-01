# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-40: a genset that is called can fail to start (``services.adequacy.starts``)."""

from __future__ import annotations

import threading
from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import joint_unit_failures as juf
from services.adequacy import mc, outage_frequency, run_up, starts
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec, simulate

DAY = np.arange(24)
YEAR = 8760


def _set(name, mw=10.0, q=0.0, mttr=1.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _site(units, load, p, *, weight=1.0, storage=(), groups=(), **kw):
    """``p``: chance per start of every unit, or one per unit (None: not a set)."""
    load = np.asarray(load, dtype=float)
    chances = p if isinstance(p, (list, tuple)) else [p] * len(units)
    sets = tuple((i, x) for i, x in enumerate(chances) if x is not None)
    model = starts.Starts(sets, groups=tuple(groups))
    return MCInputs(
        units=tuple(units),
        residual=load,
        weights=np.full(load.size, weight),
        periods=(("ALL", 0, load.size),),
        storage=tuple(storage),
        starts=model if model.sets else None,
        **kw,
    )


def _evening(days, mw=10.0):
    """Needed for one hour a day, never in the first hour."""
    return np.tile(np.where(DAY == 18, mw, 0.0), days)


def _near(values, exact, k=4.0):
    assert abs(values.mean() - exact) < k * values.std() / values.size**0.5 + 1e-12


# ── by hand ─────────────────────────────────────────────────────────────────


def test_one_set_called_once_a_day_is_missing_in_p_of_the_calls():
    lole, eue = simulate(_site([_set("a")], _evening(50), 0.1), draws=4000, seed=1)
    _near(lole, 50 * 0.1)
    assert eue == pytest.approx(10 * lole)


def test_the_next_set_is_tried_in_the_same_hour():
    site = _site([_set("a"), _set("b")], _evening(50), 0.2)
    lole, _ = simulate(site, draws=4000, seed=1)
    _near(lole, 50 * 0.2**2)


def test_two_sets_needed_at_once():
    site = _site([_set("a"), _set("b")], _evening(50, 20.0), 0.2)
    lole, eue = simulate(site, draws=4000, seed=1)
    _near(lole, 50 * (1 - 0.8**2))
    _near(eue, 50 * 2 * 0.2 * 10)


def test_a_set_that_runs_on_does_not_start_again():
    load = np.where(np.arange(240) >= 5, 10.0, 0.0)
    lole, _ = simulate(_site([_set("a", mttr=1e-9)], load, 0.3), draws=4000, seed=1)
    # Repaired after an hour and called again: hours lost until one start holds.
    _near(lole, 0.3 / 0.7)


def test_a_failed_set_is_repaired_like_after_any_outage():
    load = np.where(np.arange(4000) >= 5, 10.0, 0.0)
    lole, _ = simulate(_site([_set("a", mttr=20.0)], load, 0.3), draws=4000, seed=1)
    _near(lole, 20 * 0.3 / 0.7)


def test_what_does_not_start_is_used_first():
    """The import covers the load, so the set is never called."""
    site = _site([_set("a"), _set("import", 10.0)], _evening(50), [0.9, None])
    assert simulate(site, draws=200, seed=1)[0].max() == 0.0


def test_a_battery_gives_last_and_covers_a_failed_start():
    bat = StorageSpec("bat", 10.0, 10.0, 1.0, 1.0)
    site = _site([_set("a")], _evening(50), 0.3, storage=[bat])
    # Full before the first call, refilled by the set over night (Q3a).
    assert simulate(site, draws=500, seed=1)[0].max() == 0.0


def test_an_import_outage_calls_the_set():
    load = np.full(2000, 10.0)
    link = _set("import", 10.0, 0.05, 10.0)
    lole, _ = simulate(_site([_set("a"), link], load, [0.25, None]), draws=2000, seed=3)
    # Failures of the Link per hour; each start fails until one holds (repair 1 h).
    fails = 0.95 * mc.transition_probs(0.05, 10.0).p_fail
    # The Link may be back before the set has started.
    back = 0.1
    lost = 0.25 / (1 - 0.25 * (1 - back))
    _near(lole, 1999 * fails * lost)


def test_a_set_out_for_maintenance_is_not_called():
    site = _site([_set("a"), _set("b")], _evening(10), [1e-12, 0.5])
    out = replace(site, planned_out=((0, np.ones(240, bool)),))
    lole, _ = simulate(out, draws=4000, seed=1)
    _near(lole, 10 * 0.5)


def test_steps_of_three_hours():
    load = np.tile([0.0, 0.0, 10.0, 0.0], 20)
    site = _site([_set("a", mttr=3.0)], load, 0.2, weight=3.0, step_h=np.full(80, 3.0))
    lole, _ = simulate(site, draws=4000, seed=1)
    _near(lole, 20 * 3 * 0.2)


# ── off, and the total ──────────────────────────────────────────────────────


def test_a_chance_of_zero_leaves_every_draw_as_it_was():
    units = [_set("a", 8.0, 0.05, 40.0), _set("b", 8.0, 0.1, 20.0)]
    load = 9 + 4 * np.sin(np.arange(168) / 4)
    bat = StorageSpec("bat", 3.0, 12.0, 0.9, 0.9)
    plain = _site(units, load, None, weight=YEAR / 168, storage=[bat])
    off = _site(units, load, 0.0, weight=YEAR / 168, storage=[bat])
    for a, b in zip(
        simulate(plain, draws=500, seed=4), simulate(off, draws=500, seed=4)
    ):
        assert np.array_equal(a, b)


def _shares(site, draws=15000, seed=7):
    """Per set the share of the time it is not to be had, and failed starts alone."""
    seen: dict = {}
    mc._simulate_blocks(starts.settled(site), draws=draws, seed=seed, starts_seen=seen)
    return seen["down"] / seen["hours"], seen["kept"] / seen["hours"]


GROUPS = {
    "mean": starts.Group((0, 1, 2, 3), ((2, 0.02), (4, 0.01)), ((2, 0.02), (4, 0.01))),
    "high": starts.Group((0, 1, 2, 3), ((2, 0.1), (4, 0.1)), ((2, 0.1), (4, 0.1))),
}


def _four(p, *, shared=None, load=9.5):
    units = [_set(x, 3.0, 0.05, 50.0) for x in "abcd"]
    week = np.tile(np.interp(DAY, [0, 6, 18, 23], [2, 4, load, 2]), 7)
    groups = [GROUPS[shared]] if shared else []
    return _site(units, week, p, weight=YEAR / 168, groups=groups)


@pytest.mark.parametrize("shared", [None, "mean", "high"])
@pytest.mark.parametrize("p", [0.0013, 0.0094, 0.0188])
def test_failed_starts_come_on_top_of_the_stated_outage_rate(p, shared):
    """GK A2, test 6: out of service = 1 - (1 - stated rate) x (1 - share a failed start keeps it away), the failed
    starts that hit it together with others among them."""
    down, blocked = _shares(_four(p, shared=shared))
    away = blocked / 0.95
    assert down == pytest.approx(1 - 0.95 * (1 - away), rel=0.05)
    # The first set runs through most of the week, the others stop every night.
    assert 0 < blocked[0] < blocked[1:].min()


@pytest.mark.parametrize("shared", [None, "mean", "high"])
def test_more_failed_starts_never_make_fewer_hours(shared):
    """GK A2, tests 1, 4 and 7: on the same random numbers."""
    chances = (0.0013, 0.0094, 0.0188, 0.05)
    hours = [
        simulate(_four(p, shared=shared), draws=4000, seed=3)[0].mean() for p in chances
    ]
    assert hours == sorted(hours) and hours[-1] > 1.1 * hours[0]


def test_failed_starts_can_take_a_set_out_for_longer_than_the_stated_rate():
    site = _site([_set("a", 10.0, 0.01, 60.0)], _evening(60), 0.2)
    settled = starts.settled(site)
    assert settled.units[0].q == pytest.approx(0.01)
    down, blocked = _shares(site)
    assert down[0] > blocked[0] > 0.01


def test_a_shared_failed_start_keeps_a_set_away_that_was_not_called():
    """GK A2, test 6: one set carries the load, and every failed start takes both."""
    both = starts.Group((0, 1), starts=((2, 1.0),))
    units = [_set("a", mttr=5.0), _set("b", mttr=5.0)]
    _down, blocked = _shares(_site(units, _evening(60), 0.1, groups=[both]))
    assert blocked[1] == pytest.approx(blocked[0], rel=0.05) and blocked[1] > 0.0


def test_a_failed_start_has_a_repair_time_of_its_own():
    load = np.where(np.arange(4000) >= 5, 10.0, 0.0)
    site = _site([_set("a", q=0.0, mttr=478.0)], load, 0.3)
    own = replace(site, starts=replace(site.starts, repair=(20.0,)))
    _near(simulate(own, draws=4000, seed=1)[0], 20 * 0.3 / 0.7)
    assert starts.key(own) != starts.key(site)


def test_the_run_says_how_often_each_set_starts():
    """Called once a day, and tried again the next hour or day after a failure."""
    site = _site([_set("a"), _set("b")], _evening(365), 0.1)
    res = mc.mc_adequacy(site, draws=200, max_draws=200, seed=1)
    a, b = (res["starts_made"]["per_year"][x] for x in "ab")
    assert a == pytest.approx(365, rel=0.01) and b == pytest.approx(36.5, rel=0.1)
    assert "“a” 365" in res["starts_made"]["text"]


#: GK A2, test 5: the share of the energy lost in a grid outage of so many hours by sets that fail to start in 0.94 %
#: of the calls and are out 37 h in 1,137 at any hour. Without the grid first, then all sets needed but the spare.
@pytest.mark.parametrize(("sets", "hours", "lost"), [
    (1, 24, 0.0402), (1, 72, 0.0371), (2, 24, 0.00156), (2, 72, 0.00142),
])  # fmt: skip
def test_the_energy_lost_in_a_grid_outage(sets, hours, lost):
    units = [_set(x, 10.0, 37 / 1137, 37.0) for x in "ab"[:sets]]
    load = np.r_[np.zeros(24), np.full(hours, 10.0)]
    known = _site(units, load, 0.0094)
    known = replace(known, starts=replace(known.starts, blocked=(1e-12,) * sets))
    # Two sets out at once are rare: with fewer draws chance alone is more than 5 %.
    runs = [
        simulate(known, draws=150_000, seed=x)[1].mean()
        for x in range(1 if sets == 1 else 20)
    ]
    assert np.mean(runs) / (10.0 * hours) == pytest.approx(lost, rel=0.05)


def test_a_cut_off_bus_with_a_battery_can_be_measured():
    load = np.full(48, 1.0)
    pocket = PocketSpec(
        "hall", (("f", 0.05, 10.0),), load, units=("own",), stores=("bat",)
    )
    battery = StorageSpec("bat", 1.0, 4.0, 1.0, 1.0)
    units = [_set("own", 1.0, 0.1, 4.0), _set("hub", 5.0)]
    site = _site(units, load, 0.1, storage=(battery,), pockets=(pocket,))
    down, blocked = _shares(site)
    assert down[0] - blocked[0] * 0.9 == pytest.approx(0.1, rel=0.1) and blocked[0] > 0
    assert simulate(site, draws=50, seed=1)[0].size == 50


def test_a_set_that_is_hardly_ever_called_keeps_its_rate_for_outages():
    load = np.zeros(YEAR)
    load[5000] = 10.0
    site = _site([_set("a", 10.0, 0.02, 50.0)], load, 0.1)
    assert starts.settled(site).units[0].q == pytest.approx(0.02, rel=0.1)
    lole, _ = simulate(site, draws=6000, seed=2)
    _near(lole, 1 - 0.98 * 0.9)


# ── with everything else the simulation does ────────────────────────────────


def test_a_week_costs_what_52_weeks_in_a_row_cost():
    units = [_set("a", 6.0, 0.04, 48.0), _set("b", 6.0, 0.04, 48.0)]
    load = np.tile(np.where((DAY >= 8) & (DAY < 20), 9.0, 2.0), 7)
    week = _site(units, load, 0.03, weight=YEAR / 168)
    n = 62 * 168
    year = replace(
        week,
        residual=np.resize(load, n),
        weights=np.where(np.arange(n) < 10 * 168, 0.0, YEAR / 8736),
        periods=(("ALL", 0, n),),
        starts=starts.Starts(week.starts.sets),
    )
    one, _ = simulate(week, draws=20000, seed=1)
    row, _ = simulate(year, draws=600, seed=2)
    noise = np.hypot(one.std() / 20000**0.5, row.std() / 600**0.5)
    assert abs(one.mean() - row.mean()) < 3.5 * noise


def test_two_weeks_apart_each_get_a_run_up_of_their_own():
    """The same week twice, each standing for half of the year, costs what it costs once."""
    units = [_set("a", 6.0, 0.04, 48.0), _set("b", 6.0, 0.04, 48.0)]
    load = np.tile(np.where((DAY >= 8) & (DAY < 20), 9.0, 2.0), 7)
    week = _site(units, load, 0.03, weight=YEAR / 168)
    twice = replace(
        _site(units, np.tile(load, 2), 0.03, weight=YEAR / 336), stretches=(168,)
    )
    one, _ = simulate(week, draws=20000, seed=1)
    two, _ = simulate(twice, draws=20000, seed=2)
    noise = np.hypot(one.std(), two.std()) / 20000**0.5
    assert abs(one.mean() - two.mean()) < 3.5 * noise
    # Each week forgets the other: half as much spread, not a long outage over both.
    assert two.std() == pytest.approx(one.std() / 2**0.5, rel=0.1)


def test_a_set_behind_a_must_stay_on_bus_starts_for_its_own_load():
    """The bus loses its only feeder in every hour a while; the hub needs nothing."""
    load = np.full(2000, 5.0)
    units = [_set("hub", 100.0), _set("own", 5.0)]
    pocket = PocketSpec("hall", (("f", 0.05, 10.0),), load, units=("own",))
    site = _site(units, load, [None, 0.25], pockets=(pocket,))
    lole, _ = simulate(site, draws=2000, seed=3)
    fails = 0.95 * mc.transition_probs(0.05, 10.0).p_fail
    _near(lole, 1999 * fails * 0.25 / (1 - 0.25 * 0.9))


def test_a_taken_out_set_leaves_the_others_draws_alone():
    """ELCC compares fleets on the same random numbers."""
    units = [_set(x, 10.0, 0.05, 20.0) for x in "ab"]
    site = _site(units, _evening(100), [0.1, 0.1])
    with_b, _ = simulate(site, draws=800, seed=5)
    without, _ = simulate(site, draws=800, seed=5, exclude=frozenset({1}))
    assert (without >= with_b).all() and without.mean() > with_b.mean()


# ── failing together ────────────────────────────────────────────────────────

#: Of a failed start (0.2) 0.3 is shared. Each set finds half of the causes that
#: take both: a call ends in 0.14 for its own cause, in 0.03 for a shared one.
PAIR = starts.Group((0, 1), starts=((2, 0.3),))


def test_a_shared_cause_keeps_the_second_set_from_starting():
    site = _site([_set("a"), _set("b")], _evening(50), 0.2, groups=[PAIR])
    lole, _ = simulate(site, draws=8000, seed=1)
    _near(lole, 50 * (0.03 + 0.14 * 0.17))


def test_two_sets_called_at_once():
    site = _site([_set("a"), _set("b")], _evening(50, 20.0), 0.2, groups=[PAIR])
    lole, eue = simulate(site, draws=8000, seed=1)
    _near(lole, 50 * (0.17 + 0.83 * 0.17))
    _near(eue, 50 * 10 * (0.03 * 2 + 0.14 * 1.17 + 0.83 * 0.17))


def test_a_shared_cause_waits_for_the_set_that_is_called_later():
    """Set b is called an hour after a, and the repair takes two weeks."""
    units = [_set(x, 10.0, mttr=336.0) for x in "ab"]
    load = np.zeros(48)
    load[10], load[11] = 10.0, 20.0
    site = _site(units, load, 0.2, groups=[PAIR])
    # As measured already: nothing is under repair at the start.
    known = replace(site.starts, blocked=(1e-12, 1e-12))
    _, eue = simulate(replace(site, starts=known), draws=30000, seed=1)
    # b steps in for a at 10 h, and is called at 11 h in any case.
    at_10 = 0.03 + 0.14 * 0.17
    at_11 = 0.03 * 2 + 0.14 * 1.17 + 0.83 * 0.17
    assert eue.mean() == pytest.approx(10 * (at_10 + at_11), rel=0.02)


def test_sets_that_run_fail_together_and_are_repaired_one_by_one():
    units = [_set(x, 10.0, 0.05, 20.0) for x in "ab"]
    group = starts.Group((0, 1), running=((2, 0.4),))
    load = np.full(4000, 10.0)
    site = _site(units, load, 0.0, groups=[group])
    lole, _ = simulate(site, draws=3000, seed=2)
    down, _held = _shares(site, draws=3000)
    assert down == pytest.approx([0.05] * 2, rel=0.03)
    # By hand, the two sets as four states: which of them is out.
    fail = mc.transition_probs(0.05, 20.0).p_fail * 0.95 / (1 - 0.05)
    repair, both = 1 / 20, 0.4 * fail
    own = fail - both
    rates = np.zeros((4, 4))  # 1: a out, 2: b out, 3: both
    for state in range(4):
        for bit in (1, 2):
            rates[state, state ^ bit] += repair if state & bit else own
        if state != 3:
            rates[state, 3] += both
    rates -= np.diag(rates.sum(axis=1))
    chance = np.linalg.lstsq(
        np.vstack([rates.T, np.ones(4)]), np.array([0, 0, 0, 0, 1.0]), rcond=None
    )[0]
    assert lole.mean() / 4000 == pytest.approx(chance[3], rel=0.08)


def test_of_four_sets_out_together_the_first_is_back_after_a_quarter_of_the_repair_time():
    """NUREG/CR-6890 vol. 2 p. 31: each with its own repair time, the shorter one counts."""
    units = [_set(x, 10.0, 0.002, 40.0) for x in "abcd"]
    group = starts.Group((0, 1, 2, 3), running=((4, 0.9),))
    site = _site(units, np.full(4000, 10.0), 0.0, groups=[group])
    lole, _ = simulate(site, draws=6000, seed=4)
    events = 0.9 * mc.transition_probs(0.002, 40.0).p_fail * 4000
    assert lole.mean() / events == pytest.approx(40.0 / 4, rel=0.12)


def test_a_cause_that_takes_two_of_four_running_sets_comes_twice_as_often_as_one_set_meets_it():
    units = [_set(x, 10.0, 0.002, 40.0) for x in "abcd"]
    # A small share: with a large one the kept total alone would nearly set it right.
    group = starts.Group((0, 1, 2, 3), running=((2, 0.3),))
    # Three of four are needed: short from the event until the first of the two is back.
    site = _site(units, np.full(4000, 30.0), 0.0, groups=[group])
    alone = _site(units, np.full(4000, 30.0), 0.0)
    lole, by_chance = (simulate(x, draws=8000, seed=4)[0].mean() for x in (site, alone))
    events = 4 / 2 * 0.3 * mc.transition_probs(0.002, 40.0).p_fail * 4000
    assert (lole - by_chance) / events == pytest.approx(40.0 / 2, rel=0.12)


@pytest.mark.parametrize("size", [2, 3, 4, 6, 9])
def test_a_cause_takes_each_set_in_its_share_of_the_failures(size):
    table = {k: 2.0**-k for k in range(2, min(size, 6) + 1)}
    hits, n = np.zeros((size, 7)), 0
    chances = tuple((k, size / k * x / 10) for k, x in table.items())
    for v in (np.arange(40000) + 0.5) / 40000 * sum(x for _k, x in chances):
        k, rest = starts._which(chances, v)
        hits[starts._partners(range(size), k, rest), k] += 1
        n += 1
    rate = hits / n * sum(x for _k, x in chances) * 10
    for k, x in table.items():
        assert rate[:, k] == pytest.approx([x] * size, rel=0.02)


def test_the_sources_largest_event_takes_a_larger_plant_whole():
    """GK A2: the smaller events keep the figures of eight, and what takes all of the eight takes the whole plant."""
    for mode in ("start", "run"):
        nine, eight = (
            dict(juf.joint_shares(m, mode, high=True).of_one()) for m in (9, 8)
        )
        assert nine.pop(9) == pytest.approx(eight.pop(8))
        assert nine == pytest.approx(eight)


@pytest.mark.parametrize("high", [False, True])
@pytest.mark.parametrize("m", [2, 3, 4, 6])
def test_the_events_hit_as_many_sets_as_the_sets_fail(m, high):
    """GK A2: events that take k of m come m x alpha_k / (alpha_1 + sum of k x
    alpha_k) x the rate of one set, and the sets hit are m x that rate."""
    alpha = {k: x[1 + high] for k, x in juf.RUNNING[m].items()}
    alpha[1] = 1.0 - sum(alpha.values())
    whole = sum(k * x for k, x in alpha.items())
    share = dict(juf.joint_shares(m, "run", high=high).of_one())
    events = {k: m / k * x for k, x in share.items()}
    for k, x in events.items():
        assert x == pytest.approx(m * alpha[k] / whole)
    events[1] = m * (1.0 - sum(share.values()))
    assert events[1] == pytest.approx(m * alpha[1] / whole)
    assert sum(k * x for k, x in events.items()) == pytest.approx(m)


def test_the_stated_rate_holds_every_kind_of_failure_but_failed_starts():
    units = [_set(x, 3.0, 0.05, 48.0) for x in "abcd"]
    load = np.tile(np.interp(DAY, [0, 6, 18, 23], [2, 4, 9.5, 2]), 7)
    many = starts.Group(
        (0, 1, 2, 3),
        starts=((2, 0.1), (3, 0.05), (4, 0.05)),
        running=((2, 0.1), (3, 0.05), (4, 0.05)),
    )
    site = _site(units, load, 0.01, weight=YEAR / 168, groups=[many])
    down, blocked = _shares(site)
    assert down == pytest.approx(0.05 + blocked, rel=0.08)
    # Where one set is enough, only a cause that takes several matters.
    light = replace(site, residual=load / 4)
    alone = replace(light, starts=starts.Starts(site.starts.sets))
    lone, _ = simulate(alone, draws=4000, seed=1)
    together, _ = simulate(light, draws=4000, seed=1)
    assert together.mean() > 5 * lone.mean()


@pytest.mark.parametrize("m", [2, 3, 4, 6])
def test_the_sets_a_failed_start_hits_add_up_to_the_failed_starts(m):
    """GK A2: engines hit = the chance per start x all starts, whatever is shared."""
    share = tuple((k, 0.6 / (m - 1)) for k in range(2, m + 1))
    units = [_set(x, 10.0) for x in "abcdef"[:m]]
    site = _site(units, _evening(60, 10.0 * m), 0.05,
                 groups=[starts.Group(tuple(range(m)), starts=share)])  # fmt: skip
    seen: dict = {}
    known = replace(site.starts, blocked=(1e-12,) * m)
    mc._run_blocks(replace(site, starts=known), draws=20000, seed=3, starts_seen=seen)
    # Repaired after an hour, so each hit counts one hour. A cause found while a set
    # is still to be called keeps it from trying: a little less than all of them.
    per_start = (seen["blocked"] / seen["hours"] * 24).mean()
    assert 0.05 * 0.97 < per_start < 0.05 * 1.01


def test_a_set_can_be_away_already_when_a_stretch_begins():
    """``blocked``: the share of time a failed start keeps it away, as measured before."""
    site = _site([_set("a", mttr=1e9)], np.full(3, 10.0), 0.0)
    away = replace(site, starts=replace(site.starts, blocked=(0.3,)))
    lole, _eue = next(iter(mc._run_blocks(away, draws=20000, seed=1).values()))
    assert set(np.unique(lole)) == {0.0, 3.0}
    _near(lole / 3, 0.3)


def test_a_run_up_leaves_the_counted_steps_their_numbers():
    """More hours before the ones that count don't change which starts of those fail."""
    units = [_set("a", mttr=1e-9), _set("b", mttr=1e-9)]
    load = np.tile([10.0, 0.0], 30)
    model = replace(_site(units, load, 0.3).starts, blocked=(0.0, 0.0))

    def fails(before: int):
        site = _site(units, np.concatenate([np.zeros(before), load]), 0.3)
        site = replace(site, starts=model, run_up=((0, before),) if before else ())
        up = {i: np.ones((site.residual.size, 500), bool) for i in range(2)}
        run = starts.Run(site, up, 500, 7)
        run.start_block(0)
        spare = site.residual[:, None] - 20.0 + np.zeros(500)
        lost = [run.step(h, spare[h]) - spare[h] for h in range(site.residual.size)]
        return np.array(lost[before:])

    assert 0.0 < fails(4).mean() < 10.0
    np.testing.assert_array_equal(fails(4), fails(40))


def test_a_long_run_is_simulated_in_parts_and_takes_all_its_draws(monkeypatch):
    """One block of 80,000 draws of a staged site took more memory than a computer has."""
    sizes, real = [], mc._simulate_blocks

    def seen(inputs, *, draws, **kw):
        sizes.append(draws)
        return real(inputs, draws=draws, **kw)

    monkeypatch.setattr(mc, "_simulate_blocks", seen)
    inputs = _site([_set("a")], _evening(2), 0.1)
    for draws, parts in ((500, [500]), (5000, [2000, 2000, 1000])):
        sizes.clear()
        res = mc.mc_adequacy(inputs, seed=1, **mc.exactly(draws))
        assert (res["n_samples"], sizes) == (draws, parts)


def test_the_figures_do_not_depend_on_the_size_of_the_blocks():
    """GK A2: each block draws from a stream of its own, so the runs aren't equal, but each mean lies in the other's
    range."""
    inputs = _site(
        [_set("a", q=0.05, mttr=12.0), _set("b", q=0.05, mttr=12.0)],
        np.tile(np.interp(DAY, [0, 6, 18, 23], [2, 4, 14, 2]), 7),
        0.05,
        storage=[StorageSpec("s", 4.0, 8.0, 0.9, 0.9)],
    )
    one, three = (
        mc.mc_adequacy(
            inputs, seed=5, draws=n, max_draws=6000, batch=2000, cov_target=-1.0
        )
        for n in (6000, 2000)
    )
    assert one["n_samples"] == three["n_samples"] == 6000
    for mean, ci in (("lole_hours", "lole_ci"), ("eue_mwh", "eue_ci")):
        assert one[mean] > 0.0
        assert three[ci][0] <= one[mean] <= three[ci][1]
        assert one[ci][0] <= three[mean] <= one[ci][1]


@pytest.mark.parametrize("cache", ["loop", "credit"])
def test_plans_that_differ_only_in_their_starts_share_no_stored_result(cache):
    from services.adequacy import elcc
    from services.adequacy.coupling import snapshot_hash

    sampling = dict(draws=500, seed=0, cov_target=0.0, max_draws=500, batch=500)
    read = {
        "loop": snapshot_hash,
        "credit": lambda site: elcc.baseline_key(site, **sampling),
    }[cache]
    units, load = [_set("a", q=0.05), _set("b", q=0.05)], np.full(48, 8.0)
    never, some, more = (read(_site(units, load, p)) for p in (0.0, 0.01, 0.02))
    assert len({never, some, more}) == 3
    assert some == read(_site(units, load, 0.01))


# ── how often the load is interrupted (issue 04) ────────────────────────────


@pytest.mark.parametrize("mttr", [1.0, 30.0])
def test_every_call_without_a_start_is_an_interruption(mttr):
    """One hour a day: the load is off in between, however long the repair takes."""
    site = _site([_set("a", mttr=mttr)], _evening(365), 0.1)
    got = outage_frequency.interruptions(site, draws=400, seed=1)
    year = got["by_period"]["ALL"]["all_load"]
    # Counted in a run of its own, with the year before it; the hours are those of the study.
    alone = mc.mc_adequacy(site, draws=400, max_draws=400, seed=1, cov_target=-1.0)
    assert year["hours_per_year"] == alone["lole_hours"]
    assert year["per_year"] == pytest.approx(alone["lole_hours"], rel=0.02)
    assert outage_frequency.STARTS_NOT_IN_IT in got["notes"]


def test_a_repair_that_goes_on_is_one_interruption():
    """Called at hour 5 and needed from then on: a second start that fails begins nothing new."""
    load = np.where(np.arange(8760) >= 5, 10.0, 0.0)
    site = _site([_set("a", mttr=20.0)], load, 0.3)
    year = outage_frequency.interruptions(site, draws=4000, seed=1)["by_period"]["ALL"]
    assert year["all_load"]["per_year"] == pytest.approx(0.3, abs=0.03)
    assert year["all_load"]["hours_per_year"] == pytest.approx(20 * 0.3 / 0.7, rel=0.1)


def test_the_count_has_a_year_before_it_where_a_set_can_be_under_repair(monkeypatch):
    site, asked = _site([_set("a")], _evening(365), 0.1), []
    real = run_up.before_alone

    def before(x, *, stores):
        asked.append(real(x, stores=stores))
        return asked[-1]

    monkeypatch.setattr(run_up, "before_alone", before)
    for x in (site, replace(site, starts=None)):
        outage_frequency.interruptions(x, draws=5, seed=1)
    assert asked == [run_up.HOURS_PER_YEAR, run_up.SPAN]


def test_without_sets_nothing_is_said_of_starts():
    site = _site([_set("a")], _evening(365), None)
    got = outage_frequency.interruptions(site, draws=5, seed=1)
    assert outage_frequency.STARTS_NOT_IN_IT not in got["notes"]


@pytest.mark.parametrize(
    "shares, sets", [(((2, 1.0),), 2), (((1, 0.5), (2, 0.2), (4, 0.3)), 4)]
)
def test_shared_failures_of_the_past_begin_as_they_are_in_the_long_run(shares, sets):
    """How many sets are out together at the first step is what a long simulation settles at. It began with every set
    of a cause out, so a year with repairs of 478 h needed 16 weeks before each week to forget it."""
    n, draws, rate, repair = sets, 40_000, 0.004, 0.02
    run = starts.Run.__new__(starts.Run)
    run.draws, run.past = draws, np.random.default_rng(3)
    run.struck = np.zeros((n, draws), dtype=bool)
    chances = tuple((k, x * rate) for k, x in shares)
    mine, each = np.arange(n), np.full(n, repair)
    run._struck_before(mine, chances, each)
    first = np.bincount(run.struck.sum(axis=0), minlength=n + 1) / draws

    # The same causes step by step, from nothing under repair.
    rng, out = np.random.default_rng(4), np.zeros((n, draws), dtype=bool)
    run.struck = out
    for _ in range(400):
        out &= rng.random(out.shape) >= repair
        run._strike(mine, chances, rng.random(draws))
    long = np.bincount(out.sum(axis=0), minlength=n + 1) / draws
    assert long[2] > 0.02
    np.testing.assert_allclose(first, long, atol=5 * np.sqrt(0.25 / draws))
    assert first[2:] == pytest.approx(
        long[2:], abs=5 * np.sqrt(long[2:].max() / draws) + 1e-4
    )


def test_as_many_sets_are_out_together_from_the_first_step_on_with_a_planned_stop():
    """GK A2: the whole simulation, not its parts. Two sets of four share causes that keep them out for 60 h on
    average; one is stopped on purpose in the second and third day. How often 0, 1, 2 ... sets are out for a shared
    cause is the same in the first step as in the last, which a long run has settled."""
    hours, draws = 240, 20_000
    up = {k: np.ones((hours, draws), dtype=bool) for k in range(4)}
    up[1][24:72] = False
    group = starts.Group((0, 1, 2, 3), running=((2, 0.3), (4, 0.2)))
    units = [_set(x, 10.0, 0.02, 60.0) for x in "abcd"]
    site = _site(units, np.full(hours, 5.0), 0.01, groups=[group])
    model = replace(starts.settled(site).starts, running=(0.05,) * 4)
    run = starts.Run(replace(site, starts=model), up, draws, np.random.SeedSequence(3))
    run.start_block(0)
    seen = {}
    for h in range(hours):
        if h in (0, 48, hours - 1):
            seen[h] = (
                np.bincount(run.struck.sum(axis=0), minlength=5) / draws,
                run.struck.mean(axis=1),
            )
        run.step(h, np.full(draws, 5.0 - 10.0 * sum(x[h, 0] for x in up.values())))
    (first, each), *others = seen.values()
    assert first[4] > 0.002 and first[2] > 0.005
    for together, alone in others:
        assert together == pytest.approx(first, abs=5 * np.sqrt(0.25 / draws))
        assert together[2:] == pytest.approx(first[2:], abs=5 * np.sqrt(2 * first[2] / draws))  # fmt: skip
        assert alone == pytest.approx(each, abs=5 * np.sqrt(2 * each.max() / draws))


@pytest.mark.parametrize("draws", [1, 7, 300])
def test_hours_that_call_no_set_are_worked_out_the_short_way_with_the_same_figures(
    draws, monkeypatch
):
    """Most hours of a site with a grid. Every figure of every hour is compared with the long way, to the last bit."""
    hours, rng = 400, np.random.default_rng(5)
    up = {k: rng.random((hours, draws)) > 0.1 for k in range(4)}
    group = starts.Group((0, 1, 2, 3), running=((2, 0.3), (4, 0.2)), starts=((2, 0.4),))
    units = [_set(x, mw, 0.02, 60.0) for x, mw in zip("abcd", (10.1, 7.3, 0.0, 3.7))]
    site = _site(units, np.full(hours, 5.0), 0.1, groups=[group])
    model = replace(starts.settled(site).starts, running=(0.05,) * 4)
    site = replace(site, starts=model)
    # A connection beside them that is lost now and then: load less all that is up.
    grid = np.where(rng.random((hours, draws)) > 0.001, 30.0, 0.0)
    own = sum(units[k].capacity_mw * x for k, x in up.items())
    deficit = 12.3 - grid - own
    short, real = [], starts.Run._idle

    def run_through():
        run, seen = starts.Run(site, up, draws, np.random.SeedSequence(3)), {}
        run.start_block(0)
        out = []
        for h in range(hours):
            rest = run.step(h, deficit[h])
            run.count(h, seen, 1.0)
            state = (run.struck, run.blocked, run.running, run.held, run.called)
            out.append([np.array(x) for x in (rest, *state)])
        return out, seen

    monkeypatch.setattr(
        starts.Run, "_idle", lambda *a: short.append(real(*a)) or short[-1]
    )
    quick = run_through()
    assert 0 < sum(short) and (draws == 1 or sum(short) < hours)
    monkeypatch.setattr(starts.Run, "_idle", lambda *a: False)
    slow = run_through()
    for a, b in zip(quick[0], slow[0]):
        for x, y in zip(a, b):
            np.testing.assert_array_equal(x, y)
    assert quick[1].keys() == slow[1].keys()
    for key, x in quick[1].items():
        np.testing.assert_array_equal(x, slow[1][key])


@pytest.mark.parametrize("many", [2, 30])
def test_the_memory_of_many_sets_stays_within_its_limit(many, monkeypatch):
    """The state of each set in each hour and draw is kept, so a batch counts the sets as well (Security): in the
    measurement, the run-up and the study."""
    from services.adequacy import enough_draws

    monkeypatch.setattr(run_up, "SET_CELLS", 10_000_000)
    monkeypatch.setattr(run_up, "TRIAL_DRAWS", 100)
    for name, small in (
        ("MEASURE_DRAWS", 400),
        ("MEASURE_ROUNDS", 1),
        ("MEASURE_REPEATS", 1),
    ):
        monkeypatch.setattr(starts, name, small)
    sizes, real, stop = [], starts.Run.__init__, threading.Event()

    def seen(self, *a, **kw):
        real(self, *a, **kw)
        sizes.append(self.up.size)
        if len(sizes) > 11:
            stop.set()  # also between batches and within one

    monkeypatch.setattr(starts.Run, "__init__", seen)
    units = [_set(f"u{k}", 20.0 / many, 0.02, 10.0) for k in range(many)]
    battery = StorageSpec("bat", 2.0, 4.0, 0.95, 0.95)
    site = _site(units, np.full(168, 15.0), 0.02, weight=52.0, storage=[battery])
    try:
        enough_draws.draw_plan(
            lambda hub, _areas, **kw: mc.mc_adequacy(hub, **kw), site, 3.0, first=2000, stop_event=stop,
        )  # fmt: skip
    except mc.BatchStopped:
        pass
    assert max(sizes) <= 10_000_000 and len(sizes) in (6, 12)
    assert many == 2 or max(sizes) > 5_000_000


def test_the_measuring_runs_are_split_to_stay_within_the_memory_limit(monkeypatch):
    """Alone, without the run-up and the study (second pass (18)): 30 sets, a week and 400 draws are 4 million cells."""
    monkeypatch.setattr(run_up, "SET_CELLS", 1_000_000)
    monkeypatch.setattr(starts, "MEASURE_DRAWS", 400)
    monkeypatch.setattr(starts, "MEASURE_ROUNDS", 1)
    monkeypatch.setattr(starts, "MEASURE_REPEATS", 1)
    units = [_set(f"u{k}", 1.0, 0.02, 10.0) for k in range(30)]
    site = _site(units, np.full(168, 15.0), 0.02, weight=52.0)
    sizes, drawn, alone = [], [], starts._alone(None)

    def run(inputs, draws, seed, seen):
        sizes.append(len(inputs.starts.sets) * inputs.residual.size * draws)
        drawn.append((draws, seed))
        alone(inputs, draws, seed, seen)

    starts._measure(site, run)
    assert max(sizes) <= 1_000_000 and sum(k for k, _seed in drawn) == 400
    assert len({seed for _k, seed in drawn}) == len(drawn) > 1


def test_what_comes_about_in_every_draw_is_not_measured_in_a_pocket_either():
    """Else the sets would seem to be called far more often than they are (second pass (18))."""
    site = _site([_set("a", 10.0, 0.02, 10.0)], np.full(168, 5.0), 0.02)
    feeder = ((("feeder",), 0.05, 30.0),)
    pocket = PocketSpec("hall", (("f", 0.05, 10.0),), np.full(168, 2.0), certain=feeder)
    plain = mc.without_certain_outages(replace(site, pockets=(pocket,)))
    assert plain.pockets[0].certain == () and pocket.certain == feeder


@pytest.mark.parametrize("q, repair", [(0.99999, 1e6), (0.99999, 1e300), (0.01, 1e300)])
def test_shared_failures_of_the_past_have_a_limit_at_very_long_repairs(
    q, repair, monkeypatch
):
    """A later cause takes a set again, so what came long before it is not drawn (Security)."""
    came, real = [], starts._partners
    monkeypatch.setattr(starts, "_partners", lambda *a: came.append(1) or real(*a))
    group = starts.Group((0, 1, 2), starts=((2, 0.02),), running=((2, 0.03), (3, 0.02)))
    site = _site(
        [_set(x, 10.0, q, repair) for x in "abc"],
        np.full(168, 15.0),
        0.01,
        groups=[group],
    )
    lole, _eue = simulate(site, draws=50, seed=1)
    assert np.isfinite(lole).all() and (q < 0.5 or lole.mean() == 168.0)
    assert len(came) < 1_000_000
