"""Issue 11 D-I2 across families (slice 11e): the progress stream recovers
queue and GridSpine jobs as it recovers foreground, study and report jobs.

GK B plan conditions:
- a session is bound to every queue job it is handed (each enqueue path, a
  duplicate's existing job included) and every one it waits on; a job
  enqueued but never waited on is still in the gap snapshot;
- the binding is per session and bounded, the oldest evicted first;
- a queue row is shown only for the open project (`outcomes.in_open_project`,
  the same check `outcomes.read_job` makes), and only to an actor the queue's
  ACL lets see it;
- a job's cursor served to a session never goes back (server guard).
"""

# ruff: noqa: F811 -- shared fixtures imported from the 11c and workflow-tool tests
from __future__ import annotations

import collections
import threading
import uuid

import pytest

from harness import job_adapters as ja
from routers import chat as chat_router
from services import chat_service, chat_tools
from services import solve_queue as SQ
from tests.test_lv11a_job_contract import _no_start_time_left, _start, _stop_all  # noqa: F401 -- autouse cleanup
from tests.test_lv11c_progress_resume import _frames, _get, owned  # noqa: F401
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401


@pytest.fixture
def held(baseline, owned):  # noqa: F811
    """The baseline project open, `owned` as this turn's chat session, the queue paused."""
    ctx, project_id, path = baseline
    SQ.solve_queue.pause()
    chat_tools.set_chat_session(owned)
    try:
        yield ctx, project_id, path
    finally:
        chat_tools.set_chat_session(None)
        for job in SQ.solve_queue.list_jobs():
            SQ.solve_queue.abort(uuid.UUID(str(job["id"])))
        SQ.solve_queue.resume()


def _enqueue(ctx, path, *, kind="solve", unique=False, project_key=None):
    call = SQ.solve_queue.enqueue_unique if unique else SQ.solve_queue.enqueue
    out = call(
        "Tool Baseline",
        project_key=project_key or ctx.registry_key,
        storage_dir=str(path),
        kind=kind,
    )
    job = out[0] if unique else out
    return str(job.id)


def _snapshot_ids(session, actor=None):
    actor = actor or chat_tools.acting_user_id()
    snap = chat_router._progress_snapshot(session, actor, "e", 0)
    return {j["id"]: j for j in snap["jobs"]}


# ── binding ──────────────────────────────────────────────────────────────────


def test_the_queue_listener_is_registered_when_the_adapters_load():
    assert ja._on_queue_job in SQ._JOB_LISTENERS


@pytest.mark.parametrize("path_", ["enqueue", "enqueue_unique", "enqueue_tool"])
def test_a_job_enqueued_in_a_turn_and_never_waited_on_is_in_the_snapshot(
    held, owned, path_
):
    ctx, project_id, path = held
    if path_ == "enqueue_tool":
        out = chat_tools.solve_queue_enqueue(project_id)
        job_id = str((out.get("job") or out)["id"])
    else:
        job_id = _enqueue(ctx, path, unique=path_ == "enqueue_unique")
    assert ja.watched_queue_jobs(owned) == [job_id]
    view = _snapshot_ids(owned)[job_id]
    assert (view["family"], view["status"]) == ("solve_queue", "queued")


def test_a_duplicate_enqueue_hands_back_the_existing_job_and_binds_it(held, owned):
    ctx, _project_id, path = held
    chat_tools.set_chat_session(None)
    first = _enqueue(ctx, path, unique=True)
    assert ja.watched_queue_jobs(owned) == []
    chat_tools.set_chat_session(owned)
    again = _enqueue(ctx, path, unique=True)
    assert again == first and ja.watched_queue_jobs(owned) == [first]


def test_a_wait_binds_a_queue_job_this_session_was_not_handed(held, owned):
    ctx, _project_id, path = held
    chat_tools.set_chat_session(None)
    job_id = _enqueue(ctx, path, kind=SQ.KIND_GRIDSPINE)
    chat_tools.set_chat_session(owned)
    assert job_id not in _snapshot_ids(owned)
    chat_tools.wait_for_job(job_id, 0)
    assert ja.watched_queue_jobs(owned) == [job_id]
    assert _snapshot_ids(owned)[job_id]["kind"] == SQ.KIND_GRIDSPINE


def test_a_wait_the_queue_refuses_binds_nothing(held, owned):
    with pytest.raises(Exception):
        chat_tools.wait_for_job(str(uuid.uuid4()), 0)
    assert ja.watched_queue_jobs(owned) == []


def test_a_session_over_its_share_evicts_only_its_own_oldest(monkeypatch):
    monkeypatch.setattr(ja, "_WATCHES_PER_SESSION", 2)
    a = chat_service.ChatSession()
    b = chat_service.ChatSession()
    ids = [str(uuid.uuid4()) for _ in range(4)]
    ja.watch_queue_job(b, ids[3])
    for job_id in ids[:3]:
        ja.watch_queue_job(a, job_id)
    assert ja.watched_queue_jobs(a) == ids[1:3]
    assert ja.watched_queue_jobs(b) == [ids[3]]  # untouched by a's churn
    ja.note_served(b, ids[3], (4, 1))
    for job_id in ids[:3]:
        ja.note_served(a, job_id, (1, 1))
    assert ja.served_cursor(b, ids[3])[0] == 4


def test_a_job_of_another_project_handed_in_a_turn_is_not_watched(held, owned):
    ctx, _project_id, path = held
    _enqueue(ctx, path, project_key=f"{uuid.uuid4()}:{uuid.uuid4()}")
    assert ja.watched_queue_jobs(owned) == []


def test_watches_are_per_session_bounded_and_evict_the_oldest_first(monkeypatch):
    monkeypatch.setattr(ja, "_WATCHES_MAX", 3)
    a = chat_service.ChatSession()
    b = chat_service.ChatSession()
    ids = [str(uuid.uuid4()) for _ in range(4)]
    for job_id in ids[:3]:
        ja.watch_queue_job(a, job_id)
    ja.watch_queue_job(a, ids[0])  # re-watched: now the newest
    ja.watch_queue_job(b, ids[3])  # the bound is shared; a's oldest goes
    assert ja.watched_queue_jobs(a) == [ids[2], ids[0]]
    assert ja.watched_queue_jobs(b) == [ids[3]]
    ja.watch_queue_job(a, "fg:not-a-queue-job")
    ja.watch_queue_job(None, ids[1])
    assert ja.watched_queue_jobs(a) == [ids[2], ids[0]]


def test_a_failing_listener_never_fails_an_enqueue(held, owned, monkeypatch):
    ctx, _project_id, path = held

    def broken(event, job):
        raise RuntimeError("listener fault")

    monkeypatch.setattr(SQ, "_JOB_LISTENERS", [broken, *SQ._JOB_LISTENERS])
    job_id = _enqueue(ctx, path)
    assert ja.watched_queue_jobs(owned) == [job_id]


# ── gaps and duplicates ──────────────────────────────────────────────────────


def test_a_gap_resume_snapshots_all_four_families_then_only_newer_frames(
    client, held, owned, monkeypatch
):
    ctx, _project_id, path = held
    started = [_start(ctx, family) for family in ("fg", "ad", "rpt")]
    try:
        queued = _enqueue(ctx, path, kind=SQ.KIND_GRIDSPINE)
        monkeypatch.setattr(owned, "_progress_log", collections.deque(maxlen=2))
        for line in ("a", "b", "c", "d"):
            owned.append_detached_progress({"tool_use_id": "tu", "line": line})
        epoch = owned.progress_epoch()
        gap = _frames(_get(client, owned, f"{epoch}:1").text)
        assert [f[1] for f in gap] == ["job_snapshot"]
        families = {j["family"] for j in gap[0][2]["jobs"]}
        assert families == {
            "foreground_simulation",
            "adequacy_study",
            "report_job",
            "solve_queue",
        }
        assert queued in {j["id"] for j in gap[0][2]["jobs"]}
        SQ.solve_queue.abort(uuid.UUID(queued))  # the queue job ends: one item
        later = _frames(_get(client, owned, gap[0][0]).text)
        assert [(f[1], f[2]["job_id"]) for f in later] == [("job_terminal", queued)]
        assert later[0][2]["job"]["outcome"] == "cancelled"
    finally:
        _stop_all(started)


def test_a_queue_job_end_is_logged_once_per_watcher_and_replays_identically(
    client, held, owned
):
    ctx, _project_id, path = held
    job_id = _enqueue(ctx, path)
    other = chat_service.get_or_create_session(owner_user_id=owned.owner_user_id)
    bystander = chat_service.get_or_create_session(owner_user_id=owned.owner_user_id)
    ja.watch_queue_job(other, job_id)
    epoch = owned.progress_epoch()
    head = owned.progress_cursor()
    SQ.solve_queue.abort(uuid.UUID(job_id))
    from services import solve_job_store

    solve_job_store.record_status(
        SQ.solve_queue._jobs[uuid.UUID(job_id)]
    )  # a re-mirror

    def ends(session):
        return [
            i
            for i in session.progress_since(session.progress_epoch(), 0)[1]
            if i.get("frame") == "job_terminal"
        ]

    assert [i["job_id"] for i in ends(owned)] == [job_id]
    assert [i["job_id"] for i in ends(other)] == [job_id]
    assert ends(bystander) == []

    first = _frames(_get(client, owned, f"{epoch}:{head}").text)
    second = _frames(_get(client, owned, f"{epoch}:{head}").text)
    assert first == second and [f[1] for f in first] == ["job_terminal"]
    at_head = _frames(_get(client, owned, first[-1][0]).text)
    assert at_head == []  # the overlap is never served twice


# ── reordering: a served cursor never goes back ─────────────────────────────


@pytest.mark.parametrize("family", ["queue", "ad"])
def test_a_jobs_cursor_never_goes_back_after_its_cursor_is_evicted(held, owned, family):
    ctx, _project_id, path = held
    started = []
    if family == "queue":
        job_id = _enqueue(ctx, path)
    else:
        started.append(_start(ctx, family))
        job_id = started[0][0]
    try:
        first = _snapshot_ids(owned)[job_id]["cursor"]
        ja._CURSORS.clear()  # the bounded cursor table lost the job
        again = _snapshot_ids(owned)[job_id]["cursor"]
        assert again > first
        assert _snapshot_ids(owned)[job_id]["cursor"] == again  # and holds still
        fresh = chat_service.ChatSession()  # no floor: a new reader starts low
        ja._CURSORS.clear()
        assert (
            ja.job_status_after(
                job_id, actor_id=chat_tools.acting_user_id(), floor=None
            )[0]["cursor"]
            == 1
        )
        assert ja.served_cursor(fresh, job_id) is None
    finally:
        _stop_all(started)


def test_a_cursor_floor_is_kept_per_session(held, owned):
    ctx, _project_id, path = held
    job_id = _enqueue(ctx, path)
    _snapshot_ids(owned)
    other = chat_service.ChatSession()
    assert ja.served_cursor(owned, job_id)[0] == 1
    assert ja.served_cursor(other, job_id) is None


# ── isolation: projects and actors ───────────────────────────────────────────


def test_another_projects_queue_job_is_never_shown(client, held, owned):
    ctx, _project_id, path = held
    foreign = _enqueue(ctx, path, project_key=f"{uuid.uuid4()}:{uuid.uuid4()}")
    ja.watch_queue_job(owned, foreign)  # e.g. waited on: bound, a candidate only
    assert ja.watched_queue_jobs(owned) == [foreign]
    assert foreign not in _snapshot_ids(owned)
    epoch, head = owned.progress_epoch(), owned.progress_cursor()
    SQ.solve_queue.abort(uuid.UUID(foreign))
    frames = _frames(_get(client, owned, f"{epoch}:{head}").text)
    assert [(f[1], f[2]["job_id"], f[2]["job"]) for f in frames] == [
        ("job_terminal", foreign, None)
    ]


def test_a_project_switch_hides_the_queue_jobs_of_the_project_left(
    held, owned, monkeypatch
):
    ctx, _project_id, path = held
    job_id = _enqueue(ctx, path)
    assert job_id in _snapshot_ids(owned)
    other_key = f"{uuid.uuid4()}:{uuid.uuid4()}"
    monkeypatch.setattr(type(ctx), "registry_key", property(lambda _self: other_key))
    assert job_id not in _snapshot_ids(owned)
    assert (
        chat_router._progress_job_view(job_id, chat_tools.acting_user_id(), owned)
        is None
    )


def test_another_actor_sees_no_queue_job(held, owned):
    ctx, _project_id, path = held
    job_id = _enqueue(ctx, path)
    assert _snapshot_ids(owned, actor=str(uuid.uuid4())) == {}
    assert chat_router._progress_job_view(job_id, str(uuid.uuid4()), owned) is None
    assert chat_router._progress_job_view(job_id, None, owned) is None


def test_a_non_string_or_native_id_is_never_watched():
    session = chat_service.ChatSession()
    for job_id in (None, 123, "fg:x", "ad:x", "rpt:x"):
        ja.watch_queue_job(session, job_id)
    assert ja.watched_queue_jobs(session) == []


class _Job:
    def __init__(self, job_id):
        self.id = job_id


def test_only_the_ended_job_logs_and_only_on_a_terminal_event(owned):
    ended, running = str(uuid.uuid4()), str(uuid.uuid4())
    ja.watch_queue_job(owned, ended)
    ja.watch_queue_job(owned, running)
    head = owned.progress_cursor()
    ja._on_queue_job("handed", _Job(ended))  # outside a turn: no session to bind
    ja._on_queue_job("running", _Job(ended))  # not an end
    assert owned.progress_cursor() == head
    ja._on_queue_job("terminal", _Job(ended))
    items = owned.progress_since(owned.progress_epoch(), head)[1]
    assert [(i["frame"], i["job_id"], i["tool_use_id"]) for i in items] == [
        ("job_terminal", ended, None)
    ]


def test_a_lower_served_cursor_never_lowers_the_floor(held, owned):
    ctx, _project_id, path = held
    job_id = _enqueue(ctx, path)
    _snapshot_ids(owned)
    born = ja.served_cursor(owned, job_id)[1]
    ja.note_served(owned, job_id, (7, born))
    ja.note_served(owned, job_id, (3, born))
    assert ja.served_cursor(owned, job_id) == (7, born)
    ja.note_served(None, job_id, (9, born))  # no session: nothing kept
    assert all(sid is not None for sid, _ in ja._SERVED)


def test_a_new_cursor_already_past_the_floor_is_not_pulled_back(held, owned):
    ctx, _project_id, path = held
    job_id = _enqueue(ctx, path)
    actor = chat_tools.acting_user_id()
    first = _snapshot_ids(owned)[job_id]["cursor"]
    floor = ja.served_cursor(owned, job_id)
    ja._CURSORS.clear()
    for status in ("a", "b", "c", "d"):  # the new entry moves past the floor
        ja._advance_cursor(job_id, status, None, None, False)
    ahead = ja._CURSORS[job_id].seq
    assert ahead > first + 1
    view, served = ja.job_status_after(job_id, actor_id=actor, floor=floor)
    # Served as the new entry has it, not lifted to just past the floor.
    assert view["cursor"] == ja._CURSORS[job_id].seq > first + 1
    assert served == (view["cursor"], ja._CURSORS[job_id].born)
    assert ja._CURSORS[job_id].seq >= ahead


def test_a_re_watch_after_the_end_logs_no_second_end(owned):
    job_id = str(uuid.uuid4())
    ja.watch_queue_job(owned, job_id)
    ja._on_queue_job("terminal", _Job(job_id))
    head = owned.progress_cursor()
    ja.watch_queue_job(owned, job_id)  # e.g. a wait_for_job on the finished job
    ja._on_queue_job("terminal", _Job(job_id))  # a re-mirror of its status
    assert owned.progress_cursor() == head


def test_a_cursor_evicted_again_since_the_read_is_still_served_past_the_floor(
    monkeypatch,
):
    monkeypatch.setattr(ja, "job_status", lambda job_id, actor_id: {"cursor": 1})
    ja._CURSORS.pop("q-gone", None)
    view, served = ja.job_status_after("q-gone", actor_id="a", floor=(5, 3))
    assert view["cursor"] == 6
    assert served == (6, 0)  # no entry produced the view


def test_with_no_project_open_a_keyless_handed_job_is_not_watched(owned, monkeypatch):
    from services.pypsa_service import PyPSAService

    class _NoProject:
        registry_key = None

    monkeypatch.setattr(PyPSAService, "get_active_context", lambda: _NoProject())
    chat_tools.set_chat_session(owned)
    try:
        job = _Job(str(uuid.uuid4()))
        job.project_key = None
        ja._on_queue_job("handed", job)
    finally:
        chat_tools.set_chat_session(None)
    assert ja.watched_queue_jobs(owned) == []


def test_an_entry_re_created_between_the_read_and_the_note_keeps_the_floor(
    held, owned, monkeypatch
):
    """GK B NOT OK 1: the floor names the entry that produced the view, not the
    one in the table when it is noted, so the next read cannot go back."""
    ctx, _project_id, path = held
    job_id = _enqueue(ctx, path)
    actor = chat_tools.acting_user_id()
    for status in ("a", "b", "c"):  # the first entry moves well past 1
        ja._advance_cursor(job_id, status, None, None, False)
    real = ja.job_status

    def evict_and_recreate(jid):
        ja._CURSORS.clear()
        ja._advance_cursor(jid, "x", None, None, False)  # a newborn entry at 1

    def read_then_evict(jid, *, actor_id):
        view = real(jid, actor_id=actor_id)
        other = threading.Thread(
            target=evict_and_recreate, args=(jid,)
        )  # another reader
        other.start()
        other.join(timeout=10)
        return view

    monkeypatch.setattr(ja, "job_status", read_then_evict)
    first = chat_router._progress_job_view(job_id, actor, owned)["cursor"]
    monkeypatch.setattr(ja, "job_status", real)
    assert chat_router._progress_job_view(job_id, actor, owned)["cursor"] > first


def test_a_handed_listener_can_read_the_queue(held):
    """GK B NOT OK 2 (mutant M4): listeners run outside the queue's lock, so
    one that reads the queue does not deadlock an enqueue. The listener first
    waits a bounded time for the lock, so a regression fails here instead of
    wedging the queue for every later test."""
    ctx, _project_id, path = held
    seen = []

    def reader(event, job):
        if event != "handed":
            return
        if not SQ.solve_queue._lock.acquire(timeout=5):
            seen.append("handed under the queue's lock")
            return
        SQ.solve_queue._lock.release()
        seen.append(
            (
                bool(SQ.solve_queue.list_jobs()),
                SQ.solve_queue.get_job(job.id) is not None,
            )
        )

    SQ.add_job_listener(reader)
    try:
        for unique in (False, True):
            worker = threading.Thread(
                target=_enqueue,
                args=(ctx, path),
                kwargs={"unique": unique},
                daemon=True,
            )
            worker.start()
            worker.join(timeout=10)
            assert not worker.is_alive(), (
                "enqueue deadlocked on a listener that reads the queue"
            )
    finally:
        SQ._JOB_LISTENERS.remove(reader)
    assert seen == [(True, True), (True, True)]
