# ruff: noqa: F811
"""A3.6 (AA 43g): the grid-compliance write tools are read back from the
project's tracker file. A successful return whose tracker row is not the
requested one is not completed; the request is bound to its own project."""

import json
import logging

import pytest
from fastapi import HTTPException

from harness import effect_map, grid_compliance_readback as gc, outcomes
from services.chat_dispatchers.grid_compliance import DISPATCHERS
from services import campus_electrical_service as ce
from services.grid_compliance import model_sets, store, tracker
from tests.test_grid_compliance import CAMPUS
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

P = "grid_compliance_"
TOOLS = {
    P + n
    for n in (
        "set_status",
        "set_data",
        "freeze",
        "log_comment",
        "answer_comment",
        "build_pack",
    )
}
CODE = "01"
ITEM = {"item_id": "single-line", "label": "Single-line diagram"}
LOG = {"code": CODE, "date": "2026-11-01", "comment": "Cite the clause."}


def _got(v):
    return (v["outcome"], v["reason"])


def _project():
    from harness import upload_export_readback

    return upload_export_readback._where()[0]


@pytest.fixture
def gcw(baseline):
    """The active project, with the TRGC chain in force (an SAGC grid code)."""
    project = _project()
    (ce.campus_dir(project) / "grid_code.json").write_text(
        json.dumps({"profile": "sagc_assumed"})
    )
    return project


def _call(tool, args):
    return DISPATCHERS[tool](**args)


def _go(tool, args, mutate=None):
    note = outcomes.note_write(tool, args)
    if mutate:
        mutate()
    else:
        _call(tool, args)
    return outcomes.project_write(note)


def _log(**more):
    return _call(P + "log_comment", {**LOG, **more})["comment_id"]


def _campus(project):
    (ce.campus_dir(project) / ce.CAMPUS_FILE).write_text(CAMPUS.format(name="x"))


def _boom(*a, **k):
    raise RuntimeError("boom")


def _one_warning(caplog, text):
    recs = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(recs) == 1, [r.getMessage() for r in recs]
    assert text in recs[0].getMessage()
    assert recs[0].exc_info is not None


def test_the_grid_compliance_tools_are_exactly_these_and_verified():
    assert outcomes.GRID_COMPLIANCE_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS


# -- set_status ---------------------------------------------------------------


def test_a_status_move_is_completed(gcw):
    assert _got(_go(P + "set_status", {"code": CODE, "status": "data"})) == (
        "completed",
        None,
    )


def test_a_status_move_that_stored_nothing_is_failed(gcw):
    out = _go(P + "set_status", {"code": CODE, "status": "data"}, mutate=lambda: None)
    assert _got(out) == ("failed", "not_set")


def test_a_set_to_the_status_it_already_has_is_completed(gcw):
    args = {"code": CODE, "status": "data"}
    _call(P + "set_status", args)
    assert _got(_go(P + "set_status", args)) == ("completed", None)


@pytest.mark.parametrize(
    "args",
    [
        {"code": "99", "status": "data"},
        {"code": CODE, "status": "bogus"},
        {"code": CODE},
    ],
)
def test_a_status_request_the_tool_refuses_is_not_as_requested(gcw, args):
    note = outcomes.note_write(P + "set_status", args)
    assert note["refused"] is True
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def _synthetic(tool, want, before, after, **more):
    note = {"tool": tool, "code": CODE, "want": want, "before": before, **more}
    return gc.classify(note, {"after": after})


def test_a_move_to_submitted_needs_its_submission_record():
    row = {"status": "submitted", "submissions": []}
    assert _got(_synthetic(P + "set_status", "submitted", None, row)) == (
        "failed",
        "not_set",
    )
    row = {"status": "submitted", "submissions": [{"model_set_id": "m"}]}
    assert _got(_synthetic(P + "set_status", "submitted", None, row)) == (
        "completed",
        None,
    )


def test_a_move_below_submitted_needs_no_submission_record():
    row = {"status": "judged", "submissions": []}
    assert _got(_synthetic(P + "set_status", "judged", None, row)) == (
        "completed",
        None,
    )


def test_a_status_read_of_a_row_that_is_not_there_is_failed():
    assert _got(_synthetic(P + "set_status", "data", None, None)) == (
        "failed",
        "not_set",
    )


# -- set_data -----------------------------------------------------------------


def test_a_data_list_is_completed(gcw):
    out = _go(P + "set_data", {"code": CODE, "items": [ITEM, {**ITEM, "item_id": "b"}]})
    assert _got(out) == ("completed", None)


def test_an_empty_data_list_is_completed_when_stored(gcw):
    assert _got(_go(P + "set_data", {"code": CODE, "items": []})) == (
        "completed",
        None,
    )


def test_a_data_list_that_stored_nothing_is_failed(gcw):
    out = _go(P + "set_data", {"code": CODE, "items": [ITEM]}, mutate=lambda: None)
    assert _got(out) == ("failed", "not_set")


def test_a_data_list_that_stored_another_list_is_failed(gcw):
    other = {"code": CODE, "items": [{**ITEM, "label": "Other"}]}
    out = _go(
        P + "set_data",
        {"code": CODE, "items": [ITEM]},
        mutate=lambda: _call(P + "set_data", other),
    )
    assert _got(out) == ("failed", "not_set")


@pytest.mark.parametrize(
    "items",
    [
        [ITEM, ITEM],
        [{"item_id": "Bad Id", "label": "x"}],
        [{"label": "no id"}],
        ["not an item"],
        "not a list",
        [{"item_id": f"i{n}", "label": "x"} for n in range(201)],
    ],
    ids=["duplicate", "bad_id", "no_id", "not_dict", "not_list", "too_many"],
)
def test_a_data_request_the_tool_refuses_is_not_as_requested(gcw, items):
    note = outcomes.note_write(P + "set_data", {"code": CODE, "items": items})
    assert note["refused"] is True


# -- freeze -------------------------------------------------------------------


def test_a_freeze_is_completed(gcw):
    _campus(gcw)
    assert _got(_go(P + "freeze", {"code": CODE})) == ("completed", None)


def test_a_freeze_that_stored_nothing_is_failed(gcw):
    _campus(gcw)
    out = _go(P + "freeze", {"code": CODE}, mutate=lambda: None)
    assert _got(out) == ("failed", "not_frozen")


def test_a_freeze_equal_to_the_one_before_is_uncertain(gcw):
    _campus(gcw)
    _call(P + "freeze", {"code": CODE})
    out = _go(P + "freeze", {"code": CODE}, mutate=lambda: None)
    assert _got(out) == ("uncertain", "freeze_unchanged")


def test_a_freeze_by_another_method_is_failed():
    after = {"freeze": {"source": "interim", "model_set_id": "m"}}
    read_ = {"after": after, "model_set": True}
    note = {"tool": P + "freeze", "code": CODE, "want": None, "before": None}
    assert _got(gc.classify(note, read_)) == ("failed", "not_frozen")


def _freeze_file(gcw):
    _campus(gcw)
    row = _call(P + "freeze", {"code": CODE})
    return tracker.model_sets_dir(gcw) / f"{row['freeze']['model_set_id']}.json"


def test_a_freeze_whose_model_set_is_not_stored_is_failed(gcw):
    path = _freeze_file(gcw)
    _call(P + "set_status", {"code": CODE, "status": "data"})
    note = outcomes.note_write(P + "freeze", {"code": CODE})
    path.unlink()
    note["before"] = dict(note["before"], freeze=None)  # the freeze looks new
    assert _got(gc.project(note)) == ("failed", "model_set_missing")


def test_a_model_set_that_cannot_be_read_is_uncertain(gcw, caplog):
    path = _freeze_file(gcw)
    path.unlink()
    path.mkdir()  # a directory where the file is expected
    note = outcomes.note_write(P + "freeze", {"code": CODE})
    with caplog.at_level(logging.WARNING):
        out = gc.project(note)
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "read-back failed")


def test_a_model_set_of_deeply_nested_json_is_uncertain(gcw, caplog):
    path = _freeze_file(gcw)
    path.write_text("[" * 200000 + "]" * 200000)
    note = outcomes.note_write(P + "freeze", {"code": CODE})
    with caplog.at_level(logging.WARNING):
        out = gc.project(note)
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "read-back failed")


def test_a_model_set_that_cannot_be_opened_is_uncertain(gcw, monkeypatch, caplog):
    _freeze_file(gcw)
    note = outcomes.note_write(P + "freeze", {"code": CODE})

    def denied(path):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(model_sets, "read", denied)
    with caplog.at_level(logging.WARNING):
        out = gc.project(note)
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "read-back failed")


# -- log_comment --------------------------------------------------------------


def test_a_logged_comment_is_completed(gcw):
    assert _got(_go(P + "log_comment", LOG)) == ("completed", None)


def test_a_logged_comment_with_every_field_is_completed(gcw):
    args = {
        **LOG,
        "clause": "4.2",
        "response": "Answered.",
        "revision": "Rev B",
        "status": "responded",
    }
    assert _got(_go(P + "log_comment", args)) == ("completed", None)


def test_a_log_that_stored_nothing_is_failed(gcw):
    assert _got(_go(P + "log_comment", LOG, mutate=lambda: None)) == (
        "failed",
        "not_logged",
    )


def test_a_log_that_stored_another_comment_is_failed(gcw):
    out = _go(
        P + "log_comment",
        LOG,
        mutate=lambda: _log(comment="Something else."),
    )
    assert _got(out) == ("failed", "not_as_requested")


def test_a_comment_that_matches_only_in_part_is_failed(gcw):
    out = _go(
        P + "log_comment",
        {**LOG, "clause": "4.2"},
        mutate=lambda: _log(clause="9.9"),
    )
    assert _got(out) == ("failed", "not_as_requested")


def test_an_old_comment_equal_to_the_request_is_not_the_new_one(gcw):
    _log()
    assert _got(_go(P + "log_comment", LOG, mutate=lambda: None)) == (
        "failed",
        "not_logged",
    )


def test_two_new_comments_equal_to_the_request_are_uncertain(gcw):
    def twice():
        _log()
        _log()

    assert _got(_go(P + "log_comment", LOG, mutate=twice)) == (
        "uncertain",
        "ambiguous",
    )


@pytest.mark.parametrize(
    "more", [{"status": "bogus"}, {"extra": 1}, {"date": None}], ids=str
)
def test_a_log_request_the_tool_refuses_is_not_as_requested(gcw, more):
    note = outcomes.note_write(P + "log_comment", {**LOG, **more})
    assert note["refused"] is True


# -- answer_comment -----------------------------------------------------------


def _answer(cid, **fields):
    return {"code": CODE, "comment_id": cid, **fields}


def test_an_answered_comment_is_completed(gcw):
    args = _answer(_log(), response="Done.", status="responded")
    assert _got(_go(P + "answer_comment", args)) == ("completed", None)


def test_an_answer_that_stored_nothing_is_failed(gcw):
    args = _answer(_log(), response="Done.")
    out = _go(P + "answer_comment", args, mutate=lambda: None)
    assert _got(out) == ("failed", "not_as_requested")


def test_an_answer_that_stored_part_of_it_is_failed(gcw):
    cid = _log()
    out = _go(
        P + "answer_comment",
        _answer(cid, response="Done.", revision="Rev B"),
        mutate=lambda: _call(P + "answer_comment", _answer(cid, response="Done.")),
    )
    assert _got(out) == ("failed", "not_as_requested")


def test_an_answer_that_changes_nothing_new_is_completed(gcw):
    cid = _log(response="Done.")
    out = _go(P + "answer_comment", _answer(cid, response="Done."))
    assert _got(out) == ("completed", None)


def test_an_answer_that_sent_no_field_is_nothing_to_change(gcw):
    out = _go(P + "answer_comment", _answer(_log()))
    assert _got(out) == ("failed", "nothing_to_change")


def test_an_answer_that_also_changed_another_field_is_uncertain(gcw):
    cid = _log()

    def both():
        _call(P + "answer_comment", _answer(cid, response="Done.", revision="Rev B"))

    out = _go(P + "answer_comment", _answer(cid, response="Done."), mutate=both)
    assert _got(out) == ("uncertain", "extra_edits")
    assert out["paths_extra"] == ["revision"]


def test_an_answer_to_a_comment_that_is_not_there_is_not_as_requested(gcw):
    note = outcomes.note_write(P + "answer_comment", _answer("C-009", response="x"))
    assert note["refused"] is True


def test_an_answer_whose_comment_vanished_is_failed(gcw):
    cid = _log()
    note = outcomes.note_write(P + "answer_comment", _answer(cid, response="x"))
    store_path = store.tracker_path(gcw)
    data = json.loads(store_path.read_text())
    data["deliverables"][CODE]["comments"] = []
    store_path.write_text(json.dumps(data))
    assert _got(gc.project(note)) == ("failed", "not_as_requested")


def test_an_answer_with_a_pack_version_is_completed(gcw):
    cid = _log()
    _call(P + "build_pack", {"code": CODE})
    args = _answer(cid, response="Done.", pack_version=1)
    assert _got(_go(P + "answer_comment", args)) == ("completed", None)


def test_an_answer_naming_a_pack_it_did_not_store_is_failed(gcw):
    cid = _log()
    _call(P + "build_pack", {"code": CODE})
    out = _go(
        P + "answer_comment",
        _answer(cid, response="Done.", pack_version=1),
        mutate=lambda: _call(P + "answer_comment", _answer(cid, response="Done.")),
    )
    assert _got(out) == ("failed", "not_as_requested")


def test_an_answer_naming_a_missing_pack_is_failed():
    comment = {"comment_id": "C-001", "response": "x", "pack": None}
    note = {
        "tool": P + "answer_comment",
        "code": CODE,
        "comment_id": "C-001",
        "want": {"response": "x", "pack_version": 3},
        "before": {"comments": [comment]},
    }
    after = {"comments": [comment], "packs": [{"version": 1, "digest": "d"}]}
    assert _got(gc.classify(note, {"after": after})) == ("failed", "not_as_requested")


@pytest.mark.parametrize(
    "fields",
    [{"status": "bogus"}, {"pack_version": 0}, {"nope": 1}],
    ids=str,
)
def test_an_answer_request_the_tool_refuses_is_not_as_requested(gcw, fields):
    note = outcomes.note_write(P + "answer_comment", _answer(_log(), **fields))
    assert note["refused"] is True


# -- build_pack ---------------------------------------------------------------


def test_a_built_pack_is_completed(gcw):
    assert _got(_go(P + "build_pack", {"code": CODE})) == ("completed", None)


def test_a_pack_build_that_recorded_nothing_is_failed(gcw):
    out = _go(P + "build_pack", {"code": CODE}, mutate=lambda: None)
    assert _got(out) == ("failed", "not_recorded")


def test_a_second_pack_is_the_next_version(gcw):
    _call(P + "build_pack", {"code": CODE})
    assert _got(_go(P + "build_pack", {"code": CODE})) == ("completed", None)


def test_two_new_pack_records_are_uncertain(gcw):
    def twice():
        _call(P + "build_pack", {"code": CODE})
        _call(P + "build_pack", {"code": CODE})

    out = _go(P + "build_pack", {"code": CODE}, mutate=twice)
    assert _got(out) == ("uncertain", "extra_packs")


def test_a_pack_record_with_the_wrong_version_is_failed():
    note = {"tool": P + "build_pack", "code": CODE, "want": None, "before": None}
    after = {"packs": [{"version": 4, "digest": "d"}]}
    assert _got(gc.classify(note, {"after": after})) == ("failed", "not_as_requested")


# -- the call raised ----------------------------------------------------------


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_a_raised_call_that_changed_nothing_is_failed(gcw, tool):
    note = outcomes.note_write(tool, {"code": CODE, "status": "data"})
    assert _got(gc.project_raised(note)) == ("failed", None)


def test_a_raised_call_that_changed_the_row_is_uncertain(gcw):
    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    _call(P + "set_status", {"code": CODE, "status": "data"})
    assert _got(gc.project_raised(note)) == ("uncertain", "changed_before_error")


def test_a_raised_call_of_a_refused_request_is_failed(gcw):
    note = outcomes.note_write(P + "set_status", {"code": "99", "status": "data"})
    assert _got(gc.project_raised(note)) == ("failed", None)


def test_a_raised_call_with_no_note_or_no_read_is_uncertain(gcw):
    assert _got(gc.project_raised(None)) == ("uncertain", "no_submission")
    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    store.tracker_path(gcw).parent.mkdir(parents=True, exist_ok=True)
    store.tracker_path(gcw).write_text("{")
    assert _got(gc.project_raised(note)) == ("uncertain", "readback_failed")


# -- the store ----------------------------------------------------------------


def test_the_read_goes_to_the_noted_project_not_the_active_one(gcw, monkeypatch):
    from harness import upload_export_readback

    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    _call(P + "set_status", {"code": CODE, "status": "data"})
    monkeypatch.setattr(upload_export_readback, "_where", _boom)
    assert _got(outcomes.project_write(note)) == ("completed", None)


def test_no_active_project_is_a_refused_request(baseline, monkeypatch):
    from harness import upload_export_readback

    def none():
        raise HTTPException(409, "no_active_project")

    monkeypatch.setattr(upload_export_readback, "_where", none)
    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    assert note == {"tool": P + "set_status", "refused": True}


def test_an_absent_tracker_file_is_an_empty_tracker(gcw):
    assert not store.tracker_path(gcw).exists()
    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    assert note["before"] is None


@pytest.mark.parametrize("kind", ["directory", "garbage"])
def test_an_unreadable_tracker_before_the_call_is_no_submission(gcw, kind):
    path = store.tracker_path(gcw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir() if kind == "directory" else path.write_text("{")
    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    assert note == {"tool": P + "set_status", "error": True}
    assert _got(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_tracker_that_became_unreadable_after_the_call_is_uncertain(gcw):
    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    path = store.tracker_path(gcw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{")
    assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")


def test_a_tracker_of_deeply_nested_json_is_uncertain(gcw):
    deep = "[" * 200000 + "]" * 200000
    path = store.tracker_path(gcw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(deep)
    args = {"code": CODE, "status": "data"}
    assert outcomes.note_write(P + "set_status", args)["error"] is True
    path.unlink()
    note = outcomes.note_write(P + "set_status", args)
    path.write_text(deep)
    assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")


def test_a_note_that_cannot_be_taken_logs_once(gcw, monkeypatch, caplog):
    monkeypatch.setattr(gc, "_row", _boom)
    with caplog.at_level(logging.WARNING):
        note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    assert note == {"tool": P + "set_status", "error": True}
    _one_warning(caplog, "no note for " + P + "set_status")


def test_a_read_that_fails_logs_once(gcw, monkeypatch, caplog):
    note = outcomes.note_write(P + "set_status", {"code": CODE, "status": "data"})
    monkeypatch.setattr(gc, "_row", _boom)
    with caplog.at_level(logging.WARNING):
        out = outcomes.project_write(note)
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "read-back failed")


def test_a_classify_that_fails_logs_once(caplog):
    note = {"tool": P + "set_status", "code": CODE, "want": "bogus", "before": None}
    with caplog.at_level(logging.WARNING):
        out = gc.classify(note, {"after": {"status": "bogus"}})
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "classify failed")


def test_a_read_that_is_not_a_dict_is_uncertain():
    note = {"tool": P + "build_pack", "code": CODE}
    assert _got(gc.classify(note, None)) == ("uncertain", "readback_failed")
    assert _got(gc.classify(None, {"after": None})) == ("uncertain", "no_submission")
    assert _got(gc.classify({"tool": "x", "error": True}, {"after": None})) == (
        "uncertain",
        "no_submission",
    )


def test_a_refused_note_reads_nothing(gcw):
    assert gc.read({"tool": P + "build_pack", "refused": True}) == {"after": None}
    assert gc.read(None) == {"error": "no_note"}


# -- guards the mutant run found untested -------------------------------------


def _log_note():
    return outcomes.note_write(P + "log_comment", LOG)


def test_a_note_that_carries_an_error_is_read_as_no_note(gcw):
    note = {**_log_note(), "error": "boom"}
    assert gc.read(note) == {"error": "no_note"}


def test_a_raised_call_whose_note_carries_an_error_is_uncertain(gcw):
    note = {**_log_note(), "error": "boom"}
    assert gc.project_raised(note) == {
        "outcome": "uncertain",
        "reason": "no_submission",
    }


def test_a_read_that_is_not_a_mapping_is_uncertain(gcw):
    got = gc.classify(_log_note(), None)
    assert _got(got) == ("uncertain", "readback_failed")


def test_a_freeze_note_over_a_row_with_no_freeze_reads_no_model_set(gcw):
    _log()  # the tracker row exists, with no freeze
    note = outcomes.note_write(P + "freeze", {"code": CODE})
    read = gc.read(note)
    assert "error" not in read and "model_set" not in read


def test_a_note_of_another_tool_never_reads_the_model_set(gcw):
    _campus(gcw)
    _call(P + "freeze", {"code": CODE})
    assert "model_set" not in gc.read(_log_note())


def test_an_answer_that_sends_only_a_pack_version_is_not_a_no_op(gcw):
    cid = _log()
    _call(P + "build_pack", {"code": CODE})
    out = _go(P + "answer_comment", _answer(cid, pack_version=1))
    assert _got(out) == ("completed", None)


def test_an_answer_read_of_a_row_that_is_not_there_is_not_as_requested():
    comment = {"comment_id": "C-001", "response": "old"}
    out = _synthetic(
        P + "answer_comment",
        {"response": "x"},
        {"comments": [comment]},
        None,
        comment_id="C-001",
    )
    assert _got(out) == ("failed", "not_as_requested")


def test_a_changed_updated_at_alone_is_no_extra_edit():
    before = {"comment_id": "C-001", "response": "old", "updated_at": "a"}
    after = {"comment_id": "C-001", "response": "x", "updated_at": "b"}
    out = _synthetic(
        P + "answer_comment",
        {"response": "x"},
        {"comments": [before]},
        {"comments": [after]},
        comment_id="C-001",
    )
    assert _got(out) == ("completed", None)


def test_a_data_list_of_exactly_two_hundred_items_is_completed(gcw):
    items = [{"item_id": f"i{n}", "label": "x"} for n in range(200)]
    out = _go(P + "set_data", {"code": CODE, "items": items})
    assert _got(out) == ("completed", None)


# -- review fixes (GK B (98)) ------------------------------------------------


def test_a_logged_comment_edited_by_another_call_is_uncertain(gcw, monkeypatch):
    from services.grid_compliance import revision_log

    ticks = iter(f"2026-11-01T10:00:0{n}+00:00" for n in range(10))
    monkeypatch.setattr(revision_log, "_now", lambda: next(ticks))

    def log_then_edit():
        cid = _log()
        _call(
            P + "answer_comment",
            _answer(cid, response="Edited.", status="responded"),
        )

    out = _go(P + "log_comment", LOG, mutate=log_then_edit)
    assert _got(out) == ("uncertain", "not_as_requested")


def _submitted_row(n):
    return {"status": "submitted", "submissions": [{"model_set_id": "m"}] * n}


def test_a_move_back_to_submitted_with_no_new_submission_is_failed():
    before = {"status": "judged", "submissions": [{"model_set_id": "m"}]}
    got = _synthetic(P + "set_status", "submitted", before, _submitted_row(1))
    assert _got(got) == ("failed", "not_set")


def test_a_move_back_to_submitted_with_a_new_submission_is_completed():
    before = {"status": "judged", "submissions": [{"model_set_id": "m"}]}
    got = _synthetic(P + "set_status", "submitted", before, _submitted_row(2))
    assert _got(got) == ("completed", None)


def test_a_set_to_submitted_that_was_already_on_record_is_completed():
    before = _submitted_row(1)
    got = _synthetic(P + "set_status", "submitted", before, _submitted_row(1))
    assert _got(got) == ("completed", None)
