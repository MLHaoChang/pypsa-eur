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
LINE = "NA2XS2Y 1x240 RM/25 12/20 kV"  # 0.122 ohm/km
Z_BASE = 20.0**2 / 100.0  # ohm, the impedances' 100 MVA base at 20 kV


def _cap(net, a, b, name, x_ohm):
    i = pp.create_impedance(
        net, a, b, rft_pu=0.0, xft_pu=-x_ohm / Z_BASE, rtf_pu=0.0, xtf_pu=-x_ohm / Z_BASE, sn_mva=100.0, name=name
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
    for f, t, km in [("A", "B", 3.0), ("A", "D", 2.0), ("E", "C", 2.5), ("A", "F", 4.0)]:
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

    return [f"{r.from_bus}-{r.to_bus}-{r.ckt}" for r in branch_keys(net).itertuples(index=False)]


def _ref(net, outages=(), bypasses=()):
    """rundcpp of a hand-built copy: each row's from-side MW, a bypassed capacitor's row its corridor's flow."""
    w = copy.deepcopy(net)
    for k in outages:
        kind, i = k
        w[kind].at[i, "in_service"] = False
    for i in bypasses:
        SC.bypass(w, i)
    pp.rundcpp(w)
    out = np.concatenate([
        w.res_line["p_from_mw"].fillna(0.0).to_numpy(),
        w.res_trafo["p_hv_mw"].fillna(0.0).to_numpy(),
        w.res_impedance["p_from_mw"].fillna(0.0).to_numpy(),
    ])
    nl = len(w.line) + len(w.trafo)
    sw = _switch_flows(w)
    for i in bypasses:  # the corridor's flow, through its bypass switch
        out[nl + list(net.impedance.index).index(i)] = sw[f"{net.impedance.at[i, 'name']}~bypass"]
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
        for tbl in ("line", "impedance"):
            t, r = w[tbl], w[f"res_{tbl}"]
            brought -= r.loc[t.index[t["from_bus"] == b], "p_from_mw"].fillna(0.0).sum()
            brought -= r.loc[t.index[t["to_bus"] == b], "p_to_mw"].fillna(0.0).sum()
        rhs[row[b]] = w.res_bus.at[b, "p_mw"] - brought
    x, *_ = np.linalg.lstsq(A, rhs, rcond=None)
    assert np.abs(A @ x - rhs).max(initial=0.0) < 1e-12
    return dict(zip(sw["name"], x))


def test_the_branch_keys_are_lines_then_capacitors_in_impedance_order():
    assert _keys(_net()) == ["A-B-1", "A-D-1", "E-C-1", "A-F-1", "B-C-1", "D-E-1", "F-G-1", "G-C-1", "C-H-1"]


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
    assert LODF.n1_dc_flows(s, k) == pytest.approx(_ref(net, bypasses=[net.impedance.index[cap]]), abs=TOL)


@pytest.mark.parametrize("line", [0, 1, 2, 3])
def test_a_line_outage_beside_the_capacitors_equals_rundcpp(line):
    net = _net()
    s = LODF.dc_base(net)
    assert LODF.n1_dc_flows(s, line) == pytest.approx(_ref(net, outages=[("line", line)]), abs=TOL)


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
