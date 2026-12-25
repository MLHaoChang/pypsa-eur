# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A plant of several units (E4-56) under the rules made for single machines: the storage run-up (E4-35), outages that
rarely come together (E4-39), the Links inside a hub (E4-29) and the exact import figure. Each is held against every
state counted, or against the simulation."""

import itertools
import math
from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import hub_parts, mc, mc_zonal, plant_chain, rare_outages, run_up
from services.adequacy import joint_outages as J
from services.adequacy.copt import CoptUnit
from tests.test_adequacy_hub_parts import _hub, _net
from tests.test_adequacy_run_up import _in_a_row, _store, _unit, _week

FOUR = (0.25,) * 4


def _plant(shares=FOUR, q=0.05, mttr=10.0, joint="mean", mw=40.0, name="plant", **kw):
    return CoptUnit(
        name=name,
        capacity_mw=mw,
        q=q,
        mttr_hours=mttr,
        shares=shares,
        joint=joint,
        **kw,
    )


# ── the storage run-up ──────────────────────────────────────────────────────


@pytest.mark.parametrize("step_h", [None, np.resize([1.0, 3.0, 2.0], 48)])
@pytest.mark.parametrize("shares", [FOUR, (0.4, 0.4, 0.2)])
def test_the_run_up_of_a_plant_has_the_outages_of_a_chain_drawn_forwards(
    shares, step_h
):
    """Joint failures come at once and repairs one by one, so the way back is another one than the way there."""
    u, draws = _plant(shares, q=0.2, mw=1.0), 40_000

    def paths(seed, **kw):
        return mc.sample_capacity((u,), 48, draws, seed, step_h=step_h, **kw)

    back, forth = paths(1, run_up=((0, 24),)), paths(2)
    parts = np.unique(np.round(forth, 9))
    for hour in (0, 12, 23, 24, 47):
        for part in parts:
            a, b = (np.isclose(x[:, hour], part).mean() for x in (back, forth))
            assert abs(a - b) < 4.5 * math.sqrt(2 * b * (1 - b) / draws) + 1e-9
    # One step on, two on either side of the seam: from which part to which.
    for h in (10, 22, 23):
        for x, y in itertools.product(parts, parts):
            a, b = (
                (np.isclose(p[:, h], x) & np.isclose(p[:, h + 1], y)).mean()
                for p in (back, forth)
            )
            assert abs(a - b) < 4.5 * math.sqrt(2 * max(b, 1e-4) / draws), (h, x, y)


def test_the_counted_hours_of_a_plant_keep_their_outages_bit_for_bit():
    units = (_plant(), _unit("b", 7.0, 0.05, 20.0))
    plain = mc.sample_capacity(units, 48, 200, 5, periods=(("x", 0, 20), ("y", 20, 48)))
    more = mc.sample_capacity(
        units,
        138,
        200,
        5,
        periods=(("x", 0, 50), ("y", 50, 138)),
        run_up=((0, 30), (50, 110)),
    )
    assert np.array_equal(more[:, 30:50], plain[:, :20])
    assert np.array_equal(more[:, 110:], plain[:, 20:])


def test_a_week_with_a_plant_costs_what_52_weeks_in_a_row_cost():
    week = _week([_plant(mw=16.0, mttr=72.0)], [_store(10.0, 60.0)])
    one, _ = mc.simulate(week, draws=20_000, seed=1)
    year, _ = mc.simulate(_in_a_row(week), draws=700, seed=2)
    noise = np.hypot(one.std() / 20_000**0.5, year.std() / 700**0.5)
    assert abs(one.mean() - year.mean()) < 3.5 * noise
    full = mc._run_blocks(week, draws=20_000, seed=1)["ALL"][0]
    assert (one - full).mean() > 3.5 * (one - full).std() / 20_000**0.5


def test_units_that_never_fail_together_cost_what_as_many_machines_cost():
    store = [_store(10.0, 60.0)]
    plant = _week([_plant(joint="", mw=16.0, mttr=72.0)], store)
    rows = _week([_unit(f"m{k}", 4.0, 0.05, 72.0) for k in range(4)], store)
    a, b = (
        mc.simulate(x, draws=20_000, seed=s)[0] for s, x in enumerate((plant, rows))
    )
    assert a.mean() > 1.0
    assert abs(a.mean() - b.mean()) < 3.5 * np.hypot(a.std(), b.std()) / 20_000**0.5


@pytest.mark.parametrize("step", [1.0, 3.0])
def test_the_line_of_a_plant_counts_an_outage_before_the_counted_week(step):
    """The chance of its line is that of the outages drawn with the run-up, and so are the hours."""
    u = _plant(q=0.0015, mttr=150.0, mw=16.0)
    step_h = None if step == 1.0 else np.full(168, step)
    week = _week([u], [_store(10.0, 100.0)], step_h=step_h)
    [line] = rare_outages.rare_outages(week, 2000)
    [level] = line.levels
    # Two at once: one unit out costs nothing here, and is drawn often enough.
    assert level == 2
    in_week, _ = plant_chain.reach_probability(u, level, 0, 168, step_h)
    assert line.counted == (pytest.approx(in_week),)
    assert line.draws_needed == math.ceil(rare_outages.MIN_DRAWN / in_week)
    plan = run_up.plan_of(
        replace(week, units=(mc.with_certain_outage(u, line.levels),))
    )
    steps = 168 * (plan.repeats + 1)
    down = mc.sample_capacity(
        [u], steps, 20_000, 3, step_h=None if step_h is None else np.full(steps, step)
    )
    seen = (down <= 16.0 * (1 - 0.25 * level) + 1e-9).any(axis=1).mean()
    assert line.chance[0] > 1.5 * in_week
    assert abs(line.chance[0] - seen) < 4 * math.sqrt(seen / 20_000)
    # Drawn with it in every run, the chance times their hours are the true ones.
    marked = replace(week, units=(mc.with_certain_outage(u, line.levels),))
    sharp, _ = mc.simulate(marked, draws=2000, seed=31)
    true, _ = mc.simulate(week, draws=30_000, seed=7)
    noise = np.hypot(line.chance[0] * sharp.std() / 2000**0.5, true.std() / 30_000**0.5)
    assert abs(line.chance[0] * sharp.mean() - true.mean()) < 3.5 * noise


# ── outages that rarely come together ───────────────────────────────────────


def _counted(units, load) -> tuple:
    """Hours and MWh short in one hour, over every state of plants and single units."""
    states = [plant_chain.states_at(u, 0) for u in units]
    hours = mwh = 0.0
    for found in itertools.product(*states):
        chance = math.prod(p for _, p in found)
        lack = load - sum(u.capacity_mw * part for u, (part, _) in zip(units, found))
        hours += chance * (lack > 1e-6)
        mwh += chance * max(lack, 0.0)
    return hours, mwh


@pytest.mark.parametrize("load", [25.0, 36.0, 45.0])
@pytest.mark.parametrize("varies", [False, True])
def test_the_figure_without_storage_has_every_number_of_units_out(load, varies):
    """As one machine the plant would be short in q of the hours only; one of its four units is out far more often."""
    units = [
        _plant(),
        _plant((0.4, 0.4, 0.2), mw=10.0, name="odd"),
        _unit("c", 5.0, 0.1),
    ]
    hours = 24
    if varies:
        # In every second hour all of it, else half: it is gone through one by one.
        half = np.where(np.arange(hours) % 2, 0.5, 1.0)
        units[0] = replace(units[0], profile=half)
    site = _week(units, load=load, hours=hours, weight=1.0)
    rough = set()
    [(got_h, got_mwh)] = J.figures(site, roughly=rough)
    each = [
        _counted([replace(units[0], capacity_mw=mw, profile=None), *units[1:]], load)
        for mw in ((40.0, 20.0) if varies else (40.0, 40.0))
    ]
    assert not rough
    assert got_h == pytest.approx(12 * sum(h for h, _ in each))
    assert got_mwh == pytest.approx(12 * sum(m for _, m in each))


@pytest.mark.parametrize("mttr", [10.0, 1.02])
def test_the_worst_start_of_a_plant_is_not_exceeded(mttr):
    """Whatever units are out in some hour, so many steps later no more of the plant is missing on average than
    said."""
    shares = (0.5, 0.3, 0.2)
    u = _plant(shares, q=0.3, mttr=mttr)
    law = plant_chain.law_at(u, 3, 0)
    # Every choice of units by itself, from the events and the single failures.
    sets = list(itertools.product((0, 1), repeat=3))
    step = np.zeros((8, 8))
    events = [((0, 0, 0), 1.0 - sum(p for _, p in law.events))]
    for k, p in law.events:
        some = [s for s in sets if sum(s) == k]
        events += [(s, p / len(some)) for s in some]
    for i, was in enumerate(sets):
        for hit, p in events:
            for j, then in enumerate(sets):
                x = p
                for a, b, c in zip(was, hit, then):
                    out = 1.0 - law.p_repair if a else (1.0 if b else law.p_alone)
                    x *= out if c else 1.0 - out
                step[i, j] += x
    assert step.sum(axis=1) == pytest.approx(1.0)
    lost = np.array([sum(a * s for a, s in zip(x, shares)) for x in sets])
    for lag in range(6):
        after = np.linalg.matrix_power(step, lag)
        said = J._plant_states(shares, (law,), lag)
        assert sum(p for _, p in said) == pytest.approx(1.0)
        for least in (0.2, 0.3, 0.5, 0.7, 0.8, 1.0):
            true = (after @ (lost >= least - 1e-9)).max()
            assert sum(p for up, p in said if 1 - up >= least - 1e-9) >= true - 1e-9


def test_a_run_too_short_for_a_plants_joint_outage_never_says_pass():
    """200 years hold two units out at once in few of them; the end is at least the true hours."""
    u = _plant((0.5, 0.5), q=0.0004, mttr=20.0, mw=20.0)
    site = _week([u, _unit("b", 10.0, 0.0004, 20.0)], load=10.0, hours=8760, weight=1.0)
    true, _ = _counted(site.units, 10.0)

    def run(hub, _areas, draws, seed=0):
        return mc.mc_adequacy(hub, draws=draws, seed=seed, max_draws=draws)

    for seed in range(5):
        out = rare_outages.with_rare_outages(run(site, (), 200, seed), site, run)
        assert out["lole_ci"][1] >= 8760 * true


def test_many_units_that_vary_count_with_the_least_they_give():
    """Too many combinations to go through: the figure is then too high, and names the plant left over."""
    wave = np.linspace(0.6, 1.0, 24)
    units = [
        replace(_plant((0.05,) * 20, name=f"p{k}"), profile=wave) for k in range(3)
    ]
    site, rough = _week(units, load=90.0, hours=24, weight=1.0), set()
    [(hours, _)] = J.figures(site, roughly=rough)
    drawn, _ = mc.simulate(site, draws=4000, seed=1)
    assert rough == {"p2"}
    assert hours > drawn.mean()


# ── the Links inside a hub ──────────────────────────────────────────────────


@pytest.mark.parametrize("built", [None, np.array([5.0, 10.0])])
def test_a_plant_in_a_part_of_the_hub_is_short_with_one_unit_out(built):
    """5 MW at b, its own plant of two units of 5 MW and a Link that is out 10 %: one unit out costs nothing. In a
    first stage with one of them built it does."""
    n = _hub()
    plant = _plant((0.5, 0.5), mw=10.0, name="local", builds_up=built is not None)
    plant = replace(plant, capacity_series=built)
    inputs = mc.MCInputs(
        units=(CoptUnit(name="g", capacity_mw=50.0, q=0.0, mttr_hours=8.0), plant),
        residual=np.full(2, 5.0),
        weights=np.ones(2),
        periods=(("2030", 0, 1), ("2040", 1, 2)),
    )
    net = _net(n, {"l": ("a", "b", 0.1, np.zeros(2), np.full(2, 20.0))})
    found, _ = hub_parts.short_parts(n, net, [], inputs, {"b": np.full(2, 5.0)})
    both = plant_chain.states_at(replace(plant, capacity_series=None), 0)[-1]
    assert both[0] == 0.0 and both[1] < 0.05
    want = [0.1 * (0.05 if built is not None else both[1]), 0.1 * both[1]]
    assert sum(p.unmet for p in found) == pytest.approx(want)
    # 8 MW of load: one of the two out is short already.
    inputs = replace(inputs, residual=np.full(2, 8.0))
    found, _ = hub_parts.short_parts(n, net, [], inputs, {"b": np.full(2, 8.0)})
    any_out = 1.0 - plant_chain.states_at(replace(plant, capacity_series=None), 0)[0][1]
    want = [0.1 * (1.0 if built is not None else any_out), 0.1 * any_out]
    assert sum(p.unmet for p in found) == pytest.approx(want)


# ── the exact import figure ─────────────────────────────────────────────────


@pytest.mark.parametrize("built", [None, np.array([10.0] * 6 + [20.0] * 6)])
def test_the_exact_import_has_every_number_of_a_links_units(built):
    """A connection of two transformers: with one out half of it still arrives."""
    load = np.resize([12.0, 18.0, 24.0], 12)
    link = _plant((0.5, 0.5), mw=20.0, name="link:tie", builds_up=built is not None)
    link = replace(link, capacity_series=built)
    own = _unit("own", 8.0, 0.1, 10.0)
    hub = replace(
        _week([own, link], load=load, hours=12, weight=1.0),
        periods=(("2030", 0, 6), ("2040", 6, 12)),
    )
    area = mc_zonal.GridArea(
        grid=None,
        import_idx=(1,),
        common_mode=(),
        firm_import_mw=np.zeros(12),
        delivery_ratio=np.ones(12),
    )
    exact = mc_zonal.exact_import_metrics(mc_zonal.ZonalInputs(hub=hub, areas=(area,)))
    hours = mwh = 0.0
    for h in range(12):
        now = (
            link
            if built is None
            else replace(
                link,
                capacity_mw=built[h],
                shares=(0.5, 0.5) if h > 5 else (),
                capacity_series=None,
            )
        )
        a, b = _counted([own, now], load[h])
        hours, mwh = hours + a, mwh + b
    assert (exact["lole_hours"], exact["eue_mwh"]) == pytest.approx((hours, mwh))
    assert exact["rounded_mw"] is None
