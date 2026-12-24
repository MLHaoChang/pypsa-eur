"""The losses inside a site, hour by hour (E4-41). GK A2 (14)'s hand cases: a part behind a feeder of 95 %."""

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy.copt import CoptUnit
from services.adequacy.lossy_run import LossyPart
from services.adequacy.mc import MCInputs, StorageSpec, _simulate_blocks

H = 6


def _unit(name, mw, q=0.0):
    return CoptUnit(
        name=name, capacity_mw=mw, q=q, basis="EFORd", mttr_hours=10.0, source="user"
    )


def _store(name, mw, mwh):
    return StorageSpec(
        name=name, p_nom_mw=mw, e_nom_mwh=mwh, eff_store=1.0, eff_dispatch=1.0
    )


def _inputs(load_it, load_mv=0.0, *, units, inside=(), stores=(), step_h=None, back=0.95, **kw):  # fmt: skip
    here = np.broadcast_to(np.asarray(load_it, dtype=float), (H,)).copy()
    part = LossyPart(
        name="it",
        load=here,
        units=tuple(x for x in inside if x in {u.name for u in units}),
        stores=tuple(x for x in inside if x in {s.name for s in stores}),
        into=np.full(H, 0.95),
        back=np.full(H, back),
    )
    return MCInputs(
        units=tuple(units),
        residual=here + load_mv,
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=tuple(stores),
        parts=(part,),
        step_h=None if step_h is None else np.full(H, float(step_h)),
        **kw,
    )


def _lacks(inputs, **kw):
    """MWh short per hour of the horizon, the same in every draw here."""
    [(lole, eue)] = _simulate_blocks(inputs, draws=3, seed=1, **kw).values()
    assert np.ptp(lole) == np.ptp(eue) == 0.0
    return lole[0], eue[0]


@pytest.mark.parametrize("step", [None, 2.0])
@pytest.mark.parametrize(
    "supply, short", [(10.52, True), (10.53, False), (12.0, False)]
)
def test_ten_mw_behind_95_percent_need_10_526(supply, short, step):
    hours, _mwh = _lacks(_inputs(10.0, units=[_unit("hub", supply)], step_h=step))
    assert (hours > 0) == short


@pytest.mark.parametrize("step", [None, 2.0])
@pytest.mark.parametrize("own, hub, short", [(10.0, 0.0, False), (6.0, 4.22, False), (6.0, 4.2, True)])  # fmt: skip
def test_a_set_beside_the_load_covers_it_without_loss(own, hub, short, step):
    units = [_unit("own", own), _unit("hub", hub)]
    hours, _ = _lacks(_inputs(10.0, units=units, inside=["own"], step_h=step))
    assert (hours > 0) == short


@pytest.mark.parametrize("elsewhere, short", [(6.64, False), (6.66, True)])
def test_what_a_part_has_left_brings_95_percent(elsewhere, short):
    x = _inputs(5.0, elsewhere, units=[_unit("own", 12.0)], inside=["own"])
    assert (_lacks(x)[0] > 0) == short
    none = _inputs(5.0, 0.01, units=[_unit("own", 12.0)], inside=["own"], back=0.0)
    assert _lacks(none)[0] == H


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_beside_the_load_covers_it_without_loss(step):
    x = _inputs(10.0, units=[], stores=[_store("b", 10.0, 40.0)], inside=["b"], step_h=step)  # fmt: skip
    hours, mwh = _lacks(x)
    # Four hours of six; the other two lack what the hub would have to send.
    assert hours == 2.0 and mwh == pytest.approx(2 * 10 / 0.95)
    # At the hub the same battery lasts for 38 MWh behind the feeder.
    away = replace(x, parts=(replace(x.parts[0], stores=()),))
    assert _lacks(away)[1] == pytest.approx(6 * 10 / 0.95 - 40.0)


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_charged_over_the_feeder_costs_the_loss(step):
    # Empty at first: three hours of 5.2 MW from the hub store 14.82 MWh, for three hours of 5 MW: 0.18 short.
    load = np.r_[np.zeros(3), np.full(3, 5.0)]
    supply = replace(_unit("hub", 5.2), profile=np.r_[np.ones(3), np.zeros(3)])
    x = _inputs(load, units=[supply], stores=[_store("b", 9.0, 40.0)], inside=["b"], step_h=step)  # fmt: skip
    _hours, mwh = _lacks(x, initial_soc_frac=0.0)
    assert mwh == pytest.approx((15.0 - 3 * 5.2 * 0.95) / 0.95)


@pytest.mark.parametrize("step", [None, 1.0])
def test_a_battery_takes_its_own_parts_surplus_without_loss_and_sends_it_with(step):
    load = np.r_[np.zeros(3), np.full(3, 0.0)]
    there = np.r_[np.zeros(3), np.full(3, 4.0)]
    own = replace(_unit("own", 5.0), profile=np.r_[np.ones(3), np.zeros(3)])
    x = _inputs(load, there, units=[own], stores=[_store("b", 9.0, 40.0)], inside=["own", "b"], step_h=step)  # fmt: skip
    _hours, mwh = _lacks(x, initial_soc_frac=0.0)
    assert mwh == pytest.approx(0.0)
    more = replace(x, residual=load + there * 5.0 / 4.0)
    assert _lacks(more, initial_soc_frac=0.0)[1] == pytest.approx(15.0 - 15 * 0.95)


def test_without_a_loss_a_part_changes_nothing():
    rng = np.random.default_rng(4)
    for _ in range(20):
        units = [_unit(f"g{k}", float(rng.uniform(2, 8)), 0.3) for k in range(3)]
        stores = [_store("a", 3.0, 9.0), _store("b", 2.0, 8.0)]
        load = rng.uniform(0, 12, H)
        x = _inputs(load, 4.0, units=units, inside=["g0"], stores=stores)
        one = np.ones(H)
        lossless = replace(x, parts=(replace(x.parts[0], into=one, back=one),))
        for a, b in zip(
            _simulate_blocks(lossless, draws=50, seed=3)["ALL"],
            _simulate_blocks(replace(x, parts=()), draws=50, seed=3)["ALL"],
        ):
            assert np.allclose(a, b, atol=1e-9)


def test_the_loss_never_makes_a_site_better():
    rng = np.random.default_rng(5)
    for _ in range(20):
        units = [_unit(f"g{k}", float(rng.uniform(2, 8)), 0.3) for k in range(3)]
        stores = [_store("a", 3.0, 9.0), _store("b", 2.0, 8.0)]
        x = _inputs(rng.uniform(0, 12, H), 4.0, units=units, inside=["g0", "a"], stores=stores)  # fmt: skip
        lossy = _simulate_blocks(x, draws=200, seed=3)["ALL"][1]
        plain = _simulate_blocks(replace(x, parts=()), draws=200, seed=3)["ALL"][1]
        assert np.all(lossy.sum() >= plain.sum() - 1e-9)
