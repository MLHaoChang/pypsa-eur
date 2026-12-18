# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
GC-01f slice 3: a series capacitor in the PSS/E RAW and .con.

The capacitor is a BRANCH on the line counter, and its bypass breaker is a
zero-impedance BRANCH beside it. Its N-1 is ``CLOSE BRANCH`` on the bypass,
never an OPEN.
"""

import copy
import logging
from types import SimpleNamespace

import numpy as np
import pandapower as pp
import pandas as pd
import pytest

from gridspine.handoff.contingencies import write_con
from gridspine.handoff.raw_writer import BYPASS_X_PU, cap_ids, write_raw
from gridspine.ingest.contingency_list import read_contingency_list
from gridspine.ingest.psse_import import read_psse
from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC
from gridspine.static.contingency_set import branch_contingencies
from gridspine.static.loadflow import branch_keys

TOL = 1e-6  # vm pu and va degrees, on whole arrays

LT = dict(r_ohm_per_km=0.1, x_ohm_per_km=0.4, c_nf_per_km=0.0, max_i_ka=1.0)


def _net():
    """
    20 kV (Z base 4 ohm on 100 MVA), so the lines' R/X are exact at the
    RAW's five decimals: A-B, B-C, A-D lines, SC1 from D to C.
    """
    n = pp.create_empty_network(sn_mva=100.0)
    b = [pp.create_bus(n, 20.0, name=x) for x in ("A", "B", "C", "D")]
    pp.create_ext_grid(n, b[0])
    pp.create_line_from_parameters(n, b[0], b[1], 1.0, **LT)
    pp.create_line_from_parameters(n, b[1], b[2], 2.0, **LT)
    pp.create_line_from_parameters(n, b[0], b[3], 1.0, **LT)
    pp.create_impedance(n, b[3], b[2], rft_pu=0.0, xft_pu=-0.025, sn_mva=50, name="SC1")
    n.impedance[SC.MARK] = True
    n.impedance[SC.PROTECTION] = "none"
    pp.create_load(n, b[2], p_mw=8.0, q_mvar=2.0)
    pp.create_load(n, b[1], p_mw=3.0, q_mvar=1.0)
    return n


def _records(path, section="BRANCH"):
    """The records of one RAW section, as field lists."""
    lines = path.read_text().splitlines()
    start = next(k for k, ln in enumerate(lines) if f"BEGIN {section} DATA" in ln)
    out = []
    for ln in lines[start + 1 :]:
        if ln.startswith("0 /"):
            break
        out.append([f.strip() for f in ln.split(",")])
    return out


def _raw_pf(net, tmp_path, version, x_tol):
    """vm, va (degrees) per bus in ``net.bus`` order, of the RAW read back and solved."""
    write_raw(net, tmp_path / "t.raw", version=version)
    m = read_psse([tmp_path / "t.raw"], {}).network
    logging.disable(logging.WARNING)
    try:
        res = m.pf(x_tol=x_tol)
    finally:
        logging.disable(logging.NOTSET)
    names = net.bus["name"].tolist()
    v = m.buses_t.v_mag_pu.iloc[0][names].to_numpy()
    a = np.degrees(m.buses_t.v_ang.iloc[0][names].to_numpy())
    return bool(res["converged"].all().all()), v, a, m


def _pp(net):
    work = copy.deepcopy(net)
    pp.runpp(work, tolerance_mva=1e-10)
    return work.res_bus["vm_pu"].to_numpy(), work.res_bus["va_degree"].to_numpy()


# --- T1, T2: the RAW solves as pandapower does ------------------------------


@pytest.mark.parametrize("version", [33, 35])
def test_a_capacitor_net_read_back_from_the_raw_solves_as_pandapower(tmp_path, version):
    net = _net()
    ok, v, a, _ = _raw_pf(net, tmp_path, version, 1e-10)
    pv, pa = _pp(net)
    assert ok
    assert list(v) == pytest.approx(list(pv), abs=TOL)
    assert list(a) == pytest.approx(list(pa), abs=TOL)


@pytest.mark.parametrize("version", [33, 35])
def test_a_bypassed_capacitor_writes_its_bypass_closed_and_solves_as_the_bypass(
    tmp_path, version
):
    net = SC.bypass(_net(), 0)
    # a 1e-8 pu tie leaves a mismatch near 1e8 x eps, so 1e-10 is out of reach
    ok, v, a, _ = _raw_pf(net, tmp_path, version, 1e-6)
    pv, pa = _pp(net)
    assert ok
    assert list(v) == pytest.approx(list(pv), abs=TOL)
    assert list(a) == pytest.approx(list(pa), abs=TOL)
    cap, byp = _records(tmp_path / "t.raw")[-2:]
    assert (cap[2], cap[-5], byp[2], byp[-5]) == ("'1 '", "0", "'2 '", "1")


# --- T3, T4, S2, S3, S4: the records and their ids ---------------------------


def test_the_capacitor_and_bypass_circuits_follow_every_line_on_the_pair():
    net = _net()
    pp.create_line_from_parameters(net, 3, 2, 1.0, **LT)  # D-C, beside SC1
    pp.create_line_from_parameters(net, 2, 3, 1.0, **LT)  # C-D, written to-bus first
    pp.create_impedance(net, 0, 1, rft_pu=0.0, xft_pu=-0.02, sn_mva=100, name="SC2")
    pp.create_impedance(net, 3, 2, rft_pu=0.0, xft_pu=-0.03, sn_mva=100, name="SC3")
    net.impedance[SC.MARK] = True
    # buses A=1 B=2 C=3 D=4; D-C has two lines and two capacitors: the caps take
    # '3' (SC1) and '4' (SC3), then their bypasses '5' and '6' after every cap
    assert cap_ids(net) == {
        0: (4, 3, "3", "5"),
        1: (1, 2, "2", "3"),
        2: (4, 3, "4", "6"),
    }
    keys = branch_keys(net)
    caps = keys[keys["element_type"] == "series_cap"]
    assert list(caps["ckt"]) == ["3", "2", "4"]


@pytest.mark.parametrize("version", [33, 35])
def test_the_capacitor_record_is_its_impedance_rebased_to_sbase(tmp_path, version):
    net = _net()
    net.impedance.loc[0, ["rft_pu", "rtf_pu"]] = 0.002
    write_raw(net, tmp_path / "t.raw", version=version)
    cap, byp = _records(tmp_path / "t.raw")[-2:]
    # 0.002 and -0.025 pu on 50 MVA are 0.004 and -0.05 pu on 100 MVA
    assert cap[:6] == ["4", "3", "'1 '", "0.0040000000", "-0.0500000000", "0.00000"]
    assert byp[:6] == ["4", "3", "'2 '", "0.0", "1.0000E-08", "0.00000"]
    assert float(byp[4]) == BYPASS_X_PU < 1e-4  # below the THRSHZ the file writes
    rates = cap[6:9] if version == 33 else cap[7:19]
    assert {float(r) for r in rates} == {0.0}  # unrated
    if version >= 35:
        assert (cap[6].strip("' "), byp[6].strip("' ")) == ("SC1", "SC1~bypass")


@pytest.mark.parametrize("version", [33, 35])
def test_the_bypass_reactance_is_under_the_thrshz_the_file_writes(tmp_path, version):
    write_raw(_net(), tmp_path / "t.raw", version=version)
    text = (tmp_path / "t.raw").read_text()
    if version >= 35:
        thrshz = float(text.split("THRSHZ=")[1].split(",")[0])
    else:  # v33 has no GENERAL record: PSS/E's default
        thrshz = 1e-4
    byp = _records(tmp_path / "t.raw")[-1]
    assert (float(byp[3]), 0.0 < float(byp[4]) < thrshz) == (0.0, True)


def test_the_capacitor_record_keeps_ten_decimals(tmp_path):
    net = _net()
    net.impedance.loc[0, ["xft_pu", "xtf_pu"]] = -0.0123456789  # on 50 MVA
    write_raw(net, tmp_path / "t.raw")
    assert _records(tmp_path / "t.raw")[-2][4] == "-0.0246913578"


@pytest.mark.parametrize(
    "col, value, match",
    [
        ("xtf_pu", -0.03, "is not symmetric"),
        (
            "bf_pu",
            0.001,
            r"shunt field\(s\) a BRANCH record cannot carry: \{'bf_pu': 0.001\}",
        ),
        ("gt_pu", 0.002, r"\{'gt_pu': 0.002\}"),
    ],
)
def test_a_capacitor_a_branch_record_cannot_carry_is_refused_by_name(
    tmp_path, col, value, match
):
    net = _net()
    net.impedance.at[0, col] = value
    with pytest.raises(
        ContractError, match=rf"PSS/E RAW writer: series capacitor SC1 .*{match}"
    ):
        write_raw(net, tmp_path / "t.raw")
    assert not (tmp_path / "t.raw").exists()


def test_a_capacitor_sharing_its_buses_with_a_transformer_is_refused_by_name():
    net = _net()
    pp.create_transformer_from_parameters(
        net,
        3,
        2,
        sn_mva=40,
        vn_hv_kv=20,
        vn_lv_kv=20,
        vkr_percent=0.5,
        vk_percent=12,
        pfe_kw=0,
        i0_percent=0,
    )
    with pytest.raises(
        ContractError, match="series capacitor SC1 shares buses 4-3 with a transformer"
    ):
        cap_ids(net)


def test_a_capacitor_circuit_wider_than_two_characters_is_refused_by_name():
    net = _net()
    for _ in range(98):  # D-C lines '1'..'98', SC1 '99', its bypass '100'
        pp.create_line_from_parameters(net, 3, 2, 1.0, **LT)
    with pytest.raises(
        ContractError, match=r"SC1 needs circuit id '99' / bypass '100', wider than 2"
    ):
        cap_ids(net)


def test_a_two_character_bypass_circuit_is_written():
    net = _net()
    for _ in range(8):  # D-C lines '1'..'8', SC1 '9', its bypass '10'
        pp.create_line_from_parameters(net, 3, 2, 1.0, **LT)
    assert cap_ids(net) == {0: (4, 3, "9", "10")}


def test_a_long_capacitor_name_keeps_the_bypass_suffix(tmp_path):
    net = _net()
    net.impedance.at[0, "name"] = "S" * 45
    write_raw(net, tmp_path / "t.raw", version=35)
    cap, byp = _records(tmp_path / "t.raw")[-2:]
    assert byp[6].strip("' ") == "S" * 33 + "~bypass"
    assert cap[6].strip("' ") == "S" * 33


def test_a_capacitor_without_pandapowers_shunt_columns_is_written(tmp_path):
    net = _net()
    net.impedance = net.impedance.drop(columns=["gf_pu", "bf_pu", "gt_pu", "bt_pu"])
    write_raw(net, tmp_path / "t.raw")
    assert _records(tmp_path / "t.raw")[-2][4] == "-0.0500000000"


def test_a_capacitor_circuit_that_differs_from_branch_keys_is_refused_by_name(
    monkeypatch,
):
    from gridspine.static import loadflow

    real = loadflow.branch_keys

    def shifted(net):
        keys = real(net)
        keys.loc[keys["element_type"] == "series_cap", "ckt"] = "7"
        return keys

    monkeypatch.setattr(loadflow, "branch_keys", shifted)
    with pytest.raises(
        ContractError, match=r"SC1 is circuit '1' here but '7' in branch_keys"
    ):
        cap_ids(_net())


def test_the_dyr_refuses_a_plant_connected_through_a_capacitor_by_name():
    from gridspine.handoff.dyr_writer import _poc_ids

    poc = {"U1": SimpleNamespace(table="impedance", element=0, grid_bus=2)}
    with pytest.raises(
        ContractError, match="PoC branch table 'impedance' is not 'line' or 'trafo'"
    ):
        _poc_ids(_net(), poc)


# --- T5, T6, S6: the .con ----------------------------------------------------


def _cap_id(net):
    n1 = branch_contingencies(net)
    return n1.loc[n1["element_type"] == "series_cap", "contingency_id"].iloc[0]


def _pair(a, b):
    return pd.DataFrame(
        {
            "contingency_id": ["N2"],
            "kind": ["branch"],
            "element_ids": [[a, b]],
            "order": [2],
        }
    )


def test_a_capacitors_n1_is_a_close_of_its_bypass_and_reads_back(tmp_path):
    net = _net()
    n1 = branch_contingencies(net)
    write_con(n1, net, tmp_path / "s.con")
    text = (tmp_path / "s.con").read_text()
    assert "   CLOSE BRANCH FROM BUS 4 TO BUS 3 CIRCUIT '2 '\n" in text
    assert (
        "BRANCH FROM BUS 4 TO BUS 3 CIRCUIT '1 '" not in text
    )  # the cap is never opened
    assert text.count("OPEN BRANCH") == len(n1) - 1
    imp = read_contingency_list(tmp_path / "s.con", net)
    assert imp.unmatched.empty
    got = imp.contingencies.set_index("contingency_id")
    assert got.at[_cap_id(net), "element_type"] == "series_cap"
    assert sorted(got.index) == sorted(n1["contingency_id"])


def test_a_pair_writes_a_close_for_a_capacitor_and_an_open_for_a_line(tmp_path):
    net = _net()
    line = branch_contingencies(net)["contingency_id"].iloc[0]
    write_con(_pair(_cap_id(net), line), net, tmp_path / "p.con")
    body = [
        ln.split(" BRANCH")[0].strip()
        for ln in (tmp_path / "p.con").read_text().splitlines()
        if "BRANCH" in ln
    ]
    assert body == ["CLOSE", "OPEN"]
    imp = read_contingency_list(tmp_path / "p.con", net)
    assert list(imp.contingencies["element_ids"]) == [[_cap_id(net), line]]


def test_a_pair_of_capacitors_writes_two_closes(tmp_path):
    net = _net()
    pp.create_impedance(net, 0, 1, rft_pu=0.0, xft_pu=-0.02, sn_mva=100, name="SC2")
    net.impedance[SC.MARK] = True
    n1 = branch_contingencies(net)
    a, b = n1.loc[n1["element_type"] == "series_cap", "contingency_id"]
    write_con(_pair(a, b), net, tmp_path / "p.con")
    text = (tmp_path / "p.con").read_text()
    assert text.count("CLOSE BRANCH") == 2 and "OPEN" not in text
    imp = read_contingency_list(tmp_path / "p.con", net)
    assert list(imp.contingencies["element_ids"]) == [[a, b]]


@pytest.mark.parametrize(
    "state", ["out of service", "bypassed", "joined by another switch"]
)
def test_a_dead_capacitors_n1_is_refused_by_name(tmp_path, state):
    net = _net()
    n1 = branch_contingencies(net)
    if state == "bypassed":
        SC.bypass(net, 0)
    elif state == "joined by another switch":  # still in service, yet shorted
        pp.create_switch(net, 3, 2, et="b", closed=True)
    else:
        net.impedance.at[0, "in_service"] = False
    with pytest.raises(
        ContractError,
        match=rf"series capacitor SC1 \({_cap_id(_net())}\) is already out of service or bypassed",
    ):
        write_con(n1, net, tmp_path / "s.con")
    assert not (tmp_path / "s.con").exists()


def test_the_close_in_the_con_solves_as_the_capacitors_bypass(tmp_path):
    from gridspine.static.contingency import _bypass_outcome

    net = _net()
    write_raw(net, tmp_path / "t.raw", version=35)
    m = read_psse([tmp_path / "t.raw"], {}).network
    (rec,) = [
        r for r in _records(tmp_path / "t.raw") if r[6].strip("' ") == "SC1~bypass"
    ]
    # the CLOSE in the .con names this circuit; close it in the network read back
    write_con(branch_contingencies(net), net, tmp_path / "s.con")
    assert (
        f"CLOSE BRANCH FROM BUS {rec[0]} TO BUS {rec[1]} CIRCUIT {rec[2]}"
        in (tmp_path / "s.con").read_text()
    )
    lines = m.lines
    hit = lines[lines["x"].abs() < 1e-4]
    assert len(hit) == 1
    m.lines.at[hit.index[0], "active"] = True
    logging.disable(logging.WARNING)
    try:
        assert m.pf(x_tol=1e-6)["converged"].all().all()
    finally:
        logging.disable(logging.NOTSET)
    names = net.bus["name"].tolist()
    v = m.buses_t.v_mag_pu.iloc[0][names].to_numpy()
    a = np.degrees(m.buses_t.v_ang.iloc[0][names].to_numpy())
    work = copy.deepcopy(net)
    pp.runpp(work, tolerance_mva=1e-10)
    ok, _isl, _ld, vm = _bypass_outcome(work, 0)
    assert ok
    assert list(v) == pytest.approx(list(vm), abs=TOL)
    bypassed = SC.bypass(copy.deepcopy(net), 0)
    _pv, pa = _pp(bypassed)
    assert list(a) == pytest.approx(list(pa), abs=TOL)


# --- S7: the reader's CLOSE ---------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "CLOSE BRANCH FROM BUS 1 TO BUS 2 CIRCUIT '1'",  # a line, not a bypass
        "CLOSE BRANCH FROM BUS 4 TO BUS 3 CIRCUIT '1'",  # the capacitor itself
        "SET BUS 1 VOLTAGE TO 1.0",
        "CHANGE BRANCH FROM BUS 1 TO BUS 2 CIRCUIT '1'",  # not an outage verb
        "CLOSE BRANCH FROM BUS 4 TO BUS 3 CIRCUIT '2' EXTRA",  # malformed: unsupported, not an error
        "CLOSE BRANCH FROM BUS 9 TO BUS 3 CIRCUIT '2'",  # no such bus
        "CLOSE BUS 1",
    ],
)
def test_the_reader_lists_any_other_close_and_an_unknown_verb_as_unsupported(
    tmp_path, command
):
    net = _net()
    (tmp_path / "x.con").write_text(f"CONTINGENCY X1\n   {command}\nEND\nEND\n")
    imp = read_contingency_list(tmp_path / "x.con", net)
    assert imp.contingencies.empty
    assert list(imp.unmatched["reason"]) == ["unsupported"]
