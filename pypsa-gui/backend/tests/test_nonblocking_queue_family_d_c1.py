"""Issue 11 D-C1, queue families: the solve queue and GridSpine in the multi-family matrix.

`test_nonblocking_multi_family_d_c1.py` runs fake foreground (fg:), study (ad:) and
report (rpt:) handles together by flipping solver state. This file adds the solve
queue's two job kinds (a network `solve` and a `gridspine` study) on the queue's
REAL dispatcher threads: jobs are enqueued, claimed, run, aborted and persisted by
`SolveQueue` itself. Only the work inside a job is gated:

- `gridspine`: `gridspine_service.run_study_dir` is a fake that blocks until the
  test releases it and raises `StudyAborted` when the queue sets the stop event,
  so `_run_gridspine_job` is the real runner, claim to finish.
- `solve`: `_run_solve_job` is swapped for a runner built from the queue's own
  `_claim` and `_finish`, because the real one hydrates and saves a whole project.

Each kind passes lifecycle, cancellation and recovery beside the three native
families, and reads answer while a wait on any of the five is in flight. The ACL
cases for queue jobs (another actor, another project) are in
`test_lv11a_job_contract.py::test_acl_matrix` (family `sq`).
"""

from __future__ import annotations

import contextvars
import threading
import time
import uuid

import pytest
from fastapi import HTTPException

from harness import job_adapters as ja
from services import chat_service, chat_tools, gridspine_service
from services import solve_queue as SQ
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

STUDY_KEY = "fmea_sweep"
KINDS = ("solve", SQ.KIND_GRIDSPINE)
NATIVE = ("fg", "ad", "rpt")
BOUND = 10.0  # every wait in this file is bounded; none may hang CI


@pytest.fixture(autouse=True)
def _reset():
    ja._reset_for_tests()
    yield
    ja._reset_for_tests()


class _Gate:
    """One queue kind's gated work: started, released, exited."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.exited = threading.Event()
        self.supersede = False


def _hold(gate: _Gate, stop) -> bool:
    """Block until released or stopped; True when the stop event ended it."""
    gate.started.set()
    deadline = time.monotonic() + BOUND
    while time.monotonic() < deadline:
        if stop.is_set():
            return True
        if gate.release.wait(0.02):
            return False
    raise AssertionError("a gated queue job was never released or stopped")


@pytest.fixture
def matrix(baseline, monkeypatch):  # noqa: F811
    from gridspine.drivers.progress import StudyAborted
    from routers import simulation as sim

    ctx, _project_id, path = baseline
    actor = chat_tools.acting_user_id()
    gates = {kind: _Gate() for kind in KINDS}

    def fake_study(_study_dir, *, progress, stop_event):
        try:
            progress("screen", 0, 1)
            if _hold(gates[SQ.KIND_GRIDSPINE], stop_event):
                raise StudyAborted("stopped")
            progress("screen", 1, 1)
        finally:
            gates[SQ.KIND_GRIDSPINE].exited.set()

    def gated_solve(self, job):
        gate = gates["solve"]
        stop_event = threading.Event()
        try:
            claim = self._claim(job, stop_event, sim.BufferedLogQueue())
            if claim == "parked":
                return
            if claim == "cancelled":
                self._finish(job, "aborted")
                return
            if _hold(gate, stop_event):
                self._finish(job, "aborted")
            elif gate.supersede:
                # What `_run_solve_job` records when a newer run disowned it.
                with self._lock:
                    job.condition = "superseded"
                self._finish(job, "aborted")
            else:
                with self._lock:
                    job.condition = "optimal"
                self._finish(job, "completed")
        finally:
            gate.exited.set()

    monkeypatch.setattr(gridspine_service, "run_study_dir", fake_study)
    monkeypatch.setattr(SQ.SolveQueue, "_run_solve_job", gated_solve)
    monkeypatch.setattr(SQ, "MAX_CONCURRENT_SOLVES", len(KINDS))

    project = getattr(ctx, "project_uuid", None)
    with ctx.solver_state_lock:
        ctx.solver_state.update(
            status="running",
            kind="lopf",
            objective=None,
            condition=None,
            thread=threading.Thread(),
        )
        ctx.solver_state[STUDY_KEY] = {
            "status": "running",
            "stage": "sweep",
            "iterations": [],
            "started_at": time.time(),
        }
        ctx.solver_state["report_job"] = {
            "status": "running",
            "report_id": "rep-1",
            "mode": "generate",
            "section": "executive_summary",
            "error": None,
            "started_at": time.time(),
        }
    handles = {
        "fg": ja.register_foreground_solve(
            tool_name="run_simulation",
            tool_use_id="tu-fg",
            owner_user_id=actor,
            project_uuid=project,
            kind="lopf",
        ),
        "ad": ja.register_study_job(
            study_key=STUDY_KEY,
            tool_name="run_fmea_sweep",
            tool_use_id="tu-ad",
            owner_user_id=actor,
            project_uuid=project,
        ),
        "rpt": ja.register_report_job(
            tool_name="generate_report",
            tool_use_id="tu-rpt",
            report_id="rep-1",
            owner_user_id=actor,
            project_uuid=project,
        ),
    }
    session = chat_service.ChatSession()
    chat_tools.set_chat_session(session)
    enqueued: list[uuid.UUID] = []

    def enqueue(kind):
        """Enqueue and persist the row, as the enqueue routes and tools do."""
        from services import solve_job_store

        was_paused = not SQ.solve_queue._resumed.is_set()
        SQ.solve_queue.pause()  # the row lands before the dispatcher can pop it
        try:
            job = SQ.solve_queue.enqueue(
                "Tool Baseline",
                project_key=ctx.registry_key,
                storage_dir=str(path),
                kind=kind,
            )
            solve_job_store.record_enqueued(
                job, enqueued_by_user_id=uuid.UUID(actor), solver_config_json=None
            )
            enqueued.append(job.id)
        finally:
            if not was_paused:
                SQ.solve_queue.resume()
        return str(job.id)

    def finish_native(family):
        with ctx.solver_state_lock:
            if family == "fg":
                ctx.solver_state.update(status="completed", objective=1.0)
            elif family == "ad":
                ctx.solver_state[STUDY_KEY]["status"] = "done"
            else:
                ctx.solver_state["report_job"].update(status="done", version=1)

    try:
        yield {
            "ctx": ctx,
            "actor": actor,
            "gates": gates,
            "handles": handles,
            "session": session,
            "enqueue": enqueue,
            "finish_native": finish_native,
        }
    finally:
        # Stop this test's own jobs before the queue may start anything: a job
        # left queued by a failed test must not run after the fakes are undone.
        for job_id in enqueued:
            SQ.solve_queue.abort(job_id)
        for gate in gates.values():
            gate.release.set()
        for family in NATIVE:
            finish_native(family)
        SQ.solve_queue.resume()
        alive = [
            k
            for k, g in gates.items()
            if g.started.is_set() and not g.exited.wait(BOUND)
        ]
        with SQ.solve_queue._lock:
            for job_id in enqueued:
                SQ.solve_queue._jobs.pop(job_id, None)
        with ctx.solver_state_lock:
            ctx.solver_state.update(status="idle", thread=None)
        assert not alive, f"gated queue workers outlived the test: {alive}"


def _start_both_queue_kinds(m) -> dict[str, str]:
    """Both queue kinds running on their own dispatcher threads."""
    ids = {kind: m["enqueue"](kind) for kind in KINDS}
    for kind in KINDS:
        assert m["gates"][kind].started.wait(BOUND), f"{kind} never started"
    for kind, job_id in ids.items():
        assert _view(m, job_id)["status"] == "running", kind
    return ids


def _view(m, job_id):
    return ja.job_status(job_id, actor_id=m["actor"])


def _wait_in_thread(job_id, timeout):
    box: dict = {}
    run_ctx = contextvars.copy_context()

    def _run():
        try:
            box["out"] = run_ctx.run(chat_tools.wait_for_job, job_id, timeout)
        except Exception as exc:  # noqa: BLE001 — surfaced to the asserting test
            box["error"] = exc

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread, box


def _await_wait_started(session, job_id):
    deadline = time.monotonic() + BOUND
    while time.monotonic() < deadline:
        with session._lock:
            progress = session.job_wait_progress
        if progress and progress.get("job_id") == job_id:
            return progress
        time.sleep(0.02)
    raise AssertionError("wait_for_job never published progress")


def _dispatch(session, name, args=None):
    frames = list(
        chat_service._dispatch_real_tool_call(
            session, {"id": f"tu-{name}", "name": name, "input": args or {}}, []
        )
    )
    return {ev: p for ev, p in frames}


def _assert_reads_answer(session):
    t0 = time.monotonic()
    status = _dispatch(session, "get_simulation_status")
    assert "tool_result" in status and "tool_error" not in status
    nav = _dispatch(session, "ui_open_panel", {"panel_id": "results"})
    assert "tool_error" not in nav
    event = nav.get("ui_event") or nav["tool_result"]["result"]
    assert event["kind"] == "navigate" and event["panel_id"] == "results"
    runs = _dispatch(session, "list_project_runs")
    assert "tool_result" in runs and "tool_error" not in runs
    # The waits run 20 s; a read that answers in under 5 s did not wait on them.
    assert time.monotonic() - t0 < 5.0, "reads waited on the in-flight wait"


def _assert_still_running(m, queue_ids, native=NATIVE):
    for kind, job_id in queue_ids.items():
        view = _view(m, job_id)
        assert (view["status"], view["terminal"]) == ("running", False), kind
    for family in native:
        probe = chat_tools.wait_for_job(m["handles"][family], 0)
        assert probe["terminal"] is False and probe["timed_out"] is True, family


# ── lifecycle ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", KINDS)
def test_a_queue_job_runs_its_lifecycle_beside_every_other_family(matrix, kind):
    m = matrix
    SQ.solve_queue.pause()
    job_id = m["enqueue"](kind)
    queued = _view(m, job_id)
    assert (queued["family"], queued["kind"], queued["status"]) == (
        "solve_queue",
        kind,
        "queued",
    )
    assert (queued["terminal"], queued["outcome"]) == (False, None)
    SQ.solve_queue.resume()
    assert m["gates"][kind].started.wait(BOUND)
    running = _view(m, job_id)
    assert running["status"] == "running" and running["cursor"] > queued["cursor"]
    assert running["result_revision"] is None

    thread, box = _wait_in_thread(job_id, 20)
    _await_wait_started(m["session"], job_id)
    _assert_reads_answer(m["session"])
    assert thread.is_alive(), "the wait returned before the job finished"
    _assert_still_running(m, {})

    m["gates"][kind].release.set()
    thread.join(timeout=BOUND)
    assert not thread.is_alive() and "error" not in box, box
    out = box["out"]
    assert (out["terminal"], out["completed"], out["timed_out"]) == (True, True, False)
    assert (out["outcome"], out["warnings"]) == ("succeeded", [])
    assert m["gates"][kind].exited.wait(BOUND)
    done = _view(m, job_id)
    assert (done["status"], done["outcome"], done["terminal"]) == (
        "completed",
        "succeeded",
        True,
    )
    assert done["cursor"] > running["cursor"]
    assert done["result_revision"].startswith(f"queue:{job_id}@")
    _assert_still_running(m, {})  # no native family finished with it


@pytest.mark.parametrize("waited", NATIVE)
def test_waiting_on_a_native_family_leaves_both_queue_kinds_running(matrix, waited):
    m = matrix
    queue_ids = _start_both_queue_kinds(m)
    thread, box = _wait_in_thread(m["handles"][waited], 5)
    _await_wait_started(m["session"], m["handles"][waited])
    _assert_reads_answer(m["session"])
    _assert_still_running(m, queue_ids)

    m["finish_native"](waited)
    thread.join(timeout=BOUND)
    assert not thread.is_alive() and "error" not in box, box
    assert box["out"]["terminal"] is True and box["out"]["completed"] is True
    _assert_still_running(m, queue_ids, [f for f in NATIVE if f != waited])


@pytest.mark.parametrize("kind", KINDS)
def test_finishing_one_queue_kind_leaves_the_other_running(matrix, kind):
    m = matrix
    queue_ids = _start_both_queue_kinds(m)
    other = next(k for k in KINDS if k != kind)
    m["gates"][kind].release.set()
    out = chat_tools.wait_for_job(queue_ids[kind], BOUND)
    assert out["terminal"] is True and out["outcome"] == "succeeded"
    _assert_still_running(m, {other: queue_ids[other]})


# ── cancellation ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", KINDS)
def test_cancel_job_stops_only_that_queue_job_and_its_worker_exits(matrix, kind):
    m = matrix
    queue_ids = _start_both_queue_kinds(m)
    other = next(k for k in KINDS if k != kind)
    out = ja.cancel_job(queue_ids[kind], actor_id=m["actor"], settle_seconds=BOUND)
    assert out["cancel"] == "cancelled", out
    assert (out["job"]["status"], out["job"]["outcome"]) == ("aborted", "cancelled")
    assert m["gates"][kind].exited.wait(BOUND), "the cancelled worker kept running"
    assert not m["gates"][kind].release.is_set()  # it was the stop, not a release
    _assert_still_running(m, {other: queue_ids[other]})
    again = ja.cancel_job(queue_ids[kind], actor_id=m["actor"])
    assert again["cancel"] == "already_finished"


@pytest.mark.parametrize("kind", KINDS)
def test_cancelling_a_wait_on_a_queue_job_stops_no_job(matrix, kind):
    m = matrix
    queue_ids = _start_both_queue_kinds(m)
    session = m["session"]
    thread, box = _wait_in_thread(queue_ids[kind], 20)
    _await_wait_started(session, queue_ids[kind])
    session.abort_event.set()
    thread.join(timeout=BOUND)
    session.abort_event.clear()
    assert not thread.is_alive() and "error" not in box, box
    assert (box["out"]["wait_cancelled"], box["out"]["terminal"]) == (True, False)
    assert "solve_queue_abort" in box["out"]["note"]
    _assert_still_running(m, queue_ids)
    _assert_reads_answer(session)


def test_a_superseded_queue_solve_reads_interrupted_not_cancelled(matrix):
    m = matrix
    m["gates"]["solve"].supersede = True
    job_id = m["enqueue"]("solve")
    assert m["gates"]["solve"].started.wait(BOUND)
    m["gates"]["solve"].release.set()
    out = chat_tools.wait_for_job(job_id, BOUND)
    assert (out["terminal"], out["outcome"], out["warnings"]) == (
        True,
        "interrupted",
        ["outcome_superseded"],
    )
    view = _view(m, job_id)
    assert (view["status"], view["outcome"], view["warnings"]) == (
        "aborted",
        "interrupted",
        ["outcome_superseded"],
    )
    assert view["result_revision"] is None


def _run_to_success(m, kind) -> str:
    job_id = m["enqueue"](kind)
    assert m["gates"][kind].started.wait(BOUND)
    m["gates"][kind].release.set()
    return job_id


# ── recovery ─────────────────────────────────────────────────────────────────


def _forget(job_id):
    """Lose this process's memory of the job: the queue's and the adapter's.

    Once its row is terminal: `_finish` flips the live job before it writes the
    row, so a wait can return between the two. Memory lost in that window
    leaves a live row, which the boot reconcile reads as `interrupted`.
    """
    from services import solve_job_store

    deadline = time.monotonic() + BOUND
    while (solve_job_store.load_job(uuid.UUID(job_id)) or {}).get(
        "status"
    ) not in SQ._TERMINAL:
        assert time.monotonic() < deadline, "the job's terminal row never landed"
        time.sleep(0.02)
    with SQ.solve_queue._lock:
        SQ.solve_queue._jobs.pop(uuid.UUID(job_id), None)
    ja._reset_for_tests()


@pytest.mark.parametrize("kind", KINDS)
def test_a_finished_queue_job_recovers_from_its_row_after_memory_is_lost(matrix, kind):
    m = matrix
    job_id = _run_to_success(m, kind)
    assert chat_tools.wait_for_job(job_id, BOUND)["outcome"] == "succeeded"
    before = _view(m, job_id)
    _forget(job_id)
    assert SQ.solve_queue.get_job(uuid.UUID(job_id)) is None
    after = _view(m, job_id)
    assert (after["status"], after["outcome"], after["terminal"]) == (
        "completed",
        "succeeded",
        True,
    )
    assert after["result_revision"] == before["result_revision"]
    waited = chat_tools.wait_for_job(job_id, 0)
    assert (waited["terminal"], waited["outcome"]) == (True, "succeeded")


def test_a_superseded_solve_recovers_as_interrupted_from_its_row(matrix):
    m = matrix
    m["gates"]["solve"].supersede = True
    job_id = _run_to_success(m, "solve")
    chat_tools.wait_for_job(job_id, BOUND)
    _forget(job_id)
    view = _view(m, job_id)
    assert (view["outcome"], view["warnings"]) == (
        "interrupted",
        ["outcome_superseded"],
    )


def _rewrite_row(job_id, status):
    from db.models import SolveJobRow
    from db.session import SessionLocal

    with SessionLocal() as db:
        row = db.get(SolveJobRow, uuid.UUID(job_id))
        if status is None:
            db.delete(row)
        else:
            row.status = status
        db.commit()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "status", ["mystery", "", None], ids=["unknown", "no_status", "no_row"]
)
def test_a_recovered_row_that_proves_nothing_never_reads_succeeded(
    matrix, status, kind
):
    m = matrix
    job_id = _run_to_success(m, kind)
    assert chat_tools.wait_for_job(job_id, BOUND)["outcome"] == "succeeded"
    _forget(job_id)
    _rewrite_row(job_id, status)
    if status is None:
        with pytest.raises(HTTPException) as exc:
            _view(m, job_id)
        assert exc.value.status_code == 404
        assert "job_not_found" in str(exc.value.detail)
        return
    view = _view(m, job_id)
    assert view["outcome"] == "unknown" and view["terminal"] is False
    assert view["result_revision"] is None
    waited = chat_tools.wait_for_job(job_id, 0)
    assert waited["outcome"] == "unknown" and waited["completed"] is False


@pytest.mark.parametrize("finished", [None, float("nan"), float("inf")])
def test_a_queue_revision_without_a_finite_finish_time_is_still_read(finished):
    """A row with no usable finish time is shown as it is, never a raised view."""
    job_id = str(uuid.uuid4())
    revision = ja._queue_result_revision({"id": job_id, "finished_at": finished})
    assert revision == f"queue:{job_id}@{finished}"


def test_a_queue_revision_is_the_same_from_memory_and_from_its_row():
    """Deterministic twin of the recovery test: a finish time with digits past the
    microsecond reads back from the row (stored by `solve_job_store._dt`, read by
    `solve_queue._row_epoch`, naive as SQLite returns it) under the same revision."""
    from services import solve_job_store

    job_id = str(uuid.uuid4())
    live = 1764000000.7742257
    stored = solve_job_store._dt(live).replace(tzinfo=None)
    recovered = SQ._row_epoch(stored)
    assert recovered != live  # the row really loses digits
    assert ja._queue_result_revision(
        {"id": job_id, "finished_at": live}
    ) == ja._queue_result_revision({"id": job_id, "finished_at": recovered})
