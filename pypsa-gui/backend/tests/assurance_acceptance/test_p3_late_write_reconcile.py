"""A plan-step write reconciled by its late return or a re-read never
completes past its own read-back (assistant assurance issue 45; test matrix
A3.6).

Issue 11 S4 settles a tasked write from `outcomes.project_write`. These tests
cover the two later paths that used to complete such a step from the edit
card's rows alone: the timed-out worker's late return
(`assistant_tasks._late_receipt`) and the confirmed re-read
(`assistant_tasks._native_evidence` -> `edit_card.reread`).
"""

from __future__ import annotations

import threading
import uuid

import pytest
from fastapi import HTTPException

from services import assistant_tasks as tasks
from services import chat_service, chat_tools
from tests.assurance_acceptance.test_p3_raise_and_extra import (
    UPDATE,
    _net,
    _set_bus_v_nom,
)
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

WRITE = "bulk_update_components"


@pytest.fixture
def session(baseline):  # noqa: F811 — the imported fixture
    value = chat_service.ChatSession()
    chat_tools.set_chat_session(value)
    yield value
    chat_tools.set_chat_session(None)


def _plan(request_id):
    return chat_tools.start_task(
        title="Edit",
        request_id=request_id,
        steps=[{"id": "edit", "tool": WRITE, "args": UPDATE}],
    )


def _call(session, monkeypatch):
    """One tasked call through the real dispatch seam; the user approves."""
    from harness.loop import dispatch_tool_call

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    frames = []
    for event, data in dispatch_tool_call(
        session, {"id": uuid.uuid4().hex, "name": WRITE, "input": UPDATE}, [], guided=True
    ):
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
        frames.append((event, data))
    return frames


@pytest.fixture
def slow(monkeypatch):
    """The real write, blocked until released so the call times out and its
    worker lands late; `extra` adds an effect the call did not name."""
    from harness import budget as harness_budget

    release = threading.Event()
    late: dict = {}
    real = chat_tools.DISPATCHERS[WRITE]

    def handler(**kw):
        release.wait(10)
        if "raise" in late:
            raise late["raise"]
        out = real(**kw)
        if late.get("extra"):
            _set_bus_v_nom()
        return out

    monkeypatch.setitem(chat_tools.DISPATCHERS, WRITE, handler)
    monkeypatch.setattr(harness_budget, "PER_TOOL_TIMEOUT_SECONDS", 0.2)
    try:
        yield release, late
    finally:
        release.set()


def _time_out_and_land(session, monkeypatch, release, task_id):
    """Time the tasked write out, then let its worker land and wait (no
    sleep) until the harness's own done-callback has run."""
    frames = _call(session, monkeypatch)
    errors = [d for e, d in frames if e == "tool_error"]
    assert errors and errors[0]["error_kind"] == "tool_timeout", frames
    _, stored = tasks._read(task_id)
    step = stored["steps"][0]
    assert step["status"] == "uncertain"
    with tasks._LOCK:
        future = tasks._WORKERS[(task_id, step["id"], step["attempt_id"])]
    landed = threading.Event()
    future.add_done_callback(lambda _: landed.set())  # runs after the harness's
    release.set()
    assert landed.wait(10)
    _, stored = tasks._read(task_id)
    return stored["steps"][0]


def _refusal(task_id):
    with pytest.raises(HTTPException) as refused:
        chat_tools.resolve_task_step(task_id, "completed", {"ok": True})
    return refused.value.detail


# ── Late worker ──────────────────────────────────────────────────────────────


def test_a_late_return_with_an_extra_edit_stores_no_receipt(session, monkeypatch, slow):
    """`_late_receipt` with the write's own read-back: the late worker also
    edited Bus B1, so its return reads partial/extra_edits and leaves no
    receipt; a confirmed `resolve_task_step(completed)` is refused."""
    release, late = slow
    late["extra"] = True
    task = _plan("aa45-late-extra")
    step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert _net().buses.at["B1", "v_nom"] == 220.0  # the late write did land
    assert "late_receipt" not in step
    assert _refusal(task["task_id"])["error_kind"] == "task_resolution_unverifiable"


def test_a_clean_late_return_still_resolves(session, monkeypatch, slow):
    """The control: the same late write with no extra edit reads completed,
    stores its receipt, and the confirmed reconcile completes the step."""
    release, _ = slow
    task = _plan("aa45-late-clean")
    step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert "late_receipt" in step
    chat_tools.resolve_task_step(task["task_id"], "completed", {})
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "completed"


def test_a_late_read_back_that_raises_stores_no_receipt(session, monkeypatch, slow):
    """An unreadable late write is no evidence: the step stays uncertain."""
    from harness import outcomes

    release, _ = slow
    task = _plan("aa45-late-unreadable")

    def broken(*a, **k):
        raise RuntimeError("read failed")

    monkeypatch.setattr(outcomes, "project_write", broken)
    step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert "late_receipt" not in step
    assert step["status"] == "uncertain"


def test_the_late_notes_watch_is_released_once(session, monkeypatch, slow):
    """The timed-out write's note is released by the late read, exactly once,
    on a return and on a raise alike."""
    from harness import outcomes

    released = []
    real = outcomes.release_note
    monkeypatch.setattr(outcomes, "release_note", lambda note: (released.append(note), real(note)))
    release, late = slow
    task = _plan("aa45-release")
    _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert len(released) == 1


def test_a_late_raise_releases_the_note_and_stores_nothing(session, monkeypatch, slow):
    from harness import outcomes

    released = []
    real = outcomes.release_note
    monkeypatch.setattr(outcomes, "release_note", lambda note: (released.append(note), real(note)))
    release, late = slow
    late["raise"] = RuntimeError("late failure")
    task = _plan("aa45-raise")
    step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert len(released) == 1
    assert "late_receipt" not in step


def test_a_write_tool_late_return_with_no_read_back_stores_no_receipt(session):
    """`_late_receipt` called with no write block (no reader was registered)
    for a tool the write read-back covers stores nothing: fail closed."""
    task = _plan("aa45-no-block")
    with tasks._LOCK:
        path, stored = tasks._read(task["task_id"])
        step = stored["steps"][0]
        step.update(status="uncertain", attempt_id="a1")
        tasks._save(path, stored)
    tasks._late_receipt(path, (task["task_id"], "edit", "a1"), {"updated": 1}, None)
    _, stored = tasks._read(task["task_id"])
    assert "late_receipt" not in stored["steps"][0]


def test_the_late_read_runs_outside_the_task_lock(session, monkeypatch, slow):
    """The read-back takes the network lock, so it never runs while the
    callback holds `assistant_tasks._LOCK`."""
    from harness import outcomes

    held = []
    real = outcomes.project_write

    def spy(*a, **k):
        acquired = tasks._LOCK.acquire(blocking=False)
        held.append(not acquired)
        if acquired:
            tasks._LOCK.release()
        return real(*a, **k)

    monkeypatch.setattr(outcomes, "project_write", spy)
    release, _ = slow
    task = _plan("aa45-lock")
    _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert held == [False]


# ── Re-read ──────────────────────────────────────────────────────────────────


def _uncertain_with(session, monkeypatch, block_extra):
    """A tasked write whose edit card's rows read back; with `block_extra` its
    own read-back also found Bus B1 changed (partial/extra_edits)."""
    from tests.assurance_acceptance.test_p3_raise_and_extra import _wrap

    if block_extra:
        _wrap(monkeypatch, WRITE, after=_set_bus_v_nom)
    task = _plan(f"aa45-reread-{block_extra}")
    _call(session, monkeypatch)
    _, stored = tasks._read(task["task_id"])
    return task, stored["steps"][0]


def test_a_reread_never_completes_a_step_whose_write_had_extra_edits(session, monkeypatch):
    """`_native_evidence`: the card's rows still read right, but the step's
    write changed a path it did not name; the confirmed reconcile is refused
    and the refusal names that path for the user."""
    task, step = _uncertain_with(session, monkeypatch, True)
    assert step["status"] == "uncertain"
    assert isinstance(step.get("receipt"), dict)
    detail = _refusal(task["task_id"])
    assert detail["error_kind"] == "task_resolution_unverifiable"
    assert "/Bus/B1/v_nom" in detail["message"]
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "uncertain"


def test_a_partial_write_with_no_extra_paths_still_rereads(session, monkeypatch):
    """The control: a step left uncertain with rows not done (no extra path)
    completes once its rows read back."""
    from harness import edit_card

    task = _plan("aa45-reread-partial")
    _call(session, monkeypatch)
    _, stored = tasks._read(task["task_id"])
    receipt = stored["steps"][0]["result"]["_edit_receipt"]
    with tasks._LOCK:
        path, stored = tasks._read(task["task_id"])
        stored["steps"][0].update(
            status="uncertain",
            receipt=receipt,
            write_outcome={"outcome": "partial", "reason": "not_done", "paths_extra": []},
        )
        stored["status"] = "needs_review"
        tasks._save(path, stored)
    assert edit_card.reread(WRITE, UPDATE, receipt) is not None
    chat_tools.resolve_task_step(task["task_id"], "completed", {})
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "completed"


def test_a_retry_clears_the_write_outcome(session, monkeypatch):
    task, _ = _uncertain_with(session, monkeypatch, True)
    chat_tools.resolve_task_step(task["task_id"], "retry")
    _, stored = tasks._read(task["task_id"])
    assert "write_outcome" not in stored["steps"][0]
