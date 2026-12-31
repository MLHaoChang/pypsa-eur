# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The grid checks of a design. One test runs the whole campus study on a shipped site; the others fix its answers."""

import dataclasses
import json
import pathlib
import shutil
import threading

import pytest
import yaml
from gridspine.static.planning_hours import outage_table
from project_templates import eh_templates as T
from services import campus_electrical_service as ce
from services.integrated_design import candidates, normal_operation
from services.integrated_design import contracts as C
from services.integrated_design import grid_checks as G
from services.integrated_design import inputs as I
from services.integrated_design import search
from services.solver_service import SolverConfig

DESIGN = C.design_version(
    C.site_version(dict.fromkeys(C.SITE_INPUTS, "x")), C.FIRST_DIMENSIONED, C.UnitSet(), (), C.NONE
)  # fmt: skip


def row(check="pcc_reactive", status="pass", helped="pass", value=1.0, limit=2.0, **more):  # fmt: skip
    return dict(check=check, status_as_is=status, status_with_measures=helped, value=value, limit=limit, unit="Mvar", detail="as told", **more)  # fmt: skip


CODE = {"id": "a_code", "profile": {}}
#: Two transformers side by side from the main board to a hall, a third one to the grid, and one of each unit.
CAMPUS = {
    "pcc": {"bus": "GRID"},
    "buses": {"GRID": {}, "MAIN": {}, "HALL": {}},
    "transformers": {
        "T0": {"hv_bus": "GRID", "lv_bus": "MAIN", "pypsa_name": "import"},
        "T1": {"hv_bus": "MAIN", "lv_bus": "HALL", "pypsa_name": "hall 1"},
        "T2": {"hv_bus": "MAIN", "lv_bus": "HALL", "pypsa_name": "hall 2"},
    },
    "units": {"G1": {"kind": "genset", "pypsa_name": "engine"}, "L1": {"kind": "load", "pypsa_name": "press"}},
}  # fmt: skip


def check(x, code=CODE, bare=()):
    study = {"short_circuit": [{"bus": b, "rated_ka": None} for b in bare] + [{"bus": "ok", "rated_ka": 40.0}]}  # fmt: skip
    return G._check(x, study, CAMPUS, code)


def test_a_check_keeps_the_answer_of_the_study_and_its_limits():
    got = check(row())
    assert (got.status, got.value, got.low_limit, got.high_limit) == (
        C.PASS,
        1,
        None,
        2,
    )
    band = check(row("pcc_voltage", value=0.95, limit=0.9, limit_min=0.9, limit_max=1.1))  # fmt: skip
    assert (band.status, band.low_limit, band.high_limit) == (C.PASS, 0.9, 1.1)
    assert got.remedy is None and got.assumed == ()


def test_a_failed_check_names_what_would_help_as_a_proposal():
    helped = check(row(status="fail", value=3.0)).remedy
    assert helped == "Proposal, not in the design's cost: as told"
    got = check(row(status="fail", helped="fail", value=3.0))
    assert (got.status, got.remedy, got.detail) == (C.FAIL, None, "as told")
    open_ = check(row(status="fail", helped="not_rechecked", value=3.0))
    assert open_.remedy is None and "equipment would help was not judged" in open_.detail  # fmt: skip


@pytest.mark.parametrize("status", ["not_rated", "unknown", "not_rechecked", "new"])
def test_what_the_study_does_not_decide_is_open(status):
    assert check(row(status=status, value=None, limit=None)).status == C.OPEN


def test_no_limit_is_what_the_grid_code_leaves_out():
    asks = {"id": "x", "profile": {"q_capability_pq": {}, "pf_min_leading": {}}}
    assert [k for k in G.ASKED_BY if G._no_limit(k, CODE)] == list(G.ASKED_BY)
    assert [k for k in G.ASKED_BY if G._no_limit(k, asks)] == [G.UNIT_Q]
    assert not G._no_limit("pcc_q_band", None)


@pytest.mark.parametrize("name,why", [
    ("transformer_loading", "Not judged: no transformer has a calculated loading"),
    ("campus_voltage", "Not judged: no studied hour has a load flow result."),
    ("pcc_q_band", "connection capacity (P_ref) unknown: the per-unit limit cannot be scaled"),
])  # fmt: skip
def test_a_check_that_was_not_judged_stays_as_not_decided(name, why):
    code = {"id": "x", "profile": {"q_capability_pq": {}}}
    x = {**row(name, status="unknown", value=None, limit=None), "detail": why}
    assert not G._no_limit(name, code)
    assert (check(x, code).status, check(x, code).detail) == (C.OPEN, why)


def test_a_rating_that_no_bus_lacks_keeps_the_words_of_the_study():
    x = {**row("switchgear", status="unknown", value=None, limit=None), "detail": "why not"}  # fmt: skip
    assert check(x).detail == "why not"


def test_switchgear_without_a_rating_is_named():
    got = check(row("switchgear", "not_rated", limit=None), bare=("main", "hall"))
    assert got.status == C.OPEN and got.detail.endswith(
        "the switchgear at “main” and “hall”"
    )


def test_a_loss_that_splits_the_site_is_not_judged_though_no_load_is_cut_off():
    got = n_1(case("MAIN-HALL-2", islanded=True, converged=False))
    assert got.status == C.OPEN
    assert got.detail.endswith(
        "cuts off a part without load, and the load flow of the rest of the site is not calculated"
    )


def test_an_answer_that_its_own_limits_contradict_is_not_a_pass():
    assert check(row(value=3.0)).status == C.OPEN
    assert check(row(status="fail", value=1.0)).status == C.FAIL


def test_a_site_without_a_grid_has_no_check_at_the_connection():
    assert check(row(), code=None).status == C.DOES_NOT_APPLY
    assert check(row("campus_voltage"), code=None).status == C.PASS


def test_the_step_is_as_good_as_its_worst_check():
    def of(*found):
        return G._worst([check(row(status=s, value=v)) for s, v in found])

    assert of(("pass", 1.0), ("fail", 3.0), ("unknown", None)) == C.FAIL
    assert of(("pass", 1.0), ("unknown", None)) == C.OPEN
    assert of(("pass", 1.0)) == C.PASS
    assert G._worst([]) == C.OPEN


def test_a_check_names_only_the_assumed_values_it_reads():
    guess, said = {"value": 1, "source": "assumed"}, {"value": 1, "source": "project"}
    campus = {
        "pcc": {"bus": "g", "sk_min_mva": guess, "vm_pu": said},
        "transformers": {"T1": {"pypsa_name": "main (1)", "vk": guess}, "T2": {"vk": said}, "T3": {"pypsa_name": "spare", "s": {"value": 1, "source": "calculated"}}},
        "units": {
            "G1": {"kind": "genset", "s_mva": said, "island": {"H_s": guess}},
            "G2": {"kind": "genset", "xd_pp": guess},
            "L1": {"kind": "load", "pypsa_name": "press", "pf": {"value": 1}},  # no source at all
        },
    }  # fmt: skip
    of = {k: G._assumed(campus, v) for k, v in {"flow": G._FLOW, "fault": G._FAULT, "alone": G._ALONE}.items()}  # fmt: skip
    trafo = ("electrical data of main (1)", "electrical data of spare")
    press = "electrical data of press"
    assert of["flow"] == (*trafo, press)
    assert of["fault"] == (
        "data of the grid connection",
        *trafo,
        "electrical data of G2",
    )
    assert of["alone"] == (
        *trafo,
        "electrical data of G1",
        "electrical data of G2",
        press,
    )


# --- the loss of one unit or branch ---


DUE = 168


def hourly(**more):
    """The result of one loss at one hour, as the study's screen of that hour gives it."""
    return {
        "period": 2030, "contingency_id": "G1", "kind": "unit", "hour": 7, "verdict": "pass", "converged": True,
        "islanded": False, "load_lost_mw": 0.0, "stage2_loading_pct": 80.0, "stage2_branch": "GRID-MAIN-1",
        "stage2_excursion_pu": 0.0, "stage2_verdict": "pass", "angle_deg": 1.0, "angle_verdict": "pass", "note": "",
    } | more  # fmt: skip


FAILS = {"verdict": "fail", "stage2_verdict": "fail"}
NO_FIGURES = {"verdict": "fail", "converged": False, "stage2_verdict": "not_solved", "stage2_loading_pct": None, "stage2_excursion_pu": None}  # fmt: skip


def row_of(*at, due=None):
    """The row that the study writes for one loss, from its own code."""
    hours = [x["hour"] for x in at] if due is None else range(due)
    found = outage_table(at, {2030: list(hours)})
    return json.loads(found.to_json(orient="records"))[0]


def case(
    lost="G1",
    verdict="pass",
    islanded=False,
    converged=True,
    pct=80.0,
    load=0.0,
    **more,
):
    """One loss, the same in its one hour. What the study can't solve it calls a fail."""
    figures = {"stage2_loading_pct": pct} if converged else NO_FIGURES
    judged = FAILS if verdict == "fail" else {"verdict": verdict}
    return row_of(hourly(contingency_id=lost, islanded=islanded, load_lost_mw=load, **{**judged, **figures}, **more))  # fmt: skip


def n_1(*cases, alone=None, **more):
    return G._n_1({"rows": list(cases), **more}, CAMPUS, alone)


def test_a_unit_whose_loss_overloads_the_import_fails_with_case_element_and_hour():
    got = n_1(case(), case(verdict="fail", pct=104.34))
    assert (got.status, got.value, got.high_limit) == (C.FAIL, 104.34, 100)
    assert "Loss of engine at hour 7: import at 104 % of its rating" in got.detail
    assert "chosen hours" not in got.detail


GRID_LOST = case("GRID-MAIN-1", islanded=True, converged=False)


@pytest.mark.parametrize(
    "alone,status", [(None, C.OPEN), (C.OPEN, C.OPEN), (C.PASS, C.PASS), (C.FAIL, C.PASS)]
)  # fmt: skip
def test_the_loss_of_the_only_connection_is_the_question_of_running_alone(alone, status):  # fmt: skip
    """Where the site was judged on its own that check answers it; elsewhere nobody has."""
    judged = alone and check(row(status={C.PASS: "pass", C.FAIL: "fail"}.get(alone, "unknown"), value=None, limit=2.0))  # fmt: skip
    if alone == C.PASS:
        judged = check(row())
    got = n_1(case(), GRID_LOST, alone=judged)
    assert got.status == status
    assert ("is not judged" in got.detail) == (status == C.OPEN)


@pytest.mark.parametrize("more", [
    {"T3": {"hv_bus": "GRID", "lv_bus": "FAR"}},  # a second connection, of another part of the site
    {"T3": {"hv_bus": "FAR", "lv_bus": "FARTHER"}},  # a part that hangs on nothing
])  # fmt: skip
def test_a_loss_that_splits_the_site_is_not_the_question_of_running_alone(more):
    apart = {**CAMPUS["buses"], "FAR": {}, "FARTHER": {}}
    campus = {**CAMPUS, "buses": apart, "transformers": {**CAMPUS["transformers"], **more}}  # fmt: skip
    got = G._n_1(
        {"rows": [case("GRID-MAIN-1", islanded=True, converged=False, load=3.0)]},
        campus,
        check(row()),
    )
    assert got.status == C.FAIL and "3.0 MW of load are cut off" in got.detail


def test_a_branch_whose_loss_cuts_off_load_fails():
    cut = case("MAIN-HALL-2", islanded=True, converged=False, load=2.0)
    got = n_1(cut, alone=check(row()))
    assert got.status == C.FAIL
    assert "Loss of hall 2 at hour 7: 2.0 MW of load are cut off" in got.detail


def test_a_case_without_a_solution_is_not_decided():
    got = n_1(case(), case(converged=False))
    assert got.status == C.OPEN and "the load flow has no solution" in got.detail


@pytest.mark.parametrize("planning", [None, {}, {"error": "why not", "verdict": "error"}, {"rows": []}])  # fmt: skip
def test_a_stage_without_a_result_is_not_decided(planning):
    got = G._n_1(planning, CAMPUS, None)
    assert got.status == C.OPEN and "gave no result" in got.detail


@pytest.mark.parametrize("rows", [(), (case(),)])
def test_a_period_without_a_load_flow_at_all_is_not_decided(rows):
    got = n_1(*rows, not_converged=["period 2035"])
    assert got.status == C.OPEN
    assert "Period 2035: the load flow has no solution with everything" in got.detail


def test_a_case_that_was_left_out_is_named():
    got = n_1(case(), excluded=["SPARE"])
    assert got.status == C.OPEN and "Not judged: SPARE" in got.detail


INTACT = {"intact": True, **NO_FIGURES}


@pytest.mark.parametrize("unsolved, told", [
    (NO_FIGURES, "Loss of engine at hour 3 (2 of 3 hours do not pass): the load flow has no solution"),
    (INTACT, "In some hours the load flow has no solution with everything in service"),
])  # fmt: skip
def test_an_hour_without_a_solution_hides_no_overload_in_another(unsolved, told):
    row = row_of(hourly(hour=3, **unsolved), hourly(hour=4), hourly(hour=9, stage2_loading_pct=104.34, **FAILS))  # fmt: skip
    assert (row["hour"], row["converged"]) == (3, False)
    got = n_1(case("MAIN-HALL-2"), row)
    assert (got.status, got.value) == (C.FAIL, 104.34)
    assert "Loss of engine at hour 9" in got.detail
    assert "import at 104 % of its rating" in got.detail
    assert told.replace(" (2 of 3 hours do not pass)", "") in got.detail
    assert got.detail.count("2 of 3 hours do not pass") == 1
    # Without a solution before any loss, no single loss is to blame.
    assert ("Loss of engine at hour 3" in got.detail) == (unsolved is NO_FIGURES)


def test_an_hour_without_a_solution_before_any_loss_fails_no_loss():
    """The study marks every loss of such an hour as a fail."""
    row = row_of(hourly(hour=3, **INTACT), hourly(hour=4))
    assert (row["verdict"], row["hours_failed"]) == ("fail", 1)
    for rows in ((row,), (case("MAIN-HALL-2"), row)):
        got = n_1(*rows)
        assert got.status == C.OPEN
        assert got.detail == "In some hours the load flow has no solution with everything in service"  # fmt: skip


def test_each_kind_of_failure_has_its_own_hour():
    row = row_of(
        hourly(hour=1, stage2_loading_pct=130.0, **FAILS),
        hourly(hour=2, stage2_excursion_pu=0.031, **FAILS),
        hourly(hour=3, angle_deg=41.0, verdict="fail", angle_verdict="fail"),
    )
    got = n_1(row)
    assert got.status == C.FAIL and got.value is None
    for told in ("hour 1 (3 of 3 hours do not pass): import at 130 %", "hour 2: a voltage is 0.031 pu outside", "hour 3: the voltage angle of 41°"):  # fmt: skip
        assert told in got.detail


def test_the_worst_hour_with_load_cut_off_is_named():
    got = n_1(row_of(*(hourly(contingency_id="MAIN-HALL-2", hour=h, islanded=True, load_lost_mw=mw, **NO_FIGURES) for h, mw in ((1, 0.0), (2, 2.0), (3, 1.0)))))  # fmt: skip
    assert got.status == C.FAIL
    assert "Loss of hall 2 at hour 2 (3 of 3 hours do not pass): 2.0 MW of load are cut off" in got.detail  # fmt: skip


def test_hours_that_were_not_judged_are_named():
    """An outage that holds in the hours it was judged in does not pass, and one that fails says what is missing."""
    got = n_1(row_of(hourly(), due=DUE))
    assert got.status == C.OPEN and "167 of 168 hours were not judged" in got.detail
    got = n_1(row_of(hourly(stage2_loading_pct=120.0, **FAILS), due=DUE))
    assert got.status == C.FAIL and "167 of 168 hours were not judged" in got.detail
    got = n_1(row_of(hourly(), due=DUE), hours_missing=["period 2030 hours 8-167"])
    assert got.status == C.OPEN and got.detail == "Not judged: period 2030 hours 8-167"


def test_a_fail_of_an_unknown_kind_stays_a_fail():
    got = n_1(case(verdict="fail", note="some rule; more"))
    assert got.status == C.FAIL and "Loss of engine: some rule" in got.detail


def test_a_loss_that_the_study_could_not_judge_says_why():
    row = {**case(), "verdict": "not_judged", "note": "two links may be one; more"}
    got = n_1(row)
    assert got.status == C.OPEN and "Loss of engine: two links may be one" in got.detail


def test_a_loss_that_holds_in_every_hour_passes():
    got = n_1(row_of(*(hourly(hour=h) for h in range(DUE))))
    assert (got.status, got.detail) == (C.PASS, "")


# --- the screens ---

QUIET = {
    "voltage_stability": {"rows": [{"verdict": "solved", "nose_below_planned": False}]},
    "ssti_screens": {"uif": {"verdict": "clear", "island_verdict": "clear"}, "subsync": {"verdict": "clear"}},
    "strength": {"rows": [{"band_worst": "strong"}], "groups": [{"band_worst": "moderate"}]},
    "harmonic_scan": {"resonance": [{"verdict": "clear"}]},
    "harmonic_emission": {"rows": [{"verdict": "pass"}]},
    "dips_restart": {"dip_trips": [{"verdict": "rides"}], "restart": [{"start_verdict": "pass"}]},
}  # fmt: skip


def test_a_screen_with_a_problem_stays_visible_beside_checks_that_pass():
    study = {
        **QUIET,
        "strength": {"rows": [{"band_worst": "strong"}, {"band_worst": "very_weak"}]},
    }
    screens = G._screens(study)
    line = G._overall([check(row())], screens)
    assert line.startswith(f"Passed: {check(row()).label}. ")
    assert line.endswith("6 screens do not count here; 1 of them shows a problem: system strength")  # fmt: skip
    told = {x.text for x in G.not_covered(screens, True)}
    assert any("System strength is only screened" in x and "shows a problem" in x for x in told)  # fmt: skip
    assert sum("shows no problem. A dynamic study" in x for x in told) == 5


def test_a_screen_without_an_answer_does_not_read_as_no_problem():
    assert {told for _, told in G._screens({}).values()} == {"gave no answer"}
    part = {**QUIET, "ssti_screens": {"uif": {"verdict": "clear"}, "subsync": {"verdict": "not evaluated"}}}  # fmt: skip
    problem, told = G._screens(part)["Torsional interaction with converters"]
    assert problem is None and "could not judge all" in told


PROBLEM, CLOSER = (True, "shows a problem"), (None, "needs a closer study")


@pytest.mark.parametrize("part,name,found", [
    ({"dips_restart": {"dip_trips": [{"verdict": "rides"}, {"verdict": "trips"}]}}, "Voltage dips", PROBLEM),
    ({"voltage_stability": {"rows": [{"verdict": "no_operating_point"}]}}, "Voltage stability", PROBLEM),
    ({"voltage_stability": {"rows": [{"verdict": "solved", "nose_below_planned": True}]}}, "Voltage stability", PROBLEM),
    ({"ssti_screens": {"uif": {"verdict": "clear"}, "subsync": {"verdict": "check"}}}, "Torsional interaction with converters", CLOSER),
    ({"strength": {"rows": [{"band_worst": "strong"}, {"band_worst": None}]}}, "System strength",
     (None, "shows no problem in what it could judge, and could not judge all")),
    ({"dips_restart": {"dip_trips": [{"verdict": "rides"}, {"verdict": "unknown"}]}}, "Voltage dips",
     (None, "shows no problem in what it could judge, and could not judge all")),
])  # fmt: skip
def test_each_screen_is_read_in_its_own_words(part, name, found):
    assert G._screens({**QUIET, **part})[name] == found


@pytest.mark.parametrize("name", list(G.SCREENS))
def test_a_word_that_no_list_has_is_noticed(name, monkeypatch, caplog):
    monkeypatch.setattr(G, "_found", lambda _s: {name: ["a new word"]})
    problem, told = G._screens({})[name]
    assert problem is None and "does not know" in told and "a new word" in caplog.text


# --- another power factor of the loads, and the curve of the inverters ---


def other(status, name="campus_voltage", kind="lower"):
    return {"check": name, "case": kind, "status": status, "value": 0.88, "unit": "pu"}


def test_a_check_that_turns_with_the_power_factor_of_the_loads_says_so():
    checks = [check(row("campus_voltage")), check(row("transformer_loading"))]
    load_pf = {"rows": [other("fail"), other("unknown", "transformer_loading", "unity"), other("fail", "pcc_q_band")]}  # fmt: skip
    first, second = G._other_power_factors(checks, load_pf)
    assert (first.status, second.status) == (C.PASS, C.PASS)
    assert first.detail == "Fails with a lower power factor of the loads than assumed: 0.88 pu, judged in chosen hours only. as told"  # fmt: skip
    assert second.detail.startswith("Not decided with a power factor of 1 at the loads")
    told = G._with_other_loads(checks, load_pf)
    assert second.detail.endswith("judged in chosen hours only. as told")
    assert "judged in chosen hours only" in told
    assert "these fail: Voltages inside the site and these are not decided: Transformer loading" in told  # fmt: skip


def test_other_power_factors_that_change_nothing():
    checks = [check(row("campus_voltage")), check(row("transformer_loading", status="fail", value=3.0))]  # fmt: skip
    fine = {"rows": [other("pass"), other("fail", "transformer_loading")]}
    assert G._other_power_factors(checks, fine) == checks
    told = G._with_other_loads(checks, fine)
    assert told.startswith("No check that passes fails")
    assert told.endswith("judged in chosen hours only")
    assert G._with_other_loads(checks, {"rows": []}) is None
    for none in (None, {"error": "x"}):
        assert "was not judged" in G._with_other_loads(checks, none)


CURVE = {"id": "x", "profile": {"q_capability_unit": {}}}


def curve(*status, code=CURVE, **study):
    rows = [{"unit": "G1", "status": x, "detail": f"G1 at P {k} pu"} for k, x in enumerate(status)]  # fmt: skip
    return G._unit_q({"ibr_q_curve": rows or None, **study}, CAMPUS, code)


def test_the_curve_of_the_inverters_is_a_check_of_its_own():
    got = curve("pass", "fail", "reported")
    assert (got.status, got.detail) == (C.FAIL, "engine at P 1 pu. engine at P 2 pu")
    assert curve("pass", "reported").status == C.OPEN
    assert curve("pass", "pass").status == C.PASS
    assert curve(ibr_q_curve_not_computed=True).status == C.OPEN
    assert curve() is None and curve("fail", code=CODE) is None
    assert curve("fail", code=None) is None


def test_no_loss_is_judged_where_the_connection_is_normally_open():
    """The study lists the cases then, without a result, or none at all."""
    from gridspine.drivers.campus_study import OPEN_TIE_PLANNING

    listed = {"contingency_id": "line:L1", "hour": 3, "verdict": "not_judged"}
    for rows in ([listed], []):
        found = {"rows": rows, "not_judged_reason": OPEN_TIE_PLANNING}
        got = G._n_1(found, CAMPUS, None)
        assert got.status == C.OPEN and got.detail.startswith("No loss was judged: ")
        assert got.detail.count("normally open") == 1 and "gave no result" not in got.detail  # fmt: skip


def test_running_without_the_grid_is_judged_in_every_hour(monkeypatch, tmp_path):
    """The verdict itself says when some hour was left out, so the check adds nothing about hours."""
    from services import campus_island_verdict as V

    found = V.Judgement(set(), [], [], [], [], 3, [])
    monkeypatch.setattr(V, "judge", lambda _: found)
    got = G._island(tmp_path, CAMPUS)
    assert (got.status, got.detail) == (C.PASS, "Pass")


@pytest.mark.parametrize("alone", [True, False])
def test_the_moment_the_grid_is_lost_is_named_as_not_covered(alone):
    """It never reads as judged where the project has no settings for running without the grid."""
    (said,) = [x.text for x in G.not_covered({}, alone) if x.id == "grid_loss"]
    assert ("is judged by a frequency model" in said) is alone
    assert ("are not judged" in said and "Enter them" in said) is not alone


@pytest.mark.parametrize("off_grid", [True, False])
def test_a_site_without_a_grid_and_without_its_settings_is_not_decided(project, monkeypatch, off_grid):  # fmt: skip
    """Frequency and voltage are its normal operation, so the rest never reads as a pass."""
    offered, cfg, _, folder = project
    (folder / "island_config.json").unlink()
    cfg = dataclasses.replace(cfg, island_constraints=False)
    monkeypatch.setattr(
        ce, "run", lambda *_, **__: {"results": {"compliance": [row()]}}
    )
    code = None if off_grid else I.grid_code(folder)
    got, left = G.run(built(offered, FOUR), cfg, None, folder, code, "pin", DESIGN, stop=threading.Event())  # fmt: skip
    assert got.checks, got.reason
    alone = [x for x in got.checks if x.id == G.ISLAND]
    (said,) = [x.text for x in left if x.id == "grid_loss"]
    assert len(alone) == off_grid and "are not judged" in said
    if off_grid:
        assert alone[0].status == C.OPEN and "Enter them" in alone[0].detail
        assert got.status != C.PASS


# --- what the project's own campus file gives ---


def theirs(folder, text):
    path = G.own_model(folder)
    path.parent.mkdir(exist_ok=True)
    path.write_text(text if isinstance(text, str) else yaml.safe_dump({"campus": text}))


def by_hand():
    said = {"value": 200.0, "source": "datasheet"}
    return {
        "f_hz": 60,
        "pcc": {"bus": "X", "sk_min_mva": said, "sk_max_mva": {"value": 9.0, "source": "assumed"}, "vm_pu": {"value": 1.0, "source": "project"}},
        "units": {
            "A": {"kind": "load", "pypsa_name": "it_load", "pf": {"value": 0.91, "source": "measured"}},
            "B": {"kind": "load", "pypsa_name": "cooling", "pf": {"value": 0.5, "source": "assumed"}},
            "C": {"kind": "genset", "pypsa_name": "genset_1", "pf": said},
        },
    }  # fmt: skip


def test_only_values_with_a_stated_source_are_taken_over(tmp_path):
    theirs(tmp_path, by_hand())
    typed = G.Typed.of(tmp_path)
    assert (typed.f_hz, set(typed.pcc), set(typed.power_factors)) == (60, {"sk_min_mva"}, {"it_load"})  # fmt: skip
    assert G.Typed.of(tmp_path / "none") == G.Typed()


def test_a_build_without_the_electrical_model_leaves_the_campus_file_alone(
    tmp_path, monkeypatch
):
    theirs(tmp_path, by_hand())
    monkeypatch.setattr(G, "load_yaml", None)
    assert G.Typed.of(tmp_path) == G.Typed()


def test_a_fault_level_that_the_project_states_is_not_changed():
    theirs_ = {"value": 250, "source": "project"}
    campus = {"pcc": {"sk_min_mva": {"value": 150, "source": "assumed"}, "sk_max_mva": theirs_}, "units": {}}  # fmt: skip
    G.Typed(pcc={"sk_min_mva": {"value": 300, "source": "datasheet"}}).into(campus)
    assert campus["pcc"]["sk_max_mva"] == {"value": 250, "source": "project"}
    assert campus["pcc"]["sk_min_mva"]["value"] == 300


@pytest.mark.parametrize("value", ["480 MVA", True, [1], float("nan")])
def test_a_stated_value_that_is_no_number_cannot_be_read(tmp_path, value):
    campus = by_hand()
    campus["pcc"]["sk_min_mva"] = {"value": value, "source": "datasheet"}
    theirs(tmp_path, campus)
    with pytest.raises(G.Unreadable):
        G.Typed.of(tmp_path)


@pytest.mark.parametrize(
    "stated,low,high",
    [({"sk_min_mva": 480}, 480, 800), ({"sk_max_mva": 100}, 60, 100), ({"sk_max_mva": 300}, 150, 300),
     ({"sk_min_mva": 9, "sk_max_mva": 5}, 9, 5)],
)  # fmt: skip
def test_an_assumed_fault_level_gives_way_to_the_stated_one(stated, low, high):
    def of(value, source):
        return {"value": value, "source": source}

    campus = {"pcc": {"sk_min_mva": of(150, "assumed"), "sk_max_mva": of(250, "assumed")}, "units": {}}  # fmt: skip
    G.Typed(pcc={k: of(v, "datasheet") for k, v in stated.items()}).into(campus)
    pcc = campus["pcc"]
    assert (pcc["sk_min_mva"]["value"], pcc["sk_max_mva"]["value"]) == pytest.approx((low, high))  # fmt: skip
    assert {k for k, v in pcc.items() if v["source"] == "datasheet"} == set(stated)


@pytest.mark.parametrize("text", ["not a campus file", "campus: {pcc: 3", "campus: {}", ""])  # fmt: skip
def test_a_campus_file_that_cannot_be_read_is_said(tmp_path, text):
    theirs(tmp_path, text)
    with pytest.raises(G.Unreadable):
        G.Typed.of(tmp_path)


@pytest.fixture
def project(tmp_path):
    """The smallest set of files a run copies, and the study replaced by ``answer``."""
    n = T.BUILDERS["eh_datacenter"]()
    src = pathlib.Path(T.__file__).parent / "eh_datacenter"
    for name in ("eh_template.json", "island_config.json", "solver_config.json"):
        shutil.copy(src / name, tmp_path)
    raw = json.loads((src / "solver_config.json").read_text())
    known = SolverConfig.__dataclass_fields__
    cfg = SolverConfig(**{k: v for k, v in raw.items() if k in known})
    island = json.loads((src / "island_config.json").read_text())
    return candidates.offer(n, cfg, island), cfg, island, tmp_path


def built(offered, units):
    n, kind = offered.network.copy(), {c.id: c.component for c in offered.candidates}
    for cid, names in offered.members.items():
        for name in names[units.counts.get(cid, 0) :]:
            n.remove(kind[cid], name)
    return n


def run(project, units, code, stop=None):
    offered, cfg, island, folder = project
    own = normal_operation.island_of(island, offered.members, units)
    return G.run(built(offered, units), cfg, own, folder, code, "pin", DESIGN, stop=stop or threading.Event())  # fmt: skip


FOUR = C.UnitSet({"genset_new": 4, "site_transformer (2)": 1})


def test_the_whole_study_on_exactly_the_units_of_the_design(project, monkeypatch):
    folder = project[3]
    theirs(folder, by_hand())
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    used = {}
    study = ce.run

    def kept(own, *a, **k):
        used.update(yaml.safe_load(G.own_model(own.storage_path).read_text())["campus"])  # fmt: skip
        return study(own, *a, **k)

    monkeypatch.setattr(ce, "run", kept)
    got, left_out = run(project, FOUR, I.grid_code(folder))
    found = {x.id: x for x in got.checks}
    assert found, got.reason
    assert {"pcc_reactive", "pcc_voltage", "transformer_loading", G.ISLAND} <= set(
        found
    )
    assert found["transformer_loading"].status == C.PASS
    # This campus file says 60 Hz, and the limits of the project are for 50 Hz: neither a pass nor a fail. What the rule
    # says about the rate of change is told beside.
    alone = found[G.ISLAND]
    assert alone.status == C.OPEN and "for another frequency" in alone.detail
    assert "the frequency changes too fast" in alone.detail
    assert "RoCoF" not in alone.detail and "N+k" not in alone.detail
    named = [x for x in found[G.ISLAND].assumed if "genset_new" in x]
    assert len(named) == 4
    # An engine that trips leaves more to the import than its transformer carries, in some hour.
    assert "of its rating" in found[G.N_1].detail and found[G.N_1].status == C.FAIL
    assert "only connection" not in found[G.N_1].detail
    assert got.grid_code == C.Pinned("eu_rfg_dcc_ce", "pin")
    assert "No limit in the grid code eu_rfg_dcc_ce: Reactive power band" in got.reason
    assert len(left_out) == 7
    # What the operator gave is in the model, and what nobody entered is the draft's.
    assert used["f_hz"] == 60 and used["pcc"]["sk_min_mva"]["value"] == 200
    assert used["pcc"]["sk_max_mva"]["value"] != 9
    pf = {u["pypsa_name"]: u["pf"]["value"] for u in used["units"].values() if u["kind"] == "load"}  # fmt: skip
    assert pf["it_load"] == 0.91 and pf["cooling"] != 0.5
    # Nothing of the project was written.
    assert before == {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_a_set_without_a_dispatch_is_not_decided(project, monkeypatch):
    broken = normal_operation.Normal(C.NOT_SERVED, "Some load is not served.")
    monkeypatch.setattr(normal_operation, "dispatch", lambda *a, **k: broken)
    got, _ = run(project, FOUR, None)
    assert got.status == C.OPEN and "Some load is not served" in got.reason


def test_a_stopped_run_ends_between_two_parts_of_the_study(project, monkeypatch):
    stop, study = threading.Event(), ce.run

    def stopped_there(*a, **kw):
        stop.set()
        return study(*a, **kw)

    monkeypatch.setattr(ce, "run", stopped_there)
    with pytest.raises(ce.CampusRunAborted):
        run(project, FOUR, None, stop=stop)


@pytest.mark.parametrize("skip_rule", [False, True])
def test_four_generators_run_the_data_centre_without_the_grid(project, monkeypatch, skip_rule):  # fmt: skip
    """Its dispatch keeps the UPS battery charged, as the project's rule asks. Without the rule the battery stands empty,
    and the design would seem to fail."""
    if skip_rule:
        solve = normal_operation.dispatch
        monkeypatch.setattr(
            normal_operation, "dispatch", lambda *a, island, **k: solve(*a, **k)
        )
    got, _ = run(project, FOUR, I.grid_code(project[3]))
    (alone,) = [x for x in got.checks if x.id == G.ISLAND]
    assert alone.status == (C.FAIL if skip_rule else C.PASS), alone.detail


@pytest.mark.parametrize("on,normal,was,status,says", [
    (True, {}, C.PASS, C.PASS, ""),
    (True, {"without_rule": "WHY", "impossible": True}, C.PASS, C.FAIL, "WHY. So the project's rule"),
    (True, {"without_rule": "WHY"}, C.PASS, C.OPEN, "WHY. So the project's rule"),
    (True, {"without_rule": "WHY"}, C.FAIL, C.FAIL, "WHY. So the project's rule"),
    (False, {}, C.PASS, C.PASS, "does not ask its optimisation"),
    (False, {}, C.FAIL, C.FAIL, "does not ask its optimisation"),
])  # fmt: skip
def test_the_check_without_the_grid_says_whether_its_dispatch_kept_the_rule(on, normal, was, status, says):  # fmt: skip
    judged = C.Check(G.ISLAND, G.ALONE, was, "As told", G.NAME, G._SOURCE, assumed=())
    cfg = SolverConfig(island_constraints=on)
    got = G._with_rule(judged, cfg, normal_operation.Normal(C.SERVED, **normal))
    assert got.status == status and "As told" in got.detail and says in got.detail
    assert (got == judged) == (not says)


def test_a_stop_during_the_dispatch_ends_the_run_there(project):
    stop = threading.Event()
    stop.set()
    with pytest.raises(search.Stopped):
        run(project, FOUR, None, stop=stop)


def test_what_was_found_for_the_site_before_is_not_applied_to_the_design(project, monkeypatch):  # fmt: skip
    """The frequency limits that a user applied belong to the units of that time."""
    from services.solver.island import CUTS_FILE

    folder, seen = project[3], []
    (folder / CUTS_FILE).write_text(json.dumps([{"unit": "old"}]))

    def dispatch(n, cfg, own, **kw):
        seen.append((own / CUTS_FILE).exists())
        return normal_operation.Normal(C.NOT_SERVED, "x")

    monkeypatch.setattr(normal_operation, "dispatch", dispatch)
    try:
        run(project, FOUR, None)
        assert seen == [False] and (folder / CUTS_FILE).exists()
    finally:
        (folder / CUTS_FILE).unlink()


def test_the_grid_code_of_the_project_is_the_one_read_for_the_run(project, monkeypatch):
    """The study gets the content the run was pinned to, under the project's own id."""
    shipped = I.grid_code(project[3])["profile"]
    code = {"id": "ours", "profile": {**shipped, "title": "Our own"}}
    seen = {}

    def study(own, settings, **_):
        there = ce.grid_codes_dir(own) / "ours.yaml"
        seen.update(settings=settings, title=yaml.safe_load(there.read_text())["title"], known=ce.profiles(own))  # fmt: skip
        return {"results": {"compliance": [], "short_circuit": []}}

    monkeypatch.setattr(ce, "run", study)
    assert G.OLD_CUTS not in run(project, FOUR, code)[0].reason
    (project[3] / "island_cuts.json").write_text('{"cuts": []}')
    got, _ = run(project, FOUR, code)
    assert G.OLD_CUTS in got.reason
    assert seen["settings"] == {"invest": False, "profile": "ours"}
    assert seen["title"] == "Our own" and seen["known"]["ours"] == "Our own"
    assert got.grid_code.name == "ours"
    # A study without a table of results has decided nothing.
    (first, *_) = got.checks
    assert (first.id, first.status) == ("load_flow", C.OPEN)


def test_a_model_that_cannot_be_drafted_says_why(project, monkeypatch):
    def refuse(own, **_):
        raise ce.HTTPException(
            422, f"{own.storage_path}/x.nc: the network has no bus voltage"
        )

    monkeypatch.setattr(ce, "draft", refuse)
    got, _ = run(project, FOUR, None)
    assert (got.status, got.checks) == (C.OPEN, ())
    assert "the run/x.nc: the network has no bus voltage" in got.reason


def checks(project, folder, **kept):
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    offered, cfg, raw, _ = project
    held = normal_operation.island_of(
        load_island_config(folder / SIDECAR_NAME), offered.members, FOUR
    )
    n = built(offered, FOUR)
    normal = normal_operation.dispatch(
        n.copy(), cfg, folder, island=held, room=G.room_of(n, folder)[0]
    )
    own = normal_operation.island_of(raw, offered.members, FOUR)
    got, _ = G.run(n, cfg, own, folder, I.grid_code(folder), "pin", DESIGN, stop=threading.Event(), normal=normal, **kept)  # fmt: skip
    return normal, got


def test_the_chosen_set_keeps_the_room_its_engines_share_and_no_check_fails(project):
    folder = project[3]
    kept = {}
    normal, got = checks(project, folder, kept=kept)
    assert normal.room and normal.without_room is None
    assert [c.id for c in got.checks if c.status == C.FAIL] == []
    assert [c.id for c in got.checks if c.status == C.OPEN]  # still not decided
    assert kept["normal"] is normal


def test_a_limit_the_load_flow_finds_too_high_is_corrected_once(project, monkeypatch):
    folder = project[3]
    real = G.room_of

    def too_high(n, at):
        parts, untold = real(n, at)
        return tuple(
            dataclasses.replace(p, limit=p.limit + 20.0) for p in parts
        ), untold

    monkeypatch.setattr(G, "room_of", too_high)
    kept = {}
    normal, got = checks(project, folder, kept=kept)
    assert kept["normal"] is not normal
    assert kept["normal"].room[0].limit.max() < normal.room[0].limit.max()
    assert [c.id for c in got.checks if c.status == C.FAIL] == []
