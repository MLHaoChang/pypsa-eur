"""Fault levels by control mode, grid-connected and islanded, I5.

Oracles worked by hand:
* a genset is a synchronous machine behind x''d with IEC 60909's K_G
  = c_max / (1 + x''d sin φ_rG) (spike 2: 1.589 kA, which also explains the
  first review's 1.563: it used K_G = 1.0261, which is not the IEC value);
* behind its own unit transformer it takes K_S instead;
* an inverter-only island: Σ k·In referred to the fault bus;
* the converter-aware minimum on the bus they share: the gensets' IEC minimum
  plus every counted converter at its minimum current, in phase (elsewhere a
  part flows back into the gensets: ``test_island_one_solve.py``);
* with the largest source out, the minimum without it.
"""
import copy
import math

import pandapower as pp
import pandas as pd
import pandapower.shortcircuit as sc
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import island_sc as ISC
from gridspine.static.campus_sc import campus_fault_levels
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_island_schema import genset, gfm_bess
from tests.gridspine.fixed_cable_temperature import cables_at_80_degc  # noqa: F401


def a_genset_island(rx=0.07, with_unit_trafo=False, oltc=False):
    """A 33 kV PCC bus, a 12.5 MVA genset (x''d 0.15, cos φ 0.8) on it, or
    on an 11 kV bus behind its own 15 MVA 33/11 kV transformer."""
    g = genset()
    g["unit_transformer"] = with_unit_trafo
    g["unit_transformer_oltc"] = oltc
    c = {"name": "GEN_ISLAND", "f_hz": 50,
         "pcc": {"bus": "PCC", "vn_kv": 33.0, "vm_pu": t(1.0), "sk_max_mva": t(500.0), "sk_min_mva": t(400.0),
                 "rx_max": t(0.1), "rx_min": t(0.1)},
         "buses": {}, "units": {}}
    gbus = "PCC"
    if with_unit_trafo:
        c["buses"]["GLV"] = {"vn_kv": 11.0}
        c["transformers"] = {"UT": {"hv_bus": "PCC", "lv_bus": "GLV", "sn_mva": t(15.0), "vn_hv_kv": t(33.0),
                                    "vn_lv_kv": t(11.0), "vk_percent": t(10.0), "vkr_percent": t(0.5),
                                    "pfe_kw": t(0.0), "i0_percent": t(0.0)}}
        gbus = "GLV"
    c["units"]["G"] = {"kind": "genset", "bus": gbus, "p_mw": t(10.0), "s_mva": t(12.5), "xd_pp": t(0.15),
                       "rx_sc": t(rx), "island": g}
    return {"campus": c}


def ik_genset_by_hand(c, un_kv=33.0, sn=12.5, xd=0.15, rx=0.07, cos_phi=0.8):
    kg = 1.1 / (1.0 + xd * math.sqrt(1.0 - cos_phi ** 2))
    x_ohm = xd * un_kv ** 2 / sn
    z = kg * x_ohm * math.hypot(1.0, rx)
    return c * un_kv / (math.sqrt(3) * z)


def bus_row(df, bus):
    return df.set_index("bus").loc[bus]


def test_a_genset_island_follows_iec_with_k_g_and_explains_the_review_residual():
    fl = ISC.island_fault_levels(build_campus(a_genset_island()))
    row = bus_row(fl, "PCC")
    assert row.ikss_max_ka == pytest.approx(ik_genset_by_hand(1.1), rel=1e-6)
    assert row.ikss_min_ka == pytest.approx(ik_genset_by_hand(1.0), rel=1e-6)
    # spike 2 (R = 0.01 ohm, so rx = 0.01 / 13.068): 1.589 kA, with K_G = 1.0092
    spike = ISC.island_fault_levels(build_campus(a_genset_island(rx=0.01 / (0.15 * 33 ** 2 / 12.5))))
    assert bus_row(spike, "PCC").ikss_max_ka == pytest.approx(1.589, abs=5e-4)


def _ps_unit_by_hand(k):
    """Z = K (t_r^2 Z_G + Z_THV) for the 12.5 MVA genset at 11 kV behind 15 MVA
    33/11 kV, vk 10 %, vkr 0.5 %, and Ik'' = c_max U_nQ / (sqrt 3 |Z|)."""
    xt = math.sqrt(0.10 ** 2 - 0.005 ** 2)
    zg = complex(0.07, 1.0) * 0.15 * 11.0 ** 2 / 12.5            # ohm at 11 kV
    zt = complex(0.005, xt) * 33.0 ** 2 / 15.0                    # ohm at 33 kV
    return 1.1 * 33.0 / (math.sqrt(3) * abs(k * ((33.0 / 11.0) ** 2 * zg + zt)))


def test_behind_its_unit_transformer_without_an_oltc_a_genset_takes_k_so():
    """IEC 60909-0 power station unit without an on-load tap changer:
    K_SO = (U_nQ/U_rG)(U_rTLV/U_rTHV) c_max / (1 + x''d sin phi) = 1.0092."""
    fl = ISC.island_fault_levels(build_campus(a_genset_island(with_unit_trafo=True)))
    kso = (33.0 / 11.0) * (11.0 / 33.0) * 1.1 / (1.0 + 0.15 * 0.6)
    assert bus_row(fl, "PCC").ikss_max_ka == pytest.approx(_ps_unit_by_hand(kso), rel=1e-4)


def test_behind_a_unit_transformer_with_an_oltc_a_genset_takes_k_s():
    """K_S = (U_nQ/U_rG)^2 (U_rTLV/U_rTHV)^2 c_max / (1 + |x''d - x_T| sin phi)."""
    fl = ISC.island_fault_levels(build_campus(a_genset_island(with_unit_trafo=True, oltc=True)))
    xt = math.sqrt(0.10 ** 2 - 0.005 ** 2)
    ks = (33.0 / 11.0) ** 2 * (11.0 / 33.0) ** 2 * 1.1 / (1.0 + abs(0.15 - xt) * 0.6)
    assert bus_row(fl, "PCC").ikss_max_ka == pytest.approx(_ps_unit_by_hand(ks), rel=1e-4)


def two_converters(control2="gfm_droop"):
    """Two 22 MVA converters on a 20 kV island bus: B1 GFM, B2 GFM or GFL."""
    b1 = gfm_bess()
    b1["i_max_pu"], b1["k_gfm_min"] = t(1.5), t(1.1)
    b2 = gfm_bess() if control2 == "gfm_droop" else {"control": "gfl_pq", "pf_rated": t(0.95)}
    return {"campus": {
        "name": "INV_ISLAND", "f_hz": 50,
        "pcc": {"bus": "PCC", "vn_kv": 20.0, "vm_pu": t(1.0), "sk_max_mva": t(300.0), "sk_min_mva": t(200.0),
                "rx_max": t(0.1), "rx_min": t(0.1)},
        "buses": {"A": {"vn_kv": 20.0}},
        "cables": {"F": {"from_bus": "PCC", "to_bus": "A", "length_km": t(2.0), "r_ohm_per_km": t(0.1),
                         "x_ohm_per_km": t(0.1), "c_nf_per_km": t(0.0), "max_i_ka": t(1.0)}},
        "units": {
            "B1": {"kind": "bess", "bus": "PCC", "p_mw": t(20.0), "e_mwh": t(20.0), "s_mva": t(22.0),
                   "k_sc": t(1.1), "rx_sc": t(0.1), "island": b1},
            "B2": {"kind": "pv", "bus": "A", "p_mw": t(20.0), "s_mva": t(22.0), "k_sc": t(1.1), "rx_sc": t(0.1),
                   "island": b2},
        }}}


IN_20 = 22.0 / (math.sqrt(3) * 20.0)          # kA rated current of a 22 MVA unit at 20 kV


def test_an_inverter_only_island_is_the_sum_of_the_converter_currents():
    fl = ISC.island_fault_levels(build_campus(two_converters()))
    for bus in ("PCC", "A"):
        row = bus_row(fl, bus)
        assert row.ikss_max_ka == pytest.approx((1.5 + 1.2) * IN_20, rel=1e-9)     # i_max of each GFM
        assert row.ikss_min_ka == pytest.approx((1.1 + 1.0) * IN_20, rel=1e-9)     # k_gfm_min of each
        assert row.method_min == "converter-aware (not IEC 60909)"


def test_a_gfl_converter_is_dropped_from_the_minimum_unless_kept():
    camp = build_campus(two_converters(control2="gfl_pq"))
    dropped = bus_row(ISC.island_fault_levels(camp), "A")
    assert dropped.ikss_max_ka == pytest.approx((1.5 + 1.1) * IN_20, rel=1e-9)     # GFL at k_sc in the max
    assert dropped.ikss_min_ka == pytest.approx(1.1 * IN_20, rel=1e-9)
    kept = bus_row(ISC.island_fault_levels(camp, gfl_min_case="keep"), "A")
    assert kept.ikss_min_ka == pytest.approx((1.1 + 1.1) * IN_20, rel=1e-9)


def test_with_the_largest_source_out_the_minimum_loses_it():
    camp = build_campus(two_converters())
    row = bus_row(ISC.island_fault_levels(camp), "A")
    assert row.largest_out in ("B1", "B2")
    rest = {"B1": 1.0, "B2": 1.1}[row.largest_out]                 # the other one's k_gfm_min
    assert row.ikss_min_n1_ka == pytest.approx(rest * IN_20, rel=1e-9)


def test_on_their_shared_bus_the_minimum_is_the_genset_minimum_plus_the_converters_in_phase():
    s = a_genset_island()
    b = gfm_bess()
    s["campus"]["units"]["B"] = {"kind": "bess", "bus": "PCC", "p_mw": t(5.0), "e_mwh": t(5.0), "s_mva": t(6.0),
                                 "k_sc": t(1.1), "rx_sc": t(0.1), "island": b}
    row = bus_row(ISC.island_fault_levels(build_campus(s)), "PCC")
    in_b = 6.0 / (math.sqrt(3) * 33.0)
    assert row.ikss_min_ka == pytest.approx(ik_genset_by_hand(1.0) + 1.0 * in_b, rel=1e-6)
    assert row.ikss_max_ka > ik_genset_by_hand(1.1)                 # the converter adds to the max


def test_pandapower_still_leaves_converters_out_of_its_minimum():
    """IEC 60909-0:2016 lets full-converter sources be neglected in the min
    case, and pandapower does (spike 3). The converter-aware minimum exists
    because of it; if pandapower ever changes, this fails and the module's
    minimum must be revisited."""
    net = pp.create_empty_network(sn_mva=1.0)
    a = pp.create_bus(net, 33.0)
    pp.create_gen(net, a, p_mw=0.0, vm_pu=1.0, sn_mva=12.5, vn_kv=33.0, xdss_pu=0.15, rdss_ohm=0.01, cos_phi=0.8)
    pp.create_sgen(net, a, p_mw=0.0, sn_mva=10.0, k=1.2, rx=0.1, generator_type="current_source")
    sc.calc_sc(net, case="min")
    with_sgen = float(net.res_bus_sc.at[a, "ikss_ka"])
    net.sgen["in_service"] = False
    sc.calc_sc(net, case="min")
    assert with_sgen == pytest.approx(float(net.res_bus_sc.at[a, "ikss_ka"]), rel=1e-12)


def test_a_ups_feeds_no_fault_in_the_island_either():
    s = two_converters()
    s["campus"]["units"]["L"] = {"kind": "load", "bus": "A", "p_mw": t(10.0), "pf": t(0.95)}
    s["campus"]["units"]["U"] = {"kind": "ups", "bus": "A", "p_mw": t(10.0), "e_mwh": t(2.5), "s_mva": t(11.0),
                                 "island": {"it_load": ["L"], "walk_in_s": t(15.0), "f_window_hz": t(2.0)}}
    with_ups = bus_row(ISC.island_fault_levels(build_campus(s)), "A")
    assert with_ups.ikss_max_ka == pytest.approx((1.5 + 1.2) * IN_20, rel=1e-9)


# ── grid-connected (campus_sc) ─────────────────────────────────────────────

def test_grid_connected_converters_are_unchanged_by_the_genset_model():
    """Without a genset installed, campus_fault_levels is pandapower on the
    campus net exactly as before I5."""
    camp = build_campus(campus_spec())
    fl = campus_fault_levels(camp, installed={"BESS1", "PV1"}).set_index("bus")
    net = copy.deepcopy(camp.net)
    net.sgen["in_service"] = net.sgen["name"].isin({"BESS1", "PV1"})
    sc.calc_sc(net, case="max")
    for name, ik in zip(net.bus["name"], net.res_bus_sc["ikss_ka"]):
        assert fl.at[name, "ikss_max_ka"] == pytest.approx(ik, rel=1e-9)


def test_grid_connected_a_genset_is_a_synchronous_machine_not_a_current_source():
    """The C1 ledger line retired: GEN1 (10 MW, 12.5 MVA, x''d 0.15, R/X 0.07)
    is a pandapower gen with K_G, built here independently of the module."""
    camp = build_campus(campus_spec())
    fl = campus_fault_levels(camp, installed={"GEN1"}).set_index("bus")
    net = copy.deepcopy(camp.net)
    i = net.sgen.index[net.sgen["name"] == "GEN1"][0]
    bus = int(net.sgen.at[i, "bus"])
    net.sgen["in_service"] = False
    x_ohm = 0.15 * 20.0 ** 2 / 12.5
    pp.create_gen(net, bus, p_mw=0.0, vm_pu=1.0, sn_mva=12.5, vn_kv=20.0, xdss_pu=0.15,
                  rdss_ohm=0.07 * x_ohm, cos_phi=0.8, name="GEN1")
    sc.calc_sc(net, case="max")
    for name, ik in zip(net.bus["name"], net.res_bus_sc["ikss_ka"]):
        assert fl.at[name, "ikss_max_ka"] == pytest.approx(ik, rel=1e-9)
    # and it differs from the old 1/x''d current source, which ignored K_G and the network
    old = copy.deepcopy(camp.net)
    old.sgen["in_service"] = old.sgen["name"] == "GEN1"
    sc.calc_sc(old, case="max")
    mv2 = list(net.bus["name"]).index("MV2")
    assert float(old.res_bus_sc["ikss_ka"].iloc[mv2]) != pytest.approx(fl.at["MV2", "ikss_max_ka"], rel=1e-3)


def test_grid_connected_a_gfm_converter_feeds_its_current_limit():
    s = campus_spec()
    b = gfm_bess()
    b["i_max_pu"] = t(1.5)
    s["campus"]["units"]["BESS1"]["island"] = b
    camp = build_campus(s)
    fl = campus_fault_levels(camp, installed={"BESS1"}).set_index("bus")
    net = copy.deepcopy(camp.net)
    net.sgen["in_service"] = net.sgen["name"] == "BESS1"
    net.sgen.loc[net.sgen["name"] == "BESS1", "k"] = 1.5
    sc.calc_sc(net, case="max")
    for name, ik in zip(net.bus["name"], net.res_bus_sc["ikss_ka"]):
        assert fl.at[name, "ikss_max_ka"] == pytest.approx(ik, rel=1e-9)


def test_grid_connected_a_ups_feeds_no_fault():
    s = campus_spec()
    s["campus"]["units"]["UPS1"] = {"kind": "ups", "bus": "MV2", "p_mw": t(20.0), "e_mwh": t(5.0), "s_mva": t(22.0),
                                    "island": {"it_load": ["DC_LOAD"], "walk_in_s": t(15.0), "f_window_hz": t(2.0)}}
    camp = build_campus(s)
    with_ups = campus_fault_levels(camp, installed={"BESS1", "UPS1"}).set_index("bus")
    without = campus_fault_levels(camp, installed={"BESS1"}).set_index("bus")
    for bus in with_ups.index:
        assert with_ups.at[bus, "ikss_max_ka"] == pytest.approx(without.at[bus, "ikss_max_ka"], rel=1e-12)


# ── GC-08f: two gensets of different x''d on one bus ──────────────────────
#
# By hand, IEC 60909-0: each machine its own K_G = c_max / (1 + x''d sin phi_rG)
# (U_n = U_rG, so the voltage ratio is 1), with c_max = 1.1 in K_G in BOTH the
# maximum and the minimum case (eq. 18); the source voltage takes c_max = 1.1
# for the maximum and c_min = 1.0 for the minimum. The fault is fed through
# the sum of the corrected admittances:
#   Ik'' = c U_n / sqrt(3) * |sum_i 1 / (K_G,i (R_i + j X_i))|,  X_i = x''d U_n^2 / S_rG
# 33 kV; G 12.5 MVA x''d 0.15, G2 8 MVA x''d 0.20; cos phi_rG 0.8; R/X 0.07 both:
IK_G_KA, IK_G2_KA = 1.5852919763909101, 0.7818834555117      # each alone, c = 1.1
IK_BOTH_MAX_KA, IK_BOTH_MIN_KA = 2.36717543190261, 2.1519776653660085
# the same with G2 at R/X 0.03 (G2 alone 0.7834442584534255 kA)
IK_BOTH_RX_MAX_KA, IK_BOTH_RX_MIN_KA = 2.368318992687969, 2.153017266079972
#: pandapower's bus-wide K_G, the last generator's: G2's (G then G2) or G's
#: (G2 then G). What the fold undoes.
IK_PANDAPOWER_LAST_KG_KA = {"G2 last": 2.4108073211610743, "G last": 2.346232125058547}


def _ip_alone_and_together(camp):
    return {k: campus_fault_levels(camp, installed=set(k), island=True).set_index("bus").at["PCC", "ip_max_ka"]
            for k in (("G",), ("G2",), ("G", "G2"))}


def two_gensets_one_bus(order=("G", "G2"), rx2=0.07):
    """The genset island with a second, 8 MVA genset of x''d 0.20 (cos φ 0.8,
    R/X ``rx2``) on the same 33 kV bus, the units in ``order``."""
    spec = a_genset_island()
    g = spec["campus"]["units"].pop("G")
    g2 = copy.deepcopy(g) | {"p_mw": t(6.4), "s_mva": t(8.0), "xd_pp": t(0.20), "rx_sc": t(rx2)}
    both = {"G": g, "G2": g2}
    spec["campus"]["units"] = {u: both[u] for u in order}
    return spec


def _bare_two_gens(order=((12.5, 0.15), (8.0, 0.20)), vn=33.0, rx=0.07):
    net = pp.create_empty_network()
    b = pp.create_bus(net, vn, name="B")
    for k, (sn, xd) in enumerate(order):
        pp.create_gen(net, b, p_mw=0.0, vm_pu=1.0, sn_mva=sn, vn_kv=vn, xdss_pu=xd,
                      rdss_ohm=rx * xd * vn ** 2 / sn, cos_phi=0.8, name=f"G{k + 1}")
    return net


def test_canary_pandapower_still_takes_one_k_g_per_bus():
    """If this fails, pandapower now applies K_G per generator: remove
    ``island_sc.fold_k_g_on_shared_buses`` (it would correct twice)."""
    got = {}
    for key, order in (("G2 last", ((12.5, 0.15), (8.0, 0.20))), ("G last", ((8.0, 0.20), (12.5, 0.15)))):
        net = _bare_two_gens(order)
        sc.calc_sc(net, case="max")
        got[key] = float(net.res_bus_sc.at[0, "ikss_ka"])
    assert got == pytest.approx(IK_PANDAPOWER_LAST_KG_KA, rel=1e-9), (
        "pandapower no longer takes the last generator's K_G for the whole bus; "
        "drop island_sc.fold_k_g_on_shared_buses")


@pytest.mark.parametrize("order", [("G", "G2"), ("G2", "G")])
def test_two_gensets_of_different_xd_on_one_bus_give_the_sum_of_their_admittances(order):
    """Red before GC-08f in both orders: 2.411 kA (G2's K_G on both, +1.8 %)
    or 2.346 kA (G's, -0.9 %, the unsafe side)."""
    camp = build_campus(two_gensets_one_bus(order))
    row = bus_row(ISC.island_fault_levels(camp), "PCC")
    assert row.ikss_max_ka == pytest.approx(IK_BOTH_MAX_KA, rel=1e-6)
    assert row.ikss_min_ka == pytest.approx(IK_BOTH_MIN_KA, rel=1e-6)
    for u, ik in (("G", IK_G_KA), ("G2", IK_G2_KA)):
        assert bus_row(ISC.island_fault_levels(camp, online={u}), "PCC").ikss_max_ka == pytest.approx(ik, rel=1e-6)
    # with equal R/X the sum of the admittances is the sum of each alone
    assert IK_BOTH_MAX_KA == pytest.approx(IK_G_KA + IK_G2_KA, rel=1e-12)
    # the switchgear duty sees the same sum
    fl = campus_fault_levels(camp, installed=set(order), island=True).set_index("bus")
    assert fl.at["PCC", "ikss_max_ka"] == pytest.approx(IK_BOTH_MAX_KA, rel=1e-6)
    assert fl.at["PCC", "ikss_min_ka"] == pytest.approx(IK_BOTH_MIN_KA, rel=1e-6)


# G2 at cos phi_rG 0.9 instead (G at 0.8), the same hand sum, c_max / c_min
IK_BOTH_COS_MAX_KA, IK_BOTH_COS_MIN_KA = 2.344262043244247, 2.1311473120402242


@pytest.mark.parametrize("order", [("G", "G2"), ("G2", "G")])
def test_two_gensets_of_different_cos_phi_on_one_bus_give_the_sum_of_their_admittances(order):
    """Each machine its own K_G from its own cos phi_rG, whatever the order."""
    spec = two_gensets_one_bus(order)
    spec["campus"]["units"]["G2"]["island"]["cos_phi_r"] = t(0.9)
    camp = build_campus(spec)
    fl = campus_fault_levels(camp, installed=set(order), island=True).set_index("bus")
    assert fl.at["PCC", "ikss_max_ka"] == pytest.approx(IK_BOTH_COS_MAX_KA, rel=1e-6)
    assert fl.at["PCC", "ikss_min_ka"] == pytest.approx(IK_BOTH_COS_MIN_KA, rel=1e-6)
    row = bus_row(ISC.island_fault_levels(camp), "PCC")
    assert row.ikss_max_ka == pytest.approx(IK_BOTH_COS_MAX_KA, rel=1e-6)


def _two_gens_on_switched_buses(order=((12.5, 0.15), (8.0, 0.20)), closed=True, z_ohm=0.0, chain=False):
    """33 kV buses A and B (A, B and C with ``chain``) joined in a row by
    bus-bus switches, a generator on each end bus (the first of ``order`` on
    A), the fault at A."""
    net = pp.create_empty_network()
    buses = [pp.create_bus(net, 33.0, name=n) for n in ("ABC" if chain else "AB")]
    for f, to in zip(buses, buses[1:]):
        pp.create_switch(net, f, to, et="b", closed=closed, z_ohm=z_ohm)
    for k, (b, (sn, xd)) in enumerate(zip((buses[0], buses[-1]), order)):
        pp.create_gen(net, b, p_mw=0.0, vm_pu=1.0, sn_mva=sn, vn_kv=33.0, xdss_pu=xd,
                      rdss_ohm=0.07 * xd * 33.0 ** 2 / sn, cos_phi=0.8, name=f"G{k + 1}")
    return net


def _out_of_service(bus):
    net = _two_gens_on_switched_buses()
    net.bus.at[bus, "in_service"] = False
    return net


#: pandapower's Ik'' at A (at B when A is out) without the fold, per switch clause: fused (G2's
#: K_G on both, the GC-08f number) or not (G1 alone; or through the switch
#: impedance, each with its own K_G)
PANDAPOWER_FUSES = {
    "closed, z_ohm 0": (lambda: _two_gens_on_switched_buses(), [0, 0], IK_PANDAPOWER_LAST_KG_KA["G2 last"]),
    "open": (lambda: _two_gens_on_switched_buses(closed=False), [0, 1], IK_G_KA),
    "z_ohm > 0": (lambda: _two_gens_on_switched_buses(z_ohm=0.5), [0, 1], 2.3596636377839233),
    "bus B out of service": (lambda: _out_of_service(1), [0, 1], IK_G_KA),
    "bus A out of service": (lambda: _out_of_service(0), [0, 1], IK_G2_KA),
    "chain A-B-C": (lambda: _two_gens_on_switched_buses(chain=True), [0, 0, 0],
                    IK_PANDAPOWER_LAST_KG_KA["G2 last"]),
}


@pytest.mark.parametrize("clause", PANDAPOWER_FUSES)
def test_canary_island_sc_fused_buses_follows_pandapowers_bus_fusing(clause):
    """``island_sc._fused_buses`` copies pandapower's rule for fusing buses
    over closed bus-bus switches. If this fails, pandapower changed that
    clause: update ``_fused_buses`` to match."""
    make, groups, ik = PANDAPOWER_FUSES[clause]
    net = make()
    assert list(ISC._fused_buses(net)) == groups, f"{clause}: island_sc._fused_buses no longer agrees"
    sc.calc_sc(net, case="max")
    at = 1 if clause == "bus A out of service" else 0
    assert float(net.res_bus_sc.at[at, "ikss_ka"]) == pytest.approx(ik, rel=1e-9), (
        f"{clause}: pandapower fuses buses differently now; update island_sc._fused_buses")


def test_canary_pandapower_needs_the_switch_impedance_column():
    """``_fused_buses`` reads a missing ``z_ohm`` as 0 (fused); pandapower
    refuses such a switch table. If this fails, check which way pandapower
    now reads it and update ``island_sc._fused_buses``."""
    net = _two_gens_on_switched_buses()
    net.switch = net.switch.drop(columns="z_ohm")
    assert list(ISC._fused_buses(net)) == [0, 0]
    with pytest.raises(KeyError, match="z_ohm"):
        sc.calc_sc(net, case="max")


@pytest.mark.parametrize("order", [((12.5, 0.15), (8.0, 0.20)), ((8.0, 0.20), (12.5, 0.15))])
def test_gensets_on_buses_fused_by_a_closed_switch_give_the_sum_of_their_admittances(order):
    """GC-08i: pandapower fuses buses joined by a closed bus-bus switch (a
    bypassed series capacitor, say) into one bus with one K_G. Red before
    the fix: -0.45 % (the unsafe side) or +1.8 %, by order."""
    net = _two_gens_on_switched_buses(order)
    ISC.fold_k_g_on_shared_buses(net)
    sc.calc_sc(net, case="max")
    assert float(net.res_bus_sc.at[0, "ikss_ka"]) == pytest.approx(IK_BOTH_MAX_KA, rel=1e-6)
    assert float(net.res_bus_sc.at[1, "ikss_ka"]) == pytest.approx(IK_BOTH_MAX_KA, rel=1e-6)


@pytest.mark.parametrize("switch", [{"closed": False}, {"z_ohm": 0.5}])
def test_gensets_on_buses_the_switch_does_not_fuse_are_left_as_built(switch):
    """An open switch, or one with an impedance, keeps two pandapower buses,
    each with its own generator's K_G: nothing to fold."""
    net = _two_gens_on_switched_buses(**switch)
    before = net.gen.copy()
    ISC.fold_k_g_on_shared_buses(net)
    pd.testing.assert_frame_equal(net.gen, before)


@pytest.mark.parametrize("order", [((12.5, 0.15), (8.0, 0.20)), ((8.0, 0.20), (12.5, 0.15))])
def test_a_chain_of_closed_switches_fuses_every_bus_on_it(order):
    net = _two_gens_on_switched_buses(order, chain=True)
    ISC.fold_k_g_on_shared_buses(net)
    sc.calc_sc(net, case="max")
    assert float(net.res_bus_sc.at[0, "ikss_ka"]) == pytest.approx(IK_BOTH_MAX_KA, rel=1e-6)


def test_the_fold_refuses_a_fused_group_once_naming_every_bus_in_it():
    """One refusal for the group, all its buses in bus order, the empty
    middle one included."""
    net = _two_gens_on_switched_buses(chain=True)
    net.gen.at[1, "vn_kv"] = 34.0
    with pytest.raises(ValueError) as err:
        ISC.fold_k_g_on_shared_buses(net)
    assert str(err.value).startswith("buses A, B, C (switch-fused; generators G1, G2): generators of")


def test_a_fused_group_with_one_in_service_gen_and_other_sources_is_left_as_built():
    """Only in-service gens are folded: a lone one in a fused group keeps its
    x''d, R and cos phi, and the static generators and the grid are never
    touched."""
    net = _two_gens_on_switched_buses()
    net.gen.at[1, "in_service"] = False
    pp.create_sgen(net, 1, p_mw=1.0, sn_mva=2.0, k=1.2)
    pp.create_ext_grid(net, 0, s_sc_max_mva=500.0, rx_max=0.1)
    before = {t: getattr(net, t).copy() for t in ("gen", "sgen", "ext_grid")}
    ISC.fold_k_g_on_shared_buses(net)
    for t, frame in before.items():
        pd.testing.assert_frame_equal(getattr(net, t), frame)


def two_gensets_behind_a_bypassed_series_cap(order=("G", "G2")):
    """G on PCC, G2 on PCC2 across a series capacitor (bypassed for faults,
    so a closed bus-bus switch fuses the two buses), the units in ``order``."""
    spec = two_gensets_one_bus(order)
    c = spec["campus"]
    c["buses"]["PCC2"] = {"vn_kv": 33.0}
    c["units"]["G2"]["bus"] = "PCC2"
    c["series_capacitors"] = {"SC1": {"from_bus": "PCC", "to_bus": "PCC2", "xc_ohm": t(5.0, "datasheet"),
                                      "protection": "bypassed"}}
    return spec


@pytest.mark.parametrize("order", [("G", "G2"), ("G2", "G")])
def test_gensets_across_a_bypassed_series_cap_give_the_sum_of_their_admittances(order):
    """GC-08i through the campus: ``machine_net`` folds after the bypass
    switch is in. Red before the fix in one order or the other."""
    camp = build_campus(two_gensets_behind_a_bypassed_series_cap(order))
    net0, params0 = copy.deepcopy(camp.net), camp.params.copy()
    for bus in ("PCC", "PCC2"):
        row = bus_row(ISC.island_fault_levels(camp), bus)
        assert row.ikss_max_ka == pytest.approx(IK_BOTH_MAX_KA, rel=1e-6)
        assert row.ikss_min_ka == pytest.approx(IK_BOTH_MIN_KA, rel=1e-6)
    fl = campus_fault_levels(camp, installed=set(order), island=True).set_index("bus")
    assert fl.at["PCC", "ikss_max_ka"] == pytest.approx(IK_BOTH_MAX_KA, rel=1e-6)
    for table in ("gen", "sgen", "bus", "impedance", "switch"):      # the campus stays as built
        pd.testing.assert_frame_equal(getattr(camp.net, table), getattr(net0, table))
    pd.testing.assert_frame_equal(camp.params, params0)


def test_two_gensets_of_unequal_r_x_stay_at_or_below_the_sum_of_each_alone():
    """Unequal R/X: Ik'' is the hand admittance sum, below the sum of each
    alone. kappa comes from IEC 60909-0's fictitious R_Gf = 0.07 X''d for
    every HV machine under 100 MVA (not the stated R/X), so both units share
    kappa = 1.02 + 0.98 e^(-3 * 0.07) (one R/X at the fault: IEC methods A,
    B and C agree) and ip = kappa sqrt(2) Ik'', with Ik'' the hand sum, so
    the peak too stays at or below the sum of each alone."""
    camp = build_campus(two_gensets_one_bus(rx2=0.03))
    fl = campus_fault_levels(camp, installed={"G", "G2"}, island=True).set_index("bus")
    assert fl.at["PCC", "ikss_max_ka"] == pytest.approx(IK_BOTH_RX_MAX_KA, rel=1e-6)
    assert fl.at["PCC", "ikss_min_ka"] == pytest.approx(IK_BOTH_RX_MIN_KA, rel=1e-6)
    assert fl.at["PCC", "ikss_max_ka"] < IK_G_KA + 0.7834442584534255
    ip = _ip_alone_and_together(camp)
    kappa = 1.02 + 0.98 * math.exp(-3 * 0.07)
    assert ip[("G", "G2")] == pytest.approx(kappa * math.sqrt(2) * IK_BOTH_RX_MAX_KA, rel=1e-6)
    assert ip[("G", "G2")] < ip[("G",)] + ip[("G2",)]


def test_the_fold_never_reaches_the_campus_tables():
    """``machine_net`` folds a deep copy: the campus net, its genset rows and
    every x''d / cos φ the campus shows are as built after a fault run."""
    camp = build_campus(two_gensets_one_bus())
    net0, params0 = copy.deepcopy(camp.net), camp.params.copy()
    ISC.island_fault_levels(camp)
    campus_fault_levels(camp, installed={"G", "G2"}, island=True)
    folded = ISC.machine_net(camp, {"G", "G2"}, island=True).gen.set_index("name")
    assert folded.at["G", "cos_phi"] == 1.0                   # the SC copy is folded
    for table in ("gen", "sgen", "bus"):
        pd.testing.assert_frame_equal(getattr(camp.net, table), getattr(net0, table))
    pd.testing.assert_frame_equal(camp.params, params0)


def test_with_equal_r_x_the_peak_of_two_gensets_is_the_sum_of_each_alone():
    camp = build_campus(two_gensets_one_bus())
    ip = _ip_alone_and_together(camp)
    assert ip[("G", "G2")] == pytest.approx(ip[("G",)] + ip[("G2",)], rel=1e-6)


def test_a_genset_alone_on_its_bus_is_left_as_built():
    """A lone genset, or one beside an out-of-service gen, keeps its x''d, R
    and cos φ."""
    camp = build_campus(two_gensets_one_bus())
    g = ISC.machine_net(camp, {"G"}, island=True).gen.set_index("name").loc["G"]
    assert (g.xdss_pu, g.cos_phi) == (pytest.approx(0.15), pytest.approx(0.8))
    net = _bare_two_gens()
    net.gen.at[1, "in_service"] = False
    before = net.gen.copy()
    ISC.fold_k_g_on_shared_buses(net)
    pd.testing.assert_frame_equal(net.gen, before)


@pytest.mark.parametrize("change, match", [
    ({"vn_kv": 34.0}, "rated voltage"),
    ({"pg_percent": 5.0}, "rated voltage"),
    ({"xdss_pu": 0.0}, "x''d must be > 0"),
    ({"xdss_pu": float("nan")}, "x''d must be > 0"),
    ({"xdss_pu": -0.15}, "x''d must be > 0"),
    ({"rdss_ohm": float("nan")}, "R must be finite and >= 0"),
    ({"rdss_ohm": -0.1}, "R must be finite and >= 0"),
    ({"cos_phi": 0.0}, "cos phi in"),
    ({"cos_phi": float("nan")}, "cos phi in"),
    ({"cos_phi": 1.2}, "cos phi in"),
])
def test_the_fold_refuses_by_name_what_it_cannot_fold(change, match):
    net = _bare_two_gens()
    for col, v in change.items():
        net.gen.at[1, col] = v
    with pytest.raises(ValueError, match=match) as err:
        ISC.fold_k_g_on_shared_buses(net)
    assert "bus B (generators G1, G2)" in str(err.value)


def test_the_fold_refuses_a_power_station_unit_on_a_shared_bus():
    """An IEC 60909 power station unit is one machine behind its own
    transformer."""
    net = _bare_two_gens()
    hv = pp.create_bus(net, 132.0)
    unit_trafo = pp.create_transformer_from_parameters(net, hv, 0, 25.0, 132.0, 33.0, 0.5, 12.0, 0.0, 0.0)
    net.gen.at[0, "power_station_trafo"] = unit_trafo
    with pytest.raises(ValueError, match=r"bus B \(generators G1, G2\): a power station unit"):
        ISC.fold_k_g_on_shared_buses(net)


def test_the_fold_takes_cos_phi_one_and_an_empty_power_station_column():
    """cos φ = 1 is a valid rating (K_G = c_max, nothing to fold), so is a
    stator R of 0, and a
    ``power_station_trafo`` column with no unit set refuses nothing."""
    net = _bare_two_gens()
    net.gen["power_station_trafo"] = float("nan")
    net.gen.at[1, "cos_phi"] = 1.0
    net.gen.at[1, "rdss_ohm"] = 0.0                                     # R = 0 is valid too
    ISC.fold_k_g_on_shared_buses(net)
    assert net.gen.at[1, "xdss_pu"] == pytest.approx(0.20)               # sin phi 0: as built
    assert net.gen.at[0, "xdss_pu"] == pytest.approx(0.15 / (1 + 0.15 * 0.6))
    assert list(net.gen["cos_phi"]) == [1.0, 1.0]


def test_machine_net_refuses_a_unit_transformer_genset_sharing_its_bus():
    """Through the campus: a genset behind its own unit transformer with a
    second genset on its LV bus is not an IEC power station unit; the fault
    run fails closed, naming the bus and both machines."""
    spec = a_genset_island(with_unit_trafo=True)
    g = spec["campus"]["units"]["G"]
    g2 = copy.deepcopy(g) | {"p_mw": t(6.4), "s_mva": t(8.0), "xd_pp": t(0.20)}
    g2["island"] = copy.deepcopy(g["island"]) | {"unit_transformer": False}
    spec["campus"]["units"]["G2"] = g2
    camp = build_campus(spec)
    with pytest.raises(ValueError, match=r"bus GLV \(generators G, G2\): a power station unit"):
        ISC.island_fault_levels(camp)
    with pytest.raises(ValueError, match=r"bus GLV \(generators G, G2\): a power station unit"):
        campus_fault_levels(camp, installed={"G", "G2"}, island=True)
