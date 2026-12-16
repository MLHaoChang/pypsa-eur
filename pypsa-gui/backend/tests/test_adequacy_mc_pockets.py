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


def test_a_cut_off_pockets_units_leave_the_hub():
    # Connected, the hub's 8 MW and the pocket's 3 MW carry the 10 MW site
    # (1 MW of it the pocket's). Cut off, the pocket keeps its 3 MW, and
    # the hub is 1 MW short: a shortfall every hour the feeder is out.
    units = (
        CoptUnit(name="hub_gen", capacity_mw=8.0, q=0.0, mttr_hours=10.0),
        CoptUnit(name="it_genset", capacity_mw=3.0, q=0.0, mttr_hours=10.0),
    )
    lole, eue = simulate(
        _inputs(
            units=units,
            residual=10.0,
            pockets=(_pocket(load=1.0, units=("it_genset",)),),
        ),
        draws=DRAWS,
        seed=13,
    )
    _within(lole, 0.1 * H)
    _within(eue, 0.1 * H * 1.0)


def test_a_pocket_store_built_in_a_later_period_serves_it_only_then():
    # Two periods; the pocket's battery exists only in the second, the hub's
    # in both (Phase 12d series), big enough to carry the pocket if a row
    # were mapped to the wrong store. The pocket rows must follow the stores the
    # block keeps, so the first period is the bare bus.
    half = H // 2
    series = np.r_[np.zeros(half), np.full(H - half, 5.0)]
    pocket_store = StorageSpec(
        name="ups",
        p_nom_mw=5.0,
        e_nom_mwh=1e9,
        eff_store=1.0,
        eff_dispatch=1.0,
        capacity_series=series,
    )
    hub_store = StorageSpec(
        name="hub_b", p_nom_mw=5.0, e_nom_mwh=1e9, eff_store=1.0, eff_dispatch=1.0
    )
    base = _inputs(
        storage=(pocket_store, hub_store), pockets=(_pocket(stores=("ups",)),)
    )
    inputs = MCInputs(
        **{**base.__dict__, "periods": (("P1", 0, half), ("P2", half, H))}
    )
    from services.adequacy.mc import _simulate_blocks

    out = _simulate_blocks(inputs, draws=DRAWS, seed=17)
    _within(out["P1"][0], 0.1 * half)
    assert float(out["P2"][0].mean()) == pytest.approx(0.0, abs=1e-9)


def _zonal(*, pockets, storage=(), pocket_units=(), residual=10.0):
    # The two-area kernel with one area whose grid is unsampled: its import
    # Link (8 MW, never failing) sees unbounded surplus. Weights of 2.
    from services.adequacy.mc_zonal import GridArea, ZonalInputs

    units = (
        CoptUnit(name="link:imp", capacity_mw=8.0, q=0.0, mttr_hours=10.0),
        *pocket_units,
    )
    hub = MCInputs(
        **{
            **_inputs(
                units=units, storage=storage, pockets=pockets, residual=residual
            ).__dict__,
            "weights": np.full(H, 2.0),
        }
    )
    return ZonalInputs(
        hub=hub,
        areas=(
            GridArea(
                grid=None,
                import_idx=(0,),
                firm_import_mw=np.zeros(H),
                delivery_ratio=np.ones(H),
            ),
        ),
    )


def _zonal_lole_eue(z, seed):
    from services.adequacy.mc_zonal import simulate_zonal_blocks

    out = simulate_zonal_blocks(z, draws=DRAWS, seed=seed)
    return (sum(v[0] for v in out.values()), sum(v[1] for v in out.values()))


def test_the_two_area_kernel_takes_a_cut_off_pocket_out_of_the_hub():
    # As in the single-area case: import 8 MW + the pocket's 3 MW carry the
    # 10 MW site; cut off, the hub is 1 MW short (2 h per modelled hour).
    genset = CoptUnit(name="it_genset", capacity_mw=3.0, q=0.0, mttr_hours=10.0)
    lole, eue = _zonal_lole_eue(
        _zonal(
            pockets=(_pocket(load=1.0, units=("it_genset",)),), pocket_units=(genset,)
        ),
        seed=13,
    )
    _within(lole, 0.1 * 2 * H)
    _within(eue, 0.1 * 2 * H * 1.0)


def test_the_two_area_kernel_rides_a_pocket_through_on_its_battery():
    # The single-area battery oracle, through the two-area hour loop: the
    # import's surplus recharges the pocket's 2 h battery while connected.
    store = StorageSpec(
        name="ups", p_nom_mw=5.0, e_nom_mwh=10.0, eff_store=1.0, eff_dispatch=1.0
    )
    lole, eue = _zonal_lole_eue(
        _zonal(pockets=(_pocket(stores=("ups",)),), residual=6.0, storage=(store,)),
        seed=5,
    )
    expected = 2 * H * (0.9 / 90.0) * (0.9**2 / 0.1)
    m, sem = _mean_sem(lole)
    assert abs(m - expected) <= 1.96 * sem + 0.02 * expected, (m, sem, expected)
    m_e, sem_e = _mean_sem(eue)
    assert abs(m_e - 5.0 * expected) <= 1.96 * sem_e + 0.02 * 5.0 * expected
