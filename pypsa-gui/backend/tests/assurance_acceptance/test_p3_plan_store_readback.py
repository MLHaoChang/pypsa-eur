# ruff: noqa: F811
"""A3.6 (AA 43, slice f): the task, experiment and campaign tools are read back
from the plan stores (task checkpoints, experiment plans and ledgers, the
campaign record). A successful return whose stored state is not the requested
one is not completed; the request is bound to its own id, project and owner, so
a look-alike never stands in for it."""

import hashlib
import json
import logging
import threading
import uuid

import pandas as pd
import pypsa
import pytest

from harness import campus_file_readback, effect_map, outcomes
from harness import plan_store_readback as ps
from services import assistant_tasks, chat_service, chat_tools, project_registry
from services import experiments as ex
from services.adequacy import campaign
from services.pypsa_service import PyPSAService
from tests.test_workflow_tools import helpers_state  # noqa: F401

TOOLS = {
    "start_task",
    "cancel_task",
    "resolve_task_step",
    "start_experiment",
    "prepare_experiment",
    "advance_experiment",
    "cancel_experiment",
    "start_campaign",
    "end_campaign",
}
DEFERRED = {"resume_task", "refresh_experiment", "reconcile_experiment"}
STEP = {"id": "a", "tool": "export_chat_summary", "args": {"format": "md"}}
STEP2 = {"id": "b", "tool": "export_chat_summary", "args": {"format": "txt"}}
OTHER_ID = "00000000-0000-4000-8000-000000000001"
CASE = {
    "id": "c1",
    "label": "Cap",
    "changes": [
        {
            "path": "Generator.G1.p_nom",
            "value": 7.5,
            "value_type": "number",
            "unit": "MW",
        }
    ],
}
CASE2 = {
    "id": "c2",
    "changes": [
        {
            "path": "Generator.G1.p_nom_extendable",
            "value": True,
            "value_type": "boolean",
        }
    ],
}


@pytest.fixture
def alpha(client, session_ctx, install_network):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
    n.add("Bus", "B1", v_nom=110)
    n.add("Generator", "G1", bus="B1", p_nom=20, marginal_cost=10)
    n.add("Load", "L1", bus="B1", p_set=5)
    install_network(n)
    response = client.post("/api/projects/Alpha")
    assert response.status_code == 200, response.text
    binding = PyPSAService.bind_request_context(session_ctx(client))
    cell = PyPSAService.bind_turn_cell()
    session = chat_service.ChatSession()
    chat_tools.set_chat_session(session)
    campaign.reset()
    try:
        yield session
    finally:
        campaign.reset()
        chat_tools.set_chat_session(None)
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


def _who():
    with chat_tools._acting() as (db, user):
        p = project_registry.resolve_project(db, user, "Alpha")
        return project_registry.project_dir(p), str(p.id), str(user.id)


def _root():
    return _who()[0]


def _got(v):
    return (v["outcome"], v["reason"])


def _note(tool, args):
    note = outcomes.note_write(tool, args)
    assert note is not None and not note.get("error"), note
    return note


def _verdict(note, mutate=None):
    if mutate:
        mutate()
    return outcomes.project_write(note)


def _go(tool, args):
    """The loop's own sequence: note, call, project."""
    note = _note(tool, args)
    getattr(chat_tools, tool)(**args)
    return outcomes.project_write(note)


def _json(path, data=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if data is None:
        return json.loads(path.read_text())
    path.write_text(json.dumps(data))


def _edit(path, **fields):
    data = _json(path)
    data.update(fields)
    _json(path, data)


def _sha(value):
    blob = json.dumps(value, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(blob).hexdigest()


def _poison(path, kind):
    """Put a file of the given broken kind where `path` is expected."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_dir():
        path.rmdir()
    path.unlink(missing_ok=True)
    if kind == "directory":
        path.mkdir()
    elif kind == "garbage":
        path.write_text("{")
    elif kind == "nan":
        path.write_text('{"x": NaN}')
    elif kind == "deep":
        path.write_text("[" * 200000)
    elif kind == "list":
        path.write_text("[1]")
    elif kind == "link":
        target = path.parent / "elsewhere.json"
        target.write_text("{}")
        path.symlink_to(target)


BAD_FILES = ["directory", "garbage", "nan", "deep", "list", "link"]


# ── wiring ───────────────────────────────────────────────────────────────────


def test_the_tools_are_exactly_these_and_verified():
    assert outcomes.PLAN_STORE_TOOLS == TOOLS == ps.TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
    for tool in DEFERRED:
        assert effect_map.EFFECTS[tool] == "unverified", tool
        assert tool not in outcomes.WRITE_TOOLS


def test_the_module_docstring_names_every_tool_left_for_later():
    for tool in DEFERRED:
        assert f"``{tool}``" in ps.__doc__, tool


def test_the_campaign_tools_declare_their_postcondition_in_their_fragment():
    from harness.catalogue_tools import adequacy_studies

    assert adequacy_studies.EFFECTS["start_campaign"] == "read_back"
    assert adequacy_studies.EFFECTS["end_campaign"] == "read_back"


def test_no_note_and_no_read_read_uncertain():
    assert _got(ps.classify(None, {"state": {}})) == ("uncertain", "no_submission")
    assert _got(ps.classify({"tool": "start_task", "error": True}, {})) == (
        "uncertain",
        "no_submission",
    )
    assert ps.read(None) == {"error": "no_note"}
    note = {"tool": "start_task", "where": {}, "want": {}, "state": {}}
    for bad in (None, {"error": "readback_failed"}, "x"):
        assert _got(ps.classify(note, bad)) == ("uncertain", "readback_failed")
    assert ps.project(None)["reason"] == "no_submission"
    assert ps.project_raised(None)["reason"] == "no_submission"


# ── logging at the catch-alls ────────────────────────────────────────────────


def _one_warning(caplog):
    records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(records) == 1, [r.getMessage() for r in records]
    assert records[0].exc_info is not None
    return records[0]


def test_a_note_that_cannot_be_taken_logs_once_and_reads_uncertain(
    alpha, monkeypatch, caplog
):
    def boom(tool):
        raise RuntimeError("no project")

    monkeypatch.setattr(ps, "_where", boom)
    with caplog.at_level(logging.WARNING, logger=ps.logger.name):
        note = ps.note("start_task", {})
    assert note == {"tool": "start_task", "error": True}
    assert "no note" in _one_warning(caplog).getMessage()
    assert _got(ps.project(note)) == ("uncertain", "no_submission")


def test_a_read_that_fails_logs_once_and_reads_uncertain(alpha, monkeypatch, caplog):
    note = _note("start_task", {"title": "T", "request_id": "r", "steps": [STEP]})

    def boom(*a):
        raise RuntimeError("disk")

    monkeypatch.setattr(ps, "_state", boom)
    with caplog.at_level(logging.WARNING, logger=ps.logger.name):
        read = ps.read(note)
    assert read == {"error": "readback_failed"}
    assert "failed" in _one_warning(caplog).getMessage()
    assert _got(ps.classify(note, read)) == ("uncertain", "readback_failed")


def test_a_classify_that_fails_logs_once_and_reads_uncertain(
    alpha, monkeypatch, caplog
):
    note = _note("start_task", {"title": "T", "request_id": "r", "steps": [STEP]})
    monkeypatch.setitem(
        ps._VERDICTS, "start_task", lambda *a: (_ for _ in ()).throw(KeyError("x"))
    )
    with caplog.at_level(logging.WARNING, logger=ps.logger.name):
        got = ps.project(note)
    assert _got(got) == ("uncertain", "readback_failed")
    assert "classify failed" in _one_warning(caplog).getMessage()


def test_a_campaign_classify_failure_still_carries_the_process_local_check(
    alpha, monkeypatch, caplog
):
    note = _note("end_campaign", {})
    monkeypatch.setitem(
        ps._VERDICTS, "end_campaign", lambda *a: (_ for _ in ()).throw(KeyError("x"))
    )
    with caplog.at_level(logging.WARNING, logger=ps.logger.name):
        got = ps.project(note)
    assert got["check"] == "process_local"
    _one_warning(caplog)


# ── the project the call acts in ─────────────────────────────────────────────


def test_no_project_loaded_refuses_the_note_and_the_call_reads_failed(
    alpha, monkeypatch
):
    class Bare:
        loaded_project = False
        project_uuid = None

    monkeypatch.setattr(ps, "_context", lambda tool: Bare())
    note = _note("start_task", {"title": "T", "request_id": "r", "steps": [STEP]})
    assert note["refused"] is True
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert _got(outcomes.project_raised(note)) == ("failed", None)


def test_a_project_the_user_cannot_find_refuses_the_note(alpha, monkeypatch):
    class Ghost:
        loaded_project = True
        project_uuid = OTHER_ID

    monkeypatch.setattr(ps, "_context", lambda tool: Ghost())
    note = _note("start_task", {"title": "T", "request_id": "r", "steps": [STEP]})
    assert note["refused"] is True


def test_a_run_context_of_the_runner_is_the_one_a_task_acts_in(alpha):
    run_ctx = object()
    token = assistant_tasks.RUN_CONTEXT.set(run_ctx)
    try:
        assert ps._context("start_task") is run_ctx
        assert ps._context("cancel_task") is run_ctx
        assert ps._context("start_experiment") is PyPSAService.get_active_context()
    finally:
        assistant_tasks.RUN_CONTEXT.reset(token)
    assert ps._context("start_task") is PyPSAService.get_active_context()


# ── the files: only a missing one is absent ──────────────────────────────────


def _task_args(request="r1", **more):
    return {"title": "Plan", "request_id": request, "steps": [STEP], **more}


def _task_path(request="r1"):
    root, project, owner = _who()
    tid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{project}:{owner}:{request}"))
    return root / "assistant_tasks" / (tid + ".json"), tid


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_task_file_reads_uncertain_never_absent(alpha, kind):
    note = _note("start_task", _task_args())
    path, _ = _task_path()
    got = _verdict(note, lambda: _poison(path, kind))
    assert _got(got) == ("uncertain", "readback_failed")


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_file_before_the_call_reads_uncertain_after_it(alpha, kind):
    path, _ = _task_path()
    _poison(path, kind)
    note = _note("start_task", _task_args())
    assert note["state"]["task"] == ("bad",)
    got = _verdict(note, lambda: (_poison(path, "garbage"), path.write_text("[")))
    assert _got(got) == ("uncertain", "readback_failed")


# ── start_task ───────────────────────────────────────────────────────────────


def test_a_started_task_is_completed(alpha):
    got = _go("start_task", _task_args())
    assert _got(got) == ("completed", None)
    assert got["version"] == outcomes.VERSION


def test_a_task_with_no_file_is_failed(alpha):
    note = _note("start_task", _task_args())
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_repeated_request_is_a_dedup_hit_and_counts_as_stored(alpha):
    chat_tools.start_task(**_task_args())
    assert _got(_go("start_task", _task_args())) == ("completed", None)


def test_a_task_of_another_request_id_is_not_the_requested_one(alpha):
    note = _note("start_task", _task_args("r1"))
    got = _verdict(note, lambda: chat_tools.start_task(**_task_args("r2")))
    assert _got(got) == ("failed", "not_as_requested")


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", "Other"),
        ("project_id", OTHER_ID),
        ("owner_id", OTHER_ID),
        ("task_id", OTHER_ID),
    ],
)
def test_a_task_file_with_another_identity_or_title_is_not_completed(
    alpha, field, value
):
    note = _note("start_task", _task_args())
    got = _verdict(
        note,
        lambda: (
            chat_tools.start_task(**_task_args()),
            _edit(_task_path()[0], **{field: value}),
        ),
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_task_with_other_steps_is_partial(alpha):
    note = _note("start_task", _task_args())

    def go():
        chat_tools.start_task(**_task_args())
        data = _json(_task_path()[0])
        data["steps"][0]["args"] = {"format": "txt"}
        _json(_task_path()[0], data)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def test_a_plan_with_fewer_or_more_stored_steps_is_partial(alpha):
    args = {**_task_args(), "steps": [STEP, STEP2]}
    note = _note("start_task", args)
    chat_tools.start_task(**args)
    path = _task_path()[0]
    data = _json(path)
    for steps in (data["steps"][:1], data["steps"] + data["steps"][:1]):
        _json(path, {**data, "steps": steps})
        assert _got(outcomes.project_write(note)) == ("partial", "not_as_requested")


def test_extra_steps_and_a_reordered_plan_are_partial(alpha):
    args = {**_task_args(), "steps": [STEP, STEP2]}
    note = _note("start_task", args)

    def go():
        chat_tools.start_task(**args)
        data = _json(_task_path()[0])
        data["steps"].reverse()
        _json(_task_path()[0], data)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def test_later_step_states_do_not_change_a_stored_plan(alpha):
    chat_tools.start_task(**_task_args())
    path = _task_path()[0]
    data = _json(path)
    data["steps"][0]["status"] = "completed"
    data["status"] = "completed"
    _json(path, data)
    assert _got(_go("start_task", _task_args())) == ("completed", None)


def test_a_plan_whose_step_value_has_another_type_is_not_the_requested_one(alpha):
    args = {**_task_args(), "steps": [{**STEP, "args": {"format": 1}}]}
    note = _note("start_task", args)

    def go():
        chat_tools.start_task(**args)
        data = _json(_task_path()[0])
        data["steps"][0]["args"] = {"format": True}
        _json(_task_path()[0], data)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def test_a_brief_must_be_present_exactly_when_requested(alpha):
    note = _note("start_task", _task_args())
    got = _verdict(
        note,
        lambda: (
            chat_tools.start_task(**_task_args()),
            _edit(_task_path()[0], brief={"objective": "x"}),
        ),
    )
    assert _got(got) == ("partial", "not_as_requested")
    asked = {**_task_args("r3"), "brief": {"objective": "x", "cards": []}}
    note = _note("start_task", asked)
    assert note["want"]["brief"] is True
    got = _verdict(note, lambda: _write_task("r3", brief=None))
    assert _got(got) == ("partial", "not_as_requested")


def _write_task(request, **more):
    path, tid = _task_path(request)
    _, project, owner = _who()
    task = {
        "version": 1,
        "task_id": tid,
        "owner_id": owner,
        "project_id": project,
        "title": "Plan",
        "status": "ready",
        "steps": [{**STEP, "status": "pending"}],
    }
    task.update(more)
    _json(path, task)
    return task


def test_a_run_reads_its_profile_and_mode(alpha):
    asked = {
        "title": "Plan",
        "request_id": "run1",
        "steps": [],
        "run": {"profile": "eh_site@2", "mode": "stepwise"},
    }
    note = _note("start_task", asked)
    assert note["want"]["run"] == {"profile": "eh_site@2", "mode": "stepwise"}
    ok = _verdict(
        note,
        lambda: _write_task(
            "run1", steps=[], run={"profile": "eh_site@2", "mode": "stepwise"}
        ),
    )
    assert _got(ok) == ("completed", None)
    for run in ({"profile": "eh_site@3", "mode": "stepwise"}, None, "x"):
        _write_task("run1", steps=[], run=run)
        assert _got(outcomes.project_write(note)) == ("partial", "not_as_requested")


def test_a_plain_plan_with_a_run_block_is_not_the_requested_one(alpha):
    note = _note("start_task", _task_args())
    got = _verdict(
        note, lambda: _write_task("r1", run={"profile": "eh_site@2", "mode": "x"})
    )
    assert _got(got) == ("partial", "not_as_requested")


def test_a_task_with_non_object_steps_is_not_the_requested_one(alpha):
    note = _note("start_task", _task_args())
    got = _verdict(note, lambda: _write_task("r1", steps=["x"]))
    assert _got(got) == ("uncertain", "not_as_requested")


GOOD = {"title": "Plan", "request_id": "g", "steps": [STEP]}


@pytest.mark.parametrize(
    "bad",
    [
        {"request_id": 5},
        {"request_id": ""},
        {"request_id": "x" * 65},
        {"title": 5},
        {"title": "   "},
        {"title": "x" * 121},
        {"run": "x"},
        {"steps": "x"},
        {"steps": [{"id": "a"}]},
        {"steps": [STEP, 5]},
        {"steps": [{**STEP, "args": {"f": float("nan")}}]},
    ],
    ids=lambda b: next(iter(b)) + "-" + type(next(iter(b.values()))).__name__,
)
def test_a_start_task_request_the_store_would_refuse_is_never_completed(alpha, bad):
    args = {**GOOD, **bad}
    note = ps.note("start_task", args)
    assert note["refused"] is True
    assert _got(ps.project(note)) == ("failed", "not_as_requested")
    assert _got(ps.project_raised(note)) == ("failed", None)


def test_a_title_at_its_limits_is_accepted(alpha):
    for title in ("x", "x" * 120, "  x  "):
        note = ps.note("start_task", {**GOOD, "title": title})
        assert "refused" not in note, title
    note = ps.note("start_task", {**GOOD, "request_id": "x" * 64})
    assert "refused" not in note
    note = ps.note("start_task", {**GOOD, "steps": [], "run": {"profile": "p"}})
    assert "refused" not in note and "steps" not in note["want"]


def test_a_refusable_title_that_a_store_matches_is_still_not_completed(alpha):
    for title in ("", "x" * 121):
        asked = {**GOOD, "title": title}
        note = ps.note("start_task", asked)
        _write_task("g", title=title)
        assert _got(ps.project(note)) == ("failed", "not_as_requested"), len(title)


# ── project_raised ───────────────────────────────────────────────────────────


def test_a_raising_start_that_stored_nothing_is_failed(alpha):
    note = _note("start_task", _task_args())
    assert ps.project_raised(note) == {"outcome": "failed", "reason": None}
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_a_raising_start_that_changed_the_store_is_uncertain(alpha):
    note = _note("start_task", _task_args())
    _write_task("r1")
    assert ps.project_raised(note) == {
        "outcome": "uncertain",
        "reason": "changed_before_error",
    }


def test_a_raising_call_over_an_unreadable_store_is_uncertain(alpha):
    note = _note("start_task", _task_args())
    _poison(_task_path()[0], "directory")
    assert _got(ps.project_raised(note)) == ("uncertain", "readback_failed")


def test_a_raising_call_with_no_note_reads_uncertain(alpha):
    assert ps.project_raised({"tool": "start_task", "error": True}) == {
        "outcome": "uncertain",
        "reason": "no_submission",
    }


# ── cancel_task ──────────────────────────────────────────────────────────────


def _started(request="r1", steps=None):
    chat_tools.start_task(**{**_task_args(request), "steps": steps or [STEP]})
    return _task_path(request)


def test_a_cancelled_task_is_completed(alpha):
    _, tid = _started()
    assert _got(_go("cancel_task", {"task_id": tid})) == ("completed", None)


def test_a_cancel_that_left_the_task_ready_is_not_completed(alpha):
    _, tid = _started()
    note = _note("cancel_task", {"task_id": tid})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_cancel_of_an_already_cancelled_task_is_a_no_op_and_failed(alpha):
    path, tid = _started()
    chat_tools.cancel_task(tid)
    assert _got(_go("cancel_task", {"task_id": tid})) == ("failed", "already_cancelled")
    note = _note("cancel_task", {"task_id": tid})
    got = _verdict(note, lambda: _edit(path, title="moved"))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_cancel_of_a_completed_task_is_a_no_op_and_failed(alpha):
    path, tid = _started()
    _edit(path, status="completed")
    note = _note("cancel_task", {"task_id": tid})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_cancel")


def test_a_task_that_completed_during_the_call_is_uncertain(alpha):
    path, tid = _started()
    note = _note("cancel_task", {"task_id": tid})
    assert _got(_verdict(note, lambda: _edit(path, status="completed"))) == (
        "uncertain",
        "not_as_requested",
    )


def test_a_task_completed_before_and_reopened_is_uncertain(alpha):
    path, tid = _started()
    _edit(path, status="completed")
    note = _note("cancel_task", {"task_id": tid})
    assert _got(_verdict(note, lambda: _edit(path, status="cancelled"))) == (
        "uncertain",
        "not_as_requested",
    )


def test_a_cancel_of_a_task_that_does_not_exist_is_failed(alpha):
    note = _note("cancel_task", {"task_id": OTHER_ID})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_cancel")


def test_a_task_that_vanished_in_the_call_is_uncertain(alpha):
    path, tid = _started()
    note = _note("cancel_task", {"task_id": tid})
    assert _got(_verdict(note, path.unlink)) == ("uncertain", "not_as_requested")


def test_the_cancelled_task_of_a_look_alike_id_is_not_the_requested_one(alpha):
    _, tid = _started("r1")
    _, other = _started("r2")
    note = _note("cancel_task", {"task_id": tid})
    got = _verdict(note, lambda: chat_tools.cancel_task(other))
    assert _got(got) == ("failed", "not_as_requested")


@pytest.mark.parametrize(
    "field,value",
    [("project_id", OTHER_ID), ("owner_id", OTHER_ID), ("task_id", OTHER_ID)],
)
def test_a_cancelled_file_of_another_identity_is_not_completed(alpha, field, value):
    path, tid = _started()
    note = _note("cancel_task", {"task_id": tid})
    got = _verdict(note, lambda: _edit(path, status="cancelled", **{field: value}))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_cancelled_run_must_cancel_its_run_block_too(alpha):
    path, tid = _started()
    _edit(path, run={"status": "running"})
    note = _note("cancel_task", {"task_id": tid})
    got = _verdict(note, lambda: _edit(path, status="cancelled"))
    assert _got(got) == ("partial", "not_as_requested")
    _edit(path, run={"status": "cancelled"})
    assert _got(outcomes.project_write(note)) == ("completed", None)


@pytest.mark.parametrize("state", ["armed", "due"])
def test_a_continuation_left_armed_is_partial(alpha, state):
    path, tid = _started()
    note = _note("cancel_task", {"task_id": tid})

    def go():
        data = _json(path)
        data["status"] = "cancelled"
        data["steps"][0]["job"] = {"continuation": state}
        _json(path, data)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")
    data = _json(path)
    data["steps"][0]["job"] = {"continuation": "withdrawn"}
    _json(path, data)
    assert _got(outcomes.project_write(note)) == ("completed", None)


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_task_cannot_be_cancelled_as_far_as_the_read_goes(alpha, kind):
    path, tid = _started()
    note = _note("cancel_task", {"task_id": tid})
    assert _got(_verdict(note, lambda: _poison(path, kind))) == (
        "uncertain",
        "readback_failed",
    )


@pytest.mark.parametrize(
    "bad", [None, 5, "x", "ABCDEF00-0000-4000-8000-000000000001", OTHER_ID + " "]
)
def test_a_malformed_task_id_is_refused(alpha, bad):
    note = ps.note("cancel_task", {"task_id": bad})
    assert note["refused"] is True
    assert _got(ps.project(note)) == ("failed", "not_as_requested")


def test_a_poisoned_task_of_another_id_changes_no_verdict(alpha):
    path, tid = _started("r1")
    other, _ = _started("r2")
    note = _note("cancel_task", {"task_id": tid})

    def go():
        chat_tools.cancel_task(tid)
        for kind in BAD_FILES:
            _poison(other, kind)
        (path.parent / "stray").mkdir(exist_ok=True)

    assert _got(_verdict(note, go)) == ("completed", None)


def test_a_cancel_that_raised_after_saving_is_uncertain(alpha):
    path, tid = _started()
    note = _note("cancel_task", {"task_id": tid})
    _edit(path, status="cancelled")
    assert _got(ps.project_raised(note)) == ("uncertain", "changed_before_error")
    _edit(path, status="ready")
    assert ps.project_raised(note) == {"outcome": "failed", "reason": None}


# ── resolve_task_step ────────────────────────────────────────────────────────


def _stuck(status="uncertain", steps=None, **step_more):
    path, tid = _started("rs", steps or [STEP, STEP2])
    data = _json(path)
    data["steps"][0].update(status=status, **step_more)
    data["status"] = "needs_review"
    _json(path, data)
    return path, tid


def _resolved(path, outcome, **more):
    data = _json(path)
    step = data["steps"][0]
    if outcome == "completed":
        step.update(status="completed", result={"ok": 1})
    else:
        step.update(status="pending", retries=step.get("retries", 0) + 1)
        step.pop("result", None)
    step.update(more)
    _json(path, data)


@pytest.mark.parametrize("status", ["uncertain", "failed", "cancelled"])
def test_a_completed_resolution_reads_completed(alpha, status):
    path, tid = _stuck(status)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})
    got = _verdict(note, lambda: _resolved(path, "completed"))
    assert _got(got) == ("completed", None)


def test_a_completed_resolution_needs_the_stored_evidence(alpha):
    path, tid = _stuck()
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})

    def go():
        data = _json(path)
        data["steps"][0]["status"] = "completed"
        _json(path, data)

    assert _got(_verdict(note, go)) == ("uncertain", "not_as_requested")


def test_a_step_left_uncertain_after_a_resolution_is_not_completed(alpha):
    path, tid = _stuck()
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_retry_reads_completed_with_one_more_retry(alpha):
    path, tid = _stuck("failed", retries=1)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    assert _got(_verdict(note, lambda: _resolved(path, "retry"))) == ("completed", None)


def test_a_retry_that_did_not_count_is_not_completed(alpha):
    path, tid = _stuck("failed", retries=1)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})

    def go():
        data = _json(path)
        data["steps"][0].update(status="pending", retries=1)
        _json(path, data)

    assert _got(_verdict(note, go)) == ("uncertain", "not_as_requested")


def test_a_retry_that_kept_a_result_is_not_completed(alpha):
    path, tid = _stuck("failed")
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    got = _verdict(note, lambda: _resolved(path, "retry", result={"stale": 1}))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_run_that_moved_a_retried_step_on_is_uncertain(alpha):
    path, tid = _stuck("failed")
    _edit(path, run={"status": "running"})
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    got = _verdict(note, lambda: _resolved(path, "retry", status="running"))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_plain_plan_step_that_moved_on_after_a_retry_is_not_completed(alpha):
    path, tid = _stuck("failed")
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    got = _verdict(note, lambda: _resolved(path, "retry", status="running"))
    assert _got(got) == ("uncertain", "not_as_requested")


@pytest.mark.parametrize("status", ["pending", "completed", "running", "waiting"])
def test_a_step_that_was_not_resolvable_is_a_no_op_and_failed(alpha, status):
    path, tid = _stuck(status)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_resolve")


@pytest.mark.parametrize("status", ["completed", "cancelled"])
def test_a_task_that_had_ended_is_a_no_op_and_failed(alpha, status):
    path, tid = _stuck()
    _edit(path, status=status)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_resolve")


def test_no_step_left_to_resolve_is_failed(alpha):
    path, tid = _started("rs")
    data = _json(path)
    data["steps"][0]["status"] = "completed"
    _json(path, data)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_resolve")


def test_only_the_next_step_is_judged_not_a_later_failed_one(alpha):
    path, tid = _stuck("pending")
    data = _json(path)
    data["steps"][1]["status"] = "failed"
    _json(path, data)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_resolve")


def test_superseded_and_judged_steps_are_skipped_to_find_the_next(alpha):
    path, tid = _stuck("completed")
    data = _json(path)
    data["steps"][0].update(superseded=True, status="failed")
    data["steps"][1]["status"] = "failed"
    _json(path, data)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    assert note["want"]["outcome"] == "retry"

    def go():
        data = _json(path)
        data["steps"][1].update(status="pending", retries=1)
        _json(path, data)

    assert _got(_verdict(note, go)) == ("completed", None)
    data = _json(path)
    data["steps"][0].pop("superseded")
    data["steps"][0].update(judged_by="case", status="failed")
    data["steps"][1].update(status="failed")
    data["steps"][1].pop("retries")
    _json(path, data)
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    assert _got(_verdict(note, go)) == ("completed", None)


@pytest.mark.parametrize(
    "field,value", [("tool", "other"), ("args", {"format": "x"}), ("id", "z")]
)
def test_a_resolution_of_a_step_that_changed_identity_is_not_completed(
    alpha, field, value
):
    path, tid = _stuck()
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})
    got = _verdict(note, lambda: _resolved(path, "completed", **{field: value}))
    assert _got(got) == ("uncertain", "not_as_requested")


@pytest.mark.parametrize(
    "field,value",
    [("project_id", OTHER_ID), ("owner_id", OTHER_ID), ("task_id", OTHER_ID)],
)
def test_a_resolution_in_a_file_of_another_identity_is_not_completed(
    alpha, field, value
):
    path, tid = _stuck()
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})
    got = _verdict(
        note,
        lambda: (_resolved(path, "completed"), _edit(path, **{field: value})),
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_resolution_whose_task_disappeared_is_uncertain(alpha):
    path, tid = _stuck()
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})
    assert _got(_verdict(note, path.unlink)) == ("uncertain", "not_as_requested")


def test_a_resolution_with_no_task_before_is_uncertain(alpha):
    path, tid = _stuck()
    path.unlink()
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "completed"})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert _got(_verdict(note, lambda: _stuck())) == ("uncertain", "readback_failed")


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_task_cannot_be_resolved_as_far_as_the_read_goes(alpha, kind):
    path, tid = _stuck()
    note = _note("resolve_task_step", {"task_id": tid, "outcome": "retry"})
    assert _got(_verdict(note, lambda: _poison(path, kind))) == (
        "uncertain",
        "readback_failed",
    )


@pytest.mark.parametrize(
    "bad",
    [{"outcome": "done"}, {"outcome": None}, {"task_id": "x"}, {"task_id": 4}],
    ids=["word", "none", "id", "idtype"],
)
def test_a_resolution_the_store_would_refuse_is_never_completed(alpha, bad):
    _, tid = _stuck()
    note = ps.note("resolve_task_step", {"task_id": tid, "outcome": "retry", **bad})
    assert note["refused"] is True


# ── experiments ──────────────────────────────────────────────────────────────


def _exp_args(request="e1", cases=None, **more):
    return {
        "title": "Battery",
        "cases": cases or [CASE],
        "request_id": request,
        **more,
    }


def _exp_paths(request="e1"):
    root, project, owner = _who()
    eid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{project}:{owner}:{request}"))
    return (
        eid,
        root / "experiments" / (eid + ".json"),
        root / "experiments" / "index.json",
    )


def _planned(request="e1", cases=None):
    chat_tools.start_experiment(**_exp_args(request, cases))
    eid, path, _ = _exp_paths(request)
    return eid, path


def _prepare_by_hand(path, stamp="2026-01-01T00:00:00+00:00"):
    record = _json(path)
    preflight = {
        "version": "network-experiment-preflight/1",
        "status": "validated",
        "project_id": record["project_id"],
        "input_fingerprint": "0" * 64,
        "exact_input_fingerprint": "1" * 64,
        "plan_sha256": record["plan_sha256"],
        "baseline": {"kind": "current_inputs", "input_fingerprint": "0" * 64},
        "case_checks": [
            {"case_id": c["id"], "input_fingerprint": "2" * 64} for c in record["cases"]
        ],
        "prepared_at": stamp,
    }
    _edit(path, preflight=preflight)
    return preflight


def _ledger_path(eid):
    return _root() / "experiment_execution" / (eid + ".json")


def _arm_by_hand(eid, path, **ledger_more):
    preflight = _prepare_by_hand(path)
    record = _json(path)
    digest = _sha(preflight)
    _edit(
        path,
        operations=[
            {
                "kind": "single-network-case-ledger",
                "version": 1,
                "preflight_sha256": digest,
            }
        ],
    )
    _, project, owner = _who()
    ledger = {
        "version": 1,
        "experiment_id": eid,
        "project_id": project,
        "owner_id": owner,
        "plan_sha256": record["plan_sha256"],
        "preflight_sha256": digest,
        "status": "ready",
        "cancelled": False,
        "started_at": 100.5,
        **ledger_more,
    }
    _json(_ledger_path(eid), ledger)
    return ledger


def _armed(request="e1"):
    eid, path = _planned(request)
    _arm_by_hand(eid, path)
    return eid, path


def test_a_started_experiment_is_completed(alpha):
    got = _go("start_experiment", _exp_args())
    assert _got(got) == ("completed", None)


def test_an_experiment_with_no_plan_file_is_failed(alpha):
    note = _note("start_experiment", _exp_args())
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_repeated_experiment_request_counts_as_stored(alpha):
    _planned()
    assert _got(_go("start_experiment", _exp_args())) == ("completed", None)


def test_the_plan_of_another_request_id_is_not_the_requested_one(alpha):
    note = _note("start_experiment", _exp_args("e1"))
    got = _verdict(note, lambda: _planned("e2"))
    assert _got(got) == ("failed", "not_as_requested")


def test_the_defaults_of_a_start_are_the_stored_ones(alpha):
    args = {"title": " Battery ", "cases": [CASE, CASE2], "request_id": "e5"}
    assert _got(_go("start_experiment", args)) == ("completed", None)
    with_run = {**_exp_args("e6"), "baseline_run_id": "run-1"}
    assert _got(_go("start_experiment", with_run)) == ("completed", None)


def _start_then(request, **mutation):
    note = _note("start_experiment", _exp_args(request))
    eid, path = _planned(request)
    _edit(path, **mutation)
    return outcomes.project_write(note)


@pytest.mark.parametrize(
    "mutation",
    [
        {"title": "Other"},
        {"domain": "commercial"},
        {"baseline_run_id": "run-x"},
        {"request_id": "other"},
        {"project_id": OTHER_ID},
        {"owner_id": OTHER_ID},
        {"experiment_id": OTHER_ID},
        {"cases": "x"},
        {"cases": []},
    ],
    ids=lambda m: next(iter(m)),
)
def test_a_plan_that_is_not_the_requested_one_is_not_completed(alpha, mutation):
    assert _got(_start_then("e1", **mutation)) == ("uncertain", "not_as_requested")


def _case_edit(fn):
    def apply(request):
        eid, path = _planned(request)
        record = _json(path)
        fn(record["cases"])
        _json(path, record)

    return apply


@pytest.mark.parametrize(
    "edit",
    [
        lambda cs: cs[0].update(id="c9"),
        lambda cs: cs[0].update(label="Other"),
        lambda cs: cs[0].pop("label"),
        lambda cs: cs[0]["changes"][0].update(value=7.6),
        lambda cs: cs[0]["changes"][0].update(value=True),
        lambda cs: cs[0]["changes"][0].update(value_type="string"),
        lambda cs: cs[0]["changes"][0].update(path="Generator.G2.p_nom"),
        lambda cs: cs[0]["changes"].append(dict(cs[0]["changes"][0])),
        lambda cs: cs[0].update(changes=[]),
        lambda cs: cs[0].update(changes="x"),
        lambda cs: cs[0]["changes"].__setitem__(0, 5),
        lambda cs: cs.append(dict(cs[0], id="c2")),
        lambda cs: cs.__setitem__(0, 5),
    ],
    ids=range(13),
)
def test_a_plan_with_other_cases_is_not_completed(alpha, edit):
    note = _note("start_experiment", _exp_args())
    got = _verdict(note, lambda: _case_edit(edit)("e1"))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_an_integral_float_value_is_the_stored_integer(alpha):
    cases = [
        {
            "id": "c1",
            "changes": [
                {"path": "Generator.G1.p_nom", "value": 5.0, "value_type": "number"}
            ],
        }
    ]
    assert _got(_go("start_experiment", _exp_args(cases=cases))) == ("completed", None)


def test_a_plan_with_no_index_entry_is_partial(alpha):
    note = _note("start_experiment", _exp_args())
    got = _verdict(note, lambda: (_planned(), _exp_paths()[2].unlink()))
    assert _got(got) == ("partial", "not_as_requested")


@pytest.mark.parametrize(
    "index",
    [
        {"by_request": {}, "order": []},
        {"by_request": {"x": OTHER_ID}, "order": [OTHER_ID]},
    ],
)
def test_an_index_that_does_not_map_this_request_is_partial(alpha, index):
    note = _note("start_experiment", _exp_args())
    got = _verdict(note, lambda: (_planned(), _json(_exp_paths()[2], index)))
    assert _got(got) == ("partial", "not_as_requested")


def test_an_index_that_maps_the_request_to_another_plan_is_partial(alpha):
    note = _note("start_experiment", _exp_args())

    def go():
        eid, _ = _planned()
        key = next(iter(_json(_exp_paths()[2])["by_request"]))
        _json(
            _exp_paths()[2], {"by_request": {key: OTHER_ID}, "order": [eid, OTHER_ID]}
        )

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def _legacy_index(entry_for):
    """Re-key the index by the raw request_id, as the old project-wide store did."""
    eid, _, index = _exp_paths()
    data = _json(index)
    key = next(iter(data["by_request"]))
    del data["by_request"][key]
    data["by_request"]["e1"] = entry_for(eid)
    _json(index, data)


def test_a_replay_through_the_legacy_index_key_of_the_same_record_is_completed(alpha):
    _planned()
    note = _note("start_experiment", _exp_args())
    _legacy_index(lambda eid: eid)
    chat_tools.start_experiment(**_exp_args())
    assert _got(outcomes.project_write(note)) == ("completed", None)


def test_a_replay_through_a_legacy_key_of_another_record_reads_uncertain(alpha):
    _planned()
    note = _note("start_experiment", _exp_args())
    _legacy_index(lambda eid: OTHER_ID)
    assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")


def test_a_legacy_key_that_is_not_a_string_reads_uncertain(alpha):
    _planned()
    note = _note("start_experiment", _exp_args())
    _legacy_index(lambda eid: 7)
    assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")


def test_an_index_that_lists_the_plan_in_no_order_is_partial(alpha):
    note = _note("start_experiment", _exp_args())

    def go():
        eid, _ = _planned()
        key = next(iter(_json(_exp_paths()[2])["by_request"]))
        _json(_exp_paths()[2], {"by_request": {key: eid}, "order": []})

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


@pytest.mark.parametrize("index", [{"by_request": [], "order": []}, {"order": []}, {}])
def test_a_malformed_index_reads_uncertain(alpha, index):
    note = _note("start_experiment", _exp_args())
    got = _verdict(note, lambda: (_planned(), _json(_exp_paths()[2], index)))
    assert _got(got) == ("uncertain", "readback_failed")


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_index_or_plan_reads_uncertain(alpha, kind):
    note = _note("start_experiment", _exp_args())
    got = _verdict(note, lambda: (_planned(), _poison(_exp_paths()[2], kind)))
    assert _got(got) == ("uncertain", "readback_failed")
    got = _verdict(note, lambda: _poison(_exp_paths()[1], kind))
    assert _got(got) == ("uncertain", "readback_failed")


EXP_BAD = [
    {"title": ""},
    {"title": "   "},
    {"title": 5},
    {"title": "x" * 121},
    {"request_id": ""},
    {"request_id": "  "},
    {"request_id": 5},
    {"request_id": "x" * 65},
    {"baseline_run_id": 5},
    {"domain": 5},
    {"cases": "x"},
    {"cases": [5]},
    {"cases": [{"id": "a"}]},
    {"cases": [{"id": "a", "changes": [5]}]},
]


@pytest.mark.parametrize("bad", EXP_BAD, ids=range(len(EXP_BAD)))
def test_a_start_experiment_request_the_store_would_refuse_is_never_completed(
    alpha, bad
):
    note = ps.note("start_experiment", {**_exp_args(), **bad})
    assert note["refused"] is True
    assert _got(ps.project(note)) == ("failed", "not_as_requested")


def test_experiment_arguments_at_their_limits_are_not_refused(alpha):
    for more in (
        {"title": "x" * 120},
        {"request_id": "x" * 64},
        {"request_id": " x"},
        {"baseline_run_id": None},
        {"domain": "gridspine"},
    ):
        assert "refused" not in ps.note("start_experiment", {**_exp_args(), **more})


@pytest.mark.parametrize("extra", [{"title": ""}, {"request_id": "  "}])
def test_a_refusable_start_that_a_store_would_match_is_still_not_completed(
    alpha, extra
):
    note = ps.note("start_experiment", {**_exp_args(), **extra})
    _planned()
    _edit(_exp_paths()[1], **{k: v for k, v in extra.items() if k == "title"})
    assert _got(ps.project(note)) == ("failed", "not_as_requested")


# ── prepare_experiment ───────────────────────────────────────────────────────


def test_a_prepared_plan_is_completed(alpha):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _prepare_by_hand(path))
    assert _got(got) == ("completed", None)


def test_a_plan_with_no_preflight_after_a_prepare_is_not_completed(alpha):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_prepare_that_stored_the_same_stamp_did_nothing(alpha):
    eid, path = _planned()
    _prepare_by_hand(path)
    note = _note("prepare_experiment", {"experiment_id": eid})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    got = _verdict(note, lambda: _prepare_by_hand(path, "2026-01-02T00:00:00+00:00"))
    assert _got(got) == ("completed", None)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(status="stale"),
        lambda p: p.update(project_id=OTHER_ID),
        lambda p: p.update(plan_sha256="f" * 64),
        lambda p: p.update(plan_sha256=None),
        lambda p: p.update(case_checks=[]),
        lambda p: p.update(case_checks="x"),
        lambda p: p.update(case_checks=[{"case_id": "c9"}]),
        lambda p: p.update(case_checks=[5]),
    ],
    ids=range(8),
)
def test_a_preflight_that_is_not_this_plans_is_partial(alpha, mutate):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})

    def go():
        preflight = _prepare_by_hand(path)
        mutate(preflight)
        _edit(path, preflight=preflight)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def test_a_preflight_that_is_not_a_record_is_not_completed(alpha):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _edit(path, preflight="x"))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_prepare_of_an_armed_plan_is_partial(alpha):
    eid, path = _armed()
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _prepare_by_hand(path, "2026-02-01T00:00:00+00:00"))
    assert _got(got) == ("partial", "not_as_requested")


@pytest.mark.parametrize("stamp", [None, 5, "yesterday", ""])
def test_a_preflight_with_no_readable_stamp_reads_uncertain(alpha, stamp):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _prepare_by_hand(path, stamp))
    assert _got(got) == ("uncertain", "readback_failed")


@pytest.mark.parametrize(
    "field,value",
    [("project_id", OTHER_ID), ("owner_id", OTHER_ID), ("experiment_id", OTHER_ID)],
)
def test_a_prepared_plan_of_another_identity_is_not_completed(alpha, field, value):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(
        note, lambda: (_prepare_by_hand(path), _edit(path, **{field: value}))
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_prepare_of_a_plan_that_is_not_there_is_not_completed(alpha):
    note = _note("prepare_experiment", {"experiment_id": OTHER_ID})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: (_prepare_by_hand(path), path.unlink()))
    assert _got(got) == ("uncertain", "not_as_requested")


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_plan_cannot_be_prepared_as_far_as_the_read_goes(alpha, kind):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _poison(path, kind))
    assert _got(got) == ("uncertain", "readback_failed")


def test_the_plan_of_a_look_alike_id_is_not_the_prepared_one(alpha):
    eid, _ = _planned("e1")
    _, other = _planned("e2")
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _prepare_by_hand(other))
    assert _got(got) == ("failed", "not_as_requested")


@pytest.mark.parametrize(
    "tool", ["prepare_experiment", "advance_experiment", "cancel_experiment"]
)
@pytest.mark.parametrize("bad", [None, 5, "x", OTHER_ID + "0"])
def test_a_malformed_experiment_id_is_refused(alpha, tool, bad):
    note = ps.note(tool, {"experiment_id": bad})
    assert note["refused"] is True
    assert _got(ps.project(note)) == ("failed", "not_as_requested")


# ── advance_experiment ───────────────────────────────────────────────────────


def test_an_armed_plan_is_completed(alpha):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _arm_by_hand(eid, path))
    assert _got(got) == ("completed", None)


def test_an_advance_of_an_armed_plan_is_a_dedup_and_counts_as_stored(alpha):
    eid, _ = _armed()
    assert _got(
        outcomes.project_write(_note("advance_experiment", {"experiment_id": eid}))
    ) == (
        "completed",
        None,
    )


def test_a_plan_never_armed_is_not_completed_by_an_advance(alpha):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_reserved_plan_with_no_ledger_is_partial(alpha):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})

    def go():
        _arm_by_hand(eid, path)
        _ledger_path(eid).unlink()

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


@pytest.mark.parametrize(
    "mutate",
    [
        {"experiment_id": OTHER_ID},
        {"project_id": OTHER_ID},
        {"owner_id": OTHER_ID},
        {"plan_sha256": "f" * 64},
        {"plan_sha256": None},
        {"preflight_sha256": "f" * 64},
        {"preflight_sha256": None},
    ],
    ids=lambda m: next(iter(m)),
)
def test_a_ledger_of_another_identity_or_plan_is_not_completed(alpha, mutate):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _arm_by_hand(eid, path, **mutate))
    assert _got(got) == ("uncertain", "not_as_requested")


@pytest.mark.parametrize("stamp", [None, "x", True, 1e999, -1e999])
def test_a_ledger_without_a_finite_start_reads_uncertain(alpha, stamp):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _arm_by_hand(eid, path, started_at=stamp))
    assert _got(got) == ("uncertain", "readback_failed")


def test_a_literal_overflowing_stamp_in_the_file_reads_uncertain(alpha):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})

    def go():
        _arm_by_hand(eid, path)
        text = _ledger_path(eid).read_text().replace("100.5", "1e999")
        _ledger_path(eid).write_text(text)

    assert _got(_verdict(note, go)) == ("uncertain", "readback_failed")


@pytest.mark.parametrize(
    "status",
    [
        "ready",
        "submitting",
        "submitted",
        "running",
        "completed",
        "failed",
        "uncertain",
        "unavailable",
        "budget_stopped",
    ],
)
def test_every_ledger_state_of_a_single_case_plan_is_an_armed_plan(alpha, status):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _arm_by_hand(eid, path, status=status))
    assert _got(got) == ("completed", None)


@pytest.mark.parametrize("status", ["bogus", None, 5])
def test_a_ledger_in_an_unknown_state_is_partial(alpha, status):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _arm_by_hand(eid, path, status=status))
    assert _got(got) == ("partial", "not_as_requested")


def _arm_pair(request="p1"):
    eid, path = _planned(request, [CASE, CASE2])
    preflight = _prepare_by_hand(path)
    record = _json(path)
    digest = _sha(preflight)
    _edit(
        path,
        operations=[
            {
                "kind": "two-network-case-ledger",
                "version": 2,
                "preflight_sha256": digest,
            }
        ],
    )
    _, project, owner = _who()
    ledger = {
        "version": 2,
        "experiment_id": eid,
        "project_id": project,
        "owner_id": owner,
        "plan_sha256": record["plan_sha256"],
        "preflight_sha256": digest,
        "started_at": 1.5,
        "cancelled": False,
        "cases": {"c1": {"cancelled": False}, "c2": {"cancelled": False}},
    }
    _json(_ledger_path(eid), ledger)
    return eid, ledger


def test_a_two_case_ledger_must_hold_a_receipt_per_case(alpha):
    eid, path = _planned("p1", [CASE, CASE2])
    note = _note("advance_experiment", {"experiment_id": eid})
    assert _got(_verdict(note, lambda: _arm_pair("p1"))) == ("completed", None)
    for cases in ({"c1": {}}, {"c1": {}, "c2": {}, "c3": {}}, [], None, "x"):
        _edit(_ledger_path(eid), cases=cases)
        assert _got(outcomes.project_write(note)) == ("partial", "not_as_requested")


def test_a_reservation_that_does_not_name_the_preflight_is_not_completed(alpha):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    for ops in ([], [{"preflight_sha256": "f" * 64}], [{}, {}], "x", None, [5]):

        def go(ops=ops):
            _arm_by_hand(eid, path)
            _edit(path, operations=ops)

        assert _got(_verdict(note, go)) == ("uncertain", "not_as_requested"), ops


def test_a_plan_of_three_cases_cannot_be_advanced(alpha):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})

    def go():
        _arm_by_hand(eid, path)
        record = _json(path)
        record["cases"] = record["cases"] * 3
        _json(path, record)

    assert _got(_verdict(note, go)) == ("uncertain", "not_as_requested")


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_ledger_or_plan_reads_uncertain(alpha, kind):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})
    got = _verdict(
        note, lambda: (_arm_by_hand(eid, path), _poison(_ledger_path(eid), kind))
    )
    assert _got(got) == ("uncertain", "readback_failed")
    got = _verdict(note, lambda: _poison(path, kind))
    assert _got(got) == ("uncertain", "readback_failed")


def test_a_poisoned_index_or_other_plan_changes_no_verdict(alpha):
    eid, path = _planned("e1")
    _, other = _planned("e2")
    for tool in ("advance_experiment", "prepare_experiment", "cancel_experiment"):
        note = _note(tool, {"experiment_id": eid})
        for kind in BAD_FILES:
            _poison(_exp_paths()[2], kind)
            _poison(other, kind)
            _poison(_ledger_path(_exp_paths("e2")[0]), kind)
        assert _got(outcomes.project_write(note))[1] != "readback_failed", tool
    _arm_by_hand(eid, path)
    note = _note("advance_experiment", {"experiment_id": eid})
    for kind in BAD_FILES:
        _poison(_exp_paths()[2], kind)
        _poison(other, kind)
    assert _got(outcomes.project_write(note)) == ("completed", None)


def test_the_ledger_of_a_look_alike_plan_is_not_this_ones(alpha):
    eid, _ = _planned("e1")
    eid2, path2 = _planned("e2")
    note = _note("advance_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _arm_by_hand(eid2, path2))
    assert _got(got) == ("failed", "not_as_requested")


def test_a_ledger_copied_under_another_plans_name_is_not_completed(alpha):
    eid, path = _planned("e1")
    eid2, path2 = _planned("e2")
    ledger = _arm_by_hand(eid2, path2)
    note = _note("advance_experiment", {"experiment_id": eid})

    def go():
        _prepare_by_hand(path)
        record = _json(path)
        _edit(
            path,
            operations=[
                {
                    "preflight_sha256": _sha(record["preflight"]),
                    "kind": "x",
                    "version": 1,
                }
            ],
        )
        _json(_ledger_path(eid), ledger)

    assert _got(_verdict(note, go)) == ("uncertain", "not_as_requested")


# ── cancel_experiment ────────────────────────────────────────────────────────


def test_a_cancelled_experiment_is_completed(alpha):
    eid, _ = _armed()
    note = _note("cancel_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _edit(_ledger_path(eid), cancelled=True))
    assert _got(got) == ("completed", None)


def test_an_experiment_already_cancelled_is_a_no_op_and_failed(alpha):
    eid, path = _planned()
    _arm_by_hand(eid, path, cancelled=True)
    note = _note("cancel_experiment", {"experiment_id": eid})
    assert _got(outcomes.project_write(note)) == ("failed", "already_cancelled")
    got = _verdict(note, lambda: _edit(_ledger_path(eid), started_at=7.5))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_cancel_that_left_the_ledger_running_is_not_completed(alpha):
    eid, _ = _armed()
    note = _note("cancel_experiment", {"experiment_id": eid})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


@pytest.mark.parametrize("value", [None, "true", 1, "yes"])
def test_a_cancelled_flag_that_is_not_true_is_not_completed(alpha, value):
    eid, _ = _armed()
    note = _note("cancel_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _edit(_ledger_path(eid), cancelled=value))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_cancel_of_a_plan_with_no_ledger_is_a_no_op_and_failed(alpha):
    eid, _ = _planned()
    note = _note("cancel_experiment", {"experiment_id": eid})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_cancel")


def test_a_cancel_of_a_plan_that_is_not_there_is_not_completed(alpha):
    note = _note("cancel_experiment", {"experiment_id": OTHER_ID})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_ledger_that_vanished_in_a_cancel_is_uncertain(alpha):
    eid, _ = _armed()
    note = _note("cancel_experiment", {"experiment_id": eid})
    got = _verdict(note, _ledger_path(eid).unlink)
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_two_case_cancel_must_cancel_every_receipt(alpha):
    eid, ledger = _arm_pair()
    note = _note("cancel_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _edit(_ledger_path(eid), cancelled=True))
    assert _got(got) == ("partial", "not_as_requested")
    for receipts in (
        {"c1": {"cancelled": True}, "c2": {"cancelled": False}},
        {"c1": 5},
    ):
        _edit(_ledger_path(eid), cancelled=True, cases=receipts)
        assert _got(outcomes.project_write(note)) == ("partial", "not_as_requested")
    _edit(
        _ledger_path(eid),
        cancelled=True,
        cases={"c1": {"cancelled": True}, "c2": {"cancelled": True}},
    )
    assert _got(outcomes.project_write(note)) == ("completed", None)


@pytest.mark.parametrize(
    "field",
    ["experiment_id", "project_id", "owner_id", "plan_sha256", "preflight_sha256"],
)
def test_a_cancelled_ledger_of_another_identity_is_not_completed(alpha, field):
    eid, _ = _armed()
    note = _note("cancel_experiment", {"experiment_id": eid})
    got = _verdict(
        note, lambda: _edit(_ledger_path(eid), cancelled=True, **{field: OTHER_ID})
    )
    assert _got(got) == ("uncertain", "not_as_requested")


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_ledger_cannot_be_cancelled_as_far_as_the_read_goes(alpha, kind):
    eid, _ = _armed()
    note = _note("cancel_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _poison(_ledger_path(eid), kind))
    assert _got(got) == ("uncertain", "readback_failed")


def test_the_cancelled_ledger_of_a_look_alike_is_not_this_ones(alpha):
    eid, _ = _armed("e1")
    eid2, _ = _armed("e2")
    note = _note("cancel_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _edit(_ledger_path(eid2), cancelled=True))
    assert _got(got) == ("failed", "not_as_requested")


def test_a_raising_experiment_call_is_failed_only_when_nothing_changed(alpha):
    eid, _ = _armed()
    note = _note("cancel_experiment", {"experiment_id": eid})
    assert ps.project_raised(note) == {"outcome": "failed", "reason": None}
    _edit(_ledger_path(eid), cancelled=True)
    assert _got(ps.project_raised(note)) == ("uncertain", "changed_before_error")


# ── campaigns ────────────────────────────────────────────────────────────────


def _start(objective="Hit LOLE", budget=None):
    args = {"objective": objective}
    if budget is not None:
        args["budget_solves"] = budget
    return args


def _seed(**more):
    """A campaign put straight into the active context."""
    ctx = PyPSAService.get_active_context()
    found = campaign._Campaign(
        objective=more.pop("objective", "Hit LOLE"),
        budget_solves=more.pop("budget_solves", 30),
        started_at=more.pop("started_at", 1000.0),
    )
    for key, value in more.items():
        setattr(found, key, value)
    campaign._put(ctx, found)
    return found


def test_a_started_campaign_is_completed(alpha):
    got = _go("start_campaign", _start())
    assert _got(got) == ("completed", None)
    assert got["check"] == "process_local"


def test_a_started_campaign_with_a_budget_is_completed(alpha):
    assert _got(_go("start_campaign", _start(" Hit LOLE ", 7))) == ("completed", None)
    campaign.reset()
    assert _got(_go("start_campaign", _start("x", "9"))) == ("completed", None)
    campaign.reset()
    assert _got(_go("start_campaign", _start("x", 120))) == ("completed", None)
    campaign.reset()
    assert _got(_go("start_campaign", _start("x" * 500, 1))) == ("completed", None)


def test_a_start_that_left_no_campaign_reads_uncertain_and_process_local(alpha):
    note = _note("start_campaign", _start())
    got = outcomes.project_write(note)
    assert _got(got) == ("uncertain", "readback_failed")
    assert got["check"] == "process_local"


@pytest.mark.parametrize(
    "more",
    [
        {"objective": "Other"},
        {"budget_solves": 31},
        {"spent_solves": 1},
        {"entries": [{"study": "mc"}]},
    ],
    ids=lambda m: next(iter(m)),
)
def test_a_campaign_that_is_not_the_requested_one_is_partial(alpha, more):
    note = _note("start_campaign", _start())
    got = _verdict(note, lambda: _seed(**more))
    assert _got(got) == ("partial", "not_as_requested")
    assert got["check"] == "process_local"


def test_the_budget_of_a_start_defaults_to_the_campaigns_own(alpha):
    note = _note("start_campaign", _start())
    assert note["want"]["budget"] == campaign.DEFAULT_BUDGET_SOLVES


def test_a_start_that_left_the_old_campaign_in_place_is_not_completed(alpha):
    _seed()
    note = _note("start_campaign", _start())
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    got = _verdict(note, lambda: _seed(started_at=2000.0))
    assert _got(got) == ("completed", None)


def test_a_start_in_another_projects_context_reads_uncertain(alpha):
    note = _note("start_campaign", _start())
    _seed()
    ctx = PyPSAService.get_active_context()
    old = ctx.project_uuid
    ctx.project_uuid = OTHER_ID
    try:
        got = outcomes.project_write(note)
    finally:
        ctx.project_uuid = old
    assert _got(got) == ("uncertain", "readback_failed")


@pytest.mark.parametrize(
    "bad",
    [
        {"objective": 5},
        {"objective": None},
        {"objective": ""},
        {"objective": "   "},
        {"objective": "x" * 501},
        {"budget_solves": 0},
        {"budget_solves": 121},
        {"budget_solves": -1},
        {"budget_solves": "many"},
        {"budget_solves": [1]},
    ],
    ids=lambda b: next(iter(b)) + "-" + repr(next(iter(b.values())))[:6],
)
def test_a_start_campaign_request_the_store_would_refuse_is_never_completed(alpha, bad):
    args = {"objective": "Hit LOLE", "budget_solves": 5, **bad}
    note = ps.note("start_campaign", args)
    assert note["refused"] is True
    got = ps.project(note)
    assert _got(got) == ("failed", "not_as_requested")
    assert got["check"] == "process_local"
    # the campaign a missing guard would have matched
    _seed(
        objective=str(bad.get("objective", "Hit LOLE")).strip(),
        budget_solves=bad["budget_solves"]
        if isinstance(bad.get("budget_solves"), int)
        else 5,
    )
    assert _got(ps.project(note)) == ("failed", "not_as_requested")


def test_a_raising_start_campaign_is_failed_only_when_nothing_changed(alpha):
    note = _note("start_campaign", _start())
    got = ps.project_raised(note)
    assert got == {"outcome": "failed", "reason": None, "check": "process_local"}
    _seed()
    assert _got(ps.project_raised(note)) == ("uncertain", "changed_before_error")


def test_an_ended_campaign_is_completed(alpha):
    _seed()
    got = _go("end_campaign", {})
    assert _got(got) == ("completed", None)
    assert got["check"] == "process_local"
    _seed()
    assert _got(_go("end_campaign", {"note": "done"})) == ("completed", None)


def test_an_end_that_left_the_campaign_open_is_not_completed(alpha):
    _seed()
    note = _note("end_campaign", {})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_an_end_with_no_campaign_is_a_no_op_and_failed(alpha):
    note = _note("end_campaign", {})
    got = outcomes.project_write(note)
    assert _got(got) == ("failed", "already_ended")
    assert got["check"] == "process_local"


def test_a_campaign_started_during_an_end_with_none_before_is_uncertain(alpha):
    note = _note("end_campaign", {})
    assert _got(_verdict(note, _seed)) == ("uncertain", "not_as_requested")


def test_another_campaign_in_place_of_the_ended_one_is_uncertain(alpha):
    _seed()
    note = _note("end_campaign", {})
    assert _got(_verdict(note, lambda: _seed(started_at=5.0))) == (
        "uncertain",
        "not_as_requested",
    )


def test_an_end_in_another_projects_context_reads_uncertain(alpha):
    _seed()
    note = _note("end_campaign", {})
    campaign.reset()
    ctx = PyPSAService.get_active_context()
    old = ctx.project_uuid
    ctx.project_uuid = OTHER_ID
    try:
        got = outcomes.project_write(note)
    finally:
        ctx.project_uuid = old
    assert _got(got) == ("uncertain", "readback_failed")


def test_a_raising_end_campaign_reads_by_whether_the_campaign_moved(alpha):
    _seed()
    note = _note("end_campaign", {})
    assert ps.project_raised(note)["outcome"] == "failed"
    campaign.reset()
    got = ps.project_raised(note)
    assert _got(got) == ("uncertain", "changed_before_error")
    assert got["check"] == "process_local"


# ── the lock ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "tool,args,lock",
    [
        ("start_task", _task_args(), lambda: assistant_tasks._LOCK),
        ("start_experiment", _exp_args(), lambda: ex._LOCK),
        (
            "start_campaign",
            _start(),
            lambda: PyPSAService.get_active_context().solver_state_lock,
        ),
    ],
)
def test_a_busy_store_lock_reads_uncertain_after_a_bounded_wait(
    alpha, monkeypatch, tool, args, lock
):
    monkeypatch.setattr(campus_file_readback, "_LOCK_WAIT_S", 0.05)
    note = _note(tool, args)
    held, release = threading.Event(), threading.Event()
    target = lock()

    def hold():
        with target:
            held.set()
            release.wait(10)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(10)
    try:
        assert ps.read(note) == {"error": "readback_failed"}
        assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")
        assert ps.note(tool, args) == {"tool": tool, "error": True}
    finally:
        release.set()
        thread.join()


def test_the_locks_are_released_after_a_read(alpha):
    note = _note("start_task", _task_args())
    ps.read(note)
    assert assistant_tasks._LOCK.acquire(timeout=0.1)
    assistant_tasks._LOCK.release()
    campaign_note = _note("start_campaign", _start())
    ps.read(campaign_note)
    ctx = PyPSAService.get_active_context()
    assert ctx.solver_state_lock.acquire(timeout=0.1)
    ctx.solver_state_lock.release()


# ── the loop's own sequence ──────────────────────────────────────────────────


def test_the_loop_blocks_carry_the_verdict_with_its_version(alpha):
    note = outcomes.note_write("start_task", _task_args())
    assert note["tool"] == "start_task"
    chat_tools.start_task(**_task_args())
    block = outcomes.project_write(note)
    assert block["version"] == outcomes.VERSION and block["outcome"] == "completed"
    raised = outcomes.project_raised(note)
    assert raised["version"] == outcomes.VERSION


@pytest.mark.parametrize(
    "tool", ["prepare_experiment", "advance_experiment", "cancel_experiment"]
)
@pytest.mark.parametrize("cases", [None, "x"])
def test_a_plan_whose_cases_are_not_a_list_is_not_completed(alpha, tool, cases):
    eid, path = _armed()
    note = _note(tool, {"experiment_id": eid})
    got = _verdict(note, lambda: _edit(path, cases=cases))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_malformed_index_is_marked_unreadable_by_the_read_itself(alpha):
    note = _note("start_experiment", _exp_args())
    _planned()
    for index in ({"by_request": [], "order": []}, {"by_request": {}, "order": {}}):
        _json(_exp_paths()[2], index)
        assert ps.read(note)["state"]["index"] == ("bad",)


def test_a_ledger_and_plan_that_both_lack_a_digest_do_not_match(alpha):
    eid, path = _planned()
    note = _note("advance_experiment", {"experiment_id": eid})

    def go():
        _arm_by_hand(eid, path)
        record = _json(path)
        record.pop("plan_sha256")
        _json(path, record)
        _edit(_ledger_path(eid), plan_sha256=None)

    assert _got(_verdict(note, go)) == ("uncertain", "not_as_requested")


def test_a_plan_whose_step_args_gained_a_key_is_not_the_requested_one(alpha):
    args = {**_task_args(), "steps": [{**STEP, "args": {"format": 1}}]}
    note = _note("start_task", args)

    def go():
        chat_tools.start_task(**args)
        data = _json(_task_path()[0])
        data["steps"][0]["args"] = {"format": 1, "extra": 2}
        _json(_task_path()[0], data)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def test_a_context_with_no_loaded_project_is_refused_even_with_an_id(
    alpha, monkeypatch
):
    real = PyPSAService.get_active_context()

    class Unloaded:
        loaded_project = False
        project_uuid = real.project_uuid

    monkeypatch.setattr(ps, "_context", lambda tool: Unloaded())
    assert ps.note("start_task", _task_args())["refused"] is True


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_index_is_marked_by_the_read_not_by_a_failure(
    alpha, kind, caplog
):
    note = _note("start_experiment", _exp_args())
    _poison(_exp_paths()[2], kind)
    with caplog.at_level(logging.WARNING, logger=ps.logger.name):
        read = ps.read(note)
    assert read["state"]["index"] == ("bad",)
    assert not caplog.records


def test_a_preflight_with_no_digest_on_a_plan_with_none_is_partial(alpha):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})

    def go():
        preflight = _prepare_by_hand(path)
        preflight["plan_sha256"] = None
        record = _json(path)
        record.pop("plan_sha256")
        record["preflight"] = preflight
        _json(path, record)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def test_a_preflight_with_an_extra_non_object_check_is_partial(alpha):
    eid, path = _planned()
    note = _note("prepare_experiment", {"experiment_id": eid})

    def go():
        preflight = _prepare_by_hand(path)
        preflight["case_checks"].append(5)
        _edit(path, preflight=preflight)

    assert _got(_verdict(note, go)) == ("partial", "not_as_requested")


def test_a_prepare_with_an_earlier_stamp_than_before_is_still_a_new_store(alpha):
    eid, path = _planned()
    _prepare_by_hand(path, "2026-03-01T00:00:00+00:00")
    note = _note("prepare_experiment", {"experiment_id": eid})
    got = _verdict(note, lambda: _prepare_by_hand(path, "2026-01-01T00:00:00+00:00"))
    assert _got(got) == ("completed", None)


def test_a_start_that_left_no_campaign_is_read_without_a_failure(alpha, caplog):
    note = _note("start_campaign", _start())
    with caplog.at_level(logging.WARNING, logger=ps.logger.name):
        got = outcomes.project_write(note)
    assert _got(got) == ("uncertain", "readback_failed")
    assert not caplog.records


@pytest.mark.parametrize("kind", BAD_FILES)
def test_an_unreadable_store_is_judged_without_a_failure_inside_the_verdict(
    alpha, kind, caplog
):
    path, tid = _started()
    eid, plan = _planned()
    notes = [
        (_note("cancel_task", {"task_id": tid}), path),
        (_note("start_experiment", _exp_args("e1")), plan),
        (_note("prepare_experiment", {"experiment_id": eid}), plan),
    ]
    for note, target in notes:
        _poison(target, kind)
        with caplog.at_level(logging.WARNING, logger=ps.logger.name):
            got = outcomes.project_write(note)
        assert _got(got) == ("uncertain", "readback_failed")
    assert not caplog.records
