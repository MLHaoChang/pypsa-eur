"""DC chain issue 43: the RAM metric set per block and per system
(``services/adequacy/ram.py``)."""

from __future__ import annotations

import itertools
import math

import pytest

from services.adequacy import rbd
from services.adequacy import ram
from services.adequacy.ram import Support


def _c(name, q, mttr=10.0, cap=0.0):
    return rbd.Component(name=name, q=q, mttr_hours=mttr, capacity_mw=cap)


# ── closed forms ──────────────────────────────────────────────────────────


def test_inherent_availability_is_mtbf_over_mtbf_plus_mttr():
    # q = 0.02, MTTR 50 h ⇒ MTTF = 50·0.98/0.02 = 2450 h.
    row = ram.system_ram(_c("G", 0.02, 50.0))
    assert row.mtbf_h == pytest.approx(2450.0)
    assert row.mttr_h == pytest.approx(50.0)
    assert row.inherent == pytest.approx(2450.0 / (2450.0 + 50.0))
    assert row.operational == pytest.approx(row.inherent)
    assert row.mdt_h == pytest.approx(50.0)
    assert row.pm_h_per_yr == 0.0


def test_operational_availability_adds_logistic_delay_and_spares_wait():
    sup = {"G": Support(logistic_delay_h=30.0, spares_wait_h=20.0)}
    row = ram.system_ram(_c("G", 0.02, 50.0), sup)
    # Ao = MTBF / (MTBF + MTTR + delay + spares) = 2450 / 2550.
    assert row.operational == pytest.approx(2450.0 / 2550.0)
    assert row.mdt_h == pytest.approx(100.0)
    assert row.mtbf_h == pytest.approx(2450.0)  # inherent MTBF unchanged
    assert row.inherent == pytest.approx(0.98)


def test_operational_availability_with_planned_maintenance():
    # Blanchard: Ao = 1 / (1 + MDT/MTBF + PM/8760); MTBM = 1/(λ + f_pm).
    sup = {
        "G": Support(
            logistic_delay_h=50.0,
            planned_hours_per_year=87.6,
            planned_events_per_year=2.0,
        )
    }
    row = ram.system_ram(_c("G", 0.02, 50.0), sup)
    ao = 1.0 / (1.0 + 100.0 / 2450.0 + 0.01)
    assert row.operational == pytest.approx(ao)
    lam, f_pm = 1.0 / 2450.0, 2.0 / 8760.0
    mtbm = 1.0 / (lam + f_pm)
    m_bar = (lam * 100.0 + f_pm * 43.8) / (lam + f_pm)
    assert row.operational == pytest.approx(mtbm / (mtbm + m_bar))
    # MDT is the corrective one: repair + logistic delay, no planned outages.
    assert row.mdt_h == pytest.approx(100.0)
    # Planned hours that land as extra block downtime.
    a_corr = 2450.0 / 2550.0
    assert row.pm_h_per_yr == pytest.approx((a_corr - ao) * 8760.0)
    assert 0.0 < row.pm_h_per_yr < 87.6


def test_a_perfect_and_a_failed_component():
    perfect = ram.system_ram(_c("P", 0.0))
    assert perfect.inherent == 1.0 and math.isinf(perfect.mtbf_h)
    assert perfect.mttr_h == 0.0
    assert perfect.as_dict()["mtbf_h"] is None
    dead = ram.system_ram(_c("D", 1.0))
    assert dead.inherent == 0.0 and math.isinf(dead.mttr_h)
    assert dead.as_dict()["mttr_h"] is None


def test_spares_wait_alone_lowers_operational_availability():
    row = ram.system_ram(_c("G", 0.02, 50.0), {"G": Support(spares_wait_h=50.0)})
    assert row.operational == pytest.approx(2450.0 / 2550.0)
    assert row.mdt_h == pytest.approx(100.0)


def test_zero_support_leaves_ao_exactly_ai():
    """Exact equality over a seeded sweep: about a third of these pairs come
    out a float ulp apart if they go through the operational formula instead
    of the zero-support path."""
    import numpy as np

    rng = np.random.default_rng(43)
    for _ in range(200):
        q, mttr = float(rng.uniform(0.001, 0.5)), float(rng.uniform(1.5, 500.0))
        row = ram.system_ram(_c("G", q, mttr))
        assert row.operational == row.inherent, (q, mttr)


def test_a_perfect_unit_with_delays_stays_perfect():
    row = ram.system_ram(_c("P", 0.0), {"P": Support(logistic_delay_h=24.0)})
    assert row.operational == 1.0 and row.mdt_h == 0.0


def test_a_failed_unit_with_support_stays_failed():
    sup = {
        "D": Support(
            logistic_delay_h=5.0,
            planned_hours_per_year=10.0,
            planned_events_per_year=1.0,
        )
    }
    row = ram.system_ram(_c("D", 1.0), sup)
    assert row.operational == 0.0 and row.inherent == 0.0


def test_planned_only_unit_goes_down_for_its_planned_outages():
    sup = {"P": Support(planned_hours_per_year=48.0, planned_events_per_year=2.0)}
    row = ram.system_ram(_c("P", 0.0), sup)
    assert row.inherent == 1.0
    assert row.operational == pytest.approx(1.0 / (1.0 + 48.0 / 8760.0))
    assert row.mdt_h == 0.0  # it never fails
    assert row.pm_h_per_yr == pytest.approx(8760.0 * (1 - 1 / (1 + 48.0 / 8760.0)))


def test_series_and_parallel_frequency_by_hand():
    # A: q 0.01, MTTR 10 ⇒ f_A = 0.99·0.01/(10·0.99) = 0.001 /h; B: q 0.02,
    # MTTR 20 ⇒ f_B = 0.001 /h.
    a, b = _c("A", 0.01, 10.0), _c("B", 0.02, 20.0)
    ser = ram.system_ram(rbd.Series("S", (a, b)))
    # f = A_B·f_A + A_A·f_B = 0.98e-3 + 0.99e-3.
    assert 1.0 / (ser.mtbf_h + ser.mttr_h) == pytest.approx(0.00197, rel=1e-12)
    assert ser.inherent == pytest.approx(0.9702, rel=1e-12)
    par = ram.system_ram(rbd.Parallel("P", (a, b)))
    # f = U_B·f_A + U_A·f_B = 0.02e-3 + 0.01e-3.
    assert 1.0 / (par.mtbf_h + par.mttr_h) == pytest.approx(3e-5, rel=1e-12)
    assert par.mttr_h == pytest.approx(2e-4 / 3e-5, rel=1e-12)


# ── the series-parallel example, by hand ──────────────────────────────────


def _example():
    feeds = rbd.Parallel("Feeds", (_c("F1", 0.01), _c("F2", 0.01)))
    gens = rbd.KofN(
        "Gens", (_c("G1", 0.05, 20.0), _c("G2", 0.05, 20.0), _c("G3", 0.05, 20.0)), k=2
    )
    return rbd.Series("System", (feeds, gens, _c("T", 0.001, 100.0)))


def test_series_parallel_example_matches_the_hand_calculation():
    rows = {r.name: r for r in ram.block_ram(_example())}
    # Feeders: λ = q/(MTTR(1−q)) = 0.01/9.9; f = A·λ = 0.001 /h each.
    # Parallel pair: U = 1e-4, f = U·Σfᵢ/Uᵢ = 1e-4·2·0.1 = 2e-5 /h.
    assert rows["Feeds"].inherent == pytest.approx(1 - 1e-4)
    f_feeds = 2e-5
    assert rows["Feeds"].mttr_h == pytest.approx(1e-4 / f_feeds)  # 5 h
    # Generators: f_g = 0.95·0.05/(20·0.95) = 0.0025 /h each. 2-of-3:
    # A = a³ + 3a²q; f = 3·(2·a·q)·f_g (a child is critical iff exactly one
    # of the other two is down).
    a, q, f_g = 0.95, 0.05, 0.0025
    a_gens = a**3 + 3 * a**2 * q
    f_gens = 3 * (2 * a * q) * f_g
    assert rows["Gens"].inherent == pytest.approx(a_gens)
    assert rows["Gens"].mtbf_h == pytest.approx(a_gens / f_gens)
    # Transformer: f_t = 0.999·0.001/(100·0.999) = 1e-5 /h.
    a_t, f_t = 0.999, 1e-5
    a_sys = (1 - 1e-4) * a_gens * a_t
    f_sys = a_sys * (f_feeds / (1 - 1e-4) + f_gens / a_gens + f_t / a_t)
    sys = rows["System"]
    assert sys.inherent == pytest.approx(a_sys, rel=1e-12)
    assert sys.inherent == pytest.approx(rbd.availability(_example()), abs=1e-15)
    assert sys.mtbf_h == pytest.approx(a_sys / f_sys, rel=1e-12)
    assert sys.mttr_h == pytest.approx((1 - a_sys) / f_sys, rel=1e-12)
    assert sys.inherent == pytest.approx(sys.mtbf_h / (sys.mtbf_h + sys.mttr_h))


def _brute_force(b) -> tuple[float, float]:
    """Exact (A, f) by enumerating every state of independent components:
    f = Σ_states P(state)·Σ_{i up, system up, system down if i fails} λᵢ."""
    comps = rbd.components(b)
    lam = {c.name: rbd._rates(c)[0] for c in comps}
    a_tot = f_tot = 0.0
    for state in itertools.product((True, False), repeat=len(comps)):
        up = dict(zip((c.name for c in comps), state))
        p = math.prod((1 - c.q) if up[c.name] else c.q for c in comps)
        if not _up(b, up):
            continue
        a_tot += p
        for name, is_up in up.items():
            if is_up and not _up(b, {**up, name: False}):
                f_tot += p * lam[name]
    return a_tot, f_tot


def _up(b, up):
    if isinstance(b, rbd.Component):
        return up[b.name]
    kids = [_up(c, up) for c in b.children]
    if isinstance(b, rbd.Series):
        return all(kids)
    if isinstance(b, rbd.Parallel):
        return any(kids)
    w, thr = rbd._weights_threshold(b)
    return sum(wi for wi, k in zip(w, kids) if k) >= thr - rbd.MW_TOL


def test_system_frequency_matches_state_enumeration():
    tree = rbd.Series(
        "S",
        (
            rbd.KofN(
                "Fleet",
                (_c("A", 0.03, 30, 10), _c("B", 0.04, 40, 20), _c("C", 0.02, 25, 15)),
                threshold_mw=25.0,
            ),
            rbd.Parallel(
                "Cool",
                (
                    _c("K1", 0.01, 8),
                    rbd.Series("Path", (_c("K2", 0.02, 12), _c("K3", 0.005, 6))),
                ),
            ),
        ),
    )
    a, f = _brute_force(tree)
    sys = ram.system_ram(tree)
    assert sys.inherent == pytest.approx(a, rel=1e-12)
    assert sys.mtbf_h == pytest.approx(a / f, rel=1e-12)


def test_standby_frequency_is_its_chain_flow_into_the_down_state():
    sb = rbd.Standby(
        "UPS", _c("P", 0.01, 10), _c("S", 0.02, 20), switch_failure_prob=0.05
    )
    row = ram.system_ram(sb)
    r = rbd.standby_rates(sb)
    pi = rbd.mc.ctmc_stationary(r)
    # Up-crossings equal down-crossings in steady state: flow out of BOTH_DOWN.
    f_out = pi[rbd.SB_BOTH_DOWN] * r[rbd.SB_BOTH_DOWN].sum()
    assert row.inherent == pytest.approx(rbd.availability(sb), abs=1e-15)
    assert row.mttr_h == pytest.approx((1 - row.inherent) / f_out, rel=1e-9)
    names = [x.name for x in ram.block_ram(sb)]
    assert names == ["P", "S", "UPS"]


def test_a_standby_block_is_one_unit_in_its_parent():
    sb = rbd.Standby(
        "UPS", _c("P", 0.01, 10), _c("S", 0.02, 20), switch_failure_prob=0.05
    )
    t = _c("T", 0.001, 100.0)
    rows = {r.name: r for r in ram.block_ram(rbd.Series("Sys", (sb, t)))}
    a_sb, f_sb = rows["UPS"].inherent, 1 / (rows["UPS"].mtbf_h + rows["UPS"].mttr_h)
    a_sys = a_sb * 0.999
    f_sys = a_sys * (f_sb / a_sb + 1e-5 / 0.999)
    assert 1 / (rows["Sys"].mtbf_h + rows["Sys"].mttr_h) == pytest.approx(
        f_sys, rel=1e-12
    )


def test_system_frequency_agrees_with_the_hourly_mc():
    """Up→down crossings counted on the paths ``rbd.simulate`` builds (the
    MC's own unit chains, seed pinned)."""
    import numpy as np

    tree = rbd.Series(
        "S",
        (rbd.Parallel("P", (_c("A", 0.05, 10), _c("B", 0.05, 10))), _c("C", 0.01, 5)),
    )
    comps = rbd.components(tree)
    draws, hours = 200, 8760
    states = rbd.mc.sample_unit_states(comps, hours, draws, np.random.SeedSequence(1))
    up = rbd._up_paths(tree, {c.name: states[i] for i, c in enumerate(comps)}, {})
    per_draw = np.logical_and(up[:, :-1], ~up[:, 1:]).sum(axis=1) / (hours - 1)
    se = per_draw.std(ddof=1) / np.sqrt(draws)
    sys = ram.system_ram(tree)
    f = 1.0 / (sys.mtbf_h + sys.mttr_h)
    # Within 4 standard errors of the per-draw crossing rate (~1 in 16,000
    # false alarms for a normal mean).
    assert abs(per_draw.mean() - f) < 4 * se


# ── operational tree ──────────────────────────────────────────────────────


def test_operational_tree_uses_each_components_operational_form():
    sup = {
        "F1": Support(logistic_delay_h=40.0),
        "T": Support(
            spares_wait_h=200.0,
            planned_hours_per_year=24.0,
            planned_events_per_year=1.0,
        ),
    }
    rows = {r.name: r for r in ram.block_ram(_example(), sup)}
    ao = {n: rows[n].operational for n in ("F1", "F2", "G1", "T")}
    a_feeds = 1 - (1 - ao["F1"]) * (1 - ao["F2"])
    g = ao["G1"]
    a_gens = g**3 + 3 * g**2 * (1 - g)
    assert rows["System"].operational == pytest.approx(a_feeds * a_gens * ao["T"])
    assert rows["System"].operational < rows["System"].inherent
    assert rows["F2"].operational == pytest.approx(rows["F2"].inherent)
    assert rows["System"].pm_h_per_yr > 0.0 and rows["Feeds"].pm_h_per_yr == 0.0


def test_planned_outage_on_one_parallel_leg_by_hand():
    """Leg A: q 0.01, MTTR 10 h, PM 43.8 h/yr in two outages (p = 0.005), so
    Ao_A = 1/(1 + 0.01/0.99 + 0.005) and Ac_A = 0.99; leg B has no support."""
    legs = (_c("A", 0.01, 10.0), _c("B", 0.01, 10.0))
    sup = {"A": Support(planned_hours_per_year=43.8, planned_events_per_year=2.0)}
    rows = {r.name: r for r in ram.block_ram(rbd.Parallel("P", legs), sup)}
    # Leg: (Ac − Ao)·8760 = (0.99 − Ao_A)·8760.
    assert rows["A"].pm_h_per_yr == pytest.approx(42.71693119060626, rel=1e-9)
    # Block: the planned outage counts only while B is down, (1 − Ao_A − 0.01)·0.01·8760.
    assert rows["P"].pm_h_per_yr == pytest.approx(0.4271693119060634, rel=1e-9)
    assert rows["P"].operational == pytest.approx(0.9998512363799194, rel=1e-12)
    assert rows["B"].pm_h_per_yr == 0.0


def test_operational_component_keeps_availability_and_frequency():
    c = _c("G", 0.02, 50.0)
    s = Support(
        logistic_delay_h=10.0, planned_hours_per_year=40.0, planned_events_per_year=4.0
    )
    eq = ram.operational_component(c, s)
    a, f = ram._operational_af(c, s)
    assert 1 - eq.q == pytest.approx(a)
    assert ram._component_af(eq)[1] == pytest.approx(f)


# ── validation ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sup, msg",
    [
        ({"X": Support()}, "not in the diagram"),
        ({"G": Support(logistic_delay_h=-1.0)}, "logistic_delay_h"),
        ({"G": Support(spares_wait_h=float("nan"))}, "spares_wait_h"),
        ({"G": Support(planned_hours_per_year=10.0)}, "both hours"),
        ({"G": Support(planned_events_per_year=1.0)}, "both hours"),
        (
            {"G": Support(planned_hours_per_year=8760.0, planned_events_per_year=1)},
            "under 8760",
        ),
        ({"G": Support(logistic_delay_h="5")}, "not a number"),
        ({"G": Support(logistic_delay_h=True)}, "not a number"),
        ({"G": Support(spares_wait_h=float("inf"))}, "spares_wait_h"),
        (
            {"G": Support(planned_hours_per_year=-1.0, planned_events_per_year=1)},
            "planned_hours_per_year",
        ),
        ({"G": {"logistic_delay_h": 1.0}}, "must be a Support"),
    ],
)
def test_bad_support_is_refused_by_name(sup, msg):
    with pytest.raises(ram.SupportError, match=msg):
        ram.block_ram(_c("G", 0.02), sup)


def test_support_on_a_standby_member_is_refused():
    sb = rbd.Series(
        "Sys", (rbd.Standby("UPS", _c("P", 0.01), _c("S", 0.02)), _c("T", 0.001))
    )
    with pytest.raises(ram.SupportError, match=r"standby.*\['S'\]"):
        ram.block_ram(sb, {"S": Support(logistic_delay_h=5.0)})
    assert ram.system_ram(sb, {"T": Support(logistic_delay_h=5.0)}).operational > 0


# ── the template ──────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def dc_model():
    from project_templates import eh_templates as T

    n = T.BUILDERS["eh_datacenter"]()
    # The servers alone, as pinned; the template marks its cooling too (``test_critical_load``).
    n.loads["eh_critical"] = False
    return rbd.template_rbd(n)


def test_template_table_ends_with_the_system_row(dc_model):
    table = ram.ram_table(dc_model)
    sys = table[-1]
    assert sys["block"] == dc_model.root.name
    assert sys["inherent_availability"] == pytest.approx(
        rbd.availability(dc_model.root), abs=1e-12
    )
    # No support data on the template: Ao = Ai = issue 14's value (59.1 h/yr).
    from tests.test_adequacy_bop import data_centre_by_hand

    assert sys["inherent_availability"] == pytest.approx(
        data_centre_by_hand(), abs=1e-9
    )
    assert sys["operational_availability"] == pytest.approx(
        sys["inherent_availability"], abs=1e-15
    )
    assert {r["block"] for r in table} >= {
        c.name for c in rbd.components(dc_model.root)
    }
    left_out = {row.get("name") for row in dc_model.not_credited}
    assert not left_out & {r["block"] for r in table}
    for r in table:
        assert set(r) == {
            "block",
            "kind",
            "mtbf_h",
            "mttr_h",
            "mdt_h",
            "pm_h_per_yr",
            "inherent_availability",
            "operational_availability",
        }
