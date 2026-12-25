# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
GC-01b: series capacitors in the campus description.

A ``series_capacitors`` entry is ``{from_bus, to_bus, xc_ohm}`` or the
compensation degree ``k`` with the ``line`` (a cable in series with it) it
compensates, Xc = k * X_line. It enters the net as a pandapower
``impedance`` of -Xc, is listed in ``Campus.series_capacitors``, and is
handed to GC-08's sub-synchronous scan as ``Campus.series_caps``.

The oracles are arithmetic: the per-unit impedance is -Xc / (Vn^2 / Sbase);
a series capacitor cancels part of the feeder's reactance, so the far bus's
voltage rises.
"""

import copy
import math

import numpy as np
import pandapower as pp
import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.schema.model_set import data_hash
from tests.gridspine.test_campus import campus_spec, t

# X of CB1: 0.11 ohm/km * 2 km.
X_CB1 = 0.22


def cap_spec(**cap):
    """
    ``campus_spec`` with MV1 -> SC1 -> MV1C -> CB1 -> MV2: the cable now
    starts at a dedicated bus, the capacitor in series with it.
    """
    spec = campus_spec()
    c = spec["campus"]
    c["buses"]["MV1C"] = {"vn_kv": 20.0}
    c["cables"]["CB1"]["from_bus"] = "MV1C"
    entry = {"from_bus": "MV1", "to_bus": "MV1C", "xc_ohm": t(0.1, "datasheet")}
    entry.update(cap)
    entry = {k: v for k, v in entry.items() if v is not None}
    c["series_capacitors"] = {"SC1": entry}
    return spec


def _refused(spec, match):
    with pytest.raises(ContractError, match=match):
        build_campus(spec)


# --- the build ---------------------------------------------------------------


def test_a_series_capacitor_is_a_negative_reactance_impedance_in_the_net():
    campus = build_campus(cap_spec())
    imp = campus.net.impedance
    assert list(imp["name"]) == ["SC1"]
    row = imp.iloc[0]
    # Zbase = 20 kV^2 / 1 MVA = 400 ohm; -0.1 / 400 = -0.00025 pu.
    assert row.xft_pu == pytest.approx(-0.00025, abs=1e-12)
    assert row.xtf_pu == pytest.approx(-0.00025, abs=1e-12)
    assert (row.rft_pu, row.rtf_pu, row.sn_mva) == (0.0, 0.0, 1.0)
    assert campus.net.bus.at[row.from_bus, "name"] == "MV1"
    assert campus.net.bus.at[row.to_bus, "name"] == "MV1C"


def test_the_table_lists_the_capacitor_with_its_tag_and_the_scan_form_uses_pandapower_buses():
    campus = build_campus(cap_spec())
    tab = campus.series_capacitors
    assert list(tab.index) == ["SC1"]
    assert tab.loc["SC1"].to_dict() == {
        "from_bus": "MV1",
        "to_bus": "MV1C",
        "xc_ohm": 0.1,
        "source": "datasheet",
        "protection": "bypassed",
        "pypsa_name": None,
    }
    bus = {n: i for i, n in campus.net.bus["name"].items()}
    assert campus.series_caps == [(bus["MV1"], bus["MV1C"], 0.1)]
    p = campus.params
    assert p[(p["element"] == "SC1") & (p["param"] == "xc_ohm")][
        ["value", "source"]
    ].values.tolist() == [[0.1, "datasheet"]]


def test_k_with_its_cable_gives_xc_as_k_times_the_cables_reactance_with_ks_tag():
    campus = build_campus(cap_spec(xc_ohm=None, k=t(0.4, "measured"), line="CB1"))
    row = campus.series_capacitors.loc["SC1"]
    assert row.xc_ohm == pytest.approx(0.4 * X_CB1, rel=1e-12)
    assert row.source == "measured"
    assert campus.net.impedance.iloc[0].xft_pu == pytest.approx(-0.088 / 400, rel=1e-12)


def test_k_reads_a_parallel_cables_combined_reactance():
    spec = cap_spec(xc_ohm=None, k=t(0.5), line="CB1")
    spec["campus"]["cables"]["CB1"]["parallel"] = 2
    assert build_campus(spec).series_capacitors.loc["SC1"].xc_ohm == pytest.approx(
        0.5 * X_CB1 / 2, rel=1e-12
    )


def test_the_capacitor_cancels_part_of_the_feeders_reactance_so_the_far_bus_sits_higher():
    def v_mv2(spec):
        campus = build_campus(spec)
        pp.runpp(campus.net)
        return float(
            campus.net.res_bus.loc[campus.net.bus["name"] == "MV2", "vm_pu"].iloc[0]
        )

    plain = v_mv2(campus_spec())
    with_cap = v_mv2(cap_spec(xc_ohm=t(0.1)))
    stronger = v_mv2(cap_spec(xc_ohm=t(0.2)))
    assert plain < with_cap < stronger


def test_a_campus_without_the_key_builds_unchanged():
    campus = build_campus(campus_spec())
    assert campus.series_capacitors.empty
    assert list(campus.series_capacitors.columns) == [
        "from_bus",
        "to_bus",
        "xc_ohm",
        "source",
        "protection",
        "pypsa_name",
    ]
    assert campus.series_caps == []
    assert campus.net.impedance.empty


def test_a_series_capacitors_pypsa_name_is_kept_in_its_table():
    caps = build_campus(cap_spec(pypsa_name="SC-north")).series_capacitors
    assert caps.loc["SC1", "pypsa_name"] == "SC-north"
    assert build_campus(cap_spec()).series_capacitors.loc["SC1", "pypsa_name"] is None


def test_protection_none_is_kept_and_the_default_is_bypassed():
    assert (
        build_campus(cap_spec(protection="none"))
        .series_capacitors.loc["SC1"]
        .protection
        == "none"
    )
    assert (
        build_campus(cap_spec(protection="bypassed"))
        .series_capacitors.loc["SC1"]
        .protection
        == "bypassed"
    )


# --- the freeze's data hash (S4) ---------------------------------------------

#: data_hash(campus_spec(), {}) on master before GC-01b (b34f80c3): the key's code
#: must not change the hash of a campus that does not use it.
PINNED_HASH = "ab1046752ec5787004fa70665a76b4782797ffbc42acc7a3092df2c3fc9457fb"


def test_the_freeze_hash_of_a_campus_without_capacitors_is_unchanged_and_one_with_them_differs():
    assert data_hash(campus_spec(), {}) == PINNED_HASH
    with_cap = data_hash(cap_spec(), {})
    assert with_cap != PINNED_HASH
    other = data_hash(cap_spec(xc_ohm=t(0.2, "datasheet")), {})
    assert other not in (with_cap, PINNED_HASH)


# --- refusals, each with its own reason --------------------------------------


def test_an_unknown_bus_is_refused_naming_the_field():
    _refused(
        cap_spec(to_bus="NOWHERE"),
        r"series_capacitors\.SC1\.to_bus: unknown bus 'NOWHERE'",
    )
    _refused(
        cap_spec(from_bus="NOWHERE"),
        r"series_capacitors\.SC1\.from_bus: unknown bus 'NOWHERE'",
    )


def test_buses_at_different_nominal_voltages_are_refused():
    _refused(
        cap_spec(from_bus="PCC"),
        r"series_capacitors\.SC1: connects buses of different nominal voltages",
    )


def test_the_same_bus_at_both_ends_is_refused():
    _refused(
        cap_spec(to_bus="MV1"),
        r"series_capacitors\.SC1: from_bus and to_bus are the same bus 'MV1'",
    )


def test_both_xc_and_k_are_refused():
    _refused(
        cap_spec(k=t(0.5), line="CB1"),
        r"series_capacitors\.SC1: give exactly one of xc_ohm and k",
    )


def test_neither_xc_nor_k_is_refused():
    _refused(
        cap_spec(xc_ohm=None),
        r"series_capacitors\.SC1: give exactly one of xc_ohm and k",
    )


@pytest.mark.parametrize(
    "k, match",
    [
        (1.0, r"series_capacitors\.SC1\.k must be in \(0, 1\), got 1\.0"),
        (1.5, r"series_capacitors\.SC1\.k must be in \(0, 1\), got 1\.5"),
        (0.0, r"series_capacitors\.SC1\.k must be positive, got 0"),
        (-0.2, r"series_capacitors\.SC1\.k must be positive, got -0\.2"),
    ],
)
def test_k_outside_zero_one_is_refused(k, match):
    _refused(cap_spec(xc_ohm=None, k=t(k), line="CB1"), match)


def test_k_without_a_line_is_refused():
    _refused(
        cap_spec(xc_ohm=None, k=t(0.5)),
        r"series_capacitors\.SC1\.line: a k entry needs the name of the cable",
    )


def test_a_line_that_is_not_a_cable_is_refused():
    _refused(
        cap_spec(xc_ohm=None, k=t(0.5), line="TR1"),
        r"series_capacitors\.SC1\.line: 'TR1' is not a cable of the campus",
    )


def test_a_cable_between_the_same_buses_would_sit_in_parallel_and_is_refused():
    spec = cap_spec(xc_ohm=None, k=t(0.5), line="CB2")
    spec["campus"]["cables"]["CB2"] = dict(
        spec["campus"]["cables"]["CB1"], from_bus="MV1", to_bus="MV1C"
    )
    _refused(
        spec,
        r"series_capacitors\.SC1\.line: cable 'CB2' \(\['MV1', 'MV1C'\]\) is not in series",
    )


def test_a_cable_sharing_no_bus_with_the_capacitor_is_refused():
    spec = cap_spec(xc_ohm=None, k=t(0.5), line="CB2")
    c = spec["campus"]
    c["buses"]["MV3"] = {"vn_kv": 20.0}
    c["cables"]["CB2"] = dict(c["cables"]["CB1"], from_bus="MV2", to_bus="MV3")
    _refused(
        spec,
        r"series_capacitors\.SC1\.line: cable 'CB2' \(\['MV2', 'MV3'\]\) is not in series",
    )


def test_a_line_with_an_xc_entry_is_refused():
    _refused(
        cap_spec(line="CB1"),
        r"series_capacitors\.SC1\.line: only a k entry names a line",
    )


@pytest.mark.parametrize("field", ["length_km", "x_ohm_per_km"])
def test_k_from_a_cable_missing_its_length_or_reactance_is_refused(field):
    spec = cap_spec(xc_ohm=None, k=t(0.5), line="CB1")
    del spec["campus"]["cables"]["CB1"][field]
    _refused(spec, rf"cables\.CB1: missing {field}")


@pytest.mark.parametrize(
    "value, match",
    [
        (0.0, r"series_capacitors\.SC1\.xc_ohm must be positive, got 0"),
        (-0.1, r"series_capacitors\.SC1\.xc_ohm must be positive, got -0\.1"),
        (float("nan"), r"series_capacitors\.SC1\.xc_ohm value must be a finite number"),
        (float("inf"), r"series_capacitors\.SC1\.xc_ohm value must be a finite number"),
    ],
)
def test_a_non_positive_or_non_finite_xc_is_refused(value, match):
    _refused(cap_spec(xc_ohm=t(value)), match)


@pytest.mark.parametrize(
    "cap, match",
    [
        (
            {"xc_ohm": 0.1},
            r"series_capacitors\.SC1\.xc_ohm must be a mapping with 'value' and 'source'",
        ),
        (
            {"xc_ohm": None, "k": 0.5, "line": "CB1"},
            r"series_capacitors\.SC1\.k must be a mapping with 'value' and 'source'",
        ),
    ],
)
def test_an_untagged_value_is_refused(cap, match):
    _refused(cap_spec(**cap), match)


def test_a_duplicate_name_is_refused():
    spec = cap_spec()
    spec["campus"]["series_capacitors"]["CB1"] = spec["campus"][
        "series_capacitors"
    ].pop("SC1")
    _refused(spec, r"campus: duplicate element name\(s\) \['CB1'\]")


def test_an_unknown_protection_or_field_is_refused():
    _refused(
        cap_spec(protection="mov"),
        r"series_capacitors\.SC1\.protection must be one of \['bypassed', 'none'\]",
    )
    _refused(cap_spec(r_ohm=t(0.01)), r"series_capacitors\.SC1: unknown field")


def test_a_block_that_is_not_a_mapping_is_refused():
    spec = cap_spec()
    spec["campus"]["series_capacitors"] = [spec["campus"]["series_capacitors"]["SC1"]]
    _refused(spec, r"campus\.series_capacitors must be a mapping, got list")


def test_a_bus_reachable_only_through_the_capacitor_is_connected():
    # MV1C and MV2 hang off the PCC only through SC1: without its edge the build refuses them as stranded.
    campus = build_campus(cap_spec())
    pp.runpp(campus.net)
    assert campus.net.converged


def test_the_input_spec_is_not_mutated():
    spec = cap_spec(xc_ohm=None, k=t(0.5), line="CB1")
    before = copy.deepcopy(spec)
    build_campus(spec)
    assert spec == before


# --- fault levels: a bypassed capacitor is neglected (S1, IEC 60909-0) -------

ALL_UNITS = ("BESS1", "PV1", "GEN1")


def _ik(campus, bus):
    from gridspine.static.campus_sc import campus_fault_levels

    fl = campus_fault_levels(campus, ALL_UNITS).set_index("bus")
    return float(fl.at[bus, "ikss_max_ka"]), float(fl.at[bus, "ikss_min_ka"])


def test_a_bypassed_capacitor_leaves_the_fault_levels_of_the_uncompensated_feeder():
    plain = build_campus(campus_spec())
    capped = build_campus(cap_spec(xc_ohm=t(0.2)))
    for bus in ("PCC", "MV1", "MV2"):
        assert _ik(capped, bus) == pytest.approx(_ik(plain, bus), abs=1e-6)
    # MV1C sits on MV1 once the capacitor is shorted.
    assert _ik(capped, "MV1C") == pytest.approx(_ik(plain, "MV1"), abs=1e-6)


def test_each_fault_level_row_says_a_bypassed_capacitor_assumes_its_bypass_conducts():
    from gridspine.static.campus_sc import campus_fault_levels

    note = (
        "series capacitor(s) ['SC1'] neglected: assumes the MOV or bypass conducts "
        "for every fault"
    )
    capped = campus_fault_levels(build_campus(cap_spec()), ALL_UNITS)
    assert capped["detail"].str.endswith(note).all()
    for spec in (campus_spec(), cap_spec(protection="none")):
        fl = campus_fault_levels(build_campus(spec), ALL_UNITS)
        assert not fl["detail"].str.contains("series capacitor").any()


def test_protection_none_keeps_the_capacitor_in_and_raises_the_far_fault_level():
    plain = build_campus(campus_spec())
    kept = build_campus(cap_spec(xc_ohm=t(0.2), protection="none"))
    ik_plain, ik_kept = _ik(plain, "MV2")[0], _ik(kept, "MV2")[0]
    # -jXc cancels part of the feeder's reactance: the fault current behind it rises.
    assert ik_kept > ik_plain + 1e-3


def test_bypass_for_faults_shorts_only_the_bypassed_capacitors_and_leaves_the_campus_net_alone():
    from gridspine.static import series_caps as SC

    spec = cap_spec()
    c = spec["campus"]
    c["buses"]["MV2C"] = {"vn_kv": 20.0}
    c["cables"]["CB2"] = dict(c["cables"]["CB1"], from_bus="MV2C", to_bus="MV2")
    c["series_capacitors"]["SC2"] = {
        "from_bus": "MV1",
        "to_bus": "MV2C",
        "xc_ohm": t(0.1),
        "protection": "none",
    }
    campus = build_campus(spec)
    work = SC.bypass_for_faults(copy.deepcopy(campus.net))
    imp = work.impedance.set_index("name")
    assert (bool(imp.at["SC1", "in_service"]), bool(imp.at["SC2", "in_service"])) == (
        False,
        True,
    )
    sw = work.switch
    assert list(sw["name"]) == ["SC1~bypass"]
    row = sw.iloc[0]
    bus = {n: i for i, n in work.bus["name"].items()}
    assert (row.bus, row.element, row.et, bool(row.closed)) == (
        bus["MV1"],
        bus["MV1C"],
        "b",
        True,
    )
    assert campus.net.impedance["in_service"].all() and campus.net.switch.empty


# --- walkers over lines and transformers take it (GC-01f); the tap graph follows it (S3)


def test_every_line_and_transformer_walker_takes_a_campus_with_a_series_capacitor(
    tmp_path,
):
    # GC-01f: every walker that refused a capacitor (GC-01b) now models it
    from gridspine.handoff.dgs_writer import write_dgs
    from gridspine.handoff.emt_pack import write_emt_pack
    from gridspine.handoff.seq_writer import write_seq
    from gridspine.producers.pypsa_nodal import to_pypsa

    campus = build_campus(cap_spec())
    # GC-01f slice 7: the EMT pack takes it (tests/gridspine/test_emt_series_caps.py)
    assert (
        "series_capacitors.csv"
        in write_emt_pack(tmp_path / "emt", campus).manifest["files"]
    )
    # GC-01f slice 5: the DGS writer takes it (tests/gridspine/test_dgs_series_caps.py)
    write_dgs(campus.net, tmp_path / "c.dgs")
    assert "\n$$ElmScap;" in (tmp_path / "c.dgs").read_text()
    # GC-01f: the sequence writer takes it (tests/gridspine/test_seq_writer_series_caps.py)
    write_seq(campus, tmp_path / "c.seq")
    assert "'1 ',0.0000000000,-0.0250000000," in (tmp_path / "c.seq").read_text()
    # GC-01f slice 6: the PyPSA export takes it (tests/gridspine/test_pypsa_series_caps.py)
    n = to_pypsa(campus.net, res_cf={u: [0.5] * 24 for u in campus.net.sgen["name"]})
    assert bool(n.lines.at["SC1", "series_cap"]) and n.lines.at["SC1", "x"] < 0


@pytest.mark.parametrize("what", ["bundle", "pack"])
def test_a_bundle_or_pack_with_a_capacitor_writes_every_file(tmp_path, what):
    # GC-01f: the .seq and (slice 7) the EMT pack take the capacitor, so no half export
    import json

    from gridspine.handoff.campus_bundle import export_campus_bundle
    from gridspine.handoff.psse_pack import SUBDIR, write_psse_pack
    from tests.gridspine.test_island_flow import rows

    campus = build_campus(cap_spec())
    if what == "bundle":
        out = export_campus_bundle(tmp_path, campus, rows(), "h18").path
        top = json.loads((out / "manifest.json").read_text())
        assert "manifest.json" in top["files"]
        assert all((out / f).is_file() for f in top["files"])
        emt = json.loads((out / "emt" / "manifest.json").read_text())
        assert top["emt_pack"] == {
            "manifest": "emt/manifest.json",
            "data_hash": emt["data_hash"],
        }
        assert "series_capacitors.csv" in emt["files"]
        pack = top["psse_pack"]
        out = out / SUBDIR
    else:
        out = tmp_path / "pack"
        pack = write_psse_pack(out, campus, "c", [], None)
    assert pack == json.loads((out / "manifest.json").read_text())
    assert "manifest.json" not in pack["files"]  # GC-27: it lists every file but itself
    assert all((out / f).is_file() for f in pack["files"])
    (seq,) = [f for f in pack["files"] if f.endswith(".seq")]
    text = (out / seq).read_text()
    # SC1 MV1 (2) -> MV1C (4): the capacitor '1' and its bypass '2'
    assert "\n2,4,'1 ',0.0000000000,-0.0250000000,0,0,0,0,0,0,0\n" in text
    assert "\n2,4,'2 ',0.0,1.0000E-08,0,0,0,0,0,0,0\n" in text


def test_island_hours_lists_an_assumed_series_capacitor_input():
    from gridspine.static.island_hours import assumed_inputs

    for cap, param in (
        (dict(xc_ohm=t(0.1, "assumed")), "xc_ohm"),
        (dict(xc_ohm=None, k=t(0.5, "assumed"), line="CB1"), "k"),
    ):
        campus = build_campus(cap_spec(**cap))
        for model in ("flow", "sc"):
            assert f"SC1.{param}" in assumed_inputs(campus, [], model)
    datasheet = build_campus(cap_spec())
    assert not any(a.startswith("SC1.") for a in assumed_inputs(datasheet, [], "flow"))


def test_the_walkers_still_take_a_campus_without_capacitors():
    from gridspine.static import island_sc as ISC
    from gridspine.static.loadflow import branch_keys

    campus = build_campus(campus_spec())
    assert len(branch_keys(campus.net)) == 3
    assert len(ISC._branches(campus.net, 1.0)) == 3


def test_the_tap_graph_reaches_the_buses_behind_the_capacitor():
    from gridspine.static import campus_taps as CT

    campus = build_campus(cap_spec())
    adj = CT._graph(campus.net)
    bus = {n: i for i, n in campus.net.bus["name"].items()}
    assert CT._reach(adj, bus["PCC"], set()) == set(bus.values())
    assert (bus["MV1C"], "impedance", 0) in adj[bus["MV1"]]


# --- GC-01's aggregation: refused inside a collector tree, kept elsewhere ------


def _plant_with_cap_in_collector():
    from tests.gridspine.test_aggregate import plant

    spec = plant()
    c = spec["campus"]
    # COL -> SC1 -> JC -> TRUNK -> J: every converter sits behind the capacitor.
    c["buses"]["JC"] = {"vn_kv": 33.0}
    c["cables"]["TRUNK"]["from_bus"] = "JC"
    c["series_capacitors"] = {
        "SC1": {"from_bus": "COL", "to_bus": "JC", "xc_ohm": t(0.5)}
    }
    return spec


def _plant_with_aux_feeder(cap_name):
    """
    ``plant()`` plus a second main transformer feeding AUX -> cap -> AUXC
    with a load: a tree without converters, which aggregation leaves alone.
    """
    from tests.gridspine.test_aggregate import plant

    spec = plant()
    c = spec["campus"]
    c["transformers"]["TRA"] = dict(c["transformers"]["TRM"], lv_bus="AUX")
    c["buses"]["AUX"] = {"vn_kv": 33.0}
    c["buses"]["AUXC"] = {"vn_kv": 33.0}
    c["units"]["AUXLD"] = {"kind": "load", "bus": "AUXC", "p_mw": t(1.0), "pf": t(0.95)}
    c["series_capacitors"] = {
        cap_name: {"from_bus": "AUX", "to_bus": "AUXC", "xc_ohm": t(0.5)}
    }
    return spec


def test_a_series_capacitor_inside_a_collector_tree_is_refused_by_name_before_the_walk_loses_its_far_side():
    from gridspine.ingest.aggregate import AggregationError, aggregate

    spec = _plant_with_cap_in_collector()
    build_campus(spec)  # a valid campus: only aggregation refuses it
    # Without following the capacitor the walk would find no converter and say so instead.
    with pytest.raises(
        AggregationError,
        match=r"series capacitor SC1 sits inside the collector behind COL \(COL-JC\)",
    ):
        aggregate(spec)


def test_a_series_capacitor_outside_every_collector_stays_in_the_aggregated_model():
    from gridspine.ingest.aggregate import aggregate

    agg = aggregate(_plant_with_aux_feeder("SCAUX"))
    assert (
        agg.spec["campus"]["series_capacitors"]
        == _plant_with_aux_feeder("SCAUX")["campus"]["series_capacitors"]
    )
    assert build_campus(agg.spec).series_capacitors.index.tolist() == ["SCAUX"]


def test_a_kept_series_capacitor_name_blocks_an_equivalent_of_the_same_name():
    from gridspine.ingest.aggregate import AggregationError, aggregate

    with pytest.raises(
        AggregationError,
        match=r"the equivalent name\(s\) \['EQ_MV'\] are already taken",
    ):
        aggregate(_plant_with_aux_feeder("EQ_MV"))


# --- GC-08's campus step scans from behind each capacitor (S7) ---------------
#
# Hand calculation on the test campus, everything in ohm at 20 kV (Zbase = 400 ohm on 1 MVA):
# * two 40 MVA 110/21 kV transformers, vk 12 %, vkr 0.4 %, at the nominal ratio:
#   zk = 0.12 / 40 = 0.003 pu, rk = 0.004 / 40 = 0.0001 pu, xk = sqrt(zk^2 - rk^2) = 0.0029983 pu;
#   two in parallel: 0.00149917 pu = 0.599667 ohm;
# * the grid (IEC 60909 c: 1.1 for max, 1.0 for min, at 110 kV):
#   max: 1.1 / 3000 / sqrt(1 + 0.1^2) = 3.64837e-4 pu = 0.145935 ohm;
#   min: 1.0 / 2000 / sqrt(1 + 0.12^2) = 4.96442e-4 pu = 0.198577 ohm.
# X_total(max) = 0.745602 ohm, X_total(min) = 0.798244 ohm; f_er = 50 * sqrt(Xc / X_total).
X_TOTAL = {"max": 0.745602, "min": 0.798244}


def _screens(tmp_path, monkeypatch, spec):
    from gridspine.drivers import campus_study as cs

    campus = build_campus(spec)
    monkeypatch.setattr(cs, "load_run_campus", lambda run_dir: campus)
    # no prepared run here to record it: this campus has no links that may be one connection
    monkeypatch.setattr(cs, "run_unstated", lambda run_dir: {})
    return cs.ssti_screens_campus(tmp_path)


def test_the_campus_step_finds_the_capacitors_resonance_from_its_far_side_bus(
    tmp_path, monkeypatch
):
    import math

    import pandas as pd

    from gridspine.drivers import campus_study as cs
    from gridspine.static import subsync_scan as ss

    out = _screens(tmp_path, monkeypatch, cap_spec(xc_ohm=t(0.5)))
    res = pd.read_csv(tmp_path / cs.SUBSYNC_RESONANCE_CSV)
    series = res[res["kind"] == ss.SERIES].set_index("case")
    assert set(series["bus"]) == {"MV1C"}
    for case, x_total in X_TOTAL.items():
        f_er = 50.0 * math.sqrt(0.5 / x_total)  # max 40.945 Hz, min 39.572 Hz
        assert series.at[case, "f_er_hz"] == pytest.approx(f_er, abs=ss.DF_HZ)
    assert out.subsync_verdict == "check"  # no torsional mode given
    scan = pd.read_csv(tmp_path / cs.SUBSYNC_SCAN_CSV)
    assert set(scan["bus"]) == {"PCC", "MV1C"}
    assert set(res[res["kind"] == ss.SSCI]["bus"]) == {"PCC", "MV1C"}


def test_a_capacitor_resonating_below_the_band_reads_clear_in_the_band_and_names_it(
    tmp_path, monkeypatch
):
    import pandas as pd

    from gridspine.drivers import campus_study as cs
    from gridspine.static import subsync_scan as ss

    # Xc = 0.005 ohm: f_er = 50 * sqrt(0.005 / 0.7456) = 4.1 Hz, below the 5 Hz edge.
    out = _screens(tmp_path, monkeypatch, cap_spec(xc_ohm=t(0.005)))
    res = pd.read_csv(tmp_path / cs.SUBSYNC_RESONANCE_CSV)
    series = res[res["kind"] == ss.SERIES]
    assert set(series["verdict"]) == {"clear"} and set(series["case"]) == {"max", "min"}
    assert set(series["note"]) == {
        "clear in the 5-45 Hz scan band: series capacitor(s) ['SC1'] scanned, "
        "no series resonance"
    }
    assert out.subsync_verdict == "clear"
    # scanned from behind the capacitor only, with the scan's own clearance and label
    assert set(series["bus"]) == {"MV1C"}
    ssci = res[res["kind"] == ss.SSCI].iloc[0]
    for col in ("clearance_hz", "assumed", "label"):
        assert set(series[col]) == {ssci[col]}


def test_without_a_capacitor_the_campus_step_still_reads_not_evaluated(
    tmp_path, monkeypatch
):
    import pandas as pd

    from gridspine.drivers import campus_study as cs

    out = _screens(tmp_path, monkeypatch, campus_spec())
    assert out.subsync_verdict == "not evaluated"
    assert set(pd.read_csv(tmp_path / cs.SUBSYNC_SCAN_CSV)["bus"]) == {"PCC"}


def test_with_two_capacitors_the_worst_row_decides(tmp_path, monkeypatch):
    from gridspine.static import subsync_scan as ss

    # SC1 resonates below the band (clear on its own); SC2, on a second feeder, inside it.
    spec = cap_spec(xc_ohm=t(0.005))
    c = spec["campus"]
    c["buses"]["MV3C"] = {"vn_kv": 20.0}
    c["buses"]["MV3"] = {"vn_kv": 20.0}
    c["cables"]["CB3"] = dict(c["cables"]["CB1"], from_bus="MV3C", to_bus="MV3")
    c["series_capacitors"]["SC2"] = {
        "from_bus": "MV1",
        "to_bus": "MV3C",
        "xc_ohm": t(0.5),
    }
    out = _screens(tmp_path, monkeypatch, spec)
    res = out.subsync.resonance
    series = res[res["kind"] == ss.SERIES]
    crossing = series[series["verdict"] != "clear"]
    assert set(crossing["bus"]) == {"MV3C"}  # only SC2 crosses inside the band
    # SC1's far side has no crossing: it reads clear, naming SC1 alone
    clear = series[series["verdict"] == "clear"]
    assert set(clear["bus"]) == {"MV1C"}
    assert clear["note"].str.contains(r"series capacitor\(s\) \['SC1'\] scanned").all()
    assert out.subsync_verdict == "check"


def test_a_capacitor_in_a_ring_has_no_far_side_and_is_refused(tmp_path, monkeypatch):
    # SC1 ties MV1 to MVB, each fed by its own transformer from the PCC: both ends sit one
    # branch from the PCC, so neither is behind the capacitor.
    spec = cap_spec(to_bus="MVB")
    c = spec["campus"]
    c["cables"]["CB1"]["from_bus"] = "MV1"
    del c["buses"]["MV1C"]
    c["buses"]["MVB"] = {"vn_kv": 20.0}
    c["transformers"]["TR3"] = dict(c["transformers"]["TR1"], lv_bus="MVB")
    with pytest.raises(
        ContractError,
        match=r"series capacitor SC1: both ends stay connected to the PCC without it "
        r"\(a ring through it\)",
    ):
        _screens(tmp_path, monkeypatch, spec)


def test_a_capacitor_in_a_ring_with_unequal_distances_is_refused_too(
    tmp_path, monkeypatch
):
    # MV1 -> SC1 -> MV1C as before, and MV1C also fed from the PCC by TR3 -> MVB -> CB3:
    # MV1 is one branch from the PCC and MV1C two, yet MV1C is not behind the capacitor.
    spec = cap_spec()
    c = spec["campus"]
    c["buses"]["MVB"] = {"vn_kv": 20.0}
    c["transformers"]["TR3"] = dict(c["transformers"]["TR1"], lv_bus="MVB")
    c["cables"]["CB3"] = dict(c["cables"]["CB1"], from_bus="MVB", to_bus="MV1C")
    with pytest.raises(
        ContractError, match=r"series capacitor SC1: both ends stay connected"
    ):
        _screens(tmp_path, monkeypatch, spec)


def test_the_harmonic_scan_carries_a_campus_series_capacitor():
    from gridspine.static import harmonic_scan as hs

    campus = build_campus(cap_spec())
    bus, cases, _ = hs.campus_cases(campus)
    from gridspine.static import series_caps as SC

    # one Xc for both scans: the harmonic scan's pu branch, back in ohm at its from bus, is the
    # campus's xc_ohm, which the sub-synchronous scan reads (Campus.series_caps)
    net = campus.net
    ((a, b, r, x, name),) = SC.series_branches(net)
    zbase = float(net.bus.at[a, "vn_kv"]) ** 2 / float(net.sn_mva)
    assert (name, r) == ("SC1", 0.0)
    assert -x * zbase == pytest.approx(
        campus.series_capacitors.at["SC1", "xc_ohm"], rel=1e-12
    )
    assert [(a, b, -x * zbase)] == [
        (fa, fb, pytest.approx(xc, rel=1e-12)) for fa, fb, xc in campus.series_caps
    ]
    with_cap = hs.impedance_scan(campus.net, bus, cases).scan
    plain = build_campus(campus_spec())  # the cable straight from MV1, no capacitor
    without = hs.impedance_scan(plain.net, *hs.campus_cases(plain)[:2]).scan
    assert not with_cap.empty and len(with_cap) == len(without)
    assert (with_cap["z_ohm"] - without["z_ohm"]).abs().max() > 1e-6


def test_a_line_that_is_not_a_name_is_refused():
    _refused(
        cap_spec(xc_ohm=None, k=t(0.5), line=5),
        r"series_capacitors\.SC1\.line: a k entry needs the name of the cable",
    )


def test_a_plain_impedance_without_the_marker_is_no_series_capacitor():
    from gridspine.static import series_caps as SC

    campus = build_campus(campus_spec())
    bus = {n: i for i, n in campus.net.bus["name"].items()}
    # island_flow's droop reactance is such an impedance
    pp.create_impedance(
        campus.net, bus["MV1"], bus["MV2"], rft_pu=0.0, xft_pu=0.1, sn_mva=1.0
    )
    assert SC.series_caps(campus.net).empty
    SC.refuse(campus.net, "anything")


def test_an_empty_series_capacitors_key_builds_and_aggregates_like_none():
    from gridspine.ingest.aggregate import aggregate
    from tests.gridspine.test_aggregate import plant

    spec = plant()
    spec["campus"]["series_capacitors"] = None
    assert build_campus(spec).series_capacitors.empty
    assert aggregate(spec).spec["campus"]["series_capacitors"] is None


def test_a_bad_hourly_status_is_printed_as_a_plain_number():
    import pandas as pd

    from gridspine.schema.campus import HOURLY_COLUMNS, validate_hourly

    row = {"unit_id": "PV1", "period": 0, "hour": 0, "status": 2, "p_mw": 0.0}
    df = pd.DataFrame([{c: row.get(c, 0.0) for c in HOURLY_COLUMNS}])
    with pytest.raises(ContractError, match=r"status must be 0 or 1, got \[2\]$"):
        validate_hourly(df)


def test_far_side_walks_a_closed_bus_bus_switch():
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import series_caps as SC

    campus = build_campus(cap_spec())
    net = campus.net
    bus = {n: i for i, n in net.bus["name"].items()}
    pcc, _, _ = hs.campus_cases(campus)
    # TR1 now feeds MVX, and only a closed coupler joins MVX to MV1 (the capacitor's near end)
    mvx = pp.create_bus(net, vn_kv=20.0, name="MVX")
    net.trafo.loc[net.trafo["lv_bus"] == bus["MV1"], "lv_bus"] = mvx
    pp.create_switch(net, mvx, bus["MV1"], et="b", closed=True)
    assert SC.far_side(net, pcc) == [("SC1", bus["MV1C"])]


# --- island fault solvers model the capacitor (GC-01f) -------------------------

GRID_UNITS = ("BESS1", "PV1")  # no genset online: the current-source solve


def _levels(campus, online, island=True):
    from gridspine.static import island_sc as ISC
    from gridspine.static import island_sc_seq as SEQ

    seq = SEQ.unbalanced_fault_levels(campus, online, island=island).set_index("bus")
    cols = [
        "ik3_max_ka",
        "ik3_min_ka",
        "ik2_max_ka",
        "ik2_min_ka",
        "ik1_max_ka",
        "ik1_min_ka",
    ]
    out = {b: [float(seq.at[b, c]) for c in cols] for b in seq.index}
    if island:
        isl = ISC.island_fault_levels(campus, online).set_index("bus")
        for b in out:
            out[b] += [float(isl.at[b, c]) for c in ("ikss_max_ka", "ikss_min_ka")]
    return out


@pytest.mark.parametrize(
    "online, island", [(ALL_UNITS, True), (GRID_UNITS, True), (ALL_UNITS, False)]
)
def test_a_bypassed_capacitor_is_a_short_in_the_island_fault_solvers(online, island):
    plain = _levels(build_campus(campus_spec()), online, island)
    capped = _levels(build_campus(cap_spec(xc_ohm=t(0.2))), online, island)
    for bus in ("PCC", "MV1", "MV2"):
        assert capped[bus] == pytest.approx(plain[bus], rel=1e-9, nan_ok=True)
    # MV1C sits on MV1 once the capacitor is shorted.
    assert capped["MV1C"] == pytest.approx(plain["MV1"], rel=1e-9, nan_ok=True)


def _compensated_cable_spec():
    """
    ``campus_spec`` with CB1's reactance cut by Xc = 0.1 ohm: the
    protection-none capacitor folded into the cable.
    """
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["x_ohm_per_km"] = t((X_CB1 - 0.1) / 2.0)
    return spec


@pytest.mark.parametrize(
    "online, island", [(ALL_UNITS, True), (GRID_UNITS, True), (ALL_UNITS, False)]
)
def test_a_protection_none_capacitor_adds_minus_j_xc_in_series(online, island):
    folded = _levels(build_campus(_compensated_cable_spec()), online, island)
    kept = _levels(build_campus(cap_spec(protection="none")), online, island)
    # positive and negative sequence (3- and 2-phase faults, and the island levels) see
    # cable + capacitor as the cable with X - Xc; the 1-phase fault does not (cable Z0)
    for bus in ("PCC", "MV1", "MV2"):
        assert kept[bus][:4] + kept[bus][6:] == pytest.approx(
            folded[bus][:4] + folded[bus][6:], rel=1e-6, abs=1e-12, nan_ok=True
        )


def test_the_capacitor_is_minus_j_xc_in_all_three_sequence_networks():
    from gridspine.static import island_sc_seq as SEQ

    campus = build_campus(cap_spec(protection="none"))
    sn = SEQ.sequence_net(campus, {}, island=False)
    a, b = sn.node["MV1"], sn.node["MV1C"]
    yb = 1.0 / complex(0.0, -0.1 / (20.0**2 / float(campus.net.sn_mva)))
    for y in (sn.y1, sn.y2, sn.y0):
        assert y[a, b] == pytest.approx(-yb, rel=1e-9)
    (br,) = [x for x in sn.branches if x.name == "SC1"]
    assert (br.kind, br.y1, br.y0) == (
        "series_cap",
        pytest.approx(yb),
        pytest.approx(yb),
    )
    # bypassed, it is a node: MV1 and MV1C share one, and no branch is listed
    sn = SEQ.sequence_net(build_campus(cap_spec()), {}, island=False)
    assert sn.node["MV1"] == sn.node["MV1C"] and len(sn.vn) == len(sn.buses) - 1
    assert "SC1" not in [x.name for x in sn.branches]


def test_a_protection_none_capacitor_carries_its_branch_current_and_a_bypassed_one_is_a_node():
    from gridspine.static import island_sc as ISC

    for protection, rows_sc1 in (("none", True), ("bypassed", False)):
        campus = build_campus(cap_spec(protection=protection))
        net = ISC.machine_net(campus, GRID_UNITS, island=True)
        bus = {n: i for i, n in net.bus["name"].items()}
        # 1 kA injected at MV2 all flows MV2 -> CB1 -> MV1C -> SC1 -> MV1 into a fault at MV1
        res = ISC.current_source_fault(net, bus["MV1"], {bus["MV2"]: 1.0})
        rows = res.branch.set_index("branch")
        assert float(rows.at["CB1", "i_ka"]) == pytest.approx(1.0, rel=1e-9)
        assert ("SC1" in rows.index) is rows_sc1
        if rows_sc1:
            assert rows.at["SC1", "kind"] == "series_cap"
            assert float(rows.at["SC1", "i_ka"]) == pytest.approx(1.0, rel=1e-9)
        # a fault at MV1C is the fault at MV1 when the capacitor is shorted
        far = ISC.current_source_fault(net, bus["MV1C"], {bus["MV2"]: 1.0})
        assert far.ik_ka == pytest.approx(1.0, rel=1e-9)


def test_fault_branches_shorts_a_bypassed_capacitor_and_leaves_a_switched_out_one_open():
    from gridspine.static import series_caps as SC

    campus = build_campus(cap_spec(protection="none"))
    net = copy.deepcopy(campus.net)
    bus = {n: i for i, n in net.bus["name"].items()}
    ((name, a, b, z),) = SC.fault_branches(net, 1.0)
    assert (name, a, b) == ("SC1", bus["MV1"], bus["MV1C"])
    assert z == pytest.approx(complex(0.0, -0.1 / 20.0**2))
    net.impedance["in_service"] = False
    assert SC.fault_branches(net, 1.0) == []
    for net in (
        build_campus(cap_spec()).net,
        SC.bypass_for_faults(copy.deepcopy(build_campus(cap_spec()).net)),
    ):
        assert SC.fault_branches(net, 1.0) == [("SC1", bus["MV1"], bus["MV1C"], None)]
        assert SC.fused(SC.fault_branches(net, 1.0)) == {
            bus["MV1"]: bus["MV1"],
            bus["MV1C"]: bus["MV1"],
        }


def test_fused_joins_a_chain_of_shorts_onto_its_smallest_bus():
    from gridspine.static import series_caps as SC

    shorts = [("A", 5, 3, None), ("B", 3, 7, None), ("C", 9, 8, 1j), ("D", 8, 7, None)]
    assert SC.fused(shorts) == {3: 3, 5: 3, 7: 3, 8: 3}


def test_the_inverter_only_two_phase_case_stays_not_determinable_with_a_bypassed_capacitor():
    from gridspine.static import island_sc_seq as SEQ

    for spec in (campus_spec(), cap_spec()):
        fl = SEQ.unbalanced_fault_levels(build_campus(spec), GRID_UNITS).set_index(
            "bus"
        )
        assert math.isnan(float(fl.at["MV1", "ik2_max_ka"]))


def test_both_buses_of_a_fused_pair_get_identical_rows_in_every_report():
    from gridspine.static import island_sc as ISC
    from gridspine.static import island_sc_seq as SEQ

    campus = build_campus(cap_spec())
    for online in (ALL_UNITS, GRID_UNITS):
        for frame in (
            SEQ.unbalanced_fault_levels(campus, online),
            SEQ.unbalanced_fault_levels(campus, online, island=False),
            ISC.island_fault_levels(campus, online),
            SEQ.earth_reference(campus, online),
        ):
            rows = frame.set_index("bus")
            pd.testing.assert_series_equal(
                rows.loc["MV1"], rows.loc["MV1C"], check_names=False
            )


def test_fused_closes_a_ring_of_shorts_and_a_short_onto_itself():
    from gridspine.static import series_caps as SC

    ring = [("A", 4, 2, None), ("B", 2, 3, None), ("C", 3, 4, None), ("D", 2, 2, None)]
    assert SC.fused(ring) == {2: 2, 3: 2, 4: 2}


def test_a_switched_out_capacitor_is_shorted_by_any_closed_switch_across_it_and_open_without_one():
    from gridspine.static import series_caps as SC

    net = SC.bypass_for_faults(copy.deepcopy(build_campus(cap_spec()).net))
    bus = {n: i for i, n in net.bus["name"].items()}
    net.switch["name"] = "whatever"  # found by topology, not name
    assert SC.fault_branches(net, 1.0) == [("SC1", bus["MV1"], bus["MV1C"], None)]
    net.switch.at[net.switch.index[0], "element"] = bus[
        "MV2"
    ]  # across other buses: not a bypass
    assert SC.fault_branches(net, 1.0) == []
    net.switch.at[net.switch.index[0], "element"] = bus["MV1C"]
    net.switch["closed"] = False
    assert SC.fault_branches(net, 1.0) == []


def _with_net(campus, net):
    out = copy.deepcopy(campus)
    out.net = net
    return out


def test_an_open_capacitor_leaves_the_far_side_on_its_own_sources_without_a_crash():
    from gridspine.static import island_sc_seq as SEQ

    campus = build_campus(cap_spec())
    net = copy.deepcopy(campus.net)
    net.impedance["in_service"] = False
    opened = SEQ.unbalanced_fault_levels(
        _with_net(campus, net), ALL_UNITS, island=False
    ).set_index("bus")
    shorted = SEQ.unbalanced_fault_levels(campus, ALL_UNITS, island=False).set_index(
        "bus"
    )
    # MV1C and MV2 keep only GEN1: their 3-phase level drops, and MV1's loses GEN1's share
    for bus in ("MV1C", "MV2", "MV1"):
        assert (
            0.0
            < float(opened.at[bus, "ik3_max_ka"])
            < float(shorted.at[bus, "ik3_max_ka"])
        )
    assert float(opened.at["MV1C", "ik3_max_ka"]) == pytest.approx(
        float(opened.at["MV2", "ik3_max_ka"]), rel=0.05
    )


def test_a_net_bypassed_beforehand_gives_the_same_levels_shorted_once():
    from gridspine.static import island_sc_seq as SEQ
    from gridspine.static import series_caps as SC

    campus = build_campus(cap_spec())
    pre = _with_net(campus, SC.bypass_for_faults(copy.deepcopy(campus.net)))
    for island in (True, False):
        pd.testing.assert_frame_equal(
            SEQ.unbalanced_fault_levels(pre, ALL_UNITS, island=island),
            SEQ.unbalanced_fault_levels(campus, ALL_UNITS, island=island),
        )


def test_a_capacitor_cancelling_the_reactance_in_front_of_a_bus_is_refused_as_series_resonance():
    from gridspine.static import island_sc as ISC
    from gridspine.static import island_sc_seq as SEQ

    # MV2's positive-sequence Thevenin reactance, grid-connected, with the capacitor shorted:
    # about 1.03 ohm (0.86 ohm zero-sequence)
    near = build_campus(cap_spec(xc_ohm=t(1.0), protection="none"))
    with pytest.raises(
        ContractError,
        match=r"series capacitor\(s\) \['SC1'\] cancel .* bus MV.*series resonance",
    ):
        SEQ.unbalanced_fault_levels(near, ALL_UNITS, island=False)
    # islanded, MV1 sees GEN1 behind the cable and the capacitor: about 5.06 ohm shorted
    with pytest.raises(ContractError, match="series resonance"):
        ISC.island_fault_levels(
            build_campus(cap_spec(xc_ohm=t(4.5), protection="none")), ALL_UNITS
        )
    with pytest.raises(ContractError, match="series resonance"):
        ISC.island_fault_levels(
            build_campus(_unearthed(cap_spec(xc_ohm=t(4.5), protection="none"))),
            ALL_UNITS,
        )
    # 0.3 ohm of 0.64 or more leaves over half the reactance, above the floor: judged
    small = build_campus(cap_spec(xc_ohm=t(0.3), protection="none"))
    SEQ.unbalanced_fault_levels(small, ALL_UNITS, island=False)
    ISC.island_fault_levels(small, ALL_UNITS)


def _unearthed(spec):
    """``spec`` with both transformers Dd0: MV1 has no zero-sequence earth."""
    for tr in spec["campus"]["transformers"].values():
        tr["vector_group"] = "Dd0"
    return spec


@pytest.mark.parametrize("seq", ["positive", "zero"])
def test_the_resonance_floor_is_a_fifth_of_the_reactance_with_the_capacitor_shorted(
    seq,
):
    import numpy as np

    from gridspine.static import island_sc_seq as SEQ

    # grid only: the feeder is radial, so MV1C sees X(MV1) - Xc and the floor binds there. X0 at
    # MV1 is below X1, so the zero sequence binds; with Dd0 transformers it has no earth and the
    # positive sequence binds.
    shape = _unearthed if seq == "positive" else (lambda spec: spec)
    sn = SEQ.sequence_net(build_campus(shape(campus_spec())), {}, island=False)
    k = sn.node["MV1"]
    y = sn.y1 if seq == "positive" else sn.y0
    x_mv1 = float(np.linalg.inv(y)[k, k].imag) * 20.0**2 / sn.sbase
    for share, refused in (
        (0.79, False),
        (0.81, True),
    ):  # X left: 0.21 and 0.19 of X(MV1)
        campus = build_campus(
            shape(cap_spec(xc_ohm=t(share * x_mv1), protection="none"))
        )
        if refused:
            with pytest.raises(
                ContractError,
                match=rf"{seq}-sequence reactance in front of bus MV1C .*series resonance",
            ):
                SEQ.sequence_net(campus, {}, island=False)
        else:
            SEQ.sequence_net(campus, {}, island=False)


def test_an_inverter_only_island_is_not_judged_for_series_resonance():
    from gridspine.static import island_sc as ISC
    from gridspine.static import island_sc_seq as SEQ

    # 4.5 ohm resonates with GEN1 online (see above); without a machine there is no source impedance
    campus = build_campus(cap_spec(xc_ohm=t(4.5), protection="none"))
    SEQ.unbalanced_fault_levels(campus, GRID_UNITS)
    ISC.island_fault_levels(campus, GRID_UNITS)


@pytest.mark.parametrize(
    "column, value, match",
    [
        ("xft_pu", float("nan"), "non-finite"),
        ("xtf_pu", -0.5, "not symmetric"),
        ("xft_pu", 0.0, r"x < 0 and r >= 0"),
        ("rft_pu", -0.01, r"x < 0 and r >= 0"),
        ("sn_mva", 0.0, "sn_mva > 0"),
    ],
)
def test_fault_branches_refuses_a_bad_row_naming_it(column, value, match):
    from gridspine.static import series_caps as SC

    net = copy.deepcopy(build_campus(cap_spec(protection="none")).net)
    if column in ("xft_pu", "rft_pu"):  # keep it symmetric
        net.impedance[column.replace("ft", "tf")] = value
    net.impedance[column] = value
    with pytest.raises(
        ContractError, match=rf"island fault levels: series capacitor SC1 .*{match}"
    ):
        SC.fault_branches(net, 1.0, "island fault levels")


def test_fault_branches_refuses_buses_of_different_voltages_and_scales_to_sbase():
    from gridspine.static import series_caps as SC

    net = copy.deepcopy(build_campus(cap_spec(protection="none")).net)
    ((_, _, _, z1),) = SC.fault_branches(net, 1.0)
    ((_, _, _, z10),) = SC.fault_branches(net, 10.0)
    assert z10 == pytest.approx(10.0 * z1)
    net.bus.loc[net.bus["name"] == "MV1C", "vn_kv"] = 10.0
    with pytest.raises(ContractError, match="different voltages"):
        SC.fault_branches(net, 1.0)


def test_a_solver_bypass_in_a_ring_is_one_node():
    from gridspine.static import island_sc as ISC
    from gridspine.static import island_sc_seq as SEQ

    # SC1 shorts MV1-MV1C; a second bypassed capacitor MV1C-MV2 next to CB1 closes the ring
    spec = cap_spec()
    spec["campus"]["series_capacitors"]["SC2"] = {
        "from_bus": "MV1C",
        "to_bus": "MV2",
        "xc_ohm": t(0.1),
    }
    campus = build_campus(spec)
    sn = SEQ.sequence_net(campus, {}, island=False)
    assert sn.node["MV1"] == sn.node["MV1C"] == sn.node["MV2"]
    levels = SEQ.unbalanced_fault_levels(campus, ALL_UNITS, island=False).set_index(
        "bus"
    )
    pd.testing.assert_series_equal(
        levels.loc["MV1"], levels.loc["MV2"], check_names=False
    )
    net = ISC.machine_net(campus, GRID_UNITS, island=True)
    bus = {n: i for i, n in net.bus["name"].items()}
    res = ISC.current_source_fault(net, bus["MV2"], {bus["MV1"]: 1.0})
    assert res.ik_ka == pytest.approx(1.0, rel=1e-12)
    # CB1 runs inside the fused node: it carries nothing, and no capacitor has a row
    rows = res.branch.set_index("branch")
    assert float(rows.at["CB1", "i_ka"]) == 0.0
    assert not {"SC1", "SC2"} & set(rows.index)


# --- branch keys, N-1 = bypass (GC-01f slice 2a) -----------------------------


def _mark(net, protection="none"):
    net.impedance["series_cap"] = True
    net.impedance["protection"] = protection
    return net


def test_branch_keys_put_the_capacitors_after_the_transformers_on_the_line_counter():
    net = pp.create_empty_network(sn_mva=100)
    b = {
        k: pp.create_bus(net, 110 if k == "A" else 20, name=k)
        for k in ("A", "B", "C", "D")
    }
    lt = dict(r_ohm_per_km=0.1, x_ohm_per_km=0.3, c_nf_per_km=0, max_i_ka=1.0)
    pp.create_line_from_parameters(net, b["B"], b["C"], 1.0, **lt)
    pp.create_line_from_parameters(net, b["C"], b["D"], 1.0, **lt)
    pp.create_transformer_from_parameters(
        net,
        b["A"],
        b["B"],
        sn_mva=40,
        vn_hv_kv=110,
        vn_lv_kv=20,
        vk_percent=12,
        vkr_percent=0.4,
        pfe_kw=0,
        i0_percent=0,
    )
    pp.create_impedance(
        net, b["C"], b["B"], rft_pu=0.0, xft_pu=-0.05, sn_mva=100, name="SCa"
    )
    pp.create_impedance(
        net, b["D"], b["C"], rft_pu=0.0, xft_pu=-0.05, sn_mva=100, name="SCb"
    )
    _mark(net)
    from gridspine.static.loadflow import branch_keys

    got = [tuple(r) for r in branch_keys(net).itertuples(index=False)]
    assert got == [
        ("B", "C", "1", "line", 0),
        ("C", "D", "1", "line", 1),
        ("A", "B", "1", "trafo", 0),
        ("C", "B", "2", "series_cap", 0),
        ("D", "C", "2", "series_cap", 1),
    ]


def test_bypass_is_idempotent_and_refuses_an_unmarked_impedance():
    from gridspine.static import series_caps as SC

    net = SC.bypass_for_faults(copy.deepcopy(build_campus(cap_spec()).net))
    i = net.impedance.index[0]
    SC.bypass(net, i)
    assert len(net.switch) == 1 and not bool(net.impedance.at[i, "in_service"])
    fresh = copy.deepcopy(build_campus(cap_spec(protection="none")).net)
    SC.bypass(fresh, i)
    bus = {n: k for k, n in fresh.bus["name"].items()}
    row = fresh.switch.iloc[0]
    assert (
        len(fresh.switch),
        row.bus,
        row.element,
        row.et,
        bool(row.closed),
        row["name"],
    ) == (
        1,
        bus["MV1"],
        bus["MV1C"],
        "b",
        True,
        "SC1~bypass",
    )
    fresh.impedance["series_cap"] = False
    with pytest.raises(ContractError, match="not a series capacitor"):
        SC.bypass(fresh, i)


def test_an_in_service_capacitor_with_a_closed_switch_across_it_is_shorted():
    from gridspine.static import harmonic_scan as HS
    from gridspine.static import island_sc_seq as SEQ
    from gridspine.static import series_caps as SC

    campus = build_campus(cap_spec(protection="none"))
    net = copy.deepcopy(campus.net)
    bus = {n: k for k, n in net.bus["name"].items()}
    pp.create_switch(net, bus["MV1C"], bus["MV1"], et="b", closed=True, name="coupler")
    assert SC.fault_branches(net, 1.0) == [("SC1", bus["MV1"], bus["MV1C"], None)]
    # the fault solvers: the same levels as the capacitor bypassed
    coupled = _with_net(campus, net)
    pd.testing.assert_frame_equal(
        SEQ.unbalanced_fault_levels(coupled, ALL_UNITS, island=False),
        SEQ.unbalanced_fault_levels(build_campus(cap_spec()), ALL_UNITS, island=False),
    )
    # the harmonic scan walks no switch: refused by name
    with pytest.raises(
        ContractError, match=r"\['SC1'\] have a closed bus-bus switch across them"
    ):
        HS.impedance_scan(net, bus["MV2"], {"max": (1000.0, 0.05)})


def _planning_net():
    from tests.gridspine.test_planning_criteria import _net

    net = _net()
    cb = pp.create_bus(net, 110, name="BUS_CB")
    net.line.at[3, "from_bus"] = cb  # C -> SC1 -> CB -> line -> B
    c = int(net.bus.index[net.bus["name"] == "BUS_C"][0])
    pp.create_impedance(net, c, cb, rft_pu=0.0, xft_pu=-0.05, sn_mva=100, name="SC1")
    return _mark(net), c, cb


def test_a_capacitors_planning_n1_is_its_bypass_built_by_hand():
    from gridspine.static import contingency_set as CS
    from tests.gridspine.test_planning_criteria import _screen

    net, c, cb = _planning_net()
    cset = CS.branch_contingencies(net)
    cap = cset[cset["element_type"] == "series_cap"].reset_index(drop=True)
    assert list(cap["contingency_id"]) == ["BUS_C-BUS_CB-1"]
    res, _ = _screen(net, cap)

    # expected: the capacitor shorted by a switch built by hand (pandapower fuses its buses)
    shorted = copy.deepcopy(net)
    pp.create_switch(shorted, c, cb, et="b", closed=True, name="by hand")
    expected, _ = _screen(shorted, cap)
    pd.testing.assert_frame_equal(res, expected)
    hand = copy.deepcopy(net)
    hand.impedance.at[0, "in_service"] = False
    pp.create_switch(hand, c, cb, et="b", closed=True, name="by hand")
    pp.runpp(hand)
    live = hand.bus.index[hand.bus["in_service"].astype(bool)]
    assert float(res.at[0, "stage2_min_vm_pu"]) == pytest.approx(
        float(hand.res_bus.loc[live, "vm_pu"].min()), abs=1e-9
    )
    # opening it instead would be another case
    opened = copy.deepcopy(net)
    opened.impedance.at[0, "in_service"] = False
    pp.runpp(opened)
    assert float(opened.res_bus["vm_pu"].min()) != pytest.approx(
        float(hand.res_bus.loc[live, "vm_pu"].min()), abs=1e-6
    )
    assert len(net.switch) == 0 and bool(
        net.impedance.at[0, "in_service"]
    )  # caller's net untouched


def test_the_load_flow_branch_frame_carries_the_capacitor_with_no_loading():
    from gridspine.static.loadflow import _branch_flow

    net, _, _ = _planning_net()
    pp.runpp(net)
    rows = _branch_flow(net).set_index(["from_bus", "to_bus", "ckt"])
    row = rows.loc[("BUS_C", "BUS_CB", "1")]
    assert float(row["p_from_mw"]) == pytest.approx(
        float(net.res_impedance.at[0, "p_from_mw"])
    )
    assert math.isnan(float(row["loading_percent"]))


@pytest.mark.parametrize("protection, changes", [("bypassed", False), ("none", True)])
def test_a_strength_n1_of_a_capacitor_is_a_no_op_once_bypassed_for_faults(
    protection, changes
):
    from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
    from gridspine.static import strength_outages as SO
    from tests.gridspine.test_strength_study import (
        HOUR,
        _hour_tables,
        load_unit_templates,
    )

    net = load_case39_res()
    bus = {n: k for k, n in net.bus["name"].items()}
    k = int(
        net.line.index[
            (net.line["from_bus"] == bus["BUS_04"])
            & (net.line["to_bus"] == bus["BUS_05"])
        ][0]
    )
    cx = pp.create_bus(net, vn_kv=float(net.bus.at[bus["BUS_04"], "vn_kv"]), name="CX")
    net.line.at[k, "from_bus"] = cx
    pp.create_impedance(
        net, bus["BUS_04"], cx, rft_pu=0.0, xft_pu=-0.005, sn_mva=100, name="SC1"
    )
    _mark(net, protection)
    reg = registry_from_net(net)
    d, l = _hour_tables(net, reg)
    seen = {}
    real = SO._solve

    def spy(work, bus_idx, buses, what):
        seen[what] = len(work.switch)
        return real(work, bus_idx, buses, what)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(SO, "_solve", spy)
        out = SO.outage_fault_levels(
            net, d, l, HOUR, reg, load_unit_templates(), ["BUS_05"], cap=100
        )
    cid = "BUS_04-CX-1"
    assert seen[f"outage {cid}"] == 1  # one bypass switch: shorted once, never twice
    # the prescreen ranks lines and transformers only: a capacitor's N-1 is solved past it
    few = SO.outage_fault_levels(
        net, d, l, HOUR, reg, load_unit_templates(), ["BUS_05"], cap=1
    )
    assert cid in few.outages.index and len(few.outages) == 2
    if protection == "none":
        from gridspine.static.contingency_set import branch_contingencies

        # exactly as many lines and transformers as the cap: all solved, the capacitor not counted
        n_branches = int(
            (branch_contingencies(net)["element_type"] != "series_cap").sum()
        )
        full = SO.outage_fault_levels(
            net, d, l, HOUR, reg, load_unit_templates(), ["BUS_05"], cap=n_branches
        )
        assert full.method == SO.FULL_N1 and len(full.outages) == n_branches + 1
    moved = abs(float(out.outages.at[cid, "BUS_05"]) - float(out.intact["BUS_05"]))
    assert (moved > 1e-6 * float(out.intact["BUS_05"])) is changes


# ---------------------------------------------------------------------------
# GC-01f slice 2b: the lightsim2grid screens (GK A2 conditions L1-L4)
# ---------------------------------------------------------------------------


def _ls_net():
    """
    The planning net with its capacitor SC1, base case solved. Its shunt is
    at step 1: lightsim2grid 0.10.1 ignores the shunt step, fixed on its own
    (.scratch/grid-compliance/issues/01j-lightsim-shunt-step.md, GK A2 Q2 ruling);
    these tests pin the capacitor path, not that.
    """
    net, c, cb = _planning_net()
    net.shunt.at[0, "step"] = 1
    pp.runpp(net)
    return net, c, cb


def _hand_bypassed(net, c, cb):
    """SC1 bypassed by hand: impedance out, a closed switch joining its buses."""
    hand = copy.deepcopy(net)
    hand.impedance.at[0, "in_service"] = False
    pp.create_switch(hand, c, cb, et="b", closed=True, name="by hand")
    return hand


def _row_of(net, outage=None, **pf):
    """
    (converged, islanded, loading, vm) of a pandapower run, as the screen returns it.

    ``pf`` goes to ``runpp`` (a tight ``tolerance_mva`` for a lightsim reference).
    """
    from gridspine.static.contingency import solved_loading_pct

    work = copy.deepcopy(net)
    if outage is not None:
        table, idx = outage
        work[table].at[idx, "in_service"] = False
    pp.runpp(work, **pf)
    ld = solved_loading_pct(work)
    return True, False, ld, work.res_bus["vm_pu"].to_numpy(dtype=float)


def _same_row(got, want, tol):
    assert got[:2] == want[:2]
    assert len(got[2]) == len(want[2]) and len(got[3]) == len(want[3])
    assert list(got[2]) == pytest.approx(list(want[2]), abs=tol)
    assert list(got[3]) == pytest.approx(list(want[3]), abs=tol)


def test_ls2g_order_maps_the_keys_onto_lines_caps_then_trafos():
    from gridspine.static import contingency as CON

    n = pp.create_empty_network(sn_mva=100)
    b = [pp.create_bus(n, 110, name=f"B{i}") for i in range(4)]
    lv = pp.create_bus(n, 20, name="LV")
    pp.create_ext_grid(n, b[0])
    lt = dict(r_ohm_per_km=0.05, x_ohm_per_km=0.4, c_nf_per_km=10, max_i_ka=1)
    pp.create_line_from_parameters(n, b[0], b[1], 10, **lt)
    pp.create_line_from_parameters(n, b[1], b[2], 10, **lt)
    pp.create_transformer_from_parameters(
        n,
        b[2],
        lv,
        sn_mva=40,
        vn_hv_kv=110,
        vn_lv_kv=20,
        vkr_percent=0.5,
        vk_percent=12,
        pfe_kw=0,
        i0_percent=0,
    )
    pp.create_impedance(n, b[3], b[2], rft_pu=0.0, xft_pu=-0.05, sn_mva=100, name="SCX")
    pp.create_impedance(
        n,
        b[0],
        b[3],
        rft_pu=0.0,
        xft_pu=-0.04,
        sn_mva=100,
        name="SCY",
        in_service=False,
    )
    _mark(n)
    # keys: L0 L1 T0 SCX SCY; lightsim: L0 L1 SCX SCY T0 (a dead capacitor keeps its id)
    assert list(CON.ls2g_order(n)) == [0, 1, 4, 2, 3]
    gm = CON.gridmodel_for(n)
    assert len(gm.get_lines()) == 4 and len(gm.get_trafos()) == 1


def test_lightsim_base_flows_with_a_capacitor_match_pandapower():
    from gridspine.static import contingency as CON

    net, _, _ = _ls_net()
    net.impedance.loc[0, ["rft_pu", "rtf_pu"]] = (
        0.004  # a lossy bank, so r is scaled too
    )
    pp.runpp(net)
    gm = CON.gridmodel_for(net)
    v = np.asarray(gm.ac_pf(net._ppc["internal"]["V"], 30, 1e-10))
    assert np.abs(v) == pytest.approx(net.res_bus["vm_pu"].to_numpy(), abs=1e-6)
    p_line = np.asarray(gm.get_lineor_res()[0])
    nl = len(net.line)
    assert p_line[:nl] == pytest.approx(net.res_line["p_from_mw"].to_numpy(), abs=1e-6)
    assert p_line[nl] == pytest.approx(
        float(net.res_impedance.at[0, "p_from_mw"]), abs=1e-6
    )
    assert np.asarray(gm.get_trafohv_res()[0]) == pytest.approx(
        net.res_trafo["p_hv_mw"].to_numpy(), abs=1e-6
    )
    assert (
        bool(net.impedance.at[0, "in_service"]) and len(net.line) == nl
    )  # caller's net untouched


def test_a_dead_capacitor_stays_dead_in_the_lightsim_copy():
    from gridspine.static import contingency as CON

    net, _, _ = _ls_net()
    live_vm = net.res_bus["vm_pu"].to_numpy().copy()
    net.impedance.at[0, "in_service"] = False  # BUS_CB then hangs off its line alone
    pp.runpp(net)
    gm = CON.gridmodel_for(net)
    v = np.abs(np.asarray(gm.ac_pf(net._ppc["internal"]["V"], 30, 1e-10)))
    live = net.res_bus["vm_pu"].notna().to_numpy()
    assert v[live] == pytest.approx(net.res_bus["vm_pu"].to_numpy()[live], abs=1e-6)
    assert (
        np.nanmax(np.abs(v[live] - live_vm[live])) > 1e-3
    )  # and the live cap's flows differ


def test_lightsim_n1_rows_on_a_capacitor_net_equal_pandapower_built_by_hand():
    from gridspine.static import contingency as CON
    from gridspine.static import contingency_set as CS

    net, c, cb = _ls_net()
    cset = CS.branch_contingencies(net)
    gm = CON.gridmodel_for(net)
    out = CON._branch_outcomes(net, gm, net._ppc["internal"]["V"], cset)
    assert set(out) == set(cset["contingency_id"])
    for r in cset.itertuples(index=False):
        got = out[r.contingency_id]
        if r.element_type == "series_cap":
            _same_row(got, _row_of(_hand_bypassed(net, c, cb)), 1e-9)
            opened = _row_of(net, ("impedance", 0))
            assert np.nanmin(got[3]) != pytest.approx(np.nanmin(opened[3]), abs=1e-6)
        elif r.contingency_id == "BUS_B-BUS_S-1":
            assert got == (False, True, None, None)  # radial feeder: islands
        else:
            _same_row(got, _row_of(net, (r.element_type, r.element_index)), 1e-6)


@pytest.mark.parametrize("off_nominal", [False, True])
def test_lightsim_n1_rows_with_a_capacitor_and_a_switched_off_shunt_equal_pandapower(
    off_nominal,
):
    """
    GK A2 C8: the shipped campus shape, its shunt at step 0 (GC-01j), not
    forced to step 1 as ``_ls_net`` does; with ``off_nominal`` also an
    untapped transformer rated 21 kV onto its 20 kV bus (carried as a tap).
    """
    from gridspine.static import contingency as CON
    from gridspine.static import contingency_set as CS

    net, c, cb = _planning_net()
    assert list(net.shunt["step"]) == [0]
    if off_nominal:
        net.trafo.at[1, "tap_pos"] = np.nan
        net.trafo.at[1, "vn_lv_kv"] = 21.0
    pp.runpp(net)
    cset = CS.branch_contingencies(net)
    out = CON._branch_outcomes(
        net, CON.gridmodel_for(net), net._ppc["internal"]["V"], cset
    )
    compared = 0
    for r in cset.itertuples(index=False):
        got = out[r.contingency_id]
        if r.element_type == "series_cap":
            _same_row(got, _row_of(_hand_bypassed(net, c, cb)), 1e-6)
        elif r.contingency_id == "BUS_B-BUS_S-1":
            assert got == (False, True, None, None)  # radial feeder: islands
            continue
        else:  # lightsim solves tighter than runpp's default 1e-8 MVA
            want = _row_of(net, (r.element_type, r.element_index), tolerance_mva=1e-10)
            _same_row(got, want, 1e-6)
        compared += 1
    assert compared == len(cset) - 1


def test_a_unit_outage_on_a_capacitor_net_equals_pandapower():
    from gridspine.static import contingency as CON

    net, _, _ = _ls_net()
    gm = CON.gridmodel_for(net)
    units = pd.DataFrame({"contingency_id": ["G1"], "element_ids": [["G1"]]})
    got = CON._unit_outcomes(net, gm, net._ppc["internal"]["V"], units)["G1"]
    _same_row(got, _row_of(net, ("gen", 0)), 1e-6)


def test_an_n2_pair_on_a_capacitor_net_is_read_in_key_order():
    from gridspine.static import contingency as CON
    from gridspine.static.loadflow import branch_keys

    net, _, _ = _ls_net()
    keys = branch_keys(net)
    pos = {
        (k.element_type, k.element_index): i
        for i, k in enumerate(keys.itertuples(index=False))
    }
    a, b = (
        pos[("line", 0)],
        pos[("trafo", 1)],
    )  # trafo 1 sits after the capacitor in lightsim
    amps, volts, conn = CON._ac_pairs(net, [(a, b)])
    hand = copy.deepcopy(net)
    hand.line.at[0, "in_service"] = False
    want = _row_of(hand, ("trafo", 1))
    assert bool(conn[0])
    _same_row(
        (
            True,
            False,
            CON._keyed_loading(net, amps[0], volts[0], (a, b)),
            np.abs(volts[0]),
        ),
        want,
        1e-6,
    )


def test_an_n2_pair_naming_a_capacitor_is_refused_rather_than_opened():
    from gridspine.static import contingency as CON
    from gridspine.static.loadflow import branch_keys

    net, _, _ = _ls_net()
    keys = branch_keys(net)
    cap = int(keys.index[keys["element_type"] == "series_cap"][0])
    with pytest.raises(
        ContractError, match=rf"branch position\(s\) \[{cap}\] are series capacitors"
    ):
        CON._ac_pairs(net, [(0, cap)])
    with pytest.raises(ContractError, match=rf"\[{cap}\]"):
        CON._ac_pairs(net, [(cap, 0)])


def test_a_closed_bus_coupler_is_refused_by_name_in_the_lightsim_screens():
    from gridspine.static import contingency as CON

    net, c, cb = _ls_net()
    pp.create_switch(net, c, cb, et="b", closed=False, name="open one")
    CON.gridmodel_for(net)  # an open coupler joins nothing: fine
    pp.create_switch(net, c, cb, et="b", closed=True, name="CPL1")
    with pytest.raises(
        ContractError,
        match=r"closed bus-bus switch\(es\) \['CPL1'\]; the contingency screen can't model bus couplers yet",
    ):
        CON.gridmodel_for(net)
    # an unnamed one is named by its index: None, empty and NaN names alike
    made = [
        pp.create_switch(net, c, cb, et="b", closed=True, name=n)
        for n in (None, "", "  ")
    ]
    net.switch.at[made[-1], "name"] = float("nan")
    assert made == [2, 3, 4]
    with pytest.raises(
        ContractError, match=r"\['CPL1', 'switch 2', 'switch 3', 'switch 4'\]"
    ):
        CON.gridmodel_for(net)


def test_capacity_ac_takes_a_capacitor_net_and_its_n1_is_the_bypass(monkeypatch):
    from gridspine.static import capacity as CAP
    from gridspine.static import contingency as CON
    from gridspine.static import contingency_set as CS

    net, c, cb = _ls_net()
    cset = CS.branch_contingencies(net)
    cap = cset[cset["element_type"] == "series_cap"].reset_index(drop=True)
    seen = []
    real = CON._bypass_outcome
    monkeypatch.setattr(
        CON, "_bypass_outcome", lambda w, i: seen.append(i) or real(w, i)
    )
    res = CAP.capacity_ac(net, "BUS_B", "load", cap)
    assert seen and set(seen) == {0}
    # expected: the same search on SC1's bypass fused by hand (lightsim takes no coupler):
    # its line starts at BUS_C again, BUS_CB and SC1 are gone, and no outage is left to take
    hand = copy.deepcopy(net)
    hand.line.at[3, "from_bus"] = c
    hand.impedance = hand.impedance.drop(index=0)
    hand.bus.at[cb, "in_service"] = False
    want = CAP.capacity_ac(hand, "BUS_B", "load", cap.iloc[0:0])
    assert 0 < want["capacity_mw"] < CAP.DEFAULT_CRITERIA.cap_mw
    assert res["capacity_mw"] == pytest.approx(
        want["capacity_mw"], abs=CAP.DEFAULT_CRITERIA.tol_mw
    )


def test_cap_free_lightsim_outcomes_are_master_s_byte_for_byte():
    """GK A2 L4 / GK A (32): pinned literal of master's output, not the same code re-run."""
    from gridspine.static import contingency as CON
    from gridspine.static import contingency_set as CS
    from tests.gridspine.test_planning_criteria import _net

    net = _net()
    pp.runpp(net)
    gm = CON.gridmodel_for(net)
    v0 = net._ppc["internal"]["V"]
    out = dict(CON._branch_outcomes(net, gm, v0, CS.branch_contingencies(net)))
    units = pd.DataFrame({"contingency_id": ["G1"], "element_ids": [["G1"]]})
    out.update(CON._unit_outcomes(net, gm, v0, units))
    amps, volts, conn = CON._ac_pairs(net, [(0, 2), (3, 7)])
    r = lambda a: None if a is None else [float(f"{x:.12g}") for x in a]  # noqa: E731
    got = [(k, c, i, r(ld), r(vm)) for k, (c, i, ld, vm) in sorted(out.items())]
    got += [
        (
            "pair",
            i,
            bool(conn[i]),
            r(CON._keyed_loading(net, amps[i], volts[i], ((0, 2), (3, 7))[i])),
            r(np.abs(volts[i])),
        )
        for i in range(2)
    ]
    assert tuple(got) == _CAP_FREE_MASTER


_CAP_FREE_MASTER = (  # loading at the larger of both ends (E2-09); the rest is master's output with GC-01j, 12 significant digits
    (
        "BUS_A-BUS_B-1",
        True,
        False,
        [
            0.0,
            59.4789577488,
            18.087081736,
            19.5306618429,
            5.59597823298,
            16.8841440263,
            24.7061097856,
            58.5750411802,
        ],
        [1.0, 0.957666656323, 1.0, 0.956505211456, 0.945619105447, 0.971643655835],
    ),
    (
        "BUS_A-BUS_B-2",
        True,
        False,
        [
            59.4789577488,
            0.0,
            18.087081736,
            19.5306618429,
            5.59597823298,
            16.8841440263,
            24.7061097856,
            58.5750411802,
        ],
        [1.0, 0.957666656323, 1.0, 0.956505211456, 0.945619105447, 0.971643655835],
    ),
    (
        "BUS_A-BUS_C-1",
        True,
        False,
        [
            38.204243004,
            38.204243004,
            0.0,
            6.95880256627,
            5.49287295691,
            5.18970189994,
            36.3315584806,
            46.5583482493,
        ],
        [1.0, 0.975597343145, 1.0, 0.974459519676, 0.962954236399, 0.973377037817],
    ),
    (
        "BUS_B-BUS_D1-1",
        True,
        False,
        [
            31.8570782992,
            31.8570782992,
            13.0334004001,
            8.73527055005,
            5.47566265929,
            49.2051043223,
            0.0,
            87.4124146735,
        ],
        [1.0, 0.978656175548, 1.0, 0.977522297533, 0.872158377801, 0.95275994341],
    ),
    ("BUS_B-BUS_S-1", False, True, None, None),
    (
        "BUS_C-BUS_B-1",
        True,
        False,
        [
            38.8223545651,
            38.8223545651,
            0.934263057353,
            0.0,
            5.53094001492,
            16.3899836649,
            25.3204730932,
            57.775760096,
        ],
        [1.0, 0.968899285673, 1.0, 0.967752738014, 0.953925482212, 0.974734158773],
    ),
    (
        "BUS_C-BUS_D2-1",
        True,
        False,
        [
            37.5701659019,
            37.5701659019,
            4.48464340267,
            16.3794064513,
            5.53187895179,
            60.4907272281,
            92.8065598935,
            0.0,
        ],
        [1.0, 0.968735242206, 1.0, 0.967588479408, 0.916531528982, 0.815477526615],
    ),
    (
        "BUS_D1-BUS_D2-1",
        True,
        False,
        [
            34.1207286804,
            34.1207286804,
            8.81768533017,
            12.1273351402,
            5.49543582081,
            0.0,
            38.8329399594,
            43.6446710617,
        ],
        [1.0, 0.975143479465, 1.0, 0.974005068525, 0.957052747155, 0.978814083996],
    ),
    (
        "G1",
        True,
        False,
        [
            36.2530928551,
            36.2530928551,
            16.8928251764,
            7.03765661486,
            5.51646174967,
            4.86798459172,
            34.9825416034,
            48.5522903994,
        ],
        [
            1.0,
            0.971435889667,
            0.981383470651,
            0.970292659702,
            0.9537962944,
            0.959116187822,
        ],
    ),
    (
        "pair",
        0,
        True,
        [
            0.0,
            77.3209495069,
            0.0,
            12.1251974694,
            5.60803689614,
            10.1785984573,
            35.4622368324,
            49.4127191814,
        ],
        [1.0, 0.955612695099, 1.0, 0.954448489259, 0.947825493715, 0.968078368403],
    ),
    (
        "pair",
        1,
        True,
        [
            46.1984326503,
            46.1984326503,
            10.648658616,
            0.0,
            5.58654445502,
            61.3964693782,
            94.0499340894,
            0.0,
        ],
        [1.0, 0.959279708887, 1.0, 0.958120424231, 0.906112124913, 0.803447317455],
    ),
)


def test_a_capacitor_flow_row_round_trips_the_bundle_reader_with_a_nan_loading(
    tmp_path,
):
    """
    GK A2 on 2a/2b: a cap row's NaN loading, written as ``handoff/bundle.py`` writes
    ``lf_branch_flow.csv``, reads back through ``load_bundle_lf`` as NaN, and
    ``compare_branch_flows`` carries it as ``loading_percent_pp`` NaN, judging p/q only.
    """
    import json

    from gridspine.readback.pf_compare import compare_branch_flows
    from gridspine.readback.results import load_bundle_lf
    from gridspine.static.loadflow import run_lf

    net, _, _ = _ls_net()
    lf = run_lf(net)
    lf.bus.to_csv(
        tmp_path / "lf_bus.csv", index_label="bus"
    )  # as handoff/bundle.py writes them
    lf.branch_flow.to_csv(tmp_path / "lf_branch_flow.csv", index=False)
    (tmp_path / "manifest.json").write_text(json.dumps({"converged": True, "hour": 0}))
    back = load_bundle_lf(tmp_path)
    key = ("BUS_C", "BUS_CB", "1")
    pf_csv = tmp_path / "pf_branch.csv"
    lf.branch_flow.to_csv(
        pf_csv, index=False
    )  # a PowerFactory reading equal to pandapower's
    cmp = compare_branch_flows(back, pf_csv)
    assert math.isnan(cmp.loc[key, "loading_percent_pp"])
    assert cmp.drop(index=[key])["loading_percent_pp"].notna().all()
    assert bool(cmp.loc[key, "ok"]) and cmp["ok"].all()
    flows = back.branch_flow.set_index(["from_bus", "to_bus", "ckt"])
    assert flows.loc[key, "p_from_mw"] == pytest.approx(
        float(net.res_impedance.at[0, "p_from_mw"]), abs=1e-6
    )
