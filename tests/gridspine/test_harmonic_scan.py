"""The harmonic impedance scan at the PoC (datacenter grid readiness issue 12, part 3)."""
import math

import numpy as np
import pandapower as pp
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import harmonic_scan as hs


def _net(f_hz=50.0, s_sc=1000.0, rx=0.1, caps=(), line_km=None):
    """A grid at 33 kV with capacitor banks ``(q_mvar, steps)`` at the PoC; with ``line_km``, the PoC is
    a cable's far end."""
    net = pp.create_empty_network(sn_mva=100.0, f_hz=f_hz)
    grid = pp.create_bus(net, vn_kv=33.0, name="grid")
    pp.create_ext_grid(net, grid, s_sc_max_mva=s_sc, s_sc_min_mva=s_sc / 2, rx_max=rx, rx_min=rx)
    poc = grid
    if line_km is not None:
        poc = pp.create_bus(net, vn_kv=33.0, name="poc")
        pp.create_line_from_parameters(net, grid, poc, length_km=line_km, r_ohm_per_km=0.1, x_ohm_per_km=0.3,
                                       c_nf_per_km=0.0, max_i_ka=1.0, name="cable")
    for k, (q, steps) in enumerate(caps):
        pp.create_shunt(net, poc, q_mvar=-q / steps, p_mw=0.0, step=0, max_step=steps, name=f"C{k + 1}")
    return net, poc


def _cases(net):
    eg = net.ext_grid.iloc[0]
    return {"max": (float(eg["s_sc_max_mva"]), float(eg["rx_max"])),
            "min": (float(eg["s_sc_min_mva"]), float(eg["rx_min"]))}


@pytest.mark.parametrize("f_hz", [50.0, 60.0])
def test_the_peak_lands_on_the_parallel_resonance(f_hz):
    net, poc = _net(f_hz=f_hz, s_sc=1000.0, rx=0.05, caps=[(10.0, 1)])
    study = hs.impedance_scan(net, poc, {"max": (1000.0, 0.05)})
    h_r = math.sqrt(1000.0 / (1.1 * 10.0))                          # c = 1.1 in the max case: 9.53
    res = study.resonance[study.resonance["cap_state"] == "C1=1/1"]
    assert len(res) == 1
    assert abs(res.iloc[0]["h_r"] - h_r) <= hs.DH + 1e-9
    assert res.iloc[0]["f_hz"] == pytest.approx(res.iloc[0]["h_r"] * f_hz)
    scan = study.scan
    assert np.allclose(scan["f_hz"], scan["h"] * f_hz)
    assert set(scan["label"]) == {hs.LABEL} and set(study.resonance["label"]) == {hs.LABEL}


def test_r_grows_with_root_h_and_x_with_h():
    net, poc = _net(s_sc=1e9, rx=0.0, line_km=5.0)                  # a stiff grid: Z_poc is the cable
    study = hs.impedance_scan(net, poc, {"max": (1e9, 0.0)})
    s = study.scan.set_index("h")
    r1, x1 = s.at[1.0, "r_ohm"], s.at[1.0, "x_ohm"]
    assert r1 == pytest.approx(0.5, rel=1e-6) and x1 == pytest.approx(1.5, rel=1e-4)
    for h in (4.0, 9.0, 25.0):
        assert s.at[h, "r_ohm"] / r1 == pytest.approx(math.sqrt(h), rel=1e-6)
        assert s.at[h, "x_ohm"] / x1 == pytest.approx(h, rel=1e-4)


def test_a_flat_response_has_no_resonance_row():
    net, poc = _net(line_km=5.0)
    study = hs.impedance_scan(net, poc, _cases(net))
    assert study.resonance.empty
    assert all(g["z_ohm"].is_monotonic_increasing for _, g in study.scan.groupby("case"))


def test_the_peak_needs_its_prominence():
    z = np.array([1.0, 1.2, 1.4, 1.3, 1.2, 1.3, 3.0, 1.0, 0.9])
    assert [i for i, _ in hs.peaks(z)] == [6]                       # the 1.4 ripple stands 1.17x, not 1.5x


def test_the_weaker_grid_resonates_lower():
    net, poc = _net(s_sc=1000.0, caps=[(10.0, 1)])
    res = hs.impedance_scan(net, poc, _cases(net)).resonance.set_index("case")
    assert res.at["min", "h_r"] < res.at["max", "h_r"]
    assert res.at["min", "h_r"] == pytest.approx(math.sqrt(500.0 / 10.0), abs=hs.DH)


def test_every_step_count_is_scanned_and_a_part_switched_bank_flags():
    # 3 steps of 10 MVAr on 1000 MVA: h_r = sqrt(1000 / 10 s) = 10, 7.07, 5.77. One step sits 3 orders
    # from 7 and 13; two steps 0.07 from 7 (flag); all three 0.77 from 5 (clear)
    net, poc = _net(s_sc=1000.0, rx=0.02, caps=[(30.0, 3)])
    study = hs.impedance_scan(net, poc, {"min": (1000.0, 0.02)}, limit_h=0.5)      # c = 1.0
    assert sorted(study.scan["cap_state"].unique()) == ["C1=0/3", "C1=1/3", "C1=2/3", "C1=3/3"]
    res = study.resonance.set_index("cap_state")
    assert res.at["C1=2/3", "verdict"] == "flag" and res.at["C1=2/3", "nearest_order"] == 7
    assert res.at["C1=3/3", "verdict"] == "clear"
    assert "C1=0/3" not in res.index
    assert not res["assumed"].any()


def test_too_many_combinations_fall_back_with_a_note():
    net, poc = _net(caps=[(10.0, 4), (10.0, 4), (10.0, 4)])         # 125 > MAX_CAP_STATES
    states, notes = hs.cap_states(hs.switched_shunts(net))
    assert len(states) == 2 + 3 * 4
    assert notes[0] == ("125 capacitor states are more than the 64 the scan steps through in full: scanned all "
                        "in, all out and each shunt stepped alone with the others in (14 states)")
    assert {i: 4 for i in net.shunt.index} in states and {i: 0 for i in net.shunt.index} in states
    net, _ = _net(caps=[(10.0, 70)])                                # one bank: all-out is scanned once
    states, _ = hs.cap_states(hs.switched_shunts(net))
    assert len(states) == 71 and states.count({net.shunt.index[0]: 0}) == 1


def test_the_nearest_order_counts_the_unit_spectra():
    assert hs.nearest_order(8.9) == (7, "6k±1")
    assert hs.nearest_order(9.1, spectrum_orders=[9]) == (9, "unit spectrum")
    assert hs.nearest_order(7.2, spectrum_orders=[7]) == (7, "6k±1 and unit spectrum")
    assert hs.nearest_order(9.1, spectrum_orders=[9], demo=True) == (9, "demo unit spectrum")


def test_a_resonance_nearest_a_demo_order_only_is_assumed():
    net, poc = _net(s_sc=1000.0, rx=0.02, caps=[(10.0, 1)])         # h_r = 10
    res = hs.impedance_scan(net, poc, {"min": (1000.0, 0.02)}, spectrum_orders=[10], spectrum_demo=True,
                            limit_h=0.5).resonance
    assert res.iloc[0]["order_set"] == "demo unit spectrum" and bool(res.iloc[0]["assumed"])
    assert res.iloc[0]["verdict"] == "flag"


@pytest.mark.parametrize("h_r, verdict", [(7.5, "clear"), (7.49, "flag"), (6.5, "clear"), (6.51, "flag")])
def test_the_clearance_boundary(h_r, verdict):
    order, _ = hs.nearest_order(h_r)
    assert hs.judge(abs(h_r - order), 0.5) == verdict


def test_without_a_profile_key_the_limit_is_the_demo_default_and_assumed():
    net, poc = _net(caps=[(10.0, 1)])
    res = hs.impedance_scan(net, poc, {"max": (1000.0, 0.1)}).resonance
    assert set(res["limit_h"]) == {hs.DEFAULT_CLEARANCE_H}
    assert res["assumed"].all() and res["note"].str.contains("demo default").all()
    assert hs.clearance_from_profile({}) == (None, [])
    lim = {"value": 0.3, "clause": "x", "source": "code"}
    assert hs.clearance_from_profile({"harmonic_resonance_clearance_h": lim})[0] == 0.3


def test_the_envelope_holds_every_scan_point():
    net, poc = _net(caps=[(10.0, 2)], line_km=3.0)
    study = hs.impedance_scan(net, poc, _cases(net))
    env = study.envelope.set_index("h")
    assert list(env.index) == list(range(1, hs.H_MAX + 1))
    scan = study.scan
    assert set(scan["cap_state"]) == {"C1=0/2", "C1=1/2", "C1=2/2"} and set(scan["case"]) == {"max", "min"}
    for h in (1, 5, 10, 33, 50):
        near = scan[(scan["h"] >= h - 0.5 - 1e-9) & (scan["h"] <= h + 0.5 + 1e-9)]
        e = env.loc[h]
        assert (near["r_ohm"] >= e["r_min_ohm"]).all() and (near["r_ohm"] <= e["r_max_ohm"]).all()
        assert (near["x_ohm"] >= e["x_min_ohm"]).all() and (near["x_ohm"] <= e["x_max_ohm"]).all()
        assert (near["z_ohm"] <= e["z_max_ohm"]).all()
        assert e["points"] == len(near)


def test_a_long_cable_is_named():
    net, poc = _net(line_km=60.0)
    net.line["c_nf_per_km"] = 250.0
    study = hs.impedance_scan(net, poc, _cases(net))
    assert any("cable cable (60 km)" in n for n in study.notes)
    assert not hs.impedance_scan(net, poc, _cases(net), h_max=2).notes      # judged at h_max * f0
    assert study.envelope["note"].str.contains("lumped pi").all()


def test_a_bad_case_is_refused():
    net, poc = _net()
    with pytest.raises(ContractError, match="S_sc > 0"):
        hs.impedance_scan(net, poc, {"max": (0.0, 0.1)})


def test_cable_capacitance_resonates_with_the_grid():
    # A cable with negligible series impedance: its C (half at each end) acts as one bank of
    # Q_c = U^2 * 2 pi f0 * C * length at the PoC
    net, poc = _net(s_sc=100.0, rx=0.02, line_km=10.0)
    net.line["c_nf_per_km"] = 300.0
    net.line["r_ohm_per_km"], net.line["x_ohm_per_km"] = 1e-5, 1e-4
    q_c = 33.0 ** 2 * 2 * math.pi * 50.0 * 300e-9 * 10.0
    res = hs.impedance_scan(net, poc, {"max": (100.0, 0.02)}).resonance
    assert len(res) == 1
    assert abs(res.iloc[0]["h_r"] - math.sqrt(100.0 / (1.1 * q_c))) <= hs.DH + 1e-9


@pytest.mark.parametrize("vn_kv, case, c", [(33.0, "max", 1.1), (33.0, "min", 1.0), (0.4, "min", 0.95),
                                            (33.0, "normal", 1.0)])
def test_the_grid_carries_the_voltage_factor(vn_kv, case, c):
    assert hs.grid_c(vn_kv, case) == c


@pytest.mark.parametrize("case, c", [("max", 1.1), ("min", 1.0), ("normal", 1.0)])
def test_the_resonance_moves_with_the_voltage_factor(case, c):
    net, poc = _net(s_sc=1000.0, rx=0.02, caps=[(10.0, 1)])         # 33 kV
    res = hs.impedance_scan(net, poc, {case: (1000.0, 0.02)}).resonance
    assert abs(res.iloc[0]["h_r"] - math.sqrt(1000.0 / (c * 10.0))) <= hs.DH + 1e-9


# --- series capacitors (GC-01e) ------------------------------------------------


def _cap_net(xc_ohm, rc_ohm=0.0, s_sc=100.0, rx=0.1):
    """A 20 kV grid feeding the PoC through a series capacitor alone (Xc, Rc in ohm), entered as
    GC-01b marks it: a pandapower impedance on 1 MVA (not the net's 100 MVA) with ``series_cap``."""
    net = pp.create_empty_network(sn_mva=100.0, f_hz=50.0)
    grid = pp.create_bus(net, vn_kv=20.0, name="grid")
    poc = pp.create_bus(net, vn_kv=20.0, name="poc")
    pp.create_ext_grid(net, grid, s_sc_max_mva=s_sc, s_sc_min_mva=s_sc, rx_max=rx, rx_min=rx)
    zbase = 20.0 ** 2 / 1.0
    i = pp.create_impedance(net, grid, poc, rft_pu=rc_ohm / zbase, xft_pu=-xc_ohm / zbase,
                            rtf_pu=rc_ohm / zbase, xtf_pu=-xc_ohm / zbase, sn_mva=1.0, name="SC1")
    net.impedance.loc[i, "series_cap"] = True
    net.impedance.loc[i, "protection"] = "bypassed"
    return net, poc


def test_a_series_capacitor_resonates_with_the_grid_as_by_hand():
    # By hand, from the grid model in the module docstring (z_poc's ext_grid shunt): the equivalent
    # source is c Un^2 / S_sc split by R/X, R sqrt(h) + j h X (R grows with sqrt(h), skin effect).
    # Zg = 20^2 / 100 = 4 ohm (normal case, c = 1); Xg = 4 / sqrt(1 + 0.1^2), Rg = 0.1 Xg.
    # The capacitor in series: Rc - j Xc / h (Rc constant). So Z_poc(h) = Rg sqrt(h) + Rc + j (h Xg - Xc / h).
    # Xc = 25 Xg puts the series resonance h_r = sqrt(Xc / Xg) at 5, where Z_poc = Rg sqrt(5) + Rc.
    # The capacitor is protection "bypassed" and in service: steady state keeps its Xc (bypass is
    # for faults only).
    xg = 4.0 / math.sqrt(1.01)
    rg, xc, rc = 0.1 * xg, 25.0 * xg, 0.05
    net, poc = _cap_net(xc, rc)
    orders = np.array([1.0, 3.0, 5.0, 7.0, 13.0])
    z = hs.z_poc(net, poc, 100.0, 0.1, {}, hs.switched_shunts(net), orders)
    want = rg * np.sqrt(orders) + rc + 1j * (orders * xg - xc / orders)
    assert np.allclose(z, want, rtol=1e-9, atol=1e-9)
    assert z[2].imag == pytest.approx(0.0, abs=1e-9)
    assert z[2].real == pytest.approx(rg * math.sqrt(5.0) + rc, rel=1e-9)
    assert z[0].imag == pytest.approx(xg - xc, rel=1e-9)             # capacitive below h_r
    # the scan carries it too: |Z| is least at h = 5
    study = hs.impedance_scan(net, poc, {"normal": (100.0, 0.1)})
    s = study.scan.set_index("h")
    assert s["z_ohm"].idxmin() == pytest.approx(5.0)
    assert s.at[5.0, "x_ohm"] == pytest.approx(0.0, abs=1e-9)
    # a pure series path has no parallel peak; the dip on order 5 is a series row that flags
    res = study.resonance
    assert len(res) == 1
    row = res.iloc[0]
    assert (row["kind"], row["h_r"], row["nearest_order"], row["verdict"]) == ("series", 5.0, 5, "flag")
    assert row["margin_h"] == pytest.approx(0.0, abs=1e-9)
    assert row["z_peak_ohm"] == pytest.approx(rg * math.sqrt(5.0) + rc, rel=1e-9)
    assert row["note"].endswith("Judged like a peak. Series capacitor in the PCC's network: SC1.")


def test_a_series_resonance_off_the_orders_is_clear():
    # Xc = 81 Xg: h_r = 9, two orders from 7 and 11, outside the default clearance
    xg = 4.0 / math.sqrt(1.01)
    net, poc = _cap_net(81.0 * xg)
    res = hs.impedance_scan(net, poc, {"normal": (100.0, 0.1)}, limit_h=1.0).resonance
    assert list(zip(res["kind"], res["h_r"], res["verdict"])) == [("series", 9.0, "clear")]


def test_a_series_capacitor_and_a_bank_make_a_parallel_peak_above_the_dip():
    # a 1 Mvar bank at the PoC behind the capacitor: Y = 1 / (Zg + Zc) + j h B. With Zg, Zc lossless
    # the parallel resonance is where h X_g - Xc / h = 1 / (h B), i.e. h^2 = (1 / B + Xc) / Xg.
    xg = 4.0 / math.sqrt(1.01)
    xc = 25.0 * xg
    net, poc = _cap_net(xc)
    pp.create_shunt(net, poc, q_mvar=-1.0, p_mw=0.0, step=1, max_step=1, name="C1")
    b = 1.0 / 400.0                                                 # 1 Mvar at 20 kV: B = Q / U^2
    h_par = math.sqrt((1.0 / b + xc) / xg)                          # ~ 11.2
    study = hs.impedance_scan(net, poc, {"normal": (100.0, 0.1)})
    res = study.resonance
    par = res[(res["cap_state"] == "C1=1/1") & (res["kind"] == "parallel")]
    assert len(par) == 1 and abs(par.iloc[0]["h_r"] - h_par) <= hs.DH + 1e-9
    assert "series capacitor" not in par.iloc[0]["note"]
    out = res[res["cap_state"] == "C1=0/1"]                         # bank out: the plain series dip
    assert list(zip(out["kind"], out["h_r"])) == [("series", 5.0)]


def test_a_bus_behind_a_series_capacitor_is_reached():
    # a bank behind the capacitor: without the capacitor edge its bus would be cut off from the PoC
    net, poc = _cap_net(1.0)
    far = pp.create_bus(net, vn_kv=20.0, name="far")
    i = pp.create_impedance(net, poc, far, rft_pu=0.0, xft_pu=-0.0025, rtf_pu=0.0, xtf_pu=-0.0025,
                            sn_mva=1.0, name="SC2")
    net.impedance.loc[i, ["series_cap", "protection"]] = [True, "none"]
    pp.create_shunt(net, far, q_mvar=-1.0, p_mw=0.0, step=1, max_step=1, name="C1")
    shunts = hs.switched_shunts(net)
    z_in = hs.z_poc(net, poc, 100.0, 0.1, {shunts.index[0]: 1}, shunts, np.array([2.0]))
    z_out = hs.z_poc(net, poc, 100.0, 0.1, {shunts.index[0]: 0}, shunts, np.array([2.0]))
    assert abs(z_in[0] - z_out[0]) > 1e-6


def test_a_bypassed_series_capacitor_is_refused_naming_it():
    from gridspine.static import series_caps as SC

    net, poc = _cap_net(10.0)
    SC.bypass_for_faults(net)
    with pytest.raises(ContractError, match=r"harmonic impedance scan: series capacitor\(s\) \['SC1'\] are out of service"):
        hs.impedance_scan(net, poc, {"normal": (100.0, 0.1)})


def test_an_unmarked_impedance_is_left_out_as_before():
    # without the series_cap marker the row is not a capacitor: the scan does not walk it, so a PoC
    # behind it has no path to the grid (today's behaviour)
    net, poc = _cap_net(10.0)
    net.impedance["series_cap"] = False
    with pytest.raises(ContractError, match="the PoC has no path to the grid"):
        hs.impedance_scan(net, poc, {"normal": (100.0, 0.1)})


@pytest.mark.parametrize("ft, tf, match", [
    ((0.0, -0.01), (0.0, -0.02), "is not symmetric"),
    ((0.001, -0.01), (0.002, -0.01), "is not symmetric"),
    ((0.0, 0.01), (0.0, 0.01), "needs x < 0 and r >= 0"),
    ((0.0, 0.0), (0.0, 0.0), "needs x < 0 and r >= 0"),
    ((-0.001, -0.01), (-0.001, -0.01), "needs x < 0 and r >= 0"),
])
def test_a_malformed_series_capacitor_is_refused(ft, tf, match):
    from gridspine.static import series_caps as SC

    net, poc = _cap_net(10.0)
    net.impedance.loc[0, ["rft_pu", "xft_pu", "rtf_pu", "xtf_pu"]] = [*ft, *tf]
    with pytest.raises(ContractError, match=rf"series capacitor SC1 {match}"):
        SC.series_branches(net)


def test_a_series_capacitor_across_voltages_or_without_a_rating_is_refused():
    from gridspine.static import series_caps as SC

    net, poc = _cap_net(10.0)
    net.bus.loc[poc, "vn_kv"] = 10.0
    with pytest.raises(ContractError, match=r"series capacitor SC1 joins buses of different voltages"):
        SC.series_branches(net)
    net, poc = _cap_net(10.0)
    net.impedance.loc[0, "sn_mva"] = 0.0
    with pytest.raises(ContractError, match=r"series capacitor SC1 needs sn_mva > 0"):
        SC.series_branches(net)


def test_a_series_capacitor_off_the_pocs_network_is_left_out():
    # one capacitor each way to an out-of-service bus, and one joining two live buses the PoC does not
    # reach: none of them changes Z_poc
    xg = 4.0 / math.sqrt(1.01)
    net, poc = _cap_net(25.0 * xg)
    orders = np.array([1.0, 5.0, 11.0])
    want = hs.z_poc(net, poc, 100.0, 0.1, {}, hs.switched_shunts(net), orders)
    dead = pp.create_bus(net, vn_kv=20.0, name="dead", in_service=False)
    i1, i2 = (pp.create_bus(net, vn_kv=20.0, name=n) for n in ("i1", "i2"))
    for k, (a, b) in enumerate([(poc, dead), (dead, poc), (i1, i2)]):
        i = pp.create_impedance(net, a, b, rft_pu=0.0, xft_pu=-0.01, rtf_pu=0.0, xtf_pu=-0.01, sn_mva=1.0,
                                name=f"SX{k}")
        net.impedance.loc[i, ["series_cap", "protection"]] = [True, "none"]
    got = hs.z_poc(net, poc, 100.0, 0.1, {}, hs.switched_shunts(net), orders)
    assert np.allclose(got, want, rtol=1e-12, atol=1e-12)


def test_a_capacitor_off_the_pocs_network_is_not_named_for_a_dip():
    # an LV bank behind a transformer makes its own |Z| trough; a series capacitor on an island the
    # PoC does not reach is neither named nor turns on the series rows
    net, poc = _net(s_sc=1000.0, rx=0.1)
    lv = pp.create_bus(net, vn_kv=0.4, name="lv")
    pp.create_transformer_from_parameters(net, poc, lv, sn_mva=2.0, vn_hv_kv=33.0, vn_lv_kv=0.4, vk_percent=6.0,
                                          vkr_percent=1.0, pfe_kw=0.0, i0_percent=0.0, name="T1")
    pp.create_shunt(net, lv, q_mvar=-1.0, p_mw=0.0, step=1, max_step=1, name="C1")
    i1, i2 = (pp.create_bus(net, vn_kv=33.0, name=n) for n in ("i1", "i2"))
    i = pp.create_impedance(net, i1, i2, rft_pu=0.0, xft_pu=-0.01, rtf_pu=0.0, xtf_pu=-0.01, sn_mva=1.0,
                            name="SCX")
    net.impedance.loc[i, ["series_cap", "protection"]] = [True, "none"]
    study = hs.impedance_scan(net, poc, {"max": (1000.0, 0.1)})
    mag = study.scan.loc[study.scan["cap_state"] == "C1=1/1", "z_ohm"].to_numpy()
    assert hs.series_resonances(hs.orders(), mag)                  # the trough is there
    assert set(study.resonance["kind"]) == {"parallel"}
    assert not any("SCX" in n for n in [*study.notes, *study.resonance["note"], *study.envelope["note"]])
    # the same capacitor moved into the PoC's network (in series ahead of the transformer) is named
    net2, poc2 = _net(s_sc=1000.0, rx=0.1)
    mid, lv2 = pp.create_bus(net2, vn_kv=33.0, name="mid"), pp.create_bus(net2, vn_kv=0.4, name="lv")
    pp.create_transformer_from_parameters(net2, mid, lv2, sn_mva=2.0, vn_hv_kv=33.0, vn_lv_kv=0.4,
                                          vk_percent=6.0, vkr_percent=1.0, pfe_kw=0.0, i0_percent=0.0, name="T1")
    pp.create_shunt(net2, lv2, q_mvar=-1.0, p_mw=0.0, step=1, max_step=1, name="C1")
    j = pp.create_impedance(net2, poc2, mid, rft_pu=0.0, xft_pu=-0.01, rtf_pu=0.0, xtf_pu=-0.01, sn_mva=1.0,
                            name="SCY")
    net2.impedance.loc[j, ["series_cap", "protection"]] = [True, "none"]
    res = hs.impedance_scan(net2, poc2, {"max": (1000.0, 0.1)}).resonance
    ser = res[res["kind"] == "series"]
    assert len(ser) and all(n.endswith("Judged like a peak. Series capacitor in the PCC's network: SCY.") for n in ser["note"])


def test_series_cap_note_words_one_and_several_capacitors():
    assert hs.series_cap_note(["C_SER"]) == "Judged like a peak. Series capacitor in the PCC's network: C_SER."
    assert hs.series_cap_note(["C_1", "C_2"]) == "Judged like a peak. Series capacitors in the PCC's network: C_1, C_2."
    assert hs.series_cap_note([]) == ""
