"""
DC COH 28: GK A's pocket conditions on the two-area kernel
(``mc_zonal.simulate_zonal_blocks``), Z1–Z4 and B3–B5.

Exact oracles fix the cut-off path (``mc._pocket_cuts``, which the zonal
kernel reaches through ``mc._PocketRun.sample``) so one islanded hour is
checked by hand. The hub's import is a never-failing Link; where an area
grid is sampled its numbers are chosen so the hand arithmetic holds in
every draw.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest

from services.adequacy import mc, mc_zonal
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec
from services.adequacy.mc_zonal import (
    CommonMode,
    GridArea,
    ZonalInputs,
    simulate_zonal_blocks,
    zonal_mc_adequacy,
)

H = 12
DRAWS = 2


def _unit(name, mw, q=0.0, mttr=10.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _store(name, p, e, eff_s=1.0, eff_d=1.0):
    return StorageSpec(
        name=name, p_nom_mw=p, e_nom_mwh=e, eff_store=eff_s, eff_dispatch=eff_d
    )


def _pocket(name="it", *, load=1.0, units=(), stores=(), q=0.1, h=H):
    return PocketSpec(
        name=name,
        feeders=((f"{name}_f", q, 10.0),),
        load=np.full(h, float(load)) if np.ndim(load) == 0 else np.asarray(load),
        units=tuple(units),
        stores=tuple(stores),
    )


def _series(x, h):
    r = np.asarray(x, dtype=float)
    return np.full(h, r) if r.ndim == 0 else r


def _mc(units, residual, *, pockets=(), storage=(), h=H, weights=None):
    w = np.ones(h) if weights is None else _series(weights, h)
    return MCInputs(
        units=tuple(units),
        residual=_series(residual, h),
        weights=w,
        periods=(("ALL", 0, h),),
        storage=tuple(storage),
        nyears=float(w.sum()) / 8760.0,
        pockets=tuple(pockets),
    )


def _zonal(
    hub_units,
    residual,
    *,
    link_mw=100.0,
    link_q=0.0,
    pockets=(),
    storage=(),
    grid=None,
    h=H,
    weights=None,
    common_mode=(),
):
    """The hub with its import Link at position 0, behind one area."""
    hub = _mc(
        (_unit("link:imp", link_mw, q=link_q), *hub_units),
        residual,
        pockets=pockets,
        storage=storage,
        h=h,
        weights=weights,
    )
    area = GridArea(
        grid=grid,
        import_idx=(0,),
        firm_import_mw=np.zeros(h),
        delivery_ratio=np.ones(h),
        common_mode=tuple(common_mode),
    )
    return ZonalInputs(hub=hub, areas=(area,))


@pytest.fixture
def cut_hours(monkeypatch):
    """Fix every pocket's cut-off path to the given hours, in every draw."""

    def fix(hours):
        def fake(pockets, h, draws, seed, blocks):
            cut = np.zeros((h, draws), dtype=bool)
            cut[list(hours)] = True
            return [cut.copy() for _ in pockets]

        monkeypatch.setattr(mc, "_pocket_cuts", fake)

    return fix


def _per_draw(z, **kw):
    out = simulate_zonal_blocks(z, draws=DRAWS, seed=0, **kw)
    lole = sum(v[0] for v in out.values())
    eue = sum(v[1] for v in out.values())
    assert np.all(lole == lole[0]) and np.all(eue == eue[0])
    return float(lole[0]), float(eue[0])


def _same(a, b):
    assert a.keys() == b.keys()
    for k in a:
        for x, y in zip(a[k], b[k]):
            np.testing.assert_array_equal(x, y)


# ── Z1: area support never reaches a cut-off pocket ────────────────────


def test_z1_area_support_does_not_cover_a_cut_off_pocket(cut_hours):
    # Hub 50 MW + pocket 30 MW (its own unit 10 MW). The Link (1000 MW) is
    # far above any need; the grid's 100 MW against its 60 MW load leaves
    # 40 MW to import, and its store (500 MW, 1e6 MWh) can send the rest
    # through the 960 MW of headroom. Connected: 80 − (10 + 40) = 30 MW from
    # grid storage. Cut off (hours 0–2): the hub needs 50 − 40 = 10 MW from
    # grid storage, and the pocket is 30 − 10 = 20 MW short, which no area
    # support may cover: 3 h, 60 MWh.
    cut_hours(range(3))
    grid = _mc((_unit("grid_gen", 100.0),), 60.0, storage=(_store("gs", 500.0, 1e6),))
    z = _zonal(
        (_unit("g", 10.0),),
        80.0,
        link_mw=1000.0,
        pockets=(_pocket(load=30.0, units=("g",)),),
        grid=grid,
    )
    trace: dict = {}
    assert _per_draw(z, trace=trace) == (3.0, 60.0)
    # The support went to the hub's deficit alone, after the split:
    # (9 h × 30 + 3 h × 10) MWh in each of the two draws.
    assert trace["areas"][0]["support_mwh"] == pytest.approx(2 * (9 * 30.0 + 3 * 10.0))


def test_z1_the_link_import_does_not_reach_a_cut_off_pocket(cut_hours):
    # No grid storage, an unsampled grid: the 1000 MW Link carries the hub
    # (50 MW) but not the islanded pocket (20 MW short, 3 h).
    cut_hours(range(3))
    z = _zonal(
        (_unit("g", 10.0),),
        80.0,
        link_mw=1000.0,
        pockets=(_pocket(load=30.0, units=("g",)),),
    )
    assert _per_draw(z) == (3.0, 60.0)


# ── Z2: the two kernels agree on a fixture both can run ─────────────────

ZH = 2000


def _parity(link_q):
    pocket = PocketSpec(
        name="it",
        feeders=(("it_f", 0.1, 10.0),),
        load=np.full(ZH, 6.0),
        units=("it_gen",),
        stores=("ups",),
    )
    return _zonal(
        (_unit("h1", 20.0, q=0.1), _unit("it_gen", 4.0, q=0.2)),
        25.0 + 3.0 * np.sin(np.arange(ZH) / 9.0),
        link_mw=12.0,
        link_q=link_q,
        pockets=(pocket,),
        storage=(_store("ups", 3.0, 6.0, 0.9, 0.9), _store("bat", 5.0, 10.0)),
        h=ZH,
        weights=2.0,
    )


@pytest.mark.parametrize("link_q", [0.0, 0.05])
def test_z2_zonal_with_an_unsampled_grid_is_bit_identical_to_single_area(link_q):
    # Both kernels draw the pocket stream from the same SeedSequence (the
    # zonal ``_fresh(ss)`` equals the single-area seed), the units from the
    # same positional substreams, and sum in the same order: exact.
    z = _parity(link_q)
    zon = simulate_zonal_blocks(z, draws=64, seed=21)
    one = mc._simulate_blocks(z.hub, draws=64, seed=21)
    assert float(zon["ALL"][0].sum()) > 0.0
    _same(zon, one)
    # The same through mc_adequacy's batches (child sequences).
    r1 = zonal_mc_adequacy(z, draws=64, seed=3, batch=32, cov_target=1.0, max_draws=64)
    r2 = mc.mc_adequacy(z.hub, draws=64, seed=3, batch=32, cov_target=1.0, max_draws=64)
    assert r1 == r2


# ── Z3: the pocket stream is not an area's, and moves no area draw ─────


def test_z3_the_pocket_stream_key_is_distinct_from_every_area_and_link_key():
    p = mc._POCKET_STREAM_KEY
    # Grid keys GRID − k and common-mode keys CM − j, for any realistic
    # area / event count (2²⁰ each), and unit positions below 2²⁰.
    assert not (mc_zonal.CM_STREAM_KEY - 2**20 < p <= mc_zonal.GRID_STREAM_KEY)
    assert p >= 2**20
    assert p not in {mc_zonal.GRID_STREAM_KEY, mc_zonal.CM_STREAM_KEY}


def _z3_fixture(pockets):
    h = 400
    grid = _mc(
        (_unit("g1", 60.0, q=0.1), _unit("g2", 40.0, q=0.05)),
        70.0,
        h=h,
    )
    return _zonal(
        (_unit("h1", 20.0, q=0.08), _unit("it_gen", 5.0, q=0.1)),
        45.0,
        link_mw=30.0,
        link_q=0.05,
        pockets=pockets,
        grid=grid,
        h=h,
        common_mode=(CommonMode(link="link:imp", q=0.02, mttr_hours=6.0, stream=0),),
    )


def test_z3_area_and_link_draws_are_identical_with_and_without_pockets(monkeypatch):
    seen = []
    init = mc_zonal._AreaState.__init__

    def spy(self, *a, **k):
        init(self, *a, **k)
        seen.append((self.link_t.copy(), self.grid_t.copy(), self.cm_up.copy()))

    monkeypatch.setattr(mc_zonal._AreaState, "__init__", spy)
    offers = []
    offer = mc_zonal._AreaState.offer

    def spy_offer(self, h):
        o, i = offer(self, h)
        offers.append((o.copy(), i.copy()))
        return o, i

    monkeypatch.setattr(mc_zonal._AreaState, "offer", spy_offer)
    pocket = PocketSpec(
        name="it",
        feeders=(("it_f", 0.2, 10.0),),
        load=np.full(400, 8.0),
        units=("it_gen",),
    )
    without = simulate_zonal_blocks(_z3_fixture(()), draws=32, seed=8)
    n = len(offers)
    with_p = simulate_zonal_blocks(_z3_fixture((pocket,)), draws=32, seed=8)
    for x, y in zip(seen[0], seen[1]):
        np.testing.assert_array_equal(x, y)
    # No grid storage: each hour's offer is the area's own draws alone.
    for (o1, i1), (o2, i2) in zip(offers[:n], offers[n:]):
        np.testing.assert_array_equal(o1, o2)
        np.testing.assert_array_equal(i1, i2)
    assert len(offers) == 2 * n
    # The pocket does change the hub's result, so the fixture is live.
    assert not np.array_equal(without["ALL"][0], with_p["ALL"][0])


# ── Z4 / S1–S3: one SoC update, no charge across a cut, ride-through ───


def _ride(cut_hours, residual, cut, *, e_nom=10.0):
    # Pocket load 2.5 MW, its store 5 MW / e_nom MWh at η_dispatch 0.5 (so
    # 10 MWh carry it 2 h); the hub's 100 MW import sits idle beside it.
    cut_hours(cut)
    z = _zonal(
        (),
        residual,
        pockets=(_pocket(load=2.5, stores=("ups",)),),
        storage=(_store("ups", 5.0, e_nom, 1.0, 0.5),),
    )
    return _per_draw(z)


def test_s2_a_pocket_store_carries_its_energy_and_the_import_does_not_recharge_it(
    cut_hours,
):
    # Cut for 5 h: 10 MWh × 0.5 = 5 MWh cover 2 h; 3 h short, 7.5 MWh.
    assert _ride(cut_hours, 2.5, range(2, 7)) == (3.0, 7.5)


def test_s3_a_store_drained_by_the_hub_before_the_cut_covers_less(cut_hours):
    # Hour 1 the hub is 2.5 MW short past the import (102.5 vs 100) and the
    # store covers it (5 MWh of SoC); the cut from hour 2 then finds 5 MWh:
    # 1 h covered, 4 h short, 10 MWh.
    residual = np.r_[2.5, 102.5, np.full(H - 2, 2.5)]
    assert _ride(cut_hours, residual, range(2, 7)) == (4.0, 10.0)


def test_s3_a_store_recharges_only_once_the_feeder_is_back(cut_hours):
    assert _ride(cut_hours, 2.5, [2, 3, 6, 7]) == (0.0, 0.0)


def test_s1_a_hub_store_is_not_moved_by_the_pockets_pass(cut_hours):
    # The hub's store starts empty; the hub is exactly balanced by the
    # import (10 MW) while the pocket (5 MW unit, 1 MW load) is cut off
    # with 4 MW to spare. That surplus is behind the open feeder: the
    # pocket's pass must not charge the hub's store. Last hour, connected,
    # the site is 1 MW short (16 vs 10 + 5) and the store is still empty.
    cut_hours(range(H - 1))
    z = _zonal(
        (_unit("g", 5.0),),
        np.r_[np.full(H - 1, 11.0), 16.0],
        link_mw=10.0,
        pockets=(_pocket(load=1.0, units=("g",)),),
        storage=(_store("bat", 5.0, 10.0),),
    )
    assert _per_draw(z, initial_soc_frac=0.0) == (1.0, 1.0)


# ── S4: no pocket ever cut is byte-identical to no pocket ──────────────


def test_s4_a_pocket_whose_feeder_never_fails_changes_nothing():
    z = _z3_fixture(())
    grid = dataclasses.replace(
        z.areas[0].grid, storage=(_store("gs", 15.0, 60.0, 0.9, 0.9),)
    )
    hub = dataclasses.replace(
        z.hub, storage=(_store("hub_bat", 10.0, 30.0, 0.95, 0.95),)
    )
    base = ZonalInputs(hub=hub, areas=(dataclasses.replace(z.areas[0], grid=grid),))
    never = PocketSpec(
        name="it",
        feeders=(("it_f", 0.0, 10.0),),
        load=np.full(400, 3.0),
        units=("it_gen",),
        stores=("hub_bat",),
    )
    with_p = ZonalInputs(
        hub=dataclasses.replace(hub, pockets=(never,)), areas=base.areas
    )
    t1, t2 = {}, {}
    _same(
        simulate_zonal_blocks(base, draws=32, seed=4, trace=t1),
        simulate_zonal_blocks(with_p, draws=32, seed=4, trace=t2),
    )
    assert t1 == t2


# ── S5: a zero-power pocket battery gives no gain; a real one rides ────


def test_s5_a_zero_power_pocket_battery_changes_nothing():
    pocket = PocketSpec(
        name="it", feeders=(("it_f", 0.1, 10.0),), load=np.full(400, 1.0)
    )
    z = _zonal((), 5.0, link_mw=6.0, link_q=0.2, pockets=(pocket,), h=400)
    with0 = _zonal(
        (),
        5.0,
        link_mw=6.0,
        link_q=0.2,
        pockets=(dataclasses.replace(pocket, stores=("ups0",)),),
        storage=(_store("ups0", 0.0, 0.0),),
        h=400,
    )
    a = simulate_zonal_blocks(z, draws=32, seed=1)
    assert float(a["ALL"][0].sum()) > 0.0
    _same(a, simulate_zonal_blocks(with0, draws=32, seed=1))


def test_s5_a_pocket_battery_lowers_the_lole_by_riding_through(cut_hours):
    cut_hours([2, 3])
    pocket = _pocket(load=1.0, stores=("ups",))
    with_it = _zonal(
        (), 1.0, link_mw=10.0, pockets=(pocket,), storage=(_store("ups", 1.0, 1.0),)
    )
    without = _zonal(
        (), 1.0, link_mw=10.0, pockets=(dataclasses.replace(pocket, stores=()),)
    )
    assert (_per_draw(with_it)[0], _per_draw(without)[0]) == (1.0, 2.0)


# ── B3: a reliable sampled pocket is never a pass unseen ──────


def test_b3_a_reliable_pocket_is_not_a_pass_on_draws_that_never_saw_its_outage():
    """The feeder is out 0.00876 h a year, over the goal of 0.001 h; hardly a draw holds that."""
    from services.adequacy.enough_draws import draw_plan

    pocket = PocketSpec(
        name="it", feeders=(("it_f", 1e-6, 8.0),), load=np.full(168, 10.0)
    )
    z = _zonal((), 50.0, link_mw=500.0, pockets=(pocket,), h=168, weights=8760.0 / 168)

    def simulate(hub, areas, **kw):
        return zonal_mc_adequacy(dataclasses.replace(z, hub=hub, areas=areas), **kw)

    def judged(goal_h):
        return draw_plan(simulate, z.hub, goal_h, areas=z.areas, seed=2, limit=1000)

    res = judged(1e-3)
    assert res["lole_hours"] == 0.0 and res["goal"]["verdict"] == "not_confident"
    # Drawn itself, at its own rate: enough of its outages take far more than the 1,000 draws there are.
    assert res["goal"]["settle_draws"] > 1000
    assert res["lole_ci"][1] >= 1e-6 * 8760.0
    # A goal clearly over the feeder's hours and one full step in a draw is met.
    assert judged(1.0)["goal"]["verdict"] == "pass"


# ── B4: an hour both sides are short counts once, energy summed ────────


def test_b4_an_hour_the_hub_and_the_pocket_are_short_counts_once(cut_hours):
    # Import 6 MW, pocket 1 MW of 3 MW load, 10 MW site in hour 5: cut off,
    # the hub is 1 MW short (7 vs 6) and the pocket 2 MW: one hour, 3 MWh.
    cut_hours([5])
    z = _zonal(
        (_unit("g", 1.0),),
        np.r_[np.full(5, 7.0), 10.0, np.full(6, 7.0)],
        link_mw=6.0,
        pockets=(_pocket(load=3.0, units=("g",)),),
    )
    assert _per_draw(z) == (1.0, 3.0)


# ── B5: no sampled pocket → the whole result of master 298c73bf ────────

GH = 96


def _golden_zonal():
    # Copied verbatim into the generator run on master 298c73bf.
    h = np.arange(GH, dtype=float)
    weights = 1.0 + 0.5 * (np.arange(GH) % 3)
    hub = MCInputs(
        units=(
            CoptUnit(name="link:imp", capacity_mw=30.0, q=0.05, mttr_hours=12.0),
            CoptUnit(name="h1", capacity_mw=20.0, q=0.08, mttr_hours=10.0),
            CoptUnit(name="h2", capacity_mw=15.0, q=0.1, mttr_hours=8.0),
        ),
        residual=40.0 + 15.0 * np.sin(h / 7.0),
        weights=weights,
        periods=(("P1", 0, GH // 2), ("P2", GH // 2, GH)),
        storage=(
            StorageSpec(
                name="hub_bat",
                p_nom_mw=10.0,
                e_nom_mwh=30.0,
                eff_store=0.95,
                eff_dispatch=0.95,
            ),
        ),
        nyears=float(weights.sum()) / 8760.0,
    )
    grid = MCInputs(
        units=(
            CoptUnit(name="g1", capacity_mw=60.0, q=0.1, mttr_hours=20.0),
            CoptUnit(name="g2", capacity_mw=40.0, q=0.05, mttr_hours=15.0),
        ),
        residual=70.0 + 10.0 * np.cos(h / 5.0),
        weights=weights,
        periods=hub.periods,
        storage=(
            StorageSpec(
                name="gs",
                p_nom_mw=15.0,
                e_nom_mwh=60.0,
                eff_store=0.9,
                eff_dispatch=0.9,
            ),
        ),
        nyears=hub.nyears,
    )
    area = GridArea(
        grid=grid,
        import_idx=(0,),
        firm_import_mw=np.zeros(GH),
        delivery_ratio=np.full(GH, 0.98),
        stream=0,
        common_mode=(CommonMode(link="link:imp", q=0.02, mttr_hours=6.0, stream=0),),
    )
    return ZonalInputs(hub=hub, areas=(area,))


def test_b5_the_zonal_result_without_pockets_is_masters_whole_dict(monkeypatch):
    # GK A B5: blocks, trace and the mc_adequacy payload, pinned from master
    # 298c73bf (the generator ran this fixture there). E4-02 pinned the file
    # again: float64 sums move EUE figures by under 1e-4 MWh and no hour.
    golden = json.loads(
        (
            Path(__file__).parent / "fixtures" / "dc_coh_28_zonal_no_pocket.json"
        ).read_text()
    )
    # Its hours stand for 1.5 each: E4-35's run-up is left out, all else holds.
    monkeypatch.setattr(mc_zonal, "run_up_plan", lambda *_a, **_k: None)
    z = _golden_zonal()
    trace: dict = {}
    blocks = simulate_zonal_blocks(z, draws=64, seed=11, trace=trace)
    res = zonal_mc_adequacy(
        z, draws=64, seed=11, batch=32, cov_target=1.0, max_draws=64
    )
    got = json.loads(
        json.dumps(
            {
                "blocks": {
                    k: {"lole": v[0].tolist(), "eue": v[1].tolist()}
                    for k, v in blocks.items()
                },
                "trace": trace,
                "mc": res,
            },
            default=str,
        )
    )
    # E4-11 only adds what a verdict on one period needs, beside the pinned figures.
    for period in got["mc"]["by_period"].values():
        assert {k: period.pop(k) for k in ("years", "event_h", "resolution_floor_h")}
    assert got == golden
