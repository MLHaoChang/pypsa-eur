"""
DC COH 29b: a sampled must-stay-on pocket whose Monte Carlo draws hold no
outage reads 0 with [0, 0], which is not a resolved 0. The MC counts, per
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
import pytest

from services.adequacy import critical_feeders as cf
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
    res = mc_adequacy(inputs, draws=20, seed=2, cov_target=0.0, max_draws=50,
                      batch=10)
    assert res["n_samples"] == 50
    seq, want = np.random.SeedSequence(2), {}
    for size in (20, 10, 10, 10):
        _simulate_blocks(inputs, draws=size, seed=seq.spawn(1)[0],
                         pocket_drawn=want)
    assert res["pocket_cut_cells_drawn"] == want
    assert want["it"] > 0


def test_a_pocket_needs_every_feeder_out_to_count():
    res = mc_adequacy(
        _inputs(pockets=(_pocket(qs=(0.5, 0.0)),)), draws=DRAWS, seed=3
    )
    assert res["pocket_cut_cells_drawn"] == {"it": 0}


def test_a_result_without_pockets_has_no_new_key():
    # GK A C4: a pocket-free result has exactly master's keys.
    assert sorted(mc_adequacy(_inputs(), draws=DRAWS, seed=4)) == [
        "by_period", "converged", "eue_ci", "eue_mwh", "event_h",
        "horizon_years", "lole_ci", "lole_hours", "n_samples",
        "resolution_floor_h", "time_basis", "warning",
    ]


def test_a_block_function_stand_in_gets_no_sink_and_no_key():
    # GK A C4: a ``blocks_fn`` that does not say ``counts_pockets`` is called
    # exactly as before (it would refuse an unknown keyword).
    inputs = _inputs(pockets=(_pocket(qs=(0.3,)),))
    seen = []

    def stand_in(inp, *, draws, seed):
        seen.append(draws)
        return _simulate_blocks(inp, draws=draws, seed=seed)

    res = mc_adequacy(inputs, draws=DRAWS, seed=5, cov_target=1.0,
                      blocks_fn=stand_in)
    assert seen and "pocket_cut_cells_drawn" not in res


def test_the_draws_are_masters_bit_for_bit():
    # GK A C4: master 53df00f9 gives exactly these on this pocket fixture.
    res = mc_adequacy(_inputs(pockets=(_pocket(qs=(0.3,)),)), draws=50, seed=5,
                      cov_target=1.0)
    assert res["lole_hours"] == 185.7
    assert list(res["lole_ci"]) == [172.28040298667653, 199.11959701332344]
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


# ── the certification's bound ─────────────────────────────────────────────


def _sampled(u=0.005**2, load=None, buses=("crit",), feeders=("f1", "f2")):
    p = cf.Pocket(
        list(buses), list(feeders), u, np.full(8760, 1.0) if load is None else load
    )
    p.sampled = True
    return p


def _rows(p):
    return [
        {"name": f, "model": cf.SAMPLED, "buses": list(p.buses), "lole_h": None}
        for f in p.feeders
    ]


def _res(drawn, *, ci=(0.0, 0.0), by_period=None):
    out = {"lole_hours": 0.0, "lole_ci": list(ci), "eue_mwh": 0.0}
    if drawn is not None:
        out["pocket_cut_cells_drawn"] = drawn
    if by_period is not None:
        out["by_period"] = by_period
    return out


def test_an_undrawn_pocket_carries_its_closed_form_on_the_upper_end():
    p = _sampled()
    rows = _rows(p)
    out = cf.bound_undrawn(
        _res({"crit": 0}), [p], rows, weights=np.ones(8760), periods=(), years=1.0
    )
    assert out["lole_hours"] == 0.0  # the estimate stays the MC's
    assert out["lole_ci"] == pytest.approx([0.0, 0.219])
    assert out["undrawn_pocket_bound_h"] == pytest.approx(0.219)
    for r in rows:
        assert r["method"] == "sampled; closed-form bound where no outage was drawn"
        assert r["lole_h"] is None  # GK A C2: never assigned
        assert r["lole_ci_h"] == pytest.approx([0.0, 0.219])


def test_a_hub_estimate_above_zero_stays_the_mcs():
    # GK A C2: the pocket drew no cut, the hub did fall short: the estimate
    # and the lower end are the MC's, only the upper end rises.
    p = _sampled(u=0.01)
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(3.0, 7.0)) | {"lole_hours": 5.0}, [p], _rows(p),
        weights=np.ones(8760), periods=(), years=1.0,
    )
    assert out["lole_hours"] == 5.0
    assert out["lole_ci"] == pytest.approx([3.0, 7.0 + 87.6])


def test_the_bound_is_per_year_on_the_rows_and_per_horizon_on_the_interval():
    p = _sampled(u=0.01, load=np.full(2 * 8760, 1.0))
    rows = _rows(p)
    out = cf.bound_undrawn(
        _res({"crit": 0}), [p], rows, weights=np.ones(2 * 8760), periods=(),
        years=2.0,
    )
    assert out["lole_ci"][1] == pytest.approx(175.2)
    assert rows[0]["lole_ci_h"][1] == pytest.approx(87.6)


def test_a_drawn_outage_leaves_the_interval_the_mcs():
    p = _sampled()
    rows = _rows(p)
    res = _res({"crit": 3}, ci=(0.0, 0.1))
    out = cf.bound_undrawn(res, [p], rows, weights=np.ones(8760), periods=(), years=1.0)
    assert out is res
    assert [r["method"] for r in rows] == [cf.SAMPLED, cf.SAMPLED]
    assert rows[0]["lole_h"] is None and "lole_ci_h" not in rows[0]


def test_a_result_without_the_count_is_left_as_it_was():
    p = _sampled()
    rows = _rows(p)
    res = _res(None)
    assert cf.bound_undrawn(res, [p], rows, weights=np.ones(8760), periods=(),
                            years=1.0) is res
    assert "method" not in rows[0]


@pytest.mark.parametrize("sampled, bound", [(False, False), (True, True)])
def test_only_sampled_unbounded_pockets_are_bounded_here(sampled, bound):
    # Composed: ``compose`` adds its hours; bounded: ``bounded_verdict``.
    p = _sampled()
    p.sampled, p.bound = sampled, bound
    res = _res({"crit": 0})
    assert cf.bound_undrawn(res, [p], _rows(p), weights=np.ones(8760), periods=(),
                            years=1.0) is res


def test_the_bound_adds_to_the_hub_upper_end_by_boole():
    # GK A C1: hi + P, not the independence union.
    p = _sampled(u=0.1)
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(10.0, 20.0)), [p], _rows(p), weights=np.ones(8760),
        periods=(), years=1.0,
    )
    assert out["lole_ci"] == pytest.approx([10.0, 896.0])


def test_the_upper_end_never_exceeds_the_hours_there_are():
    p = _sampled(u=0.9)
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(0.0, 8000.0)), [p], _rows(p), weights=np.ones(8760),
        periods=(), years=1.0,
    )
    assert out["lole_ci"] == pytest.approx([0.0, 8760.0])


def test_each_period_adds_on_its_own_weights_and_the_total_is_their_sum():
    p = _sampled(u=0.01, load=np.ones(8760))
    w = np.concatenate([np.full(4380, 1.0), np.full(4380, 3.0)])
    by = {
        "a": {"lole_hours": 0.0, "lole_ci": [0.0, 0.0], "x": 1},
        "b": {"lole_hours": 0.0, "lole_ci": [0.0, 1.0]},
    }
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(0.0, 1.5), by_period=by), [p], _rows(p), weights=w,
        periods=(("a", 0, 4380), ("b", 4380, 8760)), years=1.0,
    )
    assert out["by_period"]["a"]["lole_ci"] == pytest.approx([0.0, 43.8])
    assert out["by_period"]["a"]["x"] == 1
    assert out["by_period"]["b"]["lole_ci"] == pytest.approx([0.0, 132.4])
    assert out["lole_ci"] == pytest.approx([0.0, 43.8 + 132.4])


def test_the_note_says_no_outage_was_drawn_only_then():
    p = _sampled()
    rows = _rows(p)
    assert "drew no hour" not in cf.certification_note(rows)
    cf.bound_undrawn(_res({"crit": 0}), [p], rows, weights=np.ones(8760),
                     periods=(), years=1.0)
    assert cf.certification_note(rows) == (
        "Must-stay-on feeders: sampled in the simulation for f1, f2. While "
        "every feeder of a must-stay-on bus is out, the bus runs on its own "
        "units and storage. Each feeder fails at its own outage rate and "
        "repair time. The bus's shortfall is part of the expected value and "
        "its confidence interval. The simulation drew no hour with f1 and f2 "
        "out together, so the upper end of the confidence interval uses their "
        "closed-form figure, 0.22 h/yr, which takes each feeder's outages as "
        "independent."
    )
