# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
GC-01f slice 6: a series capacitor in the PyPSA nodal export.

A capacitor is a PyPSA ``Line`` between its buses, as ``ingest/dgs_import``
reads an ``ElmScap`` back: ``series_cap`` True, x = -Xc and r in ohm at the bus
kV (``raw_writer.cap_pu`` rebased once), and an assumed rating that never
binds. A capacitor whose buses a closed bus-bus switch joins is its bypass:
the two buses are one PyPSA bus. One out of service with its bypass open is
left out. Every choice is named in ``n.meta["gridspine_notes"]``.

The test net: A, B, C, D at 20 kV (Z base 4 ohm on 100 MVA), lines A-B, B-C,
A-D, SC1 from D to C at 0.005 - j0.025 pu on its own 50 MVA, so R 0.04 ohm,
Xc 0.2 ohm. Every DC result is compared with pandapower's ``rundcpp`` of the
same net at 1e-9 (angles in rad, flows in MW, on whole arrays).
"""

import copy
import logging
import warnings

import numpy as np
import pandapower as pp
import pypsa
import pytest

from gridspine.producers.pypsa_nodal import NOTES, run_uc, to_pypsa
from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC

TOL = 1e-9
LT = dict(r_ohm_per_km=0.1, x_ohm_per_km=0.4, c_nf_per_km=0.0, max_i_ka=1.0)


@pytest.fixture(autouse=True)
def _quiet():
    logging.disable(logging.WARNING)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        yield
    logging.disable(logging.NOTSET)


def _net():
    n = pp.create_empty_network(sn_mva=100.0, name="caps")
    b = [pp.create_bus(n, 20.0, name=x) for x in ("A", "B", "C", "D")]
    pp.create_ext_grid(n, b[0], name="GRID")
    pp.create_line_from_parameters(n, b[0], b[1], 1.0, **LT)
    pp.create_line_from_parameters(n, b[1], b[2], 2.0, **LT)
    pp.create_line_from_parameters(n, b[0], b[3], 1.0, **LT)
    _cap(n, "SC1")
    pp.create_load(n, b[2], p_mw=40.0)
    pp.create_load(n, b[1], p_mw=15.0)
    return n


def _cap(n, name, a=3, b=2, x=-0.025, r=0.005, sn=50.0, protection="bypassed"):
    k = pp.create_impedance(n, a, b, rft_pu=r, xft_pu=x, sn_mva=sn, name=name)
    n.impedance.at[k, SC.MARK] = True
    n.impedance.at[k, SC.PROTECTION] = protection
    return k


def _one(net, **kw):
    return to_pypsa(net, snapshots=1, load_shape=[1.0], **kw)


def _notes(n):
    return n.meta.get(NOTES, [])


def _assert_dc_equals_rundcpp(net, n, merged=()):
    """
    ``n``'s angles and flows equal ``rundcpp`` of ``net``. ``merged`` maps a
    bus the export left out to the bus it is part of.
    """
    w = copy.deepcopy(net)
    pp.rundcpp(w)
    to = dict(merged)
    ang = n.buses_t.v_ang.iloc[0]
    got = [ang[to.get(b, b)] for b in w.bus["name"]]
    assert got == pytest.approx(np.deg2rad(w.res_bus["va_degree"]).tolist(), abs=TOL)
    p0 = n.lines_t.p0.iloc[0]
    lines = [p0[f"L_{i:02d}"] for i in w.line.index]
    assert lines == pytest.approx(w.res_line["p_from_mw"].tolist(), abs=TOL)
    caps = SC.series_caps(w, live_only=False)
    written = [c for c in caps["name"] if c in n.lines.index]
    want = w.res_impedance.loc[caps.index[caps["name"].isin(written)], "p_from_mw"]
    assert [p0[c] for c in written] == pytest.approx(want.tolist(), abs=TOL)
    return written


# --- the line: hand numbers -----------------------------------------------------


def test_a_capacitor_is_a_series_cap_line_in_ohm_at_its_bus_kv():
    """
    33 kV buses on a 10 MVA net, the capacitor's own base 37 MVA: x = -0.0123457
    pu, r = 0.00234567 pu on 37 MVA. Z base on 37 MVA at 33 kV = 1089 / 37 ohm:
    Xc = 0.0123457 x 1089 / 37 = 0.363363981081 ohm, R = 0.00234567 x 1089 / 37
    = 0.0690387737838 ohm.
    """
    n = pp.create_empty_network(sn_mva=10.0)
    hv = pp.create_bus(n, 132.0, name="HV")
    m, q = (pp.create_bus(n, 33.0, name=x) for x in ("M", "N"))
    pp.create_ext_grid(n, hv, name="GRID")
    pp.create_transformer_from_parameters(
        n,
        hv,
        m,
        sn_mva=60.0,
        vn_hv_kv=132.0,
        vn_lv_kv=33.0,
        vkr_percent=0.0,
        vk_percent=10.0,
        pfe_kw=0.0,
        i0_percent=0.0,
    )
    pp.create_line_from_parameters(n, m, q, 5.0, **LT)
    _cap(n, "SCX", a=m, b=q, x=-0.0123457, r=0.00234567, sn=37.0)
    pp.create_load(n, q, p_mw=12.0)
    p = _one(n)
    cap = p.lines.loc["SCX"]
    assert (cap.bus0, cap.bus1) == ("M", "N")
    assert cap.x == pytest.approx(-0.363363981081, rel=1e-12)
    assert cap.r == pytest.approx(0.0690387737838, rel=1e-12)
    assert bool(cap.series_cap) is True
    assert cap.s_nom == np.inf
    assert p.lines["series_cap"].tolist() == [False, True]
    p.lpf()
    _assert_dc_equals_rundcpp(n, p)


def test_the_rating_is_never_binding_and_recorded_as_assumed():
    n = _one(_net())
    assert n.lines.at["SC1", "s_nom"] == np.inf
    assert (
        "series capacitor SC1: rating assumed: s_nom inf, never binding "
        "(the net gives a capacitor no rating)"
    ) in _notes(n)


def test_a_capacitor_the_raw_refuses_is_refused_by_name():
    net = _net()
    net.impedance.at[0, "bf_pu"] = 0.01
    with pytest.raises(
        ContractError, match=r"PyPSA nodal export: series capacitor SC1 has shunt"
    ):
        to_pypsa(net)


# --- cap-free output is unchanged (P2) -----------------------------------------


def test_a_cap_free_net_gets_no_series_cap_column_and_no_notes():
    from gridspine.ingest.pandapower_source import load_case39

    n = to_pypsa(load_case39())
    assert "series_cap" not in n.lines.columns
    assert n.meta == {}


def test_the_notes_survive_a_netcdf_round_trip(tmp_path):
    net = _net()
    SC.bypass(net, 0)
    n = _one(net)
    n.export_to_netcdf(tmp_path / "n.nc")
    back = pypsa.Network(str(tmp_path / "n.nc"))
    assert back.meta[NOTES] == _notes(n) and _notes(n)


# --- DC load flow equals rundcpp (P4) -------------------------------------------


def test_an_open_capacitor_equals_rundcpp():
    n = _one(_net())
    n.lpf()
    assert _assert_dc_equals_rundcpp(_net(), n) == ["SC1"]


@pytest.mark.parametrize(
    "how", ["closed switch, in service", "SC.bypass, out of service"]
)
def test_a_bypassed_capacitor_is_its_buses_merged_and_equals_rundcpp(how):
    net = _net()
    if how.startswith("closed"):
        pp.create_switch(net, 3, 2, et="b", closed=True)
    else:
        SC.bypass(net, 0)
    n = _one(net)
    assert "D" not in n.buses.index and "SC1" not in n.lines.index
    assert "SC1~bypass" not in n.lines.index
    assert n.lines.at["L_02", "bus1"] == "C"  # A-D now ends on C
    assert n.loads["bus"].to_dict() == {"LD_C": "C", "LD_B": "B"}
    assert "series_cap" not in n.lines.columns
    assert _notes(n) == [
        "series capacitor SC1: its bypass is closed, so it is not written and buses C and D "
        "are one bus C (a 1e-08 pu bypass tie would leave about P x 1e-08 rad across it)"
    ]
    n.lpf()
    assert _assert_dc_equals_rundcpp(net, n, merged={"D": "C"}) == []


def test_merging_leaves_the_callers_net_unchanged():
    net = _net()
    SC.bypass(net, 0)
    before = copy.deepcopy(net)
    _one(net)
    assert net.bus["name"].tolist() == ["A", "B", "C", "D"]
    for tbl in ("bus", "line", "load", "impedance", "switch", "ext_grid"):
        assert net[tbl].equals(before[tbl]), tbl


def test_two_capacitors_on_one_pair_equal_rundcpp():
    net = _net()
    _cap(net, "SC2", x=-0.04, r=0.0, sn=80.0)
    n = _one(net)
    assert n.lines.loc[["SC1", "SC2"], "x"].tolist() == pytest.approx([-0.2, -0.2])
    n.lpf()
    assert _assert_dc_equals_rundcpp(net, n) == ["SC1", "SC2"]


def test_two_capacitors_on_one_switched_pair_are_both_merged():
    net = _net()
    _cap(net, "SC2", x=-0.04, r=0.0, sn=80.0)
    pp.create_switch(net, 2, 3, et="b", closed=True)
    n = _one(net)
    assert not n.lines["bus0"].isin(["D"]).any() and "D" not in n.buses.index
    assert [s.split(":")[0] for s in _notes(n)] == [
        "series capacitor SC1",
        "series capacitor SC2",
    ]
    n.lpf()
    assert _assert_dc_equals_rundcpp(net, n, merged={"D": "C"}) == []


@pytest.mark.parametrize("bypassed", [False, True])
def test_a_capacitor_with_a_parallel_line_equals_rundcpp(bypassed):
    net = _net()
    pp.create_line_from_parameters(net, 3, 2, 1.5, **LT)
    if bypassed:
        SC.bypass(net, 0)
    n = _one(net)
    n.lpf()
    merged = {"D": "C"} if bypassed else {}
    assert _assert_dc_equals_rundcpp(net, n, merged=merged) == (
        [] if bypassed else ["SC1"]
    )


def test_an_out_of_service_capacitor_with_its_bypass_open_is_left_out():
    net = _net()
    net.impedance.at[0, "in_service"] = False
    n = _one(net)
    assert "SC1" not in n.lines.index and "D" in n.buses.index
    assert _notes(n) == [
        "series capacitor SC1: out of service with its bypass open, so not written "
        "(PyPSA 1.1's optimize keeps an inactive line in its KVL cycles)"
    ]
    n.lpf()
    assert _assert_dc_equals_rundcpp(net, n) == []


def test_why_an_inactive_line_is_not_written():
    """The installed PyPSA's LOPF keeps an inactive line's cycle but drops its flow: infeasible."""
    net = _net()
    n = _one(net)
    n.lines.at["SC1", "active"] = False
    _, condition = n.optimize(solver_name="highs", log_to_console=False)
    assert condition == "infeasible"


# --- the LOPF (run_uc) -----------------------------------------------------------


def _uc_net():
    """SC1 open with a heavy flow; SC2 across A-B, bypassed (A and B one bus); a line parallel to SC1."""
    net = _net()
    pp.create_line_from_parameters(net, 3, 2, 3.0, **LT)
    _cap(net, "SC2", a=0, b=1, x=-0.01, r=0.0, sn=100.0)
    SC.bypass(net, 1)
    net.load.at[0, "p_mw"] = 1500.0
    net.line["max_i_ka"] = 1000.0  # 34.6 GVA: no line binds either
    return net


def test_the_lopf_equals_rundcpp_and_holds_kvl_on_every_cycle():
    net = _uc_net()
    n = run_uc(to_pypsa(net, snapshots=2, load_shape=[1.0, 0.5]))
    C = n.cycle_matrix(apply_weights=True)
    assert C.shape[1] >= 2
    flows = {"Line": n.lines_t.p0, "Transformer": n.transformers_t.p0}
    for snap in n.snapshots:
        resid = sum(
            C.loc[c].T @ flows[c].loc[snap, C.loc[c].index]
            for c in C.index.unique("type")
        )
        assert np.abs(resid).max() < TOL
    w = copy.deepcopy(net)
    pp.rundcpp(w)
    assert n.lines_t.p0.loc[0, "SC1"] == pytest.approx(
        w.res_impedance.at[0, "p_from_mw"], abs=TOL
    )
    lines = [n.lines_t.p0.loc[0, f"L_{i:02d}"] for i in w.line.index]
    assert lines == pytest.approx(w.res_line["p_from_mw"].tolist(), abs=TOL)


def test_the_capacitor_never_binds_in_the_lopf():
    net = _uc_net()
    n = run_uc(to_pypsa(net, snapshots=1, load_shape=[1.0]))
    assert abs(n.lines_t.p0.loc[0, "SC1"]) > 1000.0
    assert float(n.lines_t.mu_upper.get("SC1", [0.0])[0]) == 0.0
    assert float(n.lines_t.mu_lower.get("SC1", [0.0])[0]) == 0.0


# --- series resonance is refused before PyPSA solves (P1) ------------------------


def _named(net):
    net.ext_grid["name"] = "GRID"
    return net


@pytest.mark.parametrize("scale", [1.0, 1.0 + 1e-7, 1.0 + 0.9e-5])
def test_a_resonant_capacitor_loop_is_refused_by_name(scale):
    """``_loop`` (test_dc_bypass): line x and SC9 at -scale x on A-B; scale 1 is exactly singular."""
    from tests.gridspine.test_dc_bypass import _loop

    with pytest.raises(
        ContractError,
        match=r"PyPSA nodal export: series resonance - series capacitor\(s\) \['SC9'\] cancel their loop",
    ):
        to_pypsa(_named(_loop(scale)))


def test_a_loop_just_outside_the_resonance_margin_is_taken_and_equals_rundcpp():
    from tests.gridspine.test_dc_bypass import _loop

    net = _named(_loop(1.01))
    n = _one(net)
    n.lpf()
    assert _assert_dc_equals_rundcpp(net, n) == ["SC9"]


def test_lines_x_x_and_a_capacitor_minus_x_resonate_only_after_an_outage():
    """
    ``_xx_cap`` (test_dc_bypass): A-B with lines x, x and SC9 at -x. Intact, SC9
    sees x / 2 in parallel (D[k,k] = -1): no resonance, so PyPSA, which solves
    the intact net, takes it. Only an outage of a line resonates (dc_base's N-1).
    """
    from tests.gridspine.test_dc_bypass import _xx_cap

    net = _named(_xx_cap(1.0))
    n = _one(net)
    n.lpf()
    assert _assert_dc_equals_rundcpp(net, n) == ["SC9"]
    run_uc(_one(net))


# --- other paths (P5) -----------------------------------------------------------


def test_the_planning_slice_takes_a_capacitor_and_writes_every_artifact(
    tmp_path, monkeypatch
):
    """No path that calls to_pypsa writes an EMT pack, so nothing is left half-written."""
    from gridspine.drivers import planning
    from gridspine.ingest.pandapower_source import load_case39

    def with_cap():
        net = load_case39()
        a, b = int(net.line.at[0, "from_bus"]), int(net.line.at[0, "to_bus"])
        zb = net.bus.at[a, "vn_kv"] ** 2 / net.sn_mva
        x = -0.3 * net.line.at[0, "x_ohm_per_km"] / zb
        _cap(net, "SCP", a=a, b=b, x=x, r=0.0, sn=net.sn_mva)
        return net

    monkeypatch.setattr(planning, "load_case39", with_cap)
    res = planning.run_39bus_slice(tmp_path)
    assert res.converged
    assert all(p.is_file() for p in res.artifacts.values())
    assert sorted(f.name for f in tmp_path.iterdir()) == sorted(
        p.name for p in res.artifacts.values()
    )


def _case39_bypassed(line):
    """case39 with a capacitor beside ``line``, bypassed: its higher-indexed bus is merged away."""
    from gridspine.ingest.pandapower_source import load_case39

    net = load_case39()
    a, b = int(net.line.at[line, "from_bus"]), int(net.line.at[line, "to_bus"])
    zb = net.bus.at[a, "vn_kv"] ** 2 / net.sn_mva
    x = -0.3 * net.line.at[line, "x_ohm_per_km"] / zb
    SC.bypass(net, _cap(net, "SCP", a=a, b=b, x=x, r=0.0, sn=net.sn_mva))
    return net


def test_the_planning_slice_runs_with_a_bypassed_capacitor_and_nothing_merged_away(
    tmp_path, monkeypatch
):
    """Line 6 is BUS_04 - BUS_05; BUS_05 has no load and no unit."""
    from gridspine.drivers import planning

    monkeypatch.setattr(planning, "load_case39", lambda: _case39_bypassed(6))
    res = planning.run_39bus_slice(tmp_path)
    assert res.converged
    assert all(p.is_file() for p in res.artifacts.values())


@pytest.mark.parametrize(
    "line, what",
    [
        (2, r"loads on them \['LD_BUS_03'\], units on them \[\]"),  # BUS_02 - BUS_03
        (29, r"loads on them \[\], units on them \['G_BUS_36'\]"),  # BUS_23 - BUS_36
    ],
)
def test_the_planning_slice_refuses_a_load_or_unit_on_a_merged_away_bus_by_name(
    tmp_path, monkeypatch, line, what
):
    from gridspine.drivers import planning

    net = _case39_bypassed(line)
    gone = net.bus.at[int(net.line.at[line, "to_bus"]), "name"]
    monkeypatch.setattr(planning, "load_case39", lambda: net)
    with pytest.raises(
        ContractError,
        match=rf"PyPSA nodal export merged bus\(es\) \['{gone}'\] into another bus "
        rf"\(a series capacitor's closed bypass\).*{what}",
    ):
        planning.run_39bus_slice(tmp_path)
    assert not (tmp_path / "loads.csv").exists()
