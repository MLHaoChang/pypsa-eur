# ruff: noqa: F811 -- imported pytest fixtures
"""A campus with switches from the save to the results: the run ends normally,
each study that does not know switches yet says so in its place, and nothing
of an earlier run stands in for it."""

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from fastapi import HTTPException

from gridspine.schema.switches import NOT_CALCULATED
from services import campus_electrical_service as ce, campus_island_cuts as cuts
from services.adequacy import grid_readiness
from services.results.grid_risk_production import campus_run_of
from services.solver.torsional_bands import CLOSED, read_bands
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401  (fixtures)


def with_a_coupler(project, position="closed", **unit):
    """The project's own campus with the load on a second board behind a coupler."""
    spec = yaml.safe_load(ce.draft(project, overwrite=True)["campus_yaml"])
    c = spec["campus"]
    c["buses"]["BOARD"] = {"vn_kv": 20.0}
    c["units"]["DC_LOAD"].update(bus="BOARD", **unit)
    c["switches"] = {
        "BC": {
            "kind": "bus_coupler",
            "from_bus": "MV",
            "to_bus": "BOARD",
            "normal_position": position,
        }
    }
    return yaml.safe_dump(spec, sort_keys=False)


def owner_assets_flags(project):
    from routers.results import _ic_campus_from_response

    return _ic_campus_from_response(
        ce.owner_assets_response(project), None, unsaved=False
    ).flags


def refused(results):
    return {
        k
        for k, v in results.items()
        if isinstance(v, dict) and v.get("error") == NOT_CALCULATED
    }


@pytest.mark.parametrize("position", ["closed", "open"])
def test_a_campus_with_switches_runs_and_says_what_is_not_calculated(hub, position):
    ce.save_campus(hub, with_a_coupler(hub, position))
    out = ce.run(hub, {"k": 1})["results"]
    assert out["transformers"] and out["short_circuit"] and out["selection"]
    assert out["not_calculated"] == (
        "This campus has switches. Not calculated yet: harmonic filter, harmonic emissions, voltage stability, voltage control, voltage dips "
        "and restart, sub-synchronous screens, planning criteria, grid strength, other load power factors, "
        "purchases, equipment schedule, PSS/E and PowerFactory files."
    )
    # the sentence and the reset of an earlier run read CLOSED_PARTS: no part may refuse without being in it
    assert refused(out) == set(ce.CLOSED_PARTS)
    assert (
        out["investment"] is None
        and out["cost"] is None
        and out["compliance_invested"] is None
    )
    rows = {r["check"]: r for r in out["compliance"]}
    if (
        position == "open"
    ):  # the load has no supply: never a pass, and no reason to run again
        assert "pass" not in {
            r["status_as_is"]
            for k, r in rows.items()
            if k not in ("switchgear", "switch_fault_level")
        }
        assert out["unsolved"] is None
    assert rows["switch_fault_level"]["status_as_is"] == "unknown"
    # the same reason in every row, so that the page says it once
    whole = {r.get("no_result") for r in rows.values() if r.get("no_result")}
    assert len(whole) == (position == "open") and all(
        rows["campus_voltage"]["detail"].startswith("Fails: “BOARD” has units")
        and f"outside the limits. {w}" in rows["campus_voltage"]["detail"]
        for w in whole
    )
    if position == "open":
        assert (
            rows["campus_voltage"]["no_result_short"]
            == "No result in 12 of the 12 studied hours."
        )
        assert "First one" not in "".join(
            r.get("not_judged_short", "") for r in out["transformers"]
        )
    levels = {r["bus"]: r for r in out["short_circuit"]}
    assert levels["MV"]["position"] == ""
    if position == "open":  # the board has supply with the coupler closed only
        assert (
            levels["BOARD"]["position"] == "with “BC” closed"
            and levels["BOARD"]["ikss_max_ka"] > 0
        )


def test_nothing_of_the_run_before_the_switches_is_left(hub):
    plain = ce.draft(hub)["campus_yaml"]
    before = ce.run(hub, {"k": 1})["results"]
    assert (
        before["harmonic_scan"].get("error") is None
        and before["investment"] is not None
        and before["load_pf"]["rows"]
    )
    assert before["not_calculated"] is None and before["purchases"] is None
    assert campus_run_of(hub).needs[1] == "campus_run"
    assert not {"position", "no_result"} & {
        k for t in ("short_circuit", "compliance") for r in before[t] for k in r
    }
    ce.save_campus(hub, with_a_coupler(hub))
    state = ce.get_state(
        hub
    )  # not run again yet: outdated, and nothing of a closed study or a purchase counts
    assert (
        state["stale"]
        and state["owner_assets_count"] == 0
        and state["owner_assets_not_calculated"]
    )
    assert all(
        state["results"][part]["error"] == NOT_CALCULATED for part in ce.CLOSED_PARTS
    )
    assert (
        before["harmonic_filter"]["state"] != "error"
        and state["results"]["harmonic_filter"]["state"] == "error"
    )
    assert (
        state["results"]["investment"] is None
        and state["results"]["compliance_invested"] is None
    )
    assert ce.get_investment(hub)["reason"] == NOT_CALCULATED
    # the files of the earlier run are still there: each reader of them asks first
    run = ce.campus_dir(hub) / "run"
    assert (run / ce.cs.COMPLIANCE_INVESTED_CSV).is_file()
    rows, _, unreadable = grid_readiness._campus_after_run(hub)
    assert not unreadable and "status_with_measures" in rows[0]
    assert not [
        k
        for k in rows[0]
        if k.endswith("_with_measures") and k != "status_with_measures"
    ]
    (run / ce.SSTI_SCREENS_META).write_text(json.dumps({"bands": []}))
    assert read_bands(run.parent.parent) == (None, CLOSED)
    for listed in (ce.powerfactory_bundles(hub), ce.psse_bundles(hub)):
        assert not listed["bundles"] and listed["error"] == NOT_CALCULATED
    assert owner_assets_flags(hub) == ("campus_study_purchases_not_calculated",)
    after = ce.run(hub, {"k": 1})["results"]
    assert (
        after["harmonic_scan"].get("error") is None  # the scan reads switches
        and after["harmonic_filter"]["error"] == NOT_CALCULATED
        and after["investment"] is None
    )
    # the parts a run with switches refuses are the ones of the earlier run that were not shown
    assert refused(state["results"]) == refused(after)
    assert campus_run_of(hub).needs[1] == "campus_closed"
    # and back again
    ce.save_campus(hub, plain)
    again = ce.run(hub, {"k": 1})["results"]
    assert again["not_calculated"] is None and again["investment"] is not None


def test_the_frequency_cuts_of_the_run_before_the_switches_are_not_applied(hub):
    """A rerun with switches makes no island check, which the loop read as "all pass"."""
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    cut = {
        "period": 2030,
        "hour": 0,
        "scenario": "seamless",
        "event": "E1",
        "kind": "inertia",
        "required": 25.0,
        "current": 12.5,
        "delta": 12.5,
        "unit": "MW·s",
        "binding": "",
        "derivation": "",
        "heuristic": True,
        "feasible": True,
        "note": "",
    }
    path = ce.campus_dir(hub) / "run" / cuts.FREQ_CUTS_CSV
    pd.DataFrame([cut], columns=list(cuts.CUT_COLUMNS)).to_csv(path, index=False)
    assert cuts._proposed_rows(hub)[0]["applicable"] and cuts._closed(hub) is None
    ce.save_campus(hub, with_a_coupler(hub))
    held = {k: cut[k] for k in ("period", "hour", "scenario", "kind", "required")}
    cuts._write(hub, {"cuts": [held], "trials": []})
    got = cuts.get_cuts(hub)
    assert got["proposed"] == [] and got["not_calculated"] == NOT_CALCULATED
    # its cuts of unknown origin get no offer of a search that would be refused
    assert got["origin"]["state"] == "unknown" and got["new_search"] is False
    assert "Search for new cuts" not in got["origin"]["note"]
    never = lambda *_: pytest.fail("the hub was solved")  # noqa: E731
    for start in (
        lambda: cuts.apply_loop(hub, solve=never, rerun=never, stop_event=None),
        lambda: cuts.start_apply_job(hub, "user"),
    ):
        with pytest.raises(HTTPException) as exc:
            start()
        assert exc.value.status_code == 422 and exc.value.detail == NOT_CALCULATED


def test_an_earlier_optimisation_is_not_shown_beside_switches(hub, monkeypatch):
    ce.draft(hub)
    monkeypatch.setattr(ce, "_milp_results", lambda d: {"summary": {"gap": 0.1}})
    assert (
        ce.get_milp(hub)["summary"] and NOT_CALCULATED not in ce.get_milp(hub)["notes"]
    )
    ce.save_campus(hub, with_a_coupler(hub))
    got = ce.get_milp(hub)
    assert got["summary"] is None and got["notes"][0] == NOT_CALCULATED
    assert ce.get_state(hub)["milp"]["results"] is None


def test_switches_beside_island_data_are_not_saved(hub):
    text = with_a_coupler(hub, island={"critical": True})
    with pytest.raises(HTTPException) as exc:
        ce.save_campus(hub, text)
    assert exc.value.status_code == 422 and str(exc.value.detail).startswith(
        "Switches together with island data"
    )


def test_the_optimisation_and_the_schedule_are_refused_before_they_start(hub):
    from services import equipment_schedule

    ce.save_campus(hub, with_a_coupler(hub))
    for start in (
        lambda: ce.start_milp_job(hub, {"k": 1}),
        lambda: equipment_schedule.for_project(hub),
    ):
        with pytest.raises(HTTPException) as exc:
            start()
        assert exc.value.status_code == 422 and exc.value.detail == NOT_CALCULATED
    assert ce.milp_job_status(hub) is None and not (ce.campus_dir(hub) / "run").exists()


def test_the_grid_readiness_takes_no_pass_from_before_the_switches(hub):
    from services.adequacy.grid_readiness import grid_readiness_for

    ce.draft(hub)
    ce.run(hub, {"k": 1})
    closed = [
        r
        for r in grid_readiness_for(hub, source="saved")["rows"]
        if "grid study" not in r["note"]
    ]
    ce.save_campus(hub, with_a_coupler(hub))
    after = {r["id"]: r for r in grid_readiness_for(hub, source="saved")["rows"]}
    said = [r for r in after.values() if NOT_CALCULATED in r["note"]]
    assert not [r["note"] for r in said if "could not run" in r["note"]]
    assert len(said) >= 4 and {r["verdict"] for r in said} == {"unknown"}, closed


def test_a_contingency_list_is_refused_with_switches(hub):
    ce.save_campus(hub, with_a_coupler(hub))
    with pytest.raises(
        HTTPException,
        match="Contingency lists do not support a campus with switches yet",
    ) as e:
        ce.put_contingency_list(
            hub,
            b"CONTINGENCY A\nOPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1\nEND\nEND\n",
            "tso.con",
            None,
        )
    assert e.value.status_code == 422


@pytest.mark.parametrize(
    "text, yes",
    [
        ("campus: {switches: {A: 1}}", True),
        ("campus: {interlocks: {A: 1}}", True),
        ("campus: {switches: {}}", False),
        ("switches: {A: 1}\ncampus: {}", True),
        ("campus: [switches", True),
        ("campus: [", False),
        ("", False),
    ],
)
def test_whether_the_saved_file_has_switches(tmp_path, text, yes):
    assert ce.switches_now(tmp_path) is False
    (tmp_path / ce.CAMPUS_FILE).write_text(text)
    assert ce.switches_now(tmp_path) is yes


def test_a_campus_file_that_cannot_be_read_leaves_the_page_and_the_readiness_open(
    hub, monkeypatch
):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    path.write_text(path.read_text() + "\n# interlocks\n")

    def unreadable(spec):
        raise RuntimeError("this file cannot be read")

    monkeypatch.setattr(ce, "has_switches", unreadable)
    assert ce.switches_now(path.parent) is True  # the word is in it
    assert ce.get_state(hub)["campus_yaml"] == path.read_text()
    assert ce.get_milp(hub)["summary"] is None
    assert grid_readiness.grid_readiness_for(hub)["rows"]


def test_the_campus_file_is_read_once_for_all_who_ask_about_switches(hub, monkeypatch):
    plain = ce.draft(hub)["campus_yaml"]
    ce.save_campus(hub, with_a_coupler(hub))
    ce.run(hub, {"k": 1})
    asked = []
    real = ce.has_switches
    monkeypatch.setattr(ce, "has_switches", lambda spec: asked.append(1) or real(spec))
    ce._file_has_switches.cache_clear()
    ce.get_state(hub)
    grid_readiness.grid_readiness_for(hub)
    assert len(asked) == 1
    ce.save_campus(hub, plain)
    asked.clear()  # a save is noticed at once
    assert ce.switches_now(ce.campus_dir(hub)) is False and len(asked) <= 1


def test_the_page_compares_with_the_sentence_the_engine_writes():
    page = Path(__file__).parents[2] / "frontend/src/api/campusElectrical.ts"
    assert f"NOT_CALCULATED = '{NOT_CALCULATED}'" in page.read_text()


def test_at_most_200_resonance_rows_go_to_the_page_and_the_rest_is_counted():
    def row(verdict, h_r=5.0):
        return {"h_r": h_r, "verdict": verdict}

    few = [row("clear"), row("flag"), row("not evaluated", None)]
    assert ce._resonance_shown(few) == {
        "resonance": few,
        "resonance_counts": {"found": 2, "inside": 1, "open": 1, "more": 0},
    }
    rows = [
        *[row("clear")] * 150,
        *[row("not evaluated")] * 150,
        *[row("flag")] * 100,
        row("not evaluated", None),
    ]
    out = ce._resonance_shown(rows)
    shown = out["resonance"]
    assert len(shown) == ce.MAX_RESONANCE_ROWS == 200
    # the row for positions not scanned and every flag stay, then rows not judged; none that reads clear
    assert [r["verdict"] for r in shown] == [
        *["not evaluated"] * 99,
        *["flag"] * 100,
        "not evaluated",
    ]
    assert shown[-1]["h_r"] is None
    assert out["resonance_counts"] == {
        "found": 400,
        "inside": 100,
        "open": 151,
        "more": 201,
    }


def test_a_stop_in_the_harmonic_scan_ends_the_run_and_is_no_scan_error(
    tmp_path, monkeypatch
):
    def stopped(run, profile, profile_dirs, should_stop=None):
        assert should_stop is stop
        raise ce.Stopped("the harmonic scan was stopped")

    stop = lambda: True  # noqa: E731
    monkeypatch.setattr(ce.cs, "harmonic_scan_campus", stopped)
    with pytest.raises(ce.Stopped):
        ce._harmonic_scan(tmp_path, "profile", (), stop)
    assert not (tmp_path / ce.HARMONIC_SCAN_ERROR).exists()
    with pytest.raises(ce.CampusRunAborted, match="aborted during harmonic_scan"):
        with ce._aborted_on_stop("harmonic_scan"):
            ce._harmonic_scan(tmp_path, "profile", (), stop)
