"""
live-voice 11b: the `cancel_job` tool and Stop monitoring
(`.scratch/live-voice/issues/11-nonblocking-monitoring.md`, GK B plan GO).

- `cancel_job` runs 11a's verified cancel as the acting user, at the
  strictest tier any abort it reaches has (Q2). `refused`, `origin_lost` and
  `job_owner_unknown` are tool errors with their own kinds, never a success.
- Stop monitoring (`POST /api/chat/{id}/progress/stop`, B1) ends this
  session's observation only: the job keeps running and still settles, and
  another session watching the same solve keeps receiving. Idempotent.
- B2: Stop monitoring during a plan step's in-turn hold releases the turn;
  the step still settles from the native record (finish, fail, cancel).
"""

# ruff: noqa: F811 -- shared public harness fixtures
from __future__ import annotations

import threading
import time
import uuid

import pytest
from fastapi import HTTPException

from harness import catalogue
from harness import job_adapters as ja
from services import chat_service, chat_tools
from services.pypsa_service import PyPSAService
from tests.journey_wire import run_journey
from tests.test_lv11a_job_contract import _no_start_time_left, _start, _stop_all  # noqa: F401 -- autouse cleanup
from tests.test_oj07_edit_relaunch_walk_journey import (
    _approve,
    _await_due,
    _settle_solver,
    oj_grid,  # noqa: F401 -- the fixture held_plan builds on
)
from tests.test_workflow_provider_parity import PROVIDERS
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

PROVIDER = PROVIDERS[1]


@pytest.fixture(autouse=True)
def _reset():
    ja._reset_for_tests()
    yield
    ja._reset_for_tests()


# ── cancel_job: tier, verdicts and the errors that are never a success ───────


def test_cancel_job_is_at_least_as_strict_as_every_abort_it_reaches():
    reached = (
        "abort_simulation",
        "solve_queue_abort",
        "abort_adequacy_study",
        "abort_report_generation",
    )
    order = list(catalogue.SAFETY_TIERS)  # strictest first
    tier = catalogue.safety_tier_for("cancel_job")
    assert tier == "destructive"
    assert all(
        order.index(tier) <= order.index(catalogue.safety_tier_for(t)) for t in reached
    )


def test_a_cancelled_job_is_the_verified_result(baseline):
    ctx, *_ = baseline
    started = [_start(ctx, "ad")]
    try:
        out = chat_tools.cancel_job(started[0][0])
        assert out["cancel"] == "cancelled" and out["job"]["outcome"] == "cancelled"
        assert started[0][2].is_set()
    finally:
        _stop_all(started)


def test_the_tool_cancels_as_the_acting_user(monkeypatch):
    seen = {}

    def fake(job_id, *, actor_id):
        seen.update(job_id=job_id, actor_id=actor_id)
        return {"cancel": "already_finished", "job": {}}

    monkeypatch.setattr(ja, "cancel_job", fake)
    token = chat_tools._ACTING_USER_ID.set("user-7")
    try:
        assert chat_tools.cancel_job("ad:x") == {
            "cancel": "already_finished",
            "job": {},
        }
    finally:
        chat_tools._ACTING_USER_ID.reset(token)
    assert seen == {"job_id": "ad:x", "actor_id": "user-7"}


def _raised(job_id):
    with pytest.raises(HTTPException) as exc:
        chat_tools.cancel_job(job_id)
    return exc.value.status_code, exc.value.detail


def test_a_refused_abort_is_an_error_and_the_job_runs_on(baseline):
    ctx, *_ = baseline
    started = [_start(ctx, "ad")]
    with ctx.solver_state_lock:
        ctx.solver_state["fmea_sweep"]["stop_event"] = None  # nothing to stop it with
    try:
        status, detail = _raised(started[0][0])
        assert status == 409 and detail["error_kind"] == "job_cancel_refused"
        assert detail["refusal"]["error_kind"] == "not_stoppable"
        assert detail["message"] == (
            "Nothing was cancelled: the job's abort refused the request"
            " (not_stoppable: this run carries no stop event)."
        )
        assert (
            detail["job"]["status"] == "running" and detail["job"]["terminal"] is False
        )
    finally:
        _stop_all(started)


def test_a_handle_that_lost_its_run_is_an_error_and_the_newer_run_is_untouched(
    baseline,
):
    ctx, *_ = baseline
    first = _start(ctx, "ad")
    second = _start(
        ctx, "ad"
    )  # a newer sweep replaced the record the first handle bound
    try:
        status, detail = _raised(first[0])
        assert status == 409 and detail["error_kind"] == "job_origin_lost"
        assert "Nothing was cancelled" in detail["message"]
        assert not second[2].is_set()
        assert ctx.solver_state["fmea_sweep"]["status"] == "running"
    finally:
        _stop_all([first, second])


def test_a_job_without_an_owner_is_an_error(baseline):
    ctx, *_ = baseline
    started = [_start(ctx, "rpt")]
    job = ja.register_report_job(
        tool_name="generate_report",
        tool_use_id="tu-2",
        report_id="rep-1",
        owner_user_id=None,
        project_uuid=str(ctx.project_uuid),
    )
    try:
        status, detail = _raised(job)
        assert status == 409 and detail["error_kind"] == "job_owner_unknown"
        assert not started[0][2].is_set()
    finally:
        _stop_all(started)


def test_another_users_job_is_not_found(baseline):
    ctx, *_ = baseline
    started = [_start(ctx, "ad")]
    token = chat_tools._ACTING_USER_ID.set(str(uuid.uuid4()))
    try:
        with pytest.raises(HTTPException) as exc:
            chat_tools.cancel_job(started[0][0])
        sent = started[0][2].is_set()
    finally:
        chat_tools._ACTING_USER_ID.reset(token)
        _stop_all(started)
    assert exc.value.status_code in (403, 404) and not sent


# ── Stop monitoring: the session's observation, never the job ────────────────


class _Ctx:
    project_uuid = None

    def __init__(self):
        from routers.simulation import BufferedLogQueue

        self.solver_state_lock = threading.Lock()
        self.solver_state = {
            "status": "running",
            "log_queue": BufferedLogQueue(maxlen=100),
        }


def _watch(session, ctx):
    from harness.solver_bridge import solver_log_bridge

    lines, done = [], threading.Event()

    def run():
        for prog in solver_log_bridge(session, ctx, poll_interval=0.01):
            lines.append(prog["line"])
        done.set()

    threading.Thread(target=run, daemon=True).start()
    return lines, done


def _until(pred, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not pred() and time.monotonic() < deadline:
        time.sleep(0.01)
    return pred()


def _control_watch(ctx):
    """A session that never stops, watching the same solve: the positive control."""
    from harness import solver_bridge
    from harness.session import ChatSession

    control = ChatSession(model="m", owner_user_id="u1")
    solver_bridge.start_detached_solver_monitor(
        control, ctx, tool_use_id="tu-c", tool_name="run_simulation"
    )
    return control


def _put_seen_by(control, ctx, line):
    """Put `line` once the control watches, and wait until it arrives there, so
    a stopped watch that shows nothing is not just one that never subscribed."""
    assert _until(control.detached_monitor_active)
    time.sleep(0.2)  # the bridge subscribes right after marking itself active
    ctx.solver_state["log_queue"].put(line)
    seen = []
    assert _until(
        lambda: (
            seen.extend(control.drain_detached_progress())
            or any(f["line"] == line for f in seen)
        )
    )
    time.sleep(0.1)  # the stopped watch, had it subscribed, polls at 0.1 s


def test_a_session_without_a_generation_is_still_bridged():
    """A session object without `monitor_generation` (older fakes) is watched as before."""
    import types

    from harness.solver_bridge import solver_log_bridge

    ctx = _Ctx()
    fake = types.SimpleNamespace(abort_event=threading.Event())
    lines = []

    def run():
        for prog in solver_log_bridge(
            fake, ctx, poll_interval=0.01, is_solver_done=lambda: bool(lines)
        ):
            lines.append(prog["line"])

    t = threading.Thread(target=run, daemon=True)
    t.start()
    time.sleep(0.1)
    ctx.solver_state["log_queue"].put("one")
    t.join(2)
    assert lines == ["one"] and not t.is_alive()


def test_stop_monitoring_is_idempotent_and_closes_the_detached_monitor():
    from harness.session import ChatSession

    session = ChatSession(model="m", owner_user_id="u1")
    session.mark_detached_monitor("tu-1", "run_simulation", active=True)
    assert session.stop_monitoring() is True
    assert session.detached_monitor_active() is False
    assert session.stop_monitoring() is False


def test_stop_monitoring_ends_only_this_sessions_watch():
    from harness.session import ChatSession

    ctx = _Ctx()
    mine, theirs = (
        ChatSession(model="m", owner_user_id="u1"),
        ChatSession(model="m", owner_user_id="u1"),
    )
    my_lines, my_done = _watch(mine, ctx)
    their_lines, their_done = _watch(theirs, ctx)
    ctx.solver_state["log_queue"].put("one")
    assert _until(lambda: my_lines == ["one"] and their_lines == ["one"])
    mine.stop_monitoring()
    assert my_done.wait(2)
    ctx.solver_state["log_queue"].put("two")
    assert _until(lambda: their_lines == ["one", "two"])
    assert my_lines == ["one"] and not their_done.is_set()
    assert ctx.solver_state["status"] == "running"  # the job is untouched
    ctx.solver_state["status"] = "completed"
    theirs.abort_event.set()
    assert their_done.wait(2)


def test_a_stop_sent_before_the_monitor_thread_starts_still_ends_it_and_the_run_still_settles(
    monkeypatch,
):
    from harness import solver_bridge
    from harness.session import ChatSession

    ctx = _Ctx()
    session = ChatSession(model="m", owner_user_id="u1")
    published = []
    gate = threading.Event()
    real_thread = threading.Thread

    class Held(real_thread):
        def run(self):
            gate.wait(2)
            super().run()

    monkeypatch.setattr(threading, "Thread", Held)  # solver_bridge imports it per call
    monkeypatch.setattr(solver_bridge, "_TERMINAL_POLL_S", 0.01)
    solver_bridge.start_detached_solver_monitor(
        session,
        ctx,
        tool_use_id="tu-1",
        tool_name="run_simulation",
        on_terminal=lambda: published.append("terminal"),
    )
    session.stop_monitoring()
    control = _control_watch(ctx)
    gate.set()
    _put_seen_by(control, ctx, "after the stop")
    assert not session.detached_monitor_active()
    assert session.drain_detached_progress() == []
    assert published == []
    ctx.solver_state["status"] = (
        "completed"  # Stop monitoring is no cancel: the run still settles once
    )
    assert _until(lambda: published == ["terminal"])


def test_a_generation_read_before_a_stop_and_handed_to_the_monitor_still_ends_it():
    """loop.py reads the generation once for the in-turn hold and the detached
    monitor; a Stop landing between that read and the monitor's start ends both."""
    from harness import solver_bridge
    from harness.session import ChatSession

    ctx = _Ctx()
    session = ChatSession(model="m", owner_user_id="u1")
    generation = session.monitor_generation()
    session.stop_monitoring()
    solver_bridge.start_detached_solver_monitor(
        session,
        ctx,
        tool_use_id="tu-1",
        tool_name="run_simulation",
        monitor_generation=generation,
    )
    _put_seen_by(_control_watch(ctx), ctx, "after the stop")
    assert not session.detached_monitor_active()
    assert session.drain_detached_progress() == []
    ctx.solver_state["status"] = "completed"


# ── POST /api/chat/{id}/progress/stop ────────────────────────────────────────


@pytest.fixture
def own_session(seeded_identity):
    sid = f"lv11b-{uuid.uuid4().hex[:8]}"
    sess = chat_service.get_or_create_session(
        sid, owner_user_id=str(seeded_identity["user_id"])
    )
    yield sess
    chat_service.drop_session(sid)


def test_the_owner_stops_monitoring_once(client, own_session):
    own_session.mark_detached_monitor("tu-1", "run_simulation", active=True)
    first = client.post(f"/api/chat/{own_session.session_id}/progress/stop")
    second = client.post(f"/api/chat/{own_session.session_id}/progress/stop")
    assert (first.status_code, first.json()) == (200, {"ok": True, "stopped": True})
    assert (second.status_code, second.json()) == (200, {"ok": True, "stopped": False})
    assert not own_session.detached_monitor_active()


def test_an_outsider_cannot_stop_someone_elses_monitor(own_session, _auth_db):
    import main
    from fastapi.testclient import TestClient

    from tests.conftest import attach_session
    from tests.test_chat_session_ownership import _other_org_user

    own_session.mark_detached_monitor("tu-1", "run_simulation", active=True)
    generation = own_session.monitor_generation()
    uid, session_local = _other_org_user(_auth_db)
    with TestClient(main.app) as c:
        outsider = attach_session(c, session_local, uid)
        r = outsider.post(f"/api/chat/{own_session.session_id}/progress/stop")
        unknown = outsider.post(f"/api/chat/no-such-{uuid.uuid4().hex}/progress/stop")
    assert (r.status_code, r.json()) == (unknown.status_code, unknown.json())
    assert (
        own_session.detached_monitor_active()
        and own_session.monitor_generation() == generation
    )


# ── B2: Stop monitoring during a plan step's in-turn hold ────────────────────


def _plan_run(gate, stop_mid_hold=True):
    """Start a one-step plan whose solve the gate holds, and Stop monitoring
    once the solve is held, inside the turn's grace hold (or not at all)."""
    cards, stopped = [], []
    approve = _approve(cards)

    seen = []

    def on_frame(event, data):
        approve(event, data)
        seen.append((event, data.get("tool_name") if isinstance(data, dict) else None))
        if (
            stop_mid_hold
            and event == "tool_running"
            and data.get("tool_name") == "run_simulation"
        ):
            session = chat_tools.chat_session()

            def stop_once_held():
                # The gate logs before the bridge subscribes, so no progress
                # frame is guaranteed: stop once the solve is held and the
                # turn is in its grace hold.
                deadline = time.monotonic() + 10
                while not gate.starts and time.monotonic() < deadline:
                    time.sleep(0.02)
                time.sleep(0.5)
                stopped.append(session.stop_monitoring())

            threading.Thread(target=stop_once_held, daemon=True).start()

    plan = [{"id": "run", "tool": "run_simulation", "args": {}}]
    began = time.monotonic()
    calls, results, frames, session = run_journey(
        *PROVIDER,
        [
            lambda r: (
                "start_task",
                {"title": "Solve", "request_id": "lv11b", "steps": plan},
            ),
            # oj_grid solved once at setup: the step re-runs current results (lc19 OJ-32).
            lambda r: ("run_simulation", {"rerun_current": True}),
            lambda r: (None, {}),
        ],
        "Solve it again.",
        on_frame=on_frame,
    )
    elapsed = time.monotonic() - began
    assert stopped or not stop_mid_hold, (
        f"no stop in the hold ({elapsed:.1f}s): {seen[:40]}"
    )
    return results, session, stopped, elapsed


@pytest.fixture
def held_plan(oj_grid, monkeypatch):  # noqa: F811
    from harness import continuation

    monkeypatch.setattr(continuation, "GRACE_SECONDS", 20.0)
    return oj_grid


def _released(results, session, stopped, elapsed):
    run = results[1]
    assert stopped == [True]
    assert elapsed < 15, f"the turn held past Stop monitoring: {elapsed:.1f}s"
    assert run["running"] is True and run["job_id"].startswith("fg:")
    assert not session.detached_monitor_active()
    task = chat_tools.get_task(results[0]["task_id"])
    assert task["next_step"]["id"] == "run" and task["next_step"]["status"] == "waiting"
    return run["job_id"], results[0]["task_id"]


def test_b2_a_stop_between_the_loops_read_and_the_first_poll_ends_the_hold_and_the_monitor(
    held_plan, monkeypatch
):
    """GK B on #1548: loop.py reads the generation once and hands it to both the
    detached monitor and the in-turn hold. A Stop landing right after that read
    ends both; either one re-reading for itself would keep watching."""
    from harness.session import ChatSession

    real = ChatSession.monitor_generation
    armed, fired = [], []

    def read_then_stop(self):
        generation = real(self)
        if armed and not fired:
            fired.append(generation)
            self.stop_monitoring()  # after the loop's read, before any poll
        return generation

    monkeypatch.setattr(ChatSession, "monitor_generation", read_then_stop)
    real_approve = _approve

    def approve_and_arm(cards):
        approve = real_approve(cards)

        def on_frame(event, data):
            approve(event, data)
            if event == "tool_running" and data.get("tool_name") == "run_simulation":
                armed.append(True)  # the next read is the hand-off's

        return on_frame

    monkeypatch.setitem(globals(), "_approve", approve_and_arm)
    results, session, _, elapsed = _plan_run(held_plan, stop_mid_hold=False)
    assert len(fired) == 1
    assert elapsed < 15, f"the hold kept watching past the stop: {elapsed:.1f}s"
    assert _until(lambda: not session.detached_monitor_active())
    run = results[1]
    assert run["running"] is True and run["job_id"].startswith("fg:")
    held_plan.open.set()
    _settle_solver()
    task = _settled_step(results[0]["task_id"], "completed")
    assert task["completed_steps"] == 1  # the step still settles from the record


def _settled_step(task_id, status, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        task = chat_tools.get_task(task_id)
        step = task.get("next_step") or {}
        if not (step.get("id") == "run" and step.get("status") == "waiting"):
            return task
        time.sleep(0.05)
    raise AssertionError(f"the step never settled {status}")


def test_b2_a_step_solve_that_finishes_after_stop_monitoring_still_settles_completed(
    held_plan,
):
    runs_before = chat_tools.list_project_runs(status="completed")["total_count"]
    run = _plan_run(held_plan)
    job, task_id = _released(*run)
    session = run[1]
    # S1: Stop monitoring is no cancel: neither the job's stop nor the turn's abort is set.
    assert not PyPSAService.get_solver_state()["stop_event"].is_set()
    assert not session.abort_event.is_set()
    # S2: the stop closed this observer only; a later wait in the same session
    # still follows the job to its end.
    threading.Timer(0.5, held_plan.open.set).start()
    calls, results, frames, _ = run_journey(
        *PROVIDER,
        [
            lambda r: ("wait_for_job", {"job_id": job, "timeout_seconds": 25}),
            lambda r: (None, {}),
        ],
        "Is it done?",
        session=session,
    )
    assert results[0]["terminal"] is True and results[0]["completed"] is True
    assert (
        ja.job_status(job, actor_id=chat_tools.acting_user_id())["outcome"]
        == "succeeded"
    )
    _settle_solver()
    assert PyPSAService.get_solver_state().get("status") == "completed"
    due = _await_due(session)
    assert [d["job_id"] for d in due] == [job]  # one continuation, as without the stop
    task = _settled_step(task_id, "completed")
    assert task["completed_steps"] == 1
    # S1: the run is published as without the stop (the step settles after the publish).
    assert (
        chat_tools.list_project_runs(status="completed")["total_count"]
        == runs_before + 1
    )


def test_b2_a_step_solve_that_fails_after_stop_monitoring_still_settles_failed(
    held_plan, monkeypatch
):
    import routers.simulation as simulation

    held = simulation.run_simulation  # the gate's wrapper

    def infeasible(*args, **kwargs):
        held(*args, **kwargs)
        return "warning", "infeasible"  # the worker maps it to `failed`

    monkeypatch.setattr(simulation, "run_simulation", infeasible)
    run = _plan_run(held_plan)
    job, task_id = _released(*run)
    session = run[1]
    held_plan.open.set()
    _settle_solver()
    assert PyPSAService.get_solver_state().get("status") == "failed"
    task = _settled_step(task_id, "failed")
    assert task["completed_steps"] == 0
    assert task["next_step"]["id"] == "run" and task["next_step"]["status"] == "failed"
    # As without the stop: a failed (not aborted) solve arms one triage continuation.
    due = _await_due(session)
    assert [(d["job_id"], d["status"]) for d in due] == [(job, "failed")]


def test_b2_a_step_solve_cancelled_by_cancel_job_after_stop_monitoring_settles_cancelled(
    held_plan,
):
    from harness import continuation

    run = _plan_run(held_plan)
    job, task_id = _released(*run)
    session = run[1]
    cards = []
    calls, results, frames, _ = run_journey(
        *PROVIDER,
        [lambda r: ("cancel_job", {"job_id": job}), lambda r: (None, {})],
        "Cancel it.",
        session=session,
        on_frame=_approve(cards),
    )
    assert [c["tool_name"] for c in cards] == [
        "cancel_job"
    ]  # destructive: its own card
    assert (
        results[0]["cancel"] == "cancelled"
        and results[0]["job"]["outcome"] == "cancelled"
    )
    _settle_solver()
    task = _settled_step(task_id, "cancelled")
    assert task["completed_steps"] == 0
    from services import assistant_tasks

    assert (
        task["next_step"]["id"] == "run" and task["next_step"]["status"] == "cancelled"
    )
    # Issue 16: a stopped job reads cancelled, not failed; the native outcome
    # stays `aborted` on the stored step.
    _path, stored = assistant_tasks._read(task_id)
    step = next(s for s in stored["steps"] if s["id"] == "run")
    assert step["job"]["outcome"] == "aborted"
    assert step["error"] == assistant_tasks.STOPPED_ERROR
    time.sleep(0.3)
    assert continuation.due(session) == []
    assert len(held_plan.starts) == 1


# ── cancel_job through the harness: errors reach the model as errors ─────────


@pytest.mark.parametrize("case", ["refused", "origin_lost", "owner_unknown"])
def test_each_unverified_cancel_reaches_the_model_as_a_tool_error(baseline, case):
    ctx, *_ = baseline
    started = [_start(ctx, "ad")]
    job = started[0][0]
    if case == "refused":
        with ctx.solver_state_lock:
            ctx.solver_state["fmea_sweep"]["stop_event"] = None
    elif case == "origin_lost":
        started.append(_start(ctx, "ad"))
    else:
        job = ja.register_study_job(
            study_key="fmea_sweep",
            tool_name="run_fmea_sweep",
            tool_use_id="tu-x",
            owner_user_id=None,
            project_uuid=str(ctx.project_uuid),
        )
    cards = []
    try:
        calls, results, frames, _ = run_journey(
            *PROVIDER,
            [lambda r: ("cancel_job", {"job_id": job}), lambda r: (None, {})],
            "Cancel it.",
            on_frame=_approve(cards),
        )
    finally:
        _stop_all(started)
    kinds = [d.get("error_kind") for e, d in frames if e == "tool_error"]
    expected = {
        "refused": "job_cancel_refused",
        "origin_lost": "job_origin_lost",
        "owner_unknown": "job_owner_unknown",
    }[case]
    assert kinds == [expected]
    assert not (
        isinstance(results[0], dict) and results[0].get("cancel") == "cancelled"
    )


# ── S5: queue (GridSpine included) jobs through dispatch, per actor ─────────


@pytest.mark.parametrize(
    "who,family,kind",
    [
        ("own", "sq", None),
        # Through dispatch a user without access to the project is refused before
        # any handler runs, as no access (issue 17), never as an unreadable rule
        # store; the queue ACL's own 404 is pinned at the tool below.
        ("foreign_actor", "sq", "project_access_denied"),
        # the queue's own ACL hides another project's job (11a FOREIGN_PROJECT_KIND)
        ("foreign_project", "sq", "job_not_found"),
        ("foreign_project", "fg", "job_project_mismatch"),
    ],
)
def test_cancel_job_through_dispatch_runs_each_acl_as_the_acting_user(
    baseline, second_identity, who, family, kind
):
    from services.solve_queue import solve_queue
    from tests.test_lv11a_job_contract import _foreign_project_job, _queue

    ctx, _project_id, path = baseline
    job = (
        _foreign_project_job(ctx, path, family)[0]
        if who == "foreign_project"
        else _queue(ctx, path)[0]
    )
    token = (
        chat_tools._ACTING_USER_ID.set(str(second_identity["user_id"]))
        if who == "foreign_actor"
        else None
    )
    cards = []
    try:
        calls, results, frames, _ = run_journey(
            *PROVIDER,
            [lambda r: ("cancel_job", {"job_id": job}), lambda r: (None, {})],
            "Cancel it.",
            on_frame=_approve(cards),
        )
    finally:
        if token is not None:
            chat_tools._ACTING_USER_ID.reset(token)
    errors = [d.get("error_kind") for e, d in frames if e == "tool_error"]
    if kind is None:
        assert errors == [] and results[0]["cancel"] == "cancelled"
        assert solve_queue.get_job(uuid.UUID(job))["status"] == "aborted"
    else:
        assert errors == [kind]
        if family == "sq":
            assert solve_queue.get_job(uuid.UUID(job))["status"] == "queued"
    if who == "foreign_actor":
        token = chat_tools._ACTING_USER_ID.set(str(second_identity["user_id"]))
        try:
            with pytest.raises(HTTPException) as refused:
                chat_tools.cancel_job(job)
        finally:
            chat_tools._ACTING_USER_ID.reset(token)
        assert (refused.value.status_code, refused.value.detail["error_kind"]) == (
            404,
            "job_not_found",
        )
        assert solve_queue.get_job(uuid.UUID(job))["status"] == "queued"


# ── 11a mutant run 3 survivors in `_stop_own_run`, pinned here ───────────────


def test_a_stop_for_an_unbound_handle_touches_nothing():
    assert ja._stop_own_run("fg:" + uuid.uuid4().hex) == "origin_lost"


def test_a_stop_bound_under_another_context_is_origin_lost(baseline):
    ctx, *_ = baseline
    started = [_start(ctx, "ad")]
    job = started[0][0]
    try:
        with ja._LOCK:
            binding = ja._ACTIVITY_BINDINGS[job]
            ja._ACTIVITY_BINDINGS[job] = (
                binding[0] + 1,
                *binding[1:],
            )  # a reopened project
        assert ja._stop_own_run(job) == "origin_lost"
        assert not started[0][2].is_set()
    finally:
        _stop_all(started)


def test_a_run_that_finished_before_the_hold_keeps_its_status(baseline):
    ctx, *_ = baseline
    started = [_start(ctx, "fg")]
    job = started[0][0]
    try:
        with ctx.solver_state_lock:
            ctx.solver_state["status"] = (
                "completed"  # it finished between the view and the hold
            )
        assert ja._stop_own_run(job) == "not_running"
        assert ctx.solver_state["status"] == "completed"  # never overwritten to aborted
        assert not started[0][2].is_set()
    finally:
        _stop_all(started)
