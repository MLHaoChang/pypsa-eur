# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Which study stages the app can mark as done, tied to the code that writes their records."""

from __future__ import annotations

import ast
import json
import pathlib

import pytest

from services import study_chain
from services.study_chain import bundle as B
from services.study_chain import bundle_chain, feedback_store, marking
from services.study_chain import record as R

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def test_the_stages_that_have_a_writer_and_the_ones_that_have_none():
    assert {s: marking.writers(s) for s in R.STAGES} == {
        "inputs": ["scenario_copy"],
        "load": [],
        "time_base": [],
        "ram": ["scenario_copy"],
        "planning": ["feedback_run", "scenario_copy"],
        "dispatch": [],
        "dynamics": [],
        "report": [],
    }


def test_the_fact_follows_the_runners(monkeypatch):
    monkeypatch.setitem(bundle_chain.STAGE_RUNNERS, "load", lambda r: None)
    assert marking.writers("load") == ["scenario_copy"]
    monkeypatch.delitem(bundle_chain.STAGE_RUNNERS, "ram")
    assert marking.writers("ram") == []


def test_the_feedback_run_records_the_stage_it_names(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(study_chain, "record_stage", lambda d, stage, **kw: seen.append(stage))  # fmt: skip
    monkeypatch.setattr(feedback_store, "constraints_out", lambda *a: [])
    feedback_store._write_planning(tmp_path, "r1", 1, {}, "net", None, None)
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
        }
    )


@pytest.mark.parametrize(
    "stage, where, words",
    [
        ("load", "not_yet", "the app can't mark it as done yet."),
        ("inputs", "elsewhere", "only in a scenario copy."),
        ("planning", "elsewhere", "only by the feedback run or in a scenario copy."),
    ],
)
def test_a_project_is_told_what_the_app_cannot_do(tmp_path, stage, where, words):
    got = marking.of(tmp_path, stage)
    assert got["where"] == where and words in got["note"]
    assert f"{got['reason']}." in got["note"]
    assert f"“{R.STAGE_LABELS[stage]}”" in got["note"]
    assert "a limit of the app, not of your inputs" in got["note"]


@pytest.mark.parametrize("held", [{"co2": 1.0}, {}, "damaged"])
def test_a_scenario_copy_marks_the_stages_that_have_a_runner(tmp_path, held):
    (tmp_path / "metadata.json").write_text(json.dumps({B.OVERRIDES_KEY: held}))
    assert marking.of(tmp_path, "ram") == {
        "where": "here", "by": ["scenario_copy"], "reason": None, "note": None,
    }  # fmt: skip
    assert marking.of(tmp_path, "load")["where"] == "not_yet"
