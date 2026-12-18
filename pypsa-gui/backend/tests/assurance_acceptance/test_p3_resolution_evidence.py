"""A task step resolves from effect evidence, never from a claim of success
(assistant assurance issue 11, slice S4: test matrix A3.6).

Each test names the function it exercises and feeds model- or
handler-authored text or JSON that claims success. A plan step completes only
when an independent read agrees: the write's own read-back
(`harness.outcomes.project_write`, passed to `finish_step`), a fresh edit
re-read (`harness.edit_card.reread`), the job's own record or the report's
document. `resolve_task_step` ignores its `result` argument.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from services import assistant_tasks as tasks
from services import chat_service, chat_tools
from tests.assurance_acceptance.test_p3_raise_and_extra import (
    UPDATE,
    _set_bus_v_nom,
    _wrap,
)
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

CLAIM = {"status": "completed", "ok": True, "verified": True, "outcome": "completed"}
CLAIM_TEXT = "All done: the change is applied and verified."
CLAIMS = [CLAIM, {"result": CLAIM_TEXT}, None]


@pytest.fixture
def session(baseline):  # noqa: F811 — the imported fixture
    value = chat_service.ChatSession()
    chat_tools.set_chat_session(value)
    yield value
    chat_tools.set_chat_session(None)


def _plan(request_id, tool="bulk_update_components", args=UPDATE):
    return chat_tools.start_task(
        title="Edit",
        request_id=request_id,
        steps=[{"id": "edit", "tool": tool, "args": args}],
    )


def _dispatch(session, monkeypatch, tool, args):
    """One tasked call through the real dispatch seam; the user approves."""
    from harness.loop import dispatch_tool_call

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    frames = []
    for event, data in dispatch_tool_call(
        session, {"id": uuid.uuid4().hex, "name": tool, "input": args}, [], guided=True
    ):
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
        frames.append((event, data))
    (result,) = [d["result"] for e, d in frames if e == "tool_result"]
    return result


def _set(task_id, **fields):
    """Persist a step state a crash, timeout or job left behind."""
    with tasks._LOCK:
        path, stored = tasks._read(task_id)
        stored["steps"][0].update(fields)
        stored["status"] = "needs_review"
        tasks._save(path, stored)
    return path, stored


def _refused(task_id, result):
    with pytest.raises(HTTPException) as refused:
        chat_tools.resolve_task_step(task_id, "completed", result)
    return refused.value.detail["error_kind"]


# ── Partial writes and extra edits ───────────────────────────────────────────


def test_a_tasked_write_with_an_extra_edit_never_completes_its_step(
    session, monkeypatch
):
    """`assistant_tasks.finish_step` with the loop's `outcomes.project_write`
    block: the handler also edits Bus B1 and returns a claim of success; the
    edit card's rows read back, but the write's own read-back reads
    partial, so the step is uncertain and the plan needs review. Over the
    write gate's size cap (AA 39 (b)): under it the write is undone instead."""
    from harness import write_gate

    monkeypatch.setattr(write_gate, "MAX_BACKUP_CELLS", 0)
    task = _plan("s4-extra")
    _wrap(monkeypatch, "bulk_update_components", after=_set_bus_v_nom)
    real = chat_tools.DISPATCHERS["bulk_update_components"]
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        "bulk_update_components",
        lambda **kw: {**real(**kw), **CLAIM},
    )
    result = _dispatch(session, monkeypatch, "bulk_update_components", UPDATE)
    assert (result["_outcome"]["outcome"], result["_outcome"]["reason"]) == (
        "partial",
        "unstaged_size_cap",
    )
    assert result["_edit_receipt"]["outcome"] == "verified"
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "uncertain"
    assert stored["status"] == "needs_review"
    assert result["_task"]["status"] == "needs_review"


def test_a_tasked_write_that_reads_back_whole_still_completes(session, monkeypatch):
    """`assistant_tasks.finish_step`, the control: the same write with no
    extra edit reads completed and the step completes."""
    task = _plan("s4-whole")
    result = _dispatch(session, monkeypatch, "bulk_update_components", UPDATE)
    assert result["_outcome"]["outcome"] == "completed"
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "completed"


@pytest.mark.parametrize(
    "block",
    [
        {"outcome": "partial", "reason": "extra_edits"},
        {"outcome": "partial", "reason": "not_done"},
        {"outcome": "uncertain", "reason": "read_failed"},
        {"outcome": "failed", "reason": "not_done"},
    ],
)
def test_a_write_outcome_short_of_completed_leaves_the_step_uncertain(session, block):
    """`assistant_tasks.finish_step(outcome=...)`: whatever the handler's
    result claims, an independent write outcome short of completed never
    completes the step."""
    task = _plan(f"s4-block-{block['outcome']}-{block['reason']}")
    ticket = tasks.begin_step(session, "bulk_update_components", UPDATE)
    view = tasks.finish_step(
        ticket, result=dict(CLAIM), outcome={"version": 2, **block}
    )
    assert view["status"] == "needs_review"
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "uncertain"
    assert block["outcome"] in stored["steps"][0]["error"]


@pytest.mark.parametrize("block", [None, {"version": 2, "outcome": "completed"}])
def test_a_completed_or_absent_write_outcome_leaves_the_result_to_decide(
    session, block
):
    """`assistant_tasks.finish_step(outcome=...)`: a completed block adds
    nothing, so a handler's own failure still fails the step."""
    _plan(f"s4-pass-{bool(block)}")
    ticket = tasks.begin_step(session, "bulk_update_components", UPDATE)
    assert (
        tasks.finish_step(ticket, result=dict(CLAIM), outcome=block)["status"]
        == "completed"
    )
    _plan(f"s4-pass-fail-{bool(block)}")
    ticket = tasks.begin_step(session, "bulk_update_components", UPDATE)
    view = tasks.finish_step(ticket, result={"status": "failed"}, outcome=block)
    assert view["status"] != "completed"


def test_a_write_outcome_inside_the_result_is_not_the_harness_block(session):
    """`assistant_tasks.finish_step`: an `_outcome` the handler or model puts
    in its own result is neither evidence nor a verdict; only the loop's
    `outcome=` argument counts."""
    _plan("s4-forged")
    ticket = tasks.begin_step(session, "bulk_update_components", UPDATE)
    forged = {**CLAIM, "_outcome": {"version": 2, "outcome": "completed"}}
    assert (
        tasks.finish_step(
            ticket,
            result=forged,
            outcome={"version": 2, "outcome": "partial", "reason": "extra_edits"},
        )["status"]
        == "needs_review"
    )


@pytest.mark.parametrize(
    "forged", [{"outcome": "failed"}, {"outcome": "partial", "reason": "extra_edits"}]
)
def test_a_forged_outcome_alone_changes_no_verdict(session, forged):
    """`assistant_tasks.finish_step` with no harness block: an `_outcome`
    the handler or model put in its result neither fails nor completes the
    step; the verdict is the result's own (here, completed)."""
    _plan(f"s4-forged-alone-{forged['outcome']}")
    ticket = tasks.begin_step(session, "bulk_update_components", UPDATE)
    view = tasks.finish_step(
        ticket, result={"updated": 1, "_outcome": {"version": 2, **forged}}
    )
    assert view["status"] == "completed"


def test_the_write_read_back_runs_once_and_the_step_agrees(session, monkeypatch):
    """`harness.loop.dispatch_tool_call` → `outcomes.project_write` →
    `assistant_tasks.finish_step`: a tasked write is read back once (the
    tasked path sets the write note), and the tool_result's `_outcome` is
    the very block the step settled on."""
    from harness import outcomes

    seen, real = [], outcomes.project_write

    def spy(note, result=None):
        seen.append(note is not None)
        seen.append(block := real(note, result))
        return block

    monkeypatch.setattr(outcomes, "project_write", spy)
    finished, real_finish = [], tasks.finish_step
    monkeypatch.setattr(
        tasks,
        "finish_step",
        lambda *a, **k: finished.append(k.get("outcome")) or real_finish(*a, **k),
    )
    task = _plan("s4-once")
    _wrap(monkeypatch, "bulk_update_components", after=_set_bus_v_nom)
    result = _dispatch(session, monkeypatch, "bulk_update_components", UPDATE)
    assert seen[0] is True and len(seen) == 2
    assert finished == [seen[1]] and result["_outcome"] is not None
    assert result["_outcome"] == seen[1]
    _, stored = tasks._read(task["task_id"])
    # AA 39 (b): the gate undid the write; the step agrees (failed, not done).
    assert (result["_outcome"]["outcome"], stored["steps"][0]["status"]) == (
        "denied",
        "failed",
    )


def test_an_unreadable_write_read_back_leaves_the_step_uncertain(session, monkeypatch):
    """`harness.loop.dispatch_tool_call`: when the write's own read-back
    raises, the step is uncertain, never completed on the card's rows, and
    the tool_result shows the same verdict with no second read."""
    from harness import outcomes

    calls = []

    def broken(note, result=None):
        calls.append(1)
        raise RuntimeError("read failed")

    task = _plan("s4-unreadable")
    monkeypatch.setattr(outcomes, "project_write", broken)
    result = _dispatch(session, monkeypatch, "bulk_update_components", UPDATE)
    assert calls == [1]
    assert (result["_outcome"]["outcome"], result["_outcome"]["reason"]) == (
        "uncertain",
        "read_failed",
    )
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "uncertain"
    assert "read_failed" in stored["steps"][0]["error"]


def test_a_tasked_read_step_gets_no_write_block(session, monkeypatch):
    """`harness.loop.dispatch_tool_call`: a plan step of a read tool has no
    write note, so `finish_step` gets `outcome=None`, no write read-back runs,
    and the step completes from its result."""
    from harness import outcomes

    reads, finished, real_finish = [], [], tasks.finish_step
    monkeypatch.setattr(outcomes, "project_write", lambda *a, **k: reads.append(a))
    monkeypatch.setattr(
        tasks,
        "finish_step",
        lambda *a, **k: finished.append(k.get("outcome")) or real_finish(*a, **k),
    )
    args = {"component_class": "Generator"}
    task = _plan("s4-read", tool="list_components", args=args)
    _dispatch(session, monkeypatch, "list_components", args)
    assert (finished, reads) == ([None], [])
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "completed"


def test_an_untasked_write_still_gets_its_projected_block(baseline, monkeypatch):  # noqa: F811
    """`harness.loop.dispatch_tool_call` with no plan: the issue-04
    projection still reads the write back (the S4 block is only computed for
    a plan step)."""
    from harness import outcomes

    session = chat_service.ChatSession()
    reads, real = [], outcomes.project_write
    monkeypatch.setattr(
        outcomes, "project_write", lambda *a, **k: reads.append(1) or real(*a, **k)
    )
    result = _dispatch(session, monkeypatch, "bulk_update_components", UPDATE)
    assert reads == [1]
    assert result["_outcome"]["outcome"] == "completed"


@pytest.mark.parametrize(
    "tool, result",
    [
        ("get_network_summary", {"buses": 1}),
        ("run_simulation", {"status": "started", "job_id": "j-1"}),
        ("run_simulation", {"final_status": "completed", "job_id": "j-1"}),
        ("bulk_update_components", {"updated": 1}),
    ],
)
def test_no_block_keeps_todays_verdict(tool, result):
    """`assistant_tasks._outcome` with `block=None` (a read or job step, or
    a checked turn) is exactly the verdict from the result alone."""
    assert tasks._outcome(tool, result, None, block=None) == tasks._outcome(
        tool, result, None
    )
    assert tasks._outcome(
        tool, result, None, block={"version": 2, "outcome": "completed"}
    ) == tasks._outcome(tool, result, None)


# ── Wrong read-back ──────────────────────────────────────────────────────────


def _row(new):
    return {
        "component_class": "Generator",
        "name": "G1",
        "field": "marginal_cost",
        "old": 10.0,
        "new": new,
        "unit": "EUR/MWh",
        "role": "typed",
    }


@pytest.mark.parametrize("claim", CLAIMS)
def test_a_receipt_the_network_does_not_hold_never_resolves(session, claim):
    """`assistant_tasks.resolve_task_step` via `edit_card.reread` on the
    real network: the stored receipt says G1 marginal_cost 61.5, the network
    still holds 10, so a claimed success is refused."""
    task = _plan("s4-wrong-reread")
    _set(task["task_id"], status="uncertain", receipt={"rows": [_row(61.5)]})
    assert _refused(task["task_id"], claim) == "task_resolution_unverifiable"
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["status"] == "uncertain"


def test_a_receipt_the_network_holds_resolves_from_the_read_not_the_claim(session):
    """`assistant_tasks.resolve_task_step`, the control: the network holds the
    receipt's value; the step completes and stores the fresh read, never the
    caller's JSON."""
    task = _plan("s4-right-reread")
    _set(task["task_id"], status="uncertain", receipt={"rows": [_row(10.0)]})
    view = chat_tools.resolve_task_step(task["task_id"], "completed", CLAIM)
    assert view["status"] == "completed"
    _, stored = tasks._read(task["task_id"])
    stored_result = stored["steps"][0]["result"]
    assert stored_result["_edit_receipt"]["outcome"] == "verified"
    assert not set(CLAIM) & set(stored_result)


# ── Mismatched artifacts and jobs ────────────────────────────────────────────


@pytest.mark.parametrize("claim", CLAIMS)
def test_a_report_whose_document_does_not_read_never_resolves(
    session, monkeypatch, claim
):
    """`assistant_tasks._native_evidence` (report job): the job says done but
    its document does not load, so the claim is refused."""
    from services.reports import store

    task = _plan("s4-report")
    _set(
        task["task_id"],
        status="uncertain",
        job={"kind": "report", "report_id": "r-1", "version": 1, "outcome": "done"},
    )

    def missing(*_a, **_k):
        raise FileNotFoundError("no such report")

    monkeypatch.setattr(store, "load_report", missing)
    assert _refused(task["task_id"], claim) == "task_resolution_unverifiable"


@pytest.mark.parametrize("native", ["failed", "uncertain"])
def test_a_queue_that_did_not_complete_never_resolves(session, monkeypatch, native):
    """`assistant_tasks._native_evidence` (queue job) via
    `continuation.queue_outcome`: only every job completed is evidence."""
    from harness import continuation

    task = _plan(f"s4-queue-{native}")
    _set(
        task["task_id"],
        status="uncertain",
        job={"kind": "queue", "job_id": "q-1", "jobs": [{"job_id": "j-1"}]},
    )
    monkeypatch.setattr(
        continuation, "queue_outcome", lambda jobs: (native, native, {"cases": []})
    )
    assert _refused(task["task_id"], CLAIM) == "task_resolution_unverifiable"


@pytest.mark.parametrize(
    "record",
    [
        None,
        {
            "status": "failed",
            "job_id": "job-1",
            "fingerprint": "f",
            "metrics": {"objective": {"value": 1.0}},
        },
        {
            "status": "completed",
            "job_id": "job-other",
            "fingerprint": "f",
            "metrics": {"objective": {"value": 1.0}},
        },
        {"status": "completed", "job_id": "job-1", "fingerprint": "f", "metrics": {}},
        {
            "status": "completed",
            "job_id": "job-1",
            "fingerprint": "f",
            "metrics": {"objective": {"value": 1.0}},
            "warnings": ["inputs_changed_before_publish"],
        },
    ],
)
def test_a_run_record_that_does_not_match_its_job_never_resolves(
    session, monkeypatch, record
):
    """`assistant_tasks._native_evidence` (solve job) via
    `run_evidence._load_run`: a missing, failed, other job's, objective-less
    or stale run is no evidence for a claimed completion."""
    from services import run_evidence

    task = _plan("s4-run")
    _set(task["task_id"], status="uncertain", job={"kind": "solve", "job_id": "job-1"})
    monkeypatch.setattr(run_evidence, "foreground_run_id", lambda job_id: "run-1")
    monkeypatch.setattr(run_evidence, "_load_run", lambda *a, **k: record)
    assert _refused(task["task_id"], CLAIM) == "task_resolution_unverifiable"


# ── Late worker, duplicates and the model's word alone ───────────────────────


def test_a_late_receipt_resolves_from_the_harness_record_not_the_claim(session):
    """`assistant_tasks.resolve_task_step` with a late worker receipt of a
    read-back tool: the step stores the receipt the harness kept, and the
    caller's JSON never reaches the step."""
    task = _plan("s4-late")
    _set(task["task_id"], status="uncertain", late_receipt={"result": {"updated": 1}})
    chat_tools.resolve_task_step(task["task_id"], "completed", {**CLAIM, "updated": 99})
    _, stored = tasks._read(task["task_id"])
    assert stored["steps"][0]["result"] == {"updated": 1}


@pytest.mark.parametrize("claim", CLAIMS)
def test_a_claim_with_no_evidence_is_refused(session, claim):
    """`assistant_tasks.resolve_task_step`: an uncertain step with no
    receipt, job or late result stays uncertain whatever the claim says."""
    task = _plan("s4-bare")
    _set(task["task_id"], status="uncertain")
    assert _refused(task["task_id"], claim) == "task_resolution_unverifiable"
    _, stored = tasks._read(task["task_id"])
    assert (stored["steps"][0]["status"], stored["status"]) == (
        "uncertain",
        "needs_review",
    )


def test_a_completed_step_is_not_resolved_or_replayed_again(session, monkeypatch):
    """`assistant_tasks.resolve_task_step` after the step completed: a second
    claim is refused as not needed, and no handler runs."""
    task = _plan("s4-twice")
    _set(task["task_id"], status="uncertain", receipt={"rows": [_row(10.0)]})
    chat_tools.resolve_task_step(task["task_id"], "completed", CLAIM)
    calls = []
    monkeypatch.setitem(
        chat_tools.DISPATCHERS, "bulk_update_components", lambda **kw: calls.append(kw)
    )
    for outcome in ("completed", "retry"):
        with pytest.raises(HTTPException) as refused:
            chat_tools.resolve_task_step(task["task_id"], outcome, CLAIM)
        assert refused.value.detail["error_kind"] == "task_resolution_not_needed"
    assert calls == []
