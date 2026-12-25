"""DC 50 PR-1: the EMT pack's network at the dispatch point (gridspine.handoff.emt_network)."""

import ast
import hashlib
import re

import pandapower as pp
import pandas as pd
import pytest

from gridspine.handoff import emt_network as NET
from gridspine.handoff.raw_writer import branch_ids, cap_ids
from gridspine.ingest.campus import build_campus
from gridspine.ingest.psse_raw_parse import read_raw
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_campus_bundle import bundle
from tests.gridspine.test_campus_series_capacitors import cap_spec
from tests.gridspine.test_emt_pack import pack


def two_bus(hv_kv=130.0, lv_kv=33.0):
    net = pp.create_empty_network(f_hz=50.0)
    a = pp.create_bus(net, hv_kv, name="A")
    b = pp.create_bus(net, lv_kv, name="B")
    pp.create_ext_grid(net, a, vm_pu=1.02, name="G")
    return net, a, b


def row(frame, name):
    return frame.set_index("name").loc[name]


# --- hand cases --------------------------------------------------------------


def test_transformer_hand_case_rated_hv_basis_for_an_hv_and_an_lv_tap():
    """
    Two 132/33 kV, 100 MVA, vk 12 %, vkr 0.5 %, parallel 2 units on a 130 kV / 33 kV bus pair,
    T1 tapped +2 x 1.25 % on HV, T2 tapped -3 x 1.25 % on LV (GK A (66) E2: rated basis).

    z on 100 MVA = 0.12 x (100/100) / 2 = 0.06 pu, r = 0.005 / 2 = 0.0025 pu.
    Rated HV winding 132 kV: Zbase = 132^2 / 100 = 174.24 ohm, on both rows.
    R = 0.0025 x 174.24 = 0.4356 ohm; X = sqrt(0.06^2 - 0.0025^2) x 174.24 = 10.445321 ohm.
    A bus-kV base (130), a tapped base (135.3) or a dropped parallel each moves these.
    Both taps sit on neutral 1 (T1 at 3, T2 at -2), so a ratio off tap_pos alone is wrong.
    The tap is in the ratio columns: T1 WINDV1 = 132 x 1.025 / 130, WINDV2 = 1;
    T2 WINDV1 = 132 / 130, WINDV2 = 1 - 3 x 0.0125 = 0.9625.
    """
    net, a, b = two_bus()
    for name, side, pos in (("T1", "hv", 3), ("T2", "lv", -2)):
        pp.create_transformer_from_parameters(
            net,
            a,
            b,
            sn_mva=100.0,
            vn_hv_kv=132.0,
            vn_lv_kv=33.0,
            vkr_percent=0.5,
            vk_percent=12.0,
            pfe_kw=45.0,
            i0_percent=0.07,
            shift_degree=150.0,
            tap_side=side,
            tap_neutral=1,
            tap_min=-8,
            tap_max=8,
            tap_step_percent=1.25,
            tap_pos=pos,
            tap_changer_type="Ratio",
            parallel=2,
            name=name,
        )
    br = NET.network_tables(net).branches
    for name in ("T1", "T2"):
        t = row(br, name)
        assert t["r_ohm [ohm]"] == pytest.approx(0.4356, rel=1e-9), name
        assert t["x_ohm [ohm]"] == pytest.approx(10.445321, rel=1e-6), name
        assert t["parallel [-]"] == 2.0
        assert (t["tap_step_percent [%]"], t["shift_degree [deg]"]) == (1.25, 150.0)
        assert t["tap_neutral [-]"] == 1.0
        # the nameplate of one of the parallel units, as the README says
        assert (t["sn_mva [MVA]"], t["pfe_kw [kW]"], t["i0_percent [%]"]) == (
            100.0,
            45.0,
            0.07,
        )
        assert (t["vn_hv_kv [kV]"], t["vn_lv_kv [kV]"]) == (132.0, 33.0)
        assert t["note"] == NET._TRAFO_NOTE
    t1, t2 = row(br, "T1"), row(br, "T2")
    assert (t1["tap_side"], t1["tap_pos [-]"]) == ("hv", 3.0)
    assert (t2["tap_side"], t2["tap_pos [-]"]) == ("lv", -2.0)
    assert (t1["windv1_pu [pu]"], t1["windv2_pu [pu]"]) == (
        pytest.approx(135.3 / 130.0),
        pytest.approx(1.0),
    )
    assert (t2["windv1_pu [pu]"], t2["windv2_pu [pu]"]) == (
        pytest.approx(132.0 / 130.0),
        pytest.approx(0.9625),
    )


def test_line_hand_case_totals_with_parallel_and_given_zero_sequence():
    """
    R 0.1, x 0.4 ohm/km, c 10 nF/km, g 2 uS/km, 5 km, parallel 2:
    R 0.25, X 1.0 ohm, B = 2 pi 50 x 10e-9 x 5 x 2 = 31.4159 uS, G 20 uS;
    r0 0.3, x0 1.2 ohm/km, c0 6 nF/km: R0 0.75, X0 3.0 ohm, B0 18.8496 uS.
    """
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    pp.create_line_from_parameters(
        net,
        a,
        c,
        length_km=5.0,
        r_ohm_per_km=0.1,
        x_ohm_per_km=0.4,
        c_nf_per_km=10.0,
        g_us_per_km=2.0,
        max_i_ka=1.0,
        parallel=2,
        name="L1",
        r0_ohm_per_km=0.3,
        x0_ohm_per_km=1.2,
        c0_nf_per_km=6.0,
    )
    t = NET.network_tables(net)
    ln = row(t.branches, "L1")
    assert (ln["r_ohm [ohm]"], ln["x_ohm [ohm]"]) == (
        pytest.approx(0.25),
        pytest.approx(1.0),
    )
    assert ln["b_us [uS]"] == pytest.approx(31.41592654, rel=1e-9)
    assert ln["g_us [uS]"] == pytest.approx(20.0)
    assert (ln["r0_ohm [ohm]"], ln["x0_ohm [ohm]"]) == (
        pytest.approx(0.75),
        pytest.approx(3.0),
    )
    assert ln["b0_us [uS]"] == pytest.approx(18.84955592, rel=1e-9)
    assert not [g for g in t.gaps if g["element"] == "L1"]


def test_a_line_without_zero_sequence_leaves_it_empty_and_lists_it():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    pp.create_line_from_parameters(net, a, c, 1.0, 0.1, 0.4, 10.0, 1.0, name="L1")
    t = NET.network_tables(net)
    ln = row(t.branches, "L1")
    assert all(
        pd.isna(ln[c]) for c in ("r0_ohm [ohm]", "x0_ohm [ohm]", "b0_us [uS]")
    )  # never 0
    assert {(g["element"], g["param"]) for g in t.gaps} == {
        ("L1", "r0_ohm"),
        ("L1", "x0_ohm"),
        ("L1", "b0_us"),
    }


# --- the branch set is the RAW's ---------------------------------------------


def test_branches_are_the_raws_set_with_its_circuit_ids_series_capacitor_included():
    net = build_campus(cap_spec()).net
    lines, trafos = branch_ids(net)
    caps = cap_ids(net)
    assert caps, "the fixture must hold a series capacitor"
    br = NET.network_tables(net).branches
    nums = {n: i + 1 for i, n in enumerate(net.bus["name"])}
    got = [
        (r.kind, nums[r.from_bus], nums[r.to_bus], str(r.ckt)) for r in br.itertuples()
    ]
    want = (
        [("line", i, j, c) for i, j, c in lines]
        + [("trafo", i, j, c) for i, j, c in trafos]
        + [("series_cap", i, j, c) for i, j, c, _ in caps.values()]
        + [("bypass", i, j, b) for i, j, _, b in caps.values()]
    )
    assert got == want
    assert len(NET.network_tables(net).buses) == len(net.bus)


def test_the_bundles_branches_match_its_raw_record_for_record(tmp_path):
    camp, b = bundle(tmp_path, cap_spec())
    raw = read_raw(next(b.path.glob("*.raw")))
    br = pd.read_csv(b.path / "emt" / NET.BRANCHES_CSV)
    nums = dict(zip(raw.tables["bus"]["NAME"].str.strip(), raw.tables["bus"]["I"]))
    emt = sorted(
        (nums[r.from_bus], nums[r.to_bus], str(r.ckt), int(r.in_service))
        for r in br.itertuples()
        if r.kind != "trafo"
    )
    rb = raw.tables["branch"]
    assert emt == sorted(
        zip(rb["I"], rb["J"], rb["CKT"].astype(str).str.strip(), rb["ST"])
    )
    emt_t = sorted(
        (nums[r.from_bus], nums[r.to_bus], str(r.ckt))
        for r in br.itertuples()
        if r.kind == "trafo"
    )
    rt = raw.tables["transformer"]
    assert emt_t == sorted(zip(rt["I"], rt["J"], rt["CKT"].astype(str).str.strip()))
    assert len(pd.read_csv(b.path / "emt" / NET.BUSES_CSV)) == len(raw.tables["bus"])


def test_series_capacitor_hand_case_in_ohm_with_zero_sequence_equal():
    """
    SC1 on 20 kV: r 0.0001, x -0.00025 pu on its 1 MVA; Zbase = 20^2 / 1 = 400 ohm:
    R = 0.04 ohm, X = -0.1 ohm; R0, X0 the same (per-phase bank).
    """
    from gridspine.static import series_caps as SC

    net = build_campus(cap_spec()).net
    k = SC.series_caps(net).index[0]
    net.impedance.loc[k, ["rft_pu", "rtf_pu"]] = 0.0001
    c = row(NET.network_tables(net).branches, "SC1")
    assert (c["r_ohm [ohm]"], c["x_ohm [ohm]"]) == (
        pytest.approx(0.04),
        pytest.approx(-0.1),
    )
    assert (c["r0_ohm [ohm]"], c["x0_ohm [ohm]"]) == (
        pytest.approx(0.04),
        pytest.approx(-0.1),
    )


def test_a_dead_series_capacitor_and_its_closed_bypass_are_kept_and_listed():
    from gridspine.static import series_caps as SC

    net = build_campus(cap_spec()).net
    k = SC.series_caps(net).index[0]
    SC.bypass(net, k)
    t = NET.network_tables(net)
    name = str(net.impedance.at[k, "name"])
    assert row(t.branches, name)["in_service"] == 0
    assert row(t.branches, f"{name}~bypass")["in_service"] == 1
    assert {"table": "impedance", "name": name, "why": NET._OOS} in t.excluded.to_dict(
        "records"
    )


# --- switches, out-of-service and unmodelled tables --------------------------


def test_an_open_line_switch_takes_the_line_out_and_says_why():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    ln = pp.create_line_from_parameters(net, a, c, 1.0, 0.1, 0.4, 10.0, 1.0, name="L1")
    pp.create_switch(net, c, ln, et="l", closed=False)
    t = NET.network_tables(net)
    assert row(t.branches, "L1")["in_service"] == 0
    assert t.excluded.to_dict("records") == [
        {"table": "line", "name": "L1", "why": "an open switch at bus C takes it out"}
    ]


def test_an_open_transformer_switch_takes_it_out():
    net, a, b = two_bus()
    tr = pp.create_transformer_from_parameters(
        net, a, b, 40.0, 130.0, 33.0, 0.5, 12.0, 0.0, 0.0, name="T1"
    )
    pp.create_switch(net, b, tr, et="t", closed=False)
    assert row(NET.network_tables(net).branches, "T1")["in_service"] == 0


def test_every_reason_an_element_is_dead_is_joined_never_one_hiding_another():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C", in_service=False)
    ln = pp.create_line_from_parameters(
        net, a, c, 1.0, 0.1, 0.4, 10.0, 1.0, name="L1", in_service=False
    )
    pp.create_switch(net, a, ln, et="l", closed=False)
    pp.create_switch(net, c, ln, et="l", closed=False)
    pp.create_sgen(net, c, p_mw=1.0, name="PV")
    t = NET.network_tables(net)
    why = t.excluded.set_index("name")["why"]
    assert why["L1"] == (
        "out of service at the dispatch point; an open switch at bus A takes it out; "
        "an open switch at bus C takes it out; its bus C is out of service"
    )
    assert why["PV"] == "its bus C is out of service"
    assert row(t.injections, "PV")["in_service"] == 0


def test_an_open_bypass_is_listed():
    net = build_campus(cap_spec()).net
    t = NET.network_tables(net)
    assert row(t.branches, "SC1~bypass")["in_service"] == 0
    assert {
        "table": "bypass",
        "name": "SC1~bypass",
        "why": NET._OPEN_BYPASS,
    } in t.excluded.to_dict("records")


@pytest.mark.parametrize(
    "table",
    [
        "trafo3w",
        "dcline",
        "ward",
        "xward",
        "motor",
        "asymmetric_load",
        "asymmetric_sgen",
        "svc",
        "ssc",
        "tcsc",
        "vsc",
    ],
)
def test_every_unmodelled_table_is_refused_by_name_when_live_and_listed_when_dead(
    table,
):
    """The names are spelled out, so a table dropped from UNMODELLED fails its case."""
    net, _, _ = two_bus()
    assert table in net
    net[table] = pd.DataFrame({"name": ["X"], "in_service": [True]})
    with pytest.raises(ContractError, match=rf"{table} \['X'\] in service"):
        NET.network_tables(net)
    net[table]["in_service"] = False
    assert NET.network_tables(net).excluded.to_dict("records") == [
        {"table": table, "name": "X", "why": NET._OOS}
    ]


def test_a_transformer_on_a_dead_lv_bus_is_dead_and_the_bus_is_written_dead_and_listed():
    net, a, b = two_bus()
    pp.create_transformer_from_parameters(
        net, a, b, 40.0, 130.0, 33.0, 0.5, 12.0, 0.0, 0.0, name="T1"
    )
    net.bus.at[b, "in_service"] = False
    t = NET.network_tables(net)
    assert list(t.buses["number"]) == [1, 2]
    assert list(t.buses["name"]) == ["A", "B"]
    assert list(t.buses["in_service"]) == [1, 0]
    assert list(t.buses["vn_kv [kV]"]) == [130.0, 33.0]
    assert row(t.branches, "T1")["in_service"] == 0
    assert t.excluded.to_dict("records") == [
        {"table": "bus", "name": "B", "why": NET._OOS},
        {"table": "trafo", "name": "T1", "why": "its bus B is out of service"},
    ]


@pytest.mark.parametrize("end", ["from_bus", "to_bus"])
def test_a_series_capacitor_with_a_dead_bus_at_either_end_is_dead_and_says_why(end):
    from gridspine.static import series_caps as SC

    net = build_campus(cap_spec()).net
    k = SC.series_caps(net).index[0]
    bus = net.impedance.at[k, end]
    net.bus.at[bus, "in_service"] = False
    t = NET.network_tables(net)
    assert row(t.branches, "SC1")["in_service"] == 0
    assert {
        "table": "impedance",
        "name": "SC1",
        "why": f"its bus {net.bus.at[bus, 'name']} is out of service",
    } in t.excluded.to_dict("records")


def test_a_tap_changer_the_raw_does_not_apply_leaves_the_tap_columns_empty():
    """Only a "Ratio" tap acts in pandapower and the RAW, so WINDV shows none here."""
    net, a, b = two_bus()
    for name, kind in (("T1", "Ideal"), ("T2", None)):
        pp.create_transformer_from_parameters(
            net,
            a,
            b,
            40.0,
            130.0,
            33.0,
            0.5,
            12.0,
            0.0,
            0.0,
            tap_side="hv",
            tap_neutral=0,
            tap_step_percent=1.25,
            tap_pos=2,
            tap_changer_type=kind,
            name=name,
        )
    br = NET.network_tables(net).branches
    for name, kind in (("T1", "Ideal"), ("T2", "none")):
        t = row(br, name)
        assert t["windv1_pu [pu]"] == 1.0
        for c in (
            "tap_side",
            "tap_pos [-]",
            "tap_neutral [-]",
            "tap_step_percent [%]",
        ):
            assert pd.isna(t[c]), c
        assert t["note"] == NET._TRAFO_NOTE + NET._TAP_NOTE.format(kind=kind)


def test_a_closed_switch_with_an_impedance_is_refused_by_name_never_a_plain_tie():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    k = pp.create_switch(net, a, c, et="b", closed=True, z_ohm=0.5, name="S1")
    with pytest.raises(ContractError, match=r"\['S1'\] with z_ohm > 0"):
        NET.network_tables(net)
    net.switch.at[k, "closed"] = False  # open: no impedance to lose, listed as open
    assert row(NET.network_tables(net).branches, "S1")["in_service"] == 0


def test_injections_are_scaled_as_the_raw_writes_them():
    net, a, b = two_bus()
    pp.create_load(net, b, p_mw=10.0, q_mvar=2.0, scaling=0.5, name="LD")
    pp.create_gen(net, b, p_mw=8.0, vm_pu=1.01, scaling=0.25, name="GN")
    t = NET.network_tables(net).injections
    ld = row(t, "LD")
    assert (ld["p_mw [MW]"], ld["q_mvar [Mvar]"]) == (5.0, 1.0)
    assert (row(t, "GN")["p_mw [MW]"], row(t, "GN")["vm_pu [pu]"]) == (2.0, 1.01)


def test_a_storage_unit_is_written_with_its_scaled_p_and_the_q_the_net_holds():
    net, _, b = two_bus()
    pp.create_storage(
        net, b, p_mw=6.0, max_e_mwh=10.0, q_mvar=2.0, sn_mva=8.0, scaling=0.5, name="ES"
    )
    t = NET.network_tables(net)
    es = row(t.injections, "ES")
    assert (es["kind"], es["bus"], es["in_service"]) == ("storage", "B", 1)
    assert (es["p_mw [MW]"], es["q_mvar [Mvar]"], es["sn_mva [MVA]"]) == (3.0, 1.0, 8.0)
    assert t.gaps == []


def test_a_closed_bus_bus_switch_is_a_closed_tie_and_an_open_one_is_listed():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    d = pp.create_bus(net, 130.0, name="D")
    pp.create_switch(net, a, c, et="b", closed=True, name="S1")
    pp.create_switch(net, a, d, et="b", closed=False, name="S2")
    net.switch["z_ohm"] = float("nan")  # an impedance not held is none, never refused
    t = NET.network_tables(net)
    assert (row(t.branches, "S1")["kind"], row(t.branches, "S1")["in_service"]) == (
        "bus_tie",
        1,
    )
    assert row(t.branches, "S2")["in_service"] == 0
    assert {
        "table": "switch",
        "name": "S2",
        "why": "open bus-bus switch",
    } in t.excluded.to_dict("records")


def test_an_out_of_service_line_is_written_dead_and_listed():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    pp.create_line_from_parameters(
        net, a, c, 1.0, 0.1, 0.4, 10.0, 1.0, name="L1", in_service=False
    )
    t = NET.network_tables(net)
    assert row(t.branches, "L1")["in_service"] == 0
    assert {"table": "line", "name": "L1", "why": NET._OOS} in t.excluded.to_dict(
        "records"
    )


def test_a_live_three_winding_transformer_is_refused_by_name_and_a_dead_one_listed():
    net, a, b = two_bus()
    c = pp.create_bus(net, 11.0, name="C")
    k = pp.create_transformer3w(net, a, b, c, "63/25/38 MVA 110/20/10 kV", name="T3")
    with pytest.raises(ContractError, match=r"trafo3w \['T3'\] in service"):
        NET.network_tables(net)
    net.trafo3w.at[k, "in_service"] = False
    assert {"table": "trafo3w", "name": "T3", "why": NET._OOS} in NET.network_tables(
        net
    ).excluded.to_dict("records")


def test_a_live_impedance_that_is_no_series_capacitor_is_refused_by_name():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    pp.create_impedance(net, a, c, rft_pu=0.01, xft_pu=0.1, sn_mva=100.0, name="Z1")
    with pytest.raises(
        ContractError, match=r"impedance \['Z1'\] in service and not a series capacitor"
    ):
        NET.network_tables(net)


# --- the dispatch point -------------------------------------------------------


def test_the_hour_leaves_unit_q_and_bank_steps_empty_and_lists_each(tmp_path):
    """
    A 4-step capacitor bank, a STATCOM and a load at power factor 0.8. apply_hour puts 0
    in every unit's Q and the bank keeps its built step 0; neither is the hour's dispatch.
    The load's Q is real: 25 MW x tan(acos 0.8) = 25 x 0.75 = 18.75 Mvar.
    """
    from tests.gridspine.test_island_flow import spec

    s = spec()
    s["campus"]["units"]["DC_LOAD"]["pf"] = {"value": 0.8, "source": "assumed"}
    s["campus"]["compensation"] = [
        {
            "name": "CAP1",
            "bus": "MV1",
            "kind": "capacitor_bank",
            "q_mvar": {"value": 12.0, "source": "assumed"},
            "steps": 4,
        },
        {
            "name": "ST1",
            "bus": "MV2",
            "kind": "statcom",
            "q_mvar": {"value": 5.0, "source": "assumed"},
        },
    ]
    _, b = bundle(tmp_path, s)
    emt = b.path / "emt"
    inj = pd.read_csv(emt / NET.INJECTIONS_CSV).set_index("name")
    units = ["BESS1", "PV1", "GEN1", "ST1"]
    assert list(inj.index[inj["kind"] != "ext_grid"]) == [*units, "DC_LOAD"]
    assert inj.loc[units, "q_mvar [Mvar]"].isna().all()
    assert list(inj.loc[units, "p_mw [MW]"]) == [0.0, 10.0, 5.0, 0.0]
    assert inj.at["DC_LOAD", "q_mvar [Mvar]"] == pytest.approx(18.75)
    cap = pd.read_csv(emt / NET.SHUNTS_CSV).set_index("name").loc["CAP1"]
    assert pd.isna(cap["step [-]"])
    assert (cap["q_mvar [Mvar]"], cap["max_step [-]"], cap["in_service"]) == (-3, 4, 1)
    supply = pd.read_csv(emt / "to_be_supplied.csv")
    got = supply[
        (supply["sheet"] == NET.SHEET) & supply["param"].isin(["q_mvar", "step"])
    ]
    assert list(zip(got["element"], got["param"])) == [
        *((u, "q_mvar") for u in units),
        ("CAP1", "step"),
    ]
    assert set(got["why"]) == {"the dispatch hour holds P and status only"}
    assert "dispatch hour holds P and status only" in (emt / "README.md").read_text()


def test_a_combined_cycle_plant_is_one_unit_here_and_two_machines_in_the_raw(tmp_path):
    from tests.gridspine.test_island_flow import spec
    from tests.gridspine.test_island_schema import genset

    _, b = bundle(
        tmp_path, spec(gen_island=genset() | {"prime_mover": "combined_cycle"})
    )
    inj = pd.read_csv(b.path / "emt" / NET.INJECTIONS_CSV).set_index("name")
    assert list(inj.index[inj["kind"] == "sgen"]) == ["BESS1", "PV1", "GEN1"]
    assert (inj.at["GEN1", "p_mw [MW]"], inj.at["GEN1", "sn_mva [MVA]"]) == (5.0, 12.5)
    raw = read_raw(next(b.path.glob("*.raw")))
    assert len(raw.tables["generator"]) == 5  # the grid, BESS1, PV1, GEN1 and GEN1_ST


def test_the_bundles_transformers_carry_the_vector_group_of_the_campus_windings(
    tmp_path,
):
    _, b = bundle(tmp_path)
    br = pd.read_csv(b.path / "emt" / NET.BRANCHES_CSV)
    assert list(br.loc[br["kind"] == "trafo", "vector_group"]) == ["Dyn11", "Dyn11"]
    supply = pd.read_csv(b.path / "emt" / "to_be_supplied.csv")
    assert "vector_group" not in set(supply.loc[supply["sheet"] == NET.SHEET, "param"])
    net, a, c = two_bus()  # and without windings it is empty and listed
    pp.create_transformer_from_parameters(
        net, a, c, 40.0, 130.0, 33.0, 0.5, 12.0, 0.0, 0.0, name="T1"
    )
    t = NET.network_tables(net)
    assert pd.isna(row(t.branches, "T1")["vector_group"])
    assert row(t.branches, "T1")["note"] == NET._TRAFO_NOTE
    assert [(g["element"], g["param"], g["why"]) for g in t.gaps] == [
        ("T1", "vector_group", NET._VG_WHY)
    ]


def test_injections_match_the_raw_of_the_same_bundle_unit_by_unit(tmp_path):
    """
    Each unit's P in injections.csv is its RAW generator's PG, keyed on unit id through
    the RAW's own machine identities (dyr_writer.machine_records), and loads on PL.
    """
    import copy
    import dataclasses

    from gridspine.handoff.campus_bundle import _split_combined_cycle
    from gridspine.handoff.dyr_writer import machine_records
    from gridspine.static.campus_flow import apply_hour
    from tests.gridspine.test_campus_bundle import rows

    camp, b = bundle(tmp_path)
    raw = read_raw(next(b.path.glob("*.raw")))
    hour = dataclasses.replace(camp, net=copy.deepcopy(camp.net))
    apply_hour(hour, rows())
    ids = {
        (num, str(mid).strip()): unit
        for unit, num, mid, *_ in machine_records(_split_combined_cycle(hour).net)
    }
    rg = raw.tables["generator"]
    pg = {
        ids[(i, str(m).strip())]: round(p, 6)
        for i, m, p in zip(rg["I"], rg["ID"], rg["PG"])
    }
    inj = pd.read_csv(b.path / "emt" / NET.INJECTIONS_CSV).set_index("name")
    units = inj[inj["kind"].isin(["gen", "sgen", "storage"])]
    assert len(units) == 3
    assert {u: round(p, 6) for u, p in units["p_mw [MW]"].items()} == {
        u: p for u, p in pg.items() if u in units.index
    }
    assert set(pg) - set(units.index) == set(inj.index[inj["kind"] == "ext_grid"])
    loads = inj[inj["kind"] == "load"]
    assert sorted(loads["p_mw [MW]"].round(6)) == sorted(
        raw.tables["load"]["PL"].round(6)
    )


def test_a_line_without_shunt_conductance_lists_it_never_zero():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    pp.create_line_from_parameters(net, a, c, 1.0, 0.1, 0.4, 10.0, 1.0, name="L1")
    net.line["g_us_per_km"] = float("nan")
    t = NET.network_tables(net)
    assert pd.isna(row(t.branches, "L1")["g_us [uS]"])
    assert {
        "sheet": NET.SHEET,
        "element": "L1",
        "param": "g_us",
        "why": NET._G_WHY,
    } in t.gaps


def test_an_element_on_an_unknown_bus_is_refused_by_name():
    net, a, b = two_bus()
    pp.create_sgen(net, b, p_mw=1.0, name="PV")
    net.sgen.loc[net.sgen.index[0], "bus"] = 99
    with pytest.raises(
        ContractError,
        match=r"a bus the network does not hold: \['sgen PV \(bus \[99\]\)'\]",
    ):
        NET.network_tables(net)


def test_a_switch_on_an_unknown_bus_is_refused_by_name():
    net, a, _ = two_bus()
    c = pp.create_bus(net, 130.0, name="C")
    pp.create_switch(net, a, c, et="b", name="S1")
    net.switch.loc[net.switch.index[0], "element"] = 77
    with pytest.raises(ContractError, match=r"switch S1 \(bus \[77\]\)"):
        NET.network_tables(net)


def test_a_net_without_an_unmodelled_table_reads_it_as_empty():
    net, a, b = two_bus()
    del net["svc"]
    NET.network_tables(net)  # no KeyError


def test_an_unnamed_element_is_named_by_table_and_index():
    net, a, b = two_bus()
    pp.create_sgen(net, b, p_mw=1.0)  # no name
    pp.create_sgen(net, b, p_mw=1.0, name="")  # empty name
    pp.create_sgen(net, b, p_mw=1.0, name="PV")
    net.sgen.at[net.sgen.index[0], "name"] = None
    pp.create_sgen(net, b, p_mw=1.0)
    net.sgen.at[net.sgen.index[3], "name"] = 7  # not text
    inj = NET.network_tables(net).injections
    assert list(inj["name"]) == ["G", "sgen 0", "sgen 1", "PV", "sgen 3"]
    assert list(inj["bus"]) == ["A", "B", "B", "B", "B"]


def test_read_manifest_accepts_a_pack_with_the_network_and_refuses_a_changed_network_file(
    tmp_path,
):
    from gridspine.readback.pack import read_manifest

    emt = pack(
        tmp_path, network=True
    ).path  # a battery pack: read_manifest needs battery.json
    assert NET.BRANCHES_CSV in read_manifest(emt)["files"]
    (emt / NET.BRANCHES_CSV).write_text("kind\n", encoding="utf-8")
    with pytest.raises(ContractError, match="network/branches.csv"):
        read_manifest(emt)


def test_a_setpoint_the_network_does_not_hold_is_listed_never_zero():
    net, a, b = two_bus()
    pp.create_sgen(net, b, p_mw=5.0, q_mvar=float("nan"), sn_mva=6.5, name="PV")
    t = NET.network_tables(net)
    assert pd.isna(row(t.injections, "PV")["q_mvar [Mvar]"])
    assert row(t.injections, "PV")["sn_mva [MVA]"] == 6.5
    assert {
        "sheet": NET.SHEET,
        "element": "PV",
        "param": "q_mvar",
        "why": NET._SETPOINT_WHY.format(what="q_mvar"),
    } in t.gaps


def test_an_out_of_service_unit_is_written_dead_and_listed():
    net, a, b = two_bus()
    pp.create_sgen(net, b, p_mw=5.0, name="PV", in_service=False)
    t = NET.network_tables(net)
    assert row(t.injections, "PV")["in_service"] == 0
    assert {"table": "sgen", "name": "PV", "why": NET._OOS} in t.excluded.to_dict(
        "records"
    )


# --- units, the pack, the fingerprint ------------------------------------------


def test_shunts_are_written_per_step_and_a_dead_one_is_listed():
    net, a, b = two_bus()
    pp.create_shunt(
        net, b, q_mvar=-2.5, p_mw=0.02, vn_kv=34.5, step=1, max_step=4, name="C1"
    )
    pp.create_shunt(net, b, q_mvar=-1.0, p_mw=0.0, name="C2", in_service=False)
    t = NET.network_tables(net)
    c1 = row(t.shunts, "C1")
    assert (
        c1["q_mvar [Mvar]"],
        c1["step [-]"],
        c1["max_step [-]"],
        c1["in_service"],
    ) == (-2.5, 1, 4, 1)
    assert (c1["p_mw [MW]"], c1["vn_kv [kV]"]) == (0.02, 34.5)
    assert row(t.shunts, "C2")["in_service"] == 0
    assert t.excluded.to_dict("records") == [
        {"table": "shunt", "name": "C2", "why": NET._OOS}
    ]


def test_every_numeric_network_column_carries_its_unit():
    t = NET.network_tables(build_campus(cap_spec()).net)
    text = {
        "kind",
        "name",
        "from_bus",
        "to_bus",
        "ckt",
        "in_service",
        "tap_side",
        "vector_group",
        "note",
        "number",
        "bus",
    }
    for frame in (t.buses, t.branches, t.injections, t.shunts):
        for c in frame.columns:
            assert c in text or re.fullmatch(r"\w+ \[[^\]]+\]", c), c


def test_the_bundle_writes_the_network_hashes_it_and_lists_its_gaps(tmp_path):
    _camp, b = bundle(tmp_path)
    emt = b.path / "emt"
    import json

    m = json.loads((emt / "manifest.json").read_text())
    for f in (
        NET.BUSES_CSV,
        NET.BRANCHES_CSV,
        NET.INJECTIONS_CSV,
        NET.SHUNTS_CSV,
        NET.EXCLUDED_CSV,
        NET.BUILDER,
    ):
        assert m["files"][f] == hashlib.sha256((emt / f).read_bytes()).hexdigest()
    supply = pd.read_csv(emt / "to_be_supplied.csv")
    assert set(supply.loc[supply["sheet"] == NET.SHEET, "param"]) == {
        "r0_ohm",
        "x0_ohm",
        "b0_us",
        "q_mvar",
    }
    assert NET.readme_note() in (emt / "README.md").read_text()
    assert "chain_fingerprint" not in m


#: sha256 of every file the standalone writer writes for test_emt_pack's base campus,
#: recorded on origin/master 3cf79487 (before DC 50 PR-1) by importing that worktree:
#: the standalone pack (no network asked) keeps its bytes. The Thevenin and case-schedule
#: files carry float results whose last digits differ between this machine and CI, so
#: they (and the manifest that hashes them) are pinned by name, and the manifest by
#: everything else it holds (STANDALONE_MANIFEST_SHA256).
MASTER_STANDALONE = {
    "README.md": "cc72edff9beef55232f1592caf3878c971ab756b3bac569c7651e780ae953c88",
    "RSCAD_NOTES.md": "be12376e26799425ed992cfa063df31874849a655a581168f6fe4b1aabf3c46f",
    "battery.json": "02d91f4e3ccfe325a38eba95a28501714f3c6786e3dab7dfb915282fb1d2924c",
    "cables.csv": "ab71639d60c2f1f9ef6c5e6b74022ebe8170a14a91269250f7b692ba53fb12bf",
    "converter_controls.csv": "8797bc6303d0b5942a4918294e06d01b3c34bf7aa22dbe26299edcbdec8fb700",
    "converters.csv": "4fc3d57d787c4591243d29cfbf4513cc137798feed4969a4b7a30dc12e2a971a",
    "earthing_transformers.csv": "c37f283c8998522b5f445ef65a77a0820cb8db13c1b7c9a8569053748f2cb051",
    "filters.csv": "dea3c8e1b304894569137c8b04bdeed1163c841bbab0b2a3c1d8076b3b0c885d",
    "gensets.csv": "262da92234ede9069dba2de9389dc83132741757c28093fedd0084c95f859226",
    "insulation.csv": "28545e4d1ba616b621789a96554cdf91a8d23e555a4dbb6134665d9b47a3e940",
    "plant_units.csv": "6b419a3a3a03dd4179da259cb635987dce13ae850f95e0d2335aad2d5e0da542",
    "protection_relays.csv": "8146034b47da26b89b6e1dc7b7417c18cec06ca47301fa815b86a56be9330cc5",
    "run_schedule.py": "dc11ff5a54e46ae94fcd14b8b71c015f1b9d6b3370143b6214b7e9738ae5ed9e",
    "thevenin_stages.csv": "d642ed3db0d5a016fb2baefaa2c16dad065ff0b31822d963696375fb67048a76",
    "to_be_supplied.csv": "78b6476e79483bea1f5ef2a521b0516f5278d247be674172d82ea55f04bff25a",
    "transformers.csv": "4c884604346c64d7008be9d76cb52a2d88a80e02173c8c98700c10b79eb2abef",
}
FLOAT_FILES = (
    "case_schedule.csv",
    "case_schedule.json",
    "thevenin_set.csv",
    "thevenin_set.json",
)
#: sha256 of master's manifest without data_hash and without the FLOAT_FILES hashes,
#: json.dumps(sort_keys=True), recorded on origin/master 3cf79487.
STANDALONE_MANIFEST_SHA256 = (
    "71651e4d04a6c7b6641efc515389f46813088508d90ec8c6a525fe34451235fe"
)


def test_the_standalone_pack_keeps_masters_bytes(tmp_path):
    import json

    p = pack(tmp_path)
    files = {f.relative_to(p.path).as_posix() for f in p.path.rglob("*") if f.is_file()}
    assert files == set(MASTER_STANDALONE) | set(FLOAT_FILES) | {"manifest.json"}
    got = {
        f: hashlib.sha256((p.path / f).read_bytes()).hexdigest()
        for f in MASTER_STANDALONE
    }
    assert got == MASTER_STANDALONE
    m = json.loads((p.path / "manifest.json").read_text())
    m.pop("data_hash")
    m["files"] = {k: v for k, v in m["files"].items() if k not in FLOAT_FILES}
    assert (
        hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()
        == STANDALONE_MANIFEST_SHA256
    )


CHAIN = "0123456789abcdef" * 4


def test_the_chain_record_is_cited_with_its_stage_only_when_given(tmp_path):
    p = pack(tmp_path / "a", chain_fingerprint=CHAIN, chain_stage="time_base")
    assert (p.manifest["chain_fingerprint"], p.manifest["chain_stage"]) == (
        CHAIN,
        "time_base",
    )
    text = (p.path / "README.md").read_text()
    assert "ties the pack to the project's time base record" in text
    assert "was not tied to a chain record" not in text
    plain = pack(tmp_path / "b")
    assert not {"chain_fingerprint", "chain_stage"} & set(plain.manifest)
    assert "study-chain" not in (plain.path / "README.md").read_text()


@pytest.mark.parametrize(
    "kw, why",
    [
        (dict(chain_fingerprint=CHAIN), "together, or neither"),
        (dict(chain_stage="planning"), "together, or neither"),
        *(
            (dict(chain_fingerprint=v, chain_stage="planning"), "is not 64 lower-case")
            for v in ("abc", "", CHAIN.upper(), CHAIN + "0", CHAIN + "\n", 5)
        ),
        *(
            (dict(chain_fingerprint=CHAIN, chain_stage=v), "is not a stage's name")
            for v in ("", "Planning", "planning ", "a__b", "plan\n", 3)
        ),
    ],
)
def test_a_chain_record_that_is_not_whole_is_refused_before_any_file(tmp_path, kw, why):
    with pytest.raises(ContractError, match=f"^EMT pack: .*{why}"):
        pack(tmp_path / "a", **kw)
    assert not list(tmp_path.rglob("*.csv"))


def test_the_bundle_passes_the_chain_record_and_its_readme_names_the_stage(tmp_path):
    import json

    from gridspine.handoff.emt_pack import bundle_emt_pack

    camp = build_campus(cap_spec())
    rows = pd.DataFrame({"unit_id": [], "p_mw": [], "status": []})
    bundle_emt_pack(
        tmp_path, camp, rows, chain_fingerprint=CHAIN, chain_stage="planning"
    )
    m = json.loads((tmp_path / "emt" / "manifest.json").read_text())
    assert (m["chain_fingerprint"], m["chain_stage"]) == (CHAIN, "planning")
    text = (tmp_path / "emt" / "README.md").read_text()
    assert NET.readme_note("planning") in text and "project's planning record" in text


def test_the_builder_stub_compiles_reads_only_pack_files_and_calls_only_cited_api():
    text = NET.builder_text()
    ast.parse(text)
    for f in re.findall(r"network/\w+\.csv", text):
        assert f in (
            NET.BUSES_CSV,
            NET.BRANCHES_CSV,
            NET.INJECTIONS_CSV,
            NET.SHUNTS_CSV,
        )
    cited = {
        "mhi.pscad.launch",
        "pscad.load",
        "pscad.project",
        "project.canvas",
        "canvas.create_component",
        "pscad.quit",
    }
    lines = text.splitlines()
    calls = 0
    for n, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        for call in re.findall(r"\b((?:mhi\.)?(?:pscad|project|canvas)\.\w+)\(", line):
            assert call in cited, call
            assert "https://www.pscad.com/webhelp-v5-al/reference/" in lines[n - 1], (
                line
            )
            calls += 1
    assert calls == len(cited)


def test_the_builder_leaves_a_blank_cell_unset_with_a_todo_never_zero(
    tmp_path, monkeypatch, capsys
):
    """Runs the stub's own row reader and _place on a blank Q (mhi.pscad is faked)."""
    import sys
    import types

    mhi = types.ModuleType("mhi")
    mhi.pscad = types.ModuleType("mhi.pscad")
    monkeypatch.setitem(sys.modules, "mhi", mhi)
    monkeypatch.setitem(sys.modules, "mhi.pscad", mhi.pscad)
    (tmp_path / "rows.csv").write_text(
        "kind,name,in_service,p_mw [MW],q_mvar [Mvar]\nsgen,PV1,1,10.0,\n"
    )
    stub = {"__name__": "stub", "__file__": str(tmp_path / NET.BUILDER)}
    exec(compile(NET.builder_text(), NET.BUILDER, "exec"), stub)  # noqa: S102
    (r,) = stub["_rows"]("rows.csv")
    stub["DEFN"]["sgen"] = "lib:unit"
    stub["KEYS"]["sgen"] = {"p_mw [MW]": "Pset", "q_mvar [Mvar]": "Qset"}
    placed = []
    canvas = types.SimpleNamespace(
        create_component=lambda defn, x, y, **kw: placed.append((defn, x, y, kw))
    )
    stub["_place"](canvas, "sgen", r, 2, 6)
    assert placed == [("lib:unit", 2, 6, {"Pset": "10.0"})]
    assert capsys.readouterr().out == (
        "TODO sgen PV1: q_mvar [Mvar] is blank, Qset left unset (see to_be_supplied.csv)\n"
    )
