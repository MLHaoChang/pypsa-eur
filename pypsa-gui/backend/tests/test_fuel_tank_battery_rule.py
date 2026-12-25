# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A fuel tank that runs empty (E4-43) beside the rule for batteries (BATTERY-RELIEF-2): an empty tank is a failure, so
while a grid connection is in service only a battery with a stated control helps.

Outages are placed by hand, so every expected figure is a hand sum."""

import dataclasses

import numpy as np
import pytest

from services.adequacy import mc as M  # noqa: N812
from services.adequacy import mc_zonal as Z  # noqa: N812
from services.adequacy.copt import CoptUnit
from services.adequacy.fuel_tank import Tank

GRID, GENSET = "grid", "genset"
OUT = range(10, 34)  # 24 h, so its delivery (after 40 h) comes later


@pytest.fixture
def states(monkeypatch):
    out: dict = {}

    def chain(stream, u, hours, draws, blocks, path, *step):
        path.fill(True)
        path[[h for h in out.get(u.name, ()) if h < hours]] = False

    monkeypatch.setattr(M, "_unit_chain", chain)
    return out.update


def _unit(name, mw):
    return CoptUnit(name=name, capacity_mw=mw, q=0.01, mttr_hours=6.0)


def _battery(control=None, mwh=2000.0, name="battery"):
    return M.StorageSpec(name, 10.0, mwh, 1.0, 1.0, control=control)


def _control(fails=0.0):
    return M.ReliefControl(protects=(GRID,), response_s=1.0, failure_on_demand=fails)


def _tank(hours):
    """Fuel for ``hours`` at 10 MW."""
    return Tank("tank", hours * 25.0, ((GENSET, 0.4),), 40.0, charges=False)


def _site(stores, tank, H=60, units=None, load=20.0, **kw):  # noqa: N803
    """20 MW of load, half from the grid and half from a genset on the tank."""
    units = units or (_unit(GRID, 10.0), _unit(GENSET, 10.0))
    return M.MCInputs(
        units=tuple(units),
        residual=np.full(H, load),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=tuple(stores),
        tank=tank,
        nyears=H / 8760.0,
        import_idx=tuple(i for i, u in enumerate(units) if u.name == GRID),
        **kw,
    )


def _run(inputs, draws=2, **kw):
    return tuple(float(x[0]) for x in M.simulate(inputs, draws=draws, seed=3, **kw))


def test_a_battery_does_not_stand_in_for_an_empty_tank_beside_the_grid(states):
    # The genset runs all the time: 6 h of fuel, then none to hour 40, then 6 h
    # again: 34 h and 14 h without its 10 MW.
    inputs = _site([_battery()], _tank(6))
    assert _run(inputs) == pytest.approx((48, 480))
    assert _run(inputs, battery_help=True) == (0.0, 0.0)


def test_a_stated_control_starts_the_battery_when_the_tank_runs_empty(states):
    assert _run(_site([_battery(_control())], _tank(6))) == (0.0, 0.0)
    fails = _site([_battery(_control(fails=1.0))], _tank(6))
    assert _run(fails) == pytest.approx((48, 480))


def test_off_the_grid_the_battery_lasts_after_the_tank(states):
    states(grid=OUT)
    # 10 MW of load on the grid alone; the genset burns only in the outage, and
    # the battery's 100 MWh carry it for 10 h after 6 h of fuel.
    inputs = _site([_battery(mwh=100.0)], _tank(6), load=10.0)
    assert _run(inputs) == pytest.approx((8, 80))


def test_the_planned_part_stays_with_the_battery(states):
    # 5 MW are missing with everything running: the battery has them planned.
    inputs = _site([_battery()], _tank(6), load=25.0)
    assert _run(inputs) == pytest.approx((48, 480))


def _random_sites(rng, pocket):
    """The site on random outages, with a battery that has a control and one that has none."""
    units = [
        dataclasses.replace(_unit(GRID, 10.0), q=0.2),
        dataclasses.replace(_unit("second", 6.0), q=0.1),
        dataclasses.replace(_unit(GENSET, 10.0), q=0.1),
    ]
    stores = (_battery(mwh=40.0), _battery(_control(0.5), mwh=30.0, name="controlled"))
    kw = {}
    if pocket:
        section = M.PocketSpec(
            "ward",
            (("feeder", 0.1, 6.0),),
            np.full(240, 4.0),
            units=(GENSET,),
            stores=("battery",),
        )
        kw["pockets"] = (section,)
    load = rng.integers(12, 26, 240).astype(float)
    return dataclasses.replace(
        _site(stores, _tank(6), H=240, units=units, **kw), residual=load
    )


def _zonal(inputs, draws):
    """The same site with its connection fed by a grid that has no limit."""
    area = Z.GridArea(
        import_idx=inputs.import_idx,
        firm_import_mw=np.zeros(inputs.residual.size),
        grid=None,
        delivery_ratio=np.ones(inputs.residual.size),
        firm_links=(),
    )
    blocks = Z.simulate_zonal_blocks(
        Z.ZonalInputs(hub=inputs, areas=(area,)), draws=draws, seed=3
    )
    return tuple(sum(b[k] for b in blocks.values()) for k in (0, 1))


@pytest.mark.parametrize("step", [None, 3.0])
@pytest.mark.parametrize("pocket", [False, True])
def test_the_two_engines_agree_and_a_very_large_tank_changes_nothing(pocket, step):
    inputs = _random_sites(np.random.default_rng(1), pocket)
    if step:
        inputs = dataclasses.replace(inputs, step_h=np.full(240, step))
    one = M.simulate(inputs, draws=100, seed=3)
    for a, b in zip(one, _zonal(inputs, 100)):
        np.testing.assert_allclose(a, b, atol=1e-6)
    # Fuel, the rule and the control each change the figure.
    helped = M.simulate(inputs, draws=100, seed=3, battery_help=True)
    held = M.simulate(inputs, draws=100, seed=3, battery_help=False)
    assert helped[1].sum() < one[1].sum() < held[1].sum()
    without = dataclasses.replace(inputs, tank=None)
    endless = M.simulate(without, draws=100, seed=3)
    assert endless[1].sum() < one[1].sum()
    # Without a tank a genset also charges the batteries.
    tank = dataclasses.replace(_tank(1e12), charges=True)
    large = dataclasses.replace(inputs, tank=tank)
    for a, b in zip(endless, M.simulate(large, draws=100, seed=3)):
        np.testing.assert_allclose(a, b, rtol=0, atol=1e-9)


@pytest.mark.parametrize("help_", [None, True])
def test_a_long_step_is_followed_through_an_empty_tank_with_batteries_held(
    states, help_
):
    # One 8 h step: fuel for 3 h, a controlled battery for 2 h more. 20 MW of
    # load, 10 from the grid.
    stores = (_battery(_control(), mwh=20.0, name="controlled"), _battery(mwh=30.0))
    long = dataclasses.replace(_site(stores, _tank(3), H=1), step_h=np.full(1, 8.0))
    fine = _site(stores, _tank(3), H=800)
    fine = dataclasses.replace(
        fine, step_h=np.full(800, 0.01), weights=np.full(800, 0.01)
    )
    long = dataclasses.replace(long, weights=np.full(1, 8.0))
    want = 0.0 if help_ else 30.0
    assert _run(long, battery_help=help_)[1] == pytest.approx(want, abs=1e-6)
    assert _run(fine, battery_help=help_)[1] == pytest.approx(want, abs=0.3)


def test_a_control_draws_once_in_a_step_in_which_the_tank_runs_empty(states):
    # Starts that fail are drawn by the step, however often the step is looked at
    # again: a second tank does not move them.
    stores = (_battery(_control(0.5)),)
    many = 2000

    def failing(tank):
        site = _site(stores, tank, H=8)
        site = dataclasses.replace(site, step_h=np.full(8, 8.0))
        return M.simulate(site, draws=many, seed=3)[1] > 0

    empty_at_once = dataclasses.replace(_tank(1e-6), delivery_h=1e6)
    late = dataclasses.replace(_tank(3), delivery_h=1e6)
    assert np.array_equal(failing(empty_at_once), failing(late))
    assert 0.45 < failing(late).mean() < 0.55
