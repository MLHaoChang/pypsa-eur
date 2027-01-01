"""Reliability-block diagram engine (DC study chain issue 13, DC-CHAIN-D2).

Closed forms against textbook formulas and brute force, the MC cross-check,
the template RBD built from tags, and the mc.py stream contract the
cross-check leans on.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import math
from types import SimpleNamespace

import numpy as np
import pytest

from services.adequacy import mc, rbd
from services.adequacy.rbd import Component, KofN, Parallel, Series, Standby


def _c(name, q, mttr=10.0, cap=0.0):
    return Component(name, q, mttr, cap)


# ── closed forms ──────────────────────────────────────────────────────────


def test_two_of_three_identical_matches_textbook():
    a = 0.9
    b = KofN("2oo3", (_c("x", 0.1), _c("y", 0.1), _c("z", 0.1)), k=2)
    assert rbd.availability(b) == pytest.approx(3 * a**2 - 2 * a**3, abs=1e-15)


def test_two_of_three_unequal_matches_textbook():
    a1, a2, a3 = 0.95, 0.9, 0.8
    b = KofN("2oo3", (_c("x", 1 - a1), _c("y", 1 - a2), _c("z", 1 - a3)), k=2)
    want = a1 * a2 + a1 * a3 + a2 * a3 - 2 * a1 * a2 * a3
    assert rbd.availability(b) == pytest.approx(want, abs=1e-15)


def test_series_and_parallel():
    s = Series("s", (_c("a", 0.1), _c("b", 0.2)))
    p = Parallel("p", (_c("c", 0.1), _c("d", 0.2)))
    assert rbd.availability(s) == pytest.approx(0.9 * 0.8, abs=1e-15)
    assert rbd.availability(p) == pytest.approx(1 - 0.1 * 0.2, abs=1e-15)
    nested = Series("n", (s, p))
    assert rbd.availability(nested) == pytest.approx(0.72 * 0.98, abs=1e-15)


def test_one_of_n_is_parallel_and_n_of_n_is_series():
    kids = (_c("a", 0.1), _c("b", 0.2), _c("c", 0.3))
    assert rbd.availability(KofN("k1", kids, k=1)) == pytest.approx(
        rbd.availability(Parallel("p", kids)), abs=1e-15
    )
    assert rbd.availability(KofN("k3", kids, k=3)) == pytest.approx(
        rbd.availability(Series("s", kids)), abs=1e-15
    )


def test_capacity_k_of_n_matches_brute_force_on_an_exact_sum():
    # Unequal MW; 6.6 is exactly 1.1 + 2.2 + 3.3 in arithmetic but not in
    # floats (1.1 + 2.2 + 3.3 = 6.6000000000000005), so the comparison must
    # use the stated tolerance, never float equality.
    caps = (1.1, 2.2, 3.3, 4.4, 0.7, 5.0)
    qs = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3)
    thr = 6.6
    kids = tuple(_c(f"u{i}", q, cap=c) for i, (q, c) in enumerate(zip(qs, caps)))
    want = 0.0
    for states in itertools.product((0, 1), repeat=6):
        up_mw = sum(c for c, s in zip(caps, states) if s)
        p = math.prod((1 - q) if s else q for q, s in zip(qs, states))
        if up_mw >= thr - 1e-9:
            want += p
    got = rbd.availability(KofN("cap", kids, threshold_mw=thr))
    assert got == pytest.approx(want, abs=1e-14)
    # The exact-sum state counts: without it the answer is strictly lower.
    strict = sum(
        math.prod((1 - q) if s else q for q, s in zip(qs, states))
        for states in itertools.product((0, 1), repeat=6)
        if sum(c for c, s in zip(caps, states) if s) > thr + 1e-9
    )
    assert got > strict


# ── standby ───────────────────────────────────────────────────────────────


def _identical_standby_u(lam, mu, p):
    # Hand-derived: S0 →(λ(1−p)) D1, S0 →(λp) S2, D1 →(μ) S0, D1 →(λ) S2,
    # S2 →(2μ) D1 (either repair restores one running unit).
    return lam * (p * mu + lam) / (2 * mu**2 + 2 * lam * mu + lam * p * mu + lam**2)


@pytest.mark.parametrize("p", [0.0, 0.05, 0.3, 1.0])
def test_standby_with_switch_failure_matches_closed_form(p):
    q, mttr = 0.02, 20.0
    mu = 1 / mttr
    lam = mu * q / (1 - q)
    b = Standby("sb", _c("a", q, mttr), _c("b", q, mttr), p)
    assert 1 - rbd.availability(b) == pytest.approx(
        _identical_standby_u(lam, mu, p), rel=1e-12
    )


def test_standby_perfect_switch_is_the_billinton_allan_case():
    lam, mu = 1 / 980.0, 1 / 20.0
    q = lam / (lam + mu)
    b = Standby("sb", _c("a", q, 20.0), _c("b", q, 20.0), 0.0)
    want = lam**2 / (2 * mu**2 + 2 * lam * mu + lam**2)
    assert 1 - rbd.availability(b) == pytest.approx(want, rel=1e-12)


def test_standby_asymmetric_matches_null_space_of_generator():
    b = Standby("sb", _c("a", 0.03, 24.0), _c("b", 0.08, 6.0), 0.1)
    r = rbd.standby_rates(b)
    q = r - np.diag(r.sum(axis=1))
    _u, s, vt = np.linalg.svd(q.T)
    pi = vt[-1] / vt[-1].sum()
    assert s[-1] < 1e-12
    want = pi[[rbd.SB_BOTH_OK, rbd.SB_SPARE_RUNNING, rbd.SB_SPARE_DOWN]].sum()
    assert rbd.availability(b) == pytest.approx(want, abs=1e-14)
    # A cold spare beats a hot one: better than plain 1-of-2 parallel at p=0.
    hot = Parallel("hot", (_c("a", 0.03, 24.0), _c("b", 0.08, 6.0)))
    cold = dataclasses.replace(b, switch_failure_prob=0.0)
    assert rbd.availability(cold) > rbd.availability(hot)


def test_standby_rates_floor_mttr_at_one_hour():
    # q = 0.1, MTTR 0.5 h → floored to 1 h: μ = 1, MTTF = 1·0.9/0.1 = 9 h.
    b = Standby("sb", _c("a", 0.1, 0.5), _c("b", 0.0, 4.0), 0.0)
    r = rbd.standby_rates(b)
    assert r[rbd.SB_SPARE_RUNNING, rbd.SB_BOTH_OK] == pytest.approx(1.0)
    assert r[rbd.SB_BOTH_OK, rbd.SB_SPARE_RUNNING] == pytest.approx(1 / 9.0)
    assert r[rbd.SB_SPARE_DOWN, rbd.SB_BOTH_OK] == pytest.approx(0.25)
    assert r[rbd.SB_SPARE_RUNNING, rbd.SB_BOTH_DOWN] == 0.0


# ── validation ────────────────────────────────────────────────────────────


def test_repeated_component_is_refused_by_name():
    bus = _c("shared_busbar", 0.001)
    tree = Parallel(
        "p", (Series("a", (_c("g1", 0.1), bus)), Series("b", (_c("g2", 0.1), bus)))
    )
    with pytest.raises(ValueError, match="shared_busbar"):
        rbd.availability(tree)


@pytest.mark.parametrize(
    "bad",
    [
        KofN("k", (_c("a", 0.1),), k=2),
        KofN("k", (_c("a", 0.1),), k=1, threshold_mw=1.0),
        KofN("k", (_c("a", 0.1),)),
        KofN("k", (_c("a", 0.1, cap=1.0),), threshold_mw=0.0),
        Series("s", ()),
        Standby("sb", _c("a", 0.1), _c("b", 0.1), 1.5),
        Standby("sb", _c("a", 1.0), _c("b", 0.1), 0.0),
        _c("a", 1.2),
        _c("a", 0.1, mttr=0.0),
    ],
)
def test_invalid_blocks_are_refused(bad):
    with pytest.raises(ValueError):
        rbd.availability(bad)


def test_capacity_k_of_n_needs_child_capacities():
    with pytest.raises(ValueError, match="capacity"):
        rbd.availability(
            KofN("k", (Parallel("p", (_c("a", 0.1, cap=5.0),)),), threshold_mw=1.0)
        )


def test_unknown_reliability_on_the_only_path_fails_closed():
    tree = Series("s", (_c("known", 0.01), Component("unknown", 1.0, math.nan)))
    assert rbd.availability(tree) == 0.0
    per_draw = rbd.simulate(tree, hours=50, draws=4, seed=1)
    assert np.all(per_draw == 0.0)
    # In a redundant pair it costs the redundancy, not the system.
    pair = Parallel("p", (_c("known", 0.01), Component("unknown", 1.0, math.nan)))
    assert rbd.availability(pair) == pytest.approx(0.99, abs=1e-15)


# ── MC cross-check ────────────────────────────────────────────────────────


def test_two_of_three_mc_agrees_with_closed_form():
    b = KofN("2oo3", (_c("x", 0.1, 10.0), _c("y", 0.1, 10.0), _c("z", 0.1, 10.0)), k=2)
    cc = rbd.cross_check(b, hours=2000, draws=200, seed=7)
    assert cc.agrees
    # Negative control: a closed value 10 % wrong in unavailability falls
    # outside the band at this draw count, so the check can fail.
    wrong = dataclasses.replace(cc, closed_form=1 - 1.1 * (1 - cc.closed_form))
    assert not wrong.agrees


def test_standby_mc_agrees_with_closed_form():
    b = Standby("sb", _c("a", 0.05, 10.0), _c("b", 0.08, 5.0), 0.1)
    cc = rbd.cross_check(b, hours=4000, draws=200, seed=3)
    assert cc.agrees
    wrong = dataclasses.replace(cc, closed_form=1 - 1.1 * (1 - cc.closed_form))
    assert not wrong.agrees


def test_cross_check_is_reproducible_for_a_seed():
    b = Series("s", (_c("a", 0.05), Standby("sb", _c("b", 0.1), _c("c", 0.1))))
    one = rbd.simulate(b, hours=300, draws=8, seed=11)
    two = rbd.simulate(b, hours=300, draws=8, seed=11)
    assert np.array_equal(one, two)
    with pytest.raises(ValueError):
        rbd.simulate(b, hours=0, draws=8)


# ── the template RBD ──────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def dc_network():
    from project_templates import eh_templates as T

    n = T.BUILDERS["eh_datacenter"]()
    # The servers alone; the template marks its cooling too (``test_critical_load``).
    n.loads["eh_critical"] = False
    return n


def test_template_rbd_builds_from_tags_without_input(dc_network):
    # The network's own branches and units; issue 14's balance of plant is
    # pinned in test_adequacy_bop.py.
    m = rbd.template_rbd(dc_network, balance_of_plant=False)
    assert m.assumptions["critical_bus"] == "it_bus"
    assert m.assumptions["source_bus"] == "dc_mv"
    supply, feeders = m.root.children
    assert isinstance(supply, KofN) and isinstance(feeders, KofN)
    names = [getattr(c, "name") for c in supply.children]
    assert names == [
        "Grid interface (grid_import)",
        "genset_1",
        "genset_2",
        "genset_3",
        "genset_4",
    ]
    grid = supply.children[0]
    assert [c.name for c in grid.children] == ["grid_supply", "grid_import"]
    # Grid supply is capped by its import link (40 MW × 0.995).
    assert rbd.capacity_mw(grid) == pytest.approx(39.8)
    assert [c.name for c in feeders.children] == ["site_transformer"]
    assert (
        {r["name"] for r in m.not_credited}
        == {
            "rooftop_pv",
            "genset_new",
            "ups_battery",
            "bess_new",
            "bess_smoothing_new",  # DC chain 04: the load-side candidate, no capacity until sized
        }
    )
    peak = m.assumptions["critical_peak_mw"]
    assert supply.threshold_mw == pytest.approx(peak / 0.99)
    from tests.test_adequacy_bop import data_centre_by_hand

    assert rbd.availability(m.root) == pytest.approx(
        data_centre_by_hand(balance_of_plant=False), abs=1e-9
    )


def test_template_rbd_mc_agrees_within_the_band(dc_network):
    m = rbd.template_rbd(dc_network)
    cc = rbd.cross_check(m.root, hours=8760, draws=200, seed=0)
    assert cc.agrees, cc


def test_template_missing_outage_data_fails_closed(dc_network):
    n = dc_network.copy()
    n.links.at["site_transformer", "outage_range"] = ""  # the template's two cases
    m = rbd.template_rbd(n)
    assert rbd.availability(m.root) == 0.0
    row = next(r for r in rbd.rbd_table(m) if r["name"] == "site_transformer")
    assert row["source"] == "missing"
    assert "assumed failed" in row["note"]
    assert row["unavailability"] == 1.0
    assert row["mttr_hours"] is None


def test_template_rbd_needs_a_critical_bus(dc_network):
    n = dc_network.copy()
    n.buses["eh_critical"] = False
    with pytest.raises(ValueError, match="eh_critical"):
        rbd.template_rbd(n, balance_of_plant=False)


def test_rbd_table_rows(dc_network):
    m = rbd.template_rbd(dc_network, balance_of_plant=False)
    rows = rbd.rbd_table(m)
    assert rows[0]["path"] == "System" and rows[0]["kind"] == "series"
    assert rows[0]["availability"] == pytest.approx(rbd.availability(m.root))
    for r in rows:
        if r["availability"] is not None:
            assert r["downtime_h_per_year"] == pytest.approx(
                r["unavailability"] * 8760.0
            )
    g1 = next(r for r in rows if r["name"] == "genset_1")
    assert g1["path"] == "System / Supply at dc_mv / genset_1"
    assert g1["depth"] == 2 and g1["mttr_hours"] == 478.0
    assert g1["unavailability"] == pytest.approx(2.26 * 478.0 / 8760)
    supply = next(r for r in rows if r["name"] == "Supply at dc_mv")
    assert supply["kind"] == "k-of-n" and supply["rule"].startswith("≥ ")
    tail = [r for r in rows if r["kind"] == "not credited"]
    assert (
        [r["name"] for r in tail]
        == [
            "rooftop_pv",
            "genset_new",
            "ups_battery",
            "bess_new",
            "bess_smoothing_new",  # DC chain 04: the load-side candidate, no capacity until sized
        ]
    )
    sb = rbd.rbd_table(Standby("sb", _c("a", 0.1), _c("b", 0.1), 0.2))
    assert sb[0]["kind"] == "standby" and "0.2" in sb[0]["rule"]


# ── mc.py: the stream contract the cross-check leans on ───────────────────


def _units():
    U = SimpleNamespace
    return [
        U(name="a", q=0.05, mttr_hours=10.0, capacity_mw=10.0),
        U(name="b", q=0.0, mttr_hours=5.0, capacity_mw=7.0),
        U(name="c", q=0.2, mttr_hours=0.5, capacity_mw=3.5),
        U(name="d", q=0.01, mttr_hours=48.0, capacity_mw=20.0),
    ]


PERIODS = (("p1", 0, 120), ("p2", 120, 200))


def test_sample_capacity_is_byte_identical_to_master():
    # Digest of master's sample_capacity (before the _unit_chain extraction)
    # for this fleet, seed, exclusion and period split.
    out = mc.sample_capacity(_units(), 200, 16, 1234, exclude={2}, periods=PERIODS)
    # E4-02: summed in float64 now. These sizes are whole MW, so the values
    # are master's exactly and its digest still holds on them as float32.
    assert out.shape == (16, 200) and out.dtype == np.float64
    assert np.array_equal(out, out.astype(np.float32))
    assert hashlib.sha256(out.astype(np.float32).tobytes()).hexdigest() == (
        "719fca291f6c95836c608a2f9d8f9e8ee15e1156edbcccad1b87083e8f4920b4"
    )


def test_sample_unit_states_share_the_capacity_stream():
    units = _units()
    states = mc.sample_unit_states(units, 200, 16, 1234, periods=PERIODS)
    assert states.shape == (4, 16, 200) and states.dtype == bool
    assert states[1].all()  # q = 0 is up throughout
    caps = np.array([u.capacity_mw for u in units], dtype=np.float64)
    total = np.zeros((16, 200), dtype=np.float64)
    for i in range(4):
        np.add(total, caps[i], out=total, where=states[i])
    assert np.array_equal(
        total, mc.sample_capacity(units, 200, 16, 1234, periods=PERIODS)
    )


def test_ctmc_stationary_refuses_bad_input():
    with pytest.raises(ValueError):
        mc.ctmc_stationary([[0.0, -1.0], [1.0, 0.0]])
    with pytest.raises(ValueError):
        mc.ctmc_stationary([[0.0, 0.0], [0.0, 0.0]])
    assert mc.ctmc_stationary([[0.0, 1.0], [3.0, 0.0]]) == pytest.approx([0.75, 0.25])


# ── template topology guards (review follow-ups) ──────────────────────────


def test_template_rbd_leaves_slack_generators_out(dc_network):
    from services.adequacy.slack import DSR_SLACK_CARRIER
    from tests.test_adequacy_bop import data_centre_by_hand

    n = dc_network.copy()
    n.add("Carrier", DSR_SLACK_CARRIER)
    n.add(
        "Generator",
        "dsr_slack_mv",
        bus="dc_mv",
        carrier=DSR_SLACK_CARRIER,
        p_nom=1000.0,
    )
    m = rbd.template_rbd(n, balance_of_plant=False)
    names = {c.name for c in rbd.components(m.root)}
    assert "dsr_slack_mv" not in names
    assert "dsr_slack_mv" not in {r["name"] for r in m.not_credited}
    assert rbd.availability(m.root) == pytest.approx(
        data_centre_by_hand(balance_of_plant=False), abs=1e-9
    )


def test_grid_interface_upstream_units_are_redundant_not_in_series(dc_network):
    n = dc_network.copy()
    n.generators.at["grid_supply", "p_nom"] = 40.0
    n.add("Generator", "grid_supply_b", bus="grid", carrier="grid", p_nom=40.0)
    n.generators.loc["grid_supply_b", ["outage_rate_value", "mttr_hours"]] = (0.01, 5.0)
    n.add("Generator", "grid_pv", bus="grid", carrier="solar", p_nom=20.0)
    n.generators_t.p_max_pu["grid_pv"] = 0.5
    m = rbd.template_rbd(n, balance_of_plant=False)
    grid = m.root.children[0].children[0]
    pool, link = grid.children
    assert isinstance(pool, KofN) and pool.threshold_mw == pytest.approx(39.8)
    assert [c.name for c in pool.children] == ["grid_supply", "grid_supply_b"]
    q1 = pool.children[0].q
    want = (1 - q1 * 0.01) * (1 - link.q)  # either unit fills the link
    assert rbd.availability(grid) == pytest.approx(want, abs=1e-15)
    assert {
        "name": "grid_pv",
        "component": "Generator",
        "capacity_mw": 20.0,
        "note": "variable output: no firm credit",
    } in m.not_credited


def test_template_rbd_refuses_two_source_buses(dc_network):
    n = dc_network.copy()
    n.add("Bus", "dc_mv_b", v_nom=33.0, carrier="AC")
    n.add("Link", "site_transformer_b", bus0="dc_mv_b", bus1="it_bus", p_nom=80.0)
    with pytest.raises(ValueError, match="one source bus"):
        rbd.template_rbd(n, balance_of_plant=False)


def test_template_rbd_refuses_an_unfed_critical_bus(dc_network):
    n = dc_network.copy()
    n.links.at["site_transformer", "p_nom"] = 0.0
    with pytest.raises(ValueError, match="no rated branch"):
        rbd.template_rbd(n, balance_of_plant=False)


# ── guards and edge cases (mutant follow-ups) ─────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        _c("a", 0.1, cap=-1.0),
        _c("a", 0.1, cap=math.nan),
        _c("a", 0.1, mttr=math.nan),
        _c("a", math.nan),
        _c("a", None),
        KofN("k", (_c("a", 0.1, cap=1.0),), threshold_mw=math.nan),
        KofN("k", (_c("a", 0.1), _c("b", 0.1)), k=1.5),
        Standby("sb", _c("a", 0.1), _c("b", 0.1), math.nan),
        Standby("sb", _c("a", 0.1), _c("b", 0.1), -0.1),
        Standby("sb", Series("s", (_c("a", 0.1),)), _c("b", 0.1), 0.0),
        Standby("sb", _c("a", 0.1), Series("s", (_c("b", 0.1),)), 0.0),
    ],
)
def test_more_invalid_blocks_are_refused(bad):
    with pytest.raises(ValueError):
        rbd.availability(bad)


def test_a_non_block_is_refused():
    with pytest.raises(TypeError, match="not an RBD block"):
        rbd.availability(Series("s", ("not a block",)))


def test_edge_values_are_valid():
    assert rbd.availability(_c("perfect", 0.0)) == 1.0
    assert rbd.availability(Standby("sb", _c("a", 0.1), _c("b", 0.1), 1.0)) > 0.9
    assert np.all(rbd.simulate(_c("perfect", 0.0), hours=20, draws=3) == 1.0)


def test_implied_capacities():
    s = Series("s", (_c("a", 0.1, cap=5.0), _c("b", 0.1, cap=3.0)))
    sb = Standby("sb", _c("c", 0.1, cap=4.0), _c("d", 0.1, cap=6.0))
    assert rbd.capacity_mw(s) == 3.0
    assert rbd.capacity_mw(sb) == 4.0
    assert rbd.capacity_mw(dataclasses.replace(s, capacity_mw=9.0)) == 9.0
    with pytest.raises(ValueError, match="no capacity"):
        rbd.capacity_mw(Parallel("p", (_c("e", 0.1, cap=1.0),)))
    k = KofN("k", (s, sb), threshold_mw=6.0)  # needs both: 3 + 4 ≥ 6
    assert rbd.availability(k) == pytest.approx(
        rbd.availability(s) * rbd.availability(sb), abs=1e-15
    )


def test_series_parallel_mix_mc_agrees():
    b = Series(
        "s",
        (
            Parallel("p", (_c("a", 0.2, 8.0), _c("b", 0.3, 4.0))),
            KofN("k", (_c("c", 0.1, 6.0), _c("d", 0.15, 6.0), _c("e", 0.1, 6.0)), k=2),
        ),
    )
    cc = rbd.cross_check(b, hours=2000, draws=150, seed=5)
    assert cc.agrees, cc
    assert cc.closed_form == pytest.approx(
        (1 - 0.2 * 0.3) * rbd.availability(b.children[1]), abs=1e-15
    )


def test_cross_check_band_includes_its_endpoints():
    cc = rbd.CrossCheck(0.5, 0.5, (0.4, 0.6), 0.05, 10, 10, 0)
    assert dataclasses.replace(cc, closed_form=0.4).agrees
    assert dataclasses.replace(cc, closed_form=0.6).agrees
    assert not dataclasses.replace(cc, closed_form=0.61).agrees


def test_simulate_refuses_empty_runs():
    with pytest.raises(ValueError):
        rbd.simulate(_c("a", 0.1), hours=10, draws=0)


def test_table_rules_for_count_and_parallel_blocks():
    rows = rbd.rbd_table(
        Series(
            "s",
            (
                KofN("k", (_c("a", 0.1), _c("b", 0.1), _c("c", 0.1)), k=2),
                Parallel("p", (_c("d", 0.1), _c("e", 0.1))),
            ),
        )
    )
    by = {r["name"]: r for r in rows}
    assert by["k"]["rule"] == "2 of 3" and by["k"]["kind"] == "k-of-n"
    assert by["p"]["rule"] == "any up" and by["p"]["kind"] == "parallel"
    assert by["p"]["capacity_mw"] is None
    assert by["s"]["capacity_mw"] is None  # a series of capacity-less blocks


def test_template_static_critical_load_counts(dc_network):
    n = dc_network.copy()
    base = rbd.template_rbd(n, balance_of_plant=False).assumptions["critical_peak_mw"]
    n.add("Load", "it_static", bus="it_bus", p_set=2.0)
    assert rbd.template_rbd(n, balance_of_plant=False).assumptions[
        "critical_peak_mw"
    ] == pytest.approx(base + 2.0)


def test_template_refuses_an_unloaded_critical_bus(dc_network):
    n = dc_network.copy()
    n.loads_t.p_set["it_load"] = 0.0
    with pytest.raises(ValueError, match="carries no load"):
        rbd.template_rbd(n, balance_of_plant=False)


def test_template_refuses_a_source_bus_with_no_firm_supply(dc_network):
    n = dc_network.copy()
    n.links.at["grid_import", "eh_role"] = ""
    n.generators.loc[[f"genset_{i}" for i in range(1, 5)], "p_nom"] = 0.0
    with pytest.raises(ValueError, match="nothing supplies"):
        rbd.template_rbd(n, balance_of_plant=False)


def test_template_without_a_grid_import_uses_the_gensets(dc_network):
    n = dc_network.copy()
    n.links.at["grid_import", "eh_role"] = ""
    supply = rbd.template_rbd(n, balance_of_plant=False).root.children[0]
    assert [c.name for c in supply.children] == [f"genset_{i}" for i in range(1, 5)]


@pytest.mark.parametrize(
    "change", ["elsewhere", "unrated", "no_firm_upstream", "zero_upstream"]
)
def test_grid_interface_needs_a_rated_import_with_firm_supply_behind_it(
    dc_network, change
):
    n = dc_network.copy()
    if change == "elsewhere":
        n.add("Bus", "other", v_nom=33.0, carrier="AC")
        n.links.at["grid_import", "bus1"] = "other"
    elif change == "unrated":
        n.links.at["grid_import", "p_nom"] = 0.0
    elif change == "no_firm_upstream":
        n.generators_t.p_max_pu["grid_supply"] = 1.0
    else:
        n.generators.at["grid_supply", "p_nom"] = 0.0
    supply = rbd.template_rbd(n, balance_of_plant=False).root.children[0]
    assert [c.name for c in supply.children] == [f"genset_{i}" for i in range(1, 5)]


def test_template_line_feeder_from_either_end(dc_network):
    n = dc_network.copy()
    n.remove("Link", "site_transformer")
    n.add("Line", "feeder_a", bus0="it_bus", bus1="dc_mv", s_nom=50.0, x=0.1)
    n.add("Line", "feeder_b", bus0="dc_mv", bus1="it_bus", s_nom=50.0, x=0.1)
    n.add("Line", "unsized", bus0="dc_mv", bus1="it_bus", s_nom_extendable=True, x=0.1)
    n.add("Line", "elsewhere", bus0="dc_mv", bus1="grid", s_nom=50.0, x=0.1)
    for ln in ("feeder_a", "feeder_b", "unsized", "elsewhere"):
        n.lines.loc[ln, ["outage_rate_value", "mttr_hours"]] = (0.01, 10.0)
    m = rbd.template_rbd(n, balance_of_plant=False)
    feeders = m.root.children[1]
    assert [(c.name, c.capacity_mw) for c in feeders.children] == [
        ("feeder_a", 50.0),
        ("feeder_b", 50.0),
    ]
    assert m.assumptions["source_demand_mw"] == pytest.approx(
        m.assumptions["critical_peak_mw"]
    )


def test_template_feeder_capacity_is_delivered_mw(dc_network):
    feeders = rbd.template_rbd(dc_network, balance_of_plant=False).root.children[1]
    assert feeders.children[0].capacity_mw == pytest.approx(80.0 * 0.99)


def test_storage_notes_distinguish_built_from_unsized(dc_network):
    notes = {
        r["name"]: r["note"]
        for r in rbd.template_rbd(dc_network, balance_of_plant=False).not_credited
    }
    assert notes["ups_battery"].startswith("energy-limited")
    assert notes["bess_new"].startswith("no capacity")


# ── mc.py helper guards ────────────────────────────────────────────────────


def test_sample_unit_states_edges():
    u = SimpleNamespace(name="a", q=0.5, mttr_hours=2.0)
    assert mc.sample_unit_states([], 5, 3, 0).shape == (0, 3, 5)
    assert mc.sample_unit_states([u], 5, 0, 0).shape == (1, 0, 5)
    assert mc.sample_unit_states([u], 0, 3, 0).shape == (1, 3, 0)
    assert mc.sample_unit_states(iter([u]), 5.0, 3.0, 0).shape == (1, 3, 5)
    s = mc.sample_unit_states(
        [u, SimpleNamespace(name="b", q=0.0, mttr_hours=1.0)], 400, 8, 0
    )
    assert s[1].all() and not s[0].all() and s[0].any()


@pytest.mark.parametrize(
    "rates",
    [
        [[0.0, 1.0]],
        [[[0.0]]],
        [],
        [[0.0, math.nan], [1.0, 0.0]],
        [[0.0, math.inf], [1.0, 0.0]],
    ],
)
def test_ctmc_stationary_refuses_malformed_rates(rates):
    with pytest.raises(ValueError):
        mc.ctmc_stationary(rates)


def test_sample_ctmc_states_edges():
    r = [[0.0, 0.5], [2.0, 0.0]]
    rng = np.random.default_rng(0)
    assert mc.sample_ctmc_states(r, 0, 4, rng).shape == (4, 0)
    assert mc.sample_ctmc_states(r, 6, 0, rng).shape == (0, 6)
    out = mc.sample_ctmc_states(r, 6.0, 4.0, rng)
    assert out.shape == (4, 6) and set(np.unique(out)) <= {0, 1}
    big = mc.sample_ctmc_states(r, 3000, 40, np.random.default_rng(1))
    assert (big == 1).mean() == pytest.approx(0.2, abs=0.02)  # π = (0.8, 0.2)


@pytest.mark.parametrize("p", [math.nan, -0.1, 1.5])
def test_switch_failure_probability_is_checked_at_the_block(p):
    with pytest.raises(ValueError, match="switch failure probability"):
        rbd.availability(Standby("sb", _c("a", 0.1), _c("b", 0.1), p))


def test_ctmc_stationary_refuses_a_negative_rate_on_a_solvable_chain():
    # Without the sign check this chain solves to a "distribution".
    with pytest.raises(ValueError, match="non-negative"):
        mc.ctmc_stationary([[0.0, -0.5, 1.0], [1.0, 0.0, 1.0], [1.0, 1.0, 0.0]])


# ── GK A review #2311 (R1–R4, N1, N2) ─────────────────────────────────────


def test_cold_standby_mc_tells_it_apart_from_a_hot_pair():
    # N1: a control well outside the band. Two 10 %-unavailable units: hot
    # 1-of-2 gives 0.99, cold standby 1 - λ²/(2μ² + 2λμ + λ²) ≈ 0.99448.
    b = Standby("sb", _c("a", 0.1, 10.0), _c("b", 0.1, 10.0), 0.0)
    hot = Parallel("hot", (_c("a", 0.1, 10.0), _c("b", 0.1, 10.0)))
    cc = rbd.cross_check(b, hours=4000, draws=200, seed=3)
    assert cc.agrees
    assert rbd.availability(hot) == pytest.approx(0.99, abs=1e-15)
    assert not dataclasses.replace(cc, closed_form=rbd.availability(hot)).agrees


def test_threshold_that_floats_cannot_represent_is_met_within_tolerance():
    # R2: one 10/3 MW unit against a 10/3 MW threshold. The capacity DP rounds
    # sums to 1e-9 MW, so without the stated tolerance the unit would never
    # count and the block would read 0 instead of 0.9.
    third = 10.0 / 3.0
    b = KofN("k", (_c("a", 0.1, cap=third),), threshold_mw=third)
    assert rbd.availability(b) == pytest.approx(0.9, abs=1e-15)
    three = KofN(
        "k3", tuple(_c(f"u{i}", 0.1, cap=third) for i in range(3)), threshold_mw=10.0
    )
    assert rbd.availability(three) == pytest.approx(0.9**3, abs=1e-15)


@pytest.mark.parametrize("cap", [-1.0, math.nan, math.inf])
@pytest.mark.parametrize("kind", ["series", "parallel", "kofn", "standby"])
def test_block_capacity_must_be_finite_and_non_negative(kind, cap):
    # R4: a negative block capacity was accepted (and gave 0.09).
    kids = (_c("a", 0.1, cap=5.0), _c("b", 0.1, cap=5.0))
    b = {
        "series": Series("s", kids, capacity_mw=cap),
        "parallel": Parallel("p", kids, capacity_mw=cap),
        "kofn": KofN("k", kids, k=1, capacity_mw=cap),
        "standby": Standby("sb", *kids, capacity_mw=cap),
    }[kind]
    with pytest.raises(ValueError, match="must be non-negative"):
        rbd.availability(b)


def test_assumed_failed_reaches_the_model_and_the_system_row(dc_network):
    # R3.
    clean = rbd.template_rbd(dc_network, balance_of_plant=False)
    assert clean.assumptions["assumed_failed"] == []
    assert rbd.rbd_table(clean)[0]["note"] == ""
    n = dc_network.copy()
    n.links.at["site_transformer", "outage_range"] = ""  # the template's two cases
    m = rbd.template_rbd(n, balance_of_plant=False)
    assert m.assumptions["assumed_failed"] == ["site_transformer"]
    system = rbd.rbd_table(m)[0]
    assert system["name"] == "System"
    assert system["note"] == (
        "assumed failed for want of outage data: site_transformer"
    )


def test_static_p_max_pu_is_folded_into_genset_capacity(dc_network):
    # R1: COPT and the MC credit a static p_max_pu; so does the RBD.
    n = dc_network.copy()
    gensets = [f"genset_{i}" for i in range(1, 5)]
    n.generators.loc[gensets, "p_max_pu"] = 0.5
    m = rbd.template_rbd(n, balance_of_plant=False)
    supply = m.root.children[0]
    caps = {c.name: c.capacity_mw for c in supply.children[1:]}
    assert caps == dict.fromkeys(gensets, 5.0)
    # 4 × 5 MW cannot carry the ~37.9 MW: only the grid interface counts.
    grid, feeders = supply.children[0], m.root.children[1]
    want = rbd.availability(grid) * rbd.availability(feeders)
    assert rbd.availability(m.root) == pytest.approx(want, abs=1e-15)
    assert rbd.availability(m.root) < 0.9977047539680663


def test_outages_in_p_max_pu_units_are_not_credited(dc_network):
    # R1: the flag zeroes the rate; a two-state block must not read that as
    # a unit that never fails.
    n = dc_network.copy()
    gensets = [f"genset_{i}" for i in range(1, 5)]
    n.generators.loc[gensets, "p_max_pu"] = 0.97
    n.generators["p_max_pu_includes_outages"] = False
    n.generators.loc[gensets, "p_max_pu_includes_outages"] = True
    m = rbd.template_rbd(n, balance_of_plant=False)
    supply = m.root.children[0]
    assert [c.name for c in supply.children] == ["Grid interface (grid_import)"]
    notes = {r["name"]: r["note"] for r in m.not_credited}
    for g in gensets:
        assert "includes forced outages" in notes[g]
    assert rbd.availability(m.root) < 0.9977047539680663


def test_zero_rated_feeder_is_listed_not_credited(dc_network):
    # N2.
    n = dc_network.copy()
    n.add("Link", "spare_feeder", bus0="dc_mv", bus1="it_bus", p_nom=0.0)
    m = rbd.template_rbd(n, balance_of_plant=False)
    assert [c.name for c in m.root.children[1].children] == ["site_transformer"]
    row = next(r for r in m.not_credited if r["name"] == "spare_feeder")
    assert row == {
        "name": "spare_feeder",
        "component": "links",
        "capacity_mw": 0.0,
        "note": "zero rating: carries no power",
    }
