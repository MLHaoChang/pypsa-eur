"""A generating plant at its connection: the class rule, and the reactive check it is not judged by."""

import dataclasses
import json

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.drivers.campus_study import (
    draft_from_project,
    invest_campus,
    prepare_campus,
    rank_campus,
    size_campus,
)
from gridspine.ingest.campus import build_campus, is_generating_plant, site_class
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_compliance import RANGE_NOT_CHECKED
from gridspine.static.campus_flow import SizingCriteria
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.campus_reactive import (
    NONE_FOR_DEMAND,
    SIZED_FOR_DEMAND,
    ReactiveRequirement,
    requirement_from,
)
from tests.gridspine import test_campus_invest as ci
from tests.gridspine.test_campus_compliance import inputs, report
from tests.gridspine.test_campus_hourly import solved_hub
from tests.gridspine.test_campus_milp import CAP, PROFILE, TB, joint_case, joint_net


def u(kind, p=10.0):
    return {"kind": kind, "p_mw": {"value": p, "source": "assumed"}}


@pytest.mark.parametrize(
    "units, plant",
    [
        ({"w": u("wind"), "b": u("bess")}, True),
        ({"b": u("bess")}, True),  # charging is no load of its own
        (
            {"w": u("wind", 500.0), "l": u("load", 1.0)},
            False,
        ),  # exports far more than it imports
        ({"w": u("wind"), "l": u("load", 0.0)}, True),
        (
            {"w": {"kind": "wind", "p_mw": 5.0}, "l": {"kind": "load", "p_mw": 5.0}},
            False,
        ),  # plain numbers
    ],
)
def test_a_site_with_no_load_of_its_own_is_a_generating_plant(units, plant):
    assert is_generating_plant(units) is plant
    assert is_generating_plant(units, not plant) is (
        not plant
    )  # the campus file's answer wins


@pytest.mark.parametrize(
    "stated, load, text",
    [
        (None, 0.0, "calculated: no electrical load in the campus file"),
        (None, 5.0, "calculated: electrical load in the campus file: “l”"),
        (True, 0.0, "set in the campus file"),
        (True, 5.0, "set in the campus file, although it has electrical load: “l”"),
        (False, 0.0, "set in the campus file, although it has no electrical load"),
        (False, 5.0, "set in the campus file"),
    ],
)
def test_a_stated_class_names_what_contradicts_it_and_only_that(stated, load, text):
    assert site_class({"w": u("wind"), "l": u("load", load)}, stated).text == text


@pytest.mark.parametrize(
    "cap, ind, said",
    [
        (0.0, 0.0, None),
        (4.0, 0.0, "4 Mvar capacitive, 0 Mvar inductive"),
        (0.0, 3.0, "0 Mvar capacitive, 3 Mvar inductive"),
    ],
)
def test_the_row_names_a_recommended_bank_and_no_other(cap, ind, said):
    comp = inputs()["compensation"]
    comp = comp.assign(
        recommended_mvar=comp["direction"].map({"capacitive": cap, "inductive": ind})
    )
    req = {**inputs()["requirement"], "generating_plant": True, "site_class": "x"}
    detail = report(compensation=comp, requirement=req).loc["pcc_reactive", "detail"]
    assert ("Compensation recommended" in detail) is (said is not None)
    assert (SIZED_FOR_DEMAND in detail) is (said is not None)
    assert said is None or said in detail


def test_without_a_solved_hour_a_generating_plant_still_gets_no_demand_limit():
    reactive = inputs()["reactive"].assign(
        converged=False, q0_mvar=float("nan"), q_final_mvar=float("nan")
    )
    req = {**inputs()["requirement"], "generating_plant": True, "site_class": "x"}
    row = report(reactive=reactive, requirement=req).loc["pcc_reactive"]
    assert row["status_as_is"] == "unknown" and row["clause"] == ""
    assert row["detail"].startswith("Not checked: this site is a generating plant (x).")
    assert "No reactive exchange is known." in row["detail"]
    stated = report(reactive=reactive, requirement={**req, "pf": 0.95})
    assert "DCC" in stated.loc["pcc_reactive", "clause"]


@pytest.mark.parametrize("bad", ["yes", 1, "false"])
def test_a_stated_class_that_is_not_true_or_false_is_refused(bad):
    with pytest.raises(ContractError, match="generating_plant"):
        is_generating_plant({}, bad)


@pytest.mark.parametrize("q", [0.0, 25.0])
def test_a_generating_plant_neither_passes_nor_fails_the_demand_limit(q):
    reactive = inputs()["reactive"].assign(
        q0_mvar=[0.0, q], q_final_mvar=[0.0, q], compliant_without=[True, q == 0.0]
    )
    why = "calculated: no electrical load in the campus file"
    req = {**inputs()["requirement"], "generating_plant": True, "site_class": why}
    row = report(reactive=reactive, requirement=req).loc["pcc_reactive"]
    assert row["status_as_is"] == row["status_with_measures"] == "unknown"
    assert row["value"] == q and pd.isna(row["limit"]) and "DCC" not in row["clause"]
    assert (
        row["detail"].startswith("Not checked: this site is a generating plant")
        and "4 Mvar capacitive" in row["detail"]
        and SIZED_FOR_DEMAND in row["detail"]
        and f"a generating plant ({why})." in row["detail"]
    )
    demand = report(reactive=reactive).loc["pcc_reactive"]
    assert demand["status_as_is"] == ("pass" if q == 0.0 else "fail")


def _run(tmp_path, change=None, stated=None, pf=None, load_pf=0.8):
    """A study of the hub whose load draws enough reactive power to need compensation."""
    project = tmp_path / "network.nc"
    n = solved_hub(periods=[2030, 2040])
    if change:
        change(n)
    n.export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    if stated is not None:
        spec["campus"]["pcc"]["generating_plant"] = stated
    for unit in spec["campus"]["units"].values():
        if unit["kind"] == "load":
            unit["pf"] = {"value": load_pf, "source": "assumed"}
    run = tmp_path / "run"
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    return spec, run, size_campus(run, pf=pf)


def _export(n):
    for t in ("p0", "p1"):
        n.links_t[t]["grid_import"] = -n.links_t[t]["grid_import"]


def test_a_site_with_load_is_a_demand_site_and_its_draft_does_not_say_so(tmp_path):
    spec, _, out = _run(tmp_path)
    assert "generating_plant" not in spec["campus"]["pcc"]
    campus = build_campus(spec)
    assert not campus.site_class.generating_plant
    assert out["requirement"]["generating_plant"] is False
    assert out["requirement"]["site_class"] == campus.site_class.text
    assert campus.site_class.text.startswith(
        "calculated: electrical load in the campus file: "
    )
    assert out["compliance"].set_index("check").at["pcc_reactive", "status_as_is"] in (
        "pass",
        "fail",
    )
    assert "note" not in out["compensation"]


def test_a_generating_plant_is_not_judged_and_its_compensation_says_what_it_was_sized_for(
    tmp_path,
):
    spec, run, out = _run(tmp_path, stated=True)
    stored = json.loads((run / "campus_requirement.json").read_text())
    assert stored["generating_plant"] is True
    loads = [k for k, v in spec["campus"]["units"].items() if v["kind"] == "load"]
    # the override and the load it contradicts, both named
    assert stored["site_class"].startswith(
        "set in the campus file, although it has electrical load"
    )
    assert loads[0] in stored["site_class"]
    invested = invest_campus(run)
    for table in (out["compliance"], invested["compliance"]):
        row = table.set_index("check").loc["pcc_reactive"]
        assert row["status_as_is"] == row["status_with_measures"] == "unknown"
        assert stored["site_class"] in row["detail"]
    comp = pd.read_csv(run / "campus_sizing_compensation.csv").set_index("direction")
    assert (comp["recommended_mvar"] > 0).any()
    for r in comp.itertuples():
        assert r.note == (
            SIZED_FOR_DEMAND if r.recommended_mvar > 0 else NONE_FOR_DEMAND
        )
    bought = invested["investment"].query("need == 'reactive' and capex_eur > 0")
    assert len(bought)
    assert bought["reason"].str.contains(SIZED_FOR_DEMAND, regex=False).all()
    others = invested["investment"].query("need != 'reactive'")
    assert (
        not others["reason"]
        .fillna("")
        .str.contains(SIZED_FOR_DEMAND, regex=False)
        .any()
    )


@pytest.mark.parametrize("plant", [True, False])
@pytest.mark.parametrize("choose", [select_assets, select_assets_milp])
def test_both_investment_methods_say_it_on_the_first_purchase_and_on_every_renewal(
    tmp_path, choose, plant
):
    spec, table, sel, lib, req = joint_case(tmp_path)
    # a tighter band than that case's: the joint choice (T_B) needs one bank, the least-cost one (T_A) two
    q_b = float(joint_net(1, TB[1], TB[2]).res_ext_grid["q_mvar"].sum())
    req = dataclasses.replace(req, q_limit_mvar=q_b - 0.8 * CAP[1])
    spec["campus"]["pcc"]["generating_plant"] = plant
    out = choose(spec, table, sel, lib, req, PROFILE, period_years={2030: 50})
    if choose is select_assets_milp:
        assert (
            out["fallback"] is None
        )  # its own choice, not the least-cost one handed on
    bank = out["investment"].query("need == 'reactive'")
    assert list(bank["action"]) == ["buy", "renew"]
    assert bank["reason"].str.contains(SIZED_FOR_DEMAND, regex=False).tolist() == [
        plant,
        plant,
    ]
    row = out["compliance"].set_index("check").loc["pcc_reactive"]
    assert (row["status_as_is"], row["status_with_measures"]) == (
        ("unknown",) * 2 if plant else ("fail", "pass")
    )


@pytest.mark.parametrize("plant", [True, False])
def test_an_unresolved_compensation_need_says_it_too(tmp_path, plant):
    spec, table, sel, lib, req = joint_case(tmp_path)
    lib = {**lib, "capacitor_banks": [], "statcoms": []}
    spec["campus"]["pcc"]["generating_plant"] = plant
    out = select_assets(spec, table, sel, lib, req, PROFILE)
    row = out["investment"].set_index("need").loc["reactive"]
    (listed,) = [x["reason"] for x in out["unresolved"] if x["need"] == "reactive"]
    assert row["status"] == "unresolved" and "no library combination" in row["reason"]
    assert (SIZED_FOR_DEMAND in row["reason"], SIZED_FOR_DEMAND in listed) == (
        plant,
        plant,
    )
    # no voltage fails here, so the study itself calls a plant's need one for the limit of demand sites only
    (entry,) = [x for x in out["unresolved"] if x["need"] == "reactive"]
    assert (bool(row["demand_limit_only"]), entry.get("demand_limit_only", False)) == (
        plant,
        plant,
    )


@pytest.mark.parametrize("band, only", [((0.90, 1.10), True), ((0.99, 1.10), False)])
def test_a_failing_voltage_keeps_a_need_from_being_for_demand_sites_only(
    tmp_path, band, only
):
    """
    The library has no combination at all, so the search ends before any re-check names a voltage in the
    reason. The decision is read from the final compliance table, never from that sentence.
    """
    spec, table, sel, lib, req = joint_case(tmp_path)
    lib = {**lib, "capacitor_banks": [], "statcoms": []}
    spec["campus"]["pcc"]["generating_plant"] = True
    own = {
        **PROFILE,
        "campus_voltage": {
            "v_min": band[0],
            "v_max": band[1],
            "source": "assumed",
            "clause": "own",
        },
    }
    out = select_assets(spec, table, sel, lib, req, own)
    voltage = (
        out["compliance"]
        .set_index("check")
        .loc["campus_voltage", "status_with_measures"]
    )
    assert voltage == ("pass" if only else "fail")
    row = out["investment"].set_index("need").loc["reactive"]
    assert row["status"] == "unresolved" and SIZED_FOR_DEMAND in row["reason"]
    (entry,) = [x for x in out["unresolved"] if x["need"] == "reactive"]
    assert (bool(row["demand_limit_only"]), entry.get("demand_limit_only", False)) == (
        only,
        only,
    )
    # nothing else of the table carries the mark
    assert not out["investment"].query("need != 'reactive'")["demand_limit_only"].any()


@pytest.mark.parametrize(
    "status, only", [("pass", True), ("fail", False), ("unknown", False)]
)
@pytest.mark.parametrize("check", ["pcc_voltage", "campus_voltage"])
def test_the_final_table_decides_it_whatever_the_reason_says(check, status, only):
    """Both failures in one round: the search reports one of them, and the reason names no voltage."""
    from gridspine.static import campus_invest as inv

    need = inv.Need(
        "reactive",
        "reactive",
        {"note": SIZED_FOR_DEMAND},
        [],
        2030,
        unresolved="no library combination at 20 kV covers 0.2 Mvar",
    )
    other = inv.Need(
        "transformer T1",
        "transformer",
        {},
        [],
        2030,
        unresolved="no further candidate in the library",
    )
    final = pd.DataFrame(
        {
            "check": ["pcc_reactive", "pcc_voltage", "campus_voltage"],
            "status_with_measures": ["fail", "pass", "pass"],
        }
    )
    final.loc[final["check"] == check, "status_with_measures"] = status
    assert inv._demand_only([need, other], final) == ({"reactive"} if only else set())


@pytest.mark.parametrize("mw, vk, low", [(40.0, 30.0, True), (25.0, 12.0, False)])
def test_a_need_without_any_candidate_names_the_campus_voltage_it_leaves_too_low(
    tmp_path, mw, vk, low
):
    """
    The voltage is the site's own limit, so the need is not only one for the limit of demand sites. The
    study says which it is (``demand_limit_only``); the text only tells the reader why.
    """
    spec = ci.single_spec()
    spec["campus"]["pcc"]["generating_plant"] = True
    spec["campus"]["units"]["DC_LOAD"]["pf"] = ci.t(0.85)
    spec["campus"]["transformers"]["TR1"].update(
        existing=True, sn_mva=ci.t(80.0), vk_percent=ci.t(vk)
    )
    lib = ci.library(tmp_path, transformers=[ci.tr("T80", 80.0, 1.0e6, vk=vk)])
    table, sel = ci.dark_hours((2030, mw))
    req = ReactiveRequirement(10.0, "c", "code")
    out = select_assets(spec, table, sel, lib, req, PROFILE)
    voltage = out["compliance"].set_index("check").loc["campus_voltage"]
    assert voltage["status_with_measures"] == ("fail" if low else "pass")
    reason = out["investment"].set_index("need").loc["reactive", "reason"]
    assert reason.startswith("no library combination")
    assert reason.count("campus_voltage: ") == int(low)
    assert reason.endswith(SIZED_FOR_DEMAND)
    assert bool(
        out["investment"].set_index("need").loc["reactive", "demand_limit_only"]
    ) is (not low)


def test_a_generating_plant_that_needs_no_compensation_gets_no_sentence(tmp_path):
    spec, table, sel, lib, req = joint_case(tmp_path)
    spec["campus"]["pcc"]["generating_plant"] = True
    req = dataclasses.replace(req, q_limit_mvar=1000.0)
    out = select_assets(spec, table, sel, lib, req, PROFILE)
    row = out["investment"].set_index("need").loc["reactive"]
    assert (row["status"], row["reason"]) == ("not_needed", "")


@pytest.mark.parametrize("plant", [True, False])
def test_the_failure_that_makes_the_choice_larger_names_whose_limit_it_is(
    tmp_path, plant
):
    from gridspine.static import campus_invest as ci

    spec, table, sel, _, req = joint_case(tmp_path)
    spec["campus"]["pcc"]["generating_plant"] = plant
    key = (2030, 0)
    study = ci._study(
        build_campus(spec),
        [key],
        {key: table},
        {2030: set()},
        req,
        SizingCriteria(),
        recheck=False,
    )
    found = []
    for q in (99.0, -99.0):
        study.q["q_final_mvar"] = q
        found += [
            f
            for f in ci._failures(
                study,
                ci._compliance(study, req, PROFILE),
                [],
                req,
                SizingCriteria(),
                set(),
                {},
                None,
            )
            if f[1] == "pcc_reactive"
        ]
    assert [f[3] for f in found] == [1, -1]  # too much drawn, too much fed in
    for _, _, detail, _ in found:
        assert (
            "the limit of demand sites, which does not apply to this site" in detail
        ) is plant


def test_a_demand_site_buys_compensation_without_the_sentence(tmp_path):
    _, run, _ = _run(tmp_path)
    out = invest_campus(run)
    inv = out["investment"]
    assert (inv.query("need == 'reactive'")["capex_eur"] > 0).any()
    assert {d["direction"] for d in out["scope"]["band_distance"]} == {
        "import",
        "export",
    }
    assert (
        not inv["reason"].fillna("").str.contains(SIZED_FOR_DEMAND, regex=False).any()
    )


@pytest.mark.parametrize("q, status", [(5.0, "pass"), (25.0, "fail")])
def test_a_power_factor_the_user_states_keeps_a_generating_plant_judged(q, status):
    reactive = inputs()["reactive"].assign(
        q0_mvar=q, q_final_mvar=q, compliant_without=status == "pass"
    )
    own = requirement_from({}, 40.0, pf=0.95)
    req = {
        **inputs()["requirement"],
        **dataclasses.asdict(own),
        "generating_plant": True,
        "site_class": "calculated: no electrical load in the campus file",
    }
    row = report(reactive=reactive, requirement=req).loc["pcc_reactive"]
    assert row["status_as_is"] == row["status_with_measures"] == status
    assert (
        row["limit"] == pytest.approx(own.q_limit_mvar)
        and "power factor 0.95" in row["clause"]
    )
    assert RANGE_NOT_CHECKED in row["detail"] and "Not judged" not in row["detail"]


def test_a_stated_power_factor_reaches_both_tables_of_a_generating_plant(tmp_path):
    _, run, out = _run(tmp_path, stated=True, pf=0.9)
    assert "note" not in out["compensation"]
    invested = invest_campus(run, pf=0.9)
    for table in (out["compliance"], invested["compliance"]):
        row = table.set_index("check").loc["pcc_reactive"]
        assert (
            row["status_as_is"] in ("pass", "fail")
            and RANGE_NOT_CHECKED in row["detail"]
        )
    assert (
        not invested["investment"]["reason"]
        .fillna("")
        .str.contains(SIZED_FOR_DEMAND, regex=False)
        .any()
    )


def test_a_stated_demand_site_without_a_load_is_judged_and_says_who_stated_it():
    got = site_class({"w": u("wind")}, False)
    why = got.text
    assert why == "set in the campus file, although it has no electrical load"
    req = {**inputs()["requirement"], **got.record()}
    row = report(requirement=req).loc["pcc_reactive"]
    assert row["status_as_is"] in ("pass", "fail")
    assert f"Judged as a demand site ({why})." in row["detail"]


def test_the_class_names_a_few_loads_and_counts_the_rest():
    units = {f"L{i}": u("load") for i in range(1, 8)}
    got = site_class(units)
    assert not got.generating_plant and not got.stated
    assert (
        got.reason
        == "electrical load in the campus file: “L1”, “L2”, “L3”, “L4”, “L5” and 2 more"
    )


def test_the_reference_capacity_says_export_when_the_largest_exchange_is_one(tmp_path):
    _, _, out = _run(tmp_path, change=_export)
    assert (
        out["requirement"]["p_ref_from"]
        == "peak export over every hour of the prepared periods"
    )


def _no_load(n):
    n.remove("Load", n.loads.index)
    n.remove("Link", [x for x in n.links.index if not str(x).startswith("grid")])


def test_a_project_without_a_load_is_calculated_and_nothing_is_written_to_the_file(
    tmp_path,
):
    project = tmp_path / "network.nc"
    n = solved_hub(periods=[2030, 2040])
    _no_load(n)
    n.export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    assert not any(v["kind"] == "load" for v in spec["campus"]["units"].values())
    assert "generating_plant" not in spec["campus"]["pcc"]
    campus = build_campus(spec)
    assert campus.site_class.generating_plant
    assert campus.site_class.text == "calculated: no electrical load in the campus file"
    spec["campus"]["pcc"]["generating_plant"] = False
    assert not build_campus(spec).site_class.generating_plant


def test_a_load_added_to_the_file_later_makes_it_a_demand_site_that_can_fail():
    units = {"w": u("wind")}
    q = inputs()["reactive"].assign(
        q0_mvar=25.0, q_final_mvar=25.0, compliant_without=False
    )

    def status():
        req = {**inputs()["requirement"], **site_class(units).record()}
        return report(reactive=q, requirement=req).at["pcc_reactive", "status_as_is"]

    assert status() == "unknown"
    units["l"] = u("load", 1.0)
    assert status() == "fail"


def test_a_harmonic_filter_design_records_its_band_as_before(tmp_path):
    """A stored design is compared with this key by key, so one key more would put every one out of date."""
    _, run, _ = _run(tmp_path)
    campus = cs.load_run_campus(run)
    band = cs._filter_q_band(run, PROFILE, campus)
    assert set(band) == {"q_limit_mvar", "clause", "source", "p_ref_mw"}


# --- the mark follows the compliance table as it is stored (GK on #3269) ---


def _open_need_of_a_plant(tmp_path, change=None):
    """A stated plant and a library without compensation: the reactive need stays open."""
    import yaml

    from gridspine.templates.campus_assets import DEFAULT_PATH

    _, run, _ = _run(tmp_path, change=change, stated=True)
    lib = yaml.safe_load(DEFAULT_PATH.read_text())
    lib.update(capacitor_banks=[], statcoms=[])
    path = tmp_path / "library.yaml"
    path.write_text(yaml.safe_dump(lib, sort_keys=False))
    return run, path


def _mark(run, out):
    """(the row's mark as the app reads it from the stored table, the entry's mark, campus_voltage with the measures)"""
    stored = pd.read_csv(run / cs.INVESTMENT_CSV).query(
        "need == 'reactive' and status == 'unresolved'"
    )
    assert len(stored) and stored["reason"].str.contains(SIZED_FOR_DEMAND).all()
    entries = [x for x in out["unresolved"] if x["need"] == "reactive"]
    voltage = pd.read_csv(run / cs.COMPLIANCE_INVESTED_CSV).set_index("check")
    return (
        stored["demand_limit_only"].astype(str).str.lower().eq("true").any(),
        any(x.get("demand_limit_only") for x in entries),
        voltage.at["campus_voltage", "status_with_measures"],
    )


def _leading(n):
    n.loads["q_set"] = -2.0


@pytest.mark.parametrize("change, only", [(None, True), (_leading, False)])
def test_a_leading_demand_left_out_takes_the_mark_away(tmp_path, change, only):
    """``withhold_leading`` turns the voltage's pass into "unknown" after the selection has decided the mark."""
    run, lib = _open_need_of_a_plant(tmp_path, change)
    out = invest_campus(run, library=lib)
    assert _mark(run, out) == (only, only, "pass" if only else "unknown")
    # the constant limit is none of this site's, and the profile has no other: no distance to "the operator's limit"
    assert out["scope"]["band_distance"] == []


@pytest.mark.parametrize(
    "unstated, only", [({}, True), ({"A": ["A", "B"], "B": ["A", "B"]}, False)]
)
def test_two_links_that_may_be_one_connection_take_the_mark_away(
    tmp_path, monkeypatch, unstated, only
):
    """``_compliance_not_judged`` does the same for a split that is not stated."""
    run, lib = _open_need_of_a_plant(tmp_path)
    monkeypatch.setattr(cs, "run_unstated", lambda run_dir: unstated)
    out = invest_campus(run, library=lib)
    assert _mark(run, out) == (only, only, "pass" if only else "unknown")


def test_the_class_cuts_a_long_load_name():
    """Security on #3269: the name comes from a file that an imported project brings with it."""
    got = site_class({"x" * 5000: u("load")})
    assert (
        not got.generating_plant and len(got.reason) < 200 and got.reason.endswith("…”")
    )
