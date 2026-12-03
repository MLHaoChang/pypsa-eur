"""Balance-of-plant and protection blocks (DC study chain issue 14).

Every library row has a sourced rate and repair time; a protection block
changes system availability exactly as its closed form predicts; the template
diagram gains the blocks from topology, with its before/after pinned.
"""

from __future__ import annotations

import math

import pytest

from services.adequacy import bop, rbd
from services.adequacy.rbd import Component, KofN, Parallel, Series


def _c(name, q, mttr=10.0, cap=0.0):
    return Component(name, q, mttr, cap)


# ── the library ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(bop.BOP_LIBRARY))
def test_every_row_has_a_sourced_rate_and_repair_time(kind):
    row = bop.BOP_LIBRARY[kind]
    assert math.isfinite(row.failure_rate_per_year)
    assert row.failure_rate_per_year >= 0.0
    assert math.isfinite(row.mttr_hours) and row.mttr_hours >= 1.0
    assert row.source.strip() and row.label.strip()
    assert row.provenance == "assumed"


def test_the_issue_classes_are_all_in_the_library():
    assert {
        "step_up_transformer",
        "mv_switchgear",
        "gas_supply_line",
        "fuel_storage_onsite",
        "cooling_unit",
        "controls_scada",
        "protection_spurious_trip",
        "protection_restore",
    } <= set(bop.BOP_LIBRARY)
    assert 0.0 < bop.PROTECTION_FAIL_TO_TRIP_PROB < 1.0
    assert bop.PROTECTION_FAIL_TO_TRIP_SOURCE.startswith("assumed")


def test_unavailability_is_the_textbook_two_state_form():
    # λ = 2 /yr, r = 438 h: λr = 876 h/yr, q = 876 / 9636 = 1/11.
    assert bop.unavailability(2.0, 438.0) == pytest.approx(1 / 11, abs=1e-15)
    assert bop.unavailability(0.0, 5.0) == 0.0
    for bad in ((-1.0, 5.0), (math.nan, 5.0), (1.0, 0.0), (1.0, math.inf)):
        with pytest.raises(ValueError):
            bop.unavailability(*bad)


def test_a_component_reads_back_its_library_rate():
    c = bop.bop_component("mv_switchgear", "sw")
    assert c.q == pytest.approx(0.0036 * 83.0 / (8760.0 + 0.0036 * 83.0), abs=1e-18)
    assert c.mttr_hours == 83.0
    assert bop.failure_rate_per_year(c) == pytest.approx(0.0036, rel=1e-12)
    assert c.source.startswith("library (assumed): IEEE Std 493")


def test_an_override_replaces_the_value_and_the_source():
    c = bop.bop_component("step_up_transformer", "t", mttr_hours=48.0)
    assert c.q == pytest.approx(bop.unavailability(0.0062, 48.0), abs=1e-18)
    assert c.source == "user override"
    c = bop.bop_component("step_up_transformer", "t", failure_rate_per_year=0.1)
    assert c.q == pytest.approx(bop.unavailability(0.1, 336.0), abs=1e-18)


def test_cooling_plant_is_n_plus_one_and_controls_a_hot_pair():
    cool = bop.cooling_plant()
    assert isinstance(cool, KofN) and cool.k == 2 and len(cool.children) == 3
    q = bop.unavailability(1.0, 24.0)
    a = 1 - q
    assert rbd.availability(cool) == pytest.approx(3 * a**2 - 2 * a**3, abs=1e-15)
    ctl = bop.controls()
    assert isinstance(ctl, Parallel) and len(ctl.children) == 2
    qc = bop.unavailability(0.1, 8.0)
    assert rbd.availability(ctl) == pytest.approx(1 - qc**2, abs=1e-15)
    assert isinstance(bop.controls(units=1), Component)
    with pytest.raises(ValueError):
        bop.cooling_plant(units=2, needed=3)
    with pytest.raises(ValueError):
        bop.controls(units=0)


# ── protection: the acceptance closed form ────────────────────────────────


def test_fail_to_trip_rate_is_p_times_the_zone_rates():
    # Zones with λ 1, 2 and 5 /yr; MTTR 10 h → q = λ·10/(8760 + λ·10).
    zones = [_c(f"z{lam}", bop.unavailability(lam, 10.0)) for lam in (1.0, 2.0, 5.0)]
    failed = Component("unknown", 1.0, math.nan)  # fails closed: no rate
    ftt = bop.protection_fail_to_trip("ftt", zones + [failed], prob=0.01)
    lam = 0.01 * 8.0  # p · Σλ
    assert bop.failure_rate_per_year(ftt) == pytest.approx(lam, rel=1e-12)
    assert ftt.mttr_hours == 4.0
    assert ftt.q == pytest.approx(lam * 4.0 / (8760.0 + lam * 4.0), abs=1e-18)
    assert "3 zones" in ftt.note
    assert bop.protection_fail_to_trip("none", zones, prob=0.0).q == 0.0
    with pytest.raises(ValueError):
        bop.protection_fail_to_trip("bad", zones, prob=1.5)


def test_adding_a_protection_block_changes_availability_as_its_closed_form():
    supply = KofN(
        "supply",
        (_c("g1", 0.05, 24, 10.0), _c("g2", 0.05, 24, 10.0), _c("g3", 0.05, 24, 10.0)),
        threshold_mw=20.0,
    )
    feeder = _c("feeder", 0.002, 100.0)
    before = Series("System", (supply, feeder))
    a0 = rbd.availability(before)
    zones = rbd.components(before)
    ftt = bop.protection_fail_to_trip("ftt", zones, prob=0.01, restore_hours=4.0)
    spur = bop.protection_spurious_trip("spur")
    after = Series("System", (supply, feeder, ftt, spur))

    # By hand from the literals: λ_i = 8760·q/((1−q)·r).
    lam = 0.01 * (3 * 8760 * 0.05 / (0.95 * 24) + 8760 * 0.002 / (0.998 * 100))
    q_ftt = lam * 4.0 / (8760.0 + lam * 4.0)
    q_spur = 0.05 * 2.0 / (8760.0 + 0.05 * 2.0)
    assert rbd.availability(after) == pytest.approx(
        a0 * (1 - q_ftt) * (1 - q_spur), abs=1e-15
    )
    assert rbd.availability(after) < a0


# ── the template ──────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def dc_network():
    from project_templates import eh_templates as T

    return T.BUILDERS["eh_datacenter"]()


def test_template_gains_the_balance_of_plant(dc_network):
    m = rbd.template_rbd(dc_network)
    names = [b.name for b in m.root.children]
    assert names == [
        "Supply at dc_mv",
        "Feeders to it_bus",
        "MV switchgear (dc_mv)",
        "Cooling plant",
        "Controls / SCADA",
        "Protection failure to trip (dc_mv)",
        "Protection spurious trip (dc_mv)",
    ]
    supply = m.root.children[0]
    grid, gas = supply.children
    assert grid.name == "Grid interface (grid_import)"
    fuel, pool = gas.children
    assert fuel.name == "Gas supply line (site lateral) (dc_mv)"
    # The pool must reach the source demand alone: all four 10 MW units.
    demand = m.assumptions["source_demand_mw"]
    assert pool.threshold_mw == pytest.approx(demand)
    assert rbd.capacity_mw(gas) == pytest.approx(demand)
    assert [u.name for u in pool.children] == [
        f"genset_{i} with step-up" for i in range(1, 5)
    ]
    assert [c.name for c in pool.children[0].children] == [
        "genset_1",
        "genset_1 step-up transformer",
    ]
    # Fail-to-trip covers every supply and feeder zone (2 grid + 1 fuel +
    # 4 units + 4 transformers + 1 feeder).
    assert "12 zones" in m.root.children[5].note
    assert m.assumptions["balance_of_plant"]["fuel_paths"] == ["gas_supply_line"]
    # Every leaf carries a source.
    assert all(c.source for c in rbd.components(m.root))


def test_template_before_and_after(dc_network):
    bare = rbd.template_rbd(dc_network, balance_of_plant=False)
    full = rbd.template_rbd(dc_network)
    # Before (issue 13): 0.994770877718067, 45.8 h/yr down.
    assert rbd.availability(bare.root) == pytest.approx(0.994770877718067, abs=1e-12)
    # After (issue 14): 48.3 h/yr down.
    assert rbd.availability(full.root) == pytest.approx(0.9944867600974753, abs=1e-12)


def test_template_with_bop_agrees_with_the_mc(dc_network):
    m = rbd.template_rbd(dc_network)
    cc = rbd.cross_check(m.root, hours=8760, draws=200, seed=0)
    assert cc.agrees, cc


def test_units_without_a_fuel_path_or_on_a_lv_bus(dc_network):
    n = dc_network.copy()
    n.generators.loc[["genset_1", "genset_2", "genset_3", "genset_4"], "carrier"] = (
        "hydro"
    )
    n.buses.loc["dc_mv", "v_nom"] = 0.4
    m = rbd.template_rbd(n)
    supply = m.root.children[0]
    assert [c.name for c in supply.children[1:]] == [f"genset_{i}" for i in range(1, 5)]
    assert m.assumptions["balance_of_plant"]["step_up_transformers"] is False
    assert m.assumptions["balance_of_plant"]["fuel_paths"] == []


def test_oil_units_draw_on_site_storage(dc_network):
    n = dc_network.copy()
    n.generators.loc[["genset_1", "genset_2", "genset_3", "genset_4"], "carrier"] = (
        "diesel"
    )
    m = rbd.template_rbd(n)
    gas = m.root.children[0].children[1]
    assert gas.children[0].name == "On-site fuel storage and transfer (dc_mv)"
    assert gas.children[0].mttr_hours == 24.0
