"""
GC-03: the planning-criteria screen and SCR/ESCR/WSCR in the campus run (TRGC 15).

Strength values are checked against a hand calculation (IEC 60909 minimum case,
network transformers with K_T) on a small hand-built campus; the shared hub
fixture checks the run writes both CSVs and fails closed.
"""

import copy
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.drivers import campus_study
from gridspine.drivers.campus_study import (
    GENSET_IDLE_NOTE,
    GENSET_SK_NOTE,
    LF_PCC_CSV,
    LV_C_NOTE,
    NO_EMERGENCY_NOTE,
    PLANNING_CSV,
    STRENGTH_CSV,
    STRENGTH_GROUPS_CSV,
    _gc03_case_verdict,
    _gc03_hour_net,
    _gc03_hours,
    _gc03_source,
    _gc03_strength,
    _vs_period,
    campus_tables,
    draft_from_project,
    load_run_campus,
    planning_campus,
    prepare_campus,
    rank_campus,
    size_campus,
    strength_campus,
)
from gridspine.ingest.campus import build_campus
from gridspine.ingest.contingency_list import read_contingency_list
from gridspine.schema.campus import HOURLY_CSV, P_TOL_MW, PCC_CSV
from gridspine.schema.contracts import ContractError
from gridspine.static import strength_outages
from gridspine.static.campus_sc import campus_fault_levels
from tests.gridspine.test_campus_hourly import solved_hub

# --------------------------------------------------------------------------
# the hand-built campus: 110 kV PCC, two 20 kV PoCs
# --------------------------------------------------------------------------

SK_GRID = 1000.0  # MVA, S_k''min at the PCC, R/X 0
SN, VK = 50.0, 0.10  # each transformer: 50 MVA, 10 %
P_FC, P_PV, P_WT = 4.0, 50.0, 20.0
Q_CAP = 10.0  # Mvar at MV1


def _v(x):
    return {"value": x, "source": "assumed"}


def _trafo(hv, lv, kv=20.0, sn=SN, vk=VK * 100):
    return {
        "hv_bus": hv,
        "lv_bus": lv,
        "sn_mva": _v(sn),
        "vn_hv_kv": _v(110.0 if kv == 20.0 else 20.0),
        "vn_lv_kv": _v(kv),
        "vk_percent": _v(vk),
        "vkr_percent": _v(0.001),
        "pfe_kw": _v(0.0),
        "i0_percent": _v(0.0),
    }


def _ibr(kind, bus, p, k=1.2):
    return {
        "kind": kind,
        "bus": bus,
        "p_mw": _v(p),
        "s_mva": _v(p / 0.95),
        "k_sc": _v(k),
        "rx_sc": _v(0.1),
    }


def _spec(wt_k=1.2, caps=(("CAP1", "MV1"),), extra_bus=False):
    buses = {"MV1": {"vn_kv": 20.0}, "MV2": {"vn_kv": 20.0}}
    trafos = {
        "T1A": _trafo("GRID", "MV1"),
        "T1B": _trafo("GRID", "MV1"),
        "T2": _trafo("GRID", "MV2"),
    }
    units = {
        "FC": _ibr("fuel_cell", "GRID", P_FC),
        "PV": _ibr("pv", "MV1", P_PV),
        "WT": _ibr("wind", "MV2", P_WT, k=wt_k),
        "L1": {"kind": "load", "bus": "MV1", "p_mw": _v(10.0), "pf": _v(0.95)},
    }
    if extra_bus:
        buses["MV3"] = {"vn_kv": 20.0}
        trafos["T3"] = _trafo("GRID", "MV3")
        units["L3"] = {"kind": "load", "bus": "MV3", "p_mw": _v(5.0), "pf": _v(0.95)}
    return {
        "campus": {
            "name": "HAND",
            "f_hz": 50,
            "pcc": {
                "bus": "GRID",
                "vn_kv": 110.0,
                "vm_pu": _v(1.0),
                "sk_max_mva": _v(SK_GRID),
                "sk_min_mva": _v(SK_GRID),
                "rx_max": _v(0.0),
                "rx_min": _v(0.0),
            },
            "buses": buses,
            "transformers": trafos,
            "units": units,
            "compensation": [
                {
                    "name": n,
                    "kind": "capacitor_bank",
                    "bus": b,
                    "q_mvar": _v(Q_CAP),
                    "steps": 1,
                }
                for n, b in caps
            ],
        }
    }


def _hourly(campus):
    return pd.DataFrame(
        [
            {
                "unit_id": u,
                "period": 2030,
                "hour": 0,
                "p_mw": -5.0 if campus.units.at[u, "kind"] == "load" else 1.0,
                "status": 1,
            }
            for u in campus.units.index
        ]
    )


def _strength(spec):
    c = build_campus(spec)
    return _gc03_strength(c, _hourly(c))


def _at(table, poc):
    return table.set_index("poc").loc[poc]


# Hand calculation, per-MVA impedances (z = 1/S): the grid is 1/S_k at the PCC;
# a network transformer is K_T * vk / S_n with K_T = 0.95 c_max / (1 + 0.6 x_T)
# (IEC 60909-0 6.3.3, c_max = 1.1 above 1 kV); c_min = 1.0 above 1 kV (Table 1).
K_T = 0.95 * 1.1 / (1 + 0.6 * VK)
Z_G, Z_T = 1 / SK_GRID, K_T * VK / SN
SK_MV1 = 1 / (Z_G + Z_T / 2)  # two parallel transformers: 503.5629 MVA
SK_MV2 = 1 / (Z_G + Z_T)  # one transformer: 336.5079 MVA
SK_MV1_WORST = SK_MV2  # one of MV1's two transformers lost


def test_strength_matches_the_hand_calculation():
    per_poc, groups, method, _ = _strength(_spec())
    assert method == "full N-1"
    assert SK_MV1 == pytest.approx(503.5629, rel=1e-6) and SK_MV2 == pytest.approx(
        336.5079, rel=1e-6
    )
    mv1, mv2 = _at(per_poc, "MV1"), _at(per_poc, "MV2")
    assert mv1["sk_intact_mva"] == pytest.approx(SK_MV1, rel=1e-4)
    assert mv1["scr_intact"] == pytest.approx(SK_MV1 / P_PV, rel=1e-4)  # 10.0713
    assert mv1["escr_intact"] == pytest.approx(
        (SK_MV1 - Q_CAP) / P_PV, rel=1e-4
    )  # 9.8713
    assert mv1["scr_worst"] == pytest.approx(SK_MV1_WORST / P_PV, rel=1e-4)  # 6.7302
    assert mv2["scr_intact"] == pytest.approx(SK_MV2 / P_WT, rel=1e-4)  # 16.8254
    wscr = (SK_GRID * P_FC + SK_MV1 * P_PV + SK_MV2 * P_WT) / (P_FC + P_PV + P_WT) ** 2
    assert groups.iloc[0]["wscr_intact"] == pytest.approx(wscr, rel=1e-4)  # 6.5574


def test_worst_outage_scr_is_never_above_intact():
    spec = _spec()
    spec["campus"]["transformers"]["T2B"] = _trafo("GRID", "MV2")  # no PoC islands
    per_poc, _, _, _ = _strength(spec)
    assert set(per_poc["poc"]) == {"GRID", "MV1", "MV2"}
    assert per_poc["scr_worst"].notna().all()
    assert (per_poc["scr_worst"] <= per_poc["scr_intact"] + 1e-9).all()
    for poc, p in (("MV1", P_PV), ("MV2", P_WT)):  # each PoC keeps one transformer
        assert _at(per_poc, poc)["scr_worst"] == pytest.approx(SK_MV2 / p, rel=1e-4)
        assert _at(per_poc, poc)["scr_worst"] < _at(per_poc, poc)["scr_intact"]


def test_the_fault_state_does_not_depend_on_the_hour():
    c = build_campus(_spec())
    one = _hourly(c)
    # an earlier first hour with ten times the load and every converter idle
    first = one.assign(status=0, p_mw=one["p_mw"] * 10)
    two = pd.concat([first, one.assign(hour=1)], ignore_index=True)
    a, b = _gc03_strength(c, one)[0], _gc03_strength(c, two)[0]
    pd.testing.assert_series_equal(a["sk_intact_mva"], b["sk_intact_mva"])
    pd.testing.assert_series_equal(a["sk_worst_mva"], b["sk_worst_mva"])


def test_scr_at_the_pcc_is_the_entered_fault_level_over_rated_power():
    grid = _at(_strength(_spec())[0], "GRID")
    assert grid["sk_intact_mva"] == pytest.approx(SK_GRID, rel=1e-9)
    assert grid["scr_intact"] == pytest.approx(
        SK_GRID / P_FC, rel=1e-9
    )  # 250, rated P, not the hour's 1 MW


def test_another_poc_s_converter_does_not_feed_the_fault_level():
    base = _at(_strength(_spec())[0], "MV1")["sk_intact_mva"]
    assert _at(_strength(_spec(wt_k=5.0))[0], "MV1")["sk_intact_mva"] == pytest.approx(
        base, rel=1e-9
    )


def test_fault_level_agrees_with_the_campus_short_circuit_engine():
    c = build_campus(_spec())
    per_poc = _gc03_strength(c, _hourly(c))[0]
    sc = campus_fault_levels(c, set()).set_index("bus")
    for bus in ("GRID", "MV1", "MV2"):
        sk = (
            math.sqrt(3) * float(sc.at[bus, "vn_kv"]) * float(sc.at[bus, "ikss_min_ka"])
        )
        assert _at(per_poc, bus)["sk_intact_mva"] == pytest.approx(sk, rel=5e-3)


def test_a_poc_below_1_kv_carries_c_min_and_says_so():
    spec = _spec(caps=())
    spec["campus"]["buses"]["LV"] = {"vn_kv": 0.4}
    spec["campus"]["transformers"]["TL"] = _trafo(
        "MV2", "LV", kv=0.4, sn=1000.0, vk=1.0
    )
    spec["campus"]["units"]["PVL"] = _ibr("pv", "LV", 1.0)
    per_poc = _strength(spec)[0]
    lv, mv2 = _at(per_poc, "LV"), _at(per_poc, "MV2")
    # a near-ideal transformer (1 % on 1000 MVA): the LV fault level is c_min = 0.90 over MV2's impedance
    z_tl = 0.01 / 1000.0 * 0.95 * 1.1 / (1 + 0.6 * 0.01)
    assert lv["sk_intact_mva"] == pytest.approx(0.90 / (1 / SK_MV2 + z_tl), rel=5e-4)
    assert str(lv["note"]).count(LV_C_NOTE) == 1
    assert LV_C_NOTE not in str(mv2["note"])


def test_a_bank_off_every_poc_is_subtracted_at_every_poc_and_named():
    per_poc, _, _, notes = _strength(
        _spec(caps=(("CAP1", "MV1"), ("CAP3", "MV3")), extra_bus=True)
    )
    assert _at(per_poc, "MV1")["q_c_mvar"] == pytest.approx(2 * Q_CAP)
    assert _at(per_poc, "MV2")["q_c_mvar"] == pytest.approx(Q_CAP)
    assert _at(per_poc, "MV2")["escr_intact"] == pytest.approx(
        (SK_MV2 - Q_CAP) / P_WT, rel=1e-4
    )
    assert sum("CAP3" in n and "subtracted at every PoC" in n for n in notes) == 1


def test_load_q_reaches_the_net_and_the_tables():
    c = build_campus(_spec())
    net, dispatch, loads, _ = _gc03_hour_net(
        c, _hourly(c)[["unit_id", "p_mw", "status"]], 0
    )
    q = 5.0 * math.tan(math.acos(0.95))
    assert float(net.load["q_mvar"].sum()) == pytest.approx(q)
    assert loads.set_index("bus").at["MV1", "q_mvar"] == pytest.approx(q)


def _switched_off(unit):
    c = build_campus(_spec())
    rows = _hourly(c)[["unit_id", "p_mw", "status"]]
    rows.loc[rows["unit_id"] == unit, "status"] = 0
    return _gc03_hour_net(c, rows, 0)


def test_a_switched_off_load_draws_nothing_in_the_net_and_the_tables():
    net, _, loads, _ = _switched_off("L1")
    assert float(net.load["p_mw"].abs().sum()) == 0.0
    assert float(net.load["q_mvar"].abs().sum()) == 0.0
    mv1 = loads.set_index("bus").loc["MV1"]
    assert (float(mv1["p_mw"]), float(mv1["q_mvar"])) == (0.0, 0.0)


def test_a_switched_off_converter_injects_nothing_in_the_net_and_the_tables():
    net, dispatch, _, _ = _switched_off("PV")
    pv = net.sgen[net.sgen["name"].astype(str) == "PV"].iloc[0]
    assert (float(pv["p_mw"]), float(pv["q_mvar"])) == (0.0, 0.0)
    row = dispatch.set_index("unit_id").loc["PV"]
    assert (float(row["p_mw"]), float(row["q_mvar"]), int(row["status"])) == (
        0.0,
        0.0,
        0,
    )
    # the units left on keep their power
    assert float(dispatch.set_index("unit_id").at["WT", "p_mw"]) == 1.0


def _pcc(tmp_path, p_mw):
    pd.DataFrame(
        {
            "period": 2030,
            "hour": range(len(p_mw)),
            "case": "intact",
            "converged": True,
            "p_mw": p_mw,
        }
    ).to_csv(tmp_path / LF_PCC_CSV, index=False)
    return _gc03_hours(tmp_path, [2030])[2030]


def test_a_period_that_never_exports_has_no_max_export_hour(tmp_path):
    assert _pcc(tmp_path, [5.0, 2.0, 8.0]) == [("max_import", 2), ("min_import", 1)]


def test_a_period_that_exports_names_its_max_export_hour(tmp_path):
    assert _pcc(tmp_path, [5.0, -3.0, 8.0]) == [("max_import", 2), ("max_export", 1)]


@pytest.mark.parametrize(
    "lost_mw, first",
    [
        ([9.0], [("max_import", 3)]),
        ([7.6], [("max_import", 3)]),  # less than the 8 MW solved, more than its 7.5
        ([7.5], []),
        ([1.5], []),
        ([1.4], [("min_import", 3)]),
        ([-1.0], [("max_export", 3)]),
        ([9.0, -1.0], [("max_import", 3), ("max_export", 4)]),
    ],
)
def test_an_hour_without_a_solution_is_screened_when_it_is_beyond_the_others(
    tmp_path, lost_mw, first
):
    solved, n = [5.0, 2.0, 8.0], 3 + len(lost_mw)
    base = {"period": 2030, "hour": range(n)}
    # the solutions have losses that the capacity expansion does not know: 0.5 MW
    model = [p - 0.5 for p in solved] + lost_mw
    pd.DataFrame({**base, "import_mw": model}).to_csv(
        tmp_path / "campus_pcc.csv", index=False
    )
    lost = [float("nan")] * len(lost_mw)
    ok = [True] * 3 + [False] * len(lost_mw)
    pd.DataFrame(
        {**base, "case": "intact", "converged": ok, "p_mw": solved + lost}
    ).to_csv(tmp_path / LF_PCC_CSV, index=False)
    got = _gc03_hours(tmp_path, [2030])[2030]
    assert got == [*first, ("max_import", 2), ("min_import", 1)]


def test_a_period_at_exactly_zero_exchange_does_not_export(tmp_path):
    assert _pcc(tmp_path, [5.0, 0.0]) == [("max_import", 0), ("min_import", 1)]


# --------------------------------------------------------------------------
# the campus run on the shared hub fixture
# --------------------------------------------------------------------------


@pytest.fixture
def sized(tmp_path):
    path = tmp_path / "network.nc"
    solved_hub(periods=[2030, 2040]).export_to_netcdf(str(path))
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(path).spec, path)
    rank_campus(run, k=1)
    size_campus(run)
    return run


def test_the_run_writes_both_csvs_and_islanding_is_never_skipped(sized):
    summary = strength_campus(sized)
    assert summary["basis"] == "static screen; binding answer is the RMS/EMT study"
    per_poc = pd.read_csv(sized / STRENGTH_CSV)
    assert (sized / STRENGTH_GROUPS_CSV).exists()
    assert set(per_poc["stage"].astype(str)) == {"2030", "2040"}
    # one transformer: its loss islands the PoC, reported and not evaluated, never dropped
    assert per_poc["islanding_outages"].str.contains("GRID-MV-1").all()
    assert per_poc["scr_worst"].isna().all() and (per_poc["scr_intact"] > 0).all()
    # rated P of the converters built: PV in 2030, PV + BESS in 2040
    assert per_poc.set_index("stage")["p_mw"].to_dict() == {2030: 20.0, 2040: 30.0}

    planning = planning_campus(sized)
    table = pd.read_csv(sized / PLANNING_CSV)
    # the hub imports in every hour, so its second hour is the least import, not an export
    assert set(table["hour_kind"]) == {"max_import", "min_import"}
    n = len(table[["period", "hour"]].drop_duplicates())
    hours = len(pd.read_csv(sized / "campus_pcc.csv"))
    assert f"Judged at the chosen hours only, {n} of {hours}." in planning["notes"]
    trafo = table[table["contingency_id"] == "GRID-MV-1"]
    assert len(trafo) and (trafo["verdict"] == "fail").all() and trafo["islanded"].all()
    assert planning["verdict"] == "fail" and planning["failures"] == len(trafo)
    assert planning["notes"].count(NO_EMERGENCY_NOTE) == 1
    # H5: and once in every row note
    assert (table["note"].fillna("").str.count(NO_EMERGENCY_NOTE) == 1).all()


def test_the_import_hour_is_the_voltage_stability_pick(sized):
    lf = {"pcc": pd.read_csv(sized / LF_PCC_CSV)}
    hours = _gc03_hours(sized, [2030, 2040])
    for period, picks in hours.items():
        assert (
            dict(picks)["max_import"]
            == _vs_period(
                {
                    **lf,
                    "bus": pd.DataFrame(
                        columns=["period", "case", "bus", "hour", "vm_pu"]
                    ),
                },
                "GRID",
                period,
                1e9,
            )[-1]
        )


def test_the_largest_import_is_screened_and_fails_when_it_has_no_solution(sized):
    """One hour of 2030 draws far more than the grid can carry."""
    hourly, pcc = campus_tables(sized)
    load = load_run_campus(sized).units.query("kind == 'load'").index[0]
    at = (hourly["period"] == 2030) & (hourly["hour"] == 1)
    more = 50000.0
    hourly.loc[at & (hourly["unit_id"] == load), "p_mw"] -= more
    pcc.loc[(pcc["period"] == 2030) & (pcc["hour"] == 1), "import_mw"] += more
    hourly.to_csv(sized / HOURLY_CSV, index=False)
    pcc.to_csv(sized / PCC_CSV, index=False)
    rank_campus(sized, k=2)
    size_campus(sized)
    assert _gc03_hours(sized, [2030])[2030][0] == ("max_import", 1)
    out = planning_campus(sized)
    assert out["verdict"] == "fail"
    assert out["not_converged"] == ["period 2030 hour 1 (max_import)"]
    assert any(
        n.startswith("period 2030: no load flow solution at hour 1 (")
        for n in out["notes"]
    )


def test_an_empty_set_is_not_evaluated_never_pass(sized):
    empty = pd.DataFrame(columns=["contingency_id", "kind", "element_ids", "order"])
    out = planning_campus(str(sized), contingencies=empty)  # a str run dir is taken too
    assert out["verdict"] == "not_evaluated"
    # every screened hour is named as having nothing to screen, never passed over
    assert out["unscreened"] and len(out["unscreened"]) == sum(
        "no contingency to screen" in n for n in out["notes"]
    )


def test_each_hour_is_screened_on_its_own_period_s_slice(sized, monkeypatch):
    hourly = campus_tables(sized)[0]
    orig, seen = campus_study._gc03_hour_net, []

    def spy(campus, rows, hour):
        seen.append((hour, rows.copy()))
        return orig(campus, rows, hour)

    monkeypatch.setattr(campus_study, "_gc03_hour_net", spy)
    planning_campus(sized)
    picks = [
        (p, h) for p, hs in _gc03_hours(sized, [2030, 2040]).items() for _, h in hs
    ]
    assert [h for h, _ in seen] == [h for _, h in picks]
    for (period, hour), (_, rows) in zip(picks, seen):
        want = hourly[(hourly["period"] == period) & (hourly["hour"] == hour)]
        pd.testing.assert_frame_equal(
            rows.reset_index(drop=True),
            want[["unit_id", "p_mw", "status"]].reset_index(drop=True),
        )


def test_an_imported_list_with_an_excluded_contingency_never_reads_pass(sized):
    net = load_run_campus(sized).net
    text = (
        "CONTINGENCY PV_OUT\n REMOVE MACHINE 1 FROM BUS 2\nEND\n"
        "CONTINGENCY GHOST\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 9\nEND\nEND\n"
    )
    imported = read_contingency_list(text, net, fmt="con")
    assert imported.excluded == ["GHOST"]
    summary = planning_campus(sized, contingencies=imported)
    table = pd.read_csv(sized / PLANNING_CSV)
    assert (
        set(table["contingency_id"]) == {"PV_OUT"}
        and (table["verdict"] == "pass").all()
    )
    assert summary["verdict"] == "incomplete" and summary["excluded"] == ["GHOST"]


_GHOST_CON = (
    "CONTINGENCY PV_OUT\n REMOVE MACHINE 1 FROM BUS 2\nEND\n"
    "CONTINGENCY GHOST\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 9\nEND\nEND\n"
)


def test_a_stored_list_is_read_onto_the_run_campus_and_never_reads_pass(
    sized, tmp_path
):
    stored = tmp_path / "tso.con"
    stored.write_text(_GHOST_CON)
    summary = planning_campus(sized, contingencies=stored, source="tso.con")
    assert summary["verdict"] == "incomplete" and summary["excluded"] == ["GHOST"]
    assert summary["source"] == "TSO list tso.con"
    assert summary["unmatched"] == [
        {
            "contingency_id": "GHOST",
            "line": 5,
            "element": summary["unmatched"][0]["element"],
            "reason": "unknown_circuit",
        }
    ]
    assert "BRANCH" in summary["unmatched"][0]["element"]
    assert set(pd.read_csv(sized / PLANNING_CSV)["contingency_id"]) == {"PV_OUT"}


def test_a_stored_list_reads_as_the_imported_object_does(sized, tmp_path):
    net = load_run_campus(sized).net
    expected = read_contingency_list(_GHOST_CON, net, fmt="con")
    stored = tmp_path / "tso.con"
    stored.write_text(_GHOST_CON)
    a = planning_campus(sized, contingencies=stored)
    b = planning_campus(sized, contingencies=expected)
    assert a["source"] == b["source"] == "TSO list"
    assert a["excluded"] == b["excluded"] and a["unmatched"] == b["unmatched"]


def test_a_marked_stored_list_without_its_map_is_refused(sized, tmp_path):
    from gridspine.handoff.contingencies import CON_MARK

    stored = tmp_path / "tso.con"
    stored.write_text(f"{CON_MARK}\n" + _GHOST_CON)
    with pytest.raises(ContractError, match="conmap"):
        planning_campus(sized, contingencies=stored)


def test_a_top_level_unsupported_command_is_carried_with_its_line(sized, tmp_path):
    stored = tmp_path / "tso.con"
    stored.write_text(
        "CONTINGENCY PV_OUT\n REMOVE MACHINE 1 FROM BUS 2\nEND\nSINGLE BRANCH IN AREA 1\nEND\n"
    )
    summary = planning_campus(sized, contingencies=stored)
    assert summary["verdict"] != "pass" and summary["excluded"] == ["line 4"]
    assert [
        (u["contingency_id"], u["line"], u["reason"]) for u in summary["unmatched"]
    ] == [("", 4, "unsupported")]
    json.dumps(summary)  # the summary is written as JSON by the app


def test_the_campus_n1_summary_is_unchanged_by_the_tso_list(sized):
    summary = planning_campus(sized)
    assert list(summary) == [
        "verdict",
        "cases",
        "failures",
        "excluded",
        "not_converged",
        "unscreened",
        "source",
        "profile",
        "notes",
        "rules",
    ]
    assert (
        summary["source"] == "campus N-1 (branches and units)"
        and summary["excluded"] == []
    )


@pytest.mark.parametrize(
    "row, verdict",
    [
        (
            {"stage2_verdict": "pass", "angle_verdict": "pass", "load_lost_mw": 0.0},
            "pass",
        ),
        (
            {
                "stage2_verdict": "not_solved",
                "angle_verdict": "not_solved",
                "load_lost_mw": 0.0,
            },
            "fail",
        ),
        (
            {"stage2_verdict": "fail", "angle_verdict": "pass", "load_lost_mw": 0.0},
            "fail",
        ),
        (
            {"stage2_verdict": "pass", "angle_verdict": "fail", "load_lost_mw": 0.0},
            "fail",
        ),
        (
            {"stage2_verdict": "pass", "angle_verdict": "unknown", "load_lost_mw": 0.5},
            "fail",
        ),
        (
            {"stage2_verdict": "pass", "angle_verdict": "pass", "load_lost_mw": 1e-3},
            "pass",
        ),
    ],
    ids=[
        "passes",
        "not-converged-fails",
        "stage2-fails",
        "angle-fails",
        "load-lost-fails",
        "load-lost-at-tolerance-passes",
    ],
)
def test_case_verdict_fails_closed(row, verdict):
    assert _gc03_case_verdict(row) == verdict


def test_hourly_tables_are_unchanged_by_the_steps(sized):
    before = campus_tables(sized)[0].copy()
    planning_campus(sized)
    strength_campus(sized)
    pd.testing.assert_frame_equal(campus_tables(sized)[0], before)


def test_a_base_case_that_does_not_converge_fails(sized, monkeypatch):
    from gridspine.static import planning_criteria
    from gridspine.static.contingency import BaseCaseNotConverged

    def boom(*a, **k):
        raise BaseCaseNotConverged("base case does not converge")

    monkeypatch.setattr(planning_criteria, "screen_planning", boom)
    out = planning_campus(sized)
    assert out["verdict"] == "fail" and out["cases"] == 0 and out["not_converged"]


def test_a_period_with_no_converged_hour_fails(sized):
    pcc = pd.read_csv(sized / LF_PCC_CSV)
    pcc.loc[pcc["period"] == 2040, "converged"] = False
    pcc.to_csv(sized / LF_PCC_CSV, index=False)
    out = planning_campus(
        sized,
        contingencies=pd.DataFrame(
            columns=["contingency_id", "kind", "element_ids", "order"]
        ),
    )
    # nothing screened at all, but the failed intact flow is a violation
    assert out["verdict"] == "fail" and out["not_converged"] == ["period 2040"]


def test_a_poc_at_exactly_1_kv_is_low_voltage_and_says_so():
    spec = _spec(caps=())
    spec["campus"]["buses"]["LV"] = {"vn_kv": 1.0}
    spec["campus"]["transformers"]["TL"] = _trafo(
        "MV2", "LV", kv=1.0, sn=1000.0, vk=1.0
    )
    spec["campus"]["units"]["PVL"] = _ibr("pv", "LV", 1.0)
    lv = _at(_strength(spec)[0], "LV")
    # E2-08: 1 kV is low voltage in every study, so c_min = 0.90 there
    z_tl = 0.01 / 1000.0 * 0.95 * 1.1 / (1 + 0.6 * 0.01)
    assert lv["sk_intact_mva"] == pytest.approx(0.90 / (1 / SK_MV2 + z_tl), rel=5e-4)
    assert str(lv["note"]).count(LV_C_NOTE) == 1


def test_source_tags_come_from_the_spec():
    params = pd.DataFrame(
        [
            ("WT", "k_sc", "measured"),
            ("WT", "rx_sc", "vendor sheet"),
            ("PV", "k_sc", "assumed"),
        ],
        columns=["element", "param", "source"],
    )
    c = SimpleNamespace(params=params)
    assert _gc03_source(c, "WT", "k_sc") == "measured"  # a template tag is kept
    # the templates have no word for it: read as the weaker one (E7-07)
    assert _gc03_source(c, "WT", "rx_sc") == "assumed"
    assert _gc03_source(c, "PV", "rx_sc") == "assumed"  # not given
    assert _gc03_source(c, "XX", "k_sc") == "assumed"


def test_strength_refuses_a_normally_open_tie_and_a_campus_with_no_converter():
    with pytest.raises(ContractError, match="normally open"):
        campus_study._gc03_strength(SimpleNamespace(tie_normally_open=True), None)
    units = pd.DataFrame({"kind": ["load", "genset"], "bus": ["MV1", "MV1"]})
    with pytest.raises(ContractError, match="no converter-interfaced unit"):
        campus_study._gc03_strength(
            SimpleNamespace(tie_normally_open=False, units=units), None
        )


def test_the_strength_step_takes_a_str_run_dir(sized):
    assert strength_campus(str(sized))["pocs"]


def _patched_hour_net(monkeypatch, ratings):
    """Each call of ``_gc03_hour_net`` gives the trafos the next emergency rating column."""
    orig, calls = campus_study._gc03_hour_net, []

    def wrapped(*a, **k):
        out = orig(*a, **k)
        net = out[0]
        rated = ratings(len(calls))
        net.trafo["sn_mva_emergency"] = net.trafo["sn_mva"] if rated else float("nan")
        calls.append(rated)
        return out

    monkeypatch.setattr(campus_study, "_gc03_hour_net", wrapped)
    return calls


def test_an_all_nan_emergency_column_is_no_emergency_rating(sized, monkeypatch):
    _patched_hour_net(monkeypatch, lambda i: False)
    out = planning_campus(sized)
    assert out["notes"].count(NO_EMERGENCY_NOTE) == 1
    table = pd.read_csv(sized / PLANNING_CSV)
    assert (table["note"].fillna("").str.count(NO_EMERGENCY_NOTE) == 1).all()


def test_the_emergency_note_follows_each_hour_s_ratings(sized, monkeypatch):
    calls = _patched_hour_net(
        monkeypatch, lambda i: i == 0
    )  # only the first hour is rated
    out = planning_campus(sized)
    assert len(calls) > 1
    assert NO_EMERGENCY_NOTE not in out["notes"]  # some hour had a rating
    table = pd.read_csv(sized / PLANNING_CSV)
    first = (table["period"] == table["period"].min()) & (
        table["hour_kind"] == "max_import"
    )
    counts = table["note"].fillna("").str.count(NO_EMERGENCY_NOTE)
    assert (counts[first] == 0).all() and (counts[~first] == 1).all()


def test_an_hour_with_no_contingency_makes_an_otherwise_passing_screen_incomplete(
    sized, monkeypatch
):
    from gridspine.static import contingency_set

    orig, n = contingency_set.branch_contingencies, []

    def first_empty(net):
        n.append(1)
        return orig(net).iloc[0:0] if len(n) == 1 else orig(net)

    monkeypatch.setattr(contingency_set, "branch_contingencies", first_empty)
    monkeypatch.setattr(
        contingency_set, "unit_contingencies", lambda reg: pd.DataFrame()
    )
    monkeypatch.setattr(campus_study, "_gc03_case_verdict", lambda r: "pass")
    out = planning_campus(sized)
    assert out["cases"] > 0 and out["failures"] == 0
    assert out["verdict"] == "incomplete" and len(out["unscreened"]) == 1


def test_the_planning_csv_leads_with_its_key_columns(sized):
    planning_campus(sized)
    cols = pd.read_csv(sized / PLANNING_CSV).columns
    assert list(cols[:6]) == [
        "period",
        "hour_kind",
        "contingency_id",
        "kind",
        "hour",
        "verdict",
    ]


# A genset in S_k''min (GC-13, GK A G1-G7). Sized so that the genset, its
# K_G and the network K_T each move S_k'' at MV2 by far more than 0.5 %.
XD_GEN, S_GEN, RX_GEN, VK_T2 = 0.05, 12.5, 0.1, 0.20
GENSET = {
    "kind": "genset",
    "p_mw": _v(10.0),
    "s_mva": _v(S_GEN),
    "xd_pp": _v(XD_GEN),
    "rx_sc": _v(RX_GEN),
}
PINS = json.loads(
    (Path(__file__).parent / "fixtures" / "gc13_master_pins.json").read_text()
)


def _genset_spec(bus, vk_t2=VK_T2):
    spec = _spec(extra_bus=True)
    spec["campus"]["transformers"]["T2"]["vk_percent"] = _v(vk_t2 * 100)
    spec["campus"]["units"]["GEN"] = {**GENSET, "bus": bus}
    return spec


def _genset_notes(notes):
    return [n for n in notes if "genset" in n]


def _sk_mv2_by_hand(k_g=True, k_t=True, genset=True):
    """
    S_k'' at MV2 without pandapower, per MVA (U_n = U_rG = 20 kV, c_min
    = 1.0 above 1 kV): the grid c_min/S_k''min, T2 K_T·vk/S_n (its vkr of
    0.001 % neglected), in parallel with the genset K_G·(R + jX''d)/S_rG,
    K_G = c_max / (1 + x''d sin phi_rG), cos phi_rG 0.8 when the spec gives none.
    """
    kt = 0.95 * 1.1 / (1 + 0.6 * VK_T2) if k_t else 1.0
    z_grid = complex(0.0, 1.0 / SK_GRID + kt * VK_T2 / SN)
    if not genset:
        return 1 / abs(z_grid)
    kg = 1.1 / (1 + XD_GEN * 0.6) if k_g else 1.0
    z_gen = kg * complex(RX_GEN * XD_GEN, XD_GEN) / S_GEN
    return 1 / abs(1 / (1 / z_grid + 1 / z_gen))


def test_a_running_genset_adds_its_own_current_to_the_minimum_fault_level():
    c = build_campus(_genset_spec("MV2"))
    got = _gc03_strength(c, _hourly(c))
    hand = _sk_mv2_by_hand()
    # each part of the oracle moves it by more than the tolerance
    assert hand / _sk_mv2_by_hand(k_g=False) - 1 < -0.03  # K_G: -3.4 %
    assert hand / _sk_mv2_by_hand(k_t=False) - 1 > 0.02  # K_T: +2.6 %
    assert hand / _sk_mv2_by_hand(genset=False) - 1 > 1.0  # the genset: +110 %
    assert _at(got[0], "MV2")["sk_intact_mva"] == pytest.approx(hand, rel=5e-3)
    assert _genset_notes(got[3]) == [GENSET_SK_NOTE.format(period=2030, names="GEN")]


def _idle(hourly, how):
    """
    ``hourly`` over two hours, the genset producing in hour 0 only (or
    with no row, a NaN or a negative value in hour 1).
    """
    gen = hourly["unit_id"] == "GEN"
    one = hourly.assign(hour=1)
    if how == "missing":
        one = one[~gen]
    else:
        one = one.assign(
            p_mw=one["p_mw"].where(
                ~gen,
                {
                    "zero": 0.0,
                    "nan": math.nan,
                    "negative": -1.0,
                    "at_tolerance": P_TOL_MW,
                }[how],
            )
        )
    return pd.concat([hourly, one], ignore_index=True)


@pytest.mark.parametrize("how", ["zero", "nan", "negative", "at_tolerance", "missing"])
@pytest.mark.parametrize("bus", ["MV3", "MV2"])  # off every PoC, and on one
def test_a_genset_not_running_in_every_hour_adds_nothing(bus, how):
    spec = _genset_spec(bus)
    no_gen = copy.deepcopy(spec)
    del no_gen["campus"]["units"]["GEN"]
    base = _strength(no_gen)
    c = build_campus(spec)
    idle = _gc03_strength(c, _idle(_hourly(c), how))
    for poc in ("GRID", "MV1", "MV2"):
        assert _at(idle[0], poc)["sk_intact_mva"] == pytest.approx(
            _at(base[0], poc)["sk_intact_mva"], rel=1e-9
        )
    assert _genset_notes(idle[3]) == [GENSET_IDLE_NOTE.format(period=2030, names="GEN")]


def test_a_genset_not_built_adds_nothing_and_says_nothing():
    spec = _genset_spec("MV2")
    no_gen = copy.deepcopy(spec)
    del no_gen["campus"]["units"]["GEN"]
    base = _strength(no_gen)
    c = build_campus(spec)
    hourly = _hourly(c)
    gen = hourly["unit_id"] == "GEN"
    unbuilt = _gc03_strength(
        c,
        hourly.assign(status=(~gen).astype(int), p_mw=hourly["p_mw"].where(~gen, 0.0)),
    )
    for poc in ("GRID", "MV1", "MV2"):
        assert _at(unbuilt[0], poc)["sk_intact_mva"] == pytest.approx(
            _at(base[0], poc)["sk_intact_mva"], rel=1e-9
        )
    assert _genset_notes(unbuilt[3]) == [] and _genset_notes(base[3]) == []


def test_running_is_decided_per_period():
    c = build_campus(_genset_spec("MV2"))
    h = _hourly(c)
    gen = h["unit_id"] == "GEN"
    two = pd.concat(
        [h, h.assign(period=2035, p_mw=h["p_mw"].where(~gen, 0.0))], ignore_index=True
    )
    got = _gc03_strength(c, two)
    sk = got[0].set_index(["period", "poc"])["sk_intact_mva"]
    assert sk[(2030, "MV2")] == pytest.approx(_sk_mv2_by_hand(), rel=5e-3)
    assert sk[(2035, "MV2")] == pytest.approx(_sk_mv2_by_hand(genset=False), rel=5e-3)
    assert _genset_notes(got[3]) == [
        GENSET_SK_NOTE.format(period=2030, names="GEN"),
        GENSET_IDLE_NOTE.format(period=2035, names="GEN"),
    ]


def _outage_levels(monkeypatch, spec):
    """``_gc03_strength`` on ``spec``, with the N-1 table it judged."""
    from gridspine.static import strength_outages

    seen, orig = [], strength_outages.outage_fault_levels

    def spy(*a, **k):
        seen.append(orig(*a, **k))
        return seen[-1]

    monkeypatch.setattr(strength_outages, "outage_fault_levels", spy)
    c = build_campus(spec)
    _gc03_strength(c, _hourly(c))
    return seen[0].outages


def test_an_outage_of_the_genset_feed_takes_its_contribution_away(monkeypatch):
    # GEN on MV3 hangs on T3 alone: with T3 out it feeds no PoC
    spec = _genset_spec("MV3")
    no_gen = copy.deepcopy(spec)
    del no_gen["campus"]["units"]["GEN"]
    got, base = _outage_levels(monkeypatch, spec), _outage_levels(monkeypatch, no_gen)
    feed = [o for o in got.index if str(o) == "GRID-MV3-1"]  # T3
    other = [o for o in got.index if str(o) == "GRID-MV1-1"]  # T1A
    assert len(feed) == 1 and len(other) == 1
    for poc in ("MV1", "MV2"):
        assert got.at[feed[0], poc] == pytest.approx(base.at[feed[0], poc], rel=1e-9)
        assert got.at[other[0], poc] > base.at[other[0], poc] * 1.01


def test_the_genset_template_round_trips_through_set_sc_params():
    from gridspine.ingest.pandapower_source import registry_from_net
    from gridspine.static.island_sc import genset_machine
    from gridspine.static.shortcircuit import set_sc_params

    c = build_campus(_genset_spec("MV2"))
    net = copy.deepcopy(c.net)
    i = net.sgen.index[net.sgen["name"] == "GEN"][0]
    g = genset_machine(c, net, i)
    net.sgen.drop(index=net.sgen.index, inplace=True)
    templates = campus_study._gc03_templates(c, net)
    row = templates.units.loc["GEN"]
    assert row["model"] == "GENROU" and row["mbase_mva"] == pytest.approx(S_GEN)
    net.gen.loc[g, ["sn_mva", "xdss_pu", "rdss_ohm", "cos_phi"]] = (
        0.0  # set_sc_params must write them back
    )
    set_sc_params(net, registry_from_net(net), templates)
    got = net.gen.loc[g]
    assert got["sn_mva"] == pytest.approx(S_GEN) and got["xdss_pu"] == pytest.approx(
        XD_GEN
    )
    assert got["rdss_ohm"] == pytest.approx(RX_GEN * XD_GEN * 20.0**2 / S_GEN)
    assert got["cos_phi"] == pytest.approx(0.8) and got["vn_kv"] == pytest.approx(20.0)


def test_a_campus_without_a_genset_keeps_its_strength_output_byte_equal():
    # pinned from master d0d98072 (before GC-13), tests/gridspine/fixtures/gc13_master_pins.json
    per_poc, groups, method, notes = _strength(_spec(extra_bus=True))
    pin = PINS["strength_no_genset"]
    assert per_poc.to_csv(index=False) == pin["per_poc"]
    assert groups.to_csv(index=False) == pin["groups"]
    assert method == pin["method"] and notes == pin["notes"]


def test_a_genset_behind_its_own_unit_transformer_takes_k_so_and_drops_out_with_it(
    monkeypatch,
):
    from tests.gridspine.test_island_schema import genset

    def spec(unit_trafo):
        s = _genset_spec("MV3")
        g = genset()
        g["unit_transformer"], g["unit_transformer_oltc"] = unit_trafo, False
        s["campus"]["units"]["GEN"]["island"] = g
        return s

    no_gen = copy.deepcopy(spec(False))
    del no_gen["campus"]["units"]["GEN"]
    base = _outage_levels(monkeypatch, no_gen)
    network = _outage_levels(monkeypatch, spec(False))
    unit = _outage_levels(monkeypatch, spec(True))
    # T3 a power station unit: K_SO in place of K_G and T3's own K_T
    assert unit.at["GRID-MV1-1", "GRID"] > base.at["GRID-MV1-1", "GRID"] * 1.05
    assert unit.at["GRID-MV1-1", "GRID"] != pytest.approx(
        network.at["GRID-MV1-1", "GRID"], rel=1e-4
    )
    # its step-up out: the genset is cut off
    for poc in ("GRID", "MV1", "MV2"):
        assert unit.at["GRID-MV3-1", poc] == pytest.approx(
            base.at["GRID-MV3-1", poc], rel=1e-9
        )


# GC-08h: two running gensets of different x''d on one bus. pandapower takes
# one K_G per bus (the last gen's); IEC 60909-0 corrects each machine by its own.
XD_GEN2, S_GEN2 = 0.15, 8.0


def _two_gensets_spec(order):
    spec = _genset_spec("MV2")
    gen2 = {
        **GENSET,
        "bus": "MV2",
        "p_mw": _v(6.0),
        "s_mva": _v(S_GEN2),
        "xd_pp": _v(XD_GEN2),
    }
    both = {"GEN": spec["campus"]["units"].pop("GEN"), "GEN2": gen2}
    for uid in order:
        spec["campus"]["units"][uid] = both[uid]
    return spec


def _sk_mv2_two_gensets_by_hand(k_g_of=None):
    """
    S_k'' at MV2 per MVA: the grid and T2 as in ``_sk_mv2_by_hand``, in
    parallel with each genset behind its own K_G (or, with ``k_g_of``, both
    behind that unit's K_G: pandapower's bus-wide correction).
    """
    kt = 0.95 * 1.1 / (1 + 0.6 * VK_T2)
    y = 1 / complex(0.0, 1.0 / SK_GRID + kt * VK_T2 / SN)
    units = {"GEN": (XD_GEN, S_GEN), "GEN2": (XD_GEN2, S_GEN2)}
    for xd, sn in units.values():
        kg = 1.1 / (1 + (units[k_g_of][0] if k_g_of else xd) * 0.6)
        y += 1 / (kg * complex(RX_GEN * xd, xd) / sn)
    return abs(y)


@pytest.mark.parametrize("order", [("GEN", "GEN2"), ("GEN2", "GEN")])
def test_two_running_gensets_on_one_bus_give_the_iec_sum_of_admittances(
    order, monkeypatch
):
    """
    Red before GC-08h: each order takes the last unit's K_G for both, one
    of them low (the unsafe side). The parameter table keeps the as-built
    x''d and cos phi of each.
    """
    hand = _sk_mv2_two_gensets_by_hand()
    for last in ("GEN", "GEN2"):  # the bus-wide K_G is off by more than the tolerance
        assert abs(_sk_mv2_two_gensets_by_hand(k_g_of=last) / hand - 1) > 5e-3
    seen = []
    real = strength_outages.outage_fault_levels

    def spy(net, dispatch, loads, hour, registry, templates, *a, **kw):
        seen.append(templates.params.set_index(["unit_id", "param"])["value"])
        return real(net, dispatch, loads, hour, registry, templates, *a, **kw)

    monkeypatch.setattr(strength_outages, "outage_fault_levels", spy)
    c = build_campus(_two_gensets_spec(order))
    got = _gc03_strength(c, _hourly(c))
    assert _at(got[0], "MV2")["sk_intact_mva"] == pytest.approx(hand, rel=5e-3)
    assert _genset_notes(got[3]) == [
        GENSET_SK_NOTE.format(period=2030, names="GEN, GEN2")
    ]
    (params,) = seen
    for uid, xd in (("GEN", XD_GEN), ("GEN2", XD_GEN2)):
        assert params[(uid, "xd_pp")] == pytest.approx(xd)
        assert params[(uid, "cos_phi")] == pytest.approx(0.8)


def test_a_series_cap_bypass_outage_folds_the_gensets_it_fuses(monkeypatch):
    """
    GC-08i: an unprotected series capacitor between two genset buses stays
    in the intact fault net, so each genset is alone on its bus, as built.
    Its N-1 is its bypass, a closed bus-bus switch that fuses the two buses
    into one pandapower bus: that outage folds each genset's own K_G.
    """
    spec = _two_gensets_spec(("GEN", "GEN2"))
    c = spec["campus"]
    c["buses"]["MV2C"] = {"vn_kv": 20.0}
    c["units"]["GEN2"]["bus"] = "MV2C"
    c["series_capacitors"] = {
        "SC1": {
            "from_bus": "MV2",
            "to_bus": "MV2C",
            "xc_ohm": _v(0.5),
            "protection": "none",
        }
    }
    seen = {}
    real = strength_outages._solve

    def spy(net, bus_idx, buses, what):
        seen[what] = net.gen.set_index("name")[["xdss_pu", "cos_phi"]].copy()
        return real(net, bus_idx, buses, what)

    monkeypatch.setattr(strength_outages, "_solve", spy)
    camp = build_campus(spec)
    _gc03_strength(camp, _hourly(camp))
    as_built = {"GEN": XD_GEN, "GEN2": XD_GEN2}
    for uid, xd in as_built.items():
        assert seen["the intact network"].at[uid, "xdss_pu"] == pytest.approx(xd)
        assert seen["the intact network"].at[uid, "cos_phi"] == pytest.approx(0.8)
        assert seen["outage MV2-MV2C-1"].at[uid, "xdss_pu"] == pytest.approx(
            xd / (1 + xd * 0.6)
        )
        assert seen["outage MV2-MV2C-1"].at[uid, "cos_phi"] == 1.0
    for what, gens in seen.items():  # no other outage fuses them
        if what not in ("outage MV2-MV2C-1", "the intact network"):
            assert list(gens["cos_phi"]) == [0.8, 0.8], what
