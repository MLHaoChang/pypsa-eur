# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Interruptions a year with a grid area, behind feeders in closed form, and with
shared events and maintenance windows (integrated design, issue 04, part 2).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy import feeder_interruptions as fi
from services.adequacy import mc, mc_zonal, rare_outages
from services.adequacy import outage_frequency as of
from services.adequacy.common_cause import SharedEvent
from services.adequacy.mc import PocketSpec
from tests.test_adequacy_outage_frequency import (
    EVERY,
    WEEK_W,
    _battery,
    _critical,
    _inputs,
    _outage,
    _rare,
    _unit,
)

# -- a grid area --


def _behind_a_grid(
    grid_units,
    grid_storage=(),
    hub_units=(),
    storage=(),
    load=10.0,
    link=12.0,
    common=(),
    **kw,
):
    """The hub's load behind a Link of ``link`` MW that never fails by itself. It
    leaves some of the grid's surplus, or a battery there would never charge."""
    hub = _inputs(
        [_unit("link:poc", link, 1e-12, 1.0), *hub_units], storage, load=load, **kw
    )
    grid = _inputs(grid_units, grid_storage, load=0.0, **kw)
    h = hub.residual.size
    return hub, (
        mc_zonal.GridArea(
            grid=grid,
            import_idx=(0,),
            firm_import_mw=np.zeros(h),
            delivery_ratio=np.ones(h),
            common_mode=common,
        ),
    )


def _drawn(hub, areas, draws, seed):
    count = of.Count()
    mc_zonal.simulate_zonal_blocks(
        mc_zonal.ZonalInputs(hub, areas), draws=draws, seed=seed, count=count
    )
    x = count.draws("ALL", "events")[of.ALL_LOAD]
    return float(x.mean()), 1.96 * float(x.std(ddof=1)) / draws**0.5


@pytest.mark.parametrize("where", ["none", "hub", "grid"])
def test_an_outage_of_the_grid_against_the_formula(where):
    battery = [_battery(4)]
    hub, areas = _behind_a_grid(
        [_rare(20.0, 6.0, 24.0)],
        battery if where == "grid" else (),
        storage=battery if where == "hub" else (),
    )
    mean, half = _drawn(hub, areas, 10_000, 3)
    up = 1.0 - 24.0 / (24.0 + 8760.0 / 6.0)
    exact = 6.0 * up * (1.0 if where == "none" else (1 - 1 / 24.0) ** 4)
    assert abs(mean - exact) < 1.6 * half
    assert half < 0.1 * mean


@pytest.mark.parametrize("where", ["none", "hub", "grid"])
def test_a_full_year_behind_a_grid_has_its_last_hours_before_it(where):
    """Out over New Year and once in summer."""
    unit = replace(
        _outage((0, 5), (4000, 4006), (8750, 8760), hours=8760), capacity_mw=20.0
    )
    battery = [_battery(2)]
    hub, areas = _behind_a_grid(
        [unit],
        battery if where == "grid" else (),
        storage=battery if where == "hub" else (),
        hours=8760,
        weight=1.0,
    )
    row = of.interruptions(hub, areas=areas, draws=1)["by_period"]["ALL"][of.ALL_LOAD]
    assert row["per_year"] == 2
    assert row["hours_per_year"] == (21 if where == "none" else 15)
    assert row.get("hours_per_year_carried") == (None if where == "none" else 17)


@pytest.mark.parametrize("step", [1.0, 3.0])
def test_a_battery_of_the_grid_that_empties_begins_one_interruption(step):
    hours = int(168 / step)
    out = slice(int(30 / step), int(36 / step))
    up = np.ones(hours)
    up[out] = 0.0
    kw = {} if step == 1.0 else {"step_h": np.full(hours, step)}
    hub, areas = _behind_a_grid(
        [_unit("plant", 20.0, profile=up)],
        [_battery(4)],
        hours=hours,
        weight=step * WEEK_W,
        **kw,
    )
    row = of.interruptions(hub, areas=areas, draws=1)["by_period"]["ALL"][of.ALL_LOAD]
    assert row["per_year"] == pytest.approx(WEEK_W)
    assert row["hours_per_year"] == pytest.approx(2 * WEEK_W)


@pytest.mark.parametrize(
    "kw",
    [{}, {"step_h": np.full(168, 2.0)}, {"hours": 8760, "weight": 1.0}],
    ids=["week", "steps of 2 h", "year"],
)
@pytest.mark.parametrize("stores", [False, True])
def test_the_count_changes_no_figure_with_a_grid_area(kw, stores):
    cm = mc_zonal.CommonMode("poc", 0.02, 30.0, 0)
    hours = kw.get("hours", 168)
    pocket = PocketSpec(
        "it", (("feeder", 0.05, 30.0),), np.full(hours, 5.0), units=("own",)
    )
    hub, areas = _behind_a_grid(
        [_unit("plant", 14.0, 0.05, 40.0)],
        [_battery(3)] if stores else (),
        [_unit("own", 3.0, 0.1, 20.0)],
        [_battery(5, 4.0)] if stores else (),
        common=(cm,),
        **kw,
    )
    hub = replace(hub, pockets=(pocket,))
    z = mc_zonal.ZonalInputs(hub, areas)
    # Above the 40 draws: exactly one batch.
    seen = dict(draws=40, max_draws=40, seed=5)
    plain = mc_zonal.zonal_mc_adequacy(z, **seen)
    count = of.Count()
    assert mc_zonal.zonal_mc_adequacy(z, count=count, **seen) == plain
    hours = count.draws("ALL", "hours")[of.ALL_LOAD].mean()
    assert hours == pytest.approx(plain["lole_hours"], rel=1e-12)
    assert 0 < count.draws("ALL", "events")[of.ALL_LOAD].mean() < hours


@pytest.mark.parametrize("stores", [False, True])
@pytest.mark.parametrize("place", [("grid", 0, 0), ("common_mode", 0, 0)])
def test_the_count_changes_no_figure_of_a_rare_outage_of_the_grid(place, stores):
    hub, areas = _behind_a_grid(
        [_unit("plant", 14.0, 0.05, 40.0)],
        [_battery(3)] if stores else (),
        common=(mc_zonal.CommonMode("poc", 0.02, 30.0, 0),),
    )
    hub, areas = rare_outages._with_certain(hub, areas, place)
    z = mc_zonal.ZonalInputs(hub, areas)
    plain = mc_zonal.zonal_mc_adequacy(z, draws=40, max_draws=40, seed=11)
    counted = mc_zonal.zonal_mc_adequacy(
        z, draws=40, max_draws=40, seed=11, count=of.Count()
    )
    assert counted == plain
    assert plain["lole_hours"] > 0


def test_a_shortfall_behind_a_grid_reaches_the_critical_load():
    """The grid gives 6 of 10 MW for 10 h; 4 MW is other load."""
    up = np.ones(168)
    up[10:20] = 0.6
    hub, areas = _behind_a_grid([_unit("plant", 10.0, profile=up)])
    got = of.interruptions(hub, areas=areas, draws=1, critical=_critical(6.0, 4.0))[
        "by_period"
    ]["ALL"]
    assert [got[s]["per_year"] for s in EVERY] == pytest.approx([WEEK_W, 0, WEEK_W])


def test_an_area_without_a_grid_of_its_own_has_no_battery():
    """Its Link alone fails; with no store there is one figure for the hours."""
    up = np.ones(8760)
    up[:5] = up[-10:] = 0.0
    hub = _inputs([_unit("link:poc", 12.0, profile=up)], hours=8760, weight=1.0)
    area = mc_zonal.GridArea(
        grid=None,
        import_idx=(0,),
        firm_import_mw=np.zeros(8760),
        delivery_ratio=np.ones(8760),
    )
    got = of.interruptions(hub, areas=(area,), draws=1)
    row = got["by_period"]["ALL"][of.ALL_LOAD]
    assert (row["per_year"], row["hours_per_year"]) == (1, 15)
    assert "hours_per_year_carried" not in row
    assert of.AS_THE_YEAR_BEFORE not in got["notes"]


@pytest.mark.parametrize("on, hours", [(True, 6), (False, 10)])
def test_a_battery_of_the_grid_that_is_switched_off_does_not_count(on, hours):
    hub, areas = _behind_a_grid(
        [replace(_outage((10, 20)), capacity_mw=20.0)], [_battery(4)]
    )
    count = of.Count()
    kw = dict(draws=1, seed=0, grid_storage_enabled=on)
    z = mc_zonal.ZonalInputs(hub, areas)
    got = mc_zonal.simulate_zonal_blocks(z, count=count, **kw)
    assert count.draws("ALL", "hours")[of.ALL_LOAD] == pytest.approx(hours * WEEK_W)
    assert got["ALL"][0] == pytest.approx(hours * WEEK_W)


@pytest.mark.parametrize("base, short", [(5.0, 0), (5.1, 1)])
def test_a_pocket_beside_a_grid_helps_the_hub_by_what_gets_there(base, short):
    """5 MW may leave the pocket: 2 MW of its battery and 3 MW of its load."""
    up = np.ones(168)
    up[10:20] = 0.0
    full = np.full(168, 20.0)
    pocket = PocketSpec(
        "it",
        (("feeder", 0.0, 1.0),),
        np.full(168, 5.0),
        units=("own",),
        stores=("bat",),
        feeder_mw=(full,),
        back_mw=(full / 4,),
    )
    hub, areas = _behind_a_grid(
        [_unit("plant", 40.0, profile=up)],
        hub_units=[_unit("own", 5.0)],
        storage=[_battery(40, 2.0)],
        load=base + 5.0,
        link=30.0,
    )
    hub = replace(hub, pockets=(pocket,))
    critical = _critical(base, 0.0, it=(0.0, 5.0))
    got = of.interruptions(hub, areas=areas, draws=1, critical=critical)
    row = got["by_period"]["ALL"]
    assert row[of.CUT_LAST]["per_year"] == pytest.approx(short * WEEK_W)
    assert row[of.ALL_LOAD]["per_year"] == pytest.approx(WEEK_W)


# -- feeders in closed form --

FULL = np.full(168, 10.0)


def _links(n, q=(0.02, 0.03, 0.05), mttr=(200.0, 300.0, 400.0), mw=None):
    return tuple((f"f{j}", q[j], mttr[j], mw) for j in range(n))


def _count(inputs, *feeders):
    return fi.per_period(inputs, feeders)


def _site(load=10.0, **kw):
    return _inputs([_unit("base", 100.0)], load=load, **kw)


def test_all_parallel_feeders_out_end_with_any_repair():
    """The sum of the repair rates holds."""
    q, m = (0.02, 0.03), (200.0, 300.0)
    for n, exact in ((1, q[0] / m[0]), (2, q[0] * q[1] * (1 / m[0] + 1 / m[1]))):
        x = fi.Feeders("it", _links(n), FULL)
        starts, hours = _count(_site(), x)["ALL"][of.ALL_LOAD]
        # Two repairs in one hour count once in the simulation's steps.
        assert starts == pytest.approx(8760 * exact, rel=1e-2)
        assert hours == pytest.approx(8760 * np.prod(q[:n]))


def test_two_of_three_feeders_needed_adds_up_the_pairs():
    q, m = (0.02, 0.03, 0.05), (200.0, 300.0, 400.0)
    x = fi.Feeders("it", _links(3, mw=np.full(168, 5.0)), FULL)
    pairs = [(0, 1, 2), (0, 2, 1), (1, 2, 0)]
    exact = 8760 * sum(
        q[i] * q[j] * (1 - q[k]) * (1 / m[i] + 1 / m[j]) for i, j, k in pairs
    )
    starts, _ = _count(_site(), x)["ALL"][of.ALL_LOAD]
    assert starts == pytest.approx(exact, rel=1e-2)
    # Not the sum of the repair rates of all three out.
    assert starts > 5 * 8760 * np.prod(q) * sum(1 / x for x in m)


DAY = np.where(np.arange(168) % 24 < 12, 10.0, 0.0)
SIZES = np.where(np.arange(168) % 24 < 18, 8.0, 3.0)


@pytest.mark.parametrize(
    "load, mw, kw",
    [
        (FULL, None, {}),
        (DAY, None, {}),
        (np.where(np.arange(168) % 24 < 12, 10.0, 6.0), SIZES, {}),
        (DAY, None, {"step_h": np.full(168, 3.0)}),
        (
            np.arange(168) % 5 * 3.0,
            np.full(168, 5.0),
            {"step_h": np.where(np.arange(168) % 2 == 0, 1.0, 2.0)},
        ),
        (
            np.resize(DAY, 336),
            None,
            {"hours": 336, "weight": WEEK_W / 2, "stretches": (170,)},
        ),
        (np.where(np.arange(168) > 160, 10.0, 4.0), None, {"weight": 1.0}),
    ],
    ids=[
        "constant",
        "by day",
        "sizes by the hour",
        "steps of 3 h",
        "uneven steps",
        "two weeks",
        "alone",
    ],
)
def test_the_closed_form_is_what_the_simulation_draws(load, mw, kw):
    """The same feeders sampled, with nothing behind them."""
    q, m = (0.1, 0.2, 0.15), (20.0, 12.0, 30.0)
    links = _links(3 if mw is not None else 2, q, m, mw)
    inputs = _site(**kw)
    starts, hours = _count(inputs, fi.Feeders("it", links, load))["ALL"][of.ALL_LOAD]
    pocket = PocketSpec(
        "it",
        tuple(x[:3] for x in links),
        load,
        feeder_mw=() if mw is None else (mw,) * 3,
    )
    count = of.Count()
    mc._simulate_blocks(
        replace(inputs, pockets=(pocket,)), draws=12_000, seed=8, count=count
    )
    for want, what in ((starts, "events"), (hours, "hours")):
        x = count.draws("ALL", what)[of.ALL_LOAD]
        half = 1.96 * x.std(ddof=1) / x.size**0.5
        assert abs(x.mean() - want) < 1.6 * half
        assert half < 0.08 * want


def _pockets(**kw):
    a = cf.Pocket(
        ["it"],
        ["f0", "f1"],
        0.0006,
        load=DAY,
        q={"f0": 0.02, "f1": 0.03},
        pocket_buses=["it"],
    )
    b = cf.Pocket(
        ["or"],
        ["g"],
        0.01,
        load=FULL,
        q={"g": 0.01},
        pocket_buses=["or"],
        feeder_mw={"g": np.full(168, 20.0)},
    )
    rows = [{"name": x, "mttr_hours": 50.0} for x in ("f0", "f1", "g")]
    return [replace(a, **kw), b], rows


def test_the_hours_are_those_the_study_composes():
    pockets, rows = _pockets()
    feeders, left = fi.closed_form(pockets, rows)
    assert left == [] and [x.name for x in feeders] == ["it", "or"]
    site = _inputs([_unit("gen", 15.0, 0.05, 30.0)])
    got = of.interruptions(site, draws=50, seed=2, feeders=feeders)
    row = got["by_period"]["ALL"][of.ALL_LOAD]
    study = cf.compose(got["run"], pockets, weights=site.weights, periods=site.periods)
    assert row["hours_per_year"] == pytest.approx(study["lole_hours"], rel=1e-12)
    assert row["hours_per_year"] > got["run"]["lole_hours"] > 0
    alone = [_count(site, x)["ALL"][of.ALL_LOAD][0] for x in feeders]
    assert row["per_year_feeders"] == pytest.approx(sum(alone))
    bare = of.interruptions(site, draws=50, seed=2)["by_period"]["ALL"][of.ALL_LOAD]
    assert row["per_year"] == pytest.approx(bare["per_year"] + sum(alone))


@pytest.mark.parametrize(
    "change",
    [{"bound": True}, {"unmet": np.zeros(168)}, {"only_out": [("f0",)]}, {"q": {}}],
)
def test_a_bus_that_cannot_be_worked_out_is_named(change):
    pockets, rows = _pockets(**change)
    feeders, left = fi.closed_form(pockets, rows)
    assert [x.name for x in feeders] == ["or"] and left == ["it"]
    got = of.interruptions(_site(), draws=1, feeders=feeders, left_out=left)
    assert of.FEEDERS_LEFT_OUT.format(names="it") in got["notes"]
    assert of.FEEDERS_NOT_GIVEN not in got["notes"]
    assert of.FEEDERS_NOT_GIVEN in of.interruptions(_site(), draws=1)["notes"]


def test_a_bus_without_a_repair_time_is_named_and_a_sampled_one_is_not_here():
    pockets, rows = _pockets()
    rows[0]["mttr_hours"] = None
    assert fi.closed_form(pockets, rows)[1] == ["it"]
    pockets, rows = _pockets(sampled=True)
    feeders, left = fi.closed_form(pockets, rows)
    assert [x.name for x in feeders] == ["or"] and left == []


def test_a_feeder_keeps_its_repair_time():
    """One feeder of 1 % unavailability, out for 50 h: ends as often as it begins."""
    pockets, rows = _pockets()
    feeders, _ = fi.closed_form(pockets, rows)
    assert feeders[1].links[0][:3] == ("g", 0.01, 50.0)
    got = _count(_site(), feeders[1])["ALL"][of.ALL_LOAD]
    assert got == pytest.approx((8760 * 0.01 / 50, 87.6))


def test_a_feeder_that_never_fails_needs_no_repair_time():
    pockets, rows = _pockets(q={"f0": 0.02, "f1": 0.0})
    rows[1]["mttr_hours"] = None
    feeders, left = fi.closed_form(pockets, rows)
    assert left == []
    assert _count(_site(), feeders[0])["ALL"][of.ALL_LOAD] == (0, 0)


def test_a_feeder_that_carries_nothing_is_out():
    none = {"f0": np.full(168, 20.0), "f1": np.zeros(168)}
    pockets, rows = _pockets(feeder_mw=none)
    rows[1]["mttr_hours"] = None
    feeders, left = fi.closed_form(pockets, rows)
    assert left == [] and [x[0] for x in feeders[0].links] == ["f0"]


@pytest.mark.parametrize("many, left", [(12, []), (13, ["it"])])
def test_a_bus_with_too_many_feeders_is_named(many, left):
    names = [f"f{j}" for j in range(many)]
    pockets, rows = _pockets(feeders=names, q=dict.fromkeys(names, 0.01))
    rows += [{"name": x, "mttr_hours": 50.0} for x in names]
    assert fi.closed_form(pockets, rows)[1] == left


def test_the_critical_load_behind_feeders():
    """Two feeders of 6 MW, 10 MW of load: with one out 4 MW is missing."""
    links = _links(2, mw=np.full(168, 6.0))
    one = _count(_site(), fi.Feeders("it", links, FULL))["ALL"][of.ALL_LOAD]
    both = _count(_site(), fi.Feeders("it", _links(2), FULL))["ALL"][of.ALL_LOAD]
    got = _count(_site(), fi.Feeders("it", links, FULL, np.full(168, 5.0)))["ALL"]
    assert got[of.ALL_LOAD] == got[of.CUT_FIRST] == pytest.approx(one)
    assert got[of.CUT_LAST] == pytest.approx(both)
    none = _count(_site(), fi.Feeders("it", links, FULL, np.zeros(168)))["ALL"]
    assert none[of.CUT_FIRST] == none[of.CUT_LAST] == (0, 0)


def test_too_many_feeders_are_refused():
    with pytest.raises(ValueError, match="13 feeders"):
        fi.Feeders("it", (("f", 0.1, 1.0, None),) * 13, FULL)
    fi.Feeders("it", (("f", 0.1, 1.0, None),) * 12, FULL)


def test_the_critical_load_behind_feeders_is_read_from_the_network():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", "AC")
    n.add("Bus", ["hub", "it", "grid"], carrier="AC")
    n.add("Load", "server", bus="it", p_set=[5.0, 6.0])
    n.add("Load", "fans", bus="it", p_set=1.0)
    n.add("Load", "town", bus="grid", p_set=100.0)
    got = of.critical_load(
        n, ["server"], buses=["hub", "it"], feeder_buses={"it": ["it"]}
    )
    # It stays part of the hub's balance, which the simulation does not split.
    assert got.hub.tolist() == got.behind_feeders["it"].tolist() == [5.0, 6.0]
    assert got.hub_other.tolist() == [1.0, 1.0]
    assert of.critical_load(n, ["town"], buses=["hub", "it"]) is None


# -- shared events and maintenance windows --


def _chain(q, mttr):
    t = mc.transition_probs(q, mttr)
    return np.array([[1 - t.p_fail, t.p_fail], [t.p_repair, 1 - t.p_repair]])


def test_a_shared_event_against_the_exact_chain():
    """Two units that each carry the load, out together by the event or both alone."""
    parts = [(0.1, 20.0), (0.05, 10.0), (0.02, 40.0)]
    a, b = (_unit(x, 10.0, *parts[k]) for k, x in enumerate("ab"))
    week = _inputs([a, b], common_cause=(SharedEvent("e", *parts[2], (0, 1)),))
    prob, move = np.ones(1), np.ones((1, 1))
    for q, m in parts:
        prob = np.kron(prob, [1 - q, q])
        move = np.kron(move, _chain(q, m))
    short = np.array(
        [e or (x and y) for x in (0, 1) for y in (0, 1) for e in (0, 1)], float
    )
    exact = 8760 * (prob * (1 - short)) @ move @ short
    count = of.Count()
    mc._simulate_blocks(week, draws=20_000, seed=6, count=count)
    x = count.draws("ALL", "events")[of.ALL_LOAD]
    half = 1.96 * x.std(ddof=1) / x.size**0.5
    assert abs(x.mean() - exact) < 1.6 * half
    assert half < 0.05 * exact


def test_a_maintenance_window_beside_random_outages_against_the_exact_chain():
    """Four weeks, a window from the first week's hour 150 to the second's hour 10."""
    q, mttr = 0.05, 30.0
    late, early = np.arange(168) >= 150, np.arange(168) < 10
    week = replace(
        _inputs([_unit("gen", 10.0, q, mttr)]),
        planned_states=((0.25, ((0, late),)), (0.25, ((0, early),)), (0.5, ())),
        planned_year=(0, 1, 2, 2),
    )
    out = np.zeros(4 * 168)
    out[150:178] = 1.0
    move, exact = _chain(q, mttr), 0.0
    for h in range(out.size):
        was, now = out[h - 1], out[h]
        supplied = np.array([(1 - q) * (1 - was), 0.0])
        exact += supplied @ move @ np.array([now, 1.0])
    exact *= 8760 / out.size
    count = of.Count()
    mc._simulate_blocks(week, draws=20_000, seed=7, count=count)
    x = count.draws("ALL", "events")[of.ALL_LOAD]
    half = 1.96 * x.std(ddof=1) / x.size**0.5
    assert abs(x.mean() - exact) < 1.6 * half
    assert half < 0.05 * exact


def test_the_feeders_are_worked_out_a_few_steps_at_a_time(monkeypatch):
    r = np.random.default_rng(5)
    load = r.uniform(4.0, 10.0, 168).round(1)
    links = tuple(
        (f"f{k}", 0.01 * (k + 1), 40.0, r.uniform(2.0, 6.0, 168).round(1))
        for k in range(3)
    )
    feeders = [fi.Feeders("it", links, load, 0.4 * load)]
    x = _inputs([], load=load)
    whole = fi.per_period(x, feeders)["ALL"]
    assert len(whole) == 3 and all(v[0] > 0.0 for v in whole.values())
    # Eight combinations: five steps at a time, and never less than one.
    for cells in (40, 1):
        monkeypatch.setattr(fi, "MAX_CELLS", cells)
        parts = fi.per_period(x, feeders)["ALL"]
        for s, v in whole.items():
            assert parts[s] == pytest.approx(v, rel=1e-12)


def test_a_count_leaves_the_trace_of_the_study():
    hub, areas = _behind_a_grid([_rare(20.0, 6.0, 24.0)], [_battery(4)])
    traces = []
    for count in (None, of.Count()):
        trace: dict = {}
        mc_zonal.simulate_zonal_blocks(
            mc_zonal.ZonalInputs(hub, areas),
            draws=50,
            seed=1,
            trace=trace,
            count=count,
        )
        traces.append(trace)
    assert traces[0] == traces[1]
    assert traces[0]["areas"][0]["support_mwh"] > 0.0


#: Four weeks a year: a window from the first one's hour 150 to the second one's hour 10.
FOUR_WEEKS = (0, 1, 2, 2)


def _window(unit):
    late, early = np.arange(168) >= 150, np.arange(168) < 10
    return {
        "planned_states": (
            (0.25, ((unit, late),)),
            (0.25, ((unit, early),)),
            (0.5, ()),
        ),
        "planned_year": FOUR_WEEKS,
    }


@pytest.mark.parametrize("window_on", ["link", "machine"])
def test_a_maintenance_window_on_a_site_of_two_areas_against_the_exact_chain(window_on):
    """The same chain as at a site of one area, with the plant behind the grid. The
    load needs both the Link and the machine of the hub."""
    q, mttr = 0.05, 30.0
    hub, areas = _behind_a_grid(
        [_unit("plant", 5.0, q, mttr)], hub_units=[_unit("machine", 5.0)], link=5.0
    )
    hub = replace(hub, **_window(["link", "machine"].index(window_on)))
    out = np.zeros(4 * 168)
    out[150:178] = 1.0
    move, exact = _chain(q, mttr), 0.0
    for h in range(out.size):
        supplied = np.array([(1 - q) * (1 - out[h - 1]), 0.0])
        exact += supplied @ move @ np.array([out[h], 1.0])
    exact *= 8760 / out.size
    mean, half = _drawn(hub, areas, 20_000, 7)
    assert abs(mean - exact) < 1.6 * half
    assert half < 0.05 * exact


@pytest.mark.parametrize("where", ["none", "hub", "grid"])
def test_a_maintenance_window_on_a_site_of_two_areas_by_hand(where):
    """The Link is out for 28 h over the end of a week, once in four weeks: one
    interruption, not two. A battery of 4 h at the hub carries the first four; one
    behind the Link can't help."""
    battery = [_battery(4)]
    hub, areas = _behind_a_grid(
        [_unit("plant", 20.0)],
        battery if where == "grid" else (),
        storage=battery if where == "hub" else (),
    )
    hub = replace(hub, **_window(0))
    got = of.interruptions(hub, areas=areas, draws=3)
    row = got["by_period"]["ALL"][of.ALL_LOAD]
    times, hours = 8760 / 672, 24 if where == "hub" else 28
    assert row["per_year"] == pytest.approx(times)
    assert row["hours_per_year"] == pytest.approx(hours * times)
    assert got["run"]["eue_mwh"] == pytest.approx(10.0 * hours * times)


@pytest.mark.parametrize("stores", [False, True])
def test_the_count_changes_no_figure_with_a_window_on_a_site_of_two_areas(stores):
    battery = [_battery(4)] if stores else ()
    hub, areas = _behind_a_grid(
        [_unit("plant", 20.0, 0.05, 30.0)],
        battery,
        hub_units=[_unit("own", 5.0, 0.1, 20.0)],
        storage=battery,
        common_cause=(),
    )
    event = SharedEvent("both", 0.02, 25.0, (0, 1))
    hub = replace(hub, common_cause=(event,), **_window(0))
    z = mc_zonal.ZonalInputs(hub, areas)

    def run(**kw):
        seed = np.random.SeedSequence(5)
        first = mc_zonal.simulate_zonal_blocks(z, draws=300, seed=seed, **kw)
        # The next batch draws from the same stream with and without a count.
        return first, mc_zonal.simulate_zonal_blocks(z, draws=300, seed=seed, **kw)

    count = of.Count()
    for plain, counted in zip(run(), run(count=count)):
        for a, b in zip(plain["ALL"], counted["ALL"]):
            assert np.array_equal(a, b)
        assert plain["ALL"][0].any()
    hours = count.draws("ALL", "hours")[of.ALL_LOAD]
    assert hours == pytest.approx(np.concatenate([x["ALL"][0] for x in run()]))


def test_an_event_shared_with_the_link_to_the_grid_is_one_interruption():
    """The Link and the hub's machine, either of which carries the load, fail together:
    the same outages, and so the same count, as at a site of one area."""
    event = SharedEvent("both", 0.05, 20.0, (0, 1))
    hub, areas = _behind_a_grid(
        [_unit("plant", 1000.0)], hub_units=[_unit("machine", 12.0)]
    )
    hub = replace(hub, common_cause=(event,))
    one = of.Count()
    mc._simulate_blocks(hub, draws=2000, seed=4, count=one)
    x = one.draws("ALL", "events")[of.ALL_LOAD]
    mean, half = _drawn(hub, areas, 2000, 4)
    assert mean == x.mean() > 0
    # Both go at the start of an event: its rate times the time without one.
    exact = 8760 * 0.95 * mc.transition_probs(0.05, 20.0).p_fail
    assert abs(mean - exact) < 1.6 * half
