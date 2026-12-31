# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
LG-05 PR2 (GK A B2, plan GO R1-R10): a library cable's resistance basis.

The library keeps r_ohm_per_km as the IEC 60228 aluminium DC resistance at 20 °C and says so in
r_basis. Load flow and losses use it at 90 °C AC (static/cable_r.py); every short-circuit path,
the harmonic scan and the DGS and sequence exports keep the 20 °C value. A cable without r_basis
(every saved campus file) builds and solves exactly as on master 8c8610df.

Oracles are independent of the code under test: kθ in Decimal by hand, the skin effect from the
complex Bessel J form (not the Kelvin-function form the code uses), and loss literals worked out by
hand from those (GK A R8).
"""

import cmath
import copy
import math
from decimal import Decimal
from pathlib import Path

import pandapower as pp
import pytest
from scipy.special import jv

from gridspine.ingest.campus import R_OPERATING, build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static import cable_r as CR
from gridspine.static import harmonic_scan as hs
from gridspine.static import island_sc as ISC
from gridspine.static import island_sc_seq as SEQ
from gridspine.static.campus_ratings import cable_checks
from gridspine.static.campus_sc import campus_fault_levels
from gridspine.templates.campus_assets import load_asset_library, value
from tests.gridspine.fixed_cable_temperature import cables_at_80_degc  # noqa: F401
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_sc import ALL
from tests.gridspine.test_island_sc_seq import earthed_campus, genset_island

LIB = load_asset_library()

# ── the conversion (GK A R8) ───────────────────────────────────────────────

#: R_op / R20 by cross-section (mm2) at 50 and 60 Hz, 4 dp: the plan's before/after table.
FACTOR = {
    95: (1.2827, 1.2830),
    150: (1.2836, 1.2843),
    240: (1.2862, 1.2880),
    400: (1.2926, 1.2971),
}


def _ys_oracle(r_ohm_per_km, f_hz):
    """
    Skin effect of a round conductor from Z/R_dc = (ka/2) J0(ka) / J1(ka), ka = q e^(-jπ/4),
    q² = 8πf·1e-7 / R' (R' in ohm/m): the complex-J form, not the code's ber/bei form.
    """
    q = math.sqrt(8 * math.pi * f_hz * 1e-7 / (r_ohm_per_km * 1e-3))
    ka = q * cmath.exp(-1j * math.pi / 4)
    return (ka / 2 * jv(0, ka) / jv(1, ka)).real - 1


def test_the_temperature_factor_is_nbs_109s_coefficient_over_70_kelvin_by_hand():
    by_hand = Decimal(1) + Decimal("0.00403") * (Decimal(90) - Decimal(20))
    assert by_hand == Decimal("1.2821")
    assert CR.k_theta("dc20_al") == float(by_hand)
    assert CR.ALPHA20 == {"dc20_al": 0.00403} and CR.THETA_OPERATING_C == 90.0


@pytest.mark.parametrize("mm2", sorted(FACTOR))
@pytest.mark.parametrize("f_hz", [50, 60])
def test_the_skin_effect_matches_the_complex_bessel_oracle(mm2, f_hz):
    r90 = {95: 0.320, 150: 0.206, 240: 0.125, 400: 0.078}[mm2] * 1.2821
    assert CR.skin_ys(r90, f_hz) == pytest.approx(
        _ys_oracle(r90, f_hz), rel=1e-9, abs=1e-12
    )


def test_every_shipped_cable_converts_by_the_pinned_factor():
    """GK A R6: every shipped cable has a basis operating_r accepts, and its factor is the table's."""
    assert len(LIB["cables"]) == 12
    for c in LIB["cables"]:
        assert c["r_basis"] == {
            "value": "dc20_al",
            "source": "assumed",
            "note": c["r_basis"]["note"],
        }, c["id"]
        r20, mm2 = value(c["r_ohm_per_km"]), int(value(c["cross_section_mm2"]))
        for f_hz, k in zip((50, 60), FACTOR[mm2]):
            assert round(CR.operating_r(r20, "dc20_al", f_hz) / r20, 4) == k, (
                c["id"],
                f_hz,
            )
        assert FACTOR[mm2][1] > FACTOR[mm2][0]  # 60 Hz crowds the current more


@pytest.mark.parametrize("basis", ["dc20_cu", "DC20_AL", "", None, ["dc20_al"], 20])
def test_a_basis_the_module_does_not_know_is_refused(basis):
    with pytest.raises(ContractError, match="r_basis"):
        CR.operating_r(0.125, basis, 50)


def test_a_library_cable_with_an_unknown_basis_is_refused_by_entry_and_field(tmp_path):
    import yaml

    from gridspine.templates.campus_assets import DEFAULT_PATH

    data = yaml.safe_load(DEFAULT_PATH.read_text(encoding="utf-8"))
    data["cables"][0]["r_basis"]["value"] = "dc20_cu"
    path = tmp_path / "lib.yaml"
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ContractError, match=r"cables\[CB_33_AL95\]\.r_basis"):
        load_asset_library(path)


def test_skin_needs_a_positive_resistance_and_frequency():
    for r, f in ((0.0, 50), (-0.1, 50), (0.1, 0)):
        with pytest.raises(ContractError):
            CR.skin_ys(r, f)


# ── load flow and losses use the operating R (plan test 2) ─────────────────

#: R_op of a 0.125 ohm/km (Al 240) cable, by hand: 0.125 x 1.2821 x (1 + ys), ys from the oracle.
R_OP_240_50HZ = 0.16077438892418
R_OP_240_60HZ = 0.1609987927710981


def _one_cable(basis=None, r=0.125, f_hz=50, c_nf=0.0):
    s = campus_spec()
    s["campus"]["f_hz"] = f_hz
    cb = s["campus"]["cables"]["CB1"]
    cb["r_ohm_per_km"], cb["c_nf_per_km"] = t(r), t(c_nf)
    if basis is not None:
        cb["r_basis"] = basis
    return s


def test_the_oracle_literals_are_the_hand_numbers():
    for f_hz, lit in ((50, R_OP_240_50HZ), (60, R_OP_240_60HZ)):
        r90 = 0.125 * 1.2821
        assert r90 * (1 + _ys_oracle(r90, f_hz)) == pytest.approx(lit, rel=1e-12)


@pytest.mark.parametrize("f_hz, r_op", [(50, R_OP_240_50HZ), (60, R_OP_240_60HZ)])
def test_the_net_carries_the_operating_r_and_keeps_20_degc_beside_it(f_hz, r_op):
    net = build_campus(_one_cable("dc20_al", f_hz=f_hz)).net
    assert net.line.at[0, "r_ohm_per_km"] == pytest.approx(r_op, rel=1e-12)
    assert net.line.at[0, CR.R20_COLUMN] == 0.125
    assert CR.converted_lines(net) == ["CB1"]


def test_the_cable_loss_is_three_i_squared_r_operating_l():
    net = build_campus(_one_cable("dc20_al")).net
    pp.runpp(net)
    i_ka = float(net.res_line.at[0, "i_ka"])
    pl = float(net.res_line.at[0, "pl_mw"])
    assert pl == pytest.approx(3 * i_ka**2 * R_OP_240_50HZ * 2.0, rel=1e-6)
    cold = build_campus(_one_cable()).net
    pp.runpp(cold)
    assert float(cold.res_line.at[0, "pl_mw"]) == pytest.approx(
        3 * float(cold.res_line.at[0, "i_ka"]) ** 2 * 0.125 * 2.0, rel=1e-6
    )
    assert pl > float(cold.res_line.at[0, "pl_mw"]) * 1.28


def test_the_voltage_drop_check_uses_the_operating_r():
    (e,) = [c for c in LIB["cables"] if c["id"] == "CB_33_AL240"]
    got = cable_checks(e, 1, 0.35, 2.0, 33.0, math.nan, 0.0)["_vd_pct"]
    sin = math.sqrt(1 - 0.95**2)
    by_hand = (
        100 * math.sqrt(3) * 0.35 * 2.0 * (R_OP_240_50HZ * 0.95 + 0.115 * sin) / 33.0
    )
    assert got == pytest.approx(by_hand, rel=1e-12)
    assert round(got, 3) == 0.693  # 0.568 % on the 20 °C value (plan before/after)


# ── fault paths keep 20 °C (plan test 3; GK A R2) ──────────────────────────


def _pair(spec_fn, cable):
    """(campus without r_basis, campus with it) for spec_fn()'s ``cable``."""
    plain = spec_fn()
    based = copy.deepcopy(plain)
    based["campus"]["cables"][cable]["r_basis"] = "dc20_al"
    return build_campus(plain), build_campus(based)


def _equal(a, b):
    assert a.equals(b), (a, b)


def test_iec_60909_max_and_min_through_machine_net_are_byte_equal():
    plain, based = _pair(lambda: _one_cable(c_nf=330.0), "CB1")
    assert based.net.line.at[0, "r_ohm_per_km"] != plain.net.line.at[0, "r_ohm_per_km"]
    for installed in (set(), ALL):
        _equal(
            campus_fault_levels(plain, installed), campus_fault_levels(based, installed)
        )


def test_the_sequence_networks_are_byte_equal_grid_connected():
    plain, based = _pair(earthed_campus, "CB1")
    _equal(
        SEQ.unbalanced_fault_levels(plain, island=False),
        SEQ.unbalanced_fault_levels(based, island=False),
    )


def test_the_island_fault_levels_and_sequence_networks_are_byte_equal():
    plain, based = _pair(lambda: genset_island(cable=True), "CF")
    _equal(ISC.island_fault_levels(plain), ISC.island_fault_levels(based))
    _equal(SEQ.unbalanced_fault_levels(plain), SEQ.unbalanced_fault_levels(based))


def _case39_hot():
    """case39 with every line's R raised 30 % for load flow, the 20 °C value beside it."""
    from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net

    cold = load_case39_res()
    hot = copy.deepcopy(cold)
    hot.line[CR.R20_COLUMN] = hot.line["r_ohm_per_km"]
    hot.line["r_ohm_per_km"] = hot.line["r_ohm_per_km"] * 1.3
    return cold, hot, registry_from_net(cold)


def test_the_nodal_fault_levels_and_the_strength_n1_read_20_degc():
    from gridspine.static import shortcircuit as SCM
    from gridspine.static import strength_outages as SO
    from tests.gridspine.test_strength_study import (
        HOUR,
        _hour_tables,
        load_unit_templates,
    )

    cold, hot, reg = _case39_hot()
    d, loads = _hour_tables(cold, reg)
    tpl = load_unit_templates()
    for case in ("max", "min"):
        _equal(
            SCM.fault_levels(cold, d, loads, HOUR, reg, tpl, case=case),
            SCM.fault_levels(hot, d, loads, HOUR, reg, tpl, case=case),
        )
    buses = [str(cold.bus.at[int(cold.bus.index[5]), "name"])]
    a = SO.outage_fault_levels(cold, d, loads, HOUR, reg, tpl, buses, cap=3)
    b = SO.outage_fault_levels(hot, d, loads, HOUR, reg, tpl, buses, cap=3)
    _equal(a.intact, b.intact)
    _equal(a.outages, b.outages)


def test_fault_basis_keeps_a_line_without_a_20_degc_value():
    net = build_campus(_one_cable("dc20_al")).net
    pp.create_line_from_parameters(
        net,
        1,
        2,
        length_km=1.0,
        r_ohm_per_km=0.5,
        x_ohm_per_km=0.1,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
        name="LATE",
    )
    CR.fault_basis(net)
    assert net.line["r_ohm_per_km"].tolist() == [0.125, 0.5]
    plain = build_campus(_one_cable()).net
    before = plain.line.copy()
    CR.fault_basis(plain)
    _equal(before, plain.line)


def test_the_harmonic_scan_impedance_is_byte_equal():
    """GK A R4: the scan reads 20 °C R and adds skin effect once, through its own sqrt(h)."""
    plain, based = _pair(lambda: _one_cable(c_nf=330.0), "CB1")
    a, b = (hs.impedance_scan(c.net, *hs.campus_cases(c)[:2]) for c in (plain, based))
    _equal(a.scan, b.scan)
    _equal(a.envelope, b.envelope)


def test_the_harmonic_scan_branch_r_is_the_20_degc_value_per_unit():
    """GK A R4, absolute: the scan's cable r is R20 x length / parallel / zbase, hot or not."""
    for basis in (None, "dc20_al"):
        net = build_campus(_one_cable(basis)).net
        k = int(net.line.index[net.line["name"] == "CB1"][0])
        a = int(net.line.at[k, "from_bus"])
        zbase = float(net.bus.at[a, "vn_kv"]) ** 2 / float(net.sn_mva)
        assert float(net.line.at[k, "length_km"]) == 2.0
        series, _ = hs.branches(net, 50.0)
        rs = [
            r
            for fa, tb, r, _x, _b in series
            if {fa, tb} == {a, int(net.line.at[k, "to_bus"])}
        ]
        assert rs == [pytest.approx(0.125 * 2.0 / zbase, rel=1e-12)]


# ── saved campus files are unchanged (plan test 4; GK A R9) ────────────────
# Captured on master 8c8610df before the change, as literals.


def test_a_campus_without_r_basis_solves_as_on_master():
    c = build_campus(campus_spec())
    assert c.net.line.at[0, CR.R20_COLUMN] == c.net.line.at[0, "r_ohm_per_km"] == 0.0754
    assert CR.converted_lines(c.net) == []
    n = copy.deepcopy(c.net)
    pp.runpp(n)
    assert n.res_line["pl_mw"].tolist() == pytest.approx(
        [0.6295699688252157], rel=1e-12
    )
    assert n.res_bus["vm_pu"].tolist() == pytest.approx(
        [1.0, 1.0302200592005362, 1.009618311482365], rel=1e-12
    )
    fl = campus_fault_levels(c, installed=ALL)
    assert fl["ikss_max_ka"].tolist() == pytest.approx(
        [16.40807566695648, 19.53342924493917, 15.7800075799501], rel=1e-12
    )
    assert fl["ip_max_ka"].tolist() == pytest.approx(
        [40.29962139729137, 49.69408338127462, 35.37377735748098], rel=1e-12
    )
    assert fl["ikss_min_ka"].tolist() == pytest.approx(
        [10.900786267973462, 15.618666650147714, 12.774092654836519], rel=1e-12
    )


def test_sequence_and_island_results_without_r_basis_are_masters():
    e = SEQ.unbalanced_fault_levels(build_campus(earthed_campus()), island=False)
    assert e["ik1_max_ka"].tolist() == pytest.approx(
        [14.761796655416155, 10.02186741186408, 7.075505367689302], rel=1e-12
    )
    assert e["ik1_min_ka"].tolist() == pytest.approx(
        [9.262303783788497, 8.863835684063204, 6.08179859913488], rel=1e-12
    )
    g = build_campus(genset_island(cable=True))
    isl = ISC.island_fault_levels(g)
    assert isl["ikss_max_ka"].tolist() == pytest.approx(
        [1.5852919763909112, 1.5229116452345672], rel=1e-12
    )
    assert isl["ikss_min_ka"].tolist() == pytest.approx(
        [1.4411745239917337, 1.3831658759645764], rel=1e-12
    )
    seq = SEQ.unbalanced_fault_levels(g)
    assert seq["ik1_max_ka"].tolist() == pytest.approx(
        [1.8773194457262206, 1.659145947118071], rel=1e-12
    )
    assert seq["ik1_min_ka"].tolist() == pytest.approx(
        [1.7066540415692169, 1.459982004397579], rel=1e-12
    )


# ── the spec contract ──────────────────────────────────────────────────────


def test_a_spec_cable_with_an_unknown_basis_or_both_r_fields_is_refused():
    with pytest.raises(
        ContractError, match=r"cables\.CB1\.r_basis: unknown basis 'dc20_cu'"
    ):
        build_campus(_one_cable("dc20_cu"))
    s = _one_cable("dc20_al")
    s["campus"]["cables"]["CB1"][R_OPERATING] = t(0.16)
    with pytest.raises(ContractError, match="not both"):
        build_campus(s)
    s = _one_cable()
    s["campus"]["cables"]["CB1"][R_OPERATING] = t(0.0)
    with pytest.raises(ContractError, match="must be positive"):
        build_campus(s)


@pytest.mark.parametrize("r_op", [0.0, -1.0])
def test_a_stated_operating_r_must_be_positive(r_op):
    s = _one_cable()
    s["campus"]["cables"]["CB1"][R_OPERATING] = t(r_op)
    with pytest.raises(ContractError, match=r"r_operating_ohm_per_km must be positive"):
        build_campus(s)


def test_a_plain_pandapower_net_has_no_converted_line_and_no_note():
    """A net no campus build made (no r20 column) exports as before: no names, no note."""
    net = pp.create_empty_network()
    a, b = pp.create_bus(net, 20.0), pp.create_bus(net, 20.0)
    pp.create_line_from_parameters(net, a, b, 1.0, 0.1, 0.1, 0.0, 0.4, name="L1")
    assert CR.R20_COLUMN not in net.line.columns and not net.line.empty
    assert CR.converted_lines(net) == []
    assert CR.export_note(net, "x") is None


def test_line_r20_falls_back_to_r_when_the_row_has_no_20_degc_value():
    import pandas as pd

    assert CR.line_r20(pd.Series({"r_ohm_per_km": 0.2})) == 0.2
    assert (
        CR.line_r20(pd.Series({"r_ohm_per_km": 0.2, CR.R20_COLUMN: float("nan")}))
        == 0.2
    )
    assert CR.line_r20(pd.Series({"r_ohm_per_km": 0.2, CR.R20_COLUMN: 0.15})) == 0.15


def test_a_stated_operating_r_is_used_for_load_flow_and_20_degc_for_faults():
    s = _one_cable()
    s["campus"]["cables"]["CB1"][R_OPERATING] = t(0.2)
    net = build_campus(s).net
    assert (net.line.at[0, "r_ohm_per_km"], net.line.at[0, CR.R20_COLUMN]) == (
        0.2,
        0.125,
    )


# ── the investment copies the basis; the aggregate keeps both sums (GK A R7) ─


def test_a_bought_cable_carries_its_basis_and_a_replaced_one_loses_the_old_one(
    tmp_path,
):
    from gridspine.static.campus_flow import SizingCriteria
    from gridspine.static.campus_invest import select_assets
    from tests.gridspine import test_campus_invest as TI

    based = TI.cable("C630", 1.0, 200e3)
    based["r_basis"] = {"value": "dc20_al", "source": "assumed"}
    # The old cable's basis, or its stated operating R (an aggregate writes
    # one), must not outlive it.
    for old in ("r_basis", "r_operating_ohm_per_km"):
        spec = campus_spec()
        cb1 = spec["campus"]["cables"]["CB1"]
        cb1[old] = (
            "dc20_al"
            if old == "r_basis"
            else {
                "value": 1.3 * float(cb1["r_ohm_per_km"]["value"]),
                "source": "assumed",
            }
        )
        for entry, want in ((based, "dc20_al"), (TI.cable("C630", 1.0, 200e3), None)):
            lib = TI.library(
                tmp_path, transformers=[TI.tr("T63", 63.0, 1.0e6)], cables=[entry]
            )
            table, sel = TI.hourly((2030, 7, TI.H7, {}))
            out = select_assets(
                copy.deepcopy(spec),
                table,
                sel,
                lib,
                TI.WIDE,
                TI.PROFILE,
                SizingCriteria(margin=0.2),
            )
            cb = out["spec"]["campus"]["cables"]["CB1"]
            assert cb["library_id"] == "C630" and cb.get("r_basis") == want
            assert "r_operating_ohm_per_km" not in cb
            build_campus(out["spec"])  # the invested file builds


#: The aggregate test's trunk, 0.1 ohm/km at 20 °C, at 90 °C AC 50 Hz by the oracle.
R_OP_01_50HZ = 0.12884894341490938


def test_a_mixed_collector_aggregates_both_sums_and_drops_neither_basis():
    """
    GK A R7: an invested campus can hold a library cable beside hand-written ones, so a mixed set
    is an ordinary input; a ContractError would break normal builds. The 20 °C sum stays the
    equal-loss hand number (test_aggregate's 0.176); the operating sum takes the trunk hot.
    """
    from gridspine.ingest.aggregate import aggregate
    from tests.gridspine.test_aggregate import plant

    spec = plant()
    spec["campus"]["cables"]["TRUNK"]["r_basis"] = "dc20_al"
    eq = aggregate(spec).spec["campus"]["cables"]["EQ_COL"]
    rest = (
        0.1
        * 1
        * (
            (10 / 25) ** 2
            + (5 / 25) ** 2
            + (15 / 25) ** 2
            + (10 / 25) ** 2
            + (5 / 25) ** 2
        )
    )
    assert eq["r_ohm_per_km"]["value"] == pytest.approx(0.1 * 2 / 2 + rest, abs=1e-9)
    assert eq[R_OPERATING]["value"] == pytest.approx(
        R_OP_01_50HZ * 2 / 2 + rest, abs=1e-9
    )
    assert "r_basis" not in eq
    agg = build_campus(aggregate(spec).spec).net
    k = int(agg.line.index[agg.line["name"] == "EQ_COL"][0])
    assert agg.line.at[k, CR.R20_COLUMN] == pytest.approx(0.176, abs=1e-9)
    plain = aggregate(plant()).spec["campus"]["cables"]["EQ_COL"]
    assert R_OPERATING not in plain  # no basis anywhere: as before


@pytest.mark.parametrize("stated", ["r_basis", R_OPERATING])
def test_a_downstream_lv_cable_enters_the_operating_sum_referred_and_weighted(stated):
    """
    GK A R7 / R10: test_aggregate's 0.2 km LV cable behind UB3 (0.69 kV, one of five units):
    its operating R enters at length x (33/0.69)² x (5/25)², like its 20 °C R, and a stated
    operating R alone (no r_basis anywhere) still makes the collector carry both sums.
    """
    from gridspine.ingest.aggregate import aggregate
    from tests.gridspine.test_aggregate import plant

    spec = plant()
    c = spec["campus"]
    c["buses"]["B3X"] = {"vn_kv": 0.69}
    c["cables"]["LB3"] = {
        "from_bus": "B3L",
        "to_bus": "B3X",
        "length_km": t(0.2),
        "r_ohm_per_km": t(0.05),
        "x_ohm_per_km": t(0.08),
        "c_nf_per_km": t(500.0),
        "max_i_ka": t(5.0),
    }
    c["units"]["UB3"]["bus"] = "B3X"
    if stated == "r_basis":
        c["cables"]["LB3"]["r_basis"] = "dc20_al"
        r90 = 0.05 * 1.2821  # kθ by hand; ys is taken at the 90 °C DC R (IEC 60287)
        r_op = r90 * (1 + _ys_oracle(r90, 50))
    else:
        c["cables"]["LB3"][R_OPERATING] = t(0.07)
        r_op = 0.07
    eq = aggregate(spec).spec["campus"]["cables"]["EQ_COL"]
    lv = 0.2 * (33.0 / 0.69) ** 2 * (5 / 25) ** 2
    assert eq["r_ohm_per_km"]["value"] == pytest.approx(0.176 + 0.05 * lv, abs=1e-6)
    assert eq[R_OPERATING]["value"] == pytest.approx(0.176 + r_op * lv, abs=1e-6)
    assert "r_basis" not in eq


# ── exports name their basis (GK A R5) ─────────────────────────────────────


def test_dgs_writes_the_20_degc_resistance_and_says_so(tmp_path):
    from gridspine.handoff.dgs_writer import write_dgs

    for basis, rline in ((None, 0.125), ("dc20_al", 0.125)):
        net = build_campus(_one_cable(basis, c_nf=330.0)).net
        exp = write_dgs(net, tmp_path / f"{basis}.dgs")
        text = (tmp_path / f"{basis}.dgs").read_text(encoding="utf-8")
        assert repr(rline) in text or f"{rline:g}" in text
        assert repr(net.line.at[0, "r_ohm_per_km"]) not in text or basis is None
        notes = [n for n in exp.notes if n.startswith("cable R")]
        assert notes == (
            []
            if basis is None
            else [
                "cable R (CB1): TypLne rline is R at 20 °C DC (IEC 60228), no temperature or skin correction applied; PowerFactory uses rline "
                "as written, while the grid study engine's load flow uses about 1.28-1.30 times "
                "it (90 °C AC)"
            ]
        )


def test_raw_writes_the_operating_resistance_and_the_bundle_says_so(tmp_path):
    from gridspine.handoff.raw_writer import SBASE_MVA, write_raw

    for basis, r_pu in (
        (None, "0.06250"),
        ("dc20_al", "0.08039"),
    ):  # 0.125 or R_op x 2 km / (20 kV² / 100 MVA)
        net = build_campus(_one_cable(basis, c_nf=330.0)).net
        write_raw(net, tmp_path / "c.raw")
        text = (tmp_path / "c.raw").read_text()
        branch = text[text.index("BEGIN BRANCH") :].splitlines()[1]
        assert branch.startswith(f"2,3,'1 ',   {r_pu},   0.05500,"), branch
    assert f"{R_OP_240_50HZ * 2.0 / (20.0**2 / SBASE_MVA):.5f}" == "0.08039"
    assert CR.export_note(net, "x") == "cable R (CB1): x"
    assert CR.export_note(build_campus(campus_spec()).net, "x") is None


def test_the_sequence_file_drafts_its_zero_sequence_at_20_degc(tmp_path):
    from gridspine.handoff.seq_writer import write_seq

    plain, based = _pair(lambda: earthed_campus(cable_zero=False), "CB1")
    notes = {}
    for name, camp in (("plain", plain), ("based", based)):
        notes[name] = write_seq(camp, tmp_path / f"{name}.seq", case="max", f_hz=50.0)
    assert (tmp_path / "plain.seq").read_text() == (tmp_path / "based.seq").read_text()
    extra = sorted(set(notes["based"]) - set(notes["plain"]))
    assert extra == [
        "cable R (CB1): the zero sequence is drafted from R at 20 °C DC (IEC 60228), no temperature or skin correction applied; "
        "RAW R is the load-flow basis (90 °C operating, assumed), not the IEC 60909 max-Ik basis; .seq R0 and the EMT cable data are at 20 °C"
    ]


# ── results say what R they used (GK A R3) ─────────────────────────────────


def test_the_basis_sentence_is_the_pinned_literal():
    assert CR.BASIS_NOTE.format(f_hz=50) == (
        "conductor R at 90 °C (assumed, XLPE continuous), AC 50 Hz with skin effect; upper bound at light load"
    )


def test_the_voltage_drop_check_names_the_resistance_it_used():
    from gridspine.static.campus_ratings import choose_cable

    got = choose_cable(
        LIB, vn_kv=33.0, length_km=2.0, i_ka=0.3, ith_ka=math.nan, margin=0.0, f_hz=60
    )
    assert got["vd_r_basis"] == (
        "conductor R at 90 °C (assumed, XLPE continuous), AC 60 Hz with skin effect; upper bound at light load"
    )


def test_the_handoff_bundle_names_each_packs_resistance_basis(tmp_path):
    """
    GK A R5: RAW (bundle and PSS/E pack) writes the operating R and says so; the EMT pack's
    cables.csv keeps the campus file's 20 °C value and its README says so. Without a basis, none.
    """
    import json

    import pandas as pd

    from gridspine.handoff import campus_bundle as CB
    from tests.gridspine.test_island_flow import rows, spec

    raw_note = (
        "cable R (CB1): RAW branch R is the operating AC resistance at 90 °C (assumed, XLPE continuo"
        "us) with skin effect, the R the grid study engine's load flow uses; the 20 °C DC value times"
        " 1 + 0.00403 x 70 (NBS Handbook 109) times 1 + ys; "
        "RAW R is the load-flow basis (90 °C operating, assumed), not the IEC 60909 max-Ik basis; .seq R0 and the EMT cable data are at 20 °C"
    )
    for basis in (None, "dc20_al"):
        s = spec()
        if basis:
            s["campus"]["cables"]["CB1"]["r_basis"] = basis
        b = CB.export_campus_bundle(
            tmp_path / str(basis), build_campus(s), rows(), "h18"
        )
        top = json.loads((b.path / "manifest.json").read_text())
        psse = json.loads((b.path / "psse_v35" / "manifest.json").read_text())
        readme = (b.path / "emt" / "README.md").read_text()
        cables = pd.read_csv(b.path / "emt" / "cables.csv")
        r = s["campus"]["cables"]["CB1"]["r_ohm_per_km"]["value"]
        assert (
            cables.loc[cables.iloc[:, 0] == "CB1"]
            .filter(like="r_ohm_per_km")
            .iloc[0, 0]
            == r
        )
        if basis is None:
            assert (
                "raw_cable_r" not in top
                and "raw_cable_r" not in psse
                and "Cable resistance" not in readme
            )
        else:
            assert top["raw_cable_r"] == psse["raw_cable_r"] == raw_note
            assert (
                "Cable resistance: cable R (CB1): cables.csv r_ohm_per_km is "
                "R at 20 °C DC (IEC 60228), no temperature or skin correction applied.\n"
                in readme
            )


#: master 8c8610df's campus_cable_rating.csv for test_campus_ratings._run (margin 0.2).
MASTER_CABLE_RATING_SHA = (
    "6dbca503afd59c2a7e1c578a49fb48fd699ee2234bc53199164c479ee94c16c1"
)


def test_the_cable_rating_csv_names_the_basis_only_when_a_chosen_cable_has_one(
    tmp_path,
):
    """GK A D2: a library without r_basis writes master's bytes; the shipped one adds vd_r_basis."""
    import hashlib

    import yaml

    from gridspine.drivers.campus_study import CABLE_RATING_CSV, rate_campus
    from gridspine.static.campus_flow import SizingCriteria
    from gridspine.templates import campus_assets as CA
    from tests.gridspine.test_campus_ratings import _run

    lib = yaml.safe_load(
        (Path(CA.__file__).parent / "data" / "campus_assets.yaml").read_text()
    )

    def strip(o):
        if isinstance(o, dict):
            o.pop("r_basis", None)
            for v in o.values():
                strip(v)
        elif isinstance(o, list):
            for v in o:
                strip(v)

    strip(lib)
    (tmp_path / "lib.yaml").write_text(yaml.safe_dump(lib))
    for name, library in (("plain", tmp_path / "lib.yaml"), ("shipped", None)):
        run = _run(tmp_path / name)
        out = rate_campus(run, library=library, criteria=SizingCriteria(margin=0.2))
        data = (run / CABLE_RATING_CSV).read_bytes()
        names = {a["name"] for a in out["assumptions"]}
        if library is None:
            assert out["cables"]["vd_r_basis"].tolist() == [
                "conductor R at 90 °C (assumed, XLPE continuous), AC 50 Hz with skin "
                "effect; upper bound at light load"
            ]
            assert "cable_r_basis" in names
        else:
            # E9-01 changed one sentence: the design current is now the largest of every hour
            assert data.count(b"Every hour of the study") == 1
            data = data.replace(
                b"Every hour of the study", b"The study's selected hours"
            )
            assert hashlib.sha256(data).hexdigest() == MASTER_CABLE_RATING_SHA
            assert "vd_r_basis" not in out["cables"] and "cable_r_basis" not in names


# ── GK A R3 (D1): every load-flow and loss output names the R basis ────────────

#: the sentence every load-flow table carries in ``cable_r_basis`` once a cable has r_basis.
BASIS_50HZ = (
    "conductor R at 90 °C (assumed, XLPE continuous), AC 50 Hz with skin effect; "
    "upper bound at light load"
)

#: master 8c8610df's header line for the same runs: a campus without r_basis gets no new column.
#: (Headers, not file digests: the solved floats differ in the last digits between machines.)
MASTER_ISLAND_FLOW_HEADER = {
    "campus_island_flow.csv": "period,hour,viable,reason,df_hz,delta_p_ac_mw,sync_df_hz,"
    "sync_dv_pu,gate_ok,gate_problems,assumed",
    "campus_island_flow_units.csv": "period,hour,unit_id,kind,control,role,p0_mw,p_mw,"
    "q_mvar,k_mw_per_hz,saturated,loading_pct",
    "campus_island_flow_bus.csv": "period,hour,bus,vm_pu,in_band",
    "campus_island_flow_branch.csv": "period,hour,kind,branch,loading_pct",
}
MASTER_VOLTAGE_CONTROL_HEADER = {
    "campus_poc_pq.csv": "v_poc_pu,p_frac,p_poc_mw,q_max_mvar,q_min_mvar,req_q_max_mvar,"
    "req_q_min_mvar,shortfall_mvar,status,banks_cap_mvar,banks_ind_mvar,detail,clause,"
    "source,basis",
    "campus_voltage_control_lf.csv": "period,hour,grid,case,mode,converged,v_poc_pu,p_poc_mw,"
    "q_poc_mvar,target,x,at_limit,shortfall,units_at_limit,no_headroom,no_rating,z_ohm,c,note",
}
MASTER_INVEST_PCC_HEADER = "period,hour,case,converged,p_mw,q_mvar,losses_mw"


def _header(data):
    return data.decode().splitlines()[0]


def _assert_basis(frame, basis, name):
    if basis is None:
        assert "cable_r_basis" not in frame.columns, name
    else:
        assert len(frame) and frame["cable_r_basis"].tolist() == [BASIS_50HZ] * len(
            frame
        ), name


@pytest.mark.parametrize("basis", [None, "dc20_al"])
def test_the_island_flow_tables_name_the_basis_only_with_a_converted_cable(
    tmp_path, basis
):
    import pandas as pd

    from gridspine.drivers import campus_study as D
    from tests.gridspine.test_island_flow import spec
    from tests.gridspine.test_island_hours import write_run

    s = spec()
    if basis is not None:
        s["campus"]["cables"]["CB1"]["r_basis"] = basis
    run = write_run(tmp_path / "run", s)
    D.island_static_campus(run)
    flows = [f for n, f in D.ISLAND_STATIC_CSV.items() if n.startswith("flow")]
    assert sorted(flows) == sorted(MASTER_ISLAND_FLOW_HEADER)
    for fname in flows:
        _assert_basis(pd.read_csv(run / fname), basis, fname)
        if basis is None:
            assert (
                _header((run / fname).read_bytes()) == MASTER_ISLAND_FLOW_HEADER[fname]
            ), fname
    # the other island tables are not load flows and never carry it
    assert "cable_r_basis" not in pd.read_csv(run / D.ISLAND_STATIC_CSV["sc"]).columns


@pytest.mark.parametrize("basis", [None, "dc20_al"])
def test_the_poc_chart_and_voltage_control_flow_name_the_basis_only_with_a_converted_cable(
    tmp_path, basis
):
    import pandas as pd
    import yaml

    from gridspine.drivers import campus_study as D
    from tests.gridspine.test_voltage_control import _droop_run

    run, dirs = _droop_run(tmp_path)
    if basis is not None:  # the drafted hub has no cable: feed DC_LOAD over one
        spec = yaml.safe_load((run / D.CAMPUS_YAML).read_text())
        c = spec["campus"]
        c["buses"]["MV2"] = {"vn_kv": 20.0}
        c["cables"] = {
            "CB1": {
                "from_bus": "MV",
                "to_bus": "MV2",
                "length_km": t(1.0),
                "r_ohm_per_km": t(0.125),
                "x_ohm_per_km": t(0.1),
                "c_nf_per_km": t(0.0),
                "max_i_ka": t(3.0),
                "r_basis": basis,
            }
        }
        c["units"]["DC_LOAD"]["bus"] = "MV2"
        (run / D.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    D.voltage_control_campus(run, "vc_test", profile_dirs=dirs)
    for fname in (D.POC_PQ_CSV, D.VOLTAGE_CONTROL_LF_CSV):
        _assert_basis(pd.read_csv(run / fname), basis, fname)
        if basis is None:
            assert (
                _header((run / fname).read_bytes())
                == MASTER_VOLTAGE_CONTROL_HEADER[fname]
            ), fname
    assert "cable_r_basis" not in pd.read_csv(run / D.VOLTAGE_CONTROL_CSV).columns


@pytest.mark.parametrize("basis", [None, "dc20_al"])
def test_the_invest_pcc_table_names_the_basis_only_with_a_converted_cable(
    tmp_path, basis
):
    from gridspine.static.campus_invest import select_assets
    from tests.gridspine.test_campus_invest import (
        H7,
        PROFILE,
        WIDE,
        hourly,
        library,
        tr,
        wide_cable_spec,
    )

    s = wide_cable_spec()
    if basis is not None:
        s["campus"]["cables"]["CB1"]["r_basis"] = basis
    lib = library(tmp_path, transformers=[tr("T100", 100.0, 1.0e6)])
    table, sel = hourly((2030, 7, H7, {}))
    pcc = select_assets(s, table, sel, lib, WIDE, PROFILE)["pcc"]
    _assert_basis(pcc, basis, "pcc")
    if basis is None:
        assert _header(pcc.to_csv(index=False).encode()) == MASTER_INVEST_PCC_HEADER


#: master 8c8610df's campus_freq_losses.csv header for test_campus_island_frequency_driver's run.
MASTER_FREQ_LOSSES_HEADER = (
    "period,hour,i4_viable,i4_reason,dp_ac_mw,import_lossless_mw,losses_mw"
)


@pytest.mark.parametrize("basis", [None, "dc20_al"])
def test_the_island_frequency_losses_name_the_basis_only_with_a_converted_cable(
    tmp_path, basis
):
    """GK A R3: losses_mw is a load-flow result, so its table names the cable R basis."""
    import pandas as pd

    from gridspine.drivers import campus_study as D
    from tests.gridspine.test_campus_island_frequency_driver import (
        campus_spec as freq_spec,
    )
    from tests.gridspine.test_campus_island_frequency_driver import write_run

    s = freq_spec()
    if basis is not None:
        s["campus"]["cables"]["CB1"]["r_basis"] = basis
    run = write_run(tmp_path / "run", s)
    D.island_frequency_campus(run)
    _assert_basis(pd.read_csv(run / D.FREQ_LOSSES_CSV), basis, D.FREQ_LOSSES_CSV)
    if basis is None:
        assert (
            _header((run / D.FREQ_LOSSES_CSV).read_bytes()) == MASTER_FREQ_LOSSES_HEADER
        )
    assert "cable_r_basis" not in pd.read_csv(run / D.FREQ_BRIDGE_CSV).columns


@pytest.mark.parametrize("f_hz", [50, 60])
def test_a_basis_note_reads_as_the_house_style_sentence_at_its_integer_frequency(f_hz):
    """
    The report shows the BASIS_NOTE text as a sentence a reader can follow (UX review);
    the CSV keeps BASIS_NOTE, and the frequency stays an integer.
    """
    note = (
        f"conductor R at 90 °C (assumed, XLPE continuous), AC {f_hz} Hz with skin effect; "
        "upper bound at light load"
    )
    assert CR.BASIS_NOTE.format(f_hz=f_hz) == note
    assert CR.display_note(note) == (
        f"Cable resistance in this load flow: conductor resistance at 90 °C, AC {f_hz} Hz, "
        "with skin effect. The 90 °C is assumed, the continuous rating of XLPE cable. "
        "At light load the losses and voltage drop are an upper bound."
    )


@pytest.mark.parametrize(
    "text",
    [
        "conductor R at 20 °C",
        "conductor R at 90 °C (assumed, XLPE continuous), AC 50.0 Hz with skin effect; "
        "upper bound at light load",
        "conductor R at 90 °C (assumed, XLPE continuous), AC 50 Hz with skin effect; "
        "upper bound at light load; conductor R at 90 °C (assumed, XLPE continuous), "
        "AC 60 Hz with skin effect; upper bound at light load",
        "",
        None,
    ],
)
def test_a_text_that_is_no_basis_note_has_no_sentence(text):
    """A text matching no frequency's BASIS_NOTE is not shown as if it did."""
    assert CR.display_note(text) is None
