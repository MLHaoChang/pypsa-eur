"""Balance-of-plant and protection blocks (DC study chain issue 14).

Every library row has a sourced rate and repair time; a protection block
changes system availability exactly as its closed form predicts; the template
diagram gains the blocks from topology, with its before/after pinned.
"""

from __future__ import annotations

import dataclasses
import math

import pytest

from services.adequacy import bop, rbd
from services.adequacy.rbd import Component, KofN, Parallel, Series


def _c(name, q, mttr=10.0, cap=0.0):
    return Component(name, q, mttr, cap)


def data_centre_by_hand(balance_of_plant=True) -> float:
    """The data centre's availability from the numbers alone, at the bad ends (h/yr = failures x hours): the grid
    connection or all four engines carry the load, behind one site transformer."""

    def typed(failures, hours):
        return 1 - failures * hours / 8760

    def library(failures, hours):  # a rate per year of running time
        return 8760 / (8760 + failures * hours)

    bop_on = float(balance_of_plant)
    grid = (1 - 7.506e-6) * typed(1, 0.0283 * 3311 + 95 / 24)
    engine = typed(2.26, 478.0) * library(0.0062 * bop_on, 336.0)
    gas_line = library(bop_on, 0.0064 * 176.1 / 60 + 4 / 60)
    supply = 1 - (1 - grid) * (1 - engine**4 * gas_line)
    transformer = typed(0.0283, 3311)  # no spare on site: 93.7 h/yr in the bad case
    total = supply * transformer
    if balance_of_plant:
        cooling, controls = library(1.0, 24.0), library(0.1, 8.0)
        total *= library(0.0036, 83.0) * library(0.05, 2.0)
        total *= cooling**3 + 3 * cooling**2 * (1 - cooling)
        total *= 1 - (1 - controls) ** 2
        # One in a hundred failures of ten zones is not cleared: 4 h each.
        engines = 4 * (2.26 / typed(2.26, 478.0) + 0.0062)
        connection = (0.0283 + 1 / 24) / typed(1, 0.0283 * 3311 + 95 / 24)
        total *= library(0.01 * (engines + connection + 0.0283 / transformer), 4.0)
    return total


# ── the library ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(bop.BOP_LIBRARY))
def test_every_row_has_a_sourced_rate_and_repair_time(kind):
    row = bop.BOP_LIBRARY[kind]
    assert math.isfinite(row.failure_rate_per_year)
    assert row.failure_rate_per_year >= 0.0
    assert math.isfinite(row.mttr_hours) and row.mttr_hours >= 1.0
    # Acceptance 1: the rate and the repair time each carry a source.
    assert row.rate_source.strip() and row.repair_source.strip()
    assert row.label.strip()
    assert row.provenance == "assumed"
    assert any(
        x in row.source for x in ("IEEE", "Netbeheer Nederland", "Donnell", "no source")
    )


@pytest.mark.parametrize("kind", sorted(bop.BOP_LIBRARY))
def test_no_row_is_better_at_its_bad_end(kind):
    row = bop.BOP_LIBRARY[kind]
    if row.bad is None:
        assert not row.bad_source and bop.bad_end(kind) is None
        return
    assert row.bad.failures_per_year >= row.failure_rate_per_year
    assert row.bad.hours_to_repair >= row.mttr_hours
    assert row.bad_source.strip()


def test_a_bad_end_better_than_the_row_is_refused():
    row = bop.BOP_LIBRARY["mv_switchgear"]
    for bad in (bop.End(1 / 210, 82.0), bop.End(0.001, 168.0)):
        with pytest.raises(ValueError, match="at least as bad"):
            dataclasses.replace(row, bad=bad)


@pytest.mark.parametrize(
    "kind, years, hours, per_year",
    [
        ("mv_switchgear", 210, 168.0, 0.80),
        ("mv_board_per_connection", 650, 87.0, 0.134),
        ("mv_breaker_short_circuit", 1000, 5.2, 0.005),
        ("protection_spurious_trip", 15, 4.0, 0.267),
        ("cooling_unit", 1, 24.0, 24.0),
        ("mv_cable_per_km", 33.4, 168.0, 5.03),
        ("mv_cable_termination", 1130, 451.0, 0.40),
    ],
)
def test_the_bad_ends_are_those_gk_a2_chose(kind, years, hours, per_year):
    bad = bop.bad_end(kind)
    assert (bad.failures_per_year, bad.hours_to_repair) == (1 / years, hours)
    # Hours a year, as in the table of the assumed ranges.
    assert bad.failures_per_year * hours == pytest.approx(per_year, rel=6e-3, abs=5e-4)


def test_the_two_board_rows_are_a_connection_of_a_board():
    # Issue 01 of the integrated design, condition 9: 0.103 h a year, 0.139 at worst.
    kinds = ("mv_board_per_connection", "mv_breaker_short_circuit")
    rows = [bop.BOP_LIBRARY[k] for k in kinds]
    normal = sum(x.failure_rate_per_year * x.mttr_hours for x in rows)
    bad = sum(x.bad.failures_per_year * x.bad.hours_to_repair for x in rows)
    assert (round(normal, 3), round(bad, 3)) == (0.103, 0.139)


def test_a_fault_that_is_not_cleared_has_a_bad_end_too():
    p, bad = bop.PROTECTION_FAIL_TO_TRIP_PROB, bop.PROTECTION_FAIL_TO_TRIP_PROB_BAD
    assert (p, bad) == (0.01, 0.06)
    assert "p. 51" in bop.PROTECTION_FAIL_TO_TRIP_BAD_SOURCE
    assert bop.bad_end("protection_restore") == bop.End(0.0, 4.0)


def test_a_value_of_the_user_stands_for_both_ends():
    assert bop.bad_end("mv_switchgear", mttr_hours=24.0) == bop.End(1 / 210, 24.0)
    assert bop.bad_end("mv_switchgear", failure_rate_per_year=0.0) == bop.End(0, 168)
    # A row without a bad end has one once the user gives both values.
    assert bop.bad_end("controls_scada", mttr_hours=2.0) is None
    both = bop.bad_end("controls_scada", failure_rate_per_year=0.2, mttr_hours=2.0)
    assert both == bop.End(0.2, 2.0)
    with pytest.raises(ValueError):
        bop.bad_end("mv_switchgear", failure_rate_per_year=-1.0)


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
    assert c.source.startswith("library (assumed): λ: IEEE Std 493")
    assert "repair: IEEE Std 493" in c.source


def test_an_override_replaces_the_value_and_the_source():
    c = bop.bop_component("step_up_transformer", "t", mttr_hours=48.0)
    assert c.q == pytest.approx(bop.unavailability(0.0062, 48.0), abs=1e-18)
    # Only the overridden value loses its library citation.
    assert "λ: IEEE Std 493" in c.source and c.source.endswith("repair: user override")
    c = bop.bop_component("step_up_transformer", "t", failure_rate_per_year=0.1)
    assert c.q == pytest.approx(bop.unavailability(0.1, 336.0), abs=1e-18)


def test_the_step_up_repair_time_says_it_is_an_assumption():
    # OUTAGE-DATA-1: 336 h is no published figure, so its text says so. The
    # values stay.
    row = bop.BOP_LIBRARY["step_up_transformer"]
    assert (row.failure_rate_per_year, row.mttr_hours) == (0.0062, 336.0)
    assert row.repair_source.startswith("assumed 336 h (two weeks), no source")
    assert "IEEE" not in row.repair_source


# ── OUTAGE-DATA-1: rows read in Bollen 1993 ───────────────────────────────

BOLLEN = "TU Eindhoven report 93-E-276 (1993)"


@pytest.mark.parametrize(
    "kind, rate, hours, table",
    [
        ("power_transformer_above_10mva", 1 / 65, 1178.5, "Table 3, p. 7"),
        ("mv_cable_per_km", 1 / 49.4, 95.5, "Table 42, p. 94"),
        ("mv_cable_termination", 1 / 3300, 25.0, "Table 46, p. 99"),
    ],
)
def test_the_rows_read_in_bollen_name_the_report_and_the_page(kind, rate, hours, table):
    row = bop.BOP_LIBRARY[kind]
    assert row.failure_rate_per_year == pytest.approx(rate, rel=1e-12)
    assert row.mttr_hours == hours
    for text in (row.rate_source, row.repair_source):
        # The report that was read, not only the survey it quotes.
        assert BOLLEN in text and "as reported in" in text and table in text


def test_a_transformer_is_repaired_unless_a_spare_is_on_site():
    kind = "power_transformer_above_10mva"
    repaired = bop.bop_component(kind, "t")
    assert repaired.mttr_hours == 1178.5
    # Hand check: λr = 1178.5 / 65 = 18.1308 h; q = 18.1308 / 8778.1308.
    assert repaired.q == pytest.approx(18.130769 / 8778.130769, rel=1e-7)
    assert repaired.q * 8760.0 == pytest.approx(18.09, abs=5e-3)


def test_a_spare_on_site_uses_the_replacement_time():
    kind = "power_transformer_above_10mva"
    swapped = bop.bop_component(kind, "t", spare_on_site=True)
    assert swapped.mttr_hours == 192.0
    assert swapped.q == pytest.approx(bop.unavailability(1 / 65, 192.0), abs=1e-18)
    assert "spare" in swapped.source and BOLLEN in swapped.source


def test_a_row_without_a_replacement_time_refuses_a_spare_by_name():
    with pytest.raises(ValueError, match="step_up_transformer.*no replacement time"):
        bop.bop_component("step_up_transformer", "t", spare_on_site=True)
    # A typed repair time and a spare are two answers to one question.
    with pytest.raises(ValueError, match="spare"):
        bop.bop_component(
            "power_transformer_above_10mva", "t", mttr_hours=10.0, spare_on_site=True
        )


def test_parts_in_series_add_their_rates_and_weigh_their_repair_times():
    lam, r = bop.series_rate_and_repair([(0.5, 10.0), (1.5, 2.0)])
    assert lam == pytest.approx(2.0, abs=1e-15)
    assert r == pytest.approx((0.5 * 10.0 + 1.5 * 2.0) / 2.0, abs=1e-15)  # 4 h
    for bad in ([], [(0.0, 5.0)], [(-1.0, 5.0), (2.0, 5.0)], [(1.0, 0.0)]):
        with pytest.raises(ValueError):
            bop.series_rate_and_repair(bad)


def test_a_cable_feeder_is_its_length_and_its_terminations():
    lam, r = bop.cable_feeder(1.0)
    # Hand check: 1/49.4 + 2/3300 = 0.0208490 a year; Σλr = 1.93320 + 0.01515
    # = 1.94835 h/yr; 1.94835 / 0.0208490 = 93.45 h.
    assert lam == pytest.approx(0.020849, abs=5e-7)
    assert r == pytest.approx(93.45, abs=5e-3)
    assert bop.unavailability(lam, r) * 8760.0 == pytest.approx(1.95, abs=5e-3)
    # The length scales the cable, not the terminations.
    lam2, r2 = bop.cable_feeder(2.0)
    assert lam2 == pytest.approx(2 / 49.4 + 2 / 3300, rel=1e-12)
    assert lam2 * r2 == pytest.approx(2 * 95.5 / 49.4 + 2 * 25.0 / 3300, rel=1e-12)
    for bad in (0.0, -1.0, math.nan, math.inf):
        with pytest.raises(ValueError, match="length"):
            bop.cable_feeder(bad)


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
    assert "3 zones" in ftt.note and "skipped (assumed failed): unknown" in ftt.note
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
    """The servers alone critical, so the gas units can carry the demand without the
    grid; the template marks its cooling too (``test_critical_load``)."""
    from project_templates import eh_templates as T

    n = T.BUILDERS["eh_datacenter"]()
    n.loads["eh_critical"] = False
    return n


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
    # Fail-to-trip covers the protected zones: the grid import link, 4 units,
    # 4 step-up transformers and the feeder; not the gas line or the remote
    # grid generator.
    assert "10 zones" in m.root.children[5].note
    assert m.assumptions["balance_of_plant"]["fuel_paths"] == ["gas_supply_line"]
    # Every leaf carries a source.
    assert all(c.source for c in rbd.components(m.root))


def test_template_before_and_after(dc_network):
    bare = rbd.template_rbd(dc_network, balance_of_plant=False)
    full = rbd.template_rbd(dc_network)
    # Without the balance of plant: 58.0 h/yr down, at the bad ends of the assumed
    # failure data (20.1 with the typed values before ASSUMED-RANGE-1).
    assert rbd.availability(bare.root) == pytest.approx(
        data_centre_by_hand(balance_of_plant=False), abs=1e-9
    )
    # With it: 59.1 h/yr down (22.6 before).
    assert rbd.availability(full.root) == pytest.approx(data_centre_by_hand(), abs=1e-9)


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


def test_validation_refuses_bad_inputs_by_name():
    with pytest.raises(ValueError, match="unknown balance-of-plant kind chiller"):
        bop.bop_component("chiller", "x")
    for bad in (
        {"failure_rate_per_year": -0.1},
        {"failure_rate_per_year": math.nan},
        {"mttr_hours": 0.0},
        {"mttr_hours": math.inf},
    ):
        with pytest.raises(ValueError):
            bop.bop_component("mv_switchgear", "x", **bad)
    with pytest.raises(ValueError):
        bop.protection_fail_to_trip("x", [], prob=-0.01)
    with pytest.raises(ValueError):
        bop.protection_fail_to_trip("x", [], prob=math.nan)


# ── C3: the fuel pool is never optimistic ─────────────────────────────────


def _exact_shared_fuel(grid, fuel, units, demand):
    """Brute force over every state: up when the up grid MW plus, with fuel,
    the up units' MW reach the demand."""
    import itertools

    total = 0.0
    leaves = [grid, fuel, *units]
    for states in itertools.product((True, False), repeat=len(leaves)):
        p = 1.0
        for c, up in zip(leaves, states):
            p *= (1 - c.q) if up else c.q
        g_up, f_up, *u_up = states
        mw = grid.capacity_mw * g_up
        if f_up:
            mw += sum(u.capacity_mw for u, up in zip(units, u_up) if up)
        if mw >= demand - rbd.MW_TOL:
            total += p
    return total


@pytest.mark.parametrize(
    "grid_mw, demand, exact",
    [
        (12.0, 10.0, True),  # the grid carries the demand alone
        (0.0, 10.0, True),  # no other supply
        (5.0, 10.0, False),  # partial grid beside a partial pool
        (8.0, 10.0, False),
    ],
)
def test_fuel_pool_is_never_optimistic(grid_mw, demand, exact):
    units = [_c(f"u{i}", 0.1 + 0.05 * i, 10.0, 4.0) for i in range(3)]
    fuel = _c("fuel", 0.02)
    grid = _c("grid", 0.03, 10.0, grid_mw)
    pool = bop.fuel_pool(fuel, units, demand, "Fuel")
    tree = KofN("supply", (grid, pool), threshold_mw=demand)
    want = _exact_shared_fuel(grid, fuel, units, demand)
    got = rbd.availability(tree)
    assert got <= want + 1e-15
    if exact:
        assert got == pytest.approx(want, abs=1e-15)
    else:
        assert got < want


# ── C1: an explicit step-up is used, never doubled ────────────────────────


def test_an_explicit_step_up_is_one_block_not_two(dc_network):
    n = dc_network.copy()
    n.add("Bus", "lv_1", v_nom=0.69, carrier="AC")
    n.generators.at["genset_1", "bus"] = "lv_1"
    n.add("Link", "step_up_1", bus0="lv_1", bus1="dc_mv", p_nom=12.0, efficiency=1.0)
    for col in ("outage_rate_value", "outage_rate_basis", "mttr_hours"):
        if col in n.links.columns:
            n.links.at["step_up_1", col] = n.links.at["site_transformer", col]
    m = rbd.template_rbd(n)
    assert m.assumptions["explicit_step_ups"] == ["lv_1 via step_up_1"]
    names = [c.name for c in rbd.components(m.root)]
    assert "step_up_1" in names
    assert "genset_1 step-up transformer" not in names
    assert names.count("genset_1") == 1
    # The explicit unit still shares the gas line with the others.
    pool = m.root.children[0].children[1].children[1]
    assert [u.name for u in pool.children] == [
        "genset_2 with step-up",
        "genset_3 with step-up",
        "genset_4 with step-up",
        "lv_1 via step_up_1",
    ]
    # Bare diagram: the explicit step-up is credited there too.
    bare = rbd.template_rbd(n, balance_of_plant=False)
    assert "lv_1 via step_up_1" in [c.name for c in bare.root.children[0].children]


def test_a_higher_voltage_bus_is_not_a_step_up(dc_network):
    # Without a grid-import tag the 132 kV grid bus has one branch into the
    # source bus, but it is a step-down: not credited as a unit's step-up.
    n = dc_network.copy()
    n.links.at["grid_import", "eh_role"] = ""
    m = rbd.template_rbd(n, balance_of_plant=False)
    assert m.assumptions["explicit_step_ups"] == []


# ── C2: honest labels ─────────────────────────────────────────────────────


def test_rows_used_and_the_system_note(dc_network):
    m = rbd.template_rbd(dc_network)
    b = m.assumptions["balance_of_plant"]
    assert b["provenance"] == "assumed"
    assert set(b["library_rows"]) == {
        "controls_scada",
        "cooling_unit",
        "gas_supply_line",
        "mv_switchgear",
        "protection_restore",
        "protection_spurious_trip",
        "step_up_transformer",
    }
    assert "PDF p. 3" in b["library_rows"]["gas_supply_line"]["rate_source"]
    assert "336 h" in b["library_rows"]["step_up_transformer"]["repair_source"]
    assert (
        "no on-site spare" in b["library_rows"]["step_up_transformer"]["repair_source"]
    )
    rows = rbd.rbd_table(m)
    assert "balance-of-plant and protection values are assumed" in rows[0]["note"]
    bare = rbd.rbd_table(rbd.template_rbd(dc_network, balance_of_plant=False))
    assert bare[0]["note"] == ""


def test_unknown_voltage_fails_closed_and_unknown_fuel_is_listed(dc_network):
    n = dc_network.copy()
    n.buses.loc["dc_mv", "v_nom"] = math.nan
    n.generators.at["genset_1", "carrier"] = "mystery"
    m = rbd.template_rbd(n)
    b = m.assumptions["balance_of_plant"]
    assert b["step_up_transformers"] is True
    assert b["fuel_notes"] == [
        {
            "name": "genset_1",
            "reason": "unknown carrier (mystery): credited with no fuel path for it",
        }
    ]
    note = rbd.rbd_table(m)[0]["note"]
    assert "genset_1: unknown carrier (mystery)" in note
    names = [c.name for c in rbd.components(m.root)]
    assert "genset_1 step-up transformer" in names


# ── mutant follow-ups (C7) ────────────────────────────────────────────────


def test_boundaries_of_the_validation():
    with pytest.raises(ValueError):
        bop.unavailability(math.inf, 5.0)
    assert bop.protection_fail_to_trip("all", [_c("z", 0.1)], prob=1.0).q > 0.0
    assert bop.cooling_plant(units=2, needed=2).k == 2
    assert bop.cooling_plant(units=2, needed=1).k == 1


def test_the_default_1_kv_fails_closed_and_below_it_is_lv(dc_network):
    # PyPSA's default v_nom is 1.0: a network with no voltages set gets the
    # step-ups (fails closed) and the template value is unchanged.
    n = dc_network.copy()
    n.buses["v_nom"] = 1.0
    m = rbd.template_rbd(n)
    assert m.assumptions["balance_of_plant"]["step_up_transformers"] is True
    assert rbd.availability(m.root) == pytest.approx(data_centre_by_hand(), abs=1e-9)
    n.buses.loc["dc_mv", "v_nom"] = 0.99
    m = rbd.template_rbd(n)
    assert m.assumptions["balance_of_plant"]["step_up_transformers"] is False


def test_a_model_without_explicit_step_ups_still_builds(dc_network):
    bare = rbd.template_rbd(dc_network, balance_of_plant=False)
    a = dict(bare.assumptions)
    del a["explicit_step_ups"]
    m = bop.with_balance_of_plant(
        rbd.RBDModel(bare.root, bare.not_credited, a), dc_network
    )
    assert rbd.availability(m.root) == pytest.approx(data_centre_by_hand(), abs=1e-9)


def test_hydro_units_have_no_fuel_path_and_are_not_flagged(dc_network):
    n = dc_network.copy()
    n.generators.loc[[f"genset_{i}" for i in range(1, 5)], "carrier"] = "hydro"
    m = rbd.template_rbd(n)
    assert m.assumptions["balance_of_plant"]["fuel_notes"] == []


def _lv_network(dc_network, units):
    """genset_1.. moved to a 0.69 kV bus behind one 25 MW step-up link."""
    n = dc_network.copy()
    n.add("Bus", "lv_1", v_nom=0.69, carrier="AC")
    n.generators.loc[units, "bus"] = "lv_1"
    n.add("Link", "step_up_1", bus0="lv_1", bus1="dc_mv", p_nom=25.0, efficiency=1.0)
    for col in ("outage_rate_value", "outage_rate_basis", "mttr_hours"):
        if col in n.links.columns:
            n.links.at["step_up_1", col] = n.links.at["site_transformer", col]
    return n


def test_several_units_behind_one_step_up_and_mixed_fuel(dc_network):
    n = _lv_network(dc_network, ["genset_1", "genset_2"])
    bare = rbd.template_rbd(n, balance_of_plant=False)
    block = next(c for c in bare.root.children[0].children if c.name.startswith("lv_1"))
    units, link = block.children
    assert isinstance(units, KofN) and [u.name for u in units.children] == [
        "genset_1",
        "genset_2",
    ]
    assert link.name == "step_up_1" and rbd.capacity_mw(block) == pytest.approx(20.0)
    # Mixed fuels behind one step-up: every fuel path in series, named.
    n.generators.at["genset_2", "carrier"] = "diesel"
    m = rbd.template_rbd(n)
    b = m.assumptions["balance_of_plant"]
    assert b["fuel_notes"] == [
        {
            "name": "lv_1 via step_up_1",
            "reason": "mixed fuels: every fuel path in series with it",
        }
    ]
    assert b["fuel_paths"] == ["fuel_storage_onsite", "gas_supply_line"]
    fuels, pool = m.root.children[0].children[1].children
    assert [c.name for c in fuels.children] == [
        "On-site fuel storage and transfer (dc_mv)",
        "Gas supply line (site lateral) (dc_mv)",
    ]
    assert [u.name for u in pool.children] == [
        "genset_3 with step-up",
        "genset_4 with step-up",
        "lv_1 via step_up_1",
    ]
    assert "lv_1 via step_up_1: mixed fuels" in rbd.rbd_table(m)[0]["note"]


def test_a_step_up_bus_without_firm_units_adds_nothing(dc_network):
    n = _lv_network(dc_network, [])
    n.generators.at["rooftop_pv", "bus"] = "lv_1"  # variable: not credited
    m = rbd.template_rbd(n, balance_of_plant=False)
    assert m.assumptions["explicit_step_ups"] == []


def test_a_low_voltage_grid_bus_is_never_a_step_up(dc_network):
    n = dc_network.copy()
    n.buses.loc["grid", "v_nom"] = 0.4
    m = rbd.template_rbd(n, balance_of_plant=False)
    assert m.assumptions["explicit_step_ups"] == []
    assert m.root.children[0].children[0].name == "Grid interface (grid_import)"


def _branches_net():
    import pypsa

    n = pypsa.Network()
    for b, v in (("src", 33.0), ("crit", 11.0), ("a", 0.69), ("c", 0.69), ("e", 33.0)):
        n.add("Bus", b, v_nom=v)
    return n


def _link_pu(n, name, pu):
    n.links_t.p_max_pu[name] = [pu] * len(n.snapshots)


@pytest.mark.parametrize(
    "build, skip, want, why",
    [
        # A link into the source bus delivers p_nom × efficiency.
        (
            lambda n: n.add(
                "Link", "l", bus0="a", bus1="src", p_nom=10, efficiency=0.9
            ),
            set(),
            {"a": ("links", "l", 9.0)},
            None,
        ),
        # At 0.5 pu: 12 MW × 0.5 = 6 MW (static p_max_pu).
        (
            lambda n: n.add("Link", "l", bus0="a", bus1="src", p_nom=12, p_max_pu=0.5),
            set(),
            {"a": ("links", "l", 6.0)},
            None,
        ),
        # A time-varying p_max_pu: the least hour (0.5 pu of 12 MW).
        (
            lambda n: (
                n.add("Link", "l", bus0="a", bus1="src", p_nom=12),
                n.set_snapshots(range(3)),
                n.links_t.p_max_pu.__setitem__("l", [1.0, 0.5, 0.8]),
            ),
            set(),
            {"a": ("links", "l", 6.0)},
            None,
        ),
        # A transformer at s_max_pu 0.5: 12 MVA × 0.5 = 6 MW.
        (
            lambda n: n.add(
                "Transformer", "t", bus0="a", bus1="src", s_nom=12, s_max_pu=0.5, x=0.1
            ),
            set(),
            {"a": ("transformers", "t", 6.0)},
            None,
        ),
        # A link out of the source bus is not a step-up into it.
        (
            lambda n: n.add("Link", "l", bus0="src", bus1="a", p_nom=10),
            set(),
            {},
            "reversed",
        ),
        # A link to another bus is not into the source bus.
        (
            lambda n: n.add("Link", "l", bus0="a", bus1="c", p_nom=10),
            set(),
            {},
            "chain",
        ),
        # A transformer either way round.
        (
            lambda n: n.add("Transformer", "t", bus0="src", bus1="a", s_nom=7, x=0.1),
            set(),
            {"a": ("transformers", "t", 7.0)},
            None,
        ),
        # A two-stage chain 0.69 → 11 → 33 kV: neither bus is one step-up.
        (
            lambda n: (
                n.add("Bus", "m", v_nom=11.0),
                n.add("Transformer", "t", bus0="a", bus1="m", s_nom=7, x=0.1),
                n.add("Transformer", "t2", bus0="m", bus1="src", s_nom=7, x=0.1),
            ),
            set(),
            {},
            "chain",
        ),
        # Skipped (a grid import's upstream bus): neither credited nor refused.
        (
            lambda n: n.add("Link", "l", bus0="a", bus1="src", p_nom=10),
            {"a"},
            {},
            "-",
        ),
        # The site bus is never a unit's bus.
        (
            lambda n: n.add("Line", "ln", bus0="crit", bus1="src", s_nom=5, x=0.1),
            set(),
            {},
            "no branch",
        ),
        # Parallel transformers: not one unit's own step-up.
        (
            lambda n: (
                n.add("Transformer", "t", bus0="a", bus1="src", s_nom=7, x=0.1),
                n.add("Transformer", "t2", bus0="a", bus1="src", s_nom=7, x=0.1),
            ),
            set(),
            {},
            "several branches",
        ),
        # Unrated: nothing to carry.
        (
            lambda n: n.add("Link", "l", bus0="a", bus1="src", p_nom=0),
            set(),
            {},
            "no rating",
        ),
    ],
)
def test_step_up_branches(build, skip, want, why):
    n = _branches_net()
    build(n)
    got, refused = rbd._step_up_branches(n, "src", "crit", skip)
    assert {b: (c, nm, pytest.approx(mw)) for b, (c, nm, mw) in got.items()} == {
        b: (c, nm, pytest.approx(mw)) for b, (c, nm, mw) in want.items()
    }
    assert "src" not in refused and "crit" not in refused
    if why is None:
        assert "a" not in refused
    elif why == "-":
        assert "a" not in refused and "a" not in got
    else:
        assert why in refused["a"]


def test_a_same_voltage_bus_is_refused():
    n = _branches_net()
    n.add("Link", "l", bus0="e", bus1="src", p_nom=10)
    got, refused = rbd._step_up_branches(n, "src", "crit", set())
    assert got == {} and "not below the source bus's voltage" in refused["e"]


@pytest.mark.parametrize(
    "case, reason",
    [
        ("parallel", "several branches"),
        ("unrated", "no rating"),
        ("chain", "chain of branches"),
        ("reversed", "reversed"),
    ],
)
def test_units_left_out_are_listed_with_their_reason(dc_network, case, reason):
    n = dc_network.copy()
    n.add("Bus", "lv_1", v_nom=0.69, carrier="AC")
    n.generators.at["genset_1", "bus"] = "lv_1"
    if case == "parallel":
        n.add("Link", "s1", bus0="lv_1", bus1="dc_mv", p_nom=12.0)
        n.add("Link", "s2", bus0="lv_1", bus1="dc_mv", p_nom=12.0)
    elif case == "unrated":
        n.add("Link", "s1", bus0="lv_1", bus1="dc_mv", p_nom=0.0)
    elif case == "chain":
        n.add("Bus", "mid", v_nom=11.0, carrier="AC")
        n.add("Link", "s1", bus0="lv_1", bus1="mid", p_nom=12.0)
        n.add("Link", "s2", bus0="mid", bus1="dc_mv", p_nom=12.0)
    else:
        n.add("Link", "s1", bus0="dc_mv", bus1="lv_1", p_nom=12.0)
    m = rbd.template_rbd(n)
    nc = {r["name"]: r for r in m.not_credited}
    assert reason in nc["genset_1"]["note"]
    assert nc["genset_1"]["capacity_mw"] == 10.0
    assert "genset_1" not in [c.name for c in rbd.components(m.root)]
