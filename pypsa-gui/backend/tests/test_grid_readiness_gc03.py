# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The planning-criteria and grid-strength rows of the grid-readiness scorecard (grid-compliance GC-03,
TRGC 15): they read what the campus run's ``planning`` and ``strength`` stages wrote. The planning row
fails closed: a pass needs the summary's "pass" and counts that agree with it. Each strength ratio is judged
on its own profile minimum only; with none stated it reads unknown with its value shown. Hand-written run
files with generic demo figures."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest

from services import campus_electrical_service as ce
from services.adequacy import grid_readiness as G
from tests.test_grid_readiness import PROFILE, _project, _rows
from tests.test_grid_readiness_motor_start import _site

STRENGTH_IDS = ("campus_scr", "campus_escr", "campus_wscr")
BASIS = "Static screen: the RMS or EMT study gives the final answer."


def _run_dir(d):
    run = d / "campus_electrical" / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / "campus.yaml").write_text("campus: {}\n")
    return run


def _card(d, profile=PROFILE, dirs=()):
    return _rows(G.grid_readiness(d, _site(), profile, profile_dirs=dirs))


def _profile_with(tmp_path, **limits):
    from gridspine.templates.grid_codes import load_grid_code

    p = load_grid_code(PROFILE, raw=True)
    for k, v in limits.items():
        p[k] = {"value": v, "clause": "demo clause 1.2", "source": "code"}
    codes = tmp_path / "codes"
    codes.mkdir(exist_ok=True)
    (codes / "with_strength.yaml").write_text(json.dumps(p))
    return "with_strength", (codes,)


# ── the planning row ────────────────────────────────────────────────────────


def _planning(
    d,
    verdict="pass",
    cases=4,
    failures=0,
    not_converged=(),
    unscreened=(),
    excluded=(),
    table_fails=None,
    hours=(168, 168),
    not_judged=None,
    table_not_judged=None,
    unstated=None,
    branch_years=None,
    reason=None,
    tie_open=False,
):
    run = _run_dir(d)
    if tie_open:
        (run / "campus.yaml").write_text("campus: {pcc: {tie_normally_open: true}}\n")
    meta = {
        "verdict": verdict,
        "cases": cases,
        "failures": failures,
        "excluded": list(excluded),
        "not_converged": list(not_converged),
        "unscreened": list(unscreened),
        "hours_rule": "every-hour-1",
        "hours_total": hours[0],
        "hours_judged": hours[1],
        "source": "campus N-1 (branches and units)",
        "profile": "demo",
        "notes": [],
        **({} if not_judged is None else {"not_judged": not_judged}),
        **({} if unstated is None else {"unstated_connections": unstated}),
        **({} if branch_years is None else {"branch_years": branch_years}),
        **({} if reason is None else {"not_judged_reason": reason}),
    }
    (run / ce.PLANNING_META).write_text(json.dumps(meta))
    fails = failures if table_fails is None else table_fails
    unjudged = (not_judged or 0) if table_not_judged is None else table_not_judged
    rows = [
        {
            "period": 2030,
            "contingency_id": f"c{i}",
            "kind": "branch",
            "hour": 3,
            "verdict": "fail"
            if i < fails
            else "not_judged"
            if i < fails + unjudged
            else "pass",
            "hours_due": hours[0],
            "hours_judged": hours[1],
            "hours_failed": 41 - i if i < fails else 0,
            "failing_hours": "3-43" if i < fails else "",
            "worst_loading_hour": 158,
            "worst_loading_pct": 107.46 if i < fails else 86.3,
        }
        for i in range(cases)
    ]
    pd.DataFrame(
        rows,
        columns=None
        if rows
        else ["period", "contingency_id", "kind", "hour", "verdict"],
    ).to_csv(run / "campus_planning.csv", index=False)


def test_the_planning_verdict_map_is_pinned_whole():
    seen = {
        v: G.planning_verdict(v)
        for v in (
            "pass",
            "fail",
            "incomplete",
            "not_evaluated",
            "error",
            "",
            "PASS",
            None,
            1,
        )
    }
    assert seen == {
        "pass": "pass",
        "fail": "fail",
        "incomplete": "unknown",
        "not_evaluated": "unknown",
        "error": "unknown",
        "": "unknown",
        "PASS": "unknown",
        None: "unknown",
        1: "unknown",
    }


def test_a_consistent_pass_passes(tmp_path):
    _planning(tmp_path)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "pass" and row["project_value"] == 0
    assert row["source"].endswith(
        ": thermal, voltage and angle limits after each contingency, on the campus as described, without the purchases"
    )
    assert row["note"] == (
        "Contingencies from campus N-1 (branches and units). 4 outages "
        "screened at every hour of the project (168). 0 fail."
    )


def test_a_pass_whose_rows_judged_fewer_hours_than_due_is_refused(tmp_path):
    """The summary says every hour was judged, one row says 160 of 168."""
    _planning(tmp_path)
    path = next(tmp_path.rglob("campus_planning.csv"))
    rows = pd.read_csv(path)
    rows.loc[0, "hours_judged"] = 160
    rows.to_csv(path, index=False)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown"
    assert "disagrees with its own counts" in row["note"]


def test_the_same_outage_in_two_periods_says_that_each_period_counts(tmp_path):
    _planning(tmp_path, cases=2)
    table = tmp_path / "campus_electrical/run/campus_planning.csv"
    frame = pd.read_csv(table)
    frame.loc[1, "period"] = 2040
    frame.to_csv(table, index=False)
    assert (
        "2 outages (each period counted) screened"
        in _card(tmp_path)[G.PLANNING_ID]["note"]
    )


@pytest.mark.parametrize("lacks", ["mark", "summary", "table"])
def test_a_screen_of_two_hours_per_period_is_out_of_date_never_a_verdict(
    tmp_path, lacks
):
    _planning(tmp_path)
    run = tmp_path / "campus_electrical" / "run"
    if lacks != "table":
        meta = json.loads((run / ce.PLANNING_META).read_text())
        for key in (
            ["hours_rule"] if lacks == "mark" else ["hours_total", "hours_judged"]
        ):
            del meta[key]
        (run / ce.PLANNING_META).write_text(json.dumps(meta))
    else:
        table = pd.read_csv(run / "campus_planning.csv")
        table.drop(columns=["hours_due", "failing_hours"]).to_csv(
            run / "campus_planning.csv", index=False
        )
    if lacks == "mark":  # what the page and the chat read
        assert ce._planning_results(run)["out_of_date"] is True
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert row["note"].startswith("Out of date: this run screened each outage at two")


def test_hours_that_were_not_judged_never_pass(tmp_path):
    _planning(tmp_path, verdict="incomplete", hours=(168, 167))
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown"
    assert "screened at 167 of 168 hours, so the screen cannot pass." in row["note"]
    _planning(tmp_path, verdict="pass", hours=(168, 167))
    assert _card(tmp_path)[G.PLANNING_ID]["verdict"] == "unknown"


def test_a_pass_with_a_row_that_was_not_judged_is_unknown(tmp_path):
    _planning(tmp_path)
    path = tmp_path / "campus_electrical" / "run" / "campus_planning.csv"
    table = pd.read_csv(path)
    table.loc[0, "verdict"] = "not_judged"
    table.to_csv(path, index=False)
    assert _card(tmp_path)[G.PLANNING_ID]["verdict"] == "unknown"


def test_the_failing_outages_are_named_with_their_hours(tmp_path):
    _planning(tmp_path, verdict="fail", failures=4)
    assert (
        "4 fail. “c0” in 2030 fails at 41 of 168 hours, 107.5 % loading at worst (hour 158). "
        "“c1” in 2030 fails at 40 of 168 hours, 107.5 % loading at worst (hour 158). "
        "“c2” in 2030 fails at 39 of 168 hours, 107.5 % loading at worst (hour 158). 1 more fails."
    ) in _card(tmp_path)[G.PLANNING_ID]["note"]


def test_a_failing_case_fails(tmp_path):
    _planning(tmp_path, verdict="fail", failures=1)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "fail" and row["project_value"] == 1


def test_a_non_converged_case_is_a_violation(tmp_path):
    _planning(tmp_path, verdict="fail", not_converged=["period 2030 hour 3"])
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "fail" and row["project_value"] == 1
    assert (
        "The load flow has no solution before any outage, which fails every outage of the hour "
        "(period 2030 hour 3)." in row["note"]
    )


def test_a_pass_with_a_non_converged_case_disagrees_with_itself_and_is_unknown(
    tmp_path,
):
    _planning(tmp_path, verdict="pass", not_converged=["period 2030 hour 3"])
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert (
        row["note"]
        == "The run's planning record disagrees with its own counts: rerun the campus study."
    )


@pytest.mark.parametrize(
    "over",
    [
        {"excluded": ["TSO_7"]},
        {"unscreened": ["period 2030 hour 3"]},
        {"failures": 1},
        {"table_fails": 1},
        {"cases": 0},
    ],
)
def test_a_pass_whose_counts_or_table_disagree_is_unknown(tmp_path, over):
    _planning(tmp_path, verdict="pass", **over)
    assert _card(tmp_path)[G.PLANNING_ID]["verdict"] == "unknown"


def test_an_incomplete_list_never_passes_and_shows_the_count(tmp_path):
    _planning(tmp_path, verdict="incomplete", excluded=["TSO_7", "line 12"])
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown"
    assert row["note"].endswith(
        "2 contingencies of the list were left out, so the screen cannot pass "
        "(TSO_7, line 12)."
    )


WHY = "the project does not say whether the links “a” and “b” are one connection. State it."
UNSTATED = {"reason": WHY, "links": ["a", "b"]}


def test_a_check_that_was_not_judged_says_why_and_shows_no_count(tmp_path):
    _planning(tmp_path, verdict="incomplete", not_judged=4, unstated=UNSTATED)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert (
        row["note"]
        == f"Contingencies from campus N-1 (branches and units). Not judged: {WHY}"
    )
    # the way to the field that settles it
    assert [row["target"][k] for k in ("component", "entity", "field")] == [
        "Link",
        "a",
        "physical_connection",
    ]
    _planning(
        tmp_path,
        verdict="fail",
        not_judged=4,
        unstated=UNSTATED,
        not_converged=["period 2030"],
    )
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "fail" and row["project_value"] == 1
    assert (
        f"Not judged: {WHY} The load flow has no solution before any outage"
        in row["note"]
    )


def test_a_fail_stays_a_fail_beside_cases_that_were_not_judged(tmp_path):
    _planning(tmp_path, verdict="fail", failures=1, not_judged=3, unstated=UNSTATED)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "fail" and row["project_value"] == 1
    assert " 1 fails. “" in row["note"]
    assert row["note"].endswith(f". 3 not judged: {WHY}")
    _planning(tmp_path, verdict="fail", failures=4, not_judged=0, unstated=UNSTATED)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "fail" and row["project_value"] == 4
    assert " 4 fail. “" in row["note"]
    assert row["note"].endswith(
        f"1 more fails. The split of the flow over two links may be the only cause: {WHY}"
    )
    # only a case that fails is put down to the split, and only while the question is open
    for over in (
        {"failures": 4},
        {"unstated": UNSTATED, "not_converged": ["period 2030"]},
    ):
        _planning(tmp_path, verdict="fail", **over)
        assert "The split of the flow" not in _card(tmp_path)[G.PLANNING_ID]["note"]


@pytest.mark.parametrize(
    "over",
    [
        {"verdict": "pass", "not_judged": 4, "unstated": UNSTATED},
        {
            "verdict": "incomplete",
            "not_judged": 4,
            "unstated": UNSTATED,
            "table_not_judged": 0,
        },
        {
            "verdict": "incomplete",
            "not_judged": 4,
            "unstated": UNSTATED,
            "table_not_judged": 3,
        },
        {"verdict": "incomplete", "not_judged": 4},
        {"verdict": "pass", "not_judged": 0, "unstated": UNSTATED},
        {"verdict": "pass", "table_not_judged": 1},
    ],
)
def test_a_record_that_disagrees_on_what_was_judged_is_unknown(tmp_path, over):
    _planning(tmp_path, **over)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown"
    assert row["note"].startswith("The run's planning record disagrees")


def test_a_pass_from_before_the_check_for_one_connection_does_not_count(
    tmp_path, monkeypatch
):
    _planning(tmp_path)
    monkeypatch.setattr(
        ce, "unstated_not_recorded", lambda run: run == _run_dir(tmp_path)
    )
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert row["note"] == ce.UNSTATED_NOT_RECORDED
    _planning(tmp_path, verdict="fail", failures=1)
    assert _card(tmp_path)[G.PLANNING_ID]["verdict"] == "fail"


OPEN = "the connection to the grid is normally open, and the outage check does not run on the island load flow yet."


@pytest.mark.parametrize("unstated", [None, UNSTATED])
def test_an_open_connection_is_not_judged_and_says_why(tmp_path, unstated):
    _planning(
        tmp_path,
        verdict="incomplete",
        not_judged=4,
        reason=OPEN,
        tie_open=True,
        unstated=unstated,
    )
    row = _card(tmp_path)[G.PLANNING_ID]
    assert (row["verdict"], row["project_value"]) == ("unknown", None)
    assert (
        row["note"]
        == f"Contingencies from campus N-1 (branches and units). Not judged: {OPEN}"
    )
    # stating the links would not settle it, so the row does not lead there
    assert row["target"].get("field") != "physical_connection"


@pytest.mark.parametrize("over", [{"unscreened": ["period 2030 hour 3"]}, {}])
def test_an_open_connection_without_a_case_shows_the_reason(tmp_path, over):
    _planning(
        tmp_path,
        verdict="not_evaluated",
        cases=0,
        not_judged=0,
        reason=OPEN,
        tie_open=True,
        **over,
    )
    row = _card(tmp_path)[G.PLANNING_ID]
    assert (row["verdict"], row["project_value"]) == ("unknown", None)
    assert (
        row["note"].endswith(f"Not judged: {OPEN}") and "cannot pass" not in row["note"]
    )


@pytest.mark.parametrize(
    "over",
    [
        {"verdict": "incomplete", "not_judged": 3},
        {"verdict": "incomplete"},
        {"verdict": "fail", "not_judged": 3, "failures": 1},
        {"verdict": "fail", "not_judged": 4, "not_converged": ["period 2030"]},
        {"verdict": "pass", "not_judged": 4},
        {"verdict": "not_evaluated", "not_judged": 4},
        {"verdict": "incomplete", "cases": 0, "not_judged": 0},
        {"verdict": "incomplete", "not_judged": 4, "table_not_judged": 3},
        # a reason that is no text, where the connection is closed (an open one: "from before", below)
        {"verdict": "incomplete", "not_judged": 4, "reason": " ", "tie_open": False},
        {"verdict": "incomplete", "not_judged": 4, "reason": 1, "tie_open": False},
    ],
)
def test_a_record_of_an_open_connection_that_disagrees_is_unknown(tmp_path, over):
    _planning(tmp_path, **{"reason": OPEN, "tie_open": True, **over})
    row = _card(tmp_path)[G.PLANNING_ID]
    assert (row["verdict"], row["project_value"]) == ("unknown", None)
    assert row["note"].startswith("The run's planning record")


@pytest.mark.parametrize(
    "over",
    [
        {},
        {"verdict": "fail", "failures": 2},
        {"verdict": "incomplete", "excluded": ["T"]},
        {"verdict": "incomplete", "not_judged": 4, "unstated": UNSTATED},
        {"verdict": "incomplete", "not_judged": 4, "reason": " "},
        {"verdict": "incomplete", "not_judged": 4, "reason": 1},
    ],
)
def test_no_result_of_an_open_connection_from_before_counts(tmp_path, over):
    _planning(tmp_path, tie_open=True, **over)
    row = _card(tmp_path)[G.PLANNING_ID]
    assert (row["verdict"], row["project_value"]) == ("unknown", None)
    assert row["note"] == ce.OPEN_TIE_NOT_RECORDED
    assert (
        ce._planning_results(tmp_path / "campus_electrical" / "run")["verdict"]
        == "unknown"
    )


def test_a_run_whose_campus_file_cannot_be_read_is_unknown(tmp_path):
    for broken in (
        "campus: [",
        "- 1\n",
        "campus: {pcc: 1}\n",
        "",
        "x: 1\n",
        "campus:\n",
        'campus: {pcc: {tie_normally_open: "true"}}\n',
        None,
    ):
        _planning(tmp_path)
        path = _run_dir(tmp_path) / "campus.yaml"
        path.unlink() if broken is None else path.write_text(broken)
        row = _card(tmp_path)[G.PLANNING_ID]
        assert (row["verdict"], row["project_value"], row["note"]) == (
            "unknown",
            None,
            ce.CAMPUS_UNREADABLE,
        ), broken


def test_off_grid_the_row_does_not_say_an_open_connection_is_screened(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(G, "grid_case", lambda inp: "islanded")
    _planning(tmp_path, verdict="incomplete", not_judged=4, reason=OPEN, tie_open=True)
    assert _card(tmp_path)[G.PLANNING_ID]["note"].endswith(f"Not judged: {OPEN}")
    _planning(tmp_path, verdict="fail", failures=2, tie_open=True)
    assert _card(tmp_path)[G.PLANNING_ID]["note"] == ce.OPEN_TIE_NOT_RECORDED
    _planning(tmp_path)
    assert _card(tmp_path)[G.PLANNING_ID]["note"].endswith(G.PLANNING_OFF_GRID)


def test_an_open_connection_still_names_what_the_list_left_out(tmp_path):
    _planning(
        tmp_path,
        verdict="incomplete",
        not_judged=4,
        reason=OPEN,
        tie_open=True,
        excluded=["TSO_7"],
    )
    assert _card(tmp_path)[G.PLANNING_ID]["note"].endswith(
        f"Not judged: {OPEN} 1 contingency of the list was left out (TSO_7)."
    )


@pytest.mark.parametrize("error", [True, False])
@pytest.mark.parametrize("tie_open", [True, False])
def test_off_grid_a_run_without_a_result_claims_no_n1_for_an_open_connection(
    tmp_path, monkeypatch, tie_open, error
):
    """The check failed, or the run is from before it."""
    monkeypatch.setattr(G, "grid_case", lambda inp: "islanded")
    _planning(tmp_path, tie_open=tie_open)
    run = tmp_path / "campus_electrical" / "run"
    (run / ce.PLANNING_META).unlink()
    if error:
        (run / ce.PLANNING_ERROR).write_text('{"error": "x"}')
    note = _card(tmp_path)[G.PLANNING_ID]["note"]
    assert note.startswith(
        "The planning screen could not run: x"
        if error
        else "This campus run is from before"
    )
    assert note.endswith(G.PLANNING_OFF_GRID) != tie_open


def test_off_grid_without_a_run_the_row_keeps_its_sentence(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "grid_case", lambda inp: "islanded")
    note = _card(tmp_path)[G.PLANNING_ID]["note"]
    assert note.startswith("No campus run") and note.endswith(G.PLANNING_OFF_GRID)


def test_the_state_serves_no_old_result_of_an_open_connection(tmp_path):
    run = _run_dir(tmp_path)
    assert ce._planning_results(run) is None  # no outage check in this run
    _planning(tmp_path, verdict="fail", failures=2, tie_open=True)
    assert ce._planning_results(run) == {
        "verdict": "unknown",
        "not_judged_reason": ce.OPEN_TIE_NOT_RECORDED,
        "rows": [],
    }
    _planning(tmp_path, verdict="incomplete", not_judged=4, reason=OPEN, tie_open=True)
    now = ce._planning_results(run)
    assert (now["verdict"], now["not_judged_reason"], len(now["rows"])) == (
        "incomplete",
        OPEN,
        4,
    )
    (run / ce.PLANNING_ERROR).write_text('{"error": "x"}')
    assert ce._planning_results(run) == {"error": "x", "verdict": "error"}


def test_the_results_of_a_run_hold_no_old_result_of_an_open_connection(tmp_path):
    """What the page, the run and the chat get, not only the helper."""
    _planning(tmp_path, verdict="fail", failures=2, tie_open=True)
    run = tmp_path / "campus_electrical" / "run"
    (run / ce.cs.COMPLIANCE_CSV).write_text("check,verdict,detail\n")
    (run / ce.cs.REACTIVE_CSV).write_text("period,hour\n")
    (run / ce.cs.SELECTED_CSV).write_text("period,hour,reasons\n2030,1,peak\n")
    (run / ce.cs.REQUIREMENT_JSON).write_text("{}")
    assert ce._results(run)["planning"] == {
        "verdict": "unknown",
        "not_judged_reason": ce.OPEN_TIE_NOT_RECORDED,
        "rows": [],
    }


def test_nothing_screened_never_passes(tmp_path):
    _planning(
        tmp_path, verdict="not_evaluated", cases=0, unscreened=["period 2030 hour 3"]
    )
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown"
    assert row["note"] == (
        "Contingencies from campus N-1 (branches and units). No contingency was screened, so the "
        "screen cannot pass. No contingency to screen (period 2030 hour 3)."
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"cases": True},
        {"cases": -1},
        {"failures": "0"},
        {"excluded": "TSO_7"},
        {"not_judged": "c1"},
        {"unstated_connections": "c1"},
        {"unstated_connections": {"reason": 1}},
    ],
)
def test_an_unreadable_record_is_unknown(tmp_path, bad):
    _planning(tmp_path)
    run = tmp_path / "campus_electrical" / "run"
    meta = {**json.loads((run / ce.PLANNING_META).read_text()), **bad}
    (run / ce.PLANNING_META).write_text(json.dumps(meta))
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown" and row["note"].startswith(
        "The run's planning record is unreadable"
    )


def test_a_planning_table_without_a_verdict_column_is_unknown_never_a_crash(tmp_path):
    _planning(tmp_path)
    run = tmp_path / "campus_electrical" / "run"
    pd.read_csv(run / "campus_planning.csv").drop(columns="verdict").to_csv(
        run / "campus_planning.csv", index=False
    )
    assert _card(tmp_path)[G.PLANNING_ID]["verdict"] == "unknown"


def test_a_planning_error_and_no_run_read_unknown(tmp_path):
    assert (
        _card(tmp_path)[G.PLANNING_ID]["note"]
        == "No campus run with the planning screen yet: run the campus study."
    )
    run = _run_dir(tmp_path)
    assert _card(tmp_path)[G.PLANNING_ID]["note"] == (
        "This campus run is from before the planning screen: rerun the campus study."
    )
    (run / ce.PLANNING_ERROR).write_text(json.dumps({"error": "demo failure"}))
    row = _card(tmp_path)[G.PLANNING_ID]
    assert (
        row["verdict"] == "unknown"
        and row["note"] == "The planning screen could not run: demo failure."
    )


# ── the strength rows ───────────────────────────────────────────────────────


def _poc(
    stage="2030",
    poc="MV",
    p=10.0,
    scr=4.0,
    escr=3.5,
    scr_i=6.0,
    escr_i=5.5,
    outage="L1",
    islands="[]",
):
    return {
        "stage": stage,
        "poc": poc,
        "bus": poc,
        "group": "campus",
        "p_mw": p,
        "q_c_mvar": 0.0,
        "sk_intact_mva": scr_i * p,
        "scr_intact": scr_i,
        "escr_intact": escr_i,
        "worst_outage": outage,
        "sk_worst_mva": scr * p,
        "scr_worst": scr,
        "escr_worst": escr,
        "islanding_outages": islands,
        "outage_method": "exact",
        "note": "",
        "label": "static screen; binding answer is the RMS/EMT study",
    }


def _group(stage="2030", p=10.0, wscr=4.0, wscr_i=6.0, outage="L1", islands="[]"):
    return {
        "stage": stage,
        "group": "campus",
        "pocs": "['MV']",
        "p_mw": p,
        "wscr_intact": wscr_i,
        "worst_outage": outage,
        "wscr_worst": wscr,
        "islanding_outages": islands,
        "outage_method": "exact",
        "note": "",
        "label": "static screen; binding answer is the RMS/EMT study",
    }


def _strength(d, pocs=None, groups=None, meta=None):
    run = _run_dir(d)
    (run / ce.STRENGTH_META).write_text(
        json.dumps(meta or {"pocs": ["MV"], "stages": ["2030"], "notes": []})
    )
    pd.DataFrame(pocs if pocs is not None else [_poc()]).to_csv(
        run / "campus_strength.csv", index=False
    )
    pd.DataFrame(groups if groups is not None else [_group()]).to_csv(
        run / "campus_strength_groups.csv", index=False
    )


def test_with_no_minimum_each_ratio_is_shown_and_unknown(tmp_path):
    _strength(tmp_path)
    card = _card(tmp_path)
    for rid, value in zip(STRENGTH_IDS, (4.0, 3.5, 4.0)):
        row = card[rid]
        assert (
            row["verdict"] == "unknown"
            and row["project_value"] == value
            and row["limit"] is None
        )
        assert row["source"].endswith(f"states no {rid.split('_')[1].upper()} minimum")
        assert row["note"].count(BASIS) == 1 and row["note"].endswith(BASIS)
    assert card["campus_scr"]["note"] == (
        "Lowest SCR 4 at PoC MV, stage 2030 (worst outage L1 · intact 6): the "
        "profile states no SCR minimum, so it is shown, not judged. " + BASIS
    )


def test_each_ratio_is_judged_on_its_own_minimum_only(tmp_path):
    _strength(tmp_path)
    profile, dirs = _profile_with(tmp_path, scr_min=3.0, escr_min=3.6)
    card = _card(tmp_path, profile, dirs)
    scr, escr, wscr = (card[r] for r in STRENGTH_IDS)
    assert (scr["verdict"], scr["limit"], scr["assumed"]) == ("pass", 3.0, False)
    assert scr["note"].endswith(f"at or above the minimum 3. {BASIS}")
    assert (escr["verdict"], escr["limit"]) == ("warn", 3.6)
    assert escr["source"].endswith(": demo clause 1.2")
    # no wscr_min: never judged on the SCR minimum
    assert (wscr["verdict"], wscr["limit"]) == ("unknown", None)
    for row in (scr, escr, wscr):
        assert row["note"].count(BASIS) == 1


YEARS = {"reason": "the campus file gives no build year for “NEW”."}


@pytest.mark.parametrize(
    ("kw", "value", "verdict", "words"),
    [
        (
            {"verdict": "incomplete", "not_judged": 2},
            None,
            "unknown",
            "0 fail. 2 not judged: the campus file gives no build year for “NEW”.",
        ),
        (
            {"verdict": "incomplete", "not_judged": 4},
            None,
            "unknown",
            "Not judged: the campus file gives no build year for “NEW”.",
        ),
        (
            {"verdict": "fail", "failures": 1, "not_judged": 1},
            1,
            "fail",
            "1 not judged: the campus file gives no build year for “NEW”.",
        ),
    ],
)
def test_the_planning_row_counts_the_outages_without_known_years(
    tmp_path, kw, value, verdict, words
):
    _planning(tmp_path, branch_years=YEARS, **kw)
    row = _card(tmp_path)["planning_criteria"]
    assert (row["project_value"], row["verdict"]) == (value, verdict)
    assert words in row["note"] and "split of the flow" not in row["note"]


def test_a_planning_record_with_wrong_words_on_the_years_is_unreadable(tmp_path):
    _planning(tmp_path, branch_years=["x"])
    row = _card(tmp_path)["planning_criteria"]
    assert row["verdict"] == "unknown" and "unreadable" in row["note"]


def test_no_ratio_passes_on_a_branch_that_is_not_built_yet(tmp_path):
    """A cable without a build year in the campus file counts in every period and only makes the grid look stronger."""
    _strength(tmp_path)
    (_run_dir(tmp_path) / "campus_branch_years.json").write_text(
        json.dumps({"later": {"NEW": [2030]}})
    )
    profile, dirs = _profile_with(tmp_path, scr_min=3.0, escr_min=3.6)
    card = _card(tmp_path, profile, dirs)
    assert card["campus_scr"]["verdict"] == "unknown"
    assert (
        "Not judged as passed: the campus file gives no build year for “NEW”"
        in card["campus_scr"]["note"]
    )
    assert card["campus_escr"]["verdict"] == "warn"


@pytest.mark.parametrize(
    "text",
    ["[1]", '{"later": 5}', '{"later": {"NEW": [20', "[" * 100_000],
    ids=["list", "number", "cut off", "deep"],
)
def test_a_record_of_the_build_years_that_cannot_be_read_judges_no_ratio(
    tmp_path, text
):
    from gridspine.drivers.campus_study import BRANCH_YEARS_UNREADABLE

    _strength(tmp_path)
    (_run_dir(tmp_path) / "campus_branch_years.json").write_text(text)
    profile, dirs = _profile_with(tmp_path, scr_min=3.0, escr_min=3.6)
    card = _card(tmp_path, profile, dirs)
    for rid in ("campus_scr", "campus_escr", "campus_wscr"):
        assert card[rid]["verdict"] == "unknown"
        assert card[rid]["note"].startswith(BRANCH_YEARS_UNREADABLE)


def test_a_value_just_below_the_minimum_never_prints_equal_to_it(tmp_path):
    _strength(tmp_path, pocs=[_poc(scr=2.99996)])
    profile, dirs = _profile_with(tmp_path, scr_min=3.0)
    row = _card(tmp_path, profile, dirs)["campus_scr"]
    assert row["verdict"] == "warn" and row["project_value"] == 2.99996
    assert (
        "Lowest SCR 2.99996 at PoC MV" in row["note"]
        and "below the minimum 3." in row["note"]
    )


def test_the_least_ratio_over_pocs_and_stages_is_shown_and_ties_go_to_the_first(
    tmp_path,
):
    pocs = [
        _poc("2031", "LV2", scr=2.5, outage="L9"),
        _poc("2030", "MV", scr=3.0),
        _poc("2030", "LV1", scr=2.5, outage="L4"),
        _poc("2030", "LV3", p=0.0, scr=float("nan")),
    ]
    _strength(tmp_path, pocs=pocs)
    row = _card(tmp_path)["campus_scr"]
    assert (
        row["project_value"] == 2.5
        and "at PoC LV1, stage 2030 (worst outage L4 · intact 6)" in row["note"]
    )


def test_a_stage_with_no_converter_connected_is_left_out(tmp_path):
    _strength(
        tmp_path,
        pocs=[_poc(p=0.0, scr=float("nan"), escr=float("nan")), _poc("2031", scr=5.0)],
    )
    row = _card(tmp_path)["campus_scr"]
    assert row["project_value"] == 5.0 and "stage 2031" in row["note"]


def test_a_connected_poc_with_no_ratio_is_unknown_and_named_never_dropped(tmp_path):
    _strength(
        tmp_path,
        pocs=[
            _poc(scr=4.0),
            _poc("2031", "LV1", scr=float("nan"), outage="L7"),
            _poc("2032", "LV2", scr=float("nan"), outage=float("nan")),
        ],
    )
    profile, dirs = _profile_with(tmp_path, scr_min=3.0)
    row = _card(tmp_path, profile, dirs)["campus_scr"]
    # the value found is shown, but the gap caps a pass at unknown
    assert row["verdict"] == "unknown" and row["project_value"] == 4.0
    assert row["note"] == (
        "Lowest SCR 4 at PoC MV, stage 2030 (worst outage L1 · intact 6): at or above the minimum 3. "
        "No SCR at PoC LV1, stage 2031 (worst outage L7): the fault level under its worst outage "
        "was not found. " + BASIS
    )


def test_a_gap_never_hides_a_ratio_found_below_the_minimum(tmp_path):
    _strength(
        tmp_path,
        pocs=[
            _poc("2030", "LV1", scr=float("nan"), outage=float("nan")),
            _poc("2031", scr=2.0),
        ],
    )
    profile, dirs = _profile_with(tmp_path, scr_min=3.0)
    row = _card(tmp_path, profile, dirs)["campus_scr"]
    assert row["verdict"] == "warn" and row["project_value"] == 2.0
    assert row["note"] == (
        "Lowest SCR 2 at PoC MV, stage 2031 (worst outage L1 · intact 6): below the minimum 3. "
        "No SCR at PoC LV1, stage 2030: the fault level under its worst outage was not found. "
        + BASIS
    )


def test_when_every_outage_islands_the_poc_nothing_is_shown_and_never_zero(tmp_path):
    """The engine leaves an islanding outage out of the worst: with only those, there is no ratio to show.
    The loss of supply is the planning row's fail (GK A2 ruling on H4)."""
    _strength(
        tmp_path,
        pocs=[
            _poc(
                scr=float("nan"),
                escr=float("nan"),
                outage=float("nan"),
                islands="['T2', 'T1']",
            )
        ],
        groups=[_group(wscr=float("nan"), outage=float("nan"), islands="['T1']")],
    )
    profile, dirs = _profile_with(tmp_path, scr_min=3.0)
    card = _card(tmp_path, profile, dirs)
    scr = card["campus_scr"]
    assert scr["verdict"] == "unknown" and scr["project_value"] is None
    assert scr["note"] == (
        "2 outages island the PoC from the grid, so the SCR under them is not evaluated (T1 at PoC MV, "
        "stage 2030, T2 at PoC MV, stage 2030). The planning-criteria row judges that loss of supply. "
        + BASIS
    )
    wscr = card["campus_wscr"]
    assert wscr["verdict"] == "unknown" and wscr["project_value"] is None
    assert wscr["note"].startswith(
        "1 outage islands the group from the grid, so the WSCR under it is not "
        "evaluated (T1 at group campus, stage 2030)."
    )


def test_two_transformers_judge_the_finite_worst_and_an_islanding_outage_caps_a_pass(
    tmp_path,
):
    """Two PCC transformers: losing one leaves a finite SCR, which is judged; a second PoC fed radially islands
    under its outage, which is named and keeps the row from passing."""
    pocs = [
        _poc("2030", "MV", scr=4.0, outage="T1"),
        _poc("2030", "LV1", scr=float("nan"), outage=float("nan"), islands="['L3']"),
    ]
    _strength(tmp_path, pocs=pocs)
    profile, dirs = _profile_with(tmp_path, scr_min=3.0)
    row = _card(tmp_path, profile, dirs)["campus_scr"]
    assert row["verdict"] == "unknown" and row["project_value"] == 4.0
    assert row["note"] == (
        "Lowest SCR 4 at PoC MV, stage 2030 (worst outage T1 · intact 6): at or above the minimum 3. "
        "1 outage islands the PoC from the grid, so the SCR under it is not evaluated (L3 at PoC LV1, stage "
        "2030). The planning-criteria row judges that loss of supply. " + BASIS
    )
    # with no islanding outage the same finite worst passes
    _strength(tmp_path, pocs=pocs[:1])
    assert _card(tmp_path, profile, dirs)["campus_scr"]["verdict"] == "pass"
    # an islanding outage beside a finite worst of the same PoC: the finite worst is judged, never 0
    _strength(
        tmp_path, pocs=[_poc("2030", "MV", scr=2.0, outage="T1", islands="['T9']")]
    )
    row = _card(tmp_path, profile, dirs)["campus_scr"]
    assert row["verdict"] == "warn" and row["project_value"] == 2.0
    assert "(T9 at PoC MV, stage 2030)" in row["note"]


def test_more_than_three_islanding_outages_are_counted_and_elided(tmp_path):
    _strength(tmp_path, pocs=[_poc(scr=4.0, islands="['A', 'B', 'C', 'D']")])
    note = _card(tmp_path)["campus_scr"]["note"]
    assert (
        "4 outages island the PoC from the grid, so the SCR under them is not evaluated (A at PoC MV, stage "
        "2030, B at PoC MV, stage 2030, C at PoC MV, stage 2030, …)."
    ) in note


def test_ids_read_as_text(tmp_path):
    _strength(
        tmp_path, pocs=[_poc(poc="001", scr=4.0)], groups=[{**_group(), "group": "007"}]
    )
    card = _card(tmp_path)
    assert "at PoC 001, stage 2030" in card["campus_scr"]["note"]
    assert "at group 007, stage 2030" in card["campus_wscr"]["note"]


def test_no_converter_at_any_stage_is_unknown(tmp_path):
    _strength(tmp_path, pocs=[_poc(p=0.0)], groups=[_group(p=0.0)])
    for rid in STRENGTH_IDS:
        assert _card(tmp_path)[rid]["note"].startswith(
            "No converter is connected at any stage"
        )


def test_an_open_tie_reads_not_evaluated(tmp_path):
    run = _run_dir(tmp_path)
    (run / ce.STRENGTH_META).write_text(
        json.dumps({"verdict": ce.STRENGTH_NOT_EVALUATED, "note": ce.STRENGTH_OPEN_TIE})
    )
    for rid in STRENGTH_IDS:
        row = _card(tmp_path)[rid]
        assert row["verdict"] == "unknown"
        assert row["note"] == (
            "The tie to the grid is normally open, so there is no grid infeed to judge strength "
            f"against. Strength is not evaluated. {BASIS}"
        )


def test_no_ratio_passes_while_two_links_may_be_one_connection(tmp_path, monkeypatch):
    """Whether the run says so, or is from before that was checked (the ratios would pass)."""
    profile, dirs = _profile_with(tmp_path, scr_min=3.0, escr_min=3.0, wscr_min=3.0)
    why = "the project does not say whether the links “a” and “b” are one connection."
    _strength(
        tmp_path,
        meta={"unstated_connections": {"reason": why, "links": ["a", "b"]}},
    )
    card = _card(tmp_path, profile, dirs)
    for rid in STRENGTH_IDS:
        row = card[rid]
        assert (row["verdict"], row["project_value"]) == ("unknown", None)
        assert row["note"] == f"Not judged: {why} {BASIS}"
        assert (row["target"]["entity"], row["target"]["field"]) == (
            "a",
            "physical_connection",
        )
    _strength(tmp_path)
    assert _card(tmp_path, profile, dirs)["campus_scr"]["verdict"] == "pass"
    monkeypatch.setattr(ce, "unstated_not_recorded", lambda run: True)
    row = _card(tmp_path, profile, dirs)["campus_scr"]
    assert row["verdict"] == "unknown"
    assert row["note"].startswith(ce.UNSTATED_NOT_RECORDED)


def test_a_strength_error_an_older_run_and_a_missing_column_read_unknown(tmp_path):
    run = _run_dir(tmp_path)
    assert (
        "is from before the strength screen: rerun the campus study."
        in _card(tmp_path)["campus_scr"]["note"]
    )
    (run / ce.STRENGTH_ERROR).write_text(json.dumps({"error": "demo failure"}))
    assert _card(tmp_path)["campus_escr"]["note"].startswith(
        "The strength screen could not run: demo failure"
    )
    (run / ce.STRENGTH_ERROR).unlink()
    _strength(tmp_path, pocs=[{k: v for k, v in _poc().items() if k != "scr_worst"}])
    row = _card(tmp_path)["campus_scr"]
    assert row["verdict"] == "unknown" and "has no scr_worst column" in row["note"]


def test_the_scr_row_is_unchanged(tmp_path):
    """The network SCR row stays as it was before the campus strength rows (hash of its whole output)."""
    import hashlib

    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE))["scr"]
    digest = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
    # moved by #2591: SCR requirement text "at the PoC" -> "at the connection point"
    assert digest == "c8a49b4ee4ced90f79a08e1f971d3b0c597db873562ab4cd728cdde8c3e21c27"
    assert not math.isnan(row["project_value"])


# ── edge cases the mutants found ────────────────────────────────────────────


def test_failures_with_no_case_and_a_missing_table_disagree(tmp_path):
    _planning(tmp_path, verdict="fail", cases=0, failures=1)
    assert _card(tmp_path)[G.PLANNING_ID]["note"].startswith(
        "The run's planning record disagrees"
    )
    _planning(tmp_path)
    (tmp_path / "campus_electrical" / "run" / "campus_planning.csv").unlink()
    row = _card(tmp_path)[G.PLANNING_ID]
    assert row["verdict"] == "unknown" and row["note"].startswith(
        "The run's planning record disagrees"
    )


def test_three_names_are_listed_whole_and_a_fourth_is_elided(tmp_path):
    _planning(tmp_path, verdict="fail", not_converged=["a", "b", "c"])
    assert "(a, b, c)." in _card(tmp_path)[G.PLANNING_ID]["note"]
    _planning(tmp_path, verdict="incomplete", excluded=["a", "b", "c"])
    assert _card(tmp_path)[G.PLANNING_ID]["note"].endswith("(a, b, c).")
    _planning(tmp_path, verdict="incomplete", excluded=["a", "b", "c", "d"])
    assert _card(tmp_path)[G.PLANNING_ID]["note"].endswith("(a, b, c, …).")


def test_an_error_with_no_reason_says_so(tmp_path):
    run = _run_dir(tmp_path)
    (run / ce.PLANNING_ERROR).write_text("{}")
    (run / ce.STRENGTH_ERROR).write_text("{}")
    card = _card(tmp_path)
    assert (
        card[G.PLANNING_ID]["note"]
        == "The planning screen could not run, and the run gave no reason."
    )
    assert (
        card["campus_scr"]["note"]
        == f"The strength screen could not run, and the run gave no reason. {BASIS}"
    )


def test_a_profile_error_is_the_source_of_every_new_row(tmp_path):
    _planning(tmp_path)
    _strength(tmp_path)
    card = _card(tmp_path, "no_such_code")
    for rid in (G.PLANNING_ID, *STRENGTH_IDS):
        assert "unknown grid-code profile" in card[rid]["source"]
    assert (
        card["campus_scr"]["verdict"] == "unknown"
        and card["campus_scr"]["project_value"] == 4.0
    )


def test_an_open_tie_with_no_note_still_says_why(tmp_path):
    run = _run_dir(tmp_path)
    (run / ce.STRENGTH_META).write_text(
        json.dumps({"verdict": ce.STRENGTH_NOT_EVALUATED})
    )
    assert (
        _card(tmp_path)["campus_scr"]["note"]
        == f"There is no grid infeed. Strength is not evaluated. {BASIS}"
    )


def test_the_least_ratio_is_found_when_it_comes_last(tmp_path):
    _strength(
        tmp_path,
        pocs=[_poc("2030", "MV", scr=4.0), _poc("2031", "MV", scr=2.0, outage="L5")],
    )
    row = _card(tmp_path)["campus_scr"]
    assert row["project_value"] == 2.0 and "stage 2031 (worst outage L5" in row["note"]


def test_a_row_with_no_converter_size_is_a_gap(tmp_path):
    _strength(
        tmp_path,
        pocs=[_poc(scr=4.0), _poc("2031", "LV1", p=float("nan"), scr=5.0, outage="L7")],
    )
    row = _card(tmp_path)["campus_scr"]
    assert row["verdict"] == "unknown" and (
        " No SCR at PoC LV1, stage 2031 (worst outage L7): " in row["note"]
    )


def test_no_outage_named_reads_so_in_a_value_and_in_a_gap(tmp_path):
    _strength(tmp_path, pocs=[_poc(scr=4.0, outage=float("nan"))])
    assert "(no outage lowers it · intact 6)" in _card(tmp_path)["campus_scr"]["note"]
    _strength(tmp_path, pocs=[_poc(scr=float("nan"), outage=float("nan"))])
    assert _card(tmp_path)["campus_scr"]["note"].startswith(
        "No SCR at PoC MV, stage 2030: the fault level under its worst outage"
    )


def test_a_numeric_outage_name_reads_as_written(tmp_path):
    _strength(
        tmp_path,
        pocs=[_poc(scr=4.0, outage="7"), _poc("2031", scr=5.0, outage=float("nan"))],
    )
    assert "(worst outage 7 · intact 6)" in _card(tmp_path)["campus_scr"]["note"]


def test_a_lone_gap_with_a_minimum_and_a_gap_beside_a_value_with_none_read_unknown(
    tmp_path,
):
    _strength(tmp_path, pocs=[_poc(scr=float("nan"), outage="L7")])
    profile, dirs = _profile_with(tmp_path, scr_min=3.0)
    row = _card(tmp_path, profile, dirs)["campus_scr"]
    assert row["verdict"] == "unknown" and row["limit"] == 3.0
    _strength(
        tmp_path,
        pocs=[
            _poc("2030", "LV1", scr=float("nan"), outage="L7"),
            _poc("2031", scr=2.0),
        ],
    )
    row = _card(tmp_path)["campus_scr"]
    # no minimum: the value found is still shown (option A), and the gap is named
    assert row["verdict"] == "unknown" and row["project_value"] == 2.0
    assert row["note"] == (
        "Lowest SCR 2 at PoC MV, stage 2031 (worst outage L1 · intact 6): the profile states no SCR minimum, "
        "so it is shown, not judged. No SCR at PoC LV1, stage 2030 (worst outage L7): the fault level under its "
        f"worst outage was not found. {BASIS}"
    )


@pytest.mark.parametrize(
    "cell, expect",
    [
        (["T1"], ["T1"]),
        ("['T2', 'T1']", ["T2", "T1"]),
        ("('T1',)", ["T1"]),
        ("'T1'", ["T1"]),
        ("T1 (", ["T1 ("]),
        ("", []),
        ("  ", []),
        (float("nan"), []),
        (None, []),
    ],
)
def test_an_islanding_cell_is_read_as_a_list(cell, expect):
    assert ce.islanding_outages(cell) == expect


def test_the_strength_rows_point_at_the_fault_level_bus_like_the_scr_row(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    _strength(d)
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    assert rows["scr"]["target"] is not None
    for rid in STRENGTH_IDS:
        assert rows[rid]["target"] == rows["scr"]["target"]


def test_a_table_with_more_rows_than_cases_disagrees(tmp_path):
    _planning(tmp_path)
    path = tmp_path / "campus_electrical" / "run" / "campus_planning.csv"
    frame = pd.read_csv(path)
    pd.concat([frame, frame.tail(1)]).to_csv(path, index=False)
    assert _card(tmp_path)[G.PLANNING_ID]["note"].startswith(
        "The run's planning record disagrees"
    )


def test_the_harness_checks_a_judged_strength_row_and_names_the_planning_row(tmp_path):
    """The assistant's checked scorecard: a judged strength row is checked by its declared rule and carries the
    static-screen caveat; the planning row's count is not a number against a limit (GK A2 B1)."""
    from harness import gate_words
    from harness import grid_readiness_calculations as calc

    _planning(tmp_path)
    _strength(tmp_path)
    profile, dirs = _profile_with(tmp_path, scr_min=3.0, escr_min=3.6, wscr_min=3.0)
    card = _card(tmp_path, profile, dirs)
    assert {rid: calc.disposition(card[rid]) for rid in STRENGTH_IDS} == {
        "campus_scr": ("checked", "pass"),
        "campus_escr": ("checked", "warn"),
        "campus_wscr": ("checked", "pass"),
    }
    assert calc.disposition(card[G.PLANNING_ID]) == ("not_scalar", None)
    for rid in STRENGTH_IDS:
        assert calc._registered()[rid] == G.RULE_STRENGTH
        assert (
            calc.CAVEATS[rid]
            == "It is a static screen. The binding answer is the root-mean-square (RMS) or electromagnetic-transient (EMT) study."
        )
    assert all(gate_words.RULE_WORDS[f"dc.{i}"] for i in (G.PLANNING_ID, *STRENGTH_IDS))


@pytest.mark.parametrize(
    "error", [{}, {"error": ""}, {"error": "  "}, {"error": None}, {"error": 3}]
)
def test_a_blank_or_unreadable_reason_reads_as_none_given(error):
    assert (
        G._gc03_failed("planning", error)
        == "The planning screen could not run, and the run gave no reason"
    )
    assert (
        G._gc03_failed("strength", {"error": "demo"})
        == "The strength screen could not run: demo"
    )


def test_the_four_rows_are_gated_as_screening_warnings_on_the_campus_run():
    """Every emitted row is gated or listed as not gated (D8); GC-03's are static screens, so they warn."""
    from services import run_profiles

    gated = {
        row: (severity, source)
        for row, severity, _, source in run_profiles.DC_SCORECARD
    }
    ids = (G.PLANNING_ID, *STRENGTH_IDS)
    assert {i: gated.get(i) for i in ids} == dict.fromkeys(
        ids, ("warn", run_profiles._CAMPUS_RUN)
    )
    assert not set(ids) & set(run_profiles.DC_NOT_GATED)


@pytest.mark.parametrize(
    "cell, name", [(None, None), (float("nan"), None), (7.0, "7.0"), ("L1", "L1")]
)
def test_an_outage_cell_reads_as_text_or_none(cell, name):
    assert G._outage_name(cell) == name


def test_a_row_with_an_islanding_outage_but_no_converter_size_is_still_a_gap(tmp_path):
    _strength(
        tmp_path,
        pocs=[
            _poc(
                p=float("nan"), scr=float("nan"), outage=float("nan"), islands="['T1']"
            )
        ],
    )
    assert (
        " No SCR at PoC MV, stage 2030: the fault level under its worst outage was not found."
        in (" " + _card(tmp_path)["campus_scr"]["note"])
    )


def test_three_islanding_outages_are_listed_whole(tmp_path):
    _strength(tmp_path, pocs=[_poc(scr=4.0, islands="['A', 'B', 'C']")])
    assert (
        "C at PoC MV, stage 2030). The planning-criteria row"
        in _card(tmp_path)["campus_scr"]["note"]
    )
