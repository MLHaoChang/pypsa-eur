"""
DC COH 28 (issue 28): the sequential MC samples the feeder outage of a
must-stay-on pocket, so its hours are part of the expected shortfall and its
CI, not a separate bound.

Hand oracles: a feeder is the two-state chain a unit runs, with stationary
unavailability q. A pocket with nothing of its own is short whenever its
feeder is out: E[LOLE] = q · Σw. Behind a backup unit able to carry it, it is
short only while both are out: q_f · q_b · Σw. Two pockets are a union.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from services.adequacy.copt import CoptUnit
from services.adequacy.mc import (
    MCInputs,
    PocketSpec,
    StorageSpec,
    mc_adequacy,
    simulate,
)

H = 4000
DRAWS = 400


def _inputs(*, pockets=(), units=None, storage=(), residual=10.0):
    if units is None:
        units = (CoptUnit(name="hub_gen", capacity_mw=100.0, q=0.0, mttr_hours=10.0),)
    return MCInputs(
        units=tuple(units),
        residual=np.full(H, residual, dtype=float),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=tuple(storage),
        nyears=H / 8760.0,
        pockets=tuple(pockets),
    )


def _pocket(name="it", *, q=0.1, mttr=10.0, load=5.0, units=(), stores=()):
    return PocketSpec(
        name=name,
        feeders=((f"{name}_feeder", q, mttr),),
        load=np.full(H, load),
        units=tuple(units),
        stores=tuple(stores),
    )


def _mean_sem(x):
    return float(x.mean()), float(x.std(ddof=1)) / math.sqrt(x.size)


def _within(x, expected):
    m, sem = _mean_sem(x)
    # 95 % interval, plus a hair for the stationary-start discretisation.
    assert abs(m - expected) <= 1.96 * sem + 1e-3 * expected, (m, sem, expected)


def test_a_pocket_without_supply_of_its_own_is_short_while_its_feeder_is_out():
    lole, eue = simulate(_inputs(pockets=(_pocket(),)), draws=DRAWS, seed=7)
    _within(lole, 0.1 * H)
    # Its load is lost those hours: 5 MW each.
    _within(eue, 0.1 * H * 5.0)


def test_the_mc_result_carries_the_pocket_hours_in_its_ci():
    res = mc_adequacy(
        _inputs(pockets=(_pocket(),)), draws=DRAWS, seed=3, cov_target=1.0
    )
    lo, hi = res["lole_ci"]
    assert lo <= 0.1 * H <= hi
    assert hi > lo


def test_a_backup_unit_able_to_carry_the_pocket_leaves_only_the_joint_outage():
    units = (
        CoptUnit(name="hub_gen", capacity_mw=100.0, q=0.0, mttr_hours=10.0),
        CoptUnit(name="it_genset", capacity_mw=10.0, q=0.2, mttr_hours=10.0),
    )
    lole, _ = simulate(
        _inputs(units=units, pockets=(_pocket(units=("it_genset",)),)),
        draws=DRAWS,
        seed=11,
    )
    _within(lole, 0.1 * 0.2 * H)


def test_a_backup_smaller_than_the_load_does_not_carry_it():
    units = (
        CoptUnit(name="hub_gen", capacity_mw=100.0, q=0.0, mttr_hours=10.0),
        CoptUnit(name="it_genset", capacity_mw=3.0, q=0.0, mttr_hours=10.0),
    )
    lole, eue = simulate(
        _inputs(units=units, pockets=(_pocket(units=("it_genset",)),)),
        draws=DRAWS,
        seed=11,
    )
    _within(lole, 0.1 * H)
    _within(eue, 0.1 * H * 2.0)  # 5 MW load − 3 MW genset


def test_a_pocket_battery_rides_through_the_start_of_each_outage():
    # 5 MW / 10 MWh: two hours of the 5 MW load. Outages start at
    # π_up · p_fail = 0.9 / 90 per hour and last a geometric number of hours
    # (repair 1/10 per hour), so each is short E[max(D − 2, 0)] = 0.9² / 0.1.
    # The hub's surplus recharges it while the feeder is in.
    store = StorageSpec(
        name="ups", p_nom_mw=5.0, e_nom_mwh=10.0, eff_store=1.0, eff_dispatch=1.0
    )
    lole, _ = simulate(
        _inputs(storage=(store,), pockets=(_pocket(stores=("ups",)),)),
        draws=DRAWS,
        seed=5,
    )
    expected = H * (0.9 / 90.0) * (0.9**2 / 0.1)
    m, sem = _mean_sem(lole)
    assert abs(m - expected) <= 1.96 * sem + 0.02 * expected, (m, sem, expected)
    assert m < 0.1 * H


def test_a_pocket_battery_does_not_serve_the_hub_while_the_pocket_is_cut_off():
    # The hub is 2 MW short every hour; the pocket's battery would cover it
    # but is behind the cut-off feeder whenever that is out.
    store = StorageSpec(
        name="ups", p_nom_mw=5.0, e_nom_mwh=1e9, eff_store=1.0, eff_dispatch=1.0
    )
    units = (CoptUnit(name="hub_gen", capacity_mw=8.0, q=0.0, mttr_hours=10.0),)
    lole, _ = simulate(
        _inputs(
            units=units,
            storage=(store,),
            residual=10.0,
            pockets=(_pocket(load=1.0, stores=("ups",)),),
        ),
        draws=DRAWS,
        seed=5,
    )
    # Connected: 8 MW + battery carry 10. Cut off: hub needs 9 MW from 8 MW.
    _within(lole, 0.1 * H)


def test_two_pockets_count_as_one_union_of_shortfall_hours():
    lole, _ = simulate(
        _inputs(pockets=(_pocket("a"), _pocket("b"))), draws=DRAWS, seed=9
    )
    _within(lole, (1.0 - 0.9**2) * H)


def test_the_units_draws_do_not_move_when_a_pocket_is_added():
    # Common random numbers (ELCC): a never-failing feeder changes nothing.
    units = (
        CoptUnit(name="g1", capacity_mw=6.0, q=0.1, mttr_hours=12.0),
        CoptUnit(name="g2", capacity_mw=6.0, q=0.1, mttr_hours=12.0),
    )
    store = StorageSpec(
        name="b", p_nom_mw=2.0, e_nom_mwh=4.0, eff_store=0.9, eff_dispatch=0.9
    )
    base = simulate(_inputs(units=units, storage=(store,)), draws=64, seed=1)
    with_p = simulate(
        _inputs(
            units=units, storage=(store,), pockets=(_pocket(q=0.0, units=("g2",)),)
        ),
        draws=64,
        seed=1,
    )
    np.testing.assert_array_equal(base[0], with_p[0])
    np.testing.assert_array_equal(base[1], with_p[1])


@pytest.mark.parametrize("q", [0.05, 0.2])
def test_a_feeder_chain_runs_at_its_stationary_unavailability(q):
    lole, _ = simulate(_inputs(pockets=(_pocket(q=q, mttr=6.0),)), draws=DRAWS, seed=21)
    _within(lole, q * H)


def test_pocket_hours_and_energy_follow_the_snapshot_weights():
    # review-gk: an energy sum needs non-unit snapshot weightings. Each
    # modelled hour stands for 3 h: E[LOLE] = q · 3H, E[EUE] = q · 3H · 5 MW.
    inputs = _inputs(pockets=(_pocket(),))
    inputs = MCInputs(**{**inputs.__dict__, "weights": np.full(H, 3.0)})
    lole, eue = simulate(inputs, draws=DRAWS, seed=7)
    _within(lole, 0.1 * 3 * H)
    _within(eue, 0.1 * 3 * H * 5.0)
