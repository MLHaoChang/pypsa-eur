# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-39: outages that rarely come together (``joint_outages``), against the
simulation itself, against hand figures, and over many seeds."""

from __future__ import annotations

import math
import threading
from dataclasses import replace

import numpy as np
import pypsa
import pytest

from services.adequacy import joint_outages as J
from services.adequacy import mc, mc_zonal, rare_outages
from services.adequacy.common_cause import SharedEvent
from services.adequacy.copt import CoptUnit
from services.adequacy.grid_connection import BatteryUse, span_both
from services.adequacy.lole_verdict import lole_verdict
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec
from tests._against_goal import against_goal, plan_verdict


def _unit(name, mw, q=0.01, mttr=200.0, **kw):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr, **kw)


def _site(units, load=10.0, hours=8760, weight=1.0, **kw):
    return MCInputs(
        units=tuple(units),
        residual=np.resize(np.asarray(load, dtype=float), hours),
        weights=np.full(hours, float(weight)),
        periods=kw.pop("periods", (("ALL", 0, hours),)),
        **kw,
    )


def _two(**kw):
    return _site([_unit("a", 10.0), _unit("b", 10.0)], **kw)


BAT = StorageSpec("bat", 10.0, 20.0, 1.0, 1.0)


def _judged(inputs, seed, draws=200, goal=0.5):
    res = mc.mc_adequacy(inputs, draws=draws, max_draws=draws, seed=seed)
    out = rare_outages.with_rare_outages(res, inputs, None)
    verdict = lole_verdict(
        out["lole_hours"],
        out["lole_ci"],
        goal,
        out["event_h"],
        draws,
        20_000,
        out.get("rare_outages"),
    )
    return res, out, verdict


# ── the hand case ───────────────────────────────────────────────────────────


def test_two_units_that_rarely_fail_together_never_meet_a_goal_they_miss():
    site, blind = _two(), 0
    for seed in range(200):
        res, out, verdict = _judged(site, seed)
        blind += res["lole_ci"][1] == 0.0
        assert out["lole_ci"][1] >= 0.876 - 1e-9
        assert verdict["verdict"] != "pass"
    assert blind > 15  # what the finding is about


def test_the_line_names_them_and_what_settles_it():
    site = _two()
    seed = next(s for s in range(50) if _judged(site, s)[0]["lole_ci"][1] == 0.0)
    _, out, verdict = _judged(site, seed)
    [line] = out["rare_outages"]
    assert line["name"] == rare_outages.SEVERAL
    assert line["upper_h"] == pytest.approx(0.876)
    assert line["draws_needed"] == 6000
    assert verdict["held_by"] == [rare_outages.SEVERAL]
    assert verdict["settle_draws"] == 6000
    # A goal above the figure is met, and enough runs need no line.
    assert _judged(site, seed, goal=1.5)[2]["verdict"] == "pass"
    assert "rare_outages" not in _judged(site, 1, draws=9000)[1]


def test_the_range_over_both_battery_results_keeps_the_line():
    """The app cannot tell which connection limits the site, so the range covers the result with the battery's help
    and the one without. Of the two units out together the first run saw nothing; both ends need the line."""
    use = BatteryUse("bat", "connection_unknown", "connection_unknown", "Not known.")
    # 20 MWh carry the 10 MW for two of about 100 hours together.
    site = _two(
        storage=(BAT,),
        battery_uses=(use,),
        connection_unknown=(("plain_link", ("tie",), True),),
    )
    for seed in range(40):
        res = mc.mc_adequacy(site, draws=200, max_draws=200, seed=seed, beside=True)
        both = span_both(res)
        beside = both["batteries"].get("beside", both)
        assert beside["lole_hours"] <= res["lole_hours"]
        out = rare_outages.with_rare_outages(both, site, None)
        assert out["lole_ci"][0] == min(res["lole_ci"][0], beside["lole_ci"][0])
        assert out["lole_ci"][1] >= max(0.876 - 1e-9, beside["lole_ci"][1])
        found = lole_verdict(
            out["lole_hours"],
            out["lole_ci"],
            0.5,
            out["event_h"],
            200,
            20_000,
            out.get("rare_outages"),
        )
        assert found["verdict"] != "pass"


def test_one_unit_out_reads_as_before():
    """``rare_outages`` has the exact figure of a single unit already."""
    site = _site([_unit("poc", 10.0, 1e-4)], hours=168, weight=8760 / 168)
    res = mc.mc_adequacy(site, draws=200, max_draws=200, seed=0)
    out = against_goal(res, site, None, seed=0)
    assert [x["name"] for x in out["rare_outages"]] == ["poc"]
    assert out["lole_ci"][1] == pytest.approx(0.876)


def test_any_two_of_three():
    # Any one carries the load: short with all three out.
    three = _site([_unit(x, 5.0) for x in "abc"], load=5.0)
    [(hours, mwh)] = J.figures(three)
    assert hours == pytest.approx(8760 * 1e-6)
    # It takes two: short with any two out.
    three = _site([_unit(x, 10.0) for x in "abc"], load=15.0)
    [(hours, mwh)] = J.figures(three)
    two, all_out = 3 * 1e-4 * 0.99, 1e-6
    assert hours == pytest.approx(8760 * (two + all_out))
    assert mwh == pytest.approx(8760 * (5 * two + 15 * all_out))


# ── against the simulation ──────────────────────────────────────────────────


def _mean(x):
    return x.mean(), x.std() / len(x) ** 0.5


def _agree(inputs, draws=4000, seed=0):
    [got] = J.figures(inputs)
    for want, x in zip(got, mc.simulate(inputs, draws=draws, seed=seed)):
        mean, error = _mean(x)
        assert abs(mean - want) < 4.0 * error + 1e-9


@pytest.mark.parametrize("seed", range(6))
def test_without_storage_it_is_what_the_simulation_finds(seed):
    rng = np.random.default_rng(seed)
    hours = 72
    units = [
        _unit(f"u{i}", rng.uniform(2, 8), rng.uniform(0.05, 0.3), rng.uniform(3, 30))
        for i in range(4)
    ]
    units.append(_unit("sun", 6.0, 0.1, 10.0, profile=rng.uniform(0, 1, hours)))
    units.append(_unit("sure", 1.0, 0.0))
    mask = np.zeros(hours, dtype=bool)
    mask[10:30] = True
    site = _site(
        units,
        rng.uniform(5, 18, hours),
        hours,
        20.0,
        common_cause=(SharedEvent("cc", 0.05, 12.0, (0, 1)),),
        planned_out=((2, mask),),
    )
    _agree(site)
    # The same in steps of three hours.
    _agree(replace(site, step_h=np.full(hours, 3.0)))


def test_each_copy_of_the_year_counts_with_its_share():
    mask = np.ones(24, dtype=bool)
    units = [_unit("a", 10.0, 0.1, 5.0), _unit("b", 10.0, 0.1, 5.0)]
    site = _site(
        units, hours=24, weight=365.0, planned_states=((0.1, ((0, mask),)), (0.9, ()))
    )
    [(hours, _)] = J.figures(site)
    assert hours == pytest.approx(8760 * (0.1 * 0.1 + 0.9 * 0.01))
    _agree(site)


def test_each_period_has_its_own():
    grown = np.array([10.0] * 24 + [20.0] * 24)
    site = _site(
        [_unit("a", 20.0, 0.1), _unit("b", 20.0, 0.1, capacity_series=grown)],
        load=[12.0] * 48,
        hours=48,
        periods=((2030, 0, 24), (2040, 24, 48)),
    )
    first, second = J.figures(site)
    assert first[0] == pytest.approx(24 * 0.1)  # "b" alone is too small
    assert second[0] == pytest.approx(24 * 0.01)


@pytest.mark.parametrize("grid", [True, False])
def test_the_grid_side_counts_with_what_it_has_left(grid):
    hours = 48
    rng = np.random.default_rng(3)
    hub = _site(
        [_unit("own", 6.0, 0.1, 10.0), _unit("link:poc", 9.0, 0.05, 8.0)],
        rng.uniform(4, 12, hours),
        hours,
    )
    side = _site(
        [_unit("p", 10.0, 0.1, 9.0), _unit("r", 8.0, 0.1, 9.0)],
        rng.uniform(4, 9, hours),
        hours,
        storage=(BAT,),
    )
    area = mc_zonal.GridArea(
        grid=side if grid else None,
        import_idx=(1,),
        firm_import_mw=np.full(hours, 1.0),
        delivery_ratio=np.full(hours, 0.95),
        common_mode=(mc_zonal.CommonMode("poc", 0.04, 6.0, 0),),
    )
    [want] = J.figures(hub, (area,))
    z = mc_zonal.ZonalInputs(hub=hub, areas=(area,))
    plain = mc_zonal.simulate_zonal_blocks(
        z, draws=6000, seed=1, grid_storage_enabled=False
    )["ALL"]
    for x, w in zip(plain, want):
        mean, error = _mean(x)
        assert abs(mean - w) < 4.0 * error
    # The grid's battery only takes some of it away.
    helped = mc_zonal.simulate_zonal_blocks(z, draws=6000, seed=1)["ALL"]
    assert (helped[0] <= plain[0] + 1e-9).all()


@pytest.mark.parametrize("seed", range(4))
def test_a_must_stay_on_bus_is_never_underestimated(seed):
    hours = 48
    rng = np.random.default_rng(seed)
    own = rng.uniform(2, 6, hours)
    pocket = PocketSpec(
        name="crit",
        feeders=(("f1", 0.1, 8.0), ("f2", 0.1, 8.0)),
        load=own,
        units=("genset",),
        stores=("bat",) if seed % 2 else (),
        feeder_mw=(np.full(hours, 4.0), np.full(hours, 3.0)),
        back_mw=(np.zeros(hours), np.zeros(hours)),
    )
    site = _site(
        [
            _unit("a", 9.0, 0.1, 9.0),
            _unit("b", 9.0, 0.1, 9.0),
            _unit("genset", 3.0, 0.1),
        ],
        own + rng.uniform(2, 6, hours),
        hours,
        pockets=(pocket,),
        storage=(BAT,) if seed % 2 else (),
    )
    [(hours_short, mwh)] = J.figures(site)
    lole, eue = mc.simulate(site, draws=4000, seed=seed)
    for x, bound in ((lole, hours_short), (eue, mwh)):
        mean, error = _mean(x)
        assert mean < bound + 3.0 * error


@pytest.mark.parametrize("rule", ["free", "held", "control"])
@pytest.mark.parametrize("seed", range(8))
def test_storage_only_takes_hours_away(seed, rule):
    """In every single draw of the simulation, whatever the site; where a grid connection in service holds the
    batteries back too (BATTERY-RELIEF-2)."""
    rng = np.random.default_rng(100 + seed)
    hours = 96
    step = np.full(hours, 3.0) if seed % 2 else None
    site = _site(
        [_unit(x, rng.uniform(4, 9), 0.15, rng.uniform(4, 30)) for x in "abc"],
        rng.uniform(5, 16, hours),
        hours,
        step_h=step,
    )
    stores = tuple(
        StorageSpec(f"s{i}", rng.uniform(1, 8), rng.uniform(2, 50), 0.9, 0.9)
        for i in range(2)
    )
    if rule != "free":
        site = replace(site, import_idx=(0, 1))
    if rule == "control":
        control = mc.ReliefControl(("a", "b"), response_s=1.0, failure_on_demand=0.3)
        stores = (replace(stores[0], control=control), stores[1])
    bare = mc.simulate(site, draws=500, seed=seed)
    with_it = mc.simulate(replace(site, storage=stores), draws=500, seed=seed)
    for x, y in zip(with_it, bare):
        assert (x <= y + 1e-6).all()


# ── what cannot be followed exactly ─────────────────────────────────────────


def test_too_many_units_count_too_high_never_too_low(monkeypatch):
    rng = np.random.default_rng(0)
    units = [
        _unit(f"u{i}", rng.uniform(1, 5), 0.1, 9.0, profile=rng.uniform(0.3, 1, 24))
        for i in range(5)
    ]
    units += [_unit(f"v{i}", rng.uniform(1, 5), 0.1, 9.0) for i in range(5)]
    events = tuple(SharedEvent(f"e{i}", 0.02, 9.0, (i, i + 1)) for i in range(3))
    site = _site(units, 12.0, 24, common_cause=events)
    [exact] = J.figures(site)
    for name, value in (("MAX_CHAINS", 5), ("MAX_CHAINS", 1), ("MAX_LEVELS", 6)):
        with monkeypatch.context() as m:
            m.setattr(J, name, value)
            [rough] = J.figures(site)
        assert (rough > exact).all() and rough[0] <= 24.0
    monkeypatch.setattr(J, "MAX_CELLS", 10.0)
    [whole] = J.figures(site)
    assert whole.tolist() == [24.0, 288.0]


def test_a_must_stay_on_bus_by_hand():
    """The hub has plenty. The bus needs 5 MW: its feeder is out 10 % of the time and its genset gives 3 MW, 90 % of
    the time. So it is short whenever the feeder is out, by 5 - 0.9 * 3 = 2.3 MW on average."""
    pocket = PocketSpec("crit", (("f", 0.1, 8.0),), np.full(24, 5.0), ("genset",))
    units = [_unit("big", 100.0, 0.0), _unit("genset", 3.0, 0.1)]
    [(hours, mwh)] = J.figures(_site(units, 5.0, 24, pockets=(pocket,)))
    assert (hours, mwh) == pytest.approx((2.4, 24 * 0.1 * 2.3))


def test_the_units_of_a_must_stay_on_bus_do_not_carry_the_hub():
    """Two hub units of 5 MW for 10 MW of load, each out 10 % of the time: short with either out. The 5 MW at the bus
    never fail; they carry its own load, but nothing says that they reach the hub."""
    pocket = PocketSpec("crit", (("f", 0.0, 8.0),), np.full(24, 5.0), ("genset",))
    units = [_unit("a", 5.0, 0.1), _unit("b", 5.0, 0.1), _unit("genset", 5.0, 0.0)]
    [(hours, mwh)] = J.figures(_site(units, 10.0, 24, pockets=(pocket,)))
    assert (hours, mwh) == pytest.approx((24 * 0.19, 24 * 1.0))


def test_a_feeder_carries_no_more_than_its_size():
    """The bus needs 5 MW: 2 over its feeder and 3 from its genset, each out 10 % of the time. Short by 2 MW, by 3, or
    with both out by 5."""
    pocket = PocketSpec(
        "crit",
        (("f", 0.1, 8.0),),
        np.full(24, 5.0),
        ("genset",),
        feeder_mw=(np.full(24, 2.0),),
    )
    units = [_unit("big", 100.0, 0.0), _unit("genset", 3.0, 0.1)]
    [(hours, mwh)] = J.figures(_site(units, 5.0, 24, pockets=(pocket,)))
    short = 0.09 * 2.0 + 0.09 * 3.0 + 0.01 * 5.0
    assert (hours, mwh) == pytest.approx((24 * 0.19, 24 * short))


def _area(**kw):
    kw = {"grid": None, "import_idx": (0,), "common_mode": (), **kw}
    nothing, whole = np.zeros(24), np.ones(24)
    return mc_zonal.GridArea(firm_import_mw=nothing, delivery_ratio=whole, **kw)


def test_a_shared_event_takes_a_grid_link_along():
    event = SharedEvent("storm", 0.05, 9.0, (0,))
    site = _site([_unit("poc", 10.0, 0.1)], 10.0, 24, common_cause=(event,))
    [(hours, _)] = J.figures(site, (_area(),))
    assert hours == pytest.approx(24 * (1.0 - 0.9 * 0.95))


def test_a_grid_side_with_too_many_links_counts_as_cut_off(monkeypatch):
    units = [_unit("p1", 10.0, 0.1), _unit("p2", 10.0, 0.1), _unit("own", 4.0, 0.0)]
    area = _area(import_idx=(0, 1))
    site, rough = _site(units, 10.0, 24), set()
    monkeypatch.setattr(J, "MAX_CHAINS", 2)
    [(hours, mwh)] = J.figures(site, (area,), roughly=rough)
    assert ((hours, mwh), rough) == (pytest.approx((0.24, 0.24 * 6)), set())
    monkeypatch.setattr(J, "MAX_CHAINS", 1)
    [(hours, mwh)] = J.figures(site, (area,), roughly=rough)
    assert ((hours, mwh), rough) == ((24.0, 144.0), {"p1", "p2"})


def test_events_beyond_the_limit_count_as_always_there(monkeypatch):
    """Three units of 10 MW for 10 MW, each with an event of 2 %, and the last event always there."""
    units = [_unit(x, 10.0, 0.1) for x in "abc"]
    events = tuple(SharedEvent(f"e{i}", 0.02, 9.0, (i,)) for i in range(3))
    site, rough = _site(units, 10.0, 24, common_cause=events), set()
    monkeypatch.setattr(J, "MAX_CHAINS", 3)
    out = 1.0 - 0.9 * 0.98
    assert J.figures(site, roughly=rough)[0][0] == pytest.approx(24 * out**3)
    assert rough == set()
    monkeypatch.setattr(J, "MAX_CHAINS", 2)
    assert J.figures(site, roughly=rough)[0][0] == pytest.approx(24 * out**2)
    assert rough == {"e2"}


@pytest.mark.parametrize("varying", [False, True])
def test_a_unit_that_only_a_shared_event_takes_down_is_not_always_there(varying):
    """Unit "b" never fails by itself, but the event takes it down with "a". So the event and "c" together leave the site
    short, 0.05 x 0.02 of the time, and "a", "b", "c" never do so without the event."""
    extra = {"profile": np.linspace(1.0, 1.2, 24)} if varying else {}
    units = [
        _unit("a", 10.0, 0.1),
        _unit("b", 10.0, 0.0, **extra),
        _unit("c", 10.0, 0.02),
    ]
    event = SharedEvent("storm", 0.05, 9.0, (0, 1))
    [(hours, mwh)] = J.figures(_site(units, 10.0, 24, common_cause=(event,)))
    assert (hours, mwh) == pytest.approx((24 * 0.001, 240 * 0.001))


def test_a_grid_link_that_only_a_shared_event_takes_down():
    event = SharedEvent("storm", 0.05, 9.0, (0,))
    site = _site([_unit("poc", 10.0, 0.0)], 10.0, 24, common_cause=(event,))
    assert J.figures(site, (_area(),))[0][0] == pytest.approx(24 * 0.05)


def test_what_the_grid_can_spare_arrives_less_its_losses():
    """The grid has 13 MW beyond its load with both units and 11 without the small one, of which 0.8 arrive: 10.4 and
    8.8 MW for the 10 MW of the hub."""
    grid = _site([_unit("g1", 12.0, 0.0), _unit("g2", 2.0, 0.1)], 1.0, 24)
    area = replace(_area(grid=grid), delivery_ratio=np.full(24, 0.8))
    site = _site([_unit("poc", 20.0, 0.0)], 10.0, 24)
    assert J.figures(site, (area,))[0] == pytest.approx((2.4, 2.4 * 1.2))


def test_after_everything_was_out_the_chance_falls_to_the_usual_one():
    chain = J._Chain(0.1, 0.5)
    assert [chain.out(x) for x in (0, 1, 2)] == pytest.approx([1.0, 0.55, 0.325])
    assert (chain.out(None), chain.out(200)) == (0.1, pytest.approx(0.1))


def test_the_work_is_all_combinations_times_the_hours():
    """Two events; a grid side of units of 5 and 7 MW, so four levels; a bus with two feeders, so four more."""
    side = _site([_unit("g1", 5.0), _unit("g2", 7.0)], 1.0, 24)
    feeders = (("f1", 0.1, 8.0), ("f2", 0.1, 8.0))
    pocket = PocketSpec("crit", feeders, np.full(24, 5.0))
    events = tuple(SharedEvent(f"e{i}", 0.02, 9.0, (1,)) for i in range(2))
    units = [_unit("poc", 10.0), _unit("own", 9.0)]
    site = _site(units, 10.0, 24, common_cause=events, pockets=(pocket,))
    period = J._Period(site, (_area(grid=side),), slice(0, 24), ())
    # The sums of unit sizes: 2 + 4 for the grid side, and 2 for ``own`` in each of the 4 cases of the events.
    assert period.cells() == 2**3 * 24 * (4 + 4) + (6 + 4 * 2) / 8


def _large(events, units=60):
    """Units of as many sizes, and shared events that take three of them each."""
    sizes = np.random.default_rng(0).uniform(1.0, 20.0, units).round(2)
    shared = tuple(
        SharedEvent(f"e{k}", 0.001, 50.0, tuple(range(3 * k, 3 * k + 3)))
        for k in range(events)
    )
    fleet = [_unit(f"u{i}", mw, 0.03, 50.0) for i, mw in enumerate(sizes)]
    return _site(fleet, 0.75 * sizes.sum(), 168, 52.0, common_cause=shared)


@pytest.mark.parametrize("events, most", [(0, 25), (5, 33), (8, 1)])
def test_the_sums_of_unit_sizes_count_as_work(monkeypatch, events, most):
    """60 units have up to 20,000 different sums, and one round of them takes 0.05 s. Without events they are worked
    out once and for each of 23 distances from the hour in which all was out. With five it is 32 times as many, so
    that hour is not followed; with eight, 256 times, nothing is."""
    built = []
    real = J._Levels
    monkeypatch.setattr(J, "_Levels", lambda *a: built.append(1) or real(*a))
    site, roughly = _large(events), set()
    [end] = J.figures(site, counts=[0], years=2000, roughly=roughly)
    assert len(built) == most
    assert (J.EVERYTHING in roughly) == (events == 8)
    whole = J.unfavourable_end(0, 2000, 168 * 52.0, J.ERROR)
    if events == 8:
        assert end[0] == pytest.approx(whole)
    else:
        [exact] = J.figures(site)
        assert end[0] < min(exact[0], whole) if events == 0 else end[0] == pytest.approx(min(exact[0], whole))  # fmt: skip


@pytest.mark.parametrize("after", [0, 3, 40])
def test_a_stop_ends_the_step_and_counts_the_rest_at_its_worst(after):
    """8 cases of the events at each of 23 distances. Set after ``after`` of them, it is not read once more."""

    class Stop:
        read = 0

        def is_set(self):
            self.read += 1
            assert self.read <= after + 1
            return self.read > after

    site, roughly = _large(3, units=12), set()
    [end] = J.figures(site, counts=[0], years=2000, roughly=roughly, stop_event=Stop())
    # Nothing is known, so a short year is short all the time.
    assert J.EVERYTHING in roughly
    assert end[0] == pytest.approx(J.unfavourable_end(0, 2000, 168 * 52.0, J.ERROR))
    [plain] = J.figures(site, counts=[0], years=2000)
    assert end[0] >= plain[0]


def test_the_stop_of_a_study_reaches_the_step(monkeypatch):
    seen = []
    monkeypatch.setattr(J, "figures", lambda *a, stop_event, **k: seen.append(stop_event) or [np.zeros(2)])  # fmt: skip
    site, stop = _two(), threading.Event()
    res = mc.mc_adequacy(site, draws=50, max_draws=50, seed=0)
    rare_outages.with_joint_line(res, site, stop_event=stop)
    rare_outages.with_rare_outages(
        res, site, None, passes=lambda r: True, stop_event=stop
    )
    assert seen == [stop, stop]


# ── what so few years allow ─────────────────────────────────────────────────


def test_a_battery_that_carries_every_outage_can_still_be_shown():
    # 200 MWh carry the load over 20 h; with repairs of 2 h that is enough.
    site = _site(
        [_unit(x, 10.0, 0.05, 2.0) for x in "ab"],
        storage=(replace(BAT, e_nom_mwh=200.0),),
    )
    [bare] = J.figures(site)
    assert bare[0] == pytest.approx(21.9)
    ends = [J.figures(site, counts=[0], years=n)[0][0] for n in (200, 2000)]
    assert ends[1] == pytest.approx(ends[0] / 10, rel=0.02) and ends[1] < 0.05


def test_units_that_change_every_hour_do_not_beat_the_worst_start():
    """With q = 0.5 and repairs of an hour a unit that is out is up in the next hour, and out again in the one after.
    So eight of them are out together in every second hour or never, and the load is there in those hours only."""
    load = np.where(np.arange(2000) % 2, 0.0, 10.0)
    site = _site([_unit(f"u{i}", 10.0, 0.5, 1.0) for i in range(8)], load, 2000)
    [(exact, _)] = J.figures(site)
    assert exact == pytest.approx(1000 / 2**8)
    [(hours, _)] = J.figures(site, counts=[0], years=200, error=0.0125)
    assert hours == pytest.approx(exact)


def test_where_no_worst_start_is_worked_out_it_is_every_hour(monkeypatch):
    """Several maintenance plans, or too much work: a short year then counts as short throughout."""
    site = _site([_unit(x, 10.0, 0.1, 5.0) for x in "ab"], hours=400)
    chance = J.highest_chance(0, 2000, J.ERROR)
    ask = {"counts": [0], "years": 2000}
    [exact] = J.figures(site)
    [(hours, _)] = J.figures(site, **ask)
    assert hours < min(chance * 400, exact[0]) - 1e-6
    out = np.zeros(400, dtype=bool)
    out[:200] = True
    plans = replace(site, planned_states=((0.5, ()), (0.5, ((0, out),))))
    [(hours, _)] = J.figures(plans, **ask)
    assert hours == pytest.approx(min(J.figures(plans)[0][0], chance * 400))
    work = J._Period(site, (), slice(0, 400), ()).cells() * len(J._lags(400))
    monkeypatch.setattr(J, "MAX_CELLS", work - 1.0)
    [(hours, _)] = J.figures(site, **ask)
    assert hours == pytest.approx(min(exact[0], chance * 400))


def test_the_line_goes_by_the_error_it_is_asked_for():
    """A study that draws on shares the error among its looks (E4-32)."""
    units = [_unit(x, 10.0, 0.05, 2.0) for x in "ab"]
    site = _site(units, storage=(replace(BAT, e_nom_mwh=200.0),))
    res = mc.mc_adequacy(site, draws=200, max_draws=200, seed=1)
    usual = J.error_of(res["short_draws"]["looks"], bool(res["converged"]))
    least = [
        rare_outages.joint_line(res, site, error=x)[1]["at_least_h"]
        for x in (None, usual, usual / 10)
    ]
    assert least[0] == least[1] < least[2]


def test_several_periods_share_the_error():
    units = [_unit(x, 10.0, 0.05, 2.0) for x in "ab"]
    five = _site(
        units, hours=1000, periods=tuple((k, 200 * k, 200 * k + 200) for k in range(5))
    )
    asked = {"years": 200, "error": 0.025}
    [alone] = J.figures(
        _site(units, hours=200), counts=[0], **(asked | {"error": 0.005})
    )
    assert (alone < J.figures(_site(units, hours=200))[0]).all()  # the draws decide it
    for period in J.figures(five, counts=[0] * 5, **asked):
        assert period == pytest.approx(alone)


def test_the_worst_start_of_a_chain_that_mostly_turns_round():
    # Up fails with 0.42 and out is repaired with 0.98 in a step.
    q, left = 0.3, -0.4
    step = np.array([[1 - q * (1 - left), q * (1 - left)],
                     [(1 - q) * (1 - left), 1 - (1 - q) * (1 - left)]])  # fmt: skip
    for lag in range(5):
        worst = np.linalg.matrix_power(step, lag)[:, 1].max()
        assert J._Chain(q, left).out(lag) == pytest.approx(worst)


def test_the_worst_start_is_not_exceeded_by_the_simulation():
    """Everything out in some hour: the hours short from there on."""
    units = [_unit("a", 10.0, 0.02, 20.0), _unit("b", 10.0, 0.05, 40.0)]
    hours = 400
    load = np.where(np.arange(hours) % 24 < 8, 0.0, 10.0)
    site = _site(units, load, hours)
    period = J._Period(site, (), slice(0, hours), ())
    worst = J._worst(period, np.ones(hours))[0]
    # Both chains from "out", hour by hour.
    rng = np.random.default_rng(0)
    best = 0.0
    for start in (8, 100):
        up = np.zeros((2, 20000), dtype=bool)
        total = np.zeros(20000)
        for h in range(start, hours):
            total += ~up.any(axis=0) & (load[h] > 0)
            for k, u in enumerate(units):
                t = mc.transition_probs(u.q, u.mttr_hours, name=u.name)
                x = rng.random(20000)
                up[k] = np.where(up[k], x >= t.p_fail, x < t.p_repair)
        best = max(best, total.mean() - 3 * total.std() / 20000**0.5)
    assert best < worst < 1.35 * best


def test_the_end_holds_for_rare_long_and_short_losses():
    """How often the end is too low, worked out over every count: at most 2.5 %."""
    from scipy.stats import binom

    ends = [J.unfavourable_end(k, 300, 50.0, 0.025) for k in range(301)]
    worst = 0.0
    for chance in np.linspace(0.0005, 0.2, 400):
        low = sum(
            binom.pmf(k, 300, chance) for k in range(301) if ends[k] < chance * 50
        )
        worst = max(worst, low)
    assert 0.02 < worst <= 0.025


@pytest.mark.parametrize("hits, chance_1e5", [(0, 2.3404), (5, 5.9215)])
def test_few_hits_at_the_last_look_by_hand(hits, chance_1e5):
    """256,000 draws, the last of ten looks, each with a tenth of 2.5 %: the chance that would show so few hits only
    once in 400 runs (0 hits: 1 - 0.0025^(1/256,000)), times the hours short from the first one on."""
    n, error = 256_000, 0.025 / 10
    chance = J.highest_chance(hits, n, error)
    assert chance == pytest.approx(chance_1e5 * 1e-5, rel=1e-4)
    shown = sum(
        math.comb(n, k) * chance**k * (1.0 - chance) ** (n - k) for k in range(hits + 1)
    )
    assert shown == pytest.approx(error, rel=1e-6)
    # Two units of 1 % and 200 h: out together 97 h (0.99^2 x 99), 4 h by chance later, 0.9 h in the rest of the year.
    # The code looks at a few moments only and rounds up in between.
    [(hours, _mwh)] = J.figures(_two(), counts=[hits], years=n, error=error)
    assert 102.0 <= hours / chance <= 115.0


def test_a_run_that_may_stop_early_pays_for_every_look():
    early = [J.error_of(k, True) for k in range(1, 200)]
    assert sum(early) + J.error_of(3, False) <= J.ERROR
    assert early[0] > early[1] > early[2]


def test_the_end_does_not_jump_where_the_line_fades_out():
    site = _two()
    ends, least = [], []
    for count in range(8, 32):
        ci = {"lole_ci": [0.0, 0.5], "eue_ci": [0.0, 5.0]}
        res = {
            **ci,
            "by_period": {"ALL": ci},
            "n_samples": 500,
            "converged": False,
            "short_draws": {"per_period": [count], "looks": 1},
        }
        out = rare_outages.with_joint_line(res, site)
        assert out["lole_ci"][0] == 0.0
        ends.append(out["lole_ci"][1])
        least.append(sum(x["at_least_h"] for x in out.get("rare_outages", ())))
    assert ends[:3] == [pytest.approx(0.876)] * 3 and ends[-2:] == [0.5, 0.5]
    assert max(-np.diff(ends)) == pytest.approx(0.0188)
    assert max(-np.diff(least)) == pytest.approx(0.0438)


def _five_years():
    return _two(
        load=np.full(5 * 8760, 10.0),
        hours=5 * 8760,
        periods=tuple((k, k * 8760, (k + 1) * 8760) for k in range(5)),
        nyears=5.0,
    )


def test_several_periods_together_are_not_below_the_sum_of_theirs():
    """Five years of the hand case: 5 x 0.876 = 4.38 h. The range of a sum is narrower than the sum of the ranges, so
    it is not enough that every period's own end is right."""
    site, low = _five_years(), 0
    figures = J.figures(site)
    for seed in range(150, 200):
        res, out, verdict = _judged(site, seed, goal=4.3)
        assert out["lole_ci"][1] >= 4.38 - 1e-9
        assert out["eue_ci"][1] >= 43.8 - 1e-9
        assert verdict["verdict"] != "pass"
        if out is not res:
            low += 1
            line, more = out["rare_outages"][-1], out["lole_ci"][1] - res["lole_ci"][1]
            assert line["upper_h"] == pytest.approx(more)
            assert line["upper_h_per_year"] == pytest.approx(more / 5.0)
    assert low > 10
    assert sum(x[0] for x in figures) == pytest.approx(4.38)


def test_each_stage_of_a_plan_has_its_own_line():
    """Two years of the hand case (E4-11). The first has a line of its own already."""
    year = 8760
    site = _two(
        load=np.full(2 * year, 10.0),
        hours=2 * year,
        periods=(("2030", 0, year), ("2035", year, 2 * year)),
        nyears=2.0,
    )
    runs = (mc.mc_adequacy(site, draws=200, max_draws=200, seed=k) for k in range(50))
    res = next(r for r in runs if r["lole_ci"][1] == 0.0)  # it saw nothing
    poc = rare_outages.RareOutage(
        "link:poc", "rare", (1e-3, 0.0), (0.3, 0.0), (3.0, 0.0), 10_000
    )
    out = rare_outages.with_joint_line(
        rare_outages.raise_upper_end(res, [poc], site), site
    )
    lines = {lab: row["rare_outages"] for lab, row in out["by_period"].items()}
    several = rare_outages.SEVERAL
    assert [x["name"] for x in lines["2030"]] == ["poc", several]
    assert [x["name"] for x in lines["2035"]] == [several]
    for lab, rest in (("2030", 0.876 - 0.3), ("2035", 0.876)):
        row, line = out["by_period"][lab], lines[lab][-1]
        assert row["lole_ci"][1] == pytest.approx(0.876)
        assert row["drawn_lole_ci"] == [0.0, 0.0]
        assert line["upper_h"] == pytest.approx(rest)
        assert line["at_least_h"] == pytest.approx(0.876)
        assert line["draws_needed"] == 6000 and line["expected_draws"] == 0.0
    # A goal of 0.5 h a year: no stage passes, and the runs that settle it are named.
    verdict = plan_verdict(out, 2 * 0.5, 20_000)
    assert [s["verdict"] for s in verdict["stages"]] == ["not_confident"] * 2
    assert plan_verdict(res, 2 * 0.5, 20_000)["verdict"] == "pass"
    assert plan_verdict(out, 2 * 0.9, 20_000)["verdict"] == "pass"


def test_a_period_with_enough_short_years_counts_with_its_own_end():
    site = _five_years()
    whole = {"lole_ci": [3.0, 5.0], "eue_ci": [30.0, 50.0]}
    ends = {k: {"lole_ci": [0.5, 1.5], "eue_ci": [5.0, 15.0]} for k in range(5)}
    res = {**whole, "by_period": ends, "n_samples": 200, "converged": False}
    few = {**res, "short_draws": {"per_period": [40, 40, 40, 40, 0], "looks": 1}}
    out = rare_outages.with_joint_line(few, site)
    assert out["lole_ci"] == [3.0, pytest.approx(4 * 1.5 + 0.876)]
    # Halfway from 10 to 30 short years the total rises halfway, although no
    # period's own end is below its figure.
    ends = {k: {"lole_ci": [0.5, 0.876], "eue_ci": [5.0, 8.76]} for k in range(5)}
    half = {"lole_ci": [1.0, 2.0], "eue_ci": [10.0, 60.0], "by_period": ends}
    half = {**few, **half, "short_draws": {"per_period": [20] * 5, "looks": 1}}
    out = rare_outages.with_joint_line(half, site)
    assert out["lole_ci"][1] == pytest.approx(2.0 + 0.5 * (4.38 - 2.0))
    assert out["eue_ci"][1] == 60.0
    # The last period has enough by itself, so the line is about the others.
    some = {**half, "short_draws": {"per_period": [20] * 4 + [40], "looks": 1}}
    line, _ = rare_outages.joint_line(some, site)
    assert line.chance == (0.1, 0.1, 0.1, 0.1, 0.0)
    none = {**res, "short_draws": {"per_period": [40] * 5, "looks": 1}}
    assert rare_outages.with_joint_line(none, site) is none


def test_only_the_upper_end_moves_and_what_is_rough_is_named(monkeypatch):
    monkeypatch.setattr(J, "MAX_CHAINS", 1)
    rng = np.random.default_rng(0)
    units = [
        _unit(x, 10.0, profile=rng.uniform(0.3, 1.0, 8760)) for x in ("sun", "wind")
    ]
    site = _site(units, load=2.0)
    for seed in range(10):
        res, out, verdict = _judged(site, seed, draws=60)
        assert out["lole_ci"][0] == res["lole_ci"][0]
        assert out["lole_hours"] == res["lole_hours"]
        assert out["eue_ci"][0] == res["eue_ci"][0]
        assert verdict["verdict"] != "fail"
        if out.get("rare_outages"):
            [line] = out["rare_outages"]
            assert len(line["roughly"]) == 1 and line["roughly"][0] in ("sun", "wind")
    monkeypatch.setattr(J, "MAX_CELLS", 10.0)
    [line] = _judged(site, 0, draws=60)[1]["rare_outages"]
    assert line["roughly"] == [J.EVERYTHING]


def test_a_line_that_is_there_already_is_not_counted_twice():
    """The connection's own line takes the end to its figure; the units together add
    only the rest up to theirs."""
    site = _site([_unit("poc", 10.0, 1e-4), _unit("gen", 5.0)], hours=8760)
    res = mc.mc_adequacy(site, draws=200, max_draws=200, seed=0)
    out = against_goal(res, site, None, seed=0)
    [(exact, _)] = J.figures(site)
    assert out["lole_ci"][1] == pytest.approx(max(res["lole_ci"][1], exact), rel=0.02)


def test_the_words():
    line = {
        "name": rare_outages.SEVERAL,
        "expected_draws": 0.0,
        "draws_needed": 6000,
        "upper_h_per_year": 0.876,
        "roughly": ["sun"],
    }
    text = rare_outages.rare_text([line], 200, 20_000)
    assert text == (
        "Several units rarely fail together: none of the 200 draws has a shortfall. "
        "What outages of “sun” do can't be worked out exactly, so they count at their worst, "
        "which can be too much. "
        "The upper end of the range therefore counts what it may add: up to 0.876 h/yr, "
        "or more if the fuel runs out during an outage. "
        "Run the study again to the end: at least 6,000 draws can settle it."
    )
    other = {**line, "name": "poc", "expected_draws": 0.2}
    text = rare_outages.rare_text([other, {**line, "expected_draws": 3.0}], 200, 2000)
    assert (
        "outage of “poc” is so rare" in text and "only 3 of the 200 draws have" in text
    )
    assert "Check the outage data of the units" in text
    assert "fuel" not in rare_outages.rare_text([other], 200, 2000)
    whole = {**line, "roughly": [J.EVERYTHING]}
    assert (
        "There are too many combinations of outages to work out exactly, so every "
        "hour counts at its worst, which can be too much. The upper end of the range"
    ) in rare_outages.rare_text([whole], 200, 2000)
    # E4-40: where failed starts are why, the text says so, and what to check.
    text = rare_outages.rare_text([{**line, "roughly": [J.STARTS]}], 200, 2000)
    assert (
        "Your generators can also fail to start. Together with other outages that "
        "can't be worked out exactly, so every hour counts at its worst"
    ) in text
    assert (
        "Check the outage data of the units and how often your generators fail to "
        "start, or plan enough supply" in text
    )
    assert "too many combinations" not in text


def test_several_units_are_no_name():
    several = rare_outages.SEVERAL
    for names, want in (
        (["poc"], "of “poc”"),
        ([several], "of several units at once"),
        (["poc", several], "of “poc” and of several units at once"),
        ([several, "a", "b"], "of “a” and “b” and of several units at once"),
    ):
        assert rare_outages.outages_of(names) == want


def test_all_years_short_leaves_no_doubt():
    assert J.highest_chance(5, 5, 0.025) == 1.0
    assert J.highest_chance(0, 200, 0.025) == pytest.approx(1 - 0.025 ** (1 / 200))


def test_a_result_without_counts_or_with_enough_short_years_has_no_line():
    site = _two()
    res = mc.mc_adequacy(site, draws=50, max_draws=50, seed=1)
    assert rare_outages.joint_line({**res, "short_draws": None}, site) is None
    assert (
        rare_outages.joint_line(
            {**res, "short_draws": {"per_period": [30], "looks": 1}}, site
        )
        is None
    )
    assert rare_outages.joint_line({**res, "lole_ci": None}, site) is None
    assert rare_outages.joint_line({**res, "n_samples": 0}, site) is None


def test_one_period_with_few_short_draws_is_enough_to_count_them():
    # Short with either unit out in the first period, with both in the second.
    site = _site(
        [_unit(x, 10.0, 0.1, 5.0) for x in "ab"],
        np.repeat([15.0, 5.0], 48),
        96,
        periods=(("many", 0, 48), ("few", 48, 96)),
    )
    res = mc.mc_adequacy(site, draws=100, max_draws=100, seed=0)
    many, few = res["short_draws"]["per_period"]
    assert many > rare_outages.FADED > few


@pytest.mark.parametrize("short, left_out", [([0], True), ([30], False)])
def test_a_point_of_the_front_says_that_the_line_is_missing(
    monkeypatch, short, left_out
):
    from types import SimpleNamespace

    from services.adequacy import eh_stages, front
    from tests.test_adequacy_front import _cfg

    frozen = SimpleNamespace(mc_inputs=_two(), zonal_inputs=None, mc_error=None)
    monkeypatch.setattr(eh_stages, "freeze_fixed_plan", lambda *a, **k: frozen)
    drawn = {"per_period": short, "looks": 1}
    runs = (mc.mc_adequacy(_two(), draws=200, max_draws=200, seed=k) for k in range(50))
    res = next(r for r in runs if r["lole_ci"][1] == 0.0)  # it saw nothing
    res = {**res, "short_draws": drawn}
    monkeypatch.setattr(mc, "mc_adequacy", lambda *a, **k: res)
    rec, err = front._mc_point(pypsa.Network(), _cfg(), None, None, 7, 3)
    assert err is None and rec.get("rare_outages_left_out", False) is left_out


def test_a_small_estimate_does_not_pass_below_the_figure():
    # Both arms of the verdict: a short range and one more draw say 0.3 h.
    line = {"name": "x", "upper_h": 0.0, "draws_needed": 9, "at_least_h": 0.9}
    got = lole_verdict(0.1, [0.0, 0.95], 0.5, 0.2, 200, 1000, [line])
    assert got["verdict"] == "not_confident"
    assert lole_verdict(0.1, [0.0, 0.95], 0.5, 0.2, 200, 1000, [])["verdict"] == "pass"
    assert math.isclose(got["event_h"], 0.2)


def test_what_the_draws_say_nothing_about_is_worked_out_once(monkeypatch):
    """Each look and each stage asks again; the figures without the draws are the same ones."""
    made = []
    period = J._Period
    monkeypatch.setattr(J, "_Period", lambda *a: made.append(1) or period(*a))
    site = _site([_unit("a", 10.0), _unit("b", 10.0)], hours=168, weight=52.0)
    names: set = set()
    first = J.figures(site, counts=[0], years=500, roughly=names)
    again = J.figures(site, counts=[0], years=500, roughly=(same := set()))
    assert np.array_equal(first, again) and names == same
    assert made == [1]
    # More years of the same count allow less, from the same work.
    more = J.figures(site, counts=[0], years=500_000)
    assert more[0][0] < first[0][0] and made == [1]
    # Without counts there is no worst start to work out; another site is its own.
    J.figures(site)
    J.figures(replace(site), counts=[0], years=500)
    assert made == [1] * 3
