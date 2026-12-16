"""
DC COH 28: GK A's conditions on the sampled pockets (C1–C5, S1–S5).

Exact oracles fix the cut-off path (``mc._pocket_cuts``) so the arithmetic of
one islanded hour is checked by hand: the hub loses the pocket's units and
sheds its load, a pocket surplus never helps the hub, a pocket store moves
once per hour and never charges from the hub across a cut.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from services.adequacy import elcc, mc
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec, simulate

H = 12
DRAWS = 2


def _unit(name, mw, q=0.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=10.0)


def _pocket(name="it", *, load=1.0, units=(), stores=(), q=0.1, h=H):
    return PocketSpec(
        name=name,
        feeders=((f"{name}_f", q, 10.0),),
        load=np.full(h, float(load)),
        units=tuple(units),
        stores=tuple(stores),
    )


def _inputs(units, residual, *, pockets=(), storage=(), h=H):
    r = np.asarray(residual, dtype=float)
    r = np.full(h, r) if r.ndim == 0 else r
    return MCInputs(
        units=tuple(units),
        residual=r,
        weights=np.ones(h),
        periods=(("ALL", 0, h),),
        storage=tuple(storage),
        nyears=h / 8760.0,
        pockets=tuple(pockets),
    )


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


def _per_draw(inputs):
    lole, eue = simulate(inputs, draws=DRAWS, seed=0)
    assert np.all(lole == lole[0]) and np.all(eue == eue[0])
    return float(lole[0]), float(eue[0])


# ── C2: the islanding arithmetic ────────────────────────────────────────


def test_a_pocket_surplus_never_helps_the_hub(cut_hours):
    # Hub 8 MW + pocket 5 MW against 10 MW (1 MW of it the pocket's). Cut
    # off in 3 hours: the hub is 1 MW short (8 vs 9), the pocket's 4 MW
    # surplus stays behind the open feeder.
    cut_hours(range(3))
    pocket = _pocket(load=1.0, units=("g",))
    lole, eue = _per_draw(
        _inputs((_unit("hub", 8.0), _unit("g", 5.0)), 10.0, pockets=(pocket,))
    )
    assert (lole, eue) == (3.0, 3.0)


def test_a_short_pocket_relieves_the_hub_by_the_same_amount(cut_hours):
    # Hub 7 MW + pocket 1 MW against 10 MW (3 MW the pocket's): connected the
    # site is 2 MW short; cut off the hub is whole (7 vs 7) and the pocket is
    # 2 MW short (1 vs 3). Every hour short, 2 MW each, either way.
    cut_hours(range(4))
    pocket = _pocket(load=3.0, units=("g",))
    lole, eue = _per_draw(
        _inputs((_unit("hub", 7.0), _unit("g", 1.0)), 10.0, pockets=(pocket,))
    )
    assert (lole, eue) == (12.0, 24.0)


def test_an_hour_both_are_short_counts_once_with_the_energy_summed(cut_hours):
    # Hub 6 MW, pocket 1 MW of 3 MW load, 10 MW site: cut off, the hub is
    # 1 MW short and the pocket 2 MW: one LOLE hour, 3 MWh.
    cut_hours([5])
    pocket = _pocket(load=3.0, units=("g",))
    lole, eue = _per_draw(
        _inputs(
            (_unit("hub", 6.0), _unit("g", 1.0)),
            np.r_[np.full(5, 7.0), 10.0, np.full(6, 7.0)],
            pockets=(pocket,),
        )
    )
    assert (lole, eue) == (1.0, 3.0)


# ── S1–S3: one SoC update, no charge across a cut, exact ride-through ───


def _ride(cut_hours, residual, cut, *, e_nom=10.0):
    # Pocket load 2.5 MW, its store 5 MW / e_nom MWh at η_dispatch 0.5 (so
    # 10 MWh carry it 2 h); the hub's own 100 MW sits idle beside it.
    cut_hours(cut)
    store = StorageSpec(
        name="ups", p_nom_mw=5.0, e_nom_mwh=e_nom, eff_store=1.0, eff_dispatch=0.5
    )
    hub_gen = _unit("hub", 100.0)
    pocket = _pocket(load=2.5, stores=("ups",))
    return _per_draw(_inputs((hub_gen,), residual, pockets=(pocket,), storage=(store,)))


def test_a_pocket_store_carries_exactly_its_energy_then_the_bus_is_short(cut_hours):
    # Cut for 5 h: 10 MWh × 0.5 = 5 MWh cover 2 h of 2.5 MW; 3 h short,
    # 7.5 MWh. The hub's 97.5 MW surplus in those hours must not recharge it.
    assert _ride(cut_hours, 2.5, range(2, 7)) == (3.0, 7.5)


def test_a_store_drained_by_the_hub_before_the_cut_covers_less(cut_hours):
    # Hour 1 the hub is 2.5 MW short and the store covers it (5 MWh of SoC);
    # the cut from hour 2 then finds 5 MWh: 1 h covered, 4 h short, 10 MWh.
    residual = np.r_[2.5, 102.5, np.full(H - 2, 2.5)]
    assert _ride(cut_hours, residual, range(2, 7)) == (4.0, 10.0)


def test_a_store_recharges_from_the_hub_only_once_the_feeder_is_back(cut_hours):
    # Two cuts, 2 h each, a 2 h gap between: the hub refills the store in
    # the gap, so both cuts are covered.
    assert _ride(cut_hours, 2.5, [2, 3, 6, 7], e_nom=10.0) == (0.0, 0.0)


# ── C1: streams ─────────────────────────────────────────────────────────


def _fleet():
    return (_unit("a", 6.0, q=0.1), _unit("b", 6.0, q=0.1))


def test_the_units_capacity_draws_are_identical_with_and_without_pockets():
    plain = mc.sample_capacity(_fleet(), 200, 16, np.random.SeedSequence(3))
    pockets = (_pocket(units=("b",), h=200),)
    cap_t, _ = mc._PocketRun.sample(
        pockets, _fleet(), 200, 16, np.random.SeedSequence(3)
    )
    np.testing.assert_array_equal(plain, np.ascontiguousarray(cap_t.T))


def test_a_pockets_outages_do_not_depend_on_the_other_pockets():
    a, b = _pocket("a", h=500), _pocket("b", h=500)
    ab = mc._pocket_cuts((a, b), 500, 32, np.random.SeedSequence(9), (("ALL", 0, 500),))
    ba = mc._pocket_cuts((b, a), 500, 32, np.random.SeedSequence(9), (("ALL", 0, 500),))
    np.testing.assert_array_equal(ab[0], ba[1])
    np.testing.assert_array_equal(ab[1], ba[0])
    assert not np.array_equal(ab[0], ab[1])


def test_each_batch_draws_its_own_feeder_outages():
    # The batch's child sequence, not the top-level seed: batches differ.
    root = np.random.SeedSequence(4)
    c1, c2 = root.spawn(2)
    p = (_pocket(h=500),)
    one = mc._pocket_cuts(p, 500, 32, c1, (("ALL", 0, 500),))[0]
    two = mc._pocket_cuts(p, 500, 32, c2, (("ALL", 0, 500),))[0]
    assert not np.array_equal(one, two)


def test_the_same_seed_and_batches_reproduce_the_result():
    inputs = _inputs(_fleet(), 6.0, pockets=(_pocket(units=("b",), h=H),))
    r1 = mc.mc_adequacy(inputs, draws=40, seed=5, batch=20, cov_target=1.0)
    r2 = mc.mc_adequacy(inputs, draws=40, seed=5, batch=20, cov_target=1.0)
    assert r1["lole_hours"] == r2["lole_hours"] and r1["lole_ci"] == r2["lole_ci"]


def _elcc_inputs(storage=()):
    units = (_unit("a", 6.0, q=0.2), _unit("zero", 0.0, q=0.1))
    return _inputs(
        units,
        5.0,
        storage=storage,
        h=400,
        pockets=(
            PocketSpec(
                name="it",
                feeders=(("f", 0.1, 10.0),),
                load=np.full(400, 1.0),
                stores=tuple(s.name for s in storage),
            ),
        ),
    )


def test_a_zero_capacity_candidate_has_no_credit_with_pockets_present():
    row = elcc.elcc_of_removal(
        _elcc_inputs(), nameplate_mw=0.0, seed=1, draws=32, exclude=frozenset({1})
    )
    assert row["elcc_mw"] == 0.0


def test_a_zero_power_pocket_battery_has_no_credit():
    ups0 = StorageSpec(
        name="ups0", p_nom_mw=0.0, e_nom_mwh=0.0, eff_store=1.0, eff_dispatch=1.0
    )
    row = elcc.elcc_of_removal(
        _elcc_inputs((ups0,)),
        nameplate_mw=0.0,
        seed=1,
        draws=32,
        exclude_storage=frozenset({"ups0"}),
    )
    assert row["elcc_mw"] == 0.0


def test_a_pocket_battery_lowers_the_lole_by_riding_through(cut_hours):
    cut_hours([2, 3])
    ups = StorageSpec(
        name="ups", p_nom_mw=1.0, e_nom_mwh=1.0, eff_store=1.0, eff_dispatch=1.0
    )
    inputs = _inputs(
        (_unit("hub", 10.0),),
        1.0,
        storage=(ups,),
        pockets=(_pocket(load=1.0, stores=("ups",)),),
    )
    with_it = simulate(inputs, draws=DRAWS, seed=0)[0][0]
    without = simulate(inputs, draws=DRAWS, seed=0, exclude_storage=frozenset({"ups"}))[
        0
    ][0]
    assert (with_it, without) == (1.0, 2.0)


# ── C3: the ELCC cache key ──────────────────────────────────────────────


_KEY_ARGS = dict(draws=32, seed=1, cov_target=0.05, max_draws=1000, batch=16)


def test_the_key_without_pockets_is_unchanged_and_with_them_moves():
    base = _inputs(_fleet(), 6.0)
    p = _pocket(units=("b",))
    with_p = dataclasses.replace(base, pockets=(p,))
    assert elcc.baseline_key(base, **_KEY_ARGS) == elcc.baseline_key(
        dataclasses.replace(with_p, pockets=()), **_KEY_ARGS
    )
    keys = {elcc.baseline_key(with_p, **_KEY_ARGS)}
    for change in (
        {"name": "other"},
        {"feeders": (("it_f", 0.2, 10.0),)},
        {"feeders": (("it_f", 0.1, 11.0),)},
        {"feeders": (("g_f", 0.1, 10.0),)},
        {"units": ("a",)},
        {"load": np.full(H, 2.0)},
    ):
        q = dataclasses.replace(p, **change)
        keys.add(
            elcc.baseline_key(dataclasses.replace(base, pockets=(q,)), **_KEY_ARGS)
        )
    st = StorageSpec(
        name="s", p_nom_mw=1.0, e_nom_mwh=1.0, eff_store=1.0, eff_dispatch=1.0
    )
    with_s = dataclasses.replace(base, storage=(st,), pockets=(p,))
    keys.add(elcc.baseline_key(with_s, **_KEY_ARGS))
    keys.add(
        elcc.baseline_key(
            dataclasses.replace(
                with_s, pockets=(dataclasses.replace(p, stores=("s",)),)
            ),
            **_KEY_ARGS,
        )
    )
    assert len(keys) == 9


# ── C4: units resolve by name, so a rebuilt fleet keeps its pockets ──────


def test_a_reordered_fleet_keeps_each_pockets_units(cut_hours):
    cut_hours([0])
    p = _pocket(load=1.0, units=("g",))
    one = _inputs((_unit("hub", 5.0), _unit("g", 1.0)), 6.0, pockets=(p,))
    two = dataclasses.replace(one, units=tuple(reversed(one.units)))
    assert _per_draw(one) == _per_draw(two) == (0.0, 0.0)


# ── C5: validation ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "feeders, load",
    [
        ((("f", 1.0, 10.0),), 1.0),
        ((("f", float("nan"), 10.0),), 1.0),
        ((("f", -0.1, 10.0),), 1.0),
        ((("f", 0.1, 0.0),), 1.0),
        ((("f", 0.0, float("inf")),), 1.0),
        ((), 1.0),
        ((("f", 0.1, 10.0),), -1.0),
        ((("f", 0.1, 10.0),), float("nan")),
    ],
)
def test_a_pocket_spec_refuses_a_bad_feeder_or_load(feeders, load):
    with pytest.raises((ValueError, AssertionError)):
        PocketSpec(name="p", feeders=feeders, load=np.full(H, load))


@pytest.mark.parametrize(
    "pockets, storage",
    [
        ((_pocket(h=H + 1),), ()),
        ((_pocket(units=("nope",)),), ()),
        ((_pocket("a", units=("b",)), _pocket("c", units=("b",))), ()),
        ((_pocket(stores=("nope",)),), ()),
        (
            (_pocket("a", stores=("s",)), _pocket("c", stores=("s",))),
            (
                StorageSpec(
                    name="s",
                    p_nom_mw=1.0,
                    e_nom_mwh=1.0,
                    eff_store=1.0,
                    eff_dispatch=1.0,
                ),
            ),
        ),
        ((_pocket("a"), _pocket("a")), ()),
        # GK A: one feeder in two pockets.
        (
            (
                _pocket("a"),
                dataclasses.replace(_pocket("c"), feeders=(("a_f", 0.1, 10.0),)),
            ),
            (),
        ),
    ],
)
def test_the_inputs_refuse_pockets_that_do_not_fit_the_fleet(pockets, storage):
    with pytest.raises(ValueError):
        _inputs(_fleet(), 6.0, pockets=pockets, storage=storage)


@pytest.mark.parametrize("q", [0.0, 0.3])
def test_e2_an_elcc_excluded_unit_in_a_pocket_gives_it_nothing(q):
    # GK A E2: a unit the ELCC run leaves out is out of the hub and out of
    # its pocket's own capacity alike, whether it can fail or not.
    units = (
        CoptUnit(name="hub_gen", capacity_mw=50.0, q=0.0, mttr_hours=5.0),
        CoptUnit(name="it_genset", capacity_mw=7.0, q=q, mttr_hours=5.0),
    )
    pocket = PocketSpec(
        name="it",
        feeders=(("it_feeder", 0.2, 5.0),),
        load=np.full(H, 3.0),
        units=("it_genset",),
    )
    seed = np.random.SeedSequence(11)
    cap_t, run = mc._PocketRun.sample((pocket,), units, H, 50, seed, exclude={1})
    assert float(np.abs(run.own_t[0]).max()) == 0.0
    assert np.array_equal(cap_t, np.full_like(cap_t, 50.0))
    _cap, kept = mc._PocketRun.sample((pocket,), units, H, 50, seed)
    assert float(kept.own_t[0].max()) == 7.0  # live without the exclusion
