# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 72 PR 2d: the ``maintenance_note`` disclosure on the surfaces PR 2c
skipped (``/fmea_modes``, ``describe_front``,
``review_eh_study``). A disclosure, never an input (GK A (56) G1): the stored
study and front records keep the note they ran with; the live file only feeds
the live rows."""

from __future__ import annotations

import json

# ruff: noqa: F811 -- imported pytest fixtures
import pytest

from tests.test_assistant_capabilities import session  # noqa: F401
from tests.test_workflow_tools import baseline  # noqa: F401
from services.adequacy import copt_endpoint, ram_inputs
from services.adequacy.copt_endpoint import build_fmea_modes_payload
from services.adequacy.front_words import describe_front
from services.adequacy.ram_inputs import (
    MW_FILE,
    maintenance_note,
    recorded_maintenance_note,
)

ONE = "1 maintenance window stored, not modelled here"


def _windows(d, items):
    (d / MW_FILE).write_text(
        json.dumps({"schema": ram_inputs.SCHEMA, "version": 1, "windows": items})
    )


def _w(i=0):
    return {"component": f"c{i}", "start_h": 0, "end_h": 24}


@pytest.fixture
def live_rows(monkeypatch):
    """The live COPT walk is not under test: one fixed row."""
    row = {"mode_id": "a", "criticality_eur_per_year": 1.0, "severity_eur": 2.0}
    monkeypatch.setattr(
        copt_endpoint,
        "build_copt_payload",
        lambda n, cfg, **kw: {
            "per_mode": [dict(row)],
            "scope": {"mode": "whole_network", "statements": []},
        },
    )


def test_the_recorded_reader_matches_the_one_sentence_builder(tmp_path):
    seen = set()
    for items in ([_w(0)], [_w(0), _w(1)]):
        _windows(tmp_path, items)
        note = maintenance_note(tmp_path)
        assert recorded_maintenance_note(["x", note]) == note
        seen.add(note)
    (tmp_path / MW_FILE).write_text("not json")
    bad = maintenance_note(tmp_path)
    assert "cannot be read" in bad and recorded_maintenance_note([bad]) == bad
    assert len(seen) == 2
    assert (
        recorded_maintenance_note(["3 common-cause groups stored, not modelled here"])
        is None
    )
    assert recorded_maintenance_note(None) is None


def test_fmea_modes_live_note_follows_the_file_and_empty_adds_no_key(
    tmp_path, live_rows
):
    kw = {"sweep_record": None, "get_lock": lambda: None}
    base = build_fmea_modes_payload(None, None, **kw)
    assert "maintenance_note" not in base
    assert build_fmea_modes_payload(None, None, project_dir=tmp_path, **kw) == base
    _windows(tmp_path, [])
    assert build_fmea_modes_payload(None, None, project_dir=tmp_path, **kw) == base
    _windows(tmp_path, [_w()])
    out = build_fmea_modes_payload(None, None, project_dir=tmp_path, **kw)
    assert out.pop("maintenance_note") == ONE
    assert out == base  # rows and every other key as before


_TOP = {
    "rows": [
        {
            "mode_id": "m",
            "name": "m",
            "criticality_eur_per_year": 3.0,
            "severity_eur": 1.0,
            "failure_class": "B",
            "component_class": "link",
        }
    ]
}


def test_fmea_modes_study_rows_carry_the_study_note_never_the_live_file(
    tmp_path, live_rows
):
    kw = {
        "sweep_record": None,
        "get_lock": lambda: None,
        "study_fmea_top": _TOP,
        "study_finished_at": 1.0,
        "study_edited_since": False,
    }
    _windows(tmp_path, [_w(), _w(1)])  # edited after the study ran
    out = build_fmea_modes_payload(None, None, project_dir=tmp_path, **kw)
    assert out["source"] == "eh_study" and "maintenance_note" not in out
    out = build_fmea_modes_payload(
        None, None, project_dir=tmp_path, study_maintenance_note=ONE, **kw
    )
    assert out["maintenance_note"] == ONE


def test_describe_front_shows_the_note_the_record_ran_with(tmp_path):
    rec = {"status": "done", "result": {}}
    base = describe_front(rec, "front", 1)
    assert "maintenance_note" not in base
    noted = describe_front({**rec, "result": {"maintenance_note": ONE}}, "front", 1)
    assert noted.pop("maintenance_note") == ONE and noted == base
    _windows(tmp_path, [_w(), _w(1)])  # a save after the run changes nothing
    assert (
        describe_front({**rec, "result": {"maintenance_note": ONE}}, "front", 1)[
            "maintenance_note"
        ]
        == ONE
    )


def test_review_latest_copies_the_report_note_only(monkeypatch):
    from services.adequacy import eh_report, eh_review

    def run(notes):
        monkeypatch.setattr(
            eh_report,
            "eh_reference_design_http_payload",
            lambda store: ({"notes": notes}, 200),
        )
        monkeypatch.setattr(
            eh_review, "review_report", lambda body, record: {"findings": []}
        )
        return eh_review.review_latest({}, None)

    assert "maintenance_note" not in run(["other"])
    assert run(["other", ONE])["maintenance_note"] == ONE


def test_chat_fmea_modes_forwards_the_note_through_the_real_dispatch(monkeypatch):
    """GK B (101) item 5: ``get_adequacy_results('fmea_modes')`` forwards the
    route's body, so the note arrives, and the payload keeps its cap."""
    import json as _json

    import routers.results as R
    from services import chat_tools

    body = {"per_mode": [{"mode_id": "a"}], "source": "live", "maintenance_note": ONE}
    monkeypatch.setattr(R, "get_fmea_modes", lambda: dict(body))
    out = chat_tools.get_adequacy_results("fmea_modes")
    assert out["maintenance_note"] == ONE
    assert len(_json.dumps(out)) < 20_000


def test_the_fmea_modes_route_passes_the_project_folder(
    tmp_path, live_rows, monkeypatch
):
    """The route reads the active project's windows for its live rows."""
    import routers.results as R
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(PyPSAService, "get_network", staticmethod(lambda: None))
    monkeypatch.setattr(R, "_state", {})
    monkeypatch.setattr(R, "_ram_project_dir", lambda: tmp_path)
    assert "maintenance_note" not in R.get_fmea_modes()
    _windows(tmp_path, [_w()])
    assert R.get_fmea_modes()["maintenance_note"] == ONE


def test_an_unaligned_window_is_still_counted_in_the_note(tmp_path):
    """A stored window off the day boundaries (a hand-edited file) counts as one."""
    _windows(tmp_path, [{"component": "c0", "start_h": 120, "end_h": 150}])
    assert maintenance_note(tmp_path) == ONE


def _stored_study(notes):
    """A stored EH report whose notes are ``notes`` and the study record that
    wrote it, in one solver state (as ``tests/test_fmea_modes_single_source``)."""
    from models.energy_hub import (
        ReferenceDesignReport,
        SectionState,
        empty_section_map,
    )
    from services.adequacy.eh_report import store_eh_report

    sections = empty_section_map(default="skipped")
    sections["fmea_top"] = SectionState(status="ok", payload=_TOP)
    state: dict = {
        "eh_study": {
            "status": "done",
            "finished_at": 1000.0,
            "report": {"sections": {"fmea_top": {"payload": _TOP}}},
        }
    }
    store_eh_report(
        state,
        ReferenceDesignReport(
            archetype="strong_grid",
            pack_hash="p",
            assumptions_hash="a",
            sections=sections,
            notes=notes,
        ),
    )
    return state


def test_study_rows_keep_the_study_note_after_the_file_gains_a_window(
    tmp_path, live_rows
):
    from services.adequacy.copt_endpoint import study_fmea_args

    state = _stored_study(["other", ONE])
    _windows(tmp_path, [_w(), _w(1)])  # edited after the study
    out = build_fmea_modes_payload(
        None,
        None,
        sweep_record=None,
        get_lock=lambda: None,
        project_dir=tmp_path,
        **study_fmea_args(state),
    )
    assert out["source"] == "eh_study" and out["maintenance_note"] == ONE
    live = build_fmea_modes_payload(
        None, None, sweep_record=None, get_lock=lambda: None, project_dir=tmp_path
    )
    assert live["maintenance_note"] == maintenance_note(tmp_path) != ONE
    assert live["maintenance_note"].startswith("2 maintenance windows")


def test_chat_fmea_modes_note_through_the_real_dispatch_and_route(
    tmp_path, live_rows, session, monkeypatch
):
    """No monkeypatched route: ``dispatch_tool_call`` runs the tool, which runs
    ``routers.results.get_fmea_modes``; only the live COPT walk is stubbed."""
    import uuid

    import routers.results as R
    from harness import loop
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(PyPSAService, "get_network", staticmethod(lambda: None))
    monkeypatch.setattr(R, "_state", {})
    monkeypatch.setattr(R, "_ram_project_dir", lambda: tmp_path)
    _windows(tmp_path, [_w()])
    tu = {
        "id": uuid.uuid4().hex,
        "name": "get_adequacy_results",
        "input": {"kind": "fmea_modes"},
    }
    collector: list = []
    list(loop.dispatch_tool_call(session, tu, collector))
    assert len(collector) == 1
    content = collector[0]["content"]
    text = content if isinstance(content, str) else json.dumps(content)
    assert len(text) < loop._RESULT_CONTENT_CAP
    body = text.split("<untrusted_data>")[-1].split("</untrusted_data>")[0]
    assert json.loads(body)["maintenance_note"] == ONE


def test_review_eh_study_keeps_the_note_the_study_ran_with(tmp_path, monkeypatch):
    """Save-after-run: the review reads the stored report's note, so a later
    edit of the windows file changes nothing. Through the chat dispatcher."""
    import routers.results as R
    from services.chat_dispatchers.adequacy_studies import review_eh_study

    state = _stored_study(["other", ONE])
    monkeypatch.setattr(R, "_state", state)
    monkeypatch.setattr(R, "get_eh_study", lambda: state["eh_study"])
    monkeypatch.setattr(R, "_ram_project_dir", lambda: tmp_path)
    _windows(tmp_path, [_w(), _w(1)])  # saved after the run
    out = review_eh_study()
    assert out["status"] == "ok" and out["maintenance_note"] == ONE
    assert maintenance_note(tmp_path) != ONE
