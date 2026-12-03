# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
GC-01f slice 2c: series capacitors in the DC sensitivities and DC connection capacity.

A capacitor's N-1 is its bypass (GC-01f 2a): every expected value here is a
``rundcpp`` of a copy bypassed by hand (``series_caps.bypass``: the impedance
out, a closed bus-bus switch in), compared on the whole flow array at 1e-9.
"""

import copy

import numpy as np
import pandapower as pp
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import lodf as LODF
from gridspine.static import series_caps as SC

TOL = 1e-9
LINE = "NA2XS2Y 1x240 RM/25 12/20 kV"  # x 0.112 ohm/km
Z_BASE = 20.0**2 / 100.0  # ohm, the impedances' 100 MVA base at 20 kV


def _cap(net, a, b, name, x_ohm):
    i = pp.create_impedance(
        net,
        a,
        b,
        rft_pu=0.0,
        xft_pu=-x_ohm / Z_BASE,
        rtf_pu=0.0,
        xtf_pu=-x_ohm / Z_BASE,
        sn_mva=100.0,
        name=name,
    )
    net.impedance.loc[i, SC.MARK] = True
    net.impedance.loc[i, SC.PROTECTION] = "bypassed"
    return i


def _net():
    """
    Three corridors from A to C, and a radial capacitor C-H:
    A-B line, B-C cap SC1; A-D line, D-E cap SC2, E-C line; A-F line, F-G cap
    SC3, G-C cap SC4 (two in series); C-H cap SC5 (radial).
    """
    net = pp.create_empty_network(sn_mva=100.0)
    b = {n: pp.create_bus(net, 20.0, name=n) for n in "ABCDEFGH"}
    pp.create_ext_grid(net, b["A"])
    for f, t, km in [
        ("A", "B", 3.0),
        ("A", "D", 2.0),
        ("E", "C", 2.5),
        ("A", "F", 4.0),
    ]:
        pp.create_line(net, b[f], b[t], km, LINE, name=f"L{f}{t}")
    _cap(net, b["B"], b["C"], "SC1", 0.15)
    _cap(net, b["D"], b["E"], "SC2", 0.20)
    _cap(net, b["F"], b["G"], "SC3", 0.10)
    _cap(net, b["G"], b["C"], "SC4", 0.12)
    _cap(net, b["C"], b["H"], "SC5", 0.05)
    pp.create_load(net, b["C"], p_mw=10.0)
    pp.create_load(net, b["H"], p_mw=2.0)
    pp.create_sgen(net, b["E"], p_mw=3.0)
    return net


def _keys(net):
    from gridspine.static.loadflow import branch_keys

    return [
        f"{r.from_bus}-{r.to_bus}-{r.ckt}"
        for r in branch_keys(net).itertuples(index=False)
    ]


def _ref(net, outages=(), bypasses=()):
    """A rundcpp of a hand-built copy: each row's from-side MW, a bypassed capacitor's row its corridor's flow."""
    w = copy.deepcopy(net)
    for k in outages:
        kind, i = k
        w[kind].at[i, "in_service"] = False
    for i in bypasses:
        SC.bypass(w, i)
    pp.rundcpp(w)
    out = np.concatenate(
        [
            w.res_line["p_from_mw"].fillna(0.0).to_numpy(),
            w.res_trafo["p_hv_mw"].fillna(0.0).to_numpy(),
            w.res_impedance["p_from_mw"].fillna(0.0).to_numpy(),
        ]
    )
    nl = len(w.line) + len(w.trafo)
    sw = _switch_flows(w)
    for i in bypasses:  # the corridor's flow, through its bypass switch
        out[nl + list(net.impedance.index).index(i)] = sw[
            f"{net.impedance.at[i, 'name']}~bypass"
        ]
    return out


def _switch_flows(w):
    """
    Each closed bus-bus switch's from->to MW, by KCL at every bus it touches.

    The switches form a tree, so the least-squares solve is exact.
    """
    sw = w.switch[(w.switch["et"] == "b") & w.switch["closed"]]
    buses = sorted(set(sw["bus"]) | set(sw["element"]))
    row = {b: n for n, b in enumerate(buses)}
    A = np.zeros((len(buses), len(sw)))
    for j, (f, t) in enumerate(zip(sw["bus"], sw["element"])):
        A[row[f], j], A[row[t], j] = -1.0, 1.0
    rhs = np.zeros(len(buses))
    for b in buses:  # what the bus consumes minus what its branches bring in
        brought = 0.0
        for tbl, ends in (
            ("line", (("from_bus", "p_from_mw"), ("to_bus", "p_to_mw"))),
            ("impedance", (("from_bus", "p_from_mw"), ("to_bus", "p_to_mw"))),
            ("trafo", (("hv_bus", "p_hv_mw"), ("lv_bus", "p_lv_mw"))),
        ):
            t, r = w[tbl], w[f"res_{tbl}"]
            for bus_col, p_col in ends:
                brought -= r.loc[t.index[t[bus_col] == b], p_col].fillna(0.0).sum()
        rhs[row[b]] = w.res_bus.at[b, "p_mw"] - brought
    x, *_ = np.linalg.lstsq(A, rhs, rcond=None)
    assert np.abs(A @ x - rhs).max(initial=0.0) < 1e-10  # KCL of rundcpp's own results
    return dict(zip(sw["name"], x))


def test_the_branch_keys_are_lines_then_transformers_then_capacitors_in_impedance_order():
    net = _net()
    t = pp.create_bus(net, 0.4, name="T")
    pp.create_transformer(
        net, net.bus.index[net.bus["name"] == "A"][0], t, "0.4 MVA 20/0.4 kV"
    )
    assert _keys(net) == [
        "A-B-1",
        "A-D-1",
        "E-C-1",
        "A-F-1",
        "A-T-1",
        "B-C-1",
        "D-E-1",
        "F-G-1",
        "G-C-1",
        "C-H-1",
    ]
    s = LODF.dc_base(net)
    assert list(s.bypass) == [False] * 5 + [True] * 5 and s.flows_mw == pytest.approx(
        _ref(net), abs=TOL
    )


def test_the_base_flows_equal_rundcpp_and_the_capacitors_are_unrated():
    net = _net()
    s = LODF.dc_base(net)
    assert s.flows_mw == pytest.approx(_ref(net), abs=TOL)
    assert list(s.bypass) == [False] * 4 + [True] * 5
    assert np.isnan(s.rating_mva[4:]).all() and np.isfinite(s.rating_mva[:4]).all()
    assert not s.islanding[4:].any()


@pytest.mark.parametrize("cap", [0, 1, 2, 3, 4])
def test_a_capacitors_n1_is_its_bypass(cap):
    net = _net()
    s = LODF.dc_base(net)
    k = 4 + cap
    assert LODF.n1_dc_flows(s, k) == pytest.approx(
        _ref(net, bypasses=[net.impedance.index[cap]]), abs=TOL
    )


@pytest.mark.parametrize("line", [0, 1, 2, 3])
def test_a_line_outage_beside_the_capacitors_equals_rundcpp(line):
    net = _net()
    s = LODF.dc_base(net)
    assert LODF.n1_dc_flows(s, line) == pytest.approx(
        _ref(net, outages=[("line", line)]), abs=TOL
    )


@pytest.mark.parametrize(
    "a, b",
    [
        (0, 4),  # line + the capacitor in its corridor
        (1, 4),  # line + a capacitor in another corridor
        (4, 5),  # capacitors in two corridors
        (6, 7),  # two capacitors in series in one corridor
        (4, 8),  # a corridor capacitor + the radial one
    ],
)
def test_a_pair_with_a_capacitor_in_it_equals_rundcpp(a, b):
    net = _net()
    s = LODF.dc_base(net)
    nl = len(net.line)
    outs = [("line", k) for k in (a, b) if k < nl]
    byp = [net.impedance.index[k - nl] for k in (a, b) if k >= nl]
    flows, islanded = LODF.n2_dc_flows(s, a, b)
    assert islanded is False
    assert flows == pytest.approx(_ref(net, outages=outs, bypasses=byp), abs=TOL)


def _loop(scale):
    """
    A-B line (3 km) with SC9 across the same buses, rated ``scale`` x the line's reactance; B-C line to a load.

    scale 1 is exact DC series resonance.
    """
    net = pp.create_empty_network(sn_mva=100.0)
    a, b, c = (pp.create_bus(net, 20.0, name=n) for n in "ABC")
    pp.create_ext_grid(net, a)
    pp.create_line(net, a, b, 3.0, LINE, name="L1")
    pp.create_line(net, b, c, 1.0, LINE, name="L2")
    _cap(net, a, b, "SC9", 0.112 * 3.0 * scale)
    pp.create_load(net, c, p_mw=5.0)
    return net


def test_the_resonance_limit_is_a_margin_of_1e_5():
    assert LODF.RESONANCE_MARGIN == 1e-5


def test_a_capacitor_that_cancels_its_loop_is_refused_by_name():
    net = _loop(1.0 + 1e-7)  # |x_k + Z_par| = 1e-7 x |Z_par|
    with pytest.raises(
        ContractError,
        match=r"series resonance - series capacitor\(s\) \['SC9'\] cancel their loop",
    ):
        LODF.dc_base(net)


def test_a_capacitor_just_outside_the_resonance_margin_is_taken_and_equals_rundcpp():
    with pytest.raises(ContractError, match=r"\['SC9'\] cancel"):
        LODF.dc_base(_loop(1.0 + 0.9e-5))  # margin 9e-6: inside 1e-5
    net = _loop(1.0 + 1.1e-5)  # margin 1.1e-5: outside
    s = LODF.dc_base(net)
    assert s.flows_mw == pytest.approx(_ref(net), abs=TOL)
    assert LODF.n1_dc_flows(s, 2) == pytest.approx(
        _ref(net, bypasses=[net.impedance.index[0]]), abs=TOL
    )


def test_a_capacitor_well_outside_the_resonance_limit_still_equals_rundcpp():
    net = _loop(1.0 + 1e-3)
    s = LODF.dc_base(net)
    assert s.flows_mw == pytest.approx(_ref(net), abs=TOL)
    assert LODF.n1_dc_flows(s, 2) == pytest.approx(
        _ref(net, bypasses=[net.impedance.index[0]]), abs=TOL
    )


def test_a_short_cable_far_from_the_capacitors_is_not_resonance():
    """GK N1: a 2 cm cable and a 0.25 MVA transformer make the whole Bbus ill-conditioned, not any loop."""
    net = _net()
    a = net.bus.index[0]
    m = pp.create_bus(net, 20.0, name="M")
    lv = pp.create_bus(net, 0.4, name="LV")
    pp.create_line(net, a, m, 2e-5, LINE, name="CABLE")
    pp.create_transformer(net, m, lv, "0.25 MVA 20/0.4 kV")
    pp.create_load(net, lv, p_mw=0.1)
    s = LODF.dc_base(net)
    assert s.flows_mw == pytest.approx(_ref(net), abs=TOL)
    for k in np.flatnonzero(s.bypass):
        cap = net.impedance.index[k - len(net.line) - len(net.trafo)]
        assert LODF.n1_dc_flows(s, k) == pytest.approx(
            _ref(net, bypasses=[cap]), abs=TOL
        )


def _all_n1_equal_rundcpp(net, short=None):
    s = LODF.dc_base(net)
    assert s.flows_mw == pytest.approx(_ref(net), abs=TOL)
    nl, nt = len(net.line), len(net.trafo)
    for k in range(len(s.flows_mw)):
        if s.islanding[k]:
            continue
        if k < nl:
            want = _ref(net, outages=[("line", net.line.index[k])])
        elif k < nl + nt:
            want = _ref(net, outages=[("trafo", net.trafo.index[k - nl])])
        else:
            want = _ref(net, bypasses=[net.impedance.index[k - nl - nt]])
        # the short line's own outage: a 3e6 reactance ratio leaves rundcpp itself ~1e-9 off
        tol = dict(rel=TOL, abs=TOL) if k == short else dict(abs=TOL)
        assert LODF.n1_dc_flows(s, k) == pytest.approx(want, **tol), k
    return s


@pytest.mark.parametrize("shape", ["150 km beside a 1 m coupler", "1 mm beside A-B"])
def test_a_short_line_beside_a_long_path_is_not_resonance(shape):
    """GK N2a: 1 - D[l,l] is tiny for the short line, yet no capacitor's loop resonates."""
    net = _net()
    if shape.startswith("150"):
        c = net.bus.index[net.bus["name"] == "C"][0]
        y = pp.create_bus(net, 20.0, name="Y")
        pp.create_line(net, c, y, 150.0, LINE, name="LONG")
        short = pp.create_line(net, c, y, 1e-3, LINE, name="COUPLER")
        pp.create_load(net, y, p_mw=1.0)
    else:
        a, b = (net.bus.index[net.bus["name"] == n][0] for n in "AB")
        short = pp.create_line(net, a, b, 1e-6, LINE, name="SHORT")
    _all_n1_equal_rundcpp(net, short=list(net.line.index).index(short))


def _xx_cap(scale):
    """A-B: lines L1, L2 (3 km each) and SC9 rated ``scale`` x one line; B-C a load. Out L1: x || -scale x."""
    net = pp.create_empty_network(sn_mva=100.0)
    a, b, c = (pp.create_bus(net, 20.0, name=n) for n in "ABC")
    pp.create_ext_grid(net, a)
    pp.create_line(net, a, b, 3.0, LINE, name="L1")
    pp.create_line(net, a, b, 3.0, LINE, name="L2")
    pp.create_line(net, b, c, 1.0, LINE, name="L3")
    _cap(net, a, b, "SC9", 0.112 * 3.0 * scale)
    pp.create_load(net, c, p_mw=5.0)
    return net


def test_the_post_outage_margin_is_pinned_from_both_sides():
    with pytest.raises(ContractError, match=r"'A-B-1 leaves SC9'"):
        LODF.dc_base(_xx_cap(1.0 + 0.9e-5))  # out L1: margin 9e-6
    net = _xx_cap(1.0 + 1.1e-5)  # margin 1.1e-5: taken
    s = LODF.dc_base(net)
    got, want = LODF.n1_dc_flows(s, 0), _ref(net, outages=[("line", 0)])
    assert got == pytest.approx(
        want, rel=1e-6
    )  # the loop's flows are 1e5 x the load here


def test_an_outage_whose_parallel_line_is_switched_open_islands():
    """GK N2b: C-X-2 is open at X (a line switch), so out C-X-1 islands X; never resonance."""
    net = _loop(0.5)
    x = pp.create_bus(net, 20.0, name="X")
    pp.create_line(net, 2, x, 1.0, LINE, name="CX1")
    cx2 = pp.create_line(net, 2, x, 1.0, LINE, name="CX2")
    pp.create_switch(net, x, cx2, et="l", closed=False)
    pp.create_load(net, x, p_mw=1.0)
    s = LODF.dc_base(net)
    assert bool(s.islanding[2])  # out CX1


def test_an_exact_resonance_is_refused_by_name():
    with pytest.raises(
        ContractError, match=r"exactly singular; one of the series capacitors \['SC9'\]"
    ):
        LODF.dc_base(_loop(1.0))


def test_a_singular_matrix_without_capacitors_is_not_called_resonance(monkeypatch):
    net = _loop(0.5)
    net.impedance = net.impedance.iloc[0:0]

    def singular(_m):
        raise np.linalg.LinAlgError("Singular matrix")

    monkeypatch.setattr(LODF.np.linalg, "inv", singular)
    with pytest.raises(np.linalg.LinAlgError):
        LODF.dc_base(net)


def test_a_line_switch_does_not_join_the_buses_of_a_radial_outage():
    """A closed line switch (et 'l') names a line, not a bus: L2's outage still islands C and D."""
    net = _loop(0.5)
    d = pp.create_bus(net, 20.0, name="D")
    pp.create_line(net, 2, d, 1.0, LINE, name="L3")
    pp.create_switch(net, 2, 1, et="l", closed=True)  # at C, on L2 (line 1)
    s = LODF.dc_base(net)
    assert list(s.islanding[:3]) == [False, True, True]


def test_a_loop_that_resonates_only_after_an_outage_is_refused_not_islanded():
    """GK N2: A-B with lines x, x and a capacitor -x; out one line and x || -x has no reactance."""
    net = pp.create_empty_network(sn_mva=100.0)
    a, b, c = (pp.create_bus(net, 20.0, name=n) for n in "ABC")
    pp.create_ext_grid(net, a)
    pp.create_line(net, a, b, 3.0, LINE, name="L1")
    pp.create_line(net, a, b, 3.0, LINE, name="L2")
    pp.create_line(net, b, c, 1.0, LINE, name="L3")
    _cap(net, a, b, "SC9", 0.112 * 3.0)
    pp.create_load(net, c, p_mw=5.0)
    with pytest.raises(
        ContractError,
        match=r"series resonance after an outage - \['A-B-1 leaves SC9', 'A-B-2 leaves SC9'\]: .* this is not islanding",
    ):
        LODF.dc_base(net)


def test_a_capacitor_whose_terminals_a_closed_switch_joins_is_refused_by_name():
    net = _net()
    i = net.impedance.index[0]
    pp.create_switch(
        net,
        net.impedance.at[i, "from_bus"],
        net.impedance.at[i, "to_bus"],
        et="b",
        closed=True,
    )
    with pytest.raises(
        ContractError,
        match=r"series capacitor\(s\) \['SC1'\] have their terminals joined by a closed switch",
    ):
        LODF.dc_base(net)


def test_an_impedance_that_is_not_a_capacitor_is_refused_by_name():
    net = _net()
    pp.create_impedance(
        net,
        1,
        2,
        rft_pu=0.0,
        xft_pu=0.01,
        rtf_pu=0.0,
        xtf_pu=0.01,
        sn_mva=100.0,
        name="DROOP",
    )
    with pytest.raises(
        ContractError, match=r"impedance\(s\) \['DROOP'\] are not series capacitors"
    ):
        LODF.dc_base(net)


def test_an_out_of_service_capacitor_is_refused_by_name():
    net = _net()
    net.impedance.at[net.impedance.index[1], "in_service"] = False
    with pytest.raises(
        ContractError, match=r"series capacitor\(s\) \['SC2'\] out of service"
    ):
        LODF.dc_base(net)


def test_the_sensitivities_artifact_refuses_a_net_with_capacitors_by_name():
    s = LODF.dc_base(_net())
    with pytest.raises(
        ContractError,
        match=r"DC sensitivities artifact: series capacitor\(s\) \['B-C-1', 'D-E-1'",
    ):
        LODF.to_sensitivities(s)


def _cap_binds_net():
    """
    Corridor 1: three parallel 10 km lines A-B and SC1 B-C (x/6 < Xc < x/3, so SC1's bypass leaves more reactance in
    the corridor than losing one line does). Corridor 2: one 5 km line A-C, the only rated one. A load at C.
    """
    net = pp.create_empty_network(sn_mva=100.0)
    a, b, c = (pp.create_bus(net, 20.0, name=n) for n in "ABC")
    pp.create_ext_grid(net, a)
    for n in range(3):
        pp.create_line(net, a, b, 10.0, LINE, name=f"LAB{n}")
    pp.create_line(net, a, c, 5.0, LINE, name="LAC")
    net.line["max_i_ka"] = [100.0, 100.0, 100.0, 0.6]
    _cap(net, b, c, "SC1", 0.28)
    pp.create_load(net, c, p_mw=5.0)
    return net


def _brute_force_mw(net, bus, tol_mw):
    """Bisection on rundcpp: the most MW withdrawn at ``bus`` with every rated line within rating, intact and N-1."""
    nl = len(net.line)
    rating = np.sqrt(3.0) * 20.0 * net.line["max_i_ka"].to_numpy()

    def ok(p):
        for case in [
            None,
            *[("line", i) for i in range(nl)],
            *[("cap", i) for i in net.impedance.index],
        ]:
            w = copy.deepcopy(net)
            pp.create_load(w, w.bus.index[w.bus["name"] == bus][0], p_mw=p)
            if case and case[0] == "line":
                w.line.at[case[1], "in_service"] = False
            elif case:
                SC.bypass(w, case[1])
            pp.rundcpp(w)
            flows = w.res_line["p_from_mw"].fillna(0.0).abs().to_numpy()
            if (flows > rating + 1e-12).any():
                return False
        return True

    lo, hi = 0.0, 200.0
    assert ok(lo) and not ok(hi)
    while hi - lo > tol_mw:
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return lo


def test_dc_capacity_with_a_binding_capacitor_bypass_equals_a_rundcpp_bisection():
    from gridspine.static import capacity as CAP

    net = _cap_binds_net()
    out = CAP.capacity_dc(net, ["C"], "load")
    assert out.at["C", "dc_binding_element"] == "A-C-1"
    assert out.at["C", "dc_binding_contingency"] == "B-C-1"  # SC1's bypass decides it
    assert out.at["C", "dc_estimate_mw"] == pytest.approx(
        _brute_force_mw(net, "C", 1e-7), abs=1e-6
    )


def test_dc_capacity_names_the_unmonitored_capacitors():
    from gridspine.static import capacity as CAP

    net = _net()
    net.line["max_i_ka"] = 0.4
    flag = "series capacitor(s) B-C-1, D-E-1, F-G-1, G-C-1, C-H-1 unrated: loading not monitored"
    assert CAP.capacity_dc(net, ["C"], "load").at["C", "dc_not_evaluated"] == flag
    rows = CAP.dc_rows(net, 0)
    assert (rows["not_evaluated"] == flag).all() and len(rows) == 2 * len(net.bus)


def test_a_net_without_capacitors_has_no_not_evaluated_flag():
    from gridspine.static import capacity as CAP

    net = _cap_binds_net()
    net.impedance.drop(net.impedance.index, inplace=True)
    assert CAP.dc_rows(net, 0)["not_evaluated"].isna().all()


def test_the_2a_planning_campus_with_a_capacitor_equals_rundcpp_for_every_n1():
    from tests.gridspine.test_campus_series_capacitors import _planning_net

    net, _, _ = _planning_net()
    s = LODF.dc_base(net)
    assert s.flows_mw == pytest.approx(_ref(net), abs=TOL)
    nl = len(net.line) + len(net.trafo)
    for k in np.flatnonzero(~s.islanding):
        if k < len(net.line):
            want = _ref(net, outages=[("line", k)])
        elif k < nl:
            want = _ref(net, outages=[("trafo", net.trafo.index[k - len(net.line)])])
        else:
            want = _ref(net, bypasses=[net.impedance.index[k - nl]])
        assert LODF.n1_dc_flows(s, k) == pytest.approx(want, abs=TOL), (
            s.branch_keys.iloc[k].tolist()
        )
    assert s.bypass.sum() == 1


def test_a_capacitor_across_a_zero_reactance_parallel_path_is_refused_by_name():
    # SC8 B-C sits across B-M (line) + M-C (SC7, cancelling that line exactly): no DC reactance in parallel
    net = pp.create_empty_network(sn_mva=100.0)
    a, b, c, m = (pp.create_bus(net, 20.0, name=n) for n in "ABCM")
    pp.create_ext_grid(net, a)
    pp.create_line(net, a, b, 1.0, LINE, name="LAB")
    pp.create_line(net, b, m, 2.0, LINE, name="LBM")
    _cap(net, m, c, "SC7", 0.112 * 2.0)
    _cap(net, b, c, "SC8", 0.05)
    pp.create_load(net, c, p_mw=1.0)
    with pytest.raises(
        ContractError,
        match=r"series capacitor\(s\) \['B-C-1'\] sit across a parallel path",
    ):
        LODF.dc_base(net)


def test_a_three_winding_transformer_shifting_the_capacitor_rows_is_refused_by_name():
    net = _net()
    lv = pp.create_bus(net, 10.0, name="LV3")
    hv = pp.create_bus(net, 110.0, name="HV3")
    pp.create_transformer3w(
        net,
        hv,
        net.bus.index[net.bus["name"] == "A"][0],
        lv,
        "63/25/38 MVA 110/20/10 kV",
    )
    with pytest.raises(
        ContractError, match=r"the ppc impedance rows are \(7, 12\), not \(4, 9\)"
    ):
        LODF.dc_base(net)


def test_two_parallel_capacitors_bypassed_together_are_refused_by_name():
    net = _loop(0.5)
    _cap(net, 0, 1, "SC10", 0.112 * 3.0 * 0.3)
    s = LODF.dc_base(net)
    with pytest.raises(
        ContractError, match=r"pair A-B-2 \+ A-B-3: the 2x2 transfer system is singular"
    ):
        LODF.n2_dc_flows(s, 2, 3)


def test_the_n2_screen_refuses_a_net_with_capacitors_by_name():
    from gridspine.static import contingency as CON

    with pytest.raises(
        ContractError, match=r"N-2 screen \(DC prune\): series capacitor\(s\) \['SC1'"
    ):
        CON._n2_prepare(_net(), None, None, None, 0, None)


def test_the_capacity_table_header_is_pinned():
    from gridspine.schema.capacity import CAPACITY_COLUMNS

    assert CAPACITY_COLUMNS == (
        "bus",
        "hour",
        "kind",
        "capacity_mw",
        "dc_estimate_mw",
        "binding_kind",
        "binding_element",
        "binding_contingency",
        "binding_preexisting",
        "method",
        "not_evaluated",
    )


def test_a_net_without_capacitors_is_never_refused_for_its_condition_number():
    # a 1 mm line beside a 50 km one: reduced Bbus condition number 5e7
    net = pp.create_empty_network(sn_mva=100.0)
    a, b, c = (pp.create_bus(net, 20.0, name=n) for n in "ABC")
    pp.create_ext_grid(net, a)
    pp.create_line(net, a, b, 1e-6, LINE, name="SHORT")
    pp.create_line(net, b, c, 50.0, LINE, name="LONG")
    pp.create_load(net, c, p_mw=1.0)
    assert LODF.dc_base(net).flows_mw == pytest.approx([1.0, 1.0], abs=TOL)


def test_a_transformer_is_rated_sn_times_df_times_parallel_beside_unrated_capacitors():
    net = _net()
    t = pp.create_bus(net, 0.4, name="T")
    i = pp.create_transformer(
        net, net.bus.index[net.bus["name"] == "A"][0], t, "0.4 MVA 20/0.4 kV"
    )
    net.trafo.at[i, "df"], net.trafo.at[i, "parallel"] = 0.8, 2
    r = LODF.dc_base(net).rating_mva
    assert r[4] == pytest.approx(0.4 * 0.8 * 2, abs=1e-12)
    assert np.isnan(r[5:]).all()


def test_a_pair_with_the_capacitor_named_first_equals_rundcpp():
    net = _net()
    s = LODF.dc_base(net)
    flows, islanded = LODF.n2_dc_flows(s, 4, 1)  # SC1's bypass + line A-D
    assert islanded is False
    assert flows == pytest.approx(
        _ref(net, outages=[("line", 1)], bypasses=[net.impedance.index[0]]), abs=TOL
    )


def test_the_capacity_table_refuses_a_missing_column_and_fills_a_missing_not_evaluated():
    from gridspine.schema.capacity import CAPACITY_COLUMNS, validate_capacity
    from gridspine.static import capacity as CAP

    rows = CAP.dc_rows(_cap_binds_net(), 0)
    old = rows.drop(
        columns=["not_evaluated"]
    )  # a table written before the column existed
    assert validate_capacity(old)["not_evaluated"].isna().all()
    assert list(validate_capacity(old).columns) == list(CAPACITY_COLUMNS)
    with pytest.raises(
        ContractError, match=r"capacity table missing columns: \['binding_kind'\]"
    ):
        validate_capacity(rows.drop(columns=["binding_kind"]))


def test_a_non_finite_transfer_is_refused_as_resonance_by_name():
    """GC-01f slice 6 (GK R-1): an exactly singular loop reaches the shared predicate as NaN."""
    LODF.refuse_resonance("x", ["SC8"], [0.5])  # taken
    with pytest.raises(
        ContractError,
        match=r"x: series resonance - series capacitor\(s\) \['SC9'\] cancel",
    ):
        LODF.refuse_resonance("x", ["SC8", "SC9"], [0.5, np.nan])
