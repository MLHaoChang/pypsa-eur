"""
DC COH 29b, the MC's side: a sampled must-stay-on pocket whose Monte Carlo
draws hold no outage reads 0 with [0, 0], which is not a resolved 0. The MC counts, per
pocket, the (hour, draw) cells it drew cut off while the pocket had load;
where that count is 0 the certification carries the pocket's closed form
(Π q over its feeders, independent, over its loaded hours) on the upper end
of the interval and names the method.

Hand oracles: q = 0 never cuts a pocket off (count 0), nor does an unloaded
hour; across batches the count is the sum of each batch's own. Closed form:
u × Σ w over loaded hours.
"""

from __future__ import annotations

import numpy as np

from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, _simulate_blocks, mc_adequacy

H = 600
DRAWS = 50


def _inputs(*, pockets=(), weights=None, periods=None):
    return MCInputs(
        units=(CoptUnit(name="hub_gen", capacity_mw=100.0, q=0.0, mttr_hours=10.0),),
        residual=np.full(H, 10.0),
        weights=np.ones(H) if weights is None else weights,
        periods=periods or (("ALL", 0, H),),
        nyears=H / 8760.0,
        pockets=tuple(pockets),
    )


def _pocket(name="it", *, qs=(0.1,), load=None):
    return PocketSpec(
        name=name,
        feeders=tuple((f"{name}_f{i}", q, 10.0) for i, q in enumerate(qs)),
        load=np.full(H, 5.0) if load is None else load,
    )


# ── the MC's count ────────────────────────────────────────────────────────


def test_a_feeder_that_never_fails_draws_no_cut():
    res = mc_adequacy(_inputs(pockets=(_pocket(qs=(0.0,)),)), draws=DRAWS, seed=1)
    assert res["pocket_cut_cells_drawn"] == {"it": 0}
    assert res["lole_hours"] == 0.0 and list(res["lole_ci"]) == [0.0, 0.0]


def test_unloaded_hours_are_not_counted():
    load = np.zeros(H)
    res = mc_adequacy(
        _inputs(pockets=(_pocket(qs=(0.5,), load=load),)), draws=DRAWS, seed=2
    )
    assert res["pocket_cut_cells_drawn"] == {"it": 0}
    load[:100] = 5.0
    res = mc_adequacy(
        _inputs(pockets=(_pocket(qs=(0.5,), load=load),)), draws=DRAWS, seed=2
    )
    assert 0 < res["pocket_cut_cells_drawn"]["it"] <= 100 * res["n_samples"]


def test_the_count_sums_every_batch():
    # cov_target 0 forces batches up to max_draws; each batch's count is the
    # one its own block run gives on that batch's seed.
    inputs = _inputs(pockets=(_pocket(qs=(0.5,)),))
    res = mc_adequacy(inputs, draws=20, seed=2, cov_target=0.0, max_draws=50, batch=10)
    assert res["n_samples"] == 50
    seq, want = np.random.SeedSequence(2), {}
    for size in (20, 10, 10, 10):
        _simulate_blocks(inputs, draws=size, seed=seq.spawn(1)[0], pocket_drawn=want)
    assert res["pocket_cut_cells_drawn"] == want
    assert want["it"] > 0


def test_a_pocket_needs_every_feeder_out_to_count():
    res = mc_adequacy(_inputs(pockets=(_pocket(qs=(0.5, 0.0)),)), draws=DRAWS, seed=3)
    assert res["pocket_cut_cells_drawn"] == {"it": 0}


def test_a_result_without_pockets_has_no_new_key():
    # GK A C4: a pocket-free result has exactly master's keys, and since E4-04
    # where its range comes from.
    assert sorted(mc_adequacy(_inputs(), draws=DRAWS, seed=4)) == [
        "by_period",
        "converged",
        "eue_ci",
        "eue_mwh",
        "event_h",
        "horizon_years",
        "lole_ci",
        "lole_hours",
        "n_samples",
        "range_basis",
        "resolution_floor_h",
        "time_basis",
        "warning",
    ]


def test_a_block_function_stand_in_gets_no_sink_and_no_key():
    # GK A C4: a ``blocks_fn`` that does not say ``counts_pockets`` is called
    # exactly as before (it would refuse an unknown keyword).
    inputs = _inputs(pockets=(_pocket(qs=(0.3,)),))
    seen = []

    def stand_in(inp, *, draws, seed, storage_enabled=True):
        seen.append(draws)
        return _simulate_blocks(
            inp, draws=draws, seed=seed, storage_enabled=storage_enabled
        )

    res = mc_adequacy(inputs, draws=DRAWS, seed=5, cov_target=1.0, blocks_fn=stand_in)
    assert seen and "pocket_cut_cells_drawn" not in res


def test_the_draws_are_masters_bit_for_bit():
    # GK A C4: master 53df00f9 gives exactly these on this pocket fixture.
    res = mc_adequacy(
        _inputs(pockets=(_pocket(qs=(0.3,)),)), draws=50, seed=5, cov_target=1.0
    )
    assert res["lole_hours"] == 185.7
    # E4-04: the range is its own (test_adequacy_mc_range.py), around the mean.
    lo, hi = res["lole_ci"]
    assert 0.0 < lo < res["lole_hours"] <= hi
    assert res["eue_mwh"] == 928.5
    assert res["pocket_cut_cells_drawn"]["it"] > 0


def test_the_count_changes_no_draw():
    inputs = _inputs(pockets=(_pocket(qs=(0.3,)),))
    sink: dict = {}
    a = _simulate_blocks(inputs, draws=DRAWS, seed=5)
    b = _simulate_blocks(inputs, draws=DRAWS, seed=5, pocket_drawn=sink)
    for lab in a:
        np.testing.assert_array_equal(a[lab][0], b[lab][0])
        np.testing.assert_array_equal(a[lab][1], b[lab][1])
    assert sink["it"] > 0


def test_the_two_area_kernel_counts_its_pockets_too():
    from services.adequacy.mc_zonal import GridArea, ZonalInputs, zonal_mc_adequacy

    hub = MCInputs(
        units=(CoptUnit(name="link:imp", capacity_mw=20.0, q=0.0, mttr_hours=10.0),),
        residual=np.full(H, 10.0),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        nyears=H / 8760.0,
        pockets=(_pocket(qs=(0.5,)),),
    )
    z = ZonalInputs(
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
    res = zonal_mc_adequacy(z, draws=DRAWS, seed=6, cov_target=1.0)
    share = res["pocket_cut_cells_drawn"]["it"] / (H * res["n_samples"])
    assert 0.4 < share < 0.6
