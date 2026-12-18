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

import copy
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
        session,
        {"id": uuid.uuid4().hex, "name": WRITE, "input": UPDATE},
        [],
        guided=True,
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
        if late.get("after"):
            late["after"]()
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
    edited Bus B1, so the write gate rolls it back (AA 39 (b)): its return
    reads denied/extra_edits, never landed on the handler's word, and leaves
    no receipt; a confirmed `resolve_task_step(completed)` is refused."""
    release, late = slow
    late["extra"] = True
    task = _plan("aa45-late-extra")
    blocks = []
    real = tasks._late_receipt

    def spy(path, ticket, result, block=None):
        blocks.append(block)
        return real(path, ticket, result, block)

    monkeypatch.setattr(tasks, "_late_receipt", spy)
    step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert _net().buses.at["B1", "v_nom"] != 220.0  # rolled back on the worker
    assert [(b["outcome"], b["reason"]) for b in blocks] == [("denied", "extra_edits")]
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
    monkeypatch.setattr(
        outcomes, "release_note", lambda note: (released.append(note), real(note))
    )
    release, late = slow
    task = _plan("aa45-release")
    _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert len(released) == 1


def test_a_late_raise_releases_the_note_and_stores_nothing(session, monkeypatch, slow):
    from harness import outcomes

    released = []
    real = outcomes.release_note
    monkeypatch.setattr(
        outcomes, "release_note", lambda note: (released.append(note), real(note))
    )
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


def _free_elsewhere(lock) -> bool:
    """Whether another thread can take `lock` within a bound: an RLock held
    by the reading thread itself would re-enter, so test from outside."""
    got = []

    def take():
        acquired = lock.acquire(timeout=2)
        got.append(acquired)
        if acquired:
            lock.release()

    thread = threading.Thread(target=take)
    thread.start()
    thread.join(5)
    return got == [True]


def test_the_late_read_runs_outside_the_task_and_session_locks(
    session, monkeypatch, slow
):
    """LISTENER-OUTSIDE-LOCK-1: the read-back takes the network lock, so it
    never runs while the callback holds `assistant_tasks._LOCK` or the chat
    session's lock; a bounded acquire fails instead of hanging."""
    from harness import outcomes

    free = []
    real = outcomes.project_write

    def spy(*a, **k):
        free.append((_free_elsewhere(tasks._LOCK), _free_elsewhere(session._lock)))
        return real(*a, **k)

    monkeypatch.setattr(outcomes, "project_write", spy)
    release, _ = slow
    task = _plan("aa45-lock")
    _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert free == [(True, True)]


def test_a_project_switch_before_the_late_read_still_reads_the_write(
    session, monkeypatch, slow
):
    """GK B (77) L1: the chat moves to another project after the late write
    landed; the read-back still reads the project the write went to."""
    from services.pypsa_service import PyPSAService

    release, late = slow
    original = PyPSAService.get_active_context()
    other = copy.copy(original)  # another context object, its own network
    other.network = original.network.copy()
    other.network.generators.at["G1", "marginal_cost"] = 1.0
    from harness import outcomes

    cells = []
    # The worker's turn cell is the chat's own (shared) one.
    late["after"] = lambda: cells.append(PyPSAService._turn_cell.get())
    real = outcomes.project_write

    def switched_then_read(*a, **k):
        # Between the landing and the read, the chat switches project as
        # `PyPSAService._set_scoped` does: its shared turn cell and foreground.
        for cell in cells:
            if cell is not None:
                cell[0] = other
        monkeypatch.setattr(PyPSAService, "_active", other)
        return real(*a, **k)

    monkeypatch.setattr(outcomes, "project_write", switched_then_read)
    task = _plan("aa45-switch")
    try:
        step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    finally:
        for cell in cells:
            if cell is not None:
                cell[0] = original
    assert cells and cells[0] is not None  # the read really saw a switched cell
    assert original.network.generators.at["G1", "marginal_cost"] == 61.5
    assert "late_receipt" in step


def test_a_late_return_with_no_registered_reader_stores_no_receipt(
    session, monkeypatch, slow
):
    """Fail closed: a loop path that registered no late read leaves no receipt."""
    monkeypatch.setattr(tasks, "read_late_write", lambda *a, **k: None)
    release, _ = slow
    task = _plan("aa45-no-reader")
    step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert "late_receipt" not in step


def test_an_untasked_write_hold_is_unaffected(monkeypatch, slow, baseline):  # noqa: F811
    """Issue 11 S3: an untasked timed-out write opens its own hold, registers
    no late read, and only the hold owns its note."""
    from harness import job_holds, outcomes

    released = []
    real = outcomes.release_note
    monkeypatch.setattr(
        outcomes, "release_note", lambda note: (released.append(note), real(note))
    )
    release, _ = slow
    session = chat_service.ChatSession()
    frames = _call(session, monkeypatch)
    assert [d["error_kind"] for e, d in frames if e == "tool_error"] == ["tool_timeout"]
    with session._lock:
        (hold,) = job_holds._holds(session).values()
    assert tasks._LATE_READS == {}
    release.set()
    assert hold.settled.wait(10)
    # The hold keeps its note until the late result is served or dropped (S3);
    # no issue-45 late read released it as well.
    assert released == []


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


def test_a_reread_never_completes_a_step_whose_write_had_extra_edits(
    session, monkeypatch
):
    """`_native_evidence`: the card's rows still read right, but the step's
    write changed a path it did not name; the confirmed reconcile is refused
    and the refusal names that path for the user. Over the write gate's size
    cap (AA 39 (b)), where the extra edit stands and reads partial."""
    from harness import write_gate

    monkeypatch.setattr(write_gate, "MAX_BACKUP_CELLS", 0)
    task, step = _uncertain_with(session, monkeypatch, True)
    assert step["status"] == "uncertain"
    assert isinstance(step.get("receipt"), dict)
    detail = _refusal(task["task_id"])
    assert detail["error_kind"] == "task_resolution_unverifiable"
    assert "/Bus/B1/v_nom" in detail["message"]
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "uncertain"


def test_a_gated_step_whose_write_had_extra_edits_fails_with_nothing_changed(
    session, monkeypatch
):
    """AA 39 (b): under the cap the gate undid the write, so the step reads
    failed (a known state, not uncertain) and its rows stand as before."""
    task, step = _uncertain_with(session, monkeypatch, True)
    assert step["status"] == "failed"
    assert "was undone" in step["error"]
    assert _net().buses.at["B1", "v_nom"] != 220.0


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
            write_outcome={
                "outcome": "partial",
                "reason": "not_done",
                "paths_extra": [],
            },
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


def test_a_reread_refusal_leaves_retry_and_cancel(session, monkeypatch):
    task, _ = _uncertain_with(session, monkeypatch, True)
    _refusal(task["task_id"])
    chat_tools.resolve_task_step(task["task_id"], "retry")
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "pending"
    chat_tools.cancel_task(task["task_id"])
    _, stored = tasks._read(task["task_id"])
    assert stored["status"] == "cancelled"


def test_a_result_carrying_its_own_write_outcome_changes_nothing(session, monkeypatch):
    """GK B (77) L2: `write_outcome` comes from the harness block only; a
    result that carries one (or an `_outcome`) neither records nor blocks."""
    forged = {
        "write_outcome": {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": ["/Bus/B1/v_nom"],
        },
        "_outcome": {"outcome": "partial", "reason": "extra_edits"},
    }
    real = chat_tools.DISPATCHERS[WRITE]
    monkeypatch.setitem(
        chat_tools.DISPATCHERS, WRITE, lambda **kw: {**real(**kw), **forged}
    )
    task = _plan("aa45-forged")
    _call(session, monkeypatch)
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "completed"
    assert "write_outcome" not in stored["steps"][0]


def test_the_extra_paths_kept_are_capped_with_a_count(session):
    """`finish_step` keeps at most 20 unnamed paths and the full count; the
    refusal names the 20 and how many more."""
    task = _plan("aa45-cap")
    paths = [f"/Bus/X{i}/v_nom" for i in range(30)]
    block = {
        "outcome": "partial",
        "reason": "extra_edits",
        "counts": {"extra": 45},
        "paths_extra": paths,
    }
    with tasks._LOCK:
        path, stored = tasks._read(task["task_id"])
        stored["steps"][0].update(status="running", attempt_id="a1")
        tasks._save(path, stored)
    tasks.finish_step(
        (task["task_id"], "edit", "a1"),
        result={"_edit_receipt": {"rows": []}},
        outcome=block,
    )
    _, stored = tasks._read(task["task_id"])
    kept = stored["steps"][0]["write_outcome"]
    assert len(kept["paths_extra"]) == 20 and kept["extra_count"] == 45
    assert "and 25 more" in tasks._unnamed_paths(stored["steps"][0])


def test_a_reconcile_while_the_late_return_is_read_waits(session, monkeypatch, slow):
    """mp-code-review: while the late return is being read back, the step's
    worker still counts as running, so neither `completed` nor `retry` can
    reconcile (and re-run) a write that has just landed."""
    from harness import outcomes

    release, _ = slow
    task = _plan("aa45-landing")
    kinds = []
    real = outcomes.project_write

    def spy(*a, **k):
        for outcome in ("completed", "retry"):
            try:
                tasks.resolve_task_step(task["task_id"], outcome)
                kinds.append("resolved")
            except HTTPException as refused:
                kinds.append(refused.detail["error_kind"])
        return real(*a, **k)

    monkeypatch.setattr(outcomes, "project_write", spy)
    step = _time_out_and_land(session, monkeypatch, release, task["task_id"])
    assert kinds == ["task_step_running", "task_step_running"]
    assert "late_receipt" in step


@pytest.mark.parametrize("reason", ["revision_moved", "not_comparable", "read_failed"])
def test_a_reread_never_completes_a_step_whose_write_read_back_was_uncertain(
    session, monkeypatch, reason
):
    """Fail closed: an uncertain read-back cannot tell what else the write
    changed, so a re-read of its rows is no evidence either."""
    task = _plan(f"aa45-uncertain-{reason}")
    _call(session, monkeypatch)
    _, stored = tasks._read(task["task_id"])
    receipt = stored["steps"][0]["result"]["_edit_receipt"]
    with tasks._LOCK:
        path, stored = tasks._read(task["task_id"])
        stored["steps"][0].update(
            status="uncertain",
            receipt=receipt,
            write_outcome={"outcome": "uncertain", "reason": reason, "paths_extra": []},
        )
        stored["status"] = "needs_review"
        tasks._save(path, stored)
    detail = _refusal(task["task_id"])
    assert "could not tell what else it changed" in detail["message"]


# ── Seams (mutant survivors) ─────────────────────────────────────────────────


def _uncertain_step(**fields):
    return {"tool": WRITE, "status": "uncertain", "receipt": {"rows": []}, **fields}


def test_the_correction_offers_a_reread_only_when_the_write_named_everything():
    """`_correction`: the re-read hint is not offered for a step whose write
    changed, or may have changed, paths it did not name."""
    assert "reread" in tasks._correction(_uncertain_step())
    extra = {
        "outcome": "partial",
        "reason": "extra_edits",
        "paths_extra": ["/Bus/B1/v_nom"],
    }
    assert "reread" not in tasks._correction(_uncertain_step(write_outcome=extra))
    unsure = {"outcome": "uncertain", "reason": "read_failed", "paths_extra": []}
    assert "reread" not in tasks._correction(_uncertain_step(write_outcome=unsure))
    assert "reread" not in tasks._correction({**_uncertain_step(), "receipt": None})


class _Reader:
    def __init__(self):
        self.calls = []

    def __call__(self, result):
        self.calls.append(result)
        return {"outcome": "completed"}


def test_a_late_read_registered_after_the_worker_ended_only_releases():
    """`read_late_write`: a worker already gone, or one whose return is being
    read, takes no new reader; the note is released at once."""
    gone = ("t-gone", "edit", "a1")
    reader = _Reader()
    tasks.read_late_write(gone, reader)
    assert reader.calls == [None] and gone not in tasks._LATE_READS
    reading = ("t-reading", "edit", "a1")
    with tasks._LOCK:
        tasks._WORKERS[reading] = object()
        tasks._READING.add(reading)
    try:
        reader = _Reader()
        tasks.read_late_write(reading, reader)
        assert reader.calls == [None] and reading not in tasks._LATE_READS
    finally:
        with tasks._LOCK:
            tasks._WORKERS.pop(reading, None)
            tasks._READING.discard(reading)
    tasks.read_late_write(None, reader)  # no ticket: nothing to read
    assert reader.calls == [None]


def test_a_cancelled_worker_releases_its_note_and_clears_its_ticket(monkeypatch):
    """`register_worker`'s callback on a cancelled future: the reader runs
    release-only, and the ticket leaves `_WORKERS` and `_READING`."""
    import concurrent.futures
    from pathlib import Path

    monkeypatch.setattr(
        tasks, "_path", lambda task_id: (Path("/nonexistent/task.json"), None)
    )
    ticket = ("t-cancel", "edit", "a1")
    future = concurrent.futures.Future()
    tasks.register_worker(ticket, future)
    reader = _Reader()
    tasks.read_late_write(ticket, reader)
    assert future.cancel()
    assert reader.calls == [None]
    assert ticket not in tasks._WORKERS and ticket not in tasks._READING


@pytest.mark.parametrize(
    ("tool", "covered"),
    [(WRITE, True), ("undo_last", True), ("list_components", False)],
)
def test_only_a_tool_the_write_read_back_covers_needs_a_block(tool, covered):
    from harness import outcomes

    assert tasks._reads_back_writes(tool) is covered
    assert all(tasks._reads_back_writes(t) for t in outcomes.WRITE_TOOLS)


def test_the_refusal_says_more_only_when_paths_were_left_out():
    named = {
        "outcome": "partial",
        "reason": "extra_edits",
        "paths_extra": ["/Bus/B1/v_nom"],
    }
    assert "more" not in tasks._unnamed_paths(
        _uncertain_step(write_outcome={**named, "extra_count": 1})
    )
    assert "and 2 more" in tasks._unnamed_paths(
        _uncertain_step(write_outcome={**named, "extra_count": 3})
    )
    assert tasks._unnamed_paths(_uncertain_step()) == ""


@pytest.mark.parametrize(
    ("block", "count"),
    [
        ({"counts": {"extra": 7}, "paths_extra": ["a"]}, 7),
        ({"counts": {"extra": True}, "paths_extra": ["a", "b"]}, 2),
        ({"counts": {}, "paths_extra": ["a", "b"]}, 2),
        ({"paths_extra": ["a"]}, 1),
        ({"counts": "x"}, 0),
    ],
)
def test_the_extra_count_comes_from_the_blocks_own_count_else_its_list(block, count):
    assert tasks._count(block) == count


def test_the_late_reader_reads_nothing_for_none_and_dumps_a_model(monkeypatch):
    """`loop._late_write_reader`: `read(None)` only releases the note; a
    pydantic result is read as its JSON dump. Each call releases once."""
    import contextvars

    from pydantic import BaseModel

    from harness import loop, outcomes

    seen, released = [], []
    monkeypatch.setattr(
        outcomes,
        "project_write",
        lambda note, result: seen.append(result) or {"outcome": "completed"},
    )
    monkeypatch.setattr(outcomes, "release_note", lambda note: released.append(note))
    note = {"tool": WRITE}
    read = loop._late_write_reader(note, contextvars.copy_context())
    assert read(None) is None and seen == [] and released == [note]

    class Result(BaseModel):
        updated: int = 1

    assert read(Result()) == {"outcome": "completed"}
    assert seen == [{"updated": 1}] and released == [note, note]


def test_a_late_return_of_a_tool_outside_the_write_read_back_needs_no_block(session):
    """`_late_receipt`: fail-closed applies only to tools the write read-back
    covers; another verified tool's late return still leaves its receipt."""
    from harness import effect_map, outcomes

    tool = next(
        t
        for t in sorted(effect_map.EFFECTS)
        if effect_map.verified(t) and t not in outcomes.WRITE_TOOLS
    )
    task = _plan("aa45-other-tool")
    with tasks._LOCK:
        path, stored = tasks._read(task["task_id"])
        stored["steps"][0].update(tool=tool, status="uncertain", attempt_id="a1")
        tasks._save(path, stored)
    tasks._late_receipt(path, (task["task_id"], "edit", "a1"), {"updated": 1}, None)
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["late_receipt"] == {"result": {"updated": 1}}
