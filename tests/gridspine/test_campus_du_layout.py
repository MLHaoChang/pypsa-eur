"""
The campus drafted as deployment units (DC 14 S2).

``draft_campus(n, layout=...)`` replaces the critical bus, its feeder Link,
the IT Load on it, ``cooling`` and ``offices`` on the feeder's MV bus and the
storage on it with the unit tree. The oracles are the network and the layout:
counts are literals and deltas from the no-layout draft, and every load and
storage total is read from the network, never re-summed from the draft.
"""

import math

import numpy as np
import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.producers.campus import (
    INVERTER_PF,
    SHARED_NOT_SUPPORTED,
    campus_hourly,
    draft_campus,
    unit_id_by_pypsa_name,
)
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import validate_island_config
from gridspine.static.campus_sc import campus_fault_levels, default_lv_rating
from tests.gridspine.test_campus_draft_island import sidecar
from tests.gridspine.test_campus_from_pypsa import HOURS, hub
from tests.gridspine.test_island_schema import genset


def du_hub():
    """
    The DC hub with its critical bus marked, a smoothing battery, and offices
    peaking at hour 10 while cooling peaks at hour 15.
    """
    n = hub()
    n.buses["eh_critical"] = False
    n.buses.loc["it_bus", "eh_critical"] = True
    n.add(
        "StorageUnit",
        "bess_smoothing_new",
        bus="it_bus",
        carrier="battery",
        p_nom=6.0,
        max_hours=0.5,
    )
    n.storage_units["p_nom_opt"] = n.storage_units["p_nom"]
    n.loads_t.p_set["offices"] = 1.0 + 2.0 * (np.arange(HOURS) == 10)
    return n


def cls(count, mva, lv_kv, loads, z_pct=6.0):
    return {"count": count, "mva": mva, "lv_kv": lv_kv, "z_pct": z_pct, "loads": loads}


def layout(n_du=3, cmp_count=2):
    """
    N units of compute (``cmp_count`` × 8 MVA, 480 V), chillers (1, 4.16 kV),
    support (1) and mechanical (2); a core with support and mechanical. Core
    share 0.1, chillers 0.65, mechanical 0.25 of non-IT; offices on core support.
    """
    du = 0.9 / n_du
    unit = {
        "compute": cls(cmp_count, 8.0, 0.48, {"it_load": 1.0 / n_du}),
        "chillers": cls(1, 6.0, 4.16, {"cooling": 0.65 * du}),
        "support": cls(1, 2.0, 0.415, {"cooling": 0.10 * du}),
        "mechanical": cls(2, 1.5, 0.415, {"cooling": 0.25 * du}, z_pct=5.0),
    }
    units = {
        f"du{i:02d}": {k: dict(v, loads=dict(v["loads"])) for k, v in unit.items()}
        for i in range(1, n_du + 1)
    }
    units["core"] = {
        "support": cls(1, 2.0, 0.415, {"cooling": 0.075, "offices": 1.0}),
        "mechanical": cls(1, 1.5, 0.415, {"cooling": 0.025}, z_pct=5.0),
    }
    return {"feeder_km": 0.3, "units": units}


def section(spec, key):
    return spec["campus"].get(key, {})


# ── counts (S2-5) ─────────────────────────────────────────────────────────────


def test_the_unit_tree_counts_as_literals_and_as_deltas_from_the_lumped_draft():
    lumped = draft_campus(du_hub()).spec
    spec = draft_campus(du_hub(), layout=layout()).spec
    # N = 3 units of 1 MV + 6 class buses, the core 1 MV + 2, and dc_mv kept
    assert len(section(spec, "buses")) == 1 + 3 * (1 + 6) + (1 + 2) == 25
    assert len(section(spec, "transformers")) == 1 + 3 * 6 + 2 == 21  # grid_import kept
    assert len(section(spec, "cables")) == 4
    assert (
        len(section(lumped, "buses")) == 2 and len(section(lumped, "transformers")) == 2
    )
    # deltas: −1 critical bus, −1 feeder (a transformer today), + the tree
    assert len(section(spec, "buses")) - len(section(lumped, "buses")) == -1 + 3 * 7 + 3
    assert (
        len(section(spec, "transformers")) - len(section(lumped, "transformers"))
        == -1 + 3 * 6 + 2
    )
    assert len(section(spec, "cables")) - len(section(lumped, "cables")) == 3 + 1
    camp = build_campus(spec)
    assert (
        len(camp.net.bus) == 26
        and len(camp.net.trafo) == 21
        and len(camp.net.line) == 4
    )


def test_no_element_references_the_removed_critical_bus_or_its_feeder():
    spec = draft_campus(du_hub(), layout=layout()).spec
    text = repr(spec["campus"])
    assert (
        "IT_BUS" not in text
        and "'it_bus'" not in text
        and "site_transformer" not in text
    )


# ── conservation from the inputs (S2-3, S2-4) ────────────────────────────────


def _lumped_peak(n, name):
    return float(n.loads_t.p_set[name].max())


def test_each_source_s_split_ratings_sum_to_the_lumped_load_s_peak():
    n = du_hub()
    units = section(draft_campus(n, layout=layout()).spec, "units")
    for src in ("it_load", "cooling", "offices"):
        split = [u for u in units.values() if u["pypsa_name"] == src]
        assert len(split) == {"it_load": 3 * 2, "cooling": 3 * 4 + 2, "offices": 1}[src]
        assert math.isclose(
            sum(u["p_mw"]["value"] for u in split), _lumped_peak(n, src), rel_tol=1e-12
        )
        assert math.isclose(sum(u["pypsa_share"] for u in split), 1.0, abs_tol=1e-12)


def test_the_split_ratings_follow_the_served_power_of_a_grown_load():
    lumped, grown = du_hub(), du_hub()
    grown.loads_t.p = grown.get_switchable_as_dense("Load", "p_set") * 1.5
    total = lambda n: sum(  # noqa: E731
        u["p_mw"]["value"]
        for u in draft_campus(n, layout=layout()).spec["campus"]["units"].values()
        if u["kind"] == "load"
    )
    assert total(grown) == pytest.approx(1.5 * total(lumped))


def _solved(n):
    h = np.arange(HOURS)
    n.storage_units_t.p = pd.DataFrame(
        {"ups_battery": 0.5 * np.cos(h), "bess_smoothing_new": 0.2 * np.sin(h)},
        index=n.snapshots,
    )
    return n


def test_the_hourly_split_conserves_every_source_and_offices_peak_apart_from_cooling():
    n = _solved(du_hub())
    spec = draft_campus(n, layout=layout()).spec
    hourly, _ = campus_hourly(n, spec)
    units = section(spec, "units")
    for src in ("it_load", "cooling", "offices"):
        mine = [uid for uid, u in units.items() if u["pypsa_name"] == src]
        got = (
            hourly[hourly["unit_id"].isin(mine)]
            .groupby("hour")["p_mw"]
            .sum()
            .to_numpy()
        )
        np.testing.assert_allclose(
            got, -n.loads_t.p_set[src].to_numpy(), rtol=0, atol=1e-9
        )
    for s in ("ups_battery", "bess_smoothing_new"):
        mine = [uid for uid, u in units.items() if u["pypsa_name"] == s]
        got = (
            hourly[hourly["unit_id"].isin(mine)]
            .groupby("hour")["p_mw"]
            .sum()
            .to_numpy()
        )
        np.testing.assert_allclose(
            got, n.storage_units_t.p[s].to_numpy(), rtol=0, atol=1e-9
        )
    # cooling and offices are separate loads on core support: a merged core load
    # would be rated at the peak of the sum, below the sum of their peaks
    core = {
        u["pypsa_name"]: u["p_mw"]["value"]
        for u in units.values()
        if u["bus"] == "CORE_SUP1"
    }
    assert set(core) == {"cooling", "offices"}
    assert math.isclose(core["offices"], 3.0) and math.isclose(
        core["cooling"], 0.075 * 14.0
    )


def test_storage_is_split_over_every_compute_bus_and_its_totals_hold():
    n = du_hub()
    units = section(draft_campus(n, layout=layout()).spec, "units")
    for name, p, e in (("ups_battery", 15.0, 15.0), ("bess_smoothing_new", 6.0, 3.0)):
        split = [u for u in units.values() if u["pypsa_name"] == name]
        assert sorted(u["bus"] for u in split) == sorted(
            f"DU0{i}_CMP{k}" for i in (1, 2, 3) for k in (1, 2)
        )
        assert math.isclose(sum(u["p_mw"]["value"] for u in split), p)
        assert math.isclose(sum(u["e_mwh"]["value"] for u in split), e)
        assert all(
            u["kind"] == "bess"
            and "k_sc" in u
            and u["s_mva"]["source"] == "calculated"
            # a share is the layout's own, so no part of a unit reads as the project's or the solve's
            and u["p_mw"]["source"] == u["e_mwh"]["source"] == "calculated"
            for u in split
        )
    # bess_new was built at 0 MW: skipped, as in the lumped draft
    assert not [u for u in units.values() if u["pypsa_name"] == "bess_new"]


def test_a_stray_storage_unit_on_the_critical_bus_is_refused_by_name():
    n = du_hub()
    n.add(
        "StorageUnit",
        "ups_extra",
        bus="it_bus",
        carrier="battery",
        p_nom=1.0,
        max_hours=1.0,
    )
    with pytest.raises(ContractError, match="StorageUnit 'ups_extra'"):
        draft_campus(n, layout=layout())


def test_a_staged_battery_is_placed_and_a_lookalike_is_not():
    n = du_hub()
    n.add(
        "StorageUnit",
        "bess_new_2031",
        bus="it_bus",
        carrier="battery",
        p_nom=3.0,
        max_hours=1.0,
    )
    n.storage_units["p_nom_opt"] = n.storage_units["p_nom"]
    units = section(draft_campus(n, layout=layout()).spec, "units")
    assert len([u for u in units.values() if u["pypsa_name"] == "bess_new_2031"]) == 6
    n.add(
        "StorageUnit",
        "bess_new_2031x",
        bus="it_bus",
        carrier="battery",
        p_nom=3.0,
        max_hours=1.0,
    )
    with pytest.raises(ContractError, match="bess_new_2031x"):
        draft_campus(n, layout=layout())


def test_the_island_block_fans_out_and_each_split_ups_protects_its_own_board():
    n = du_hub()
    n.storage_units.loc["bess_new", "p_nom_opt"] = 20.0
    spec = draft_campus(
        n, island=validate_island_config(sidecar()), layout=layout()
    ).spec
    units = section(spec, "units")
    ups = [u for u in units.values() if u["pypsa_name"] == "ups_battery"]
    assert len(ups) == 6 and all(u["kind"] == "ups" for u in ups)
    for u in ups:
        mine = [
            uid
            for uid, x in units.items()
            if x["pypsa_name"] == "it_load" and x["bus"] == u["bus"]
        ]
        assert u["island"]["it_load"] == mine and len(mine) == 1
    rts = spec["campus"]["island"]["ride_through_storage"]
    assert sorted(rts) == sorted(
        uid for uid, u in units.items() if u["pypsa_name"] == "bess_new"
    )
    build_campus(spec)


# ── refusals: topology (D2) ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "change, words",
    [
        (
            lambda n: n.buses.__setitem__("eh_critical", False),
            "exactly one AC bus marked eh_critical; found none",
        ),
        (
            lambda n: (
                n.add("Bus", "it_bus2", v_nom=11.0, carrier="AC"),
                n.buses.__setitem__(
                    "eh_critical", n.buses.index.isin(["it_bus", "it_bus2"])
                ),
            ),
            "found ['it_bus', 'it_bus2']",
        ),
        (
            lambda n: n.add(
                "Link",
                "site_transformer_b",
                bus0="dc_mv",
                bus1="it_bus",
                p_nom=10.0,
                p_nom_opt=10.0,
            ),
            "found ['site_transformer', 'site_transformer_b']",
        ),
        (
            lambda n: n.links.drop("site_transformer", inplace=True),
            "Link feeding the critical bus 'it_bus'; found none",
        ),
        (
            lambda n: n.loads.drop("it_load", inplace=True),
            "exactly one Load (IT); found none",
        ),
        (
            lambda n: n.add("Load", "it_load_b", bus="it_bus", p_set=1.0),
            "found ['it_load', 'it_load_b']",
        ),
        (lambda n: n.loads.drop("cooling", inplace=True), "named 'cooling'; found 0"),
        (lambda n: n.loads.drop("offices", inplace=True), "named 'offices'; found 0"),
        (
            lambda n: n.loads.__setitem__(
                "bus", n.loads["bus"].where(n.loads.index != "offices", "grid")
            ),
            "'offices' is on 'grid'",
        ),
        (
            lambda n: n.add(
                "Generator", "it_pv", bus="it_bus", carrier="solar", p_nom=1.0
            ),
            "Generator 'it_pv'",
        ),
        (
            lambda n: (
                n.add("Bus", "h2", carrier="H2"),
                n.add("Link", "fc", bus0="h2", bus1="it_bus", p_nom=1.0),
            ),
            "Link 'fc'",
        ),
        (
            lambda n: n.add(
                "Line",
                "it_line",
                bus0="it_bus",
                bus1="dc_mv",
                x=0.1,
                r=0.01,
                s_nom=10.0,
            ),
            "Line 'it_line'",
        ),
    ],
)
def test_an_ambiguous_or_unplaced_topology_is_refused_naming_it(change, words):
    n = du_hub()
    change(n)
    with pytest.raises(ContractError) as exc:
        draft_campus(n, layout=layout())
    assert words in str(exc.value)


@pytest.mark.parametrize("name", ["cooling", "offices"])
def test_a_duplicated_mv_load_is_refused(name):
    n = du_hub()
    n.loads = pd.concat([n.loads, n.loads.loc[[name]]])
    with pytest.raises(ContractError, match=f"named '{name}'; found 2"):
        draft_campus(n, layout=layout())


def test_a_link_with_a_non_electrical_end_is_not_a_feeder():
    n = du_hub()
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "fc", bus0="h2", bus1="it_bus", p_nom=1.0)
    with pytest.raises(ContractError) as exc:
        draft_campus(n, layout=layout())
    assert "Link 'fc'" in str(exc.value) and "feeding" not in str(exc.value)


# ── refusals: the layout itself (S2-1) ───────────────────────────────────────


def _with(path, value):
    lay = layout()
    *head, last = path
    d = lay
    for k in head:
        d = d[k]
    d[last] = value
    return lay


@pytest.mark.parametrize(
    "lay, words",
    [
        (
            _with(("units", "du01", "compute", "mva"), float("nan")),
            "layout.units.du01.compute.mva",
        ),
        (
            _with(("units", "du02", "chillers", "lv_kv"), float("inf")),
            "layout.units.du02.chillers.lv_kv",
        ),
        (
            _with(("units", "core", "support", "z_pct"), 0.0),
            "layout.units.core.support.z_pct",
        ),
        (
            _with(("units", "du01", "support", "count"), 1.5),
            "layout.units.du01.support.count",
        ),
        (
            _with(("units", "du01", "support", "count"), 0),
            "layout.units.du01.support.count",
        ),
        (
            _with(("units", "du01", "support", "count"), 100),
            "layout.units.du01.support.count",
        ),
        (
            _with(("units", "du01", "support", "count"), True),
            "layout.units.du01.support.count",
        ),
        (_with(("feeder_km",), float("nan")), "layout.feeder_km"),
        (_with(("feeder_km",), 0.0), "layout.feeder_km"),
        (
            _with(("units", "du01", "pumps"), cls(1, 1.0, 0.4, {"cooling": 0.0})),
            "layout.units.du01: unknown key(s) ['pumps']",
        ),
        (
            _with(("units", "du01", "support", "loads", "lighting"), 0.0),
            "unknown key(s) ['lighting']",
        ),
        (
            _with(("units", "du100"), {}),
            "layout.units: unknown unit(s) ['du100']; a unit is du01",
        ),
        (
            _with(("units", "core", "compute"), cls(1, 8.0, 0.48, {"it_load": 0.0})),
            "layout.units.core.compute: the core has no compute class",
        ),
        (
            _with(("units", "du01", "support", "loads", "it_load"), 0.0),
            "layout.units.du01.support.loads.it_load: IT is carried only",
        ),
        (
            _with(("units", "du01", "support", "loads", "cooling"), 0.5),
            "the fractions of cooling sum to",
        ),
        (
            _with(("units", "du01", "compute", "loads", "it_load"), 0.3),
            "the fractions of it_load sum to",
        ),
    ],
)
def test_a_malformed_layout_is_refused_naming_unit_class_and_field(lay, words):
    with pytest.raises(ContractError) as exc:
        draft_campus(du_hub(), layout=lay)
    assert words in str(exc.value)


def test_a_layout_on_a_network_with_the_pcc_as_critical_bus_is_refused():
    n = du_hub()
    n.buses["eh_poc"] = n.buses.index == "it_bus"
    with pytest.raises(ContractError, match="is the PCC"):
        draft_campus(n, layout=layout())


# ── pypsa_share in ingest (S2-2) and the one-unit readers (S2-8) ─────────────


def _shared_spec():
    return draft_campus(du_hub(), layout=layout()).spec


def test_ingest_refuses_a_short_share_sum_naming_the_element():
    spec = _shared_spec()
    first = next(
        u for u in spec["campus"]["units"].values() if u["pypsa_name"] == "it_load"
    )
    first["pypsa_share"] = first["pypsa_share"] / 2
    with pytest.raises(
        ContractError, match="pypsa_name 'it_load': their pypsa_share sum to"
    ):
        build_campus(spec)


def test_ingest_refuses_a_missing_share_among_units_sharing_a_name():
    spec = _shared_spec()
    first = next(
        u for u in spec["campus"]["units"].values() if u["pypsa_name"] == "cooling"
    )
    del first["pypsa_share"]
    with pytest.raises(
        ContractError, match="pypsa_name 'cooling'.*carry no pypsa_share"
    ):
        build_campus(spec)


@pytest.mark.parametrize("bad", [0.0, 1.5, float("nan"), float("inf"), "0.5", True])
def test_ingest_refuses_a_share_outside_zero_to_one(bad):
    spec = _shared_spec()
    first = next(
        u for u in spec["campus"]["units"].values() if u["pypsa_name"] == "offices"
    )
    first["pypsa_share"] = bad
    with pytest.raises(ContractError, match="pypsa_share must be a number in"):
        build_campus(spec)


def test_a_hand_written_shared_name_without_shares_is_read_as_on_master():
    spec = draft_campus(du_hub()).spec
    units = spec["campus"]["units"]
    units["IT_LOAD_B"] = dict(units["IT_LOAD"], bus="DC_MV")
    build_campus(spec)


def test_a_one_unit_reader_refuses_a_shared_name_rather_than_take_the_last():
    units = section(_shared_spec(), "units")
    with pytest.raises(ContractError, match=SHARED_NOT_SUPPORTED) as exc:
        unit_id_by_pypsa_name(units, "the reader")
    assert "it_load" in str(exc.value)
    lumped = section(draft_campus(du_hub()).spec, "units")
    assert unit_id_by_pypsa_name(lumped, "the reader")["it_load"] == "IT_LOAD"


# ── short circuit at the class boards (S2-7) ─────────────────────────────────


def test_a_480v_class_bus_is_judged_against_its_assumed_rating():
    spec = draft_campus(du_hub(), layout=layout()).spec
    assert spec["campus"]["buses"]["DU01_CMP1"]["ik_rated_ka"] == {
        "value": 65.0,
        "source": "assumed",
    }
    camp = build_campus(spec)
    fl = campus_fault_levels(camp, installed=set(spec["campus"]["units"])).set_index(
        "bus"
    )
    row = fl.loc["DU01_CMP1"]
    assert (
        row["rated_ka"] == 65.0
        and row["rating_source"] == "assumed"
        and row["adequate"] in (True, False)
    )
    assert row["ikss_max_ka"] > 0
    assert (
        pd.isna(fl.loc["DU01_MV", "rated_ka"]) and fl.loc["DU01_MV", "adequate"] is None
    )


def test_the_default_lv_ratings_table():
    from gridspine.static.campus_sc import DEFAULT_LV_IK_RATED_KA

    assert dict(DEFAULT_LV_IK_RATED_KA) == {
        0.4: 65.0,
        0.415: 65.0,
        0.48: 65.0,
        0.69: 50.0,
        4.16: 40.0,
    }


def test_an_off_table_lv_voltage_is_not_evaluated():
    assert (
        default_lv_rating(0.48 + 1e-10) == 65.0
        and default_lv_rating(0.48 + 1e-6) is None
    )
    lay = _with(("units", "core", "mechanical", "lv_kv"), 0.6)
    spec = draft_campus(du_hub(), layout=lay).spec
    assert "ik_rated_ka" not in spec["campus"]["buses"]["CORE_MEC1"]
    fl = campus_fault_levels(build_campus(spec), installed=set()).set_index("bus")
    assert (
        fl.loc["CORE_MEC1", "adequate"] is None
        and fl.loc["CORE_MEC1", "detail"] == "no switchgear rating given"
    )


def test_the_drafted_tree_tags_its_typical_values_assumed():
    spec = draft_campus(du_hub(), layout=layout()).spec["campus"]
    fdr = spec["cables"]["DU01_FDR"]
    assert {
        fdr[k]["source"]
        for k in (
            "r_ohm_per_km",
            "x_ohm_per_km",
            "c_nf_per_km",
            "length_km",
        )
    } == {"assumed"}
    assert fdr["max_i_ka"]["source"] == "calculated"
    tr = spec["transformers"]["DU01_CMP1_T"]
    assert {
        tr[k]["source"] for k in ("vkr_percent", "pfe_kw", "i0_percent", "vk_percent")
    } == {"assumed"}
    assert (
        tr["sn_mva"]["value"] == 8.0
        and tr["vn_lv_kv"]["value"] == 0.48
        and tr["vn_hv_kv"]["value"] == 33.0
    )
    assert math.isclose(
        fdr["max_i_ka"]["value"],
        (2 * 8.0 + 6.0 + 2.0 + 2 * 1.5) / (math.sqrt(3) * 33.0),
    )


# ── the longest names through RAW, DGS and EMT (S2-6) ────────────────────────


def _longest():
    """
    Unit du99 with 99 compute transformers: ``DU99_CMP99``, ``DU99CMP99_IT``,
    ``DU99_CMP99_T`` and ``DU99CMP99_S1``, each at most 12 characters.
    """
    return {
        "feeder_km": 0.3,
        "units": {
            "du99": {
                "compute": cls(99, 0.63, 0.48, {"it_load": 1.0}),
                "chillers": cls(1, 25.0, 4.16, {"cooling": 0.9}),
            },
            "core": {"support": cls(1, 2.0, 0.415, {"cooling": 0.1, "offices": 1.0})},
        },
    }


def test_the_longest_names_are_unique_and_survive_raw_dgs_and_emt(tmp_path):
    from gridspine.handoff.dgs_writer import write_dgs
    from gridspine.handoff.emt_pack import write_emt_pack
    from gridspine.handoff.raw_writer import write_raw
    from gridspine.ingest.dgs_import import read_dgs
    from gridspine.ingest.psse_import import read_psse

    spec = draft_campus(du_hub(), layout=_longest()).spec
    c = spec["campus"]
    names = [*c["buses"], *c["transformers"], *c["cables"], *c["units"]]
    assert {"DU99_CMP99", "DU99CMP99_IT", "DU99_CMP99_T", "DU99CMP99_S1"} <= set(names)
    assert max(map(len, names)) == 12 and len(set(c["buses"])) == len(c["buses"])
    assert len(set([*c["transformers"], *c["cables"], *c["units"]])) == len(
        c["transformers"]
    ) + len(c["cables"]) + len(c["units"])
    camp = build_campus(spec)
    net = camp.net
    buses, trafos, lines, loads = (
        set(map(str, net[t]["name"])) for t in ("bus", "trafo", "line", "load")
    )
    assert len(buses) == len(net.bus) == 1 + 1 + (1 + 99 + 1) + (1 + 1)

    write_raw(net, tmp_path / "c.raw")
    raw = read_psse([tmp_path / "c.raw"], {}).network
    assert set(raw.buses.index) == buses
    assert len(raw.transformers) == len(net.trafo) and len(raw.loads) == len(net.load)
    assert len(raw.lines) == len(net.line)

    write_dgs(net, tmp_path / "c.dgs")
    dgs = read_dgs([tmp_path / "c.dgs"], {}).network
    assert set(dgs.buses.index) == buses and set(dgs.transformers.index) == trafos
    assert set(dgs.lines.index) == lines and set(dgs.loads.index) == loads

    pack = write_emt_pack(tmp_path / "emt", camp)
    for sheet, want in (
        ("insulation", buses),
        ("transformers", trafos),
        ("cables", lines),
    ):
        frame = pd.read_csv(pack.path / f"{sheet}.csv", keep_default_na=False)
        assert set(frame["element"].astype(str)) == want, sheet


# ── the seam's shape, edge values and the remaining refusals (mutant run) ────


@pytest.mark.parametrize(
    "lay, words",
    [
        ([], "layout: expected a non-empty mapping"),
        (_with(("units",), {}), "layout.units: expected a non-empty mapping"),
        (_with(("units",), ["du01"]), "layout.units: expected a non-empty mapping"),
        (
            {"feeder_km": 0.3, "units": {"core": layout()["units"]["core"]}},
            "at least one deployment unit",
        ),
        (
            _with(("units", "du01"), {}),
            "layout.units.du01: expected a non-empty mapping",
        ),
        (
            _with(("units", "du01"), []),
            "layout.units.du01: expected a non-empty mapping",
        ),
        (
            _with(("units", "du01", "compute", "mva"), True),
            "layout.units.du01.compute.mva",
        ),
        (
            _with(("units", "du01", "compute", "mva"), "8"),
            "layout.units.du01.compute.mva",
        ),
        (
            _with(("units", "du01", "support", "z_pct"), 100.5),
            "layout.units.du01.support.z_pct",
        ),
        (
            _with(("units", "du01", "support", "loads", "cooling"), -0.01),
            "layout.units.du01.support.loads.cooling must be a fraction",
        ),
        (
            _with(("units", "du01", "support", "loads", "cooling"), 1.5),
            "layout.units.du01.support.loads.cooling must be a fraction",
        ),
        (
            _with(("units", "du01", "support", "loads", "cooling"), True),
            "layout.units.du01.support.loads.cooling must be a fraction",
        ),
        (
            _with(("units", "du01", "support", "loads", "cooling"), "0.5"),
            "layout.units.du01.support.loads.cooling must be a fraction",
        ),
        (
            _with(("units", "du01", "support"), ["count"]),
            "layout.units.du01.support: expected a non-empty mapping",
        ),
    ],
)
def test_a_layout_of_the_wrong_shape_is_refused_by_name(lay, words):
    with pytest.raises(ContractError) as exc:
        draft_campus(du_hub(), layout=lay)
    assert words in str(exc.value)


def test_the_edge_values_of_the_seam_are_accepted():
    lay = _with(("units", "du01", "support", "z_pct"), 100.0)
    lay["units"]["du02"]["support"]["count"] = 99
    c = draft_campus(du_hub(), layout=lay).spec["campus"]
    assert c["transformers"]["DU01_SUP1_T"]["vk_percent"]["value"] == 100.0
    assert "DU02_SUP99" in c["buses"]
    # a fraction sum exactly 1e-9 over 1 is within the seam's tolerance
    tol = _with(
        ("units", "core", "mechanical", "loads", "cooling"), 0.025 + 1e-9 - 1e-12
    )
    draft_campus(du_hub(), layout=tol)
    over = _with(("units", "core", "mechanical", "loads", "cooling"), 0.025 + 2e-9)
    with pytest.raises(ContractError, match="the fractions of cooling sum to"):
        draft_campus(du_hub(), layout=over)


def test_a_critical_bus_that_is_not_electrical_or_has_no_column_is_refused():
    n = du_hub()
    n.buses.loc["it_bus", "carrier"] = "H2"
    with pytest.raises(
        ContractError,
        match="exactly one AC bus marked eh_critical; found \\['it_bus'\\]",
    ):
        draft_campus(n, layout=layout())
    n = du_hub()
    n.buses = n.buses.drop(columns="eh_critical")
    with pytest.raises(ContractError, match="found none"):
        draft_campus(n, layout=layout())


def test_a_link_from_the_critical_bus_to_itself_is_not_a_feeder():
    n = du_hub()
    n.add("Link", "loop", bus0="it_bus", bus1="it_bus", p_nom=1.0)
    with pytest.raises(ContractError) as exc:
        draft_campus(n, layout=layout())
    assert "Link 'loop' at the critical bus" in str(
        exc.value
    ) and "found ['site_transformer'" not in str(exc.value)


def test_a_source_that_never_draws_power_is_skipped_and_said():
    n = du_hub()
    n.loads_t.p_set["offices"] = 0.0
    d = draft_campus(n, layout=layout())
    assert not [
        u for u in d.spec["campus"]["units"].values() if u["pypsa_name"] == "offices"
    ]
    assert "load offices: never draws power" in d.skipped
    build_campus(d.spec)


def test_a_drafted_id_that_collides_with_the_project_s_is_refused():
    n = du_hub()
    n.add("Bus", "du01_mv", v_nom=33.0, carrier="AC")
    n.add(
        "Line",
        "tie",
        bus0="dc_mv",
        bus1="du01_mv",
        x=0.1,
        r=0.01,
        s_nom=10.0,
        length=1.0,
    )
    with pytest.raises(
        ContractError,
        match="cannot name the bus 'DU01_MV': the draft already has that id",
    ):
        draft_campus(n, layout=layout())
    n = du_hub()
    n.add("Generator", "du01_fdr", bus="dc_mv", carrier="solar", p_nom=1.0)
    with pytest.raises(ContractError, match="cannot name the feeder 'DU01_FDR'"):
        draft_campus(n, layout=layout())


def test_more_storage_than_the_id_tags_is_refused():
    n = du_hub()
    for y in range(2031, 2031 + 35):
        n.add(
            "StorageUnit",
            f"bess_new_{y}",
            bus="it_bus",
            carrier="battery",
            p_nom=1.0,
            max_hours=1.0,
        )
    n.storage_units["p_nom_opt"] = n.storage_units["p_nom"]
    with pytest.raises(ContractError, match="at most 35 storage units"):
        draft_campus(n, layout=layout(n_du=1, cmp_count=1))


def test_a_split_unit_s_island_kind_must_match_the_sidecar():
    cfg = sidecar()
    cfg["units"]["ups_battery"] = {"kind": "genset", **genset()}
    n = du_hub()
    n.storage_units.loc["bess_new", "p_nom_opt"] = 20.0
    with pytest.raises(
        ContractError, match="island_config.units.ups_battery says kind 'genset'"
    ):
        draft_campus(n, island=validate_island_config(cfg), layout=layout())


def test_a_unit_without_a_project_name_is_ignored_by_the_one_unit_reader():
    units = {"A": {"pypsa_name": "x"}, "B": {"kind": "load"}, "C": {"pypsa_name": ""}}
    assert unit_id_by_pypsa_name(units, "the reader") == {"x": "A"}


# ── the full mutant run's gaps ───────────────────────────────────────────────


def _idle_board():
    """du01's compute carries no IT: its fraction 0 goes to du02 instead."""
    lay = _with(("units", "du01", "compute", "loads", "it_load"), 0.0)
    lay["units"]["du02"]["compute"]["loads"]["it_load"] = 2.0 / 3
    return lay


def test_a_zero_fraction_is_accepted_and_drafts_no_zero_load():
    units = section(draft_campus(du_hub(), layout=_idle_board()).spec, "units")
    it = sorted(u["bus"] for u in units.values() if u["pypsa_name"] == "it_load")
    assert it == ["DU02_CMP1", "DU02_CMP2", "DU03_CMP1", "DU03_CMP2"]


def test_a_split_ups_on_a_board_without_it_is_refused():
    n = du_hub()
    n.storage_units.loc["bess_new", "p_nom_opt"] = 20.0
    with pytest.raises(
        ContractError,
        match="island_config.units.ups_battery: none of the loads it protects",
    ):
        draft_campus(n, island=validate_island_config(sidecar()), layout=_idle_board())


def test_each_split_storage_unit_carries_its_share_of_the_ratings():
    units = section(draft_campus(du_hub(), layout=layout()).spec, "units")
    split = [u for u in units.values() if u["pypsa_name"] == "bess_smoothing_new"]
    assert len(split) == 6
    for u in split:
        assert u["pypsa_share"] == 1 / 6
        assert math.isclose(u["p_mw"]["value"], 1.0)
        assert math.isclose(u["e_mwh"]["value"], 0.5)
        assert math.isclose(u["s_mva"]["value"], 1.0 / INVERTER_PF)


def test_storage_and_loads_off_the_critical_bus_are_drafted_whole():
    n = du_hub()
    n.add(
        "StorageUnit",
        "bess_new_2031",
        bus="dc_mv",
        carrier="battery",
        p_nom=3.0,
        max_hours=1.0,
    )
    n.storage_units["p_nom_opt"] = n.storage_units["p_nom"]
    n.add("Load", "lighting", bus="dc_mv", p_set=0.5)
    d = draft_campus(n, layout=layout())
    units = section(d.spec, "units")
    whole = [u for u in units.values() if u["pypsa_name"] == "bess_new_2031"]
    assert len(whole) == 1 and "pypsa_share" not in whole[0]
    assert whole[0]["bus"] == "DC_MV"
    assert [u["bus"] for u in units.values() if u["pypsa_name"] == "lighting"] == [
        "DC_MV"
    ]
    # the placed storage is not also reported as stranded on the removed bus
    assert not [s for s in d.skipped if "non-electrical bus it_bus" in s]


def test_the_skipped_note_names_the_units_and_the_core():
    skipped = draft_campus(du_hub(), layout=layout()).skipped
    assert any("replaced by 3 unit(s) and the core" in s for s in skipped)
    # the parts of one load are not two elements of one name
    assert not any("cannot tell them apart" in s for s in skipped)


def test_exactly_as_many_storage_units_as_id_tags_are_split():
    n = du_hub()
    for y in range(2031, 2031 + 33):  # with ups_battery and the smoothing one: 35
        n.add(
            "StorageUnit",
            f"bess_new_{y}",
            bus="it_bus",
            carrier="battery",
            p_nom=1.0,
            max_hours=1.0,
        )
    n.storage_units["p_nom_opt"] = n.storage_units["p_nom"]
    n.storage_units.loc["bess_new", "p_nom_opt"] = 0.0
    units = section(draft_campus(n, layout=layout(n_du=1, cmp_count=1)).spec, "units")
    assert sum(u["kind"] == "bess" for u in units.values()) == 35


def test_a_clash_on_a_twelve_character_id_says_it_is_taken():
    lay = layout()
    lay["units"]["du01"]["compute"]["count"] = 10
    n = du_hub()
    n.add("Generator", "du01_cmp10_t", bus="dc_mv", carrier="solar", p_nom=1.0)
    with pytest.raises(
        ContractError,
        match="cannot name the transformer 'DU01_CMP10_T': the draft already has",
    ):
        draft_campus(n, layout=lay)
