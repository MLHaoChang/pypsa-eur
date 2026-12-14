# ruff: noqa: F811
"""A3.6 (AA 43 slice 1): the solve-queue tools are read back from the queue's
memory and its persisted rows. A successful return whose queue state is not the
one the request asks for is not completed.

The right state is made by the real tool on a PAUSED queue (the dispatcher
claims nothing), the wrong one by the test. Job statuses the dispatcher would
set are set by hand and mirrored to the table.
"""

import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from db.models import Project, SolveJobRow, User
from harness import effect_map, outcomes
from harness import solve_queue_readback as sr
from routers import solve_queue as routes
from services import chat_tools, project_registry, solve_job_store
from services import solve_queue as sq
from tests.test_campus_run_queue import _clean_queue, hub  # noqa: F401

TOOLS = {
    "solve_queue_abort",
    "solve_queue_cancel_queued",
    "solve_queue_clear_finished",
    "solve_queue_dismiss",
    "solve_queue_enqueue",
    "solve_queue_requeue",
}
NAME = "Queue Hub"
CFG = '{"solver": "highs"}'


def _check(verdict, outcome, reason=None):
    assert (verdict["outcome"], verdict["reason"]) == (outcome, reason), verdict


def _local(verdict):
    assert verdict["check"] == "process_local"


def test_the_queue_tools_are_exactly_these_and_verified():
    assert outcomes.SOLVE_QUEUE_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
    # not on the queue's own store: left for a later slice
    for tool in ("cancel_job", "force_reset_simulation"):
        assert effect_map.EFFECTS[tool] == "unverified"
        assert tool not in outcomes.WRITE_TOOLS


# ── a paused queue with real rows ────────────────────────────────────────────


@pytest.fixture
def env(hub, monkeypatch, second_identity, _auth_db):
    db, user, project = hub
    _engine, session_local = _auth_db
    with session_local() as clean:
        clean.query(SolveJobRow).delete()
        clean.commit()
    sq.solve_queue.pause()
    monkeypatch.setattr(routes, "_refuse_unlocated", lambda key, folder: None)
    chat_tools.set_acting_user(str(user.id))
    other = db.get(User, second_identity["user_id"])
    foreign = _project(db, other, "Foreign Hub")
    near = _project(db, user, f"{NAME} 2")
    yield SimpleNamespace(
        db=db, user=user, project=project, other=other, foreign=foreign, near=near
    )
    chat_tools.set_acting_user(None)


def _project(db, user, name):
    project_registry.create_root(db, user, name)
    project = db.query(Project).filter_by(name=name).one()
    folder = project_registry.project_dir(project)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "network.nc").write_bytes(b"nc")
    return project


def _job(project, user, status="queued", config=CFG):
    """A job of the project as the route queues it, set to `status` by hand."""
    job, created = sq.solve_queue.enqueue_unique(
        project.name,
        project_key=project_registry.registry_key(project),
        storage_dir=str(project_registry.project_dir(project)),
        solver_config_json=config,
        enqueued_by_user_id=user.id,
    )
    assert created
    return _set(job, status)


def _set(job, status):
    with sq.solve_queue._lock:
        job.status = status
        if status == "running":
            job.stop_event = threading.Event()
        if status in sq._TERMINAL:
            job.finished_at = 1.0
    assert solve_job_store.record_status(job)
    return job


def _id(job):
    return str(job.id)


def _row(job):
    with SolveJobRowSession() as db:
        return db.get(SolveJobRow, job.id)


def SolveJobRowSession():
    from db.session import SessionLocal

    return SessionLocal()


def _go(tool, args, call=None):
    note = outcomes.note_write(tool, args)
    call = call or getattr(chat_tools, tool)
    call(**args)
    return note, outcomes.project_write(note)


# ── solve_queue_enqueue ──────────────────────────────────────────────────────


def test_a_queued_project_is_completed(env):
    note, out = _go("solve_queue_enqueue", {"project_id": NAME})
    _check(out, "completed")
    assert out["version"] == outcomes.VERSION


def test_a_return_with_nothing_queued_is_failed(env):
    _note, out = _go(
        "solve_queue_enqueue", {"project_id": NAME}, lambda **k: {"id": "x"}
    )
    _check(out, "failed", "not_as_requested")


def test_the_job_of_another_project_under_a_similar_name_is_not_it(env):
    """Probe: the new row must name the REQUESTED project's key."""
    _note, out = _go(
        "solve_queue_enqueue",
        {"project_id": NAME},
        lambda **k: _job(env.near, env.user),
    )
    _check(out, "failed", "not_as_requested")


def test_the_job_of_another_orgs_project_is_not_it(env):
    _note, out = _go(
        "solve_queue_enqueue",
        {"project_id": NAME},
        lambda **k: _job(env.foreign, env.other),
    )
    _check(out, "failed", "not_as_requested")


def test_a_job_of_the_project_queued_by_another_user_is_partial(env):
    _note, out = _go(
        "solve_queue_enqueue",
        {"project_id": NAME},
        lambda **k: _job(env.project, env.other),
    )
    _check(out, "partial", "not_as_requested")


def test_a_job_of_the_project_in_the_wrong_kind_of_config_is_partial(env, monkeypatch):
    monkeypatch.setattr(routes, "config_snapshot", lambda k, d: CFG)
    _note, out = _go(
        "solve_queue_enqueue",
        {"project_id": NAME},
        lambda **k: _job(env.project, env.user, config='{"solver": "gurobi"}'),
    )
    _check(out, "partial", "not_as_requested")


def test_the_note_does_not_call_the_routes_snapshot_hook(env, monkeypatch):
    """The route takes its snapshot under the held locks; the note must not
    go through that hook (tests/test_harness_envelope_atomic.py spies on it)."""
    calls = []
    monkeypatch.setattr(routes, "_config_snapshot_for", lambda *a: calls.append(a))
    note = outcomes.note_write("solve_queue_enqueue", {"project_id": NAME})
    assert "want" in note
    assert calls == []


def test_a_config_the_route_cannot_name_is_not_compared(env, monkeypatch):
    monkeypatch.setattr(routes, "config_snapshot", lambda k, d: None)
    _note, out = _go(
        "solve_queue_enqueue",
        {"project_id": NAME},
        lambda **k: _job(env.project, env.user, config='{"any": 1}'),
    )
    _check(out, "completed")


def test_a_row_and_a_resident_job_that_disagree_on_the_project_are_partial(env):
    def split(**k):
        job = _job(env.project, env.user)
        with sq.solve_queue._lock:
            job.project_key = project_registry.registry_key(env.near)

    _note, out = _go("solve_queue_enqueue", {"project_id": NAME}, split)
    _check(out, "partial", "not_as_requested")


def test_two_new_jobs_of_the_project_are_partial(env):
    def twice(**k):
        _set(_job(env.project, env.user), "failed")
        _job(env.project, env.user)

    _note, out = _go("solve_queue_enqueue", {"project_id": NAME}, twice)
    _check(out, "partial", "wrong_count")


def test_a_job_already_active_for_the_project_is_uncertain(env):
    _job(env.project, env.user)
    note, out = _go("solve_queue_enqueue", {"project_id": NAME})
    assert note["want"]["active"]
    _check(out, "uncertain", "not_as_requested")


def test_a_job_the_dispatcher_already_finished_still_counts(env):
    _note, out = _go(
        "solve_queue_enqueue",
        {"project_id": NAME},
        lambda **k: _set(_job(env.project, env.user), "failed"),
    )
    _check(out, "completed")


def test_a_job_held_in_memory_but_not_saved_is_uncertain(env):
    def unsaved(**k):
        job = _job(env.project, env.user)
        with SolveJobRowSession() as db:
            db.query(SolveJobRow).filter_by(id=job.id).delete()
            db.commit()

    _note, out = _go("solve_queue_enqueue", {"project_id": NAME}, unsaved)
    _check(out, "uncertain", "not_as_requested")


def test_a_saved_job_the_queue_forgot_is_judged_by_its_row(env):
    def forgotten(**k):
        _job(env.project, env.user)
        sq.solve_queue.reset_for_tests()
        sq.solve_queue.pause()

    _note, out = _go("solve_queue_enqueue", {"project_id": NAME}, forgotten)
    _check(out, "completed")


@pytest.mark.parametrize("name", ["No Such Project", None, ""])
def test_an_unknown_project_is_refused_and_a_return_changes_nothing(env, name):
    note = outcomes.note_write("solve_queue_enqueue", {"project_id": name})
    assert note["refused"] is True
    _check(outcomes.project_write(note), "failed", "not_as_requested")


def test_a_refused_call_that_queued_something_is_uncertain(env):
    note = outcomes.note_write("solve_queue_enqueue", {"project_id": "No Such"})
    _job(env.project, env.user)
    _check(outcomes.project_write(note), "uncertain", "not_as_requested")


def test_another_orgs_project_is_not_found(env):
    note = outcomes.note_write("solve_queue_enqueue", {"project_id": "Foreign Hub"})
    assert note["refused"] is True


def test_a_raising_enqueue_that_changed_nothing_is_failed(env):
    note = outcomes.note_write("solve_queue_enqueue", {"project_id": NAME})
    _check(outcomes.project_raised(note), "failed")


def test_a_raising_enqueue_that_queued_a_job_is_uncertain(env):
    note = outcomes.note_write("solve_queue_enqueue", {"project_id": NAME})
    _job(env.project, env.user)
    _check(outcomes.project_raised(note), "uncertain", "changed_before_error")


# ── solve_queue_requeue ──────────────────────────────────────────────────────


def test_a_requeued_job_is_completed(env):
    source = _job(env.project, env.user, "failed")
    _note, out = _go("solve_queue_requeue", {"job_id": _id(source)})
    _check(out, "completed")


def test_a_requeue_of_a_job_the_queue_forgot_reads_its_row(env):
    source = _job(env.project, env.user, "failed")
    sq.solve_queue.reset_for_tests()
    sq.solve_queue.pause()
    _note, out = _go("solve_queue_requeue", {"job_id": _id(source)})
    _check(out, "completed")


def test_a_job_of_another_project_is_not_the_requeue(env):
    source = _job(env.project, env.user, "failed")
    _note, out = _go(
        "solve_queue_requeue",
        {"job_id": _id(source)},
        lambda **k: _job(env.near, env.user),
    )
    _check(out, "failed", "not_as_requested")


def test_a_requeue_with_another_config_than_the_sources_is_partial(env):
    source = _job(env.project, env.user, "failed")
    _note, out = _go(
        "solve_queue_requeue",
        {"job_id": _id(source)},
        lambda **k: _job(env.project, env.user, config='{"other": 1}'),
    )
    _check(out, "partial", "not_as_requested")


def test_a_requeue_of_a_source_without_a_config_wants_none(env):
    source = _job(env.project, env.user, "failed", config=None)
    _note, out = _go(
        "solve_queue_requeue",
        {"job_id": _id(source)},
        lambda **k: _job(env.project, env.user, config=CFG),
    )
    _check(out, "partial", "not_as_requested")


@pytest.mark.parametrize("status", ["queued", "running"])
def test_a_job_not_finished_is_not_requeued(env, status):
    source = _job(env.project, env.user, status)
    note = outcomes.note_write("solve_queue_requeue", {"job_id": _id(source)})
    assert note["refused"] is True


@pytest.mark.parametrize(
    "job_id", ["nope", None, "6f1d2c3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f"]
)
def test_a_malformed_or_unknown_job_id_is_refused(env, job_id):
    note = outcomes.note_write("solve_queue_requeue", {"job_id": job_id})
    assert note["refused"] is True
    _check(outcomes.project_write(note), "failed", "not_as_requested")


def test_a_job_of_another_org_is_not_visible_to_requeue(env):
    source = _job(env.foreign, env.other, "failed")
    note = outcomes.note_write("solve_queue_requeue", {"job_id": _id(source)})
    assert note["refused"] is True


def test_a_job_without_a_project_key_is_not_visible_outside_local_mode(env):
    job, _ = sq.solve_queue.enqueue_unique("Legacy", enqueued_by_user_id=env.user.id)
    _set(job, "failed")
    note = outcomes.note_write("solve_queue_requeue", {"job_id": _id(job)})
    assert note["refused"] is True


# ── solve_queue_abort ────────────────────────────────────────────────────────


def _abort(job):
    return _go("solve_queue_abort", {"job_id": _id(job)})


def test_an_aborted_queued_job_is_cancelled(env):
    _note, out = _abort(_job(env.project, env.user))
    _check(out, "cancelled")
    _local(out)


def test_an_abort_of_a_running_job_with_the_stop_set_is_cancel_requested(env):
    _note, out = _abort(_job(env.project, env.user, "running"))
    _check(out, "cancel_requested", "stop_unconfirmed")
    _local(out)


def test_a_running_job_the_worker_settled_aborted_is_cancelled(env):
    job = _job(env.project, env.user, "running")
    _note, out = _go(
        "solve_queue_abort",
        {"job_id": _id(job)},
        lambda **k: _set(job, "aborted"),
    )
    _check(out, "cancelled")


_UNPROVEN = [
    k
    for k in sq.KINDS
    if k not in (sq.KIND_SOLVE, sq.KIND_GRIDSPINE, sq.KIND_PROFILE_GEN)
]
_PROVEN = [sq.KIND_SOLVE, sq.KIND_GRIDSPINE, sq.KIND_PROFILE_GEN]


def _settled(env, kind, started):
    """A running job of `kind` the worker then settles `aborted` (started or not)."""
    job = _job(env.project, env.user, "running")
    with sq.solve_queue._lock:
        job.kind = kind
        job.started_at = 5.0 if started else None
    return job


@pytest.mark.parametrize("kind", _PROVEN)
def test_a_started_job_of_a_kind_that_aborts_after_its_work_is_cancelled(env, kind):
    job = _settled(env, kind, True)
    _note, out = _go(
        "solve_queue_abort", {"job_id": _id(job)}, lambda **k: _set(job, "aborted")
    )
    _check(out, "cancelled")


@pytest.mark.parametrize("kind", _UNPROVEN)
def test_a_started_job_of_another_kind_is_only_cancel_requested(env, kind):
    job = _settled(env, kind, True)
    _note, out = _go(
        "solve_queue_abort", {"job_id": _id(job)}, lambda **k: _set(job, "aborted")
    )
    _check(out, "cancel_requested", "stop_unconfirmed")
    _local(out)


@pytest.mark.parametrize("kind", sq.KINDS)
def test_a_job_of_any_kind_that_never_started_is_cancelled(env, kind):
    job = _job(env.project, env.user)
    with sq.solve_queue._lock:
        job.kind = kind
    _note, out = _abort(job)
    _check(out, "cancelled")


def test_an_abort_of_another_job_leaves_the_requested_one_failed(env):
    """Probe: bound to the id the model gave, not to whichever job was aborted."""
    asked = _job(env.project, env.user)
    other = _job(env.near, env.user)
    _note, out = _go(
        "solve_queue_abort",
        {"job_id": _id(asked)},
        lambda **k: chat_tools.solve_queue_abort(_id(other)),
    )
    _check(out, "failed", "not_as_requested")
    _local(out)


def test_an_abort_that_stopped_nothing_is_failed(env):
    job = _job(env.project, env.user, "running")
    _note, out = _go("solve_queue_abort", {"job_id": _id(job)}, lambda **k: {"id": 1})
    _check(out, "failed", "not_as_requested")
    _local(out)


def test_an_abort_whose_row_never_saved_is_partial(env, monkeypatch):
    job = _job(env.project, env.user)
    monkeypatch.setattr(solve_job_store, "record_status", lambda j: False)
    _note, out = _abort(job)
    _check(out, "partial", "not_as_requested")


def test_a_job_that_ended_its_own_way_meanwhile_is_uncertain_not_failed(env):
    job = _job(env.project, env.user, "running")
    _note, out = _go(
        "solve_queue_abort",
        {"job_id": _id(job)},
        lambda **k: _set(job, "completed"),
    )
    _check(out, "uncertain", "not_as_requested")


@pytest.mark.parametrize("status", sorted(sq._TERMINAL))
def test_an_abort_of_a_finished_job_is_failed(env, status):
    _note, out = _abort(_job(env.project, env.user, status))
    _check(out, "failed", "not_as_requested")


def test_a_queue_that_forgot_the_job_is_uncertain(env, caplog):
    job = _job(env.project, env.user, "running")
    note = outcomes.note_write("solve_queue_abort", {"job_id": _id(job)})
    sq.solve_queue.reset_for_tests()
    sq.solve_queue.pause()
    caplog.clear()
    out = outcomes.project_write(note)
    _check(out, "uncertain", "readback_failed")
    _local(out)
    assert not caplog.records  # a verdict, not the classify catch-all


def test_a_job_that_is_only_a_row_is_failed_when_finished_and_uncertain_when_live(env):
    done = _job(env.project, env.user, "interrupted")
    live = _job(env.near, env.user, "running")
    sq.solve_queue.reset_for_tests()
    sq.solve_queue.pause()
    _check(
        outcomes.project_write(
            outcomes.note_write("solve_queue_abort", {"job_id": _id(done)})
        ),
        "failed",
        "not_as_requested",
    )
    note = outcomes.note_write("solve_queue_abort", {"job_id": _id(live)})
    _check(outcomes.project_write(note), "uncertain", "readback_failed")


@pytest.mark.parametrize(
    "job_id", ["nope", None, "6f1d2c3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f"]
)
def test_an_abort_of_an_unknown_or_malformed_id_is_refused(env, job_id):
    note = outcomes.note_write("solve_queue_abort", {"job_id": job_id})
    assert note["refused"] is True
    out = outcomes.project_write(note)
    _check(out, "failed", "not_as_requested")
    _local(out)


def test_a_job_of_another_org_is_refused(env):
    job = _job(env.foreign, env.other)
    note = outcomes.note_write("solve_queue_abort", {"job_id": _id(job)})
    assert note["refused"] is True


def test_a_viewer_may_not_abort_a_resident_job(env, monkeypatch):
    job = _job(env.project, env.user)
    monkeypatch.setattr(routes, "_job_view_only", lambda db, user, j: True)
    assert outcomes.note_write("solve_queue_abort", {"job_id": _id(job)})["refused"]
    monkeypatch.setattr(routes, "_job_view_only", lambda db, user, j: False)
    assert "refused" not in outcomes.note_write(
        "solve_queue_abort", {"job_id": _id(job)}
    )


def test_a_raising_abort_is_failed_unchanged_and_uncertain_changed(env):
    job = _job(env.project, env.user)
    note = outcomes.note_write("solve_queue_abort", {"job_id": _id(job)})
    out = outcomes.project_raised(note)
    _check(out, "failed")
    _local(out)
    sq.solve_queue.abort(job.id)
    _check(outcomes.project_raised(note), "uncertain", "changed_before_error")


# ── solve_queue_cancel_queued ────────────────────────────────────────────────


def _cancel_queued():
    return _go("solve_queue_cancel_queued", {})


def test_every_queued_job_the_caller_may_cancel_is_cancelled(env):
    first = _job(env.project, env.user)
    second = _job(env.near, env.user)
    running = _job(env.project, env.user, "running") if False else None
    _note, out = _cancel_queued()
    _check(out, "cancelled")
    _local(out)
    assert sq.solve_queue._jobs[first.id].status == "aborted" and running is None
    assert sq.solve_queue._jobs[second.id].status == "aborted"


def test_no_queued_job_is_a_no_op_not_completed(env):
    note, out = _cancel_queued()
    assert note["want"]["candidates"] == set()
    _check(out, "failed", "nothing_to_cancel")
    _local(out)


def test_nothing_to_cancel_with_the_queue_moving_meanwhile_is_uncertain(env):
    _note, out = _go(
        "solve_queue_cancel_queued", {}, lambda **k: _job(env.near, env.other)
    )
    _check(out, "uncertain", "not_as_requested")


def test_a_sweep_that_cancelled_nothing_is_failed(env):
    _job(env.project, env.user)
    _note, out = _go("solve_queue_cancel_queued", {}, lambda **k: {"cancelled": 1})
    _check(out, "failed", "not_as_requested")


def test_a_sweep_that_cancelled_some_is_partial(env):
    first, second = _job(env.project, env.user), _job(env.near, env.user)
    _note, out = _go(
        "solve_queue_cancel_queued",
        {},
        lambda **k: sq.solve_queue.cancel_if_queued(first.id),
    )
    _check(out, "partial", "not_as_requested")
    assert second.status == "queued"


def test_a_sweep_whose_rows_never_saved_is_partial(env, monkeypatch):
    _job(env.project, env.user)
    monkeypatch.setattr(solve_job_store, "record_status", lambda j: False)
    _note, out = _cancel_queued()
    _check(out, "partial", "not_as_requested")


def test_a_job_the_dispatcher_claimed_first_is_uncertain(env):
    job = _job(env.project, env.user)
    _note, out = _go("solve_queue_cancel_queued", {}, lambda **k: _set(job, "running"))
    _check(out, "uncertain", "not_as_requested")


def test_a_job_the_queue_forgot_is_uncertain(env):
    _job(env.project, env.user)

    def forget(**k):
        sq.solve_queue.reset_for_tests()
        sq.solve_queue.pause()

    _note, out = _go("solve_queue_cancel_queued", {}, forget)
    _check(out, "uncertain", "readback_failed")
    _local(out)


def test_a_job_the_caller_may_not_cancel_aborted_anyway_is_partial_extra(env):
    mine = _job(env.project, env.user)
    theirs = _job(env.foreign, env.other)
    note, out = _go(
        "solve_queue_cancel_queued",
        {},
        lambda **k: [sq.solve_queue.cancel_if_queued(j.id) for j in (mine, theirs)],
    )
    assert note["want"]["candidates"] == {_id(mine)}
    _check(out, "partial", "extra_edits")
    assert out["paths_extra"] == [_id(theirs)]


def test_a_running_job_stopped_by_the_sweep_is_partial_extra(env):
    mine = _job(env.project, env.user)
    running = _job(env.near, env.user, "running")

    def both(**k):
        sq.solve_queue.cancel_if_queued(mine.id)
        sq.solve_queue.abort(running.id)

    _note, out = _go("solve_queue_cancel_queued", {}, both)
    _check(out, "partial", "extra_edits")
    assert out["paths_extra"] == [_id(running)]


def test_a_viewers_queued_job_is_not_a_candidate(env, monkeypatch):
    _job(env.project, env.user)
    monkeypatch.setattr(routes, "_job_view_only", lambda db, user, j: True)
    note = outcomes.note_write("solve_queue_cancel_queued", {})
    assert note["want"]["candidates"] == set()
    monkeypatch.setattr(routes, "_job_view_only", lambda db, user, j: False)
    assert (
        len(outcomes.note_write("solve_queue_cancel_queued", {})["want"]["candidates"])
        == 1
    )


def test_a_queued_job_the_caller_may_not_abort_is_not_a_candidate(env, monkeypatch):
    _job(env.project, env.user)
    monkeypatch.setattr(routes, "_may_abort", lambda db, user, j: False)
    assert (
        outcomes.note_write("solve_queue_cancel_queued", {})["want"]["candidates"]
        == set()
    )


def test_a_raising_sweep_reads_by_what_changed(env):
    job = _job(env.project, env.user)
    note = outcomes.note_write("solve_queue_cancel_queued", {})
    out = outcomes.project_raised(note)
    _check(out, "failed")
    _local(out)
    sq.solve_queue.cancel_if_queued(job.id)
    _check(outcomes.project_raised(note), "uncertain", "changed_before_error")


# ── solve_queue_clear_finished ───────────────────────────────────────────────


@pytest.fixture
def admin(env, _auth_db):
    _engine, session_local = _auth_db
    with session_local() as db:
        db.get(User, env.user.id).is_super_admin = True
        db.commit()
    yield env
    with session_local() as db:
        db.get(User, env.user.id).is_super_admin = False
        db.commit()


def _clear():
    return _go("solve_queue_clear_finished", {})


def test_finished_jobs_cleared_from_memory_and_table_are_completed(admin):
    _job(admin.project, admin.user, "failed")
    _job(admin.near, admin.user, "interrupted")
    live = _job(admin.foreign, admin.other, "running")
    note, out = _clear()
    assert len(note["want"]["terminal"]) == 2
    _check(out, "completed")
    assert _row(live) is not None


def test_nothing_to_clear_is_a_no_op_not_completed(admin):
    _job(admin.project, admin.user, "running")  # live, so not finished
    note, out = _clear()
    assert note["want"]["terminal"] == set()
    _check(out, "failed", "nothing_to_clear")


def test_nothing_to_clear_on_an_empty_queue_with_no_call(admin):
    note = outcomes.note_write("solve_queue_clear_finished", {})
    _check(outcomes.project_write(note), "failed", "nothing_to_clear")


def test_nothing_to_clear_with_the_queue_moving_meanwhile_is_uncertain(admin):
    _note, out = _go(
        "solve_queue_clear_finished", {}, lambda **k: _job(admin.near, admin.other)
    )
    _check(out, "uncertain", "not_as_requested")


def test_a_clear_that_removed_nothing_is_failed(admin):
    _job(admin.project, admin.user, "failed")
    _note, out = _go("solve_queue_clear_finished", {}, lambda **k: {"removed": 1})
    _check(out, "failed", "not_as_requested")


def test_a_clear_that_left_the_rows_is_partial(admin, monkeypatch):
    _job(admin.project, admin.user, "failed")
    monkeypatch.setattr(solve_job_store, "delete_jobs", lambda ids: None)
    _note, out = _clear()
    _check(out, "partial", "not_as_requested")


def test_a_clear_that_dropped_a_live_job_is_partial_extra(admin):
    _job(admin.project, admin.user, "failed")
    live = _job(admin.near, admin.user)

    def wipe(**k):
        sq.solve_queue.clear_finished()
        sq.solve_queue.reset_for_tests()
        sq.solve_queue.pause()

    _note, out = _go("solve_queue_clear_finished", {}, wipe)
    _check(out, "partial", "extra_edits")
    assert out["paths_extra"] == [_id(live)]


def test_a_live_job_missing_from_the_table_only_is_partial_extra(admin):
    _job(admin.project, admin.user, "failed")
    live = _job(admin.near, admin.user)

    def drop_row(**k):
        sq.solve_queue.clear_finished()
        with SolveJobRowSession() as db:
            db.query(SolveJobRow).filter_by(id=live.id).delete()
            db.commit()

    _note, out = _go("solve_queue_clear_finished", {}, drop_row)
    _check(out, "partial", "extra_edits")


def test_a_clear_by_a_user_who_is_no_super_admin_is_refused(env):
    _job(env.project, env.user, "failed")
    note = outcomes.note_write("solve_queue_clear_finished", {})
    assert note["refused"] is True
    _check(outcomes.project_write(note), "failed", "not_as_requested")


def test_a_super_admin_clear_is_not_refused(admin):
    assert "refused" not in outcomes.note_write("solve_queue_clear_finished", {})


# ── solve_queue_dismiss ──────────────────────────────────────────────────────


def _dismiss(job, call=None):
    return _go("solve_queue_dismiss", {"job_id": _id(job)}, call)


def test_a_dismissed_job_is_completed(env):
    _note, out = _dismiss(_job(env.project, env.user, "failed"))
    _check(out, "completed")
    assert "check" not in out


def test_a_job_the_queue_forgot_is_dismissed_on_its_row(env):
    job = _job(env.project, env.user, "interrupted")
    sq.solve_queue.reset_for_tests()
    sq.solve_queue.pause()
    _note, out = _dismiss(job)
    _check(out, "completed")


def test_a_dismiss_that_hid_nothing_is_failed(env):
    _note, out = _dismiss(
        _job(env.project, env.user, "failed"), lambda **k: {"dismissed": True}
    )
    _check(out, "failed", "not_as_requested")


def test_a_dismiss_of_an_already_dismissed_job_is_a_no_op_not_completed(env):
    job = _job(env.project, env.user, "failed")
    chat_tools.solve_queue_dismiss(_id(job))
    note, out = _dismiss(job)
    assert note["want"]["already"] is True
    _check(out, "failed", "already_dismissed")


def _undismiss_memory(job):
    with sq.solve_queue._lock:
        job.dismissed_by_user_id = None


def _undismiss_row(job):
    with SolveJobRowSession() as db:
        db.get(SolveJobRow, job.id).dismissed_by_user_id = None
        db.commit()


@pytest.mark.parametrize("side", ["memory", "row"])
def test_a_job_dismissed_in_one_store_only_is_not_already_dismissed(env, side):
    """`already` needs BOTH stores to show the dismissal: one side alone is a
    real change for the call to make, so it reads completed, not a no-op."""
    job = _job(env.project, env.user, "failed")
    chat_tools.solve_queue_dismiss(_id(job))
    (_undismiss_memory if side == "memory" else _undismiss_row)(job)
    note, out = _dismiss(job)
    assert note["want"]["already"] is False
    _check(out, "completed")


def test_an_already_dismissed_job_with_the_scope_moving_meanwhile_is_uncertain(env):
    job = _job(env.project, env.user, "failed")
    chat_tools.solve_queue_dismiss(_id(job))
    note, out = _dismiss(job, lambda **k: _set(job, "aborted"))
    assert note["want"]["already"] is True
    _check(out, "uncertain", "not_as_requested")


def test_a_first_dismiss_is_not_flagged_already(env):
    job = _job(env.project, env.user, "failed")
    assert (
        outcomes.note_write("solve_queue_dismiss", {"job_id": _id(job)})["want"][
            "already"
        ]
        is False
    )


def test_a_dismissal_by_another_user_is_not_it(env):
    job = _job(env.project, env.user, "failed")

    def wrong_user(**k):
        solve_job_store.record_dismissed(job.id, env.other.id)

    _note, out = _dismiss(job, wrong_user)
    _check(out, "uncertain", "not_as_requested")


def test_a_dismissal_of_another_job_leaves_this_one_failed(env):
    """Probe: bound to the id the model gave."""
    asked = _job(env.project, env.user, "failed")
    other = _job(env.near, env.user, "failed")
    _note, out = _dismiss(asked, lambda **k: chat_tools.solve_queue_dismiss(_id(other)))
    _check(out, "failed", "not_as_requested")


def test_a_row_dismissed_but_not_the_resident_job_is_partial(env):
    job = _job(env.project, env.user, "failed")
    _note, out = _dismiss(
        job, lambda **k: solve_job_store.record_dismissed(job.id, env.user.id)
    )
    _check(out, "partial", "not_as_requested")


def test_a_dismissal_with_no_row_is_not_completed(env):
    job = _job(env.project, env.user, "failed")

    def memory_only(**k):
        sq.solve_queue.dismiss(job.id, env.user.id)
        with SolveJobRowSession() as db:
            db.query(SolveJobRow).filter_by(id=job.id).delete()
            db.commit()

    _note, out = _dismiss(job, memory_only)
    _check(out, "uncertain", "not_as_requested")


@pytest.mark.parametrize("status", ["queued", "running"])
def test_a_live_job_is_not_dismissed(env, status):
    assert outcomes.note_write(
        "solve_queue_dismiss", {"job_id": _id(_job(env.project, env.user, status))}
    )["refused"]


def test_a_job_queued_by_someone_else_is_not_dismissed(env):
    job = _job(env.project, env.other, "failed")
    assert outcomes.note_write("solve_queue_dismiss", {"job_id": _id(job)})["refused"]


def test_a_job_of_another_org_is_not_visible_to_dismiss(env):
    job = _job(env.foreign, env.user, "failed")
    assert outcomes.note_write("solve_queue_dismiss", {"job_id": _id(job)})["refused"]


def test_a_job_with_no_recorded_owner_is_not_dismissed(env):
    job = _job(env.project, env.user, "failed")
    with sq.solve_queue._lock:
        job.enqueued_by_user_id = None
    with SolveJobRowSession() as db:
        db.get(SolveJobRow, job.id).enqueued_by_user_id = None
        db.commit()
    assert outcomes.note_write("solve_queue_dismiss", {"job_id": _id(job)})["refused"]


@pytest.mark.parametrize(
    "job_id", ["nope", None, "6f1d2c3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f"]
)
def test_a_dismiss_of_an_unknown_or_malformed_id_is_refused(env, job_id):
    note = outcomes.note_write("solve_queue_dismiss", {"job_id": job_id})
    assert note["refused"] is True


# ── a row the request does not concern ──────────────────────────────────────


def _poison_row(job, status="weird"):
    with SolveJobRowSession() as db:
        db.get(SolveJobRow, job.id).status = status
        db.commit()


def _poison_mem(job, status="weird"):
    with sq.solve_queue._lock:
        job.status = status


@pytest.mark.parametrize("poison", [_poison_row, _poison_mem], ids=["row", "memory"])
def test_a_bad_unrelated_row_does_not_change_an_abort_verdict(env, poison):
    bad = _job(env.near, env.user)
    poison(bad)
    _note, out = _abort(_job(env.project, env.user))
    _check(out, "cancelled")


@pytest.mark.parametrize("poison", [_poison_row, _poison_mem], ids=["row", "memory"])
def test_a_bad_unrelated_row_does_not_change_an_enqueue_verdict(env, poison):
    poison(_job(env.near, env.user))
    _check(_go("solve_queue_enqueue", {"project_id": NAME})[1], "completed")


@pytest.mark.parametrize("poison", [_poison_row, _poison_mem], ids=["row", "memory"])
def test_a_bad_unrelated_row_does_not_change_a_dismiss_verdict(env, poison):
    poison(_job(env.near, env.user))
    _check(_dismiss(_job(env.project, env.user, "failed"))[1], "completed")


@pytest.mark.parametrize("poison", [_poison_row, _poison_mem], ids=["row", "memory"])
def test_a_bad_unrelated_row_does_not_change_a_refusal(env, poison):
    poison(_job(env.near, env.user))
    note = outcomes.note_write("solve_queue_enqueue", {"project_id": "No Such"})
    assert note["refused"] is True
    _check(outcomes.project_write(note), "failed", "not_as_requested")


@pytest.mark.parametrize("poison", [_poison_row, _poison_mem], ids=["row", "memory"])
def test_a_bad_request_row_reads_uncertain(env, poison, caplog):
    job = _job(env.project, env.user)
    note = outcomes.note_write("solve_queue_abort", {"job_id": _id(job)})
    assert "want" in note
    poison(job)
    out = outcomes.project_write(note)
    _check(out, "uncertain", "readback_failed")
    _one_warning(caplog)


@pytest.mark.parametrize("poison", [_poison_row, _poison_mem], ids=["row", "memory"])
def test_a_bad_request_row_before_the_call_is_no_note(env, poison):
    job = _job(env.project, env.user, "failed")
    poison(job)
    assert outcomes.note_write("solve_queue_dismiss", {"job_id": _id(job)})["error"]
    assert outcomes.note_write("solve_queue_enqueue", {"project_id": NAME})["error"]


def test_a_bad_row_in_the_table_only_reads_uncertain_on_the_row_side(env):
    """Kills dropping the row-side status check: memory alone is fine."""
    job = _job(env.project, env.user)
    note = outcomes.note_write("solve_queue_abort", {"job_id": _id(job)})
    _poison_row(job)
    _check(outcomes.project_write(note), "uncertain", "readback_failed")
    _poison_row(job, "queued")
    assert sr.read(note)["state"]["rows"][_id(job)]["status"] == "queued"


# ── catch-alls and narrowed excepts ──────────────────────────────────────────


def _one_warning(caplog):
    records = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(records) == 1 and records[0].exc_info, caplog.text
    return records[0]


def test_no_note_is_logged_once_with_exc_info(env, monkeypatch, caplog):
    monkeypatch.setattr(sr, "_memory", lambda: 1 / 0)
    assert outcomes.note_write("solve_queue_clear_finished", {}) == {
        "tool": "solve_queue_clear_finished",
        "error": True,
    }
    _one_warning(caplog)
    _check(
        sr.classify({"tool": sr.CLEAR, "error": True}, {}), "uncertain", "no_submission"
    )


def test_a_call_with_no_acting_user_has_no_note(env, caplog):
    chat_tools.set_acting_user(None)
    assert outcomes.note_write("solve_queue_enqueue", {"project_id": NAME})["error"]
    _one_warning(caplog)


def test_an_unexpected_http_status_while_resolving_the_project_is_no_note(
    env, monkeypatch, caplog
):
    def refuse(*a, **k):
        raise HTTPException(500, "boom")

    monkeypatch.setattr(project_registry, "resolve_project", refuse)
    assert outcomes.note_write("solve_queue_enqueue", {"project_id": NAME})["error"]
    _one_warning(caplog)


def test_an_unexpected_error_while_resolving_the_project_is_no_note(
    env, monkeypatch, caplog
):
    monkeypatch.setattr(project_registry, "resolve_project", lambda *a, **k: 1 / 0)
    assert outcomes.note_write("solve_queue_enqueue", {"project_id": NAME})["error"]
    _one_warning(caplog)


def test_the_read_catch_all_is_logged_once_with_exc_info(env, monkeypatch, caplog):
    note = outcomes.note_write("solve_queue_clear_finished", {})
    monkeypatch.setattr(sr, "_rows", lambda: 1 / 0)
    assert sr.read(note) == {"error": "readback_failed"}
    _one_warning(caplog)
    _check(
        sr.classify(note, {"error": "readback_failed"}), "uncertain", "readback_failed"
    )


def test_an_unreadable_status_reads_uncertain(env, caplog):
    job = _job(env.project, env.user)
    note = outcomes.note_write("solve_queue_cancel_queued", {})
    with sq.solve_queue._lock:
        job.status = "weird"
    out = outcomes.project_write(note)
    _check(out, "uncertain", "readback_failed")
    _local(out)
    _one_warning(caplog)


def test_a_database_that_cannot_be_read_reads_uncertain_not_absent(
    env, monkeypatch, caplog
):
    job = _job(env.project, env.user, "failed")
    note = outcomes.note_write("solve_queue_dismiss", {"job_id": _id(job)})
    import db.session as session

    def broken():
        raise OSError("disk")

    monkeypatch.setattr(session, "SessionLocal", broken)
    _check(outcomes.project_write(note), "uncertain", "readback_failed")
    _one_warning(caplog)
    _check(outcomes.project_raised(note), "uncertain", "readback_failed")


def test_the_classify_catch_all_is_logged_once_with_exc_info(caplog):
    verdict = sr.classify({"tool": sr.ABORT, "state": 1}, {"state": 1})
    _check(verdict, "uncertain", "readback_failed")
    _local(verdict)
    _one_warning(caplog)


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_classify_never_raises(tool):
    for read_ in (None, {}, {"error": "x"}, {"state": 3}, "x"):
        for note_ in (
            None,
            {},
            {"error": True},
            {"tool": tool},
            {"tool": tool, "want": 1},
        ):
            assert sr.classify(note_, read_)["outcome"] == "uncertain"


@pytest.mark.parametrize("read_", [None, {"error": "x"}, "x"])
def test_an_unreadable_read_is_no_classify_failure(read_, caplog):
    _check(sr.classify({"tool": sr.ENQUEUE}, read_), "uncertain", "readback_failed")
    assert not caplog.records


def test_a_call_that_raised_with_no_note_is_uncertain(env):
    _check(
        outcomes.project_raised({"tool": sr.CLEAR, "error": True}),
        "uncertain",
        "no_submission",
    )
