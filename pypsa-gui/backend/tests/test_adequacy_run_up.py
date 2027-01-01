# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-35: where a week stands for the year, the stores enter it as the outages of
the weeks before left them (``run_up``). 52 weeks written out in a row are the
truth it is held against.
"""

from __future__ import annotations

import math
import threading
from dataclasses import replace
from functools import partial

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import elcc, mc, mc_zonal, rare_outages, run_up
from services.adequacy.common_cause import SharedEvent
from services.adequacy.surplus import Hidden
from services.adequacy.copt import CoptUnit
from services.adequacy.grid_connection import BatteryUse
from services.adequacy.lole_verdict import undecided_text
from services.adequacy.ram_inputs import window_copies
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec, simulate

WEEK_W = 8760.0 / 168.0


def _unit(name, mw, q=0.0, mttr=72.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _store(p, e, name="bat", eff=1.0):
    return StorageSpec(name, p, e, eff, eff)


def _week(units, storage=(), load=10.0, hours=168, weight=WEEK_W, **kw):
    return MCInputs(
        units=tuple(units),
        residual=np.resize(np.asarray(load, dtype=float), hours),
        weights=np.full(hours, float(weight)),
        periods=kw.pop("periods", (("ALL", 0, hours),)),
        storage=tuple(storage),
        **kw,
    )


def _in_a_row(week, before=10):
    """``before`` weeks that do not count and 52 that do, one after the other."""
    n = (before + 52) * 168
    index = np.resize(np.arange(168), n)
    return replace(
        week,
        residual=week.residual[index],
        weights=np.where(np.arange(n) < before * 168, 0.0, 8760.0 / 8736.0),
        periods=(("ALL", 0, n),),
        pockets=tuple(
            replace(
                p,
                load=p.load[index],
                feeder_mw=tuple(x[index] for x in p.feeder_mw),
            )
            for p in week.pockets
        ),
        storage=tuple(
            s if s.connected is None else replace(s, connected=s.connected[index])
            for s in week.storage
        ),
    )


# ── the outages of the run-up ───────────────────────────────────────────────


@pytest.mark.parametrize("step_h", [None, np.resize([1.0, 3.0, 2.0], 48)])
def test_the_run_up_has_the_outages_of_a_chain_drawn_forwards(step_h):
    u, draws = _unit("a", 1.0, q=0.2, mttr=10.0), 40000

    def paths(seed, run_up_steps):
        kw = {"run_up": ((0, 24),)} if run_up_steps else {}
        return mc.sample_capacity((u,), 48, draws, seed, step_h=step_h, **kw) > 0

    back, forth = paths(1, True), paths(2, False)
    for up in (back, forth):
        # Out as often in every step, on both sides of the seam.
        assert (~up).mean(axis=0) == pytest.approx(0.2, abs=0.012)

    def across(up):
        """How long the outages last that cover the last run-up step and the
        first counted one, and how many there are."""
        cross = up[~up[:, 23] & ~up[:, 24]]
        first = np.argmax(cross[:, 23::-1], axis=1)
        last = np.argmax(cross[:, 24:], axis=1)
        return len(cross) / draws, first.mean(), last.mean()

    assert across(back) == pytest.approx(across(forth), rel=0.05)


def test_the_counted_hours_keep_their_outages_bit_for_bit():
    units = (_unit("a", 5.0, 0.1), _unit("b", 7.0, 0.05, 20.0), _unit("c", 3.0))
    plain = mc.sample_capacity(units, 48, 200, 5, periods=(("x", 0, 20), ("y", 20, 48)))
    # 30 and 60 steps before them.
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


# ── the figures ─────────────────────────────────────────────────────────────


def _pocket(mw=8.0):
    return PocketSpec(
        name="crit",
        feeders=(("f1", 0.02, 72.0), ("f2", 0.02, 72.0)),
        load=np.full(168, 10.0),
        units=("own",),
        stores=("bat",),
        feeder_mw=(np.full(168, mw), np.full(168, mw)),
    )


CASES = {
    # 2 MW to spare fill 100 MWh in 50 hours.
    "one unit": lambda: _week([_unit("a", 12.0, 0.03)], [_store(10.0, 100.0)]),
    # Two stores, losses, and outages longer than a week.
    "long repair": lambda: _week(
        [_unit("a", 8.0, 0.03, 300.0), _unit("b", 6.0, 0.05, 48.0)],
        [_store(5.0, 60.0, eff=0.9), _store(4.0, 20.0, "small")],
    ),
    "must-stay-on bus": lambda: _week(
        [_unit("hub", 30.0), _unit("own", 3.0, 0.05, 48.0)],
        [_store(10.0, 60.0)],
        pockets=(_pocket(),),
    ),
    # E4-38: no open branch joins the battery to a load in the first two days.
    "battery cut off at times": lambda: _week(
        [_unit("a", 12.0, 0.03)],
        [replace(_store(10.0, 100.0), connected=np.arange(168) >= 48)],
    ),
}


@pytest.mark.parametrize("case", CASES)
def test_a_week_costs_what_52_weeks_in_a_row_cost(case):
    week = CASES[case]()
    one, _ = simulate(week, draws=20000, seed=1)
    year, _ = simulate(_in_a_row(week), draws=700, seed=2)
    noise = np.hypot(one.std() / 20000**0.5, year.std() / 700**0.5)
    assert abs(one.mean() - year.mean()) < 3.5 * noise
    # Full stores at the start of every week hide some of it.
    full = mc._run_blocks(week, draws=20000, seed=1)["ALL"][0]
    assert (one >= full - 1e-9).all()
    # The same outages in both, so their difference has far less noise.
    assert (one - full).mean() > 3.5 * (one - full).std() / 20000**0.5


def _two_areas(cm=()):
    """The hub lives on a Link; the grid's battery carries it over outages. The
    Link takes 10 of the 12 MW: the battery charges with what it leaves."""
    hub = _week([_unit("link:poc", 10.0, 1e-9)], load=10.0)
    grid = _week([_unit("plant", 12.0, 0.03)], [_store(10.0, 100.0)], load=0.0)
    area = mc_zonal.GridArea(
        grid=grid,
        import_idx=(0,),
        firm_import_mw=np.zeros(168),
        delivery_ratio=np.ones(168),
        common_mode=cm,
    )
    return mc_zonal.ZonalInputs(hub=hub, areas=(area,))


def test_the_battery_of_a_grid_area_is_run_up_too():
    z = _two_areas()
    plan = run_up.plan_of(z.hub, z.areas)
    assert plan.refills and plan.repeats == 3 + 1
    got = mc_zonal.simulate_zonal_blocks(z, draws=20000, seed=1)["ALL"][0]
    # The same case with everything on one bus.
    same = _week([_unit("a", 12.0, 0.03)], [_store(10.0, 100.0)])
    year, _ = simulate(_in_a_row(same), draws=700, seed=2)
    noise = np.hypot(got.std() / 20000**0.5, year.std() / 700**0.5)
    assert abs(got.mean() - year.mean()) < 3.5 * noise
    full = mc_zonal._run_zonal(z, draws=20000, seed=1)["ALL"][0]
    assert (got - full).mean() > 3.5 * (got - full).std() / 20000**0.5


def test_what_the_grid_s_battery_did_is_summed_over_the_counted_hours():
    # Behind a 13 MW Link: 84 hours with 2 MW more than it takes, then 84 hours
    # 1 MW short of it. The battery gives 84 MWh a week and takes them back, in
    # the run-up as well.
    z = _two_areas()
    hub = _week([_unit("link:poc", 13.0, 1e-12)], load=13.0)
    plant = replace(_unit("plant", 15.0), capacity_series=np.repeat([15.0, 12.0], 84))
    grid = _week([plant], [_store(10.0, 100.0)], load=0.0)
    z = replace(z, hub=hub, areas=(replace(z.areas[0], grid=grid),))
    trace: dict = {}
    got = mc_zonal.simulate_zonal_blocks(z, draws=5, seed=1, trace=trace)
    assert not got["ALL"][0].any()
    [area] = trace["areas"]
    assert area["support_mwh"] == pytest.approx(5 * 84.0)
    assert area["charge_mwh"] == pytest.approx(5 * 84.0)


@pytest.mark.parametrize("case", CASES)
def test_the_run_up_is_long_enough_to_forget_where_it_began(case):
    week = CASES[case]()
    full = simulate(week, draws=500, seed=3, initial_soc_frac=1.0)
    empty = simulate(week, draws=500, seed=3, initial_soc_frac=0.0)
    assert np.mean(full[0]) == pytest.approx(np.mean(empty[0]), rel=1e-2)
    assert np.array_equal(full[0], simulate(week, draws=500, seed=3)[0])


def test_steps_of_three_hours_are_run_up_on_their_own_clock():
    hourly = CASES["one unit"]()
    coarse = _week(
        hourly.units,
        hourly.storage,
        hours=56,
        weight=3 * WEEK_W,
        step_h=np.full(56, 3.0),
    )
    got, _ = simulate(coarse, draws=20000, seed=4)
    want, _ = simulate(hourly, draws=20000, seed=5)
    noise = np.hypot(got.std(), want.std()) / 20000**0.5
    # A step's outages last at least one step, a little longer than by the hour.
    assert abs(got.mean() - want.mean()) < 3.5 * noise + 0.05 * want.mean()


# ── where nothing changes ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "inputs",
    [
        _week([_unit("a", 12.0, 0.03)]),  # no store
        _week([_unit("a", 12.0, 0.03)], [_store(10.0, 100.0)], weight=1.0),
        _week([_unit("a", 12.0, 0.03)], [_store(10.0, 100.0)], hours=8760, weight=1.0),
        # A stage of five years with all its hours.
        _week([_unit("a", 12.0, 0.03)], [_store(10.0, 100.0)], hours=8760, weight=5.0),
    ],
    ids=["no store", "a week for itself", "a year", "five years"],
)
def test_without_a_store_or_with_a_whole_year_nothing_changes(inputs):
    assert run_up.plan_of(inputs) is None
    plain = mc._run_blocks(inputs, draws=30, seed=6)["ALL"]
    assert np.array_equal(simulate(inputs, draws=30, seed=6), plain)
    assert "run_up" not in mc.mc_adequacy(inputs, draws=30, max_draws=30, seed=6)


# ── how long it is ──────────────────────────────────────────────────────────


def test_the_run_up_covers_the_repairs_and_the_refill():
    # 5 x 72 h are 3 weeks; 100 MWh refill at 2 MW within one.
    plan = run_up.plan_of(CASES["one unit"]())
    assert plan.repeats == 3 + 1 and plan.longest_repair_h == 72.0
    assert plan.refills and plan.start["ALL"][0] == pytest.approx([100.0])
    # At 0.25 MW they take 400 h.
    slow = _week([_unit("a", 10.25, 0.03)], [_store(10.0, 100.0)])
    assert run_up.plan_of(slow).repeats == 3 + 3
    # A chain that is never out has no repair to wait for.
    sure = _week([_unit("a", 12.0, 0.0, 500.0)], [_store(10.0, 100.0)])
    assert run_up.plan_of(sure).longest_repair_h == 0.0


def _one_window(weeks, mwh):
    """8 MW for 10, and 10 MW more that are away for ``weeks`` of the year."""
    away = _unit("m", 10.0, 1e-9)
    week = _week([_unit("a", 8.0), away], [_store(10.0, mwh)])
    runs, order = window_copies({"m": [(2016, 2016 + weeks * 168)]}, 0, 168, 1.0)
    return replace(
        week,
        planned_states=tuple((s, ((1, x["m"]),)) for s, x in runs),
        planned_year=order,
    )


@pytest.mark.parametrize(
    "weeks, mwh, hours",
    [
        # 2 MW are missing and drain 1,008 MWh in 504 h, three weeks. It refills
        # at 8 MW, faster.
        (8, 1008.0, 8 * 168 - 504),
        (4, 1008.0, 4 * 168 - 504),
        (3, 1008.0, 0),
        (5, 800.0, 5 * 168 - 400),
        # 350 h: it is empty in the middle of a week.
        (3, 700.0, 3 * 168 - 350),
    ],
)
def test_a_long_window_drains_the_store_over_several_weeks(weeks, mwh, hours):
    lole, eue = simulate(_one_window(weeks, mwh), draws=5, seed=0)
    assert lole == pytest.approx(np.full(5, hours), rel=1e-6, abs=1e-6)
    assert eue == pytest.approx(np.full(5, 2.0 * hours), rel=1e-6, abs=1e-6)


@pytest.mark.parametrize("hours", [24, 120])
def test_an_outage_that_runs_into_the_week_meets_what_it_left_in_the_store(hours):
    """One unit out every second year for 48 h, a battery for ``hours`` of the
    load. Exact for one that is full when an outage starts: the outage outlasts
    it with (1 - 1/48) ** hours, and then lasts 48 h more on average."""
    year = 8760.0
    q = 48.0 / (48.0 + 2 * year)
    unit = _unit("a", 12.5, q, 48.0)
    week = _week([unit], [_store(10.0, 10.0 * hours)])
    parts = [simulate(week, draws=10_000, seed=s)[0] for s in range(1000, 1020)]
    short = np.concatenate(parts)
    noise = short.std() / short.size**0.5
    exact = (1 - q) * 0.5 * (1 - 1 / 48) ** hours * 48
    assert abs(short.mean() - exact) < 3 * noise < 0.35 * exact
    full = [
        mc._run_blocks(week, draws=10_000, seed=s)["ALL"][0] for s in range(1000, 1020)
    ]
    assert np.mean(full) < exact - 3 * noise


def test_random_outages_can_drain_the_store_over_many_weeks():
    # 12.3 MW, out one hour in five: 0.16 MW less than the load on average, but
    # without outages 386 MWh refill in a week.
    week = _week([_unit("a", 12.3, 0.2, 4.0)], [_store(10.0, 386.0)])
    plan = run_up.plan_of(week)
    assert plan.refills and plan.repeats > 10
    one, _ = simulate(week, draws=4000, seed=1)
    year, _ = simulate(_in_a_row(week, before=52), draws=200, seed=2)
    noise = math.hypot(one.std() / 4000**0.5, year.std() / 200**0.5)
    assert abs(one.mean() - year.mean()) < 3 * noise < 0.15 * year.mean()


def test_a_level_that_a_year_does_not_settle_is_said():
    # 0.16 MW less than the load on average: 1,400 of the 2,000 MWh in a year.
    ten = [_unit(f"a{i}", 1.23, 0.2, 4.0) for i in range(10)]
    plan = run_up.plan_of(_week(ten, [_store(10.0, 2000.0)]))
    assert not plan.refills and plan.repeats * 168 >= 8760


def test_what_the_start_can_still_change_goes_on_the_upper_end(monkeypatch):
    # A run-up that is far too short on purpose: any share of draws may differ.
    monkeypatch.setattr(run_up, "TRIAL_SHARE", 1.0)
    week = _week([_unit("a", 12.3, 0.2, 4.0)], [_store(10.0, 386.0)])
    plan = run_up.plan_of(week)
    assert plan.repeats == 2
    hours, mwh = plan.left["ALL"]
    # The same outages from full and from empty, two weeks before.
    seen = {"draws": run_up.TRIAL_DRAWS, "seed": 0}
    empty, full = (simulate(week, initial_soc_frac=x, **seen) for x in (0.0, 1.0))
    assert hours >= (empty[0] - full[0]).mean() - 1e-6 > 50.0
    res = mc.mc_adequacy(week, draws=2000, max_draws=2000, seed=1)
    lole, eue = simulate(week, draws=2000, seed=1)
    assert res["run_up"]["start_can_add_h"] == hours
    for ci, more in (("lole_ci", hours), ("eue_ci", mwh)):
        lo, hi = res[ci]
        assert hi - res["lole_hours" if ci == "lole_ci" else "eue_mwh"] > more
        assert res["by_period"]["ALL"][ci] == pytest.approx([lo, hi])
    # So the range still reaches the 233 h of a run-up that is long enough.
    assert res["lole_hours"] < 200.0 and res["lole_ci"][1] > 233.0


def test_with_a_grid_area_too_it_goes_on_the_upper_end(monkeypatch):
    monkeypatch.setattr(run_up, "TRIAL_SHARE", 1.0)
    z = _two_areas()
    grid = _week([_unit("plant", 12.3, 0.2, 4.0)], [_store(10.0, 386.0)], load=0.0)
    z = replace(z, areas=(replace(z.areas[0], grid=grid),))
    hours, mwh = mc_zonal.run_up_plan(z).left["ALL"]
    assert hours > 50.0
    res = mc_zonal.zonal_mc_adequacy(z, draws=2000, max_draws=2000, seed=1)
    assert res["run_up"]["start_can_add_h"] == hours
    for ci, mean, more in (
        ("lole_ci", "lole_hours", hours),
        ("eue_ci", "eue_mwh", mwh),
    ):
        lo, hi = res[ci]
        # Without the start the range is as wide above the mean as below it.
        assert hi - res[mean] == pytest.approx(res[mean] - lo + more, rel=1e-9)
        assert res["by_period"]["ALL"][ci] == pytest.approx([lo, hi])


def test_a_level_nothing_settles_starts_empty():
    flat = _week([_unit("a", 10.0, 0.01)], [_store(10.0, 100.0)])
    plan = run_up.plan_of(flat)
    assert not plan.refills and not plan.left
    assert np.array_equal(plan.start["ALL"][0], [0.0])
    none = replace(flat, storage=())
    assert simulate(flat, draws=500, seed=3)[0].mean() == pytest.approx(
        simulate(none, draws=500, seed=3)[0].mean()
    )


@pytest.mark.parametrize(
    "off, mwh, grid_mwh",
    [("storage_enabled", 600.0, 100.0), ("grid_storage_enabled", 10.0, 600.0)],
)
def test_a_run_without_some_stores_has_a_run_up_of_its_own(off, mwh, grid_mwh):
    """The ELCC rows switch stores off. The run-up of the full system must not serve them, nor theirs the full one."""

    def system():
        z = _two_areas()
        # 2 MW to spare on each side: the large battery needs 300 hours to fill, and it is the one that is off.
        units = (*z.hub.units, _unit("own", 2.0))
        hub = replace(z.hub, units=units, storage=(_store(10.0, mwh, "own"),))
        grid = replace(z.areas[0].grid, storage=(_store(10.0, grid_mwh),))
        z = replace(z, areas=(replace(z.areas[0], grid=grid),))
        return replace(z, hub=hub)

    def hours(z, **kw):
        got = mc_zonal.simulate_zonal_blocks(z, draws=300, seed=4, **kw)
        return got["ALL"][0].tolist(), mc_zonal.run_up_plan(z, **kw).repeats

    alone, full = hours(system(), **{off: False}), hours(system())
    assert alone[0] != full[0] and alone[1] != full[1]
    z = system()
    assert [hours(z), hours(z, **{off: False}), hours(z)] == [full, alone, full]


def test_a_grid_battery_nothing_refills_starts_empty():
    """The Link takes all the plant gives, so the battery never charges and is worth nothing."""
    z = _two_areas()
    grid = replace(z.areas[0].grid, units=(_unit("plant", 10.0, 0.01),))
    z = replace(z, areas=(replace(z.areas[0], grid=grid),))
    plan = run_up.plan_of(z.hub, z.areas)
    assert not plan.refills and np.array_equal(plan.start["ALL"][1], [0.0])
    seen = {"draws": 500, "seed": 3}
    got = mc_zonal.simulate_zonal_blocks(z, **seen)["ALL"][0]
    bare = replace(z, areas=(replace(z.areas[0], grid=replace(grid, storage=())),))
    want = mc_zonal.simulate_zonal_blocks(bare, **seen)["ALL"][0]
    assert got.mean() == pytest.approx(want.mean()) and got.mean() > 0.0


def test_a_run_with_a_rare_outage_in_every_draw_has_a_run_up_of_its_own():
    # 200 h of repairs: after such an outage the store settles slowly.
    week = _week(
        [_unit("a", 12.3, 0.2, 4.0), _unit("rare", 2.0, 1e-6, 200.0)],
        [_store(10.0, 386.0)],
    )
    [line] = rare_outages.rare_outages(week, 500)
    marked, _ = rare_outages._with_certain(week, (), line.place)
    repeats = run_up.plan_of(marked).repeats
    assert repeats > run_up.plan_of(week).repeats
    chance = rare_outages.touch_probability(1e-6, 200.0, 168 * (repeats + 1))
    assert line.chance == pytest.approx((chance,), rel=1e-9)
    # The run it is weighed with is the one that has this run-up.
    seen = []

    def run(hub, _areas, draws):
        seen.append(mc.mc_adequacy(hub, draws=draws, max_draws=draws, seed=1))
        return seen[-1]

    base = mc.mc_adequacy(week, draws=500, max_draws=500, seed=1)
    res = rare_outages.with_rare_outages(base, week, run)
    assert [x["run_up"]["repeats"] for x in seen] == [repeats]
    # Only some of its draws have the outage in the counted week, so it takes
    # more of them, but no more steps than 500 draws of a year.
    in_week = rare_outages.touch_probability(1e-6, 200.0, 168)
    more = min(chance / in_week, 8760 / (168 * (repeats + 1)))
    assert more > 1.5 and [x["n_samples"] for x in seen] == [math.ceil(500 * more)]
    assert res["rare_outages"][0]["upper_h"] == pytest.approx(
        chance * seen[0]["lole_ci"][1]
    )


@pytest.mark.parametrize("series", ["profile", "capacity_series"])
@pytest.mark.parametrize("where", ["hub", "grid"])
def test_a_rare_unit_with_a_series_counts_like_the_same_unit_without(series, where):
    # 12 MW out 2e-5 for 200 h at a time, 50 MWh in the store for 10 MW.
    unit = _unit("rare", 12.0, 2e-5, 200.0)
    flat = np.full(168, 1.0 if series == "profile" else 12.0)
    upper = []
    for u in (unit, replace(unit, **{series: flat})):
        if where == "hub":
            inputs, areas = _week([u], [_store(10.0, 50.0)]), ()
        else:
            z = _two_areas()
            grid = replace(z.areas[0].grid, units=(u,), residual=np.zeros(168))
            inputs, areas = z.hub, (replace(z.areas[0], grid=grid),)

        def run(hub, sides, draws):
            kw = {"draws": draws, "max_draws": draws, "seed": 3}
            if sides:
                z = mc_zonal.ZonalInputs(hub=hub, areas=sides)
                return mc_zonal.zonal_mc_adequacy(z, **kw)
            return mc.mc_adequacy(hub, **kw)

        base = run(inputs, areas, 200)
        res = rare_outages.with_rare_outages(base, inputs, run, areas=areas)
        upper.append(
            sum(x["upper_h"] for x in res["rare_outages"] if x["name"] == "rare")
        )
    assert upper[1] == pytest.approx(upper[0], rel=1e-9) and upper[0] > 0.05


def test_a_window_in_few_weeks_has_to_settle_too():
    # 3 weeks are 6 % of the year. The copy that takes longest decides.
    week = _one_window(3, 700.0)
    assert run_up.plan_of(week).left["ALL"][0] == pytest.approx(0.0, abs=1e-6)
    # Half days, and a window of 3.5 days: under 1 % of the year.
    unit, away = _unit("a", 8.0), _unit("m", 10.0, 1e-9)
    half = _week([unit, away], [_store(10.0, 140.0)], hours=12, weight=730.0)
    runs, order = window_copies({"m": [(2016, 2016 + 84)]}, 0, 12, 1.0)
    half = replace(
        half,
        planned_states=tuple((s, ((1, x["m"]),)) for s, x in runs),
        planned_year=order,
    )
    res = mc.mc_adequacy(half, draws=20, max_draws=20, seed=0)
    assert res["lole_hours"] == pytest.approx(84 - 70)  # 140 MWh at 2 MW
    assert res["lole_ci"][1] == pytest.approx(84 - 70)


def test_what_the_start_can_change_is_weighed_by_the_copies_share():
    """A simulation in name only: from empty, a copy with a window is 40 h and
    80 MWh more short in every draw, and one draw in 200 ends apart."""
    window = ((0, np.ones(168, bool)),)
    week = replace(CASES["one unit"](), planned_states=((0.25, window), (0.75, ())))
    full = {"ALL": [np.array([20.0])]}

    def run(x, _areas, start, end, sizes, draws):
        if sizes is not None:
            sizes.update(full)
        empty = start is not None and not start["ALL"][0].any()
        level = np.full((1, draws), 20.0)
        if empty and draws > 1:
            level[0, 0] = 0.0
        if end is not None:
            end["ALL"] = [level]
        worse = 40.0 if empty and x.planned_out else 0.0
        return {"ALL": (np.full(draws, worse), np.full(draws, 2 * worse))}

    apart, more = run_up._trial(week, run, (), full, 1)
    assert apart == pytest.approx(1 / 200)
    assert more["ALL"] == pytest.approx([10.0, 20.0])
    # The final run-up shows no difference: what one draw in 200 leaves stays.
    calls = []

    def later(x, areas, start, end, sizes, draws):
        calls.append(x.residual.size)
        out = run(x, areas, start, end, sizes, draws)
        late = draws > 1 and x.residual.size > 168
        return {k: tuple(v * 0.0 for v in p) for k, p in out.items()} if late else out

    plan = run_up.make_plan(week, later)
    assert plan.refills and plan.repeats > 0 and max(calls) > 168
    assert plan.left["ALL"] == pytest.approx((10.0 / 200, 20.0 / 200))


def test_a_stop_reaches_the_plan():
    stop = threading.Event()
    stop.set()
    with pytest.raises(mc.BatchStopped):
        run_up.plan_of(CASES["one unit"](), stop_event=stop)
    z = _two_areas()
    with pytest.raises(mc.BatchStopped):
        run_up.plan_of(z.hub, z.areas, stop_event=stop)
    # A stopped plan is not kept.
    assert run_up.plan_of(z.hub, z.areas) is run_up.plan_of(z.hub, z.areas)


def test_the_plan_is_worked_out_once_for_all_batches(monkeypatch):
    week = CASES["one unit"]()
    calls = []
    real = run_up.make_plan
    monkeypatch.setattr(
        run_up, "make_plan", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    mc.mc_adequacy(week, draws=100, max_draws=100, batch=25, seed=1)
    assert len(calls) == 1
    # Without a unit it is another one.
    mc.run_up_plan(week, exclude={0})
    assert len(calls) == 2


def test_the_start_is_the_level_that_repeats_itself_not_full():
    # 8 MW, and 14 in the last 12 hours: the store ends the week at 52 MWh.
    load = [8.0] * 156 + [14.0] * 12
    week = _week([_unit("a", 10.0, 0.01)], [_store(10.0, 100.0)], load=load)
    plan = run_up.plan_of(week)
    assert plan.start["ALL"][0] == pytest.approx([100.0 - 12 * 4.0])
    assert plan.refills


def test_a_store_that_does_not_refill_is_said():
    # Nothing to spare: what is in it stays in it.
    flat = _week([_unit("a", 10.0, 0.01)], [_store(10.0, 100.0)])
    res = mc.mc_adequacy(flat, draws=50, max_draws=50, seed=1)
    assert res["run_up"]["refills"] is False
    assert res["clock"]["notes"] == [run_up.NOT_REFILLED]
    zonal = mc_zonal.ZonalInputs(hub=flat, areas=())
    again = mc_zonal.zonal_mc_adequacy(zonal, draws=50, max_draws=50, seed=1)
    assert (again["clock"], again["run_up"]) == (res["clock"], res["run_up"])
    good = mc.mc_adequacy(CASES["one unit"](), draws=50, max_draws=50, seed=1)
    assert good["run_up"] == {
        "repeats": 4,
        "longest_repair_h": 72.0,
        "refills": True,
    }
    assert "clock" not in good


def test_each_stage_is_run_up_with_its_own_hours():
    # Two stages, the second with more load; each as it is alone.
    unit, bat = _unit("a", 12.0, 0.03), _store(10.0, 100.0)
    both = _week(
        [unit],
        [bat],
        load=[10.0] * 168 + [11.0] * 168,
        hours=336,
        periods=(("early", 0, 168), ("late", 168, 336)),
    )
    got = mc._simulate_blocks(both, draws=20000, seed=7)
    for label, load in (("early", 10.0), ("late", 11.0)):
        alone, _ = simulate(_week([unit], [bat], load=load), draws=20000, seed=8)
        noise = np.hypot(got[label][0].std(), alone.std()) / 20000**0.5
        assert abs(got[label][0].mean() - alone.mean()) < 3.5 * noise


def test_the_outages_counted_for_the_feeders_are_those_of_the_counted_hours():
    week = CASES["must-stay-on bus"]()
    bare = replace(week, storage=(), pockets=(replace(_pocket(), stores=()),))
    seen: list[dict] = []
    for x in (week, bare):
        sink: dict = {}
        mc._simulate_blocks(x, draws=300, seed=9, pocket_drawn=sink)
        seen.append(sink)
    assert seen[0] == seen[1] and seen[0]["crit"] > 0


def test_with_a_grid_area_too_only_the_counted_hours_count_for_the_feeders():
    week = CASES["must-stay-on bus"]()
    week = replace(week, units=(*week.units, _unit("link:poc", 10.0)))
    bare = replace(week, storage=(), pockets=(replace(_pocket(), stores=()),))
    area = replace(_two_areas().areas[0], grid=None, import_idx=(2,))
    seen: list[dict] = []
    for x in (week, bare):
        z, sink = mc_zonal.ZonalInputs(hub=x, areas=(area,)), {}
        mc_zonal.simulate_zonal_blocks(z, draws=300, seed=9, pocket_drawn=sink)
        seen.append(sink)
    assert seen[0] == seen[1] and seen[0]["crit"] > 0


# ── maintenance windows ─────────────────────────────────────────────────────


def test_each_copy_of_the_week_has_the_windows_of_the_copies_before_it():
    out = ((0, np.ones(4, dtype=bool)),)
    states = ((0.9, ()), (0.1, out))
    # Ten copies, a window over the fourth.
    order = (0, 0, 0, 1, 0, 0, 0, 0, 0, 0)
    runs = run_up.histories(states, order, 2)
    assert sum(share for share, _, _ in runs) == pytest.approx(1.0)
    by = {(bool(own), *(bool(x) for x in past)): share for share, own, past in runs}
    assert by == {
        (False, False, False): pytest.approx(0.7),
        (True, False, False): pytest.approx(0.1),
        (False, False, True): pytest.approx(0.1),
        (False, True, False): pytest.approx(0.1),
    }


def test_a_run_up_longer_than_the_year_goes_round_it_again():
    # Two copies, a window over the second, three repeats before each.
    states = ((0.5, ()), (0.5, ((0, np.ones(4, dtype=bool)),)))
    runs = run_up.histories(states, (0, 1), 3)
    assert [(s, bool(own), [bool(x) for x in past]) for s, own, past in runs] == [
        (0.5, False, [True, False, True]),
        (0.5, True, [False, True, False]),
    ]


# ── outages the runs hardly hold ────────────────────────────────────────────


def test_a_rare_outage_before_the_counted_week_is_in_its_line():
    # Once in 30 years, for two months: 500 draws of a week hold none.
    rare = _unit("grid", 12.0, 60 * 24 / (30 * 8760), 60 * 24.0)
    week = _week([rare], [_store(10.0, 100.0)])
    [line] = rare_outages.rare_outages(week, 500)
    plan = run_up.plan_of(week)
    whole = rare_outages.touch_probability(rare.q, 1440.0, 168 * (plan.repeats + 1))
    assert line.chance == (pytest.approx(whole),)
    # How many draws it takes goes by the week alone.
    in_week = rare_outages.touch_probability(rare.q, 1440.0, 168)
    assert line.draws_needed == int(np.ceil(rare_outages.MIN_DRAWN / in_week))
    # In parts: 60,000 draws of 45 weeks at once are 7 GB.
    true = np.concatenate([simulate(week, draws=2000, seed=k)[0] for k in range(30)])
    assert line.hours[0] > true.mean()
    # Sharpened: the chance times what the draws with one of them cost.
    marked = replace(week, units=(mc.with_certain_outage(rare),))
    sharp = np.concatenate([simulate(marked, draws=2000, seed=s)[0] for s in (31, 32)])
    noise = np.hypot(whole * sharp.std() / 4000**0.5, true.std() / 60000**0.5)
    assert abs(whole * sharp.mean() - true.mean()) < 3.5 * noise


def test_a_rare_outage_that_matters_in_some_steps_counts_them_in_the_run_up_too():
    """E4-38: the unit reaches a load in the last day of the week only."""
    on = np.arange(168) >= 144
    rare = replace(_unit("grid", 12.0, 1e-5, 200.0), profile=on.astype(float))
    other = _unit("other", 12.0)
    week = _week([rare, other], [_store(10.0, 100.0)])
    [line] = rare_outages.rare_outages(week, 500)
    n = run_up.plan_of(week).repeats + 1
    assert n > 1
    assert line.counted == (rare_outages.serving_chance(1e-5, 200.0, on),)
    assert line.chance == (rare_outages.serving_chance(1e-5, 200.0, np.tile(on, n)),)
    assert line.touched == (rare_outages.touch_probability(1e-5, 200.0, 168 * n),)
    assert line.counted < line.chance < line.touched
    assert line.draws_needed == int(np.ceil(rare_outages.MIN_DRAWN / line.counted[0]))


# ── in every template with storage ──────────────────────────────────────────


def _simulated(name):
    """What the reliability stage of a template simulates first. It ends there: only what it is given counts here."""
    from project_templates import eh_templates as T
    from tests.test_energy_hub_critical_feeder import _dc_pack, _pack, _run

    seen = []

    def stop(inputs, **_sampling):
        seen.append(inputs)
        raise RuntimeError("seen enough")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(mc, "_simulate_blocks", stop)
        patch.setattr(mc_zonal, "simulate_zonal_blocks", stop)
        _run(T.BUILDERS[name](), _dc_pack() if "datacenter" in name else _pack())
    return seen[0]


@pytest.mark.parametrize(
    "name",
    ["eh_datacenter", "eh_datacenter_staged", "eh_microgrid", "eh_microgrid_staged"],
)
def test_the_templates_forget_where_their_run_up_began(name):
    # The other five have nothing to sample, or no figure at all.
    x = _simulated(name)
    z = x if isinstance(x, mc_zonal.ZonalInputs) else mc_zonal.ZonalInputs(x, ())
    if run_up.plan_of(z.hub, z.areas) is None:
        assert not z.hub.storage or not any(run_up.repeated(z.hub))
        assert name != "eh_datacenter_staged"  # its batteries do run up
        return
    full, empty = (
        mc_zonal.simulate_zonal_blocks(z, draws=400, seed=3, initial_soc_frac=x)
        for x in (1.0, 0.0)
    )
    for label in full:
        for i in (0, 1):
            assert np.mean(full[label][i]) == pytest.approx(
                np.mean(empty[label][i]), rel=1e-2, abs=1e-6
            )


# ── common events ───────────────────────────────────────────────────────────


# ── several sampled days or weeks in one period ─────────────────────────────


def _two_weeks(units, storage, loads=(10.0, 11.5), hours=168, **kw):
    """A week of each load, each standing for half of the year."""
    return _week(
        units,
        storage,
        load=np.repeat(loads, hours),
        hours=2 * hours,
        weight=8760 / hours / 2,
        stretches=(hours,),
        **kw,
    )


def test_each_sampled_week_is_run_up_with_its_own_hours():
    unit, bat = _unit("a", 12.0, 0.03), _store(10.0, 100.0)
    got, _ = simulate(_two_weeks([unit], [bat]), draws=20000, seed=7)
    want = np.zeros(20000)
    for seed, load in ((8, 10.0), (9, 11.5)):
        want += simulate(_week([unit], [bat], load=load), draws=20000, seed=seed)[0] / 2
    noise = np.hypot(got.std(), want.std()) / 20000**0.5
    assert abs(got.mean() - want.mean()) < 3.5 * noise


def test_a_battery_does_not_carry_a_summer_week_into_a_winter_week():
    # 12 MW: 4 to spare in one week, 1 short in the other. That one stands for
    # half a year of such weeks, so nothing ever fills its battery: 4380 h.
    apart = _two_weeks([_unit("a", 12.0)], [_store(10.0, 100.0)], (8.0, 13.0))
    lole, eue = simulate(apart, draws=2, seed=0)
    assert lole == pytest.approx([4380.0] * 2) and eue == pytest.approx([4380.0] * 2)
    # As one week after the other it had 100 MWh of the first week's.
    lole, _ = simulate(replace(apart, stretches=()), draws=2, seed=0)
    assert lole == pytest.approx([68 * 4380 / 168] * 2)


def test_a_grid_battery_is_run_up_in_each_week():
    z = _two_areas()
    both = _two_weeks([_unit("a", 12.0, 0.03)], [_store(10.0, 100.0)])
    hub = replace(both, units=z.hub.units, storage=())
    grid = replace(both, residual=np.zeros(336))
    area = replace(
        z.areas[0],
        grid=grid,
        firm_import_mw=np.zeros(336),
        delivery_ratio=np.ones(336),
    )
    hub = replace(hub, units=(_unit("link:poc", 11.5, 1e-9),))
    z = mc_zonal.ZonalInputs(hub=hub, areas=(area,))
    got = mc_zonal.simulate_zonal_blocks(z, draws=20000, seed=1)["ALL"][0]
    want, _ = simulate(both, draws=20000, seed=2)
    noise = np.hypot(got.std(), want.std()) / 20000**0.5
    # The Link takes at most 11.5 of the 12 MW: the battery fills with the rest.
    assert abs(got.mean() - want.mean()) < 3.5 * noise


def test_the_steps_and_the_outages_with_two_weeks():
    units = (_unit("a", 5.0, 0.1), _unit("b", 7.0, 0.05, 20.0))
    week = _two_weeks(units, [_store(5.0, 20.0)], hours=4)
    x = run_up.extend(week, 2)
    assert x.periods == (("ALL", 0, 24),)
    assert x.run_up == ((0, 8), (12, 20)) and x.stretches == (12,)
    assert x.residual.tolist() == [10.0] * 12 + [11.5] * 12
    assert np.flatnonzero(run_up.counted(x)).tolist() == [8, 9, 10, 11, 20, 21, 22, 23]
    # The second week's outages go on from the first's, as without a run-up.
    plain = mc.sample_capacity(units, 8, 200, 5)
    more = mc.sample_capacity(units, 24, 200, 5, run_up=x.run_up)
    assert np.array_equal(more[:, run_up.counted(x)], plain)


def test_the_steps_of_a_grid_area_come_from_the_hub_s_two_weeks():
    # The area's own inputs say nothing of the two weeks: the hub's do.
    week = _two_weeks([_unit("a", 5.0)], [_store(5.0, 20.0)], hours=4)
    area = replace(
        _two_areas().areas[0],
        grid=replace(week, stretches=()),
        firm_import_mw=np.arange(8.0),
        delivery_ratio=np.ones(8),
    )
    x, hub = run_up.extend_area(area, week, 2), run_up.extend(week, 2)
    assert x.grid.run_up == hub.run_up == ((0, 8), (12, 20))
    assert x.grid.stretches == (12,)
    assert x.grid.residual.tolist() == [10.0] * 12 + [11.5] * 12
    assert x.firm_import_mw.tolist() == [0.0, 1.0, 2.0, 3.0] * 3 + [4, 5, 6, 7] * 3


def test_steps_of_two_lengths_keep_the_outages_of_the_counted_hours():
    # A week in steps of 1 h, then one in steps of 6 h. Its first counted step
    # follows the last one of 1 h, not the run-up step of 6 h before it.
    units, one, six = (_unit("a", 5.0, 0.3, 10.0),), [1.0] * 4, [6.0] * 4
    plain = mc.sample_capacity(units, 8, 4000, 5, step_h=np.array(one + six))
    more = mc.sample_capacity(
        units,
        24,
        4000,
        5,
        step_h=np.array(3 * one + 3 * six),
        run_up=((0, 8), (12, 20)),
    )
    assert np.array_equal(more[:, [8, 9, 10, 11, 20, 21, 22, 23]], plain)


def test_the_run_ups_of_two_weeks_have_outages_of_their_own():
    u = (_unit("a", 1.0, 0.3, 2.0),)
    up = mc.sample_capacity(u, 202, 4000, 1, run_up=((0, 100), (101, 201))) > 0
    first, second = up[:, 0], up[:, 101]
    assert abs(np.corrcoef(first, second)[0, 1]) < 0.06


def test_the_stretches_come_from_the_dates():
    jan = pd.date_range("2030-01-07", periods=48, freq="h")
    days = jan.append(pd.date_range("2030-07-01", periods=24, freq="h"))
    one, w = (("ALL", 0, 72),), np.full(72, 8760 / 72)
    starts = run_up.stretch_starts
    assert starts(days, w, None, one) == (48,)
    assert starts(days[::-1], w, None, one) == tuple(range(1, 72))
    # Hours that stand for themselves are not repeated, so nothing restarts.
    assert starts(days, np.ones(72), None, one) == ()
    assert starts(pd.RangeIndex(72), w, None, one) == ()
    # A longer step is no gap; a new period is a start already.
    steps = np.where(np.arange(72) == 47, (days[48] - days[47]).days * 24 + 1.0, 1.0)
    assert starts(days, w, steps, one) == ()
    stages = pd.MultiIndex.from_arrays([[2030] * 48 + [2040] * 24, days])
    assert starts(stages, w, None, ((2030, 0, 48), (2040, 48, 72))) == ()
    # Three days in one stage, two of them apart, after a stage of two days.
    last = days[:48].append(days)
    stages = pd.MultiIndex.from_arrays([[2030] * 48 + [2040] * 72, last])
    blocks = ((2030, 0, 48), (2040, 48, 120))
    assert starts(stages, np.full(120, 8760 / 72), None, blocks) == (96,)


def test_a_network_with_two_sampled_weeks_says_that_each_is_repeated():
    n = pypsa.Network()
    n.set_snapshots(
        pd.date_range("2030-01-07", periods=168, freq="h").append(
            pd.date_range("2030-07-01", periods=168, freq="h")
        )
    )
    n.snapshot_weightings.loc[:] = WEEK_W / 2
    n.add("Bus", "hub")
    n.add("Load", "town", bus="hub", p_set=10.0)
    n.add("Generator", "a", bus="hub", p_nom=12.0)
    n.add("StorageUnit", "bat", bus="hub", p_nom=10.0, max_hours=10.0)
    n.generators["outage_rate_value"] = 0.03
    n.generators["outage_rate_basis"] = "EFORd"
    n.generators["mttr_hours"] = 72.0
    inputs = mc.snapshot_inputs(n)
    assert inputs.stretches == (168,)
    res = mc.mc_adequacy(inputs, draws=50, max_draws=50, seed=1)
    assert res["run_up"]["stretches"] == 2
    assert run_up.EACH_ALONE.format(n=2) in res["clock"]["notes"]


def test_two_weeks_in_a_row_and_two_apart_are_two_keys():
    def key(inputs):
        return elcc.baseline_key(
            inputs, draws=9, seed=1, cov_target=0.1, max_draws=9, batch=9
        )

    apart = _two_weeks([_unit("a", 12.0, 0.03)], [_store(10.0, 100.0)])
    assert key(apart) != key(replace(apart, stretches=()))


def test_a_common_event_is_run_up_with_its_units():
    # Two units that are only ever out together, for the same event.
    event = SharedEvent("cc", q=0.1, mttr_hours=20.0, members=(0, 1))
    units = (_unit("a", 1.0), _unit("b", 1.0))
    kw = dict(common_cause=(event,), step_h=None)
    up = mc.sample_capacity(units, 72, 20000, 1, run_up=((0, 48),), **kw)
    assert set(np.unique(up)) == {0.0, 2.0}
    assert (up == 0).mean(axis=0) == pytest.approx(0.1, abs=0.012)
    plain = mc.sample_capacity(units, 24, 20000, 1, **kw)
    assert np.array_equal(up[:, 48:], plain)


# ── the steps of the run-up ─────────────────────────────────────────────────


def test_every_series_is_repeated_and_only_where_the_hours_are():
    """Two periods of three steps; the second stands for itself alone."""
    ramp = np.arange(6.0)
    size = np.array([5.0] * 3 + [7.0] * 3)  # one per period
    unit = _unit("a", 9.0)
    inputs = MCInputs(
        units=(
            replace(unit, name="profile", profile=ramp / 10),
            replace(unit, name="sized", capacity_series=size),
            unit,
        ),
        residual=ramp,
        weights=np.array([2000.0] * 3 + [1.0] * 3),
        periods=(("x", 0, 3), ("y", 3, 6)),
        storage=(
            replace(_store(5.0, 20.0), capacity_series=size, energy_series=4 * size),
            _store(5.0, 20.0, "plain"),
            replace(
                _store(5.0, 20.0, "cut off"),
                connected=ramp % 2 == 0,
                chargeable=ramp > 0,
            ),
        ),
        hidden=Hidden(ramp == 1, ramp, "joins “a” with “b”"),
        demand=ramp + 1.0,
        planned_out=((2, np.array([True] + [False] * 5)),),
        import_firm=(("cable", ramp + 1.0),),
    )
    week = np.array([0, 1, 2])
    index = np.concatenate([week, week, week, [3, 4, 5]])
    x = run_up.extend(inputs, 2, earlier=[((0, ramp < 1),), ((1, ramp == 2),)])
    assert x.periods == (("x", 0, 9), ("y", 9, 12)) and x.run_up == ((0, 6),)
    assert np.array_equal(x.residual, index)
    assert np.array_equal(x.weights, [0.0] * 6 + [2000.0] * 3 + [1.0] * 3)
    assert np.array_equal(run_up.counted(x), x.weights > 0)
    assert np.array_equal(x.units[0].profile, index / 10)
    assert np.array_equal(x.units[1].capacity_series, size[index])
    assert x.units[2] is unit and x.storage[1] is inputs.storage[1]
    assert np.array_equal(x.storage[0].capacity_series, size[index])
    assert np.array_equal(x.storage[2].connected, index % 2 == 0)
    assert np.array_equal(x.hidden.hours, index == 1)
    assert np.array_equal(x.hidden.mw, index)
    assert np.array_equal(x.demand, index + 1.0)
    assert np.array_equal(x.storage[2].chargeable, index > 0)
    assert np.array_equal(x.storage[0].energy_series, 4 * size[index])
    [(name, mw)] = x.import_firm
    assert name == "cable" and np.array_equal(mw, index + 1.0)
    # Each repeat has the windows of its own copy, the counted hours theirs.
    out = {i: np.flatnonzero(m).tolist() for i, m in x.planned_out}
    assert out == {0: [0], 1: [5], 2: [6]}
    # A period that stands for itself starts full, whatever the other does.
    assert run_up.counted(inputs).all()
    plan = run_up.plan_of(replace(inputs, planned_out=()))
    assert np.array_equal(plan.start["y"][0], [7 * 4.0, 20.0, 20.0])


@pytest.mark.parametrize("sizes", [(20.0, 2000.0), (2000.0, 20.0)])
def test_a_battery_with_a_size_per_period_enters_each_week_with_its_own(sizes):
    """Its energy does not follow its power, so ``energy_series`` says it for each hour."""

    def hours(*mwh):
        store = replace(
            _store(10.0, max(mwh)),
            capacity_series=np.full(336, 10.0),
            energy_series=np.repeat(mwh, 168),
        )
        periods = (("x", 0, 168), ("y", 168, 336))
        week = _week([_unit("a", 10.0, 0.05)], [store], 8.0, 336, periods=periods)
        res = mc.mc_adequacy(week, draws=400, max_draws=400, seed=3)
        return [res["by_period"][p]["lole_hours"] for p in ("x", "y")]

    x, y = hours(*sizes)
    assert (x > 2 * y) if sizes[0] < sizes[1] else (y > 2 * x)
    # As with one size in both periods, but for the run-up: the larger battery's is longer.
    assert x == pytest.approx(hours(sizes[0], sizes[0])[0], rel=0.01)
    assert y == pytest.approx(hours(sizes[1], sizes[1])[1], rel=0.01)


def _long_repair(repair, load=8.0, store=20.0, **kw):
    """10 MW that is out 5 % of the time, and 5 MW beside it with a repair of ``repair`` hours."""
    slow = replace(_unit("transformer", 5.0, 0.02), mttr_hours=repair)
    return _week([_unit("a", 10.0, 0.05), slow], [_store(10.0, store)], load, **kw)


def _step_counts(monkeypatch) -> list:
    """Takes the number of steps of each run."""
    seen, run_blocks = [], mc._run_blocks

    def watched(x, **kw):
        seen.append(x.residual.size)
        return run_blocks(x, **kw)

    monkeypatch.setattr(mc, "_run_blocks", watched)
    return seen


@pytest.mark.parametrize("hours", [1e8, 1e308])
def test_a_very_long_repair_does_not_make_the_run_up_longer_than_its_limit(monkeypatch, hours):  # fmt: skip
    """10 years of steps are 521 weeks of 168 hours. No run has more, the search for the level included."""
    monkeypatch.setattr(run_up, "STEPS_MAX", 87_600)
    seen = _step_counts(monkeypatch)
    week = _long_repair(hours)
    res = mc.mc_adequacy(week, draws=5, max_draws=5, seed=0)
    assert max(seen) == 522 * 168
    assert res["run_up"]["repeats"] == 521 and res["run_up"]["shortened"] is True
    assert "start_can_add_h" not in res["run_up"]
    [note] = res["clock"]["notes"]
    assert "at most 521 times" in note and f"of “transformer” ({hours:,.0f} h)" in note
    # It starts empty: too short a time before the counted hours must not hide a shortage.
    plan = run_up.plan_of(week)
    assert plan.left == {} and not any(x.any() for x in plan.start["ALL"])


def test_the_limit_is_for_all_stretches_together(monkeypatch):
    """Two periods of a week each: 10 weeks of steps are 5 repeats of both. A repair of 168 h needs 5 and a refill."""
    monkeypatch.setattr(run_up, "STEPS_MAX", 10 * 168)
    two = _long_repair(168.0, hours=336, periods=(("x", 0, 168), ("y", 168, 336)))
    plan = run_up.plan_of(two)
    assert (plan.repeats, plan.shortened, plan.longest) == (5, True, "transformer")
    monkeypatch.setattr(run_up, "STEPS_MAX", 12 * 168)
    two = _long_repair(168.0, hours=336, periods=(("x", 0, 168), ("y", 168, 336)))
    assert (run_up.plan_of(two).repeats, run_up.plan_of(two).shortened) == (6, False)
    # There is always one, however many steps the modelled hours have.
    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    assert run_up.plan_of(_long_repair(168.0)).repeats == 1


def test_the_limit_of_ten_years_a_draw_leaves_long_repairs_alone():
    """Twelve weeks in each of three stages, and the longest repair time of the templates: 36 repeats and a refill."""
    hours = 36 * 168
    starts = tuple(h for h in range(0, hours, 168) if h % (12 * 168))
    week = _long_repair(
        1178.5, hours=hours, weight=4.3, stretches=starts,
        periods=tuple((k, k * 2016, (k + 1) * 2016) for k in range(3)),
    )  # fmt: skip
    plan = run_up.plan_of(week)
    assert plan.repeats == 36 + 1 and not plan.shortened
    # So many steps are simulated for fewer draws at a time.
    assert run_up.draws_at_once(week, plan) == 175_200_000 // (38 * hours) == 762


def test_a_batch_holds_no_more_steps_than_the_limit(monkeypatch):
    """The week with its 4 repeats has 840 steps: 100 draws of it at once, and as before where there is room."""
    week = CASES["one unit"]
    sizes, real = [], mc._simulate_blocks

    def watched(x, **kw):
        sizes.append(kw["draws"])
        return real(x, **kw)

    monkeypatch.setattr(mc, "_simulate_blocks", watched)
    kw = {"draws": 200, "max_draws": 250, "cov_target": 0.0, "seed": 1}
    mc.mc_adequacy(week(), **kw)
    monkeypatch.setattr(run_up, "CELLS_MAX", 200 * 840)
    mc.mc_adequacy(week(), **kw)
    monkeypatch.setattr(run_up, "CELLS_MAX", 200 * 840 - 1)
    mc.mc_adequacy(week(), **kw)
    monkeypatch.setattr(run_up, "CELLS_MAX", 1)
    mc.mc_adequacy(week(), draws=4, max_draws=4, cov_target=-1.0, seed=1)
    assert sizes == [200, 50, 200, 50, 199, 1, 50, 2, 2]
    # The batches after the first, 250 each otherwise, are held to it as well.
    sizes.clear()
    monkeypatch.setattr(run_up, "CELLS_MAX", 100 * 840)
    mc.mc_adequacy(week(), draws=50, max_draws=250, cov_target=0.0, seed=1)
    assert sizes == [50, 100, 100]


@pytest.mark.parametrize("max_draws", [1000, 5000])
def test_smaller_batches_still_run_all_draws_asked_for(monkeypatch, max_draws):
    """A study asks for 1,000 draws, and 300 fit at once. The spread is already small enough after the first 300, but it
    is looked at only after all 1,000. The loops ask for exactly so many and compare the same draws."""
    monkeypatch.setattr(run_up, "CELLS_MAX", 300 * 840)
    week = CASES["one unit"]()
    res = mc.mc_adequacy(week, draws=1000, max_draws=max_draws, cov_target=10.0, seed=1)
    assert res["n_samples"] == 1000 and res["converged"] is True


def _unlike(rng):
    """Two unlike batteries and a hydrogen store, one of them with a smaller size in the second period."""
    stores = []
    for k, (into, out) in enumerate([(0.95, 0.95), (0.85, 0.9), (0.65, 0.5)]):
        mw = float(rng.uniform(1.0, 5.0))
        s = replace(
            _store(mw, mw * float(rng.choice([2.0, 8.0, 60.0])), f"s{k}"),
            eff_store=into,
            eff_dispatch=out,
        )
        if k == rng.integers(3):
            s = replace(s, capacity_series=np.repeat([mw, 0.5 * mw], 168))
        stores.append(s)
    return stores


@pytest.mark.parametrize("seed", range(4))
def test_from_empty_there_are_more_hours_short_and_from_full_fewer(monkeypatch, seed):
    """The same draws, after a run-up of one to three weeks and the long one. The first period's outages are the same
    in all; the second's run-up has others in the long one. With three unlike stores a few draws in 100,000 go the
    other way by an hour or two, which is why ``over_both_starts`` takes the lower and the higher of the two.
    On every second site a bus of its own holds one of the stores, behind feeders that limit how fast it charges."""
    rng = np.random.default_rng(seed)
    days = np.sin(np.arange(336) * 2 * np.pi / 24)
    limit = run_up.STEPS_MAX
    differ = 0
    for k in range(6):
        units = [
            _unit(f"u{i}", rng.uniform(2, 8), rng.uniform(0.02, 0.15), hours)
            for i, hours in enumerate([24.0, 200.0, 500.0])
        ]
        load = sum(u.capacity_mw for u in units) * rng.uniform(0.5, 0.85) * (1 + 0.35 * days)  # fmt: skip
        apart = PocketSpec(
            name="crit",
            feeders=(("f1", 0.02, 72.0),),
            load=0.4 * load,
            units=("u0",),
            stores=("s0",),
            feeder_mw=(0.45 * load,),
        )
        site = partial(
            _week, units, _unlike(rng), load, 336,
            periods=(("x", 0, 168), ("y", 168, 336)), pockets=(apart,) if k % 2 else (),
        )  # fmt: skip
        monkeypatch.setattr(run_up, "STEPS_MAX", limit)
        long = mc._simulate_blocks(site(), draws=100, seed=k)
        monkeypatch.setattr(run_up, "STEPS_MAX", 336 * int(rng.integers(1, 4)))
        cut = site()
        empty = mc._simulate_blocks(cut, draws=100, seed=k)
        assert run_up.plan_of(cut).shortened
        full = mc._simulate_blocks(site(), draws=100, seed=k, initial_soc_frac=1.0)
        for lab in ("x", "y"):
            assert np.all(empty[lab][0] >= full[lab][0] - 1e-9)
        assert np.all(empty["x"][0] >= long["x"][0] - 1e-9)
        assert np.all(long["x"][0] >= full["x"][0] - 1e-9)
        differ += int((empty["x"][0] > full["x"][0]).sum())
    assert differ


def test_a_cut_does_not_change_how_often_a_unit_is_out(monkeypatch):
    """Without the stores the hours short are those of the units alone: the same in every draw, cut or not."""
    week = _long_repair(2000.0, 12.0)
    states = [
        mc.sample_capacity(
            x.units, x.residual.size, 300, 5, periods=x.periods, run_up=x.run_up
        )[:, run_up.counted(x)]
        for x in (run_up.extend(week, 3), run_up.extend(week, 61))
    ]
    assert np.array_equal(*states)
    # And over the counted hours of many draws it is out for its 2 % of the time.
    only = replace(week, units=(replace(week.units[1], mttr_hours=200.0),))
    x = run_up.extend(only, 1)
    mw = mc.sample_capacity(x.units, x.residual.size, 20000, 5, periods=x.periods, run_up=x.run_up)  # fmt: skip
    assert (mw[:, run_up.counted(x)] == 0.0).mean() == pytest.approx(0.02, abs=0.003)


@pytest.mark.parametrize("goal, word", [(0.5, "miss"), (0.999, "not_confident"), (3.0, "pass")])  # fmt: skip
@pytest.mark.parametrize("q, why", [(0.004, "the repair time of “a” is too long"), (0.5, "the simulation is too short")])  # fmt: skip
def test_a_goal_is_missed_only_if_it_is_from_full_stores_too(monkeypatch, goal, word, q, why):  # fmt: skip
    """``goal``: as a share of the hours from empty. The unit is out for all of a run or not at all. From full the store lasts
    through the week before and 48 of the 168 counted hours."""
    from tests._against_goal import plan_verdict

    off = _week([_unit("a", 30.0, q, 1e6)], [_store(30.0, 8.0 * (168 + 48))], 8.0)
    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    res = mc.mc_adequacy(off, draws=2000, max_draws=2000, seed=2)
    assert res["run_up"]["shortened"] is True
    for row in (res, res["by_period"]["ALL"]):
        assert row["from_full"]["lole_hours"] == pytest.approx(
            row["lole_hours"] * 120 / 168
        )
        assert row["lole_ci"][0] < row["from_full"]["lole_hours"]
    zonal = mc_zonal.ZonalInputs(hub=off, areas=())
    again = mc_zonal.zonal_mc_adequacy(zonal, draws=2000, max_draws=2000, seed=2)
    assert again["from_full"] == res["from_full"]
    judged = plan_verdict(res, goal * res["lole_hours"], 2000)
    assert judged["verdict"] == word
    if word == "not_confident":
        assert judged["settle_reason"] == (
            "with empty storage at the start the goal is missed, with full storage it is "
            f"met, and {why} to tell which is right"
        )


def _figure(hours, lo, hi, **periods):
    ends = {"lole_ci": [lo, hi], "eue_ci": [10 * lo, 10 * hi]}
    rows = {k: _figure(*v) for k, v in periods.items()}
    return {"lole_hours": hours, "eue_mwh": 10 * hours, **ends, "by_period": rows}


def test_the_range_covers_both_starts_even_if_the_full_one_is_higher():
    """The first period as expected, the second the other way round."""
    week = _week([_unit("a", 10.0, 0.1)], [_store(10.0, 20.0)], 8.0, periods=(("x", 0, 68), ("y", 68, 168)))  # fmt: skip
    plan = run_up.Plan(1, {}, True, 1e6, {}, 1, True, "a")
    empty = _figure(9.0, 7.0, 11.0, x=(6.0, 5.0, 7.0), y=(3.0, 2.0, 4.0))
    full = _figure(8.0, 6.0, 12.0, x=(4.0, 3.0, 5.0), y=(4.0, 1.0, 6.0))
    res = run_up.over_both_starts(empty, full, plan.open_because, week)
    rows = [res, res["by_period"]["x"], res["by_period"]["y"]]
    assert [r["lole_hours"] for r in rows] == [9.0, 6.0, 3.0]
    assert [r["lole_ci"] for r in rows] == [[6.0, 12.0], [3.0, 7.0], [1.0, 6.0]]
    assert [r["eue_ci"] for r in rows] == [[60.0, 120.0], [30.0, 70.0], [10.0, 60.0]]
    assert [r["from_full"]["lole_hours"] for r in rows] == [8.0, 4.0, 4.0]


@pytest.mark.parametrize("goal", [0.1, 1.2, 167.0])
def test_a_stop_before_the_second_run_leaves_every_goal_open(monkeypatch, goal):
    from tests._against_goal import plan_verdict

    week = _week([_unit("a", 30.0, 0.1, 1e6)], [_store(10.0, 80.0)], 8.0, periods=(("x", 0, 68), ("y", 68, 168)))  # fmt: skip
    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    stop, real = threading.Event(), mc._replay
    monkeypatch.setattr(mc, "_replay", lambda *a: stop.set() or real(*a))
    res = mc.mc_adequacy(week, draws=500, max_draws=500, seed=2, stop_event=stop)
    whole = week.weights[0]
    for row, n in ((res, 168), (res["by_period"]["x"], 68), (res["by_period"]["y"], 100)):  # fmt: skip
        assert row["lole_ci"] == pytest.approx([0.0, n * whole])
        assert row["eue_ci"] == pytest.approx([0.0, 8.0 * n * whole])
        assert row["from_full"]["lole_hours"] is None and row["lole_hours"] > 0.0
    judged = plan_verdict(res, goal * whole, 500)
    assert judged["verdict"] == "not_confident"


@pytest.mark.parametrize("q", [0.004, 0.5])
@pytest.mark.parametrize("zonal", [False, True])
def test_a_stop_before_the_second_run_is_in_the_note(monkeypatch, q, zonal):
    """Both notes: of a repair time that is too long, and of a store that does not settle."""
    week = _week([_unit("a", 30.0, q, 1e6)], [_store(30.0, 1728.0)], 8.0)
    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    stop, real = threading.Event(), mc._replay
    monkeypatch.setattr(mc, "_replay", lambda *a: stop.set() or real(*a))
    kw = {"draws": 500, "max_draws": 500, "seed": 2, "stop_event": stop}
    if zonal:
        res = mc_zonal.zonal_mc_adequacy(mc_zonal.ZonalInputs(hub=week, areas=()), **kw)
    else:
        res = mc.mc_adequacy(week, **kw)
    [note] = res["clock"]["notes"]
    assert "ran twice" not in note
    assert (
        " was stopped before its second run, with full storage at the start, so the range "
        "is as wide as it can be. Run the study again."
    ) in note


# A plan drawn until its goal is decided (``enough_draws.draw_plan``).


@pytest.mark.parametrize("zonal", [False, True])
@pytest.mark.parametrize("goal, word", [(0.5, "miss"), (0.85, "not_confident"), (3.0, "pass")])  # fmt: skip
def test_a_plan_is_drawn_from_both_starts_until_each_is_decided(monkeypatch, goal, word, zonal):  # fmt: skip
    """The site of the test above: from full stores there are 120/168 of the hours from empty ones."""
    from services.adequacy.enough_draws import draw_plan, study_seed

    off = _week([_unit("a", 30.0, 0.1, 1e6)], [_store(30.0, 8.0 * (168 + 48))], 8.0)
    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    ran = []

    def simulate(hub, _areas, **kw):
        ran.append("initial_soc_frac" in kw)
        if zonal:
            return mc_zonal.zonal_mc_adequacy(mc_zonal.ZonalInputs(hub=hub, areas=()), **kw)  # fmt: skip
        return mc.mc_adequacy(hub, **kw)

    empty_h = 0.1 * 8760.0
    res = draw_plan(simulate, off, goal * empty_h, seed=2, seeded=study_seed)
    assert ran == [False, True] and res["run_up"]["shortened"] is True
    assert res["goal"]["verdict"] == word
    assert res["lole_hours"] == pytest.approx(empty_h, rel=0.2)
    low, high = res["lole_ci"]
    assert low < 0.95 * res["from_full"]["lole_hours"]
    # A missed goal, from one start too, has no upper end: a rare outage may add hours.
    assert high > res["lole_hours"] if word == "pass" else high is None
    assert res["from_full"]["lole_hours"] == pytest.approx(empty_h * 120 / 168, rel=0.2)
    assert res["by_period"]["ALL"]["from_full"] == res["from_full"]
    if word == "not_confident":
        assert res["goal"]["undecided_by_start"] is True
        assert res["goal"]["settle_draws"] is None
        assert undecided_text(res, goal * empty_h, 1.0) == (
            "Reliability goal not decided: with empty storage at the start the goal is missed, with full storage it is "
            "met, and the simulation is too short to tell which is right."
        )
    else:
        assert "undecided_by_start" not in res["goal"]


def _starts(hours, stop=None):
    """A simulation whose draws all have ``hours[(battery_help, from full stores)]`` in each period. ``stop``: the run
    from full stores is stopped before its first look, or after it where ``stop`` is an event."""

    def simulate(inputs, _areas, *, until=None, beside=False, battery_help=None, initial_soc_frac=None, max_draws=0, **kw):  # fmt: skip
        full = initial_soc_frac == 1.0
        if full and stop is True:
            raise mc.BatchStopped
        if full and stop is not None:
            stop.set()
        of = hours[battery_help, full]
        n = until.first if until is not None else kw["draws"]
        while until is not None and not until([np.full(n, x) + spread * (-1.0) ** np.arange(n) for x, spread in of]) and until.room(n):  # fmt: skip
            if full and stop is not None:
                break
            n += until.room(n)

        def row(x):
            return {"lole_hours": x, "lole_ci": [x, x], "eue_mwh": x, "eue_ci": [x, x], "event_h": 0.0, "years": 1.0}  # fmt: skip

        rows = {lab: row(x) for (lab, _s, _e), (x, _spread) in zip(inputs.periods, of)}
        out = {**row(sum(x for x, _spread in of)), "by_period": rows, "n_samples": n}
        out["from_full"] = {"lole_hours": None, "why": "the simulation is too short"}
        out["clock"] = {"notes": []}
        if beside:
            uses = [{"name": "bat", "use": "not_counted"}]
            out["batteries"] = {"connection_unknown": True, "matters": True, "uses": uses, "beside": {k: out[k] for k in ("lole_hours", "lole_ci", "eue_ci", "by_period")}}  # fmt: skip
        return out

    return simulate


def _judged(hours, goal=1.0, stop=None, periods=1, asked=None, **kw):
    from services.adequacy.enough_draws import draw_plan

    ends = tuple((f"y{k}", 168 * k, 168 * (k + 1)) for k in range(periods))
    site = _week([_unit("a", 30.0)], (), 8.0, 168 * periods, periods=ends)
    run = _starts(hours, stop)

    def simulate(*a, **sampling):
        if asked is not None:
            asked.append(sampling.get("beside", False))
        return run(*a, **sampling)

    return draw_plan(simulate, site, goal, **kw)


@pytest.mark.parametrize("full, word", [(0.9, "not_confident"), (1.1, "miss")])
def test_the_full_start_of_the_result_beside_counts_as_well(full, word):
    """Both results miss the goal of 1 h from empty stores, and the first one from full ones too."""
    from services.adequacy.grid_connection import beside_helps

    other = beside_helps({"uses": [{"name": "bat", "use": "not_counted"}]})
    hours = {(None, False): [(5.0, 0.0)], (None, True): [(2.0, 0.0)],
             (other, False): [(5.0, 0.0)], (other, True): [(full, 0.0)]}  # fmt: skip
    asked = []
    res = _judged(hours, either=True, asked=asked)
    # The figures beside come from the first run alone.
    assert asked == [True, False, False, False]
    assert res["goal"]["verdict"] == word
    assert res["goal"].get("undecided_by_start", False) is (word == "not_confident")
    assert _judged(hours)["goal"]["verdict"] == "miss"


def test_the_start_can_leave_one_period_open():
    hours = {(None, False): [(0.1, 0.0), (5.0, 0.0)], (None, True): [(0.1, 0.0), (0.5, 0.0)]}  # fmt: skip
    goal = _judged(hours, periods=2, every_stage=True, goal=2.0)["goal"]
    assert [s["verdict"] for s in goal["stages"]] == ["pass", "not_confident"]
    assert goal["worst_stage"]["period"] == "y1" and goal["undecided_by_start"] is True


def test_the_start_that_the_draws_leave_open_says_how_many_it_had():
    """The empty start reaches the goal at the first look; the full one lies on it to the last."""
    hours = {(None, False): [(0.5, 0.0)], (None, True): [(1.0, 0.9)]}
    res = _judged(hours)
    assert res["goal"]["verdict"] == "not_confident" and res["n_samples"] == 500
    assert "undecided_by_start" not in res["goal"]
    said = undecided_text(res, 1.0, 1.0)
    assert "after 256,000 simulated draws, the most there are" in said
    assert "The estimate is 1 h/yr" in said


@pytest.mark.parametrize("goal", [1.0, None])
def test_the_note_says_whether_a_drawn_plan_ran_twice(monkeypatch, goal):
    from services.adequacy.enough_draws import draw_plan

    week = _week([_unit("a", 30.0, 0.5, 1e6)], [_store(30.0, 1728.0)], 8.0)
    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    for stopped in (False, True):
        stop = threading.Event()

        def simulate(hub, _areas, **kw):
            if stopped and "initial_soc_frac" in kw:
                stop.set()
            return mc.mc_adequacy(hub, **kw)

        res = draw_plan(simulate, week, goal, seed=2, stop_event=stop, keep_stopped=True)  # fmt: skip
        [note] = res["clock"]["notes"]
        assert ("ran twice" in note) is not stopped
        assert ("was stopped before its second run" in note) is stopped
        assert "to_come" not in str(res["from_full"])


def test_a_stop_before_the_full_start_of_the_result_beside():
    from services.adequacy.grid_connection import beside_helps

    other = beside_helps({"uses": [{"name": "bat", "use": "not_counted"}]})
    hours = {(None, False): [(5.0, 0.0)], (other, False): [(5.0, 0.0)]}
    goal = _judged(hours, either=True, stop=True, keep_stopped=True)["goal"]
    assert goal["verdict"] == "not_confident" and goal["stopped"] is True


@pytest.mark.parametrize("empty, full", [(0.0, 0.0), (0.0, 90.0), (90.0, 0.0)])
def test_without_a_goal_both_starts_have_to_be_precise(empty, full):
    """The mean of 1 h is precise from the first look on without a spread, and never within 256,000 draws with one."""
    hours = {(None, False): [(1.0, empty)], (None, True): [(1.0, full)]}
    res = _judged(hours, None)
    assert res["precise"] is (empty == full) and res["stopped"] is False


def test_a_stop_during_the_full_start_is_kept_without_a_goal_too():
    hours = {(None, False): [(1.0, 0.0)], (None, True): [(1.0, 90.0)]}
    stop = threading.Event()
    res = _judged(hours, None, stop=stop, stop_event=stop, keep_stopped=True)
    assert res["stopped"] is True and res["precise"] is False
    assert res["from_full"]["lole_hours"] == 1.0


@pytest.mark.parametrize("goal", [0.1, 0.9, 5000.0, None])
def test_a_stop_before_the_full_start_leaves_every_goal_of_a_study_open(goal):
    hours = {(None, False): [(0.5, 0.0), (0.4, 0.0)]}
    with pytest.raises(mc.BatchStopped):
        _judged(hours, goal, stop=True, periods=2, every_stage=True)
    res = _judged(hours, goal, stop=True, periods=2, every_stage=True, keep_stopped=True)  # fmt: skip
    assert res["from_full"]["lole_hours"] is None
    if goal is None:
        assert res["stopped"] and not res["precise"] and res["lole_ci"][0] == 0.0
        return
    judged = res["goal"]
    assert judged["verdict"] == "not_confident" and judged["stopped"]
    assert res["lole_ci"] == [0.0, None]
    assert {s["verdict"] for s in judged["stages"]} == {"not_confident"}
    assert [s["lole_ci_h_per_year"] for s in judged["stages"]] == [[0.0, None]] * 2
    assert "run the study again" in undecided_text(res, goal, 2.0)


@pytest.mark.parametrize("full, word", [(0.6, "pass"), (0.9, "not_confident")])
def test_one_more_heavy_draw_must_fit_from_either_start(full, word):
    """A range up to 1.5 h against 1 h passes where one more draw of 0.3 h still fits: 0.6 + 0.3, but not 0.9 + 0.3."""
    from services.adequacy.lole_verdict import lole_verdict

    said = lole_verdict(0.5, [0.1, 1.5], 1.0, 0.3, 500, 2000, from_full={"lole_hours": full, "why": ""})  # fmt: skip
    assert said["verdict"] == word


def test_a_run_up_cut_short_never_costs_fewer_hours(monkeypatch):
    """The same outages in the counted week, after 2 weeks from empty and after the 26 weeks it should have."""

    def hours():
        parts = mc._simulate_blocks(
            _long_repair(840.0, 13.0, 1000.0), draws=400, seed=3
        )
        return parts["ALL"][0]

    whole = hours()
    monkeypatch.setattr(run_up, "STEPS_MAX", 2 * 168)
    seen = _step_counts(monkeypatch)
    short = hours()
    assert max(seen) == 3 * 168
    assert np.all(short >= whole) and short.sum() > whole.sum()


def test_a_store_that_does_not_refill_within_the_limit_says_after_how_long(monkeypatch):
    """8 MW of load on 7.9 MW: the store never fills again, and 10 weeks are not a year."""
    never = lambda: _week([_unit("a", 7.9, 0.0)], [_store(10.0, 5000.0)], 8.0)  # noqa: E731
    monkeypatch.setattr(run_up, "STEPS_MAX", 10 * 168)
    res = mc.mc_adequacy(never(), draws=2, max_draws=2, seed=0)
    assert res["run_up"]["repeats"] == 10 and res["run_up"]["shortened"] is True
    assert (
        "difference after 10 repeats of the modelled hours." in res["clock"]["notes"][0]
    )


def test_the_copies_without_a_place_in_the_year_have_no_windows_before_them():
    states = ((0.25, ((0, np.ones(168, bool)),)), (0.75, ()))
    week = replace(CASES["one unit"](), planned_states=states)
    [a, b] = run_up.copies(week, 2)
    assert (a[0], b[0]) == (0.25, 0.75) and b[1].planned_out == ()
    assert a[1].residual.size == b[1].residual.size == 3 * 168
    assert np.array_equal(a[1].planned_out[0][1], run_up.counted(a[1]))


def test_without_its_stores_a_result_has_no_run_up():
    week = CASES["one unit"]()
    kw = {"draws": 50, "max_draws": 50, "seed": 1}
    assert "run_up" in mc.mc_adequacy(week, **kw)
    assert "run_up" not in mc.mc_adequacy(week, storage_enabled=False, **kw)
    assert "run_up" not in mc.mc_adequacy(week, exclude_storage={0}, **kw)
    z = _two_areas()
    z = replace(z, hub=replace(z.hub, storage=()))
    assert "run_up" in mc_zonal.zonal_mc_adequacy(z, **kw)
    off = mc_zonal.zonal_mc_adequacy(z, grid_storage_enabled=False, **kw)
    assert "run_up" not in off


def test_a_run_without_one_of_two_batteries_has_a_plan_of_its_own():
    """Asked for one after the other on the same inputs, as the capacity credit does."""
    unit = _unit("a", 12.0, 0.03)
    small, large = _store(10.0, 10.0, "small"), _store(10.0, 200.0, "large")
    week = _week([unit], [small, large])
    both, without = (mc.run_up_plan(week, exclude_storage=x) for x in ((), {1}))
    assert len(both.start["ALL"][0]) == 2 and len(without.start["ALL"][0]) == 1
    alone = mc.run_up_plan(_week([unit], [small]))
    assert without.repeats == alone.repeats


def test_the_line_joins_the_notes_there_are():
    plan = run_up.Plan(53, {}, False, 8.0)
    out = run_up.disclosure(plan, {"clock": {"step_h": 3, "notes": ["Steps of 3 h."]}})
    assert out["clock"] == {
        "step_h": 3,
        "notes": ["Steps of 3 h.", run_up.NOT_REFILLED],
    }


# ── with the battery rule (BATTERY-RELIEF-2) ────────────────────────────────


def _control(fails):
    return mc.ReliefControl(("a", "b"), response_s=1.0, failure_on_demand=fails)


def _grid(control=None, q=0.05, size=60.0, **kw):
    """Two connections of 6 MW for 10 MW, and a battery that refills in 30 h."""
    units = [_unit("a", 6.0, q, 48.0), _unit("b", 6.0, q, 48.0)]
    bat = replace(_store(10.0, size), control=control)
    return _week(units, [bat], import_idx=(0, 1), **kw)


@pytest.mark.parametrize("control", [None, _control(0.0), _control(0.3)])
def test_a_week_with_a_held_battery_costs_what_52_in_a_row_cost(control):
    week = _grid(control)
    one, _ = simulate(week, draws=20000, seed=1)
    year, _ = simulate(_in_a_row(week), draws=700, seed=2)
    noise = np.hypot(one.std() / 20000**0.5, year.std() / 700**0.5)
    assert abs(one.mean() - year.mean()) < 3.5 * noise


def _relief(draws=2000, seed=5):
    names = ("a", "b")
    bat = replace(_store(10.0, 60.0), control=_control(0.5))
    out = mc.Relief([bat], names, seed=seed, draws=draws)
    out.start_block(("bat",))
    return out


def test_the_run_ups_length_does_not_move_the_controls_starts():
    """An overload in step 0 of the counted ones, after 3 or 40 quiet or full ones before them."""
    short, none = np.full(2000, 4.0), np.zeros(2000)
    up, soc, p = np.ones((2, 2000), bool), np.full((1, 2000), 60.0), np.array([10.0])

    def starts(before):
        relief = _relief()
        for k in range(before):
            relief.step(short * (k % 2), none, up, soc, p, counted=False)
        relief.step(none, none, up, soc, p, counted=False)
        relief.step(short, none, up, soc, p)
        return relief.failed["bat"].copy()

    assert 0.45 < starts(0).mean() < 0.55
    assert np.array_equal(starts(0), starts(3)) and np.array_equal(
        starts(0), starts(40)
    )
    # Those of the run-up are others than the counted ones.
    early, late = _relief(), _relief()
    early.step(short, none, up, soc, p, counted=False)
    late.step(short, none, up, soc, p)
    assert 0.4 < (early.failed["bat"] == late.failed["bat"]).mean() < 0.6


@pytest.mark.parametrize("areas", [False, True])
def test_the_counted_steps_say_so_to_the_battery_rule(monkeypatch, areas):
    seen, step = [], mc.Relief.step

    def spy(self, *args, counted=True):
        seen.append((self.draws, bool(counted)))
        return step(self, *args, counted=counted)

    monkeypatch.setattr(mc.Relief, "step", spy)
    week = _grid(_control(0.3))
    if areas:
        area = mc_zonal.GridArea(
            grid=None,
            import_idx=(0, 1),
            firm_import_mw=np.zeros(168),
            delivery_ratio=np.ones(168),
        )
        z = mc_zonal.ZonalInputs(hub=week, areas=(area,))
        plan = mc_zonal.run_up_plan(z)
        mc_zonal.simulate_zonal_blocks(z, draws=7, seed=1)
    else:
        plan = run_up.plan_of(week)
        simulate(week, draws=7, seed=1)
    mine = [counted for draws, counted in seen if draws == 7]
    assert mine == [False] * plan.repeats * 168 + [True] * 168


@pytest.mark.parametrize("areas", [False, True])
def test_an_overload_does_not_last_into_the_next_sampled_week(monkeypatch, areas):
    """Two apart weeks, each overloaded from end to end: the control starts once in each week, not once in all. A draw
    loses both, one or neither."""

    def chain(stream, u, hours, draws, blocks, path, *step):
        path[:] = u.name != "a"

    monkeypatch.setattr(mc, "_unit_chain", chain)
    monkeypatch.setattr(run_up, "make_plan", lambda *a, **k: None)
    week = _grid(_control(0.5), size=1e6)
    apart = replace(
        week,
        residual=np.full(336, 10.0),
        weights=np.full(336, 26.0),
        periods=(("ALL", 0, 336),),
        stretches=(168,),
    )
    kw = {"draws": 4000, "seed": 3, "initial_soc_frac": 1.0}
    if areas:
        area = mc_zonal.GridArea(
            grid=None,
            import_idx=(0, 1),
            firm_import_mw=np.zeros(336),
            delivery_ratio=np.ones(336),
        )
        z = mc_zonal.ZonalInputs(hub=apart, areas=(area,))
        lole, _ = mc_zonal.simulate_zonal_blocks(z, **kw)["ALL"]
    else:
        lole, _ = simulate(apart, **kw)
    for hours, share in ((0.0, 0.25), (4368.0, 0.5), (8736.0, 0.25)):
        assert np.mean(np.isclose(lole, hours)) == pytest.approx(share, abs=0.035)


@pytest.mark.parametrize("areas", [False, True])
def test_the_figure_beside_has_a_run_up_and_an_upper_end_of_its_own(monkeypatch, areas):
    monkeypatch.setattr(run_up, "TRIAL_SHARE", 1.0)  # too short on purpose
    use = BatteryUse("bat", "held", "no_control_stated", "No control is stated.")
    week = _grid(q=0.2, size=386.0, load=9.3, battery_uses=(use,))
    kw = {"draws": 400, "max_draws": 400, "seed": 1, "beside": True}
    if areas:
        area = mc_zonal.GridArea(
            grid=None,
            import_idx=(0, 1),
            firm_import_mw=np.zeros(168),
            delivery_ratio=np.ones(168),
        )
        z = mc_zonal.ZonalInputs(hub=week, areas=(area,))
        res = mc_zonal.zonal_mc_adequacy(z, **kw)
        plans = [mc_zonal.run_up_plan(z, battery_help=x) for x in (None, True)]
    else:
        res = mc.mc_adequacy(week, **kw)
        plans = [mc.run_up_plan(week, battery_help=x) for x in (None, True)]
    held, helped = (p.left["ALL"][0] for p in plans)
    # A held battery stays full; one that helps is emptied and shows its start.
    assert helped > held + 1.0
    for row, more in ((res, held), (res["batteries"]["beside"], helped)):
        lo, hi = row["lole_ci"]
        mean = row["lole_hours"]
        assert hi - mean == pytest.approx(mean - lo + more, rel=1e-9)
        assert row["by_period"]["ALL"]["lole_ci"] == pytest.approx([lo, hi])


def test_the_note_on_a_repair_time_names_what_the_reader_knows():
    """A link's unit is called ``link:<name>`` inside the simulation."""
    week = _week([_unit("link:poc", 10.0, 0.1, 20000.0), _unit("a", 9.0)], [_store(10.0, 20.0)], 8.0)  # fmt: skip
    assert run_up._longest_repair(week, ()) == (20000.0, "poc")
    said = [
        run_up.disclosure(run_up.Plan(n, {}, True, 20000.0, {}, 1, True, "poc"), {})
        for n in (521, 1)
    ]
    notes = [x["clock"]["notes"][0] for x in said]
    assert notes[0] == (
        "The repair time of “poc” (20,000 h) is too long for this simulation, which repeats "
        "the modelled hours at most 521 times before it starts to count. So it ran twice, "
        "with empty and with full storage at the start. The hours without supply are those "
        "with empty storage, and the range covers both runs. Check this repair time."
    )
    assert "at most once before" in notes[1]
