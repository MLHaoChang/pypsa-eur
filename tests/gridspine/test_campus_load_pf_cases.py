"""The campus verdicts at another load power factor (LOAD-PF-1). The oracle is the
test campus solved directly in pandapower, never the code under test."""

import copy
import re
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
import gridspine.static.campus_load_pf as clp
from gridspine.static.campus_load_pf import (
    COLUMNS,
    LOAD_COLUMNS,
    load_pf_cases,
    lower_pf,
    unity_hours,
    with_load_pf,
)
from gridspine.static.campus_reactive import ReactiveRequirement, supplier_rating
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_flow import rows
from tests.gridspine.test_campus_invest import WIDE, solve_direct, wide_cable_spec

PROFILE = load_grid_code("eu_rfg_dcc_ce")
OFF = {"BESS1": 0, "GEN1": 0}
HEAVY = {"DC_LOAD": -50.0, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}
SUNNY = {"DC_LOAD": -20.0, "BESS1": 0.0, "PV1": 15.0, "GEN1": 0.0}
LIGHT = {"DC_LOAD": -2.0, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}
PLAIN = {"DC_LOAD": -30.0, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}
HOURS = {1: HEAVY, 2: SUNNY, 3: LIGHT, 4: PLAIN}
TRAFOS = [(40.0, 12.0), (40.0, 12.0)]


def spec(pf=0.95, source="assumed", kind=None, sn=None):
    out = wide_cable_spec()
    load = out["campus"]["units"]["DC_LOAD"]
    load["pf"] = t(pf, source)
    if kind:
        load["load_kind"] = {"value": kind, "source": "template"}
    for tr in out["campus"]["transformers"].values():
        tr["vn_lv_kv"] = t(20.0)
        if sn:
            tr["sn_mva"] = t(sn)
    return out


def table():
    return pd.concat(
        [rows(h, OFF, 2030, k) for k, h in HOURS.items()], ignore_index=True
    )


METRICS = pd.DataFrame(
    [
        {"period": 2030, "hour": k, "consumption_mw": -h["DC_LOAD"]}
        for k, h in HOURS.items()
    ]
)
SELECTION = pd.DataFrame(
    [
        {"period": 2030, "hour": 1, "reasons": ["max_import_mw", "max_consumption_mw"]},
        {"period": 2030, "hour": 2, "reasons": ["max_renewable_mw"]},
    ]
)


def cases(s=None, req=WIDE, k=1, **kw):
    return load_pf_cases(
        s or spec(), table(), METRICS, SELECTION, req, PROFILE, k=k, **kw
    )


def check(out, case, name):
    got = out["checks"]
    (r,) = got[(got["case"] == case) & (got["check"] == name)].to_dict("records")
    return r


def solved(hour, pf, sn=40.0):
    """Intact and each N-1 case of one hour."""
    trafos = [(sn, 12.0)] * 2
    return [solve_direct(HOURS[hour], trafos, out=o, pf=pf) for o in (None, 0, 1)]


# --- which load moves, and to what -------------------------------------------


@pytest.mark.parametrize(
    "kind, afe, pf, want",
    [
        ("it", False, 0.98, 0.95),
        ("electrolysis", False, 0.95, 0.82),
        ("electrolysis", True, 0.95, None),
        ("cooling", False, 0.95, 0.90),
        (None, False, 0.95, 0.90),
        ("not_stated", False, 0.98, 0.90),
        ("it", False, 0.95, None),
        ("process", False, 0.85, None),
    ],
)
def test_the_lower_value_follows_the_kind_and_is_never_above_the_loads_own(
    kind, afe, pf, want
):
    unit = {"pf": t(pf)} | (
        {"load_kind": {"value": kind, "source": "user"}} if kind else {}
    )
    assert lower_pf(unit, afe) == want


def test_only_assumed_loads_move_and_the_spec_given_stays():
    s = spec(kind="electrolysis")
    units = s["campus"]["units"]
    units["DC_LOAD"]["pypsa_name"] = "ely"
    units["GIVEN"] = {
        "kind": "load",
        "bus": "MV1",
        "p_mw": t(3.0),
        "pf": t(0.93, "datasheet"),
    }
    before = copy.deepcopy(s)
    out, loads = with_load_pf(s, "lower")
    assert s == before
    assert loads == [
        {
            "case": "lower",
            "unit": "DC_LOAD",
            "load_kind": "electrolysis",
            "project_kind": None,
            "pf": 0.95,
            "pf_case": 0.82,
            "basis": "simulated",
        }
    ]
    assert (
        out["campus"]["units"]["GIVEN"] == units["GIVEN"]
        and out["campus"]["units"]["GEN1"] == units["GEN1"]
    )
    assert with_load_pf(s, "lower", {"ely"}) == (
        s,
        [],
    )  # an active front end has no lower value
    assert with_load_pf(s, "unity", {"ely"})[1][0]["pf_case"] == 1.0
    with pytest.raises(ContractError, match="unknown load power factor case 'leading'"):
        with_load_pf(s, "leading")


def test_the_projects_kind_now_sets_the_lower_value_and_the_file_keeps_its_number():
    s = spec(pf=0.98, kind="it")
    assert with_load_pf(s, "lower")[1][0]["pf_case"] == 0.95
    out, (row,) = with_load_pf(s, "lower", project_kinds={"DC_LOAD": "cooling"})
    assert row == {
        "case": "lower",
        "unit": "DC_LOAD",
        "load_kind": "it",
        "project_kind": "cooling",
        "pf": 0.98,
        "pf_case": 0.90,
        "basis": "assumed",
    }
    assert out["campus"]["units"]["DC_LOAD"]["pf"]["value"] == 0.90


def test_a_new_row_of_the_compliance_table_is_read_without_naming_it(monkeypatch):
    real = clp._compliance

    def more(*a):
        row = {
            "check": "switch_loading",
            "status_as_is": "fail",
            "status_with_measures": "pass",
            "value": 120.0,
            "limit": 100.0,
            "unit": "%",
        }
        return pd.concat([real(*a), pd.DataFrame([row])], ignore_index=True)

    monkeypatch.setattr(clp, "_compliance", more)
    out = cases()
    assert check(out, "lower", "switch_loading")["status"] == "fail"
    assert not {"switchgear", "pcc_voltage"} & set(out["checks"]["check"])
    assert set(out["checks"].query("case == 'unity'")["check"]) == {
        "campus_voltage",
        "pcc_reactive",
    }


def test_other_plant_a_bare_number_and_a_load_already_there_do_not_move():
    s = spec(pf=1.0)
    units = s["campus"]["units"]
    units["GEN1"]["pf"] = t(0.8)
    units["PLAIN"] = {"kind": "load", "bus": "MV1", "p_mw": t(3.0), "pf": 0.9}
    out, loads = with_load_pf(s, "unity")
    assert loads == [] and out == s
    assert [r["unit"] for r in with_load_pf(s, "lower")[1]] == ["DC_LOAD"]


def test_a_site_that_is_only_its_connection_bus_has_no_campus_voltage_to_pass():
    s = spec()
    c = s["campus"]
    c["buses"], c["transformers"], c["cables"] = {}, {}, {}
    c["units"] = {"DC_LOAD": {**c["units"]["DC_LOAD"], "bus": "PCC"}}
    out = load_pf_cases(
        s, table().query("unit_id == 'DC_LOAD'"), METRICS, SELECTION, WIDE, PROFILE, k=1
    )
    for case in ("lower", "unity"):
        r = check(out, case, "campus_voltage")
        assert r["status"] == "unknown" and pd.isna(r["value"])
        assert check(out, case, "pcc_reactive")["status"] == "pass"


def test_a_site_whose_loads_all_have_a_given_value_has_no_case():
    out = cases(spec(source="datasheet"))
    assert out["checks"].empty and out["loads"].empty
    assert (
        tuple(out["checks"].columns) == COLUMNS
        and tuple(out["loads"].columns) == LOAD_COLUMNS
    )


# --- the hours ---------------------------------------------------------------


def test_the_unity_hours_are_the_export_and_renewable_ones_and_the_lowest_consumption_of_each_period():
    metrics = pd.concat([METRICS, METRICS.assign(period=2040)])
    assert unity_hours(metrics, SELECTION, 1) == [(2030, 2), (2030, 3), (2040, 3)]
    assert unity_hours(metrics, SELECTION, 2) == [
        (2030, 2),
        (2030, 3),
        (2040, 2),
        (2040, 3),
    ]


# --- the load flows ----------------------------------------------------------


def test_the_lower_case_is_the_full_load_flow_of_the_selected_hours():
    out = cases()
    nets = {(h, i): n for h in (1, 2) for i, n in enumerate(solved(h, 0.90))}
    loading = max(
        float(n.res_trafo["loading_percent"][n.trafo["in_service"]].max())
        for n in nets.values()
    )
    low = min(float(n.res_bus["vm_pu"].iloc[1:].min()) for n in nets.values())
    draw = max(float(nets[h, 0].res_ext_grid["q_mvar"].sum()) for h in (1, 2))
    cable = check(out, "lower", "cable_loading")
    assert cable["value"] == pytest.approx(
        max(float(n.res_line["loading_percent"].max()) for n in nets.values()), abs=1e-6
    )
    trafo, volt, q = (
        check(out, "lower", c)
        for c in ("transformer_loading", "campus_voltage", "pcc_reactive")
    )
    assert (
        trafo["value"] == pytest.approx(loading, abs=1e-6)
        and trafo["status"] == "fail"
        and loading > 100
    )
    assert (volt["side"], volt["limit"]) == ("low", 0.90) and volt[
        "value"
    ] == pytest.approx(low, abs=1e-8)
    assert volt["status"] == ("fail" if low < 0.90 else "pass")
    assert (q["side"], q["status"]) == ("drawing", "pass") and q[
        "value"
    ] == pytest.approx(draw, abs=1e-6)
    assert (volt["worst_hour"], q["worst_hour"], volt["worst_case"][:3]) == (
        1,
        1,
        "N-1",
    )


def test_an_overload_of_the_equipment_in_place_fails_although_a_larger_size_exists():
    assert check(cases(), "lower", "transformer_loading")["status"] == "fail"
    assert (
        check(cases(spec(sn=80.0)), "lower", "transformer_loading")["status"] == "pass"
    )


def test_the_profiles_own_campus_band_replaces_the_code_band():
    own = {
        **PROFILE,
        "campus_voltage": {
            "v_min": 0.97,
            "v_max": 1.02,
            "source": "assumed",
            "clause": "own",
        },
    }
    out = load_pf_cases(spec(sn=80.0), table(), METRICS, SELECTION, WIDE, own, k=1)
    assert (
        check(out, "lower", "campus_voltage")["limit"],
        check(out, "unity", "campus_voltage")["limit"],
    ) == (0.97, 1.02)
    assert check(out, "lower", "campus_voltage")["status"] == "fail"


def test_the_unity_case_reads_the_high_voltage_side_and_what_the_site_feeds_in():
    out = cases()
    nets = [n for h in (2, 3) for n in solved(h, 1.0)]
    high = max(float(n.res_bus["vm_pu"].iloc[1:].max()) for n in nets)
    volt = check(out, "unity", "campus_voltage")
    assert (volt["side"], volt["limit"], volt["status"]) == ("high", 1.10, "pass")
    assert volt["value"] == pytest.approx(high, abs=1e-8)
    assert set(out["checks"].query("case == 'unity'")["check"]) == {
        "campus_voltage",
        "pcc_reactive",
    }


def test_a_raised_grid_voltage_fails_the_unity_case_only():
    s = spec(sn=80.0)
    s["campus"]["pcc"]["vm_pu"] = t(1.105)
    out = cases(s)
    assert check(out, "unity", "campus_voltage")["status"] == "fail"
    assert check(out, "lower", "campus_voltage")["status"] == "pass"


def test_feeding_in_reactive_power_is_judged_at_unity_and_drawing_at_lower():
    s = spec(sn=80.0)
    s["campus"]["cables"]["CB1"]["c_nf_per_km"] = t(
        60000.0
    )  # a site that feeds in when the load draws none
    tight = ReactiveRequirement(1.0, "test band", "assumed")
    for uid in ("PV1", "BESS1", "GEN1"):  # no inverter to correct it
        del s["campus"]["units"][uid]
    hourly = table().query("unit_id == 'DC_LOAD'")
    out = load_pf_cases(s, hourly, METRICS, SELECTION, tight, PROFILE, k=1)
    q = check(out, "unity", "pcc_reactive")
    assert (q["side"], q["status"]) == ("feeding", "fail") and q["value"] > 1.0
    assert check(out, "lower", "pcc_reactive")["side"] == "drawing"


def test_the_reactive_dispatch_is_solved_again():
    running = {**HEAVY, "PV1": 10.0}
    hourly = rows(running, OFF, 2030, 1)
    q_free = float(solve_direct(running, TRAFOS, pf=0.90).res_ext_grid["q_mvar"].sum())
    req = ReactiveRequirement(q_free - 5.0, "test band", "assumed")
    out = load_pf_cases(
        spec(),
        hourly,
        METRICS.query("hour == 1"),
        SELECTION.iloc[:1],
        req,
        PROFILE,
        k=1,
    )
    q = check(out, "lower", "pcc_reactive")
    assert q["status"] == "pass" and q["value"] == pytest.approx(
        q_free - 5.0, abs=0.011
    )


def long_cable(km):
    s = spec()
    s["campus"]["cables"]["CB1"]["length_km"] = t(km)
    return s


def test_a_fail_in_a_solved_hour_stays_and_a_pass_with_an_unsolved_hour_is_not_judged():
    """25 km: at 0.90 the heavy hour has no solution, the sunny one is solved with a voltage below 0.9 pu."""
    out = cases(long_cable(25.0))
    said = "No load-flow solution in 3 cases: period 2030 hour 1 intact, period 2030 hour 1 N-1:TR1, period 2030 hour 1 N-1:TR2."
    v = check(out, "lower", "campus_voltage")
    assert (v["status"], v["worst_hour"], v["detail"]) == ("fail", 2, said) and v[
        "value"
    ] < 0.9
    assert [v[f"unsolved{x}"] for x in ("", "_period", "_hour", "_case")] == [
        3,
        2030,
        1,
        "intact",
    ]
    q = check(out, "lower", "pcc_reactive")
    assert (q["status"], q["detail"]) == (
        "unknown",
        "No load-flow solution in 1 case: period 2030 hour 1 intact.",
    )
    for name in ("transformer_loading", "cable_loading"):
        r = check(out, "lower", name)
        assert (
            r["status"] == "unknown" and r["value"] < 100 and r["detail"].endswith(said)
        ), name
    unity = out["checks"].query("case == 'unity'")  # every unity hour has a solution
    assert (
        set(unity["status"]) == {"pass"}
        and set(unity["detail"]) == {""}
        and set(unity["unsolved"]) == {0}
    )


def test_a_study_without_one_solved_hour_judges_nothing_and_says_so():
    out = cases(long_cable(60.0))["checks"].query("case == 'lower'")
    assert set(out["status"]) == {"unknown"} and out["value"].isna().all()
    assert [(c, x) for c, x in out[["check", "side"]].itertuples(index=False)][:2] == [
        ("campus_voltage", "low"),
        ("pcc_reactive", "drawing"),
    ]
    assert set(out["check"][2:]) == {
        "transformer_loading",
        "cable_loading",
        "pcc_q_band",
        "pcc_power_factor",
    }
    assert (
        out["detail"]
        .str.startswith("No load-flow solution in 6 cases: period 2030 hour 1 intact")
        .all()
    )


def test_a_unity_case_without_a_solution_names_only_its_own_two_checks():
    out = load_pf_cases(
        long_cable(400.0),
        table(),
        METRICS.query("hour == 2"),
        SELECTION.iloc[1:],
        WIDE,
        PROFILE,
        k=1,
    )
    out = out["checks"].query("case == 'unity'")
    assert [
        tuple(r) for r in out[["check", "side", "status"]].itertuples(index=False)
    ] == [("campus_voltage", "high", "unknown"), ("pcc_reactive", "feeding", "unknown")]


def demand(pf_file=0.82, source="user", **kw):
    row = {
        "unit": "DC_LOAD",
        "load": "cooling",
        "pf": pf_file,
        "source": source,
        "pf_project": 0.82,
        "p_mw": 14.0,
        "q_mvar": 9.9,
        "pf_lowest": 0.58,
        "q_leading_mvar": 0.0,
    }
    return pd.DataFrame([{**row, **kw}])


def test_a_stated_load_takes_the_lowest_power_factor_of_its_own_hours_at_lower_only():
    s = spec(pf=0.82, source="user")
    (row,) = with_load_pf(s, "lower", demands=demand())[1]
    assert (row["pf"], row["pf_case"], row["basis"]) == (0.82, 0.58, "stated")
    assert with_load_pf(s, "unity", demands=demand()) == (s, [])
    assert with_load_pf(s, "lower", demands=demand(pf_lowest=0.82)) == (
        s,
        [],
    )  # the Mvar follow the MW
    (row,) = with_load_pf(
        spec(pf=0.9, source="datasheet"), "lower", demands=demand(0.9, "datasheet")
    )[1]
    assert (row["pf_case"], row["basis"]) == (
        0.58,
        "stated",
    )  # the app writes that mark by itself too
    doc = spec(pf=0.9, source="measured")
    assert with_load_pf(doc, "lower", demands=demand(0.9, "measured")) == (doc, [])
    doc["campus"]["units"]["DC_LOAD"]["pypsa_name"] = "cooling"
    n = pd.DataFrame(
        {
            "p_mw": [14.0],
            "q_mvar": [9.9],
            "pf": [0.82],
            "pf_lowest": [0.58],
            "q_leading_mvar": [0.0],
        },
        index=["cooling"],
    )
    (named,) = clp.demand_table(doc, n).to_dict(
        "records"
    )  # but both values are in the result
    assert (named["pf"], named["source"], named["pf_project"]) == (
        0.9,
        "measured",
        0.82,
    )


def test_a_demand_changed_since_the_draft_is_tried_where_it_is_the_worse():
    s = spec(pf=0.95)  # drafted at the default, 0.82 typed afterwards
    (row,) = with_load_pf(s, "lower", demands=demand(pf_lowest=0.82))[1]
    assert (row["pf"], row["pf_case"], row["basis"]) == (0.95, 0.82, "stated")
    (row,) = with_load_pf(s, "lower", demands=demand(pf_lowest=0.93))[1]
    assert (row["pf_case"], row["basis"]) == (0.90, "assumed")


def test_a_pass_that_leaves_a_leading_demand_out_is_not_judged_and_a_fail_stays():
    checks = [*clp.LEADING_CHECKS, "transformer_loading"]
    table = pd.DataFrame(
        {
            "check": checks,
            "status_as_is": ["pass", "fail", "pass", "pass", "pass"],
            "status_with_measures": ["pass"] * 5,
            "detail": ["worst GRID.", "x", None, "y", "z"],
        }
    )
    out = clp.withhold_leading(table, demand(q_leading_mvar=2.0))
    assert list(out["status_as_is"]) == [
        "unknown",
        "fail",
        "unknown",
        "unknown",
        "pass",
    ]
    assert list(out["status_with_measures"]) == ["unknown"] * 4 + ["pass"]
    said = "Not judged, because the campus file leaves out a leading reactive demand: cooling (2 Mvar)."
    assert list(out["detail"]) == [
        f"worst GRID. {said}",
        f"x. {said}",
        said,
        f"y. {said}",
        "z",
    ]
    for source in ("datasheet", "measured", "assumed"):
        pd.testing.assert_frame_equal(
            clp.withhold_leading(table, demand(source=source, q_leading_mvar=2.0)), out
        )
    for same in (demand(), None):
        pd.testing.assert_frame_equal(clp.withhold_leading(table, same), table)


def test_a_pass_that_needs_the_inverters_says_how_many_mvar_and_on_what_rating():
    """The need is the direct load flow's draw above the band; without that need the row says nothing."""
    running = {**HEAVY, "PV1": 10.0}
    q_free = float(solve_direct(running, TRAFOS, pf=0.90).res_ext_grid["q_mvar"].sum())
    args = (rows(running, OFF, 2030, 1), METRICS.query("hour == 1"), SELECTION.iloc[:1])
    s = spec()
    kinds = {uid: u["kind"] for uid, u in s["campus"]["units"].items()}
    for uid, kind in kinds.items():  # one inverter only, so its rating is the one named
        if kind != "load" and uid != "PV1":
            del s["campus"]["units"][uid]
    s["campus"]["units"]["PV1"]["s_mva"] = t(
        float(s["campus"]["units"]["PV1"]["p_mw"]["value"]) / 0.8, "datasheet"
    )
    args = (args[0][args[0]["unit_id"].isin(["DC_LOAD", "PV1"])], *args[1:])
    (row,) = [
        r
        for r in load_pf_cases(
            s, *args, ReactiveRequirement(q_free - 5.0, "band", "assumed"), PROFILE, k=1
        )["checks"].to_dict("records")
        if r["check"] == "pcc_reactive" and r["case"] == "lower"
    ]
    assert row["status"] == "pass"
    mvar = re.fullmatch(
        r"with (\d+\.\d) Mvar from the site's inverters \(rated power factor 0\.8, datasheet\)",
        row["detail"],
    )
    assert (row["own_mvar"], row["own_units"], row["own_rating"]) == (
        float(mvar[1]),
        "inverters",
        "rated power factor 0.8, datasheet",
    )
    assert mvar and 4.0 < float(mvar[1]) < 6.5  # 5 Mvar, less the losses it saves
    (row,) = [
        r
        for r in load_pf_cases(s, *args, WIDE, PROFILE, k=1)["checks"].to_dict(
            "records"
        )
        if r["check"] == "pcc_reactive" and r["case"] == "lower"
    ]
    assert (row["status"], row["detail"]) == ("pass", "")


def test_feeding_in_needs_the_inverters_too_and_the_hour_that_needs_them_most_is_named():
    """At unity a capacitive cable feeds in; the inverters take the Mvar above the band, a little more at less load."""
    s = spec(sn=80.0)
    s["campus"]["cables"]["CB1"]["c_nf_per_km"] = t(60000.0)
    for uid in ("BESS1", "GEN1"):
        del s["campus"]["units"][uid]
    hourly = table().query("unit_id in ('DC_LOAD', 'PV1')").copy()
    hourly.loc[(hourly["unit_id"] == "PV1"), "p_mw"] = 10.0
    metrics = METRICS[METRICS["hour"].isin([2, 3])]
    free = check(
        load_pf_cases(s, hourly, metrics, SELECTION, WIDE, PROFILE, k=1),
        "unity",
        "pcc_reactive",
    )
    tight = ReactiveRequirement(free["value"] - 2.0, "band", "assumed")
    row = check(
        load_pf_cases(s, hourly, metrics, SELECTION, tight, PROFILE, k=1),
        "unity",
        "pcc_reactive",
    )
    assert (row["status"], row["side"], row["own_units"]) == (
        "pass",
        "feeding",
        "inverters",
    )
    assert row["own_mvar"] == pytest.approx(2.0, abs=0.3)


def test_the_hour_with_the_largest_need_gives_the_own_mvar():
    q = pd.DataFrame({"period": 2030, "hour": [1, 2, 3], "converged": True})
    units = pd.DataFrame(
        {"kind": ["pv", "genset"], "p_mw": [9.0, 8.0], "s_mva": [10.0, 10.0]},
        index=["PV1", "GEN1"],
    )
    params = pd.DataFrame(
        {"element": ["PV1", "GEN1"], "param": "s_mva", "source": "assumed"}
    )

    def study(*mvar):
        hours = {
            (2030, i): SimpleNamespace(
                q_inverters_mvar=x, unit_q={"PV1": x, "GEN1": 0.0}
            )
            for i, x in enumerate(mvar, 1)
        }
        return SimpleNamespace(
            q=q, reactive=hours, campus=SimpleNamespace(units=units, params=params)
        )

    drawing, feeding = (
        clp._own_mvar(study(1.0, 4.0, -6.0), 1.0),
        clp._own_mvar(study(1.0, 4.0, -6.0), -1.0),
    )
    assert (drawing["own_mvar"], feeding["own_mvar"]) == (4.0, 6.0)
    assert (
        drawing["own_units"] == "inverters"
        and drawing["own_rating"] == "rated power factor 0.9, assumed"
    )
    assert clp._own_mvar(study(0.0, 0.0, 0.0), 1.0) == {}


def test_an_exchange_no_correction_solves_is_not_judged():
    study = SimpleNamespace(
        q=pd.DataFrame(
            {
                "period": [2030],
                "hour": [1],
                "converged": [False],
                "q_final_mvar": [float("nan")],
            }
        )
    )
    assert clp._exchange("lower", study, WIDE)["status"] == "unknown"


def test_the_rating_names_every_power_factor_and_source_of_the_units_asked_for():
    s = spec()
    units = s["campus"]["units"]
    units["PV1"]["s_mva"] = t(float(units["PV1"]["p_mw"]["value"]) / 0.9, "datasheet")
    units["BESS1"]["s_mva"] = t(float(units["BESS1"]["p_mw"]["value"]) / 0.95)
    campus = build_campus(s)
    assert (
        supplier_rating(campus, ["PV1", "BESS1"])
        == "rated power factor 0.9 to 0.95, assumed, datasheet"
    )
    assert supplier_rating(campus, ["BESS1"]) == "rated power factor 0.95, assumed"
    assert supplier_rating(campus, ["DC_LOAD"]) == ""


def test_the_reason_stands_beside_the_verdict_it_changed():
    table = pd.DataFrame(
        {
            "check": ["campus_voltage"] * 2,
            "status_as_is": ["fail", "pass"],
            "detail": ["low", None],
            "status_with_measures": ["pass", "fail"],
            "detail_with_measures": [None, "high"],
        }
    )
    out = clp.withhold_leading(table, demand(q_leading_mvar=2.0))
    said = "Not judged, because the campus file leaves out a leading reactive demand: cooling (2 Mvar)."
    assert list(out["detail"]) == ["low", said] and list(
        out["detail_with_measures"]
    ) == [said, "high"]


def test_a_generator_named_like_a_load_has_no_demand():
    s = spec(pf=0.82, source="user")
    for uid in ("DC_LOAD", "PV1"):
        s["campus"]["units"][uid]["pypsa_name"] = "cooling"
    d = demand().set_index("load")[
        ["pf", "p_mw", "q_mvar", "pf_lowest", "q_leading_mvar"]
    ]
    assert list(clp.demand_table(s, d)["unit"]) == ["DC_LOAD"]


# --- the driver ----------------------------------------------------------------


def test_the_driver_reads_the_bought_equipment_and_the_projects_active_front_ends(
    tmp_path, monkeypatch
):
    from gridspine.drivers import campus_study as cs
    from tests.gridspine.test_campus_hourly import solved_hub

    n = solved_hub()
    n.links["harmonic_source"] = ""
    nc = tmp_path / "n.nc"
    n.export_to_netcdf(str(nc))
    draft = cs.draft_from_project(nc).spec
    (uid,) = (u for u, x in draft["campus"]["units"].items() if x["kind"] == "load")
    run = tmp_path / "run"
    cs.prepare_campus(run, draft, nc)
    cs.rank_campus(run, k=1)
    bare = cs.load_pf_campus(run, k=1)
    assert list(bare["loads"]["unit"]) == [uid, uid] and list(
        bare["loads"]["pf_case"]
    ) == [0.90, 1.0]
    selected = (run / cs.SELECTED_CSV).read_bytes()
    cs.size_campus(run)
    cs.invest_campus(run)
    out = cs.load_pf_campus(run, k=1)
    a, b = (check(x, "lower", "transformer_loading")["value"] for x in (bare, out))
    assert b / a == pytest.approx(
        80 / 63, rel=0.05
    )  # the study swaps the 80 MVA draft for 63 MVA
    assert "cable_loading" not in set(out["checks"]["check"])  # the hub has no cable
    assert (run / cs.SELECTED_CSV).read_bytes() == selected
    written = pd.read_csv(
        run / cs.LOAD_PF_CSV,
        keep_default_na=False,
        na_values={"value": [""], "limit": [""]},
    )
    assert list(written["check"]) == list(out["checks"]["check"]) and list(
        written["unit"]
    ) == list(out["checks"]["unit"])
    assert list(written["value"].dropna()) == pytest.approx(
        list(out["checks"]["value"].dropna())
    )
    assert len(pd.read_csv(run / cs.LOAD_PF_LOADS_CSV)) == 2

    n.links["harmonic_source"] = "active-front-end"
    seen = {}
    real = cs.load_pf_cases
    n.export_to_netcdf(str(nc))
    cs.prepare_campus(tmp_path / "run2", draft, nc)
    cs.rank_campus(tmp_path / "run2", k=1)
    monkeypatch.setattr(
        cs, "load_pf_cases", lambda *a, **kw: seen.update(kw) or real(*a, **kw)
    )
    cs.load_pf_campus(tmp_path / "run2", k=1)
    assert seen["active_front_ends"] == {"grid_import"}


@pytest.mark.parametrize("q", [-2.0, 2.0])
def test_a_leading_demand_reaches_the_written_verdicts(tmp_path, q):
    from gridspine.drivers import campus_study as cs
    from tests.gridspine.test_campus_hourly import solved_hub

    n = solved_hub()
    nc = tmp_path / "n.nc"
    n.export_to_netcdf(str(nc))
    names = {
        u["pypsa_name"]
        for u in cs.draft_from_project(nc).spec["campus"]["units"].values()
        if u["kind"] == "load"
    }
    (name,) = names & set(n.loads.index)
    n.loads.loc[name, "q_set"] = q
    n.export_to_netcdf(str(nc))
    run = tmp_path / "run"
    cs.prepare_campus(run, cs.draft_from_project(nc).spec, nc)
    cs.rank_campus(run, k=1)
    cs.size_campus(run)
    cs.invest_campus(run)
    out = cs.load_pf_campus(run, k=1)["checks"]
    want = "unknown" if q < 0 else "pass"
    for table, columns in (
        (cs.COMPLIANCE_CSV, ["status_as_is"]),
        (cs.COMPLIANCE_INVESTED_CSV, ["status_as_is", "status_with_measures"]),
    ):
        rows = pd.read_csv(run / table).set_index("check")
        for column in columns:
            assert set(rows.loc[["pcc_reactive", "campus_voltage"], column]) == {
                want
            }, (table, column)
        assert rows.at["transformer_loading", "status_as_is"] == "pass"
        assert (name in str(rows.at["campus_voltage", "detail"])) == (q < 0)
    assert set(
        out[out["check"].isin(["pcc_reactive", "campus_voltage"])]["status"]
    ) <= {want}
    row = pd.read_csv(run / cs.LOAD_DEMANDS_CSV).iloc[0]
    assert (row["load"], row["q_mvar"], row["q_leading_mvar"]) == (
        name,
        q,
        max(-q, 0.0),
    )
    n.loads.loc[name, "q_set"] = 0.0
    n.export_to_netcdf(str(nc))
    cs.prepare_campus(run, cs.draft_from_project(nc).spec, nc)
    assert (
        len(pd.read_csv(run / cs.LOAD_DEMANDS_CSV)) == 0
        and len(cs._load_demands(run)) == 0
    )


def test_a_missing_demand_table_is_refused_and_an_older_run_has_none(tmp_path):
    from gridspine.drivers import campus_study as cs

    (tmp_path / cs.CAMPUS_MANIFEST).write_text('{"load_demands": true}')
    with pytest.raises(ContractError, match="campus_load_demands.csv is missing"):
        cs._load_demands(tmp_path)
    (tmp_path / cs.CAMPUS_MANIFEST).write_text("{}")
    assert cs._load_demands(tmp_path) is None
