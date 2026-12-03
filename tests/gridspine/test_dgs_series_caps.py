# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
GC-01f slice 5: a series capacitor in the PowerFactory DGS.

The capacitor is an ``ElmScap`` between its two terminals (side 0 its
``from_bus``), and its bypass is an ``ElmCoup`` on the same two terminals,
closed only when a closed bus-bus switch joins them. The test net: A, B, C, D
at 20 kV (Z base 4 ohm on the RAW's 100 MVA), lines A-B, B-C, A-D, SC1 from D
to C at 0.005 - j0.025 pu on its own 50 MVA, so 0.01 - j0.05 pu on 100 MVA:
R 0.04 ohm, Xc 0.2 ohm.

The round trip reads the file back with ``ingest.dgs_import``: it proves the
writer and that reader agree, not how PowerFactory reads the file, so the
hand-number tests stay primary.
"""

import copy
import logging

import numpy as np
import pandapower as pp
import pytest

from gridspine.handoff.dgs_writer import write_dgs
from gridspine.ingest.dgs_import import read_dgs as import_dgs
from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC
from tests.gridspine.test_dgs_writer import read_dgs

TOL = 1e-6  # vm pu and va degrees, on whole arrays
LT = dict(r_ohm_per_km=0.1, x_ohm_per_km=0.4, c_nf_per_km=0.0, max_i_ka=1.0)
PENDING = (
    "ElmScap: class and attribute names pending verification on first "
    "PowerFactory import (no public reference reached): ElmScap, ucn, xcap, rcap. "
    "A misnamed attribute may be ignored on import, which leaves the capacitor at "
    "PowerFactory's default reactance: after import, check each capacitor's Xc in "
    "PowerFactory against the value listed here."
)


def _xc(name, ohm):
    return f"series capacitor {name}: Xc {ohm} ohm (ElmScap {name})"


SC1_XC = "series capacitor SC1: Xc 0.2 ohm (ElmScap SC1)"


def _net(protection="none"):
    n = pp.create_empty_network(sn_mva=100.0, name="caps")
    b = [pp.create_bus(n, 20.0, name=x) for x in ("A", "B", "C", "D")]
    pp.create_ext_grid(
        n, b[0], s_sc_max_mva=500.0, s_sc_min_mva=300.0, rx_max=0.1, rx_min=0.1
    )
    pp.create_line_from_parameters(n, b[0], b[1], 1.0, **LT)
    pp.create_line_from_parameters(n, b[1], b[2], 2.0, **LT)
    pp.create_line_from_parameters(n, b[0], b[3], 1.0, **LT)
    _cap(n, "SC1", protection)
    pp.create_load(n, b[2], p_mw=8.0, q_mvar=2.0)
    pp.create_load(n, b[1], p_mw=3.0, q_mvar=1.0)
    return n


def _cap(n, name, protection="none", a=3, b=2):
    k = pp.create_impedance(n, a, b, rft_pu=0.005, xft_pu=-0.025, sn_mva=50, name=name)
    n.impedance.at[k, SC.MARK] = True
    n.impedance.at[k, SC.PROTECTION] = protection
    return k


def _write(net, tmp_path, name="c.dgs"):
    exp = write_dgs(net, tmp_path / name, title="caps")
    return read_dgs(tmp_path / name), exp


def _cubicles(dgs, eid):
    """``{side: terminal loc_name}`` of element ``eid``."""
    term = {r["ID"]: r["loc_name"] for r in dgs["ElmTerm"]}
    return {
        c["obj_bus"]: term[c["fold_id"]] for c in dgs["StaCubic"] if c["obj_id"] == eid
    }


# --- Q-5a: the capacitor and its bypass, by hand -----------------------------


def test_the_capacitor_is_an_elmscap_in_ohm_between_its_terminals(tmp_path):
    dgs, _ = _write(_net(), tmp_path)
    (cap,) = dgs["ElmScap"]
    assert {k: cap[k] for k in ("loc_name", "ucn", "xcap", "rcap", "outserv")} == {
        "loc_name": "SC1",
        "ucn": 20.0,
        "xcap": 0.2,  # Xc, positive: 0.025 pu on 50 MVA -> 0.05 on 100 -> x 4 ohm
        "rcap": 0.04,
        "outserv": 0,
    }
    assert cap["fold_id"] == dgs["ElmNet"][0]["ID"]
    assert _cubicles(dgs, cap["ID"]) == {0: "D", 1: "C"}


def test_its_bypass_is_an_open_coupler_on_the_same_terminals(tmp_path):
    dgs, _ = _write(_net(), tmp_path)
    (coup,) = dgs["ElmCoup"]
    assert (coup["loc_name"], coup["on_off"]) == ("SC1~bypass", 0)
    assert _cubicles(dgs, coup["ID"]) == {0: "D", 1: "C"}


def test_the_two_new_headers_are_golden(tmp_path):
    _write(_net(), tmp_path)
    heads = [
        ln for ln in (tmp_path / "c.dgs").read_text().splitlines() if ln[:2] == "$$"
    ]
    assert (
        "$$ElmScap;ID(a:40);loc_name(a:40);fold_id(p);ucn(r);xcap(r);rcap(r);outserv(i)"
        in heads
    )
    assert "$$ElmCoup;ID(a:40);loc_name(a:40);fold_id(p);on_off(i)" in heads
    # elements before their cubicles
    assert heads.index(
        "$$StaCubic;ID(a:40);loc_name(a:40);fold_id(p);obj_id(p);obj_bus(i)"
    ) > max(k for k, h in enumerate(heads) if h.startswith(("$$ElmScap", "$$ElmCoup")))


def test_each_capacitor_and_bypass_is_in_the_name_map_on_its_branch_key(tmp_path):
    net = _net()
    _cap(net, "SC2")
    _, exp = _write(net, tmp_path)
    rows = exp.names[exp.names["pp_table"].isin(["series_cap", "series_cap_bypass"])]
    assert rows[
        ["pp_table", "pp_index", "pp_name", "dgs_class", "dgs_name"]
    ].values.tolist() == [
        ["series_cap", 0, "SC1", "ElmScap", "SC1"],
        ["series_cap_bypass", 0, "SC1~bypass", "ElmCoup", "SC1~bypass"],
        ["series_cap", 1, "SC2", "ElmScap", "SC2"],
        ["series_cap_bypass", 1, "SC2~bypass", "ElmCoup", "SC2~bypass"],
    ]
    caps = rows[rows["pp_table"] == "series_cap"]
    assert caps[["from_bus", "to_bus", "ckt"]].values.tolist() == [
        ["D", "C", "1"],
        ["D", "C", "2"],
    ]


def test_a_long_capacitor_name_keeps_the_bypass_suffix(tmp_path):
    net = _net()
    net.impedance.at[0, "name"] = "S" * 45
    dgs, _ = _write(net, tmp_path)
    assert dgs["ElmScap"][0]["loc_name"] == "S" * 40
    assert dgs["ElmCoup"][0]["loc_name"] == "S" * 33 + "~bypass"


# --- D2: on_off by the slice-3 rule, outserv by in_service -------------------


@pytest.mark.parametrize(
    "state, outserv, on_off",
    [
        ("in service", 0, 0),
        ("out of service", 1, 0),
        ("bypassed", 1, 1),  # SC.bypass: out of service, closed switch D-C
        ("in service, closed switch C-D", 0, 1),  # any closed switch on the pair
        ("in service, open switch C-D", 0, 0),
        ("in service, closed switch on a line", 0, 0),
    ],
)
def test_outserv_follows_in_service_and_the_coupler_a_closed_bus_bus_switch(
    tmp_path, state, outserv, on_off
):
    net = _net()
    if state == "out of service":
        net.impedance.at[0, "in_service"] = False
    elif state == "bypassed":
        SC.bypass(net, 0)
    elif state.endswith("switch C-D"):
        pp.create_switch(
            net, 2, 3, et="b", closed=state.startswith("in service, closed")
        )
    elif state.endswith("on a line"):
        pp.create_switch(net, 0, 0, et="l", closed=True)
    dgs, _ = _write(net, tmp_path)
    assert (dgs["ElmScap"][0]["outserv"], dgs["ElmCoup"][0]["on_off"]) == (
        outserv,
        on_off,
    )


# --- D4: what the RAW refuses, refused here by the same cap and reason -------


@pytest.mark.parametrize(
    "col, value, match",
    [
        ("xtf_pu", -0.03, "is not symmetric"),
        ("bf_pu", 0.001, r"has shunt field\(s\) .*\{'bf_pu': 0.001\}"),
        (["xft_pu", "xtf_pu"], 0.01, "needs x < 0"),
    ],
)
def test_a_capacitor_the_raw_refuses_is_refused_by_name(tmp_path, col, value, match):
    net = _net()
    net.impedance.loc[0, col] = value
    with pytest.raises(
        ContractError, match=rf"^PowerFactory DGS writer: series capacitor SC1 {match}"
    ):
        write_dgs(net, tmp_path / "c.dgs")
    assert list(tmp_path.iterdir()) == []


# --- D5, A4-1: the capacitors our fault levels short -------------------------


def test_the_notes_list_the_caps_the_fault_levels_short(tmp_path):
    net = _net("bypassed")
    _cap(net, "SC2", "none")
    _cap(net, "SC3", "bypassed")
    k4 = _cap(net, "SC4", "bypassed")
    net.impedance.at[k4, "in_service"] = False  # open in our fault levels too
    _, exp = _write(net, tmp_path)
    assert exp.notes == (
        PENDING,
        *(_xc(c, 0.2) for c in ("SC1", "SC2", "SC3", "SC4")),
        *(
            f"series capacitor {c}: our fault levels short it (IEC 60909-0 neglects a "
            "series capacitor with a voltage-limiting device in parallel); the .dgs keeps "
            f"it in, coupler {c}~bypass open, as in steady state. A PowerFactory "
            f"short-circuit run should close coupler {c}~bypass."
            for c in ("SC1", "SC3")
        ),
    )


def test_a_cap_already_bypassed_is_not_listed(tmp_path):
    net = _net("bypassed")
    SC.bypass(net, 0)
    _, exp = _write(net, tmp_path)
    assert exp.notes == (PENDING, SC1_XC)


# --- Q-5c, D1: bus-bus switches are not written, but named -------------------


def test_a_closed_bus_bus_switch_is_named_in_the_notes_and_the_file_is_unchanged(
    tmp_path,
):
    net = _net()
    net.impedance.drop(index=0, inplace=True)  # cap-free
    plain = write_dgs(net, tmp_path / "plain.dgs", title="caps")
    assert plain.notes == ()
    pp.create_switch(net, 1, 3, et="b", closed=True, name="Q1")
    pp.create_switch(net, 2, 3, et="b", closed=False, name="Q2")  # open: joins nothing
    pp.create_switch(net, 0, 1, et="b", closed=True)
    exp = write_dgs(net, tmp_path / "sw.dgs", title="caps")
    assert (tmp_path / "sw.dgs").read_bytes() == (tmp_path / "plain.dgs").read_bytes()
    assert exp.notes == (
        "bus-bus switch Q1 (B-D): closed, not written; the .dgs keeps its buses apart",
        "bus-bus switch switch_2 (A-B): closed, not written; the .dgs keeps its "
        "buses apart",
    )


def test_a_closed_switch_across_a_capacitor_is_its_bypass_not_a_note(tmp_path):
    net = _net()
    pp.create_switch(net, 2, 3, et="b", closed=True, name="Q1")
    _, exp = _write(net, tmp_path)
    assert exp.notes == (PENDING, SC1_XC)


# --- Q-5b, D3: read back, the load flow matches pandapower's ----------------


def _pp(net):
    net = copy.deepcopy(net)
    pp.runpp(net, tolerance_mva=1e-10)
    return net.res_bus["vm_pu"].to_numpy(), net.res_bus["va_degree"].to_numpy()


def _round_trip(net, tmp_path):
    write_dgs(net, tmp_path / "rt.dgs", title="rt")
    res = import_dgs([tmp_path / "rt.dgs"], {})
    n = res.network
    logging.disable(logging.WARNING)
    try:
        n.lpf()
        out = n.pf(use_seed=True, x_tol=1e-10)
    finally:
        logging.disable(logging.NOTSET)
    assert out["converged"].all().all()
    names = res.sidecars["metadata.json"]["import"]["names"]
    bus_of = {r["dgs_name"]: r["name"] for r in names if r["dgs_class"] == "ElmTerm"}
    buses = [bus_of[b] for b in net.bus["name"]]
    vm = n.buses_t.v_mag_pu.iloc[0][buses].to_numpy()
    va = np.degrees(n.buses_t.v_ang.iloc[0][buses].to_numpy())
    return vm, va, res


def _two_caps(net):
    _cap(net, "SC2")
    return net


def _beside_a_transformer(net):
    # a 20/20 kV transformer C -> D beside SC1 D -> C: no CKT namespace in DGS
    pp.create_transformer_from_parameters(
        net,
        2,
        3,
        sn_mva=40,
        vn_hv_kv=20,
        vn_lv_kv=20,
        vkr_percent=0.5,
        vk_percent=12,
        pfe_kw=0,
        i0_percent=0,
        name="T9",
    )
    return net


@pytest.mark.parametrize(
    "variant",
    [
        lambda n: n,
        lambda n: SC.bypass(n, 0),
        _two_caps,
        lambda n: SC.bypass(_two_caps(n), 1),
        lambda n: SC.bypass(SC.bypass(_two_caps(n), 0), 1),
        _beside_a_transformer,
    ],
    ids=[
        "open",
        "bypassed",
        "two caps",
        "two caps, one bypassed",
        "two bypassed",
        "beside a trafo",
    ],
)
def test_the_round_trip_load_flow_equals_pandapowers(tmp_path, variant):
    net = variant(_net())
    vm, va, _ = _round_trip(net, tmp_path)
    ref_vm, ref_va = _pp(net)
    np.testing.assert_allclose(vm, ref_vm, atol=TOL, rtol=0)
    np.testing.assert_allclose(va, ref_va, atol=TOL, rtol=0)


def test_the_capacitor_actually_moves_the_load_flow(tmp_path):
    # guards the round trip against a capacitor that is read back as nothing
    net = _net()
    vm_cap, _, _ = _round_trip(net, tmp_path)
    net.impedance.at[0, "in_service"] = False
    vm_open, _, _ = _round_trip(net, tmp_path)
    assert abs(vm_cap - vm_open).max() > 1e-3


def test_the_reader_marks_the_capacitor_line_in_ohm(tmp_path):
    net = _net()
    _cap(net, "SC2")
    net.impedance.at[1, "in_service"] = False
    _, _, res = _round_trip(net, tmp_path)
    lines = res.network.lines
    caps = lines[lines["series_cap"]]
    assert caps[["bus0", "bus1", "r", "x", "active"]].values.tolist() == [
        ["D", "C", 0.04, -0.2, True],
        ["D", "C", 0.04, -0.2, False],
    ]
    assert not lines.loc[~lines["series_cap"]].empty
    assert res.report.counts["Series capacitors"] == 2
    assert {"SC1", "SC2"} <= {a.asset for a in res.report.assumed}


def test_the_reader_leaves_out_a_capacitor_a_closed_coupler_shorts(tmp_path):
    net = SC.bypass(_net(), 0)
    _, _, res = _round_trip(net, tmp_path)
    assert "series_cap" not in res.network.lines.columns
    fused = [
        (u.source_item.split(" (")[0], u.reason)
        for u in res.report.unmapped
        if u.source_item.startswith("ElmScap")
    ]
    assert fused == [
        (
            "ElmScap 'SC1'",
            "a closed coupler joins both its terminals (bypassed): it carries nothing",
        )
    ]


def test_an_unnamed_capacitor_gets_a_name(tmp_path):
    net = _net()
    net.impedance.at[0, "name"] = None
    dgs, _ = _write(net, tmp_path)
    assert (dgs["ElmScap"][0]["loc_name"], dgs["ElmCoup"][0]["loc_name"]) == (
        "series_cap_0",
        "series_cap_0~bypass",
    )


def _edited(tmp_path, edit):
    write_dgs(_net(), tmp_path / "e.dgs", title="e")
    lines = (tmp_path / "e.dgs").read_text().splitlines()
    (tmp_path / "e.dgs").write_text("\n".join(edit(lines)) + "\n")
    return import_dgs([tmp_path / "e.dgs"], {})


def test_the_reader_takes_a_capacitor_without_resistance(tmp_path):
    net = _net()
    net.impedance.loc[0, ["rft_pu", "rtf_pu"]] = 0.0
    _, _, res = _round_trip(net, tmp_path)
    assert res.network.lines.at["SC1", "r"] == 0.0


def test_the_reader_refuses_a_negative_resistance_by_name(tmp_path):
    from gridspine.ingest.import_result import ImportFormatError

    def negative(lines):
        return [ln.replace(";0.2;0.04;", ";0.2;-0.04;") for ln in lines]

    with pytest.raises(
        ImportFormatError, match=r"ElmScap 'SC1' .*resistance must not be negative"
    ):
        _edited(tmp_path, negative)


def test_the_reader_reports_a_capacitor_with_a_loose_end(tmp_path):
    def loose(lines):
        return [ln for ln in lines if not ln.split(";")[1:2] == ["SC1_1"]]

    res = _edited(tmp_path, loose)
    assert "SC1" not in res.network.lines.index
    assert [u.reason for u in res.report.unmapped if "SC1'" in u.source_item] == [
        "side 1 is not connected to a terminal"
    ]


def test_the_notes_say_what_to_check_and_list_each_xc_in_ohm(tmp_path):
    net = _net()
    k = _cap(net, "SC2")
    net.impedance.loc[k, ["xft_pu", "xtf_pu"]] = -0.05  # on 50 MVA: 0.1 on 100, 0.4 ohm
    _, exp = _write(net, tmp_path)
    assert exp.notes == (
        "ElmScap: class and attribute names pending verification on first "
        "PowerFactory import (no public reference reached): ElmScap, ucn, xcap, rcap. "
        "A misnamed attribute may be ignored on import, which leaves the capacitor at "
        "PowerFactory's default reactance: after import, check each capacitor's Xc in "
        "PowerFactory against the value listed here.",
        "series capacitor SC1: Xc 0.2 ohm (ElmScap SC1)",
        "series capacitor SC2: Xc 0.4 ohm (ElmScap SC2)",
    )


def test_the_reader_lists_the_rating_and_a_missing_resistance_as_assumed(tmp_path):
    def no_rcap(lines):
        out = []
        for ln in lines:
            if ln.startswith("$$ElmScap"):
                ln = ln.replace(";rcap(r)", "")
            elif ";SC1;" in ln and ";0.2;0.04;" in ln:
                ln = ln.replace(";0.2;0.04;", ";0.2;")
            out.append(ln)
        return out

    res = _edited(tmp_path, no_rcap)
    assumed = sorted(
        (a.parameter, a.value) for a in res.report.assumed if a.asset == "SC1"
    )
    # 10 x the loads' |S| (|8+j2| + |3+j1| = 11.41 MVA), rounded up: 115 MVA
    assert assumed == [("Rating (MVA)", 115.0), ("Resistance", 0.0)]
    assert res.network.lines.at["SC1", "r"] == 0.0
    assert res.network.lines.at["SC1", "s_nom"] == 115.0


def test_a_fault_shorted_cap_beside_a_transformer_is_written_and_listed(tmp_path):
    from gridspine.handoff.raw_writer import fault_bypasses

    net = _beside_a_transformer(_net("bypassed"))  # in service, no closed switch
    with pytest.raises(ContractError, match="shares buses 4-3 with a transformer"):
        fault_bypasses(net)  # the RAW's own refusal: PSS/E's circuit ids
    dgs, exp = _write(net, tmp_path)
    assert [r["loc_name"] for r in dgs["ElmScap"]] == ["SC1"]
    assert [r["loc_name"] for r in dgs["ElmTr2"]] == ["T9"]
    assert exp.notes == (
        PENDING,
        SC1_XC,
        "series capacitor SC1: our fault levels short it (IEC 60909-0 neglects a "
        "series capacitor with a voltage-limiting device in parallel); the .dgs keeps "
        "it in, coupler SC1~bypass open, as in steady state. A PowerFactory "
        "short-circuit run should close coupler SC1~bypass.",
    )


def _without_xcap(lines):
    # an ElmScap table with no ``xcap`` column: the unverified name missing
    out = []
    for ln in lines:
        if ln.startswith("$$ElmScap;"):
            ln = ln.replace(";xcap(r)", "")
        elif ln.startswith("26;SC1;"):
            ln = ln.replace(";0.2;0.04;", ";0.04;")
        out.append(ln)
    return out


def test_a_capacitor_without_xcap_is_unmapped_naming_the_attribute(tmp_path):
    res = _edited(tmp_path, _without_xcap)
    caps = [
        (u.source_item.split(" (")[0], u.reason)
        for u in res.report.unmapped
        if u.source_item.startswith("ElmScap")
    ]
    assert caps == [
        (
            "ElmScap 'SC1'",
            "no reactance attribute 'xcap' in the file (its name is pending verification): "
            "not imported",
        )
    ]
    assert "series_cap" not in res.network.lines.columns


def test_without_xcap_the_rest_imports_as_master_did(tmp_path):
    # master read no ElmScap at all; the rest of the network must match its import
    import importlib.util
    import subprocess

    src = subprocess.run(
        ["git", "show", "origin/master:gridspine/ingest/dgs_import.py"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (tmp_path / "master_dgs_import.py").write_text(src)
    spec = importlib.util.spec_from_file_location(
        "master_dgs_import", tmp_path / "master_dgs_import.py"
    )
    master = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(master)
    head = _edited(tmp_path, _without_xcap).network
    old = master.read_dgs([tmp_path / "e.dgs"], {}).network
    for comp in ("buses", "lines", "transformers", "loads", "generators"):
        a, b = getattr(head, comp), getattr(old, comp)
        assert a.equals(b), comp


@pytest.mark.parametrize("value", ["0.0", "-0.2", "x"])
def test_a_present_but_invalid_xcap_is_still_refused(tmp_path, value):
    from gridspine.ingest.import_result import ImportFormatError

    def bad(lines):
        return [ln.replace(";0.2;0.04;", f";{value};0.04;") for ln in lines]

    # a non-number fails at parse, naming ElmScap.xcap; a number <= 0 names the cap
    with pytest.raises(
        ImportFormatError, match=r"ElmScap 'SC1' .*reactance Xc|ElmScap\.xcap: 'x'"
    ):
        _edited(tmp_path, bad)
