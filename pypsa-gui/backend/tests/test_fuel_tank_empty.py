# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-43: a fuel tank runs empty in the outage simulation, in both engines."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from services.adequacy import mc, mc_zonal, run_up
from services.adequacy.copt import CoptUnit
from services.adequacy.fuel_tank import Tank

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
        kw = {"tank": _tank(float(rng.integers(100, 600)), delivery=48.0),
              # 20 MW: whether it lasts an hour half without fuel is no question of power.
              "storage": (dataclasses.replace(BATTERY, p_nom_mw=20.0, eff_store=0.9),)}
        fine = _site(H=H, out=[(a, min(b, H)) for a, b in out], load=load, **kw)
        long = _site(H=H // 3, out=[(a // 3, min(b, H) // 3) for a, b in out],
                     load=load[::3], weights=3.0, step_h=np.full(H // 3, 3.0), **kw)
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
