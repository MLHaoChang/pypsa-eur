# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-43: a fuel tank runs empty in the outage simulation, in both engines."""

from __future__ import annotations

import dataclasses
import threading

import numpy as np
import pytest

from services.adequacy import joint_outages as J  # noqa: N812
from services.adequacy import mc, mc_zonal, run_up
from services.adequacy.copt import CoptUnit
from services.adequacy.fuel_tank import Tank, TankRun

GRID, GENSET = "grid", "genset"


def _unit(name, mw, q=0.0, mttr=50.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _tank(mwh=600.0, units=((GENSET, 0.4),), delivery=72.0, **kw):
    return Tank("tank", mwh, tuple(units), delivery, **kw)


def _up(H, out):  # noqa: N803
    up = np.ones(H)
    for a, b in out:
        up[a:b] = 0.0
    return up


def _site(H=400, out=None, load=10.0, units=None, tank=None, weights=1.0, **kw):
    """10 MW of load, a grid that is out in the hours ``out``, one 10 MW genset."""
    units = units or (_unit(GRID, 10.0), _unit(GENSET, 10.0))
    if out is not None:
        units = (dataclasses.replace(units[0], profile=_up(H, out)), *units[1:])
    return mc.MCInputs(
        units=tuple(units),
        residual=np.broadcast_to(np.asarray(load, dtype=float), H).copy(),
        weights=np.full(H, float(weights)),
        periods=(("ALL", 0, H),),
        tank=tank,
        **kw,
    )


def _zonal(inputs, **kw):
    """The same site in the zonal engine, without a grid side."""
    z = mc_zonal.ZonalInputs(hub=inputs, areas=())
    blocks = mc_zonal.simulate_zonal_blocks(z, seed=3, **kw)
    return tuple(sum(b[k] for b in blocks.values()) for k in (0, 1))


def _both(inputs, draws=1):
    one = mc.simulate(inputs, draws=draws, seed=3)
    two = _zonal(inputs, draws=draws)
    for a, b in zip(one, two):
        np.testing.assert_allclose(a, b, atol=1e-9)
    return one


BATTERY = mc.StorageSpec("battery", 10.0, 50.0, 1.0, 1.0)


# ── by hand ─────────────────────────────────────────────────────────────────


def test_100_hours_without_grid_and_fuel_for_24():
    # Full 24 h, empty until 72, full again to 96, empty to 100: 48 + 4.
    lole, eue = _both(_site(out=[(100, 200)], tank=_tank()))
    assert lole[0] == pytest.approx(52)
    assert eue[0] == pytest.approx(520)


def test_a_second_outage_before_the_delivery_finds_what_is_left():
    # 20 h of 24 burnt; the outage 10 h later has fuel for 4 of its 12 h.
    lole, _ = _both(_site(out=[(100, 120), (130, 142)], tank=_tank()))
    assert lole[0] == pytest.approx(8)
    # Another 72 h after the first fuel burnt it is full again.
    lole, _ = _both(_site(out=[(100, 120), (172, 196)], tank=_tank()))
    assert lole[0] == 0.0


def test_one_outage_has_the_share_of_time_without_fuel_that_the_formula_gives():
    # Outages of 50 h on average; x**24 - x**72 over 1 - x**72 of each.
    q = 0.001
    x = 1.0 - 1.0 / 50.0
    units = (_unit(GRID, 10.0, q=q), _unit(GENSET, 10.0))
    lole, _ = mc.simulate(_site(H=8760, units=units, tank=_tank()), draws=4000, seed=1)
    grid = _site(H=8760, units=(units[0],))
    alone, _ = mc.simulate(grid, draws=4000, seed=1)
    want = (x**24 - x**72) / (1.0 - x**72)
    assert lole.mean() / alone.mean() == pytest.approx(want, abs=0.02)


@pytest.mark.parametrize("delivery", [5.0, 24.0])
def test_never_short_when_the_delivery_comes_before_the_tank_is_empty(delivery):
    lole, _ = _both(_site(out=[(50, 350)], tank=_tank(delivery=delivery)))
    assert lole[0] == 0.0


@pytest.mark.parametrize("storage", [(), (BATTERY,)])
def test_a_very_large_tank_changes_no_bit(storage):
    units = (_unit(GRID, 10.0, q=0.02), _unit(GENSET, 9.0, q=0.05))
    inputs = _site(H=2000, units=units, storage=storage)
    large = dataclasses.replace(inputs, tank=_tank(1e12))
    for a, b in zip(
        mc.simulate(inputs, draws=100, seed=5), mc.simulate(large, draws=100, seed=5)
    ):
        assert np.array_equal(a, b)


def test_two_gensets_on_one_tank_and_one_of_them_out():
    units = (_unit(GRID, 10.0), _unit("a", 5.0), _unit("b", 5.0))
    tank = _tank(units=(("a", 0.4), ("b", 0.4)))
    inputs = _site(out=[(100, 200)], units=units, tank=tank)
    assert _both(inputs)[0][0] == pytest.approx(52)
    # One out: 5 MW short in all 100 h, and the tank lasts twice as long: short
    # of all 10 MW from hour 48 to 72, then full for 48 h again.
    one = (*inputs.units[:2], dataclasses.replace(units[2], profile=np.zeros(400)))
    inputs = dataclasses.replace(inputs, units=one)
    lole, eue = _both(inputs)
    assert lole[0] == pytest.approx(100)
    assert eue[0] == pytest.approx(5 * 100 + 5 * 24)


def test_each_genset_burns_at_its_own_efficiency():
    units = (_unit(GRID, 10.0), _unit("a", 5.0), _unit("b", 5.0))
    tank = _tank(225.0, units=(("a", 0.5), ("b", 0.4)))  # 10 + 12.5 MW: 10 h
    lole, _ = _both(_site(out=[(100, 130)], units=units, tank=tank))
    assert lole[0] == pytest.approx(20)


# ── with a battery ──────────────────────────────────────────────────────────


def test_the_battery_lasts_after_the_tank():
    # 24 h of fuel, then 5 h of battery, then nothing until hour 72.
    lole, _ = _both(_site(out=[(100, 172)], tank=_tank(), storage=(BATTERY,)))
    assert lole[0] == pytest.approx(72 - 24 - 5)


def test_other_units_charge_the_battery_before_fuel_is_burnt():
    # After the outage the grid has 10 MW to spare: no fuel is burnt then, and
    # the second outage finds the tank as the first left it: 14 h, and 5 h of battery.
    units = (_unit(GRID, 20.0), _unit(GENSET, 10.0))
    battery = dataclasses.replace(BATTERY, p_nom_mw=5.0)
    out = [(100, 110), (120, 150)]
    lole, _ = _both(_site(out=out, units=units, tank=_tank(), storage=(battery,)))
    # From hour 134 on 5 of 10 MW come from the battery: short all the same.
    assert lole[0] == pytest.approx(16)


@pytest.mark.parametrize("charges", [True, False])
def test_whether_fuel_charges_the_battery(charges):
    # 15 MW genset, 10 MW load, 5 MW battery that starts empty and holds 50 MWh.
    units = (_unit(GRID, 10.0), _unit(GENSET, 15.0))
    battery = dataclasses.replace(BATTERY, p_nom_mw=10.0)
    tank = _tank(charges=charges)
    inputs = _site(out=[(100, 150)], units=units, tank=tank, storage=(battery,))
    lole, _ = mc.simulate(inputs, draws=1, seed=0, initial_soc_frac=0.0)
    two = _zonal(inputs, draws=1, initial_soc_frac=0.0)
    assert lole[0] == two[0][0]
    # Charging before the outage burns 125 MWh of 600 and orders: at hour 72 the
    # tank is full, and nothing is burnt again until 100. So both see 24 h of fuel.
    assert lole[0] == pytest.approx(50 - 24 - (5 if charges else 0))


# ── longer steps ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("step", [3.0, 4.0, 7.0])
def test_a_long_step_is_followed_to_the_moment_the_tank_is_empty(step):
    # The outage starts with a step; 100 h of it are the hand case above.
    H = 60  # noqa: N806
    first, last = 10, 10 + round(100 / step + 0.499)
    inputs = _site(
        H=H,
        out=[(first, last)],
        tank=_tank(),
        weights=step,
        step_h=np.full(H, step),
    )
    length = (last - first) * step
    lole, eue = _both(inputs)
    want = 48 + max(length - 96, 0)
    assert lole[0] == pytest.approx(want)
    assert eue[0] == pytest.approx(10 * want)


def test_steps_and_hours_agree_on_random_outages():
    rng = np.random.default_rng(4)
    for _ in range(20):
        H = 240  # noqa: N806
        starts = np.sort(rng.choice(np.arange(5, 75), 4, replace=False)) * 3
        out = [(a, a + 3 * int(rng.integers(1, 15))) for a in starts]
        load = np.repeat(rng.integers(6, 12, H // 3), 3).astype(float)
        kw = {
            "tank": _tank(float(rng.integers(100, 600)), delivery=48.0),
            # 20 MW: whether it lasts an hour half without fuel is no question of power.
            "storage": (dataclasses.replace(BATTERY, p_nom_mw=20.0, eff_store=0.9),),
        }
        fine = _site(H=H, out=[(a, min(b, H)) for a, b in out], load=load, **kw)
        long = _site(
            H=H // 3,
            out=[(a // 3, min(b, H) // 3) for a, b in out],
            load=load[::3],
            weights=3.0,
            step_h=np.full(H // 3, 3.0),
            **kw,
        )
        exact = dataclasses.replace(fine, step_h=np.ones(H))
        a, b, c = (_both(x)[1][0] for x in (exact, long, fine))
        assert a == pytest.approx(b, abs=1e-6)
        # An hour counts as one: the battery that is full halfway through it
        # took the grid's surplus of the whole hour, and less fuel.
        assert c == pytest.approx(a, rel=0.01, abs=1e-6)


# ── a bus that must stay on ─────────────────────────────────────────────────


def _pocket_site(cut, tank, H=300, stores=(), hub_mw=10.0):
    """4 MW of 10 at a bus of its own with a 4 MW genset; ``cut``: its feeder is
    out all the time."""
    feeder = ("feeder", 1.0 - 1e-9 if cut else 0.0, 1e10)
    pocket = mc.PocketSpec(
        "critical", (feeder,), np.full(H, 4.0), units=(GENSET,), stores=stores
    )
    return _site(
        H=H,
        units=(_unit(GRID, hub_mw), _unit(GENSET, 4.0)),
        tank=tank,
        pockets=(pocket,),
    )


def test_a_pocket_on_its_own_burns_its_fuel():
    # 4 MW at 0.4 burn 10 MW: 24 h from 240 MWh, full again every 72 h.
    lole, eue = _both(_pocket_site(True, _tank(240.0), H=144))
    assert lole[0] == pytest.approx(96)
    assert eue[0] == pytest.approx(4 * 96)


def test_a_pocket_with_its_feeder_burns_only_what_the_site_lacks():
    assert _both(_pocket_site(False, _tank(240.0)))[0][0] == 0.0
    # The grid gives 8 of 10 MW: 2 MW of fuel power for 48 h, then short to 72.
    lole, eue = _both(_pocket_site(False, _tank(240.0), H=144, hub_mw=8.0))
    assert lole[0] == pytest.approx(48)
    assert eue[0] == pytest.approx(2 * 48)


def test_the_hub_s_surplus_saves_the_pocket_s_fuel_as_far_as_its_feeder_carries():
    # The hub has all the site needs; the feeder brings 1 of the pocket's 4 MW, so
    # 3 MW burn 7.5: 240 MWh last 32 h of each 72.
    inputs = _pocket_site(False, _tank(240.0), H=72)
    [pocket] = inputs.pockets
    pocket = dataclasses.replace(
        pocket, feeder_mw=(np.full(72, 1.0),), back_mw=(np.full(72, 1.0),)
    )
    lole, eue = _both(dataclasses.replace(inputs, pockets=(pocket,)))
    assert lole[0] == pytest.approx(40)
    assert eue[0] == pytest.approx(3 * 40)


def test_gensets_that_do_not_charge_leave_a_pocket_on_its_own_alone():
    # 4 MW are cut off and lack everything. The hub's 6 MW have the grid for 24 h,
    # so its genset burns nothing, and then lasts 24 h without the grid.
    H = 48  # noqa: N806
    pocket = mc.PocketSpec("critical", (("feeder", 1.0 - 1e-9, 1e10),), np.full(H, 4.0))
    inputs = _site(
        H=H,
        out=[(24, 48)],
        units=(_unit(GRID, 6.0), _unit(GENSET, 10.0)),
        tank=_tank(360.0, charges=False),
        storage=(mc.StorageSpec("s", 10.0, 500.0, 0.5, 1.0),),
        pockets=(pocket,),
    )
    _, eue = mc.simulate(inputs, draws=1, seed=0, initial_soc_frac=0.0)
    assert eue[0] == pytest.approx(4 * 48)
    assert _zonal(inputs, draws=1, initial_soc_frac=0.0)[1][0] == eue[0]


def test_gensets_that_do_not_charge_send_the_hub_what_the_way_out_carries():
    # 6 of 10 MW at the hub, without a grid; 2 MW can leave the pocket. Its genset
    # gives 4 + 2 of its 7 MW, 15 MW of fuel: 24 h, and its battery gets nothing.
    H = 48  # noqa: N806
    pocket = mc.PocketSpec(
        "critical",
        (("feeder", 0.0, 50.0),),
        np.full(H, 4.0),
        units=(GENSET,),
        stores=("s",),
        feeder_mw=(np.full(H, 2.0),),
        back_mw=(np.full(H, 2.0),),
    )
    inputs = _site(
        H=H,
        units=(_unit(GRID, 0.0), _unit(GENSET, 7.0)),
        tank=_tank(360.0, charges=False),
        storage=(mc.StorageSpec("s", 10.0, 500.0, 0.5, 1.0),),
        pockets=(pocket,),
    )
    _, eue = mc.simulate(inputs, draws=1, seed=0, initial_soc_frac=0.0)
    assert eue[0] == pytest.approx(4 * 24 + 10 * 24)
    assert _zonal(inputs, draws=1, initial_soc_frac=0.0)[1][0] == eue[0]


@pytest.mark.parametrize(
    ("back", "arrives"), [(0.0, 1.0), (3.0, 1.0), (20.0, 0.5), (20.0, 1.0)]
)
def test_a_surplus_that_cannot_leave_its_pocket_feeds_nobody_at_the_hub(back, arrives):
    # The pocket has 7 MW too much; the hub's 10 MW have a genset and 24 h of fuel.
    H = 24  # noqa: N806
    pocket = mc.PocketSpec(
        "critical",
        (("feeder", 0.0, 50.0),),
        np.full(H, 5.0),
        units=(GRID,),
        feeder_mw=(np.zeros(H),),
        back_mw=(np.full(H, back),),
        back_eff=(np.full(H, arrives),),
    )
    inputs = _site(
        H=H,
        load=15.0,
        units=(_unit(GRID, 12.0), _unit(GENSET, 10.0)),
        tank=_tank(charges=False),
        pockets=(pocket,),
    )
    _, eue = _both(inputs)
    assert eue[0] == pytest.approx(0.0, abs=1e-9)
    # With half the fuel: 300 MWh give 120 MWh, and what arrives from the pocket.
    _, eue = _both(dataclasses.replace(inputs, tank=_tank(300.0, charges=False)))
    lacks = 24 * (10.0 - min(back, 7.0) * arrives)
    assert eue[0] == pytest.approx(max(0.0, lacks - 120.0))


@pytest.mark.parametrize("lossless", [True, False])
def test_without_a_battery_it_does_not_matter_whether_gensets_charge(lossless):
    # Gensets at the hub and in the pocket, feeders and ways back of every size. With
    # losses on the way back the two burn differently, so the tank is a large one.
    rng = np.random.default_rng(5)
    H = 200  # noqa: N806
    short = 0
    for _ in range(25):
        load = rng.uniform(2.0, 8.0)
        pocket = mc.PocketSpec(
            "critical",
            (("feeder", 0.05, 20.0),),
            np.full(H, load),
            units=("wind", "own"),
            feeder_mw=(np.full(H, rng.choice([0.0, 3.0, 30.0])),),
            back_mw=(np.full(H, rng.choice([0.0, 3.0, 30.0])),),
            back_eff=(np.full(H, 1.0 if lossless else rng.uniform(0.3, 0.9)),),
        )
        inputs = _site(
            H=H,
            load=load + rng.uniform(4.0, 12.0),
            units=(
                _unit(GRID, 8.0, q=0.3, mttr=30.0),
                _unit("wind", rng.uniform(2.0, 14.0), q=0.5, mttr=10.0),
                _unit(GENSET, rng.uniform(0.0, 9.0), q=0.05),
                _unit("own", rng.uniform(1.0, 9.0), q=0.05),
            ),
            tank=_tank(400.0 if lossless else 1e9, units=((GENSET, 0.4), ("own", 0.4))),
            pockets=(pocket,),
        )
        kept = dataclasses.replace(
            inputs, tank=dataclasses.replace(inputs.tank, charges=False)
        )
        for one, other in zip(_both(inputs, draws=20), _both(kept, draws=20)):
            np.testing.assert_allclose(one, other, atol=1e-6)
            short += one.sum()
    assert short > 0


def _way_out(name, units, back, arrives, store=()):
    H = 48  # noqa: N806
    return mc.PocketSpec(
        name,
        ((f"feeder {name}", 0.0, 50.0),),
        np.full(H, 4.0),
        units=units,
        stores=store,
        feeder_mw=(np.zeros(H),),
        back_mw=(np.full(H, back),),
        back_eff=(np.full(H, arrives),),
    )


@pytest.mark.parametrize(("arrives", "hub", "fuel"), [(1.0, 3.0, 660), (0.5, 2.0, 720)])
def test_two_pockets_give_the_hub_no_more_than_it_needs(arrives, hub, fuel):
    # Each has 4 MW, a genset of 7 and a way out for 2 MW. One gives 2, the other the
    # rest, and the hub's battery gets nothing: fuel for 24 h, then all are short.
    inputs = _site(
        H=48,
        load=hub + 8.0,
        units=(_unit("a", 7.0), _unit("b", 7.0)),
        tank=_tank(float(fuel), units=(("a", 0.4), ("b", 0.4)), charges=False),
        storage=(mc.StorageSpec("s", 10.0, 500.0, 0.5, 1.0),),
        pockets=(
            _way_out("p", ("a",), 2.0, arrives),
            _way_out("q", ("b",), 2.0, arrives),
        ),
    )
    _, eue = mc.simulate(inputs, draws=1, seed=0, initial_soc_frac=0.0)
    assert eue[0] == pytest.approx((hub + 8.0) * 24)


def test_what_other_units_send_out_leaves_less_room_for_the_genset():
    # The pocket's wind sends 1 of the 2 MW that can leave, so its genset adds 1, and
    # the pocket's battery gets nothing. The hub lacks 3 of 5 MW all the time.
    inputs = _site(
        H=48,
        load=9.0,
        units=(_unit("wind", 5.0), _unit(GENSET, 7.0)),
        tank=_tank(48 / 0.4, charges=False),
        storage=(mc.StorageSpec("s", 10.0, 500.0, 0.5, 1.0),),
        pockets=(_way_out("p", ("wind", GENSET), 2.0, 1.0, ("s",)),),
    )
    _, eue = mc.simulate(inputs, draws=1, seed=0, initial_soc_frac=0.0)
    assert eue[0] == pytest.approx(3 * 48)


def test_a_genset_that_replaces_what_its_pocket_draws_sends_nothing_out():
    # The grid carries the hub's 2 MW, the genset the pocket's 4: 240 MWh in 24 h.
    pocket = dataclasses.replace(
        _way_out("p", (GENSET,), 2.0, 1.0), feeder_mw=(np.full(48, 10.0),)
    )
    inputs = _site(
        H=48,
        load=6.0,
        units=(_unit(GRID, 2.0), _unit(GENSET, 7.0)),
        tank=_tank(240.0, charges=False),
        storage=(mc.StorageSpec("s", 10.0, 500.0, 0.5, 1.0),),
        pockets=(pocket,),
    )
    _, eue = mc.simulate(inputs, draws=1, seed=0, initial_soc_frac=0.0)
    assert eue[0] == pytest.approx(4 * 24)


def test_what_the_pocket_s_battery_takes_from_the_feeder_its_units_must_give():
    # For 24 h the feeder brings 5 MW, all for the battery (a tenth is kept: 12 MWh),
    # so the genset carries the 4 MW: 240 of 480 MWh of fuel. Then no feeder: 24 h
    # of fuel and 3 h of battery.
    H = 64  # noqa: N806
    feeder = np.where(np.arange(H) < 24, 5.0, 0.0)
    pocket = mc.PocketSpec(
        "critical",
        (("feeder", 0.0, 50.0),),
        np.full(H, 4.0),
        units=(GENSET,),
        stores=("s",),
        feeder_mw=(feeder,),
        back_mw=(np.zeros(H),),
    )
    inputs = _site(
        H=H,
        units=(_unit(GRID, 20.0), _unit(GENSET, 4.0)),
        tank=_tank(480.0),
        storage=(mc.StorageSpec("s", 5.0, 500.0, 0.1, 1.0),),
        pockets=(pocket,),
    )
    lole, _ = mc.simulate(inputs, draws=1, seed=0, initial_soc_frac=0.0)
    assert lole[0] == pytest.approx(40 - 24 - 3)
    assert _zonal(inputs, draws=1, initial_soc_frac=0.0)[0][0] == lole[0]


# ── hours that stand for the year ───────────────────────────────────────────


def test_the_run_up_carries_the_tank_into_the_counted_hours():
    # One week for the year; the grid is out in most hours, so the tank is
    # rarely full at the week's start. A year in one piece says the same.
    units = (_unit(GRID, 10.0, q=0.6, mttr=200.0), _unit(GENSET, 10.0))
    week = _site(H=168, units=units, tank=_tank(), weights=8736 / 168)
    year = _site(H=8736, units=units, tank=_tank())
    plan = mc.run_up_plan(week)
    assert plan.repeats * 168 >= 5 * 200 + 72
    a, _ = mc.simulate(week, draws=4000, seed=2)
    b, _ = mc.simulate(year, draws=200, seed=2)
    assert a.mean() == pytest.approx(b.mean(), rel=0.05)
    zonal = _zonal(week, draws=4000)[0]
    np.testing.assert_allclose(zonal, mc.simulate(week, draws=4000, seed=3)[0])


@pytest.mark.parametrize("step", [1.0, 2.0])
def test_a_genset_that_always_runs_forgets_when_its_run_up_began(step):
    # 48 h of fuel, full again every 72 h: short a third of the time, whichever
    # hours of the cycle the week falls on and however long the run-up is.
    H = int(168 / step)  # noqa: N806
    week = _site(
        H=H,
        units=(_unit(GENSET, 10.0),),
        tank=_tank(1200.0),
        weights=8736 / H,
        step_h=None if step == 1.0 else np.full(H, step),
    )
    for repeats in (2, 3):
        longer = run_up.extend(week, repeats)
        hours = mc._run_blocks(longer, draws=4000, seed=1)["ALL"][0]
        assert hours.mean() == pytest.approx(8736 / 3, rel=0.02)
        assert hours.std() > 0
    assert _both(week, draws=4000)[0].mean() == pytest.approx(8736 / 3, rel=0.02)


def test_a_delivery_that_takes_weeks_does_not_depend_on_the_run_up():
    # 48 h of fuel every 500 h.
    week = _site(
        H=168,
        units=(_unit(GENSET, 10.0),),
        tank=_tank(1200.0, delivery=500.0),
        weights=52.0,
    )
    plan = mc.run_up_plan(week)
    assert plan.repeats * 168 >= 1000
    for repeats in (plan.repeats, 2 * plan.repeats):
        hours = mc._run_blocks(run_up.extend(week, repeats), draws=4000, seed=1)["ALL"][
            0
        ]
        assert hours.mean() == pytest.approx(8736 * 452 / 500, rel=0.01)


def test_each_period_starts_with_a_full_tank():
    # The first period ends 30 h into an outage, 6 h after its fuel; the second
    # begins with one of 24 h.
    inputs = _site(H=100, out=[(20, 74)], tank=_tank())
    inputs = dataclasses.replace(inputs, periods=((2030, 0, 50), (2040, 50, 100)))
    assert _both(inputs)[0][0] == pytest.approx(6)


def test_a_genset_that_runs_every_day_does_not_unsettle_the_battery():
    # Every evening needs the genset, and a delivery takes four days: the tank
    # is never at the same level a week later. The battery still refills.
    load = np.tile([8.0] * 18 + [14.0] * 6, 7)
    week = _site(
        H=168,
        load=load,
        units=(_unit(GRID, 10.0, q=0.01), _unit(GENSET, 3.0)),
        tank=_tank(80.0, delivery=100.0),
        storage=(mc.StorageSpec("s", 4.0, 60.0, 0.9, 0.9),),
        weights=52.0,
    )
    plan = mc.run_up_plan(week)
    assert plan.refills
    # The run-up starts the battery where it is on a day with fuel at hand.
    endless = mc.run_up_plan(dataclasses.replace(week, tank=None))
    assert plan.start["ALL"][0] == pytest.approx(endless.start["ALL"][0])


def test_the_longer_hours_keep_the_tank():
    week = _site(H=168, tank=_tank(), weights=52.0)
    assert run_up.extend(week, 2).tank == week.tank


# ── what is refused ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("kw", "word"),
    [
        ({"mwh": 0.0}, "above 0 MWh"),
        ({"delivery": 0.5}, "at least 1 h"),
        ({"units": ()}, "units"),
        ({"units": ((GENSET, 1.2),)}, "efficiency"),
    ],
)
def test_a_tank_that_makes_no_sense_is_refused(kw, word):
    with pytest.raises(ValueError, match=word):
        _tank(**kw)


def test_a_unit_that_is_not_there_is_refused():
    with pytest.raises(ValueError, match="not in the fleet"):
        _site(tank=_tank(units=(("other", 0.4),)))


# ── the upper end of the range ──────────────────────────────────────────────


def _every_path(H, chains):  # noqa: N803
    """``(states {name: (H, paths) up}, chance of each path)``: every way the
    ``chains`` ``(name, q, mttr)`` can go through ``H`` hours."""
    one = 1 << H
    bits = (np.arange(one)[None, :] >> np.arange(H)[:, None]) & 1 == 1  # up
    states, chance = {}, np.ones(1)
    for k, (name, q, mttr) in enumerate(chains):
        t = mc.transition_probs(q, mttr, name=name)
        p = np.where(bits[0], 1 - q, q)
        for h in range(1, H):
            up = np.where(bits[h - 1], 1 - t.p_fail, t.p_repair)
            p = p * np.where(bits[h], up, 1 - up)
        after = one ** (len(chains) - 1 - k)
        states[name] = np.tile(np.repeat(bits, after, axis=1), one**k)
        chance = np.multiply.outer(chance, p).ravel()
    return states, chance


def _enumerated(inputs, monkeypatch, simulate=mc.simulate):
    """Per hour the exact chance of a shortfall and the MW missing."""
    H = inputs.residual.size  # noqa: N806
    failing = [(u.name, u.q, u.mttr_hours) for u in inputs.units if u.q > 0]
    failing += [f for p in inputs.pockets for f in p.feeders]
    states, chance = _every_path(H, failing)
    assert chance.sum() == pytest.approx(1.0)

    def chain(rng, u, _H, _draws, _blocks, out, *_a, **_k):
        out[:] = states[u.name]

    exact = np.zeros((2, H))
    with monkeypatch.context() as m:
        m.setattr(mc, "_unit_chain", chain)
        for h in range(H):
            one = dataclasses.replace(inputs, weights=np.eye(H)[h])
            lole, eue = simulate(one, draws=chance.size, seed=0)
            exact[:, h] = (lole * chance).sum(), (eue * chance).sum()
    return exact


def _upper(inputs):
    H = inputs.residual.size  # noqa: N806
    return np.array(
        [
            J.figures(dataclasses.replace(inputs, weights=np.eye(H)[h]))[0]
            for h in range(H)
        ]
    ).T


ENUMERATED = {
    "tank": {},
    "two chains": {"q2": 0.2, "H": 7},
    "battery": {"battery": (4.0, 8.0)},
    "battery, gensets charge": {"battery": (6.0, 9.0), "genset": 14.0},
    "battery, gensets don't charge": {
        "battery": (6.0, 9.0),
        "genset": 14.0,
        "charges": False,
    },
    "large battery": {"battery": (10.0, 60.0), "genset": 14.0},
    "slow delivery": {"delivery": 30.0},
    "larger tank": {"fuel": 110.0},
}


@pytest.mark.parametrize("name", ENUMERATED)
def test_the_figure_is_never_below_every_way_the_outages_can_go(name, monkeypatch):
    c = ENUMERATED[name]
    battery = c.get("battery")
    storage = (mc.StorageSpec("b", *battery, 0.9, 0.9),) if battery else ()
    inputs = _site(
        H=c.get("H", 12),
        load=np.tile([10.0, 7.0, 12.0], 4)[: c.get("H", 12)],
        units=(
            _unit(GRID, 12.0, q=0.3, mttr=4.0),
            _unit(GENSET, c.get("genset", 12.0), q=c.get("q2", 0.0), mttr=3.0),
        ),
        tank=_tank(
            c.get("fuel", 80.0),
            delivery=c.get("delivery", 5.0),
            charges=c.get("charges", True),
        ),
        storage=storage,
    )
    exact, upper = _enumerated(inputs, monkeypatch), _upper(inputs)
    assert exact.sum() > 0
    assert np.all(upper >= exact - 1e-9), (upper - exact).min(axis=1)


def _zonal_seeded(inputs, *, draws, seed):
    return _zonal(inputs, draws=draws)


@pytest.mark.parametrize("sizes", [False, True])
@pytest.mark.parametrize("charges", [True, False])
@pytest.mark.parametrize("battery", [None, "hub", "critical"])
def test_the_figure_with_a_bus_that_must_stay_on(battery, charges, sizes, monkeypatch):
    # 4 of 10 MW behind a feeder, a genset of 7 MW there and one of 4 at the hub.
    H = 7  # noqa: N806
    limits = (
        {
            "feeder_mw": (np.full(H, 5.0),),
            "back_mw": (np.full(H, 2.0),),
            "back_eff": (np.full(H, 0.9),),
        }
        if sizes
        else {}
    )
    pocket = mc.PocketSpec(
        "critical",
        (("feeder", 0.2, 3.0),),
        np.full(H, 4.0),
        units=("b",),
        stores=("s",) if battery == "critical" else (),
        **limits,
    )
    inputs = _site(
        H=H,
        units=(_unit(GRID, 11.0, q=0.3, mttr=4.0), _unit("a", 4.0), _unit("b", 7.0)),
        tank=_tank(45.0, units=(("a", 0.4), ("b", 0.5)), delivery=4.0, charges=charges),
        storage=(mc.StorageSpec("s", 3.0, 4.0, 0.9, 0.9),) if battery else (),
        pockets=(pocket,),
    )
    exact, upper = _enumerated(inputs, monkeypatch), _upper(inputs)
    assert exact.sum() > 0
    assert np.all(upper >= exact - 1e-9), (upper - exact).min(axis=1)
    np.testing.assert_allclose(_enumerated(inputs, monkeypatch, _zonal_seeded), exact)
    # Followed from change to change, an hour is the same but for its parts.
    by_time = dataclasses.replace(inputs, step_h=np.ones(H))
    followed = _enumerated(by_time, monkeypatch)
    assert followed[1].sum() == pytest.approx(exact[1].sum(), rel=0.05)
    assert np.all(upper >= followed - 1e-9)


def test_an_hour_can_be_short_with_fuel_while_the_battery_is_still_low(monkeypatch):
    # The genset gives 6 of 10 MW, the battery the rest. After hours without fuel
    # the battery is empty, and the site is short although the tank is full again.
    inputs = _site(
        H=12,
        units=(_unit(GRID, 10.0, q=0.3, mttr=6.0), _unit(GENSET, 6.0)),
        tank=_tank(30.0, delivery=4.0),
        storage=(mc.StorageSpec("b", 10.0, 20.0, 1.0, 1.0),),
    )
    empty = []
    share = TankRun._share

    def seen(self, h, dt):
        out = share(self, h, dt)
        empty.append(out < 1.0)
        return out

    with monkeypatch.context() as m:
        m.setattr(TankRun, "_share", seen)
        exact, upper = _enumerated(inputs, monkeypatch), _upper(inputs)
    _, chance = _every_path(12, [(GRID, 0.3, 6.0)])
    dry = np.array(empty[:12]) @ chance
    endless = _enumerated(dataclasses.replace(inputs, tank=None), monkeypatch)
    # The figure with the battery and endless fuel, plus the chance of an empty
    # tank, would be too low. Ours starts from the figure without the battery.
    assert np.any(exact[0] > endless[0] + dry + 1e-6)
    assert np.all(upper >= exact - 1e-9)


@pytest.mark.parametrize(
    ("charges", "arrives", "mwh"),
    [
        (True, 1.0, (240 - 50 / 0.9) * 0.81),
        (False, 1.0, 240.0),
        (True, 0.8, (240 * 0.8 - 50 / 0.9) * 0.81),
        (False, 0.8, 240 * 0.8),
    ],
)
def test_how_much_the_site_can_lack_before_the_tank_is_empty(charges, arrives, mwh):
    # 600 MWh at 0.4 give 240. A 50 MWh battery that is empty takes 55.6 of it, and
    # what goes through it loses 19 %. A pocket may lose some on the way out.
    battery = dataclasses.replace(BATTERY, eff_store=0.9, eff_dispatch=0.9)
    one = np.ones(24)
    pocket = mc.PocketSpec(
        "critical",
        (("feeder", 0.01, 50.0),),
        one,
        units=(GENSET,),
        feeder_mw=(one,),
        back_mw=(one,),
        back_eff=(arrives * one,),
    )
    inputs = _site(
        H=24, tank=_tank(charges=charges), storage=(battery,), pockets=(pocket,)
    )
    site = J._WithTank(inputs, (), slice(0, 24), ())
    assert site.holds == pytest.approx(mwh)


def test_the_least_efficient_unit_empties_the_tank_first():
    units = (_unit(GRID, 10.0), _unit("a", 5.0), _unit("b", 5.0))
    tank = _tank(units=(("a", 0.5), ("b", 0.4)))
    site = J._WithTank(_site(H=24, units=units, tank=tank), (), slice(0, 24), ())
    assert site.holds == pytest.approx(600 * 0.4)


def test_the_weeks_before_may_have_had_the_grid_out_for_maintenance():
    # Two kinds of weeks, one of them with the grid out for 60 h at its end. An
    # hour at the start of the other finds the tank as that one left it.
    out = np.zeros(168, dtype=bool)
    out[108:] = True
    inputs = _site(
        H=168,
        # 100 MW of gensets: at full power the tank would not last 72 h.
        units=(_unit(GRID, 10.0, q=0.001), _unit(GENSET, 100.0)),
        tank=_tank(5000.0),
        weights=52.0,
    )
    mixed = dataclasses.replace(
        inputs, planned_states=((0.5, ()), (0.5, ((0, out),))), planned_year=(0, 1)
    )
    # 60 h x 25 MW of 5000 MWh: 30 % in every hour that the grid fails by itself.
    first = dataclasses.replace(mixed, weights=8736 * np.eye(168)[0])
    quiet = dataclasses.replace(inputs, weights=8736 * np.eye(168)[0])
    assert J.figures(first)[0][0] == pytest.approx(8736 * 0.001)
    assert J.figures(quiet)[0][0] < 0.5 * 8736 * 0.001


def test_a_large_tank_costs_next_to_nothing_and_none_costs_nothing():
    # 1e7 MW of gensets: at full power even the large tank would not last 72 h.
    units = (_unit(GRID, 10.0, q=0.001), _unit(GENSET, 1e7, q=0.02))
    inputs = _site(H=8760, units=units)
    [endless] = J.figures(inputs)
    [large] = J.figures(dataclasses.replace(inputs, tank=_tank(1e9)))
    [small] = J.figures(dataclasses.replace(inputs, tank=_tank(600.0)))
    assert endless[0] == pytest.approx(8760 * 0.001 * 0.02)
    assert endless[0] < large[0] < endless[0] * 1.001
    # Never more than without the genset: the grid's own outages.
    assert endless[0] < small[0] <= 8760 * 0.001 * (1 + 1e-9)


@pytest.mark.parametrize(("q", "mttr", "fuel"), [(0.2, 4.0, 75.0), (0.4, 1.0, 40.0)])
def test_what_a_run_may_gather_from_an_hour_on_knows_the_tank(q, mttr, fuel):
    # From any state in hour 0 on, both out in it: every path, tank empty then.
    inputs = _site(
        H=12,
        units=(_unit(GRID, 10.0, q=q, mttr=mttr), _unit(GENSET, 10.0)),
        tank=_tank(fuel, delivery=4.0),
    )
    period = J._WithTank(inputs, (), slice(0, 12), ())
    states, chance = _every_path(12, [(GRID, q, mttr)])
    first_out = ~states[GRID][0]
    given = np.where(first_out, chance, 0.0) / chance[first_out].sum()
    short = np.zeros(12)
    for path, p in zip(states[GRID].T, given):
        if p:
            level, due = 0.0, 4  # empty, and ordered this very hour
            for h in range(12):
                if not path[h]:
                    if level < 25.0:
                        short[h] += p
                    else:
                        level -= 25.0
                        due = due or 4
                due = max(due - 1, 0) if due else 0
                if due == 0 and level < fuel:
                    level = fuel
    bound = [period.short(lag)[0][lag] for lag in range(12)]
    assert np.all(np.array(bound) >= short - 1e-9)
    assert short[-1] > 0


@pytest.mark.parametrize("q", [0.05, 0.3, 0.45])
@pytest.mark.parametrize("mttr", [1.0, 1.3, 2.0, 50.0])
def test_the_highest_chance_to_be_out_never_rises_with_time(q, mttr):
    chain = J._chain(_unit(GRID, 10.0, q=q, mttr=mttr), None)
    assert np.all(np.diff([chain.out(k) for k in range(30)]) <= 1e-12)


def test_the_hours_of_a_week_know_the_week_before():
    # 100 MW of gensets: at full power the tank would not last 72 h.
    units = (_unit(GRID, 10.0, q=0.01), _unit(GENSET, 100.0))
    week = _site(H=168, units=units, tank=_tank(2000.0), weights=52.0)
    [upper] = J.figures(week)
    # 72 h and the hour itself at 1 % x 25 MW over 2000 MWh, in every hour.
    assert upper[0] == pytest.approx(8736 * 73 * 0.01 * 25 / 2000, rel=1e-6)


def test_outages_that_are_too_rare_are_weighed_as_with_a_battery():
    from services.adequacy import rare_outages as R

    units = (_unit(GRID, 10.0, q=1e-6), _unit(GENSET, 10.0))
    inputs = _site(H=8760, units=units)
    tank = dataclasses.replace(inputs, tank=_tank())
    [plain], [with_tank] = (R.rare_outages(x, 500) for x in (inputs, tank))
    # Not only in the outage's own hours: a later one can find the tank empty.
    assert with_tank.hours[0] > 10 * plain.hours[0]


# ── what a result says ──────────────────────────────────────────────────────


def test_a_result_says_that_it_takes_the_fuel_as_endless():
    from services.adequacy.fuel_tank import ENDLESS

    inputs = _site(H=24, fuel_units=(GENSET,))

    def said(x):
        return ENDLESS in mc.mc_adequacy(x, draws=2, max_draws=2)["warning"]

    assert said(inputs)
    assert not said(dataclasses.replace(inputs, fuel_units=()))
    assert not said(dataclasses.replace(inputs, tank=_tank()))


def test_a_result_says_which_tank_it_followed_or_why_none():
    inputs = _site(H=24, fuel_units=(GENSET,))

    def fuel(x):
        return mc.mc_adequacy(x, draws=2, max_draws=2).get("fuel")

    assert fuel(inputs) is None
    why = dataclasses.replace(inputs, fuel_why="No tank size is entered.")
    assert fuel(why) == {"why_not": "No tank size is entered."}
    assert (
        "No tank size is entered."
        in mc.mc_adequacy(why, draws=2, max_draws=2)["warning"]
    )
    said = fuel(dataclasses.replace(inputs, tank=_tank(size_assumed=True)))
    assert (said["tank_mwh"], said["tank_assumed"], said["units"]) == (
        600.0,
        True,
        [GENSET],
    )
    assert (said["delivery_h"], said["delivery_assumed"]) == (72.0, False)

    def warning(**kw):
        x = dataclasses.replace(inputs, tank=_tank(size_assumed=True), **kw)
        return mc.mc_adequacy(x, draws=2, max_draws=2)["warning"]

    assert (
        "600 MWh (assumed) and a delivery in 72 h. The tank starts full." in warning()
    )
    assert "charge the batteries" not in warning()
    assert "charge the batteries" in warning(storage=(BATTERY,))


def test_gas_and_oil_are_fuel_and_the_table_names_it():
    import pypsa

    from services.adequacy.run_assumptions import fuel_rows

    n = pypsa.Network()
    n.add("Bus", "b")
    for x, carrier in (("g", "gas"), ("d", "diesel"), ("pv", "solar"), ("grid", "AC")):
        n.add("Generator", x, bus="b", carrier=carrier, p_nom=1.0)
    n.add("Load", "l", bus="b", p_set=1.0)
    assert set(mc.snapshot_inputs(n).fuel_units) == {"g", "d"}
    [row] = fuel_rows(n, mc.snapshot_inputs(n).units)
    assert "too low" in row["shown"]
    n.remove("Generator", ["g", "d"])
    assert fuel_rows(n, ()) == []


def _certified(change=lambda x: x, target=8000.0):
    """A certified study of a site with gas units: its report's certification.
    ``change``: of the hub's inputs."""
    from models.energy_hub import default_strong_grid_pack
    from services.adequacy import eh_study as S  # noqa: N812
    from services.solver_service import SolverConfig
    from tests.eh_stage_fixtures import certifiable_weak_network
    from tests.test_energy_hub_zonal_areas import _freeze

    frozen = _freeze(certifiable_weak_network())
    frozen.mc_inputs = change(frozen.mc_inputs)
    if frozen.zonal_inputs is not None:
        frozen.zonal_inputs = dataclasses.replace(
            frozen.zonal_inputs, hub=change(frozen.zonal_inputs.hub)
        )
    pack = default_strong_grid_pack()
    pack.availability.target_lole_h = target
    st = S._Study(pack=pack, fixed_plan=({}, frozen), records=[], sections={})
    st.mc_draws, st.mc_seed, st.mc_cov_target, st.ens_met = 200, 0, 0.05, None
    st.stop_event, st.cfg = threading.Event(), SolverConfig(voll=150.0)
    S._stage_mc_certify(st)
    status, cert, reason = st.sections["certification"]
    assert status == "ok", reason
    return cert, frozen.mc_inputs


def test_every_surface_with_the_verdict_says_what_a_pass_rests_on():
    from services.adequacy import grid_readiness as G  # noqa: N812
    from services.adequacy.eh_review import review_report
    from services.adequacy.fuel_tank import IF_LASTS, goal_note, only_if
    from services.adequacy.mc_loop_runner import _goal_block
    from services.adequacy.verdict_line import verdict_line
    from services.reports.evidence import _t_certification

    cert, inputs = _certified()
    assert cert["verdict"] == "pass"
    assert cert["fuel_if"] == IF_LASTS

    def surfaces(cert, inputs, verdict="pass"):
        report = {
            "mc_lole_h": cert["mc_lole_h"],
            "sections": {"certification": {"status": "ok", "payload": cert}},
        }
        review = review_report(report)
        summary = {
            **review["summary"],
            "verdict": verdict,
            "mc_lole_h_per_year": cert["mc_lole_h"],
            "target_lole_h": 8000.0,
        }
        [found] = [
            f for f in review["findings"] if f["id"] == f"certification_{verdict}"
        ]
        inp = G._Inputs.__new__(G._Inputs)
        inp.__dict__.update(
            eh_study={"report": report},
            study_corrected=False,
            study_edited=False,
            marking=lambda _key: None,
        )
        rows = dict(_t_certification(cert).rows)
        metrics = {
            "lole_hours": 1.0 if verdict == "pass" else 9.0,
            "lole_ci": [0.5, 1.5] if verdict == "pass" else [8.0, 10.0],
            "event_h": 1.0,
            "n_samples": 500,
        }
        target = {"value": 3.0, "source": "stored"}
        return {
            "the study's sentence and the workbook": verdict_line(summary),
            "the study's finding, which the chat reads": found["title"],
            "the grid checklist": G._lole_row(inp)["note"],
            "the report": rows["Verdict"],
            "the Reliability tab": str(
                _goal_block(
                    metrics, target, 3.0, inputs, still_missed=lambda _tank: True
                )
            ),
            "the loops": goal_note(
                "met" if verdict == "pass" else "unreachable", inputs
            ),
        }

    for where, said in surfaces(cert, inputs).items():
        assert IF_LASTS in said, where
    # The checklist holds back its own pass, so it names no goal that is met.
    chained = [{"name": "tie", "chained": True}]
    said = surfaces(cert | {"critical_feeders": chained}, inputs)["the grid checklist"]
    assert "has no bound" in said and IF_LASTS not in said
    # A result from before the tank was read from the project lists the units.
    before = {k: v for k, v in cert.items() if k != "fuel_if"} | {
        "fuel_assumed": ["base"]
    }
    for where, said in surfaces(before, inputs).items():
        assert IF_LASTS in said, where
    # An assumed tank is named as one.
    burn = tuple((x, 0.4) for x in inputs.fuel_units)
    tank = Tank("t", 570.0, burn, 72.0, size_assumed=True, delivery_assumed=True)
    assumed = dataclasses.replace(inputs, tank=tank)
    words = "if the tank holds 570 MWh (assumed) and if a fuel delivery takes 72 h (assumed)"
    for where, said in surfaces({**cert, "fuel_if": only_if(assumed)}, assumed).items():
        assert words in said and IF_LASTS not in said, where
    # A missed goal names it just as well (owner, FUEL-TANK-3), endless fuel never.
    failed = {**cert, "verdict": "fail", "fuel_if": only_if(assumed, met=False)}
    for where, said in surfaces(failed, assumed, "fail").items():
        assert "570 MWh (assumed)" in said and IF_LASTS not in said, where
    assert only_if(inputs, met=False) == ""
    for where, said in surfaces({**cert, "verdict": "fail"}, inputs, "fail").items():
        assert IF_LASTS not in said, where
    # Nothing burns a fuel, or all of it is on a tank that is followed.
    plain = {k: v for k, v in cert.items() if k != "fuel_if"}
    for where, said in surfaces(
        plain, dataclasses.replace(inputs, fuel_units=())
    ).items():
        assert IF_LASTS not in said, where
    assert goal_note("not_confident", inputs) == ""
    assert goal_note("unreachable", inputs) == ""
    assert "570 MWh" in goal_note("unreachable", assumed)
    missed = _goal_block(
        {"lole_hours": 9.0, "lole_ci": [8.0, 10.0], "n_samples": 500},
        {"value": 3.0, "source": "stored"},
        3.0,
        inputs,
    )
    assert "holds" not in missed


def test_rare_outages_are_not_judged_all_at_once_with_a_tank():
    # A genset that is out saves fuel, so one more outage can shorten a shortfall.
    from services.adequacy import rare_outages as R  # noqa: N812

    units = (_unit(GRID, 10.0, q=1e-6), _unit("a", 10.0, q=1e-6), _unit("b", 9.0))
    inputs = _site(H=48, units=units, fuel_units=("a", "b"))
    seen = []

    def run(hub, _areas, draws):
        seen.append(sum(getattr(u, "certain_outage", False) for u in hub.units))
        return mc.mc_adequacy(hub, draws=draws, max_draws=draws)

    for tank, first in ((None, 2), (_tank(units=(("a", 0.4), ("b", 0.4))), 1)):
        x = dataclasses.replace(inputs, tank=tank)
        seen.clear()
        R._with_lines(mc.mc_adequacy(x, draws=20, max_draws=20), x, run)
        assert seen[0] == first


# ── what the fuel leaves open ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "out, delivery, short",
    [
        # GK A2: 72 h of fuel at 10 MW.
        ([(10, 81)], 72.0, 0.0),
        ([(10, 110)], 72.0, 0.0),
        ([(10, 110)], 96.0, 24.0),
        # Two of 48 h, 10 h apart, no refill in between.
        ([(10, 58), (68, 116)], 120.0, 24.0),
        ([(10, 58), (68, 116)], 94.0, 12.0),
        ([(10, 58), (68, 116)], 72.0, 0.0),
    ],
)
def test_a_tank_for_72_h_at_full_power(out, delivery, short):
    from services.adequacy.fuel_tank import lasts

    inputs = _site(out=out, tank=_tank(72.0 * 10.0 / 0.4, delivery=delivery))
    assert lasts(inputs) is (delivery == 72.0)
    assert mc.simulate(inputs, draws=1, seed=0)[0].sum() == short


def test_a_delivery_within_an_hour_comes_at_the_end_of_it():
    from services.adequacy.fuel_tank import lasts

    for hours, enough in ((72.5, False), (73.0, True)):
        tank = _tank(hours * 10.0 / 0.4, delivery=72.5)
        inputs = _site(out=[(10, 110)], tank=tank)
        assert lasts(inputs) is enough
        assert bool(mc.simulate(inputs, draws=1, seed=0)[0].sum() == 0.0) is enough


@pytest.mark.parametrize("step_h, delivery", [(1.0, 72.0), (3.0, 72.0), (5.0, 71.5)])
def test_a_tank_that_lasts_is_never_empty_with_every_genset_at_full_power(
    step_h, delivery
):
    """GK A2: at the limit, for 100 days without the grid, with a run-up and without."""
    from services.adequacy.fuel_tank import lasts

    H = int(2400 / step_h)  # noqa: N806
    inputs = _site(
        H=H,
        load=30.0,
        units=(_unit(GENSET, 10.0), _unit("built", 20.0)),
        tank=_tank(72.0 * 75.0, ((GENSET, 0.4), ("built", 0.4)), delivery),
        step_h=np.full(H, step_h),
    )
    assert lasts(inputs)
    assert mc.simulate(inputs, draws=20, seed=0)[0].max() == 0.0
    week = dataclasses.replace(inputs, weights=np.full(H, 5.0))
    assert mc.simulate(week, draws=20, seed=0)[0].max() == 0.0


def test_a_tank_that_cannot_run_empty_leaves_the_upper_bound_alone():
    kw = {"units": (_unit(GRID, 10.0, 0.01, 20.0), _unit(GENSET, 10.0, 0.05, 30.0))}
    holds = 72.0 * 10.0 / 0.4
    full, less, none = (
        J.figures(_site(tank=t, **kw))[0]
        for t in (_tank(holds), _tank(holds - 1.0), None)
    )
    assert np.array_equal(full, none) and np.all(less > none)


@pytest.mark.parametrize(
    "unit, burns",
    [
        ({}, 25.0),
        ({"profile": np.array([0.5, 0.8])}, 20.0),
        ({"capacity_series": np.array([0.0, 20.0])}, 50.0),
    ],
)
def test_the_most_fuel_a_genset_burns(unit, burns):
    from services.adequacy.fuel_tank import full_burn

    genset = dataclasses.replace(_unit(GENSET, 10.0), **unit)
    inputs = _site(H=2, units=(_unit(GRID, 10.0), genset))
    assert full_burn(inputs, ((GENSET, 0.4),)) == pytest.approx(burns)


@pytest.mark.parametrize("assumed", [{}, {"size_assumed": True}])
@pytest.mark.parametrize("charges_only", [True, False])
def test_a_miss_that_only_the_charging_of_batteries_makes_is_not_decided(
    assumed, charges_only
):
    from services.adequacy.fuel_tank import undecided

    inputs = _site(H=24, tank=_tank(**assumed), storage=(BATTERY,))
    asked = []

    def still_missed(tank):
        asked.append(tank.charges)
        return charges_only

    said = undecided(inputs, False, still_missed)
    assert ("also charge the batteries" in said) is (not charges_only)
    assert asked == [False]
    # Without a battery nothing is charged, and nothing is drawn again.
    assert undecided(dataclasses.replace(inputs, storage=()), False, still_missed) == ""
    assert undecided(dataclasses.replace(inputs, tank=None), False, still_missed) == ""
    assert asked == [False]


@pytest.mark.parametrize(
    "assumed, endless, words",
    [
        ({}, False, []),  # entered: nothing is doubted, and nothing is drawn again
        (
            {"size_assumed": True},
            False,
            ["If the fuel always lasted", "Enter the size"],
        ),
        ({"delivery_assumed": True}, False, ["how long a delivery"]),
        ({"size_assumed": True}, True, []),  # missed whatever the tank holds
    ],
)
def test_a_missed_goal_names_the_assumed_tank_it_rests_on(assumed, endless, words):
    from services.adequacy.fuel_tank import missed_on

    inputs = _site(H=24, tank=_tank(**assumed))
    asked = []

    def still_missed(tank):
        asked.append(tank)
        return endless

    said = missed_on(inputs, still_missed)
    assert bool(said) == bool(words) and all(w in said for w in words)
    assert asked == ([None] if assumed else [])
    assert missed_on(dataclasses.replace(inputs, tank=None), still_missed) == ""


def test_a_met_goal_on_a_tank_nobody_entered_is_not_decided():
    from services.adequacy.fuel_tank import undecided

    inputs = _site(H=24, fuel_units=(GENSET,))
    assert undecided(inputs, True, None) == ""  # gas from a pipeline: a condition
    why = dataclasses.replace(inputs, fuel_why="No tank size is entered.")
    assert "No tank size is entered." in undecided(why, True, None)
    assert undecided(why, False, None) == ""
    assert undecided(dataclasses.replace(inputs, tank=_tank()), True, None) == ""


def test_the_study_and_the_simulation_leave_open_what_the_fuel_leaves_open():
    from services.adequacy.eh_review import review_report
    from services.adequacy.mc_loop_runner import _goal_block

    _, plain = _certified()
    burn = tuple((x, 0.4) for x in plain.fuel_units)

    def with_tank(**kw):
        return lambda x: dataclasses.replace(x, tank=Tank("t", 1.0, burn, 72.0, **kw))

    endless = _certified()[0]["mc_lole_h"]
    entered = _certified(with_tank())[0]["mc_lole_h"]
    assert entered > 2 * endless > 0
    between = (endless + entered) / 2

    cert, _ = _certified(with_tank(), between)
    assert cert["verdict"] == "fail" and "fuel_held" not in cert
    assert cert["fuel"]["tank_mwh"] == 1.0
    cert, _ = _certified(with_tank(size_assumed=True), between)
    # Missed, and it says that this rests on the assumed tank (owner, FUEL-TANK-2).
    assert cert["verdict"] == "fail"
    assert "Enter the size of your tank" in cert["fuel_held"]["text"]
    review = review_report(
        {"sections": {"certification": {"status": "ok", "payload": cert}}}
    )
    [found] = [f for f in review["findings"] if f["id"] == "certification_fail"]
    assert cert["fuel_held"]["text"] in str(found)
    assert review["summary"]["fuel_held"] == cert["fuel_held"]
    from services.adequacy.verdict_line import verdict_line

    assert verdict_line(review["summary"]).endswith(cert["fuel_held"]["text"])
    # Missed also with endless fuel: missed, and nothing weakens it.
    cert, _ = _certified(with_tank(size_assumed=True), endless / 4)
    assert cert["verdict"] == "fail" and "fuel_held" not in cert
    # No size entered: a pass is not decided.
    cert, _ = _certified(
        lambda x: dataclasses.replace(x, fuel_why="No tank size is entered.")
    )
    assert cert["verdict"] == "inconclusive"
    assert "No tank size is entered." in cert["fuel_held"]["text"]

    metrics = {"lole_hours": 9.0, "lole_ci": [8.0, 10.0], "n_samples": 500}
    goal = {"value": 3.0, "source": "stored"}
    assumed = with_tank(size_assumed=True)(plain)
    for missed in (True, False):
        got = _goal_block(metrics, goal, 3.0, assumed, still_missed=lambda _t: missed)
        assert got["verdict"] == "miss"
        assert ("held" in got) == (not missed)
