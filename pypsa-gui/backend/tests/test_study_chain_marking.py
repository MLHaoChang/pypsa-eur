# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Which study stages the app can mark as done, tied to the code that writes their records."""

from __future__ import annotations

import ast
import json
import pathlib
import re

import pytest

from services import study_chain
from services.study_chain import bundle as B
from services.study_chain import bundle_chain, feedback_store, marking
from services.study_chain import record as R
from tests.test_study_chain_every_site import TEMPLATES

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def test_the_stages_that_have_a_writer_and_the_ones_that_have_none():
    assert {s: marking.writers(s) for s in R.STAGES} == {
        "inputs": ["optimisation", "scenario_copy"],
        "load": ["load_profile"],
        "time_base": [],
        "ram": ["reliability_study", "scenario_copy"],
        "planning": ["feedback_run", "scenario_copy"],
        "dispatch": [],
        "dynamics": [],
        "report": [],
    }


def test_the_fact_follows_the_runners(monkeypatch):
    monkeypatch.setitem(bundle_chain.STAGE_RUNNERS, "load", lambda r: None)
    assert marking.writers("load") == ["load_profile", "scenario_copy"]
    monkeypatch.delitem(bundle_chain.STAGE_RUNNERS, "ram")
    assert marking.writers("ram") == ["reliability_study"]


def test_the_feedback_run_records_the_stage_it_names(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(study_chain, "record_stage", lambda d, stage, **kw: seen.append(stage))  # fmt: skip
    monkeypatch.setattr(feedback_store, "constraints_out", lambda *a: [])
    feedback_store._write_planning(tmp_path, "r1", 1, {}, "net", {}, None, None)
    assert seen == [feedback_store.STAGE]


def test_no_other_module_records_a_study_stage():
    """A new writer must be named in ``marking.writers``, or the app goes on saying it cannot mark the stage."""
    found = set()
    for folder in ("services", "routers", "harness"):
        for path in (BACKEND / folder).rglob("*.py"):
            for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(call, ast.Call) and "record_stage" in (
                    getattr(call.func, "attr", None),
                    getattr(call.func, "id", None),
                ):
                    found.add(str(path.relative_to(BACKEND)))
    assert (
        found
        == {
            "services/integrated_design/store.py",  # the design's own steps, another group of stages
            "services/study_chain/bundle_chain.py",
            "services/study_chain/feedback_store.py",
            "services/study_chain/load_record.py",
            "services/study_chain/run_record.py",
            "services/study_chain/study_record.py",
        }
    )


@pytest.mark.parametrize(
    "stage, where, words",
    [
        ("time_base", "not_yet", "yet. This is"),
        ("planning", "elsewhere", "yet, only in the copies that “Three futures” makes"),
        (
            "planning",
            "elsewhere",
            "on the Scenarios page (in Guided: on the Improve card). This",
        ),
    ],
)
def test_a_project_is_told_what_the_app_cannot_do(tmp_path, stage, where, words):
    (tmp_path / "eh_template.json").write_text('{"id": "eh_datacenter"}')
    got = marking.of(tmp_path, stage)
    assert got["where"] == where and words in got["note"]
    assert (got["reason"] == "not possible yet") is (where == "not_yet")
    assert f"“{R.STAGE_LABELS[stage]}”" in got["note"]
    assert "a limit of the app, not of your inputs" in got["note"]


def test_the_copies_are_named_only_where_a_page_makes_them(tmp_path):
    """The page offers “Three futures” for these templates (``dcLoadForm.ts``); elsewhere the user would not find it."""
    form = (BACKEND.parent / "frontend/src/pages/hubDesign/dcLoadForm.ts").read_text()
    offered = re.search(r"DC_TEMPLATES: readonly string\[\] = \[(.*?)\]", form)
    named = set()
    for template in TEMPLATES:
        (tmp_path / "eh_template.json").write_text(json.dumps({"id": template}))
        if marking.of(tmp_path, "planning")["where"] == "elsewhere":
            named.add(template)
    assert named == set(re.findall(r"'(\w+)'", offered[1]))
    (tmp_path / "eh_template.json").unlink()
    assert marking.of(tmp_path, "planning")["reason"] == "not possible yet"


@pytest.mark.parametrize(
    "template, drawn",
    [("eh_datacenter", True), ("eh_ipp_hybrid", False), ("eh_h2_hub_staged", False)],
)
def test_no_run_can_mark_the_reliability_step_without_its_diagram(
    tmp_path, template, drawn
):
    from project_templates import eh_templates as T

    assert marking.draws_diagram(T.BUILDERS[template]()) is drawn
    (tmp_path / "eh_template.json").write_text('{"id": "eh_datacenter"}')
    got = marking.of(tmp_path, "ram", drawn)
    assert got["where"] == ("here" if drawn else "not_yet")
    if drawn:
        assert got["by"] == ["reliability_study"] and got["reason"] is None
    else:
        assert "“Critical bus”" in got["reason"]
        assert "Three futures" not in got["note"]
        # marking the bus is the user's to do
        assert "a limit of the app, not of your inputs" not in got["note"]
    # the other stages of the copies do not need the diagram
    assert marking.of(tmp_path, "planning", drawn)["where"] == "elsewhere"


@pytest.mark.parametrize("held", [{"co2": 1.0}, {}, "damaged"])
def test_a_scenario_copy_marks_the_stages_that_have_a_runner(tmp_path, held):
    (tmp_path / "metadata.json").write_text(json.dumps({B.OVERRIDES_KEY: held}))
    assert marking.of(tmp_path, "ram") == {
        "where": "here", "by": ["scenario_copy"], "reason": None, "note": None, "line": None,
    }  # fmt: skip
    assert marking.of(tmp_path, "load")["where"] == "not_yet"


def test_the_users_own_optimisation_marks_its_stages_on_every_project(tmp_path):
    for template in [*TEMPLATES, "eh_site"]:
        (tmp_path / "eh_template.json").write_text(json.dumps({"id": template}))
        assert marking.of(tmp_path, "inputs") == {
            "where": "here", "by": ["optimisation"], "reason": None, "note": None, "line": None,
        }  # fmt: skip


def test_the_line_on_the_page_says_only_what_the_state_does_not(tmp_path):
    line = lambda stage, *drawn: marking.of(tmp_path, stage, *drawn)["line"]  # noqa: E731
    (tmp_path / "eh_template.json").write_text('{"id": "eh_datacenter"}')
    assert line("time_base") is None
    assert line("load") == (
        "The app can't track this step yet: the load profile is made from the data-centre load's set-up, and this "
        "project has none."
    )
    assert line("ram") is None
    assert line("planning").startswith(
        "The app tracks this step only in the copies that"
    )
    assert line("ram", False) == (
        "The app can't track this step yet: its diagram needs one bus marked “Critical bus”, with one source."
    )


def test_a_step_that_can_be_marked_here_is_open_and_not_untracked(tmp_path):
    rows = [{"stage": s, "status": "not_run"} for s in ("planning", "load")]
    states = lambda: [r["state"] for r in marking.shown(tmp_path, rows)]  # noqa: E731
    assert states() == ["Not tracked yet"] * 2
    (tmp_path / "metadata.json").write_text(json.dumps({B.OVERRIDES_KEY: {}}))
    assert states() == [None, "Not tracked yet"]


def test_only_the_inputs_say_what_a_done_step_covers():
    done = {"status": "done", "record": {"inputs": {"ledger": {"a": 1}}}}
    assert marking.covers({**done, "stage": "inputs"}).startswith("Covers the")
    assert marking.covers({**done, "stage": "ram"}) is None
    assert marking.covers({**done, "stage": "inputs", "status": "not_run"}) is None


OPT, STUDY = marking.OPTIMISATION, marking.RELIABILITY_STUDY


@pytest.mark.parametrize(
    "by, status, because, asked, expected",
    [
        ([OPT], "out_of_date", ["ledger:x"], None, ([OPT], marking.RUN_AGAIN)),
        ([OPT], "not_run", [], None, None),
        ([STUDY], "not_run", [], None, ([STUDY], None)),
        ([STUDY], "failed", [], None, ([STUDY], None)),
        ([STUDY], "failed", [], [OPT, STUDY], ([OPT, STUDY], None)),
        ([STUDY], "running", [], None, None),
        ([STUDY], "out_of_date", ["sizes", "basis:availability"], None, ([STUDY], marking.STUDY_AGAIN)),
        ([STUDY], "out_of_date", ["sizes", "network"], None, ([OPT, STUDY], marking.BOTH_AGAIN)),
        ([marking.SCENARIO_COPY], "out_of_date", ["network"], None, None),
    ],
)  # fmt: skip
def test_the_run_that_brings_a_step_forward(by, status, because, asked, expected):
    row = {"status": status, "stale_because": because}
    if asked:
        row["attempt"] = {"reason": "x", R.NEXT_RUNS: asked}
    want = expected and {"runs": expected[0], "text": expected[1]}
    assert marking.next_run(row, {"where": "here", "by": by}) == want
    assert marking.next_run(row, {"where": "elsewhere", "by": by}) is None
    assert marking.next_run(row, None) is None


@pytest.mark.parametrize(
    "verdict, state",
    [
        ("reached", None),
        ("missed", "Done, goal missed"),
        ("not_decided", "Done, goal not decided"),
    ],
)
def test_a_done_study_says_its_own_verdict(verdict, state):
    row = {"stage": "ram", "status": "done", "stale_because": []}
    row["record"] = {"verdict": {"state": verdict, "line": "A line", "note": "A note."}}
    got = marking.words(row, None)
    assert (got["state"], got["next_run"]) == (state, None)
    assert got["covers"] == f"A line.\n{marking.FOR_PLANNING} A note."
    # an out-of-date record's verdict is not the project's
    assert marking.covers({**row, "status": "out_of_date"}) is None


def test_a_study_that_ran_but_left_its_step_open_is_no_failure():
    here = {"where": "here", "by": [STUDY]}
    attempt = {"status": "failed", "reason": "What is missing."}
    row = {"stage": "ram", "status": "failed", "attempt": attempt, "record": None}
    assert (marking.state(row, here), marking.covers(row)) == (None, None)
    row["attempt"] = {**attempt, R.NEXT_RUNS: [STUDY]}
    assert marking.state(row, here) == "Not finished"
    assert marking.covers(row) == "What is missing."
    # a site that tracks no step here
    not_run = {"stage": "ram", "status": "not_run"}
    assert marking.state(not_run, {"where": "not_yet"}) == marking.UNTRACKED


def test_the_diagram_of_a_project_that_is_not_open_is_not_known(monkeypatch):
    opened = [None]
    monkeypatch.setattr(study_chain, "_resident", lambda *a: opened[0])
    assert marking.open_diagram("p", "k") is None
    opened[0] = type("Ctx", (), {"network": object()})()
    monkeypatch.setattr(marking, "draws_diagram", lambda n: True)
    monkeypatch.setattr(study_chain, "quiet_read", lambda ctx, read, *, wait: read())
    assert marking.open_diagram("p", "k") is True
