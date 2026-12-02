# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Holds on timed-out untasked writes (assistant assurance issue 11, slice S3).

GK B (77) plan GO (.scratch/claude-aa-11-s3-write-holds/plan-go.md):
- an untasked, non-external call of an effectful non-job tool that times out
  holds its tool on the binding, in memory: same args `operation_pending`,
  other args `operation_conflict`, and the handler runs once;
- a done-callback clears the hold on success, exception and cancel, also when
  publishing fails and when the future is already done;
- the late result is served once, instead of a handler run, to a same-args
  call in the same user turn (a model retry), with its outcome read then;
  after the next user message it is dropped, a one-line note says it landed,
  and the same args run as a new operation (contract section 4).
"""

from __future__ import annotations

import concurrent.futures
import threading
import uuid

import pytest

from harness import effect_map, job_holds, outcomes
from harness.session import ChatSession
from services import chat_tools
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

UNVERIFIED = "create_evidence_report"
ARGS = {"title": "Evidence"}
OTHER = {"title": "Other"}
WRITE = "bulk_update_components"
JOB = "solve_queue_enqueue"


def _call(monkeypatch, session, tool, args):
    from harness.loop import dispatch_tool_call

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    frames, collector = [], []
    for event, data in dispatch_tool_call(
        session,
        {"id": uuid.uuid4().hex, "name": tool, "input": args},
        collector,
        guided=True,
    ):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
    return frames


def _error(frames):
    errors = [d for e, d in frames if e == "tool_error"]
    return errors[0] if errors else None


def _result(frames):
    results = [d for e, d in frames if e == "tool_result"]
    return results[0]["result"] if results else None


@pytest.fixture
def slow(monkeypatch):
    """A write whose first handler run blocks until released, so the call
    times out and its worker stays alive; `calls` counts handler entries."""
    from harness import budget as harness_budget

    release, entered = threading.Event(), threading.Event()
    calls: list[dict] = []
    late: dict = {}

    def install(tool):
        def handler(**kw):
            calls.append(kw)
            if len(calls) == 1:
                entered.set()
                release.wait(10)
                if "raise" in late:
                    raise late["raise"]
                return late.get("value", {"report_id": "late"})
            return {"report_id": f"fresh-{len(calls)}"}

        monkeypatch.setitem(chat_tools.DISPATCHERS, tool, handler)

    install(UNVERIFIED)
    monkeypatch.setattr(harness_budget, "PER_TOOL_TIMEOUT_SECONDS", 0.2)
    try:
        yield release, calls, late, install
    finally:
        release.set()


def _hold(session, tool=UNVERIFIED):
    with session._lock:
        found = [h for (_, t), h in job_holds._holds(session).items() if t == tool]
    return found[0] if found else None


def _time_out(monkeypatch, session, tool=UNVERIFIED, args=ARGS):
    error = _error(_call(monkeypatch, session, tool, args))
    assert error["error_kind"] == "tool_timeout", error
    hold = _hold(session, tool)
    assert hold is not None and hold.opened == "tool_timeout"
    return hold


def _land(release, hold):
    """Let the late worker finish and wait (no sleep) for its callback."""
    release.set()
    concurrent.futures.wait([hold.future], timeout=10)
    assert hold.settled.wait(10)


def test_the_tools_these_tests_use_are_what_they_assume():
    assert effect_map.EFFECTS[UNVERIFIED] == "unverified"
    assert job_holds.is_write_tool(UNVERIFIED) and job_holds.is_write_tool(WRITE)
    assert not job_holds.is_write_tool(JOB) and job_holds.is_job_tool(JOB)
    assert not job_holds.is_write_tool("get_network_summary")
    assert not job_holds.is_write_tool("abort_simulation")  # never held (N2)


def test_a_timed_out_write_denies_the_same_args_as_pending(monkeypatch, slow):
    _release, calls, _, _ = slow
    session = ChatSession()
    hold = _time_out(monkeypatch, session)
    assert not hold.shared  # in memory only (GK B (77) S3)
    error = _error(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert error["error_kind"] == job_holds.PENDING
    assert error["_outcome"]["outcome"] == "denied"
    assert UNVERIFIED in error["message"]
    assert "timed out" in error["message"]  # the write wording, not the job one
    assert "confirm the repeat" not in error["message"]
    assert len(calls) == 1


def test_a_timed_out_write_denies_other_args_as_conflict(monkeypatch, slow):
    _release, calls, _, _ = slow
    session = ChatSession()
    _time_out(monkeypatch, session)
    error = _error(_call(monkeypatch, session, UNVERIFIED, OTHER))
    assert error["error_kind"] == job_holds.CONFLICT
    assert len(calls) == 1


def test_a_late_success_clears_the_hold_and_is_served_once_in_the_same_turn(
    monkeypatch, slow
):
    release, calls, _, _ = slow
    session = ChatSession()
    hold = _time_out(monkeypatch, session)
    _land(release, hold)
    assert _hold(session) is None
    served = _result(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert served["report_id"] == "late"
    assert served["_outcome"] == outcomes.unverified(UNVERIFIED, {"report_id": "late"})
    assert served["late_result"] is True
    assert len(calls) == 1  # never replayed
    again = _result(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert again["report_id"] == "fresh-2"  # served once only
    assert len(calls) == 2


def test_other_args_after_a_late_success_run_as_new(monkeypatch, slow):
    release, calls, _, _ = slow
    session = ChatSession()
    _land(release, _time_out(monkeypatch, session))
    assert (
        _result(_call(monkeypatch, session, UNVERIFIED, OTHER))["report_id"]
        == "fresh-2"
    )
    assert len(calls) == 2


def test_after_a_new_user_message_the_same_args_run_again(monkeypatch, slow):
    release, calls, _, _ = slow
    session = ChatSession()
    _land(release, _time_out(monkeypatch, session))
    notes = job_holds.new_user_turn(session)
    assert len(notes) == 1 and UNVERIFIED in notes[0] and "finished after" in notes[0]
    assert job_holds.new_user_turn(session) == []  # said once
    assert (
        _result(_call(monkeypatch, session, UNVERIFIED, ARGS))["report_id"] == "fresh-2"
    )
    assert len(calls) == 2


def test_a_result_landing_after_the_next_user_message_is_served_in_that_turn(
    monkeypatch, slow
):
    """GK B (77) S3 ask 1: a write that lands during turn N+1 is served once,
    with late_result, to the first same-args call of N+1, never rerun blind;
    nothing is left to note at N+2."""
    release, calls, _, _ = slow
    session = ChatSession()
    hold = _time_out(monkeypatch, session)
    assert job_holds.new_user_turn(session) == []  # still running: nothing landed
    _land(release, hold)
    served = _result(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert served["late_result"] is True
    assert len(calls) == 1  # never replayed
    assert job_holds.new_user_turn(session) == []


def test_after_serving_in_the_landing_turn_a_second_call_runs(monkeypatch, slow):
    release, calls, _, _ = slow
    session = ChatSession()
    hold = _time_out(monkeypatch, session)
    job_holds.new_user_turn(session)
    _land(release, hold)
    assert _result(_call(monkeypatch, session, UNVERIFIED, ARGS))["late_result"] is True
    again = _result(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert again["report_id"] == "fresh-2" and "late_result" not in again
    assert len(calls) == 2


def test_a_result_landing_in_one_turn_is_not_served_in_the_next(monkeypatch, slow):
    """It landed in turn N+1 and was not asked for there: at N+2 it is noted
    once and the same args run as a new operation."""
    release, calls, _, _ = slow
    session = ChatSession()
    hold = _time_out(monkeypatch, session)
    job_holds.new_user_turn(session)
    _land(release, hold)
    assert len(job_holds.new_user_turn(session)) == 1
    assert (
        _result(_call(monkeypatch, session, UNVERIFIED, ARGS))["report_id"] == "fresh-2"
    )
    assert len(calls) == 2


def test_a_late_exception_clears_the_hold_and_is_never_completed(monkeypatch, slow):
    release, calls, late, _ = slow
    late["raise"] = RuntimeError("disk full")
    session = ChatSession()
    hold = _time_out(monkeypatch, session)
    _land(release, hold)
    assert _hold(session) is None
    served = _result(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert served["_outcome"]["outcome"] in {"failed", "uncertain"}
    assert served["_outcome"]["reason"] == "late_exception"
    assert "disk full" not in str(served)  # the kind, never the text
    assert len(calls) == 1


def test_a_cancelled_worker_clears_the_hold(monkeypatch):
    session = ChatSession()
    future: concurrent.futures.Future = concurrent.futures.Future()
    hold = job_holds.open_on_write_timeout(
        session, UNVERIFIED, "fp", "tu", future, None
    )
    assert _hold(session) is hold
    assert future.cancel()
    assert hold.settled.wait(10)
    assert _hold(session) is None
    assert job_holds.serve_late(session, UNVERIFIED, "fp") is None


def test_an_already_done_future_still_clears_the_hold():
    """add_done_callback then runs the callback in the caller's thread."""
    session = ChatSession()
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result({"report_id": "late"})
    hold = job_holds.open_on_write_timeout(
        session, UNVERIFIED, "fp", "tu", future, None
    )
    assert hold.settled.is_set()
    assert _hold(session) is None
    served = job_holds.serve_late(session, UNVERIFIED, "fp")
    assert served["report_id"] == "late"


def test_an_error_while_publishing_still_clears_the_hold(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("publish failed")

    monkeypatch.setattr(job_holds, "_late_record", broken)
    session = ChatSession()
    future: concurrent.futures.Future = concurrent.futures.Future()
    hold = job_holds.open_on_write_timeout(
        session, UNVERIFIED, "fp", "tu", future, None
    )
    future.set_result({"report_id": "late"})
    assert hold.settled.wait(10)
    assert _hold(session) is None
    assert job_holds.serve_late(session, UNVERIFIED, "fp") is None


def test_the_callback_calls_nothing_while_it_holds_the_session_lock(monkeypatch):
    """LISTENER-OUTSIDE-LOCK-1: the record is built outside session._lock, so
    a listener that takes the lock again from another thread is never stuck."""
    session = ChatSession()
    acquired: list[bool] = []

    def listener(hold, future):
        box: list[bool] = []
        t = threading.Thread(
            target=lambda: box.append(session._lock.acquire(timeout=2))
        )
        t.start()
        t.join(5)
        if box and box[0]:
            session._lock.release()
        acquired.append(bool(box and box[0]))
        return None

    monkeypatch.setattr(job_holds, "_late_record", listener)
    future: concurrent.futures.Future = concurrent.futures.Future()
    hold = job_holds.open_on_write_timeout(
        session, UNVERIFIED, "fp", "tu", future, None
    )
    future.set_result({})
    assert hold.settled.wait(10)
    assert acquired == [True]


def test_a_read_back_write_is_re_read_when_served(monkeypatch, slow, baseline):  # noqa: F811
    """GK B (77) S3: a read_back or snapshot tool's served outcome comes from
    its adapter, run on the request thread when served, not a flat uncertain."""
    release, calls, late, install = slow
    install(WRITE)
    late["value"] = {"updated": 1}
    reads: list[str] = []

    def project_write(note, result=None):
        reads.append(threading.current_thread().name)
        return {"version": outcomes.VERSION, "outcome": "completed", "reason": None}

    monkeypatch.setattr(outcomes, "project_write", project_write)
    monkeypatch.setattr(outcomes, "note_write", lambda tool, args: {"tool": tool})
    session = ChatSession()
    args = {
        "component_class": "Generator",
        "names": ["G1"],
        "updates": {"marginal_cost": 61.5},
    }
    hold = _time_out(monkeypatch, session, WRITE, args)
    _land(release, hold)
    assert reads == []  # nothing read in the callback
    served = _result(_call(monkeypatch, session, WRITE, args))
    assert served["_outcome"]["outcome"] == "completed"
    assert reads == [threading.current_thread().name]
    assert len(calls) == 1


def test_an_adapter_that_cannot_run_serves_uncertain(monkeypatch):
    def broken(note, result=None):
        raise RuntimeError("snapshot gone")

    monkeypatch.setattr(outcomes, "project_write", broken)
    session = ChatSession()
    future: concurrent.futures.Future = concurrent.futures.Future()
    job_holds.open_on_write_timeout(session, WRITE, "fp", "tu", future, {"tool": WRITE})
    future.set_result({"updated": 1})
    served = job_holds.serve_late(session, WRITE, "fp")
    assert served["_outcome"]["outcome"] == "uncertain"
    assert served["_outcome"]["reason"] == "late_result"


def test_a_job_tool_keeps_its_own_path():
    session = ChatSession()
    future: concurrent.futures.Future = concurrent.futures.Future()
    assert (
        job_holds.open_on_write_timeout(session, JOB, "fp", "tu", future, None) is None
    )
    hold = job_holds.open_on_timeout(session, JOB, "fp", "tu", future)
    future.set_result({})
    # No done-callback: a job hold clears lazily, from its terminal evidence.
    assert not hold.settled.is_set()
    assert job_holds.serve_late(session, JOB, "fp") is None


def test_a_tasked_write_opens_no_hold(monkeypatch, slow):
    from services import assistant_tasks

    monkeypatch.setattr(assistant_tasks, "governs", lambda *a, **k: True)
    session = ChatSession()
    error = _error(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert error["error_kind"] == "tool_timeout"
    assert _hold(session) is None


def test_an_external_call_opens_no_hold(monkeypatch, slow):
    from harness import mcp_client

    monkeypatch.setattr(
        mcp_client,
        "server_for",
        lambda session, tool: "srv" if tool == UNVERIFIED else None,
    )
    session = ChatSession()
    error = _error(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert error["error_kind"] == "tool_timeout"
    assert _hold(session) is None


def test_only_a_message_the_person_typed_ends_the_turn():
    """The turn body calls new_user_turn only under `typed_by_user`, and puts
    each note in the system prompt."""
    import inspect

    from harness import loop

    body = inspect.getsource(loop._run_turn_body)
    at = body.index("_job_holds.new_user_turn(session)")
    guard = body.rindex("if typed_by_user:", 0, at)
    assert body.index("system_prompt += ", at) - at < 120
    assert "\n    if " not in body[guard + 1 : at]  # no other branch between


def test_a_worker_landing_between_serve_and_check_is_served_not_rerun(
    monkeypatch, slow
):
    """The callback stores the record and drops the hold together; a retry
    that read no record yet and then finds no hold reads the record again."""
    release, calls, _, _ = slow
    session = ChatSession()
    hold = _time_out(monkeypatch, session)
    real = job_holds.serve_late
    seen: list = []

    def serve_late(*a, **k):
        out = real(*a, **k)
        if not seen:  # first read: the worker lands right after it
            seen.append(out)
            _land(release, hold)
        return out

    monkeypatch.setattr(job_holds, "serve_late", serve_late)
    served = _result(_call(monkeypatch, session, UNVERIFIED, ARGS))
    assert seen == [None]
    assert served["report_id"] == "late" and served["late_result"] is True
    assert len(calls) == 1


def test_an_outcome_that_cannot_be_read_is_served_uncertain_once(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("no read")

    monkeypatch.setattr(job_holds, "_served_outcome", broken)
    session = ChatSession()
    future: concurrent.futures.Future = concurrent.futures.Future()
    job_holds.open_on_write_timeout(session, UNVERIFIED, "fp", "tu", future, None)
    future.set_result({"report_id": "late"})
    served = job_holds.serve_late(session, UNVERIFIED, "fp")
    assert served["_outcome"]["outcome"] == "uncertain"
    assert served["_outcome"]["reason"] == "late_result"
    assert job_holds.serve_late(session, UNVERIFIED, "fp") is None


def test_the_write_notes_watch_is_released_once_its_result_is_read_or_dropped(
    monkeypatch,
):
    released: list = []
    monkeypatch.setattr(outcomes, "release_note", lambda note: released.append(note))
    session = ChatSession()

    served_note, dropped_note, cancelled_note = {"n": 1}, {"n": 2}, {"n": 3}
    first: concurrent.futures.Future = concurrent.futures.Future()
    job_holds.open_on_write_timeout(session, UNVERIFIED, "fp", "tu", first, served_note)
    first.set_result({})
    assert released == []  # kept while its result may be served
    job_holds.serve_late(session, UNVERIFIED, "fp")
    assert released == [served_note]

    second: concurrent.futures.Future = concurrent.futures.Future()
    job_holds.open_on_write_timeout(
        session, UNVERIFIED, "fp", "tu", second, dropped_note
    )
    second.set_result({})
    job_holds.new_user_turn(session)
    assert released == [served_note, dropped_note]

    third: concurrent.futures.Future = concurrent.futures.Future()
    job_holds.open_on_write_timeout(
        session, UNVERIFIED, "fp", "tu", third, cancelled_note
    )
    third.cancel()
    assert released == [served_note, dropped_note, cancelled_note]


def test_a_write_hold_ends_only_when_its_callback_has_run():
    """A done future runs its callbacks after done() reads True: a lazy read
    in that window keeps the hold, so no retry slips past the late record."""
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result({"job_id": "not-a-handover"})
    hold = job_holds.Hold(
        id="h",
        tool=UNVERIFIED,
        binding=None,
        fingerprint="fp",
        tool_use_id="tu",
        opened="tool_timeout",
        future=future,
        write=True,
    )
    assert job_holds.terminal(hold) is False
    hold.settled.set()
    assert job_holds.terminal(hold) is True


def _landed(session, tool, result, note=None, fp="fp"):
    future: concurrent.futures.Future = concurrent.futures.Future()
    job_holds.open_on_write_timeout(session, tool, fp, "tu", future, note)
    future.set_result(result)


def test_a_newer_late_result_releases_the_one_it_replaces(monkeypatch):
    released: list = []
    monkeypatch.setattr(outcomes, "release_note", lambda note: released.append(note))
    session = ChatSession()
    older, newer = {"n": 1}, {"n": 2}
    _landed(session, UNVERIFIED, {}, older, fp="a")
    assert released == []
    _landed(session, UNVERIFIED, {}, newer, fp="b")
    assert released == [older]


def test_a_write_with_no_note_serves_uncertain(monkeypatch):
    called: list = []
    monkeypatch.setattr(
        outcomes, "project_write", lambda *a, **k: called.append(a) or {}
    )
    session = ChatSession()
    _landed(session, WRITE, {"updated": 1}, None)
    served = job_holds.serve_late(session, WRITE, "fp")
    assert served["_outcome"]["reason"] == "late_result" and called == []


def test_an_unverified_late_failure_serves_uncertain_never_nothing():
    session = ChatSession()
    _landed(session, UNVERIFIED, {"ok": False})
    served = job_holds.serve_late(session, UNVERIFIED, "fp")
    assert served["_outcome"]["outcome"] == "uncertain"
    assert served["_outcome"]["reason"] == "late_result"


def test_the_note_says_whether_the_late_call_ended_in_an_error():
    session = ChatSession()
    future: concurrent.futures.Future = concurrent.futures.Future()
    job_holds.open_on_write_timeout(session, UNVERIFIED, "fp", "tu", future, None)
    future.set_exception(RuntimeError("x"))
    _landed(session, WRITE, {"updated": 1})
    notes = {n.split()[2]: n for n in job_holds.new_user_turn(session)}
    assert "with an error" in notes[UNVERIFIED]
    assert "it returned a result" in notes[WRITE]
    assert (
        "landed" not in notes[WRITE]
    )  # the handler's return is no evidence (GK B ask 2)
    assert all("check the current state" in n for n in notes.values())


def test_a_checked_turn_opens_no_write_hold(monkeypatch, slow):
    from types import SimpleNamespace

    session = ChatSession()
    session.assurance_turn = SimpleNamespace(
        tool_guard=lambda *_a: True,
        capture=lambda *_a, **_k: None,
        result_projection=lambda tool, result, tuid: {"_assurance": {}},
    )
    _call(monkeypatch, session, UNVERIFIED, ARGS)
    assert _hold(session) is None
