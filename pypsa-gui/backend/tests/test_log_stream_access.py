# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures are imported, then named as parameters
"""Log streams end when the viewer's session or project access ends.

Every stream is read over HTTP by a second member of the project, on a thread
of its own; the test writes the log and changes what the reader may see.
"""

import asyncio
import json
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import event

from db.models import Project, Session, User
from harness import job_adapters as ja
from harness import loop as chat_service
from harness.solver_bridge import start_detached_solver_monitor
from routers.simulation import BufferedLogQueue
from services import stream_access
from services.auth_service import create_session, resolve_session_row
from services.log_stream import log_events
from services.pypsa_service import PyPSAService
from services.solve_queue import SolveJob, solve_queue
from tests.test_project_access_per_request import (  # noqa: F401 - fixtures
    _open,
    _revoke,
    as_user,
    shared,
)

URL = "/api/simulation/log_stream"


@pytest.fixture(autouse=True)
def quick_checks(monkeypatch):
    monkeypatch.setattr(stream_access, "CHECK_SECONDS", 0.05)
    monkeypatch.setattr(stream_access, "RETRY_SECONDS", 0.05)


def _until(true, seconds=10):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


@contextmanager
def _checks(count):
    """Leaves once `count` checks have answered since it was entered."""
    real, answers = stream_access.access_holds, []

    def noted(*args):
        answers.append(real(*args))
        return answers[-1]

    stream_access.access_holds = noted
    try:
        yield
        _until(lambda: len(answers) >= count)
    finally:
        stream_access.access_holds = real


class Reading:
    """One GET of a stream, on its own thread until the stream ends."""

    def __init__(self, http, url, **headers):
        self.text = None

        def read():
            self.text = http.get(url, headers=headers).text

        self._thread = threading.Thread(target=read, daemon=True)
        self._thread.start()

    def frames(self) -> list[tuple[str, str]]:
        self._thread.join(15)
        assert self.text is not None, "the stream is still open"
        out = []
        for block in self.text.split("\n\n"):
            fields = dict(
                line.split(": ", 1) for line in block.split("\n") if ": " in line
            )
            if "data" in fields:
                out.append((fields.get("event", "line"), fields["data"]))
        return out


def _lines(frames):
    return [data for name, data in frames if name == "line"]


def _names(frames):
    return [name for name, _ in frames if name != "line"]


class Run:
    """A solve in P1 that a test drives by hand, and its two stream urls."""

    def __init__(self, kind, ctx, project_id):
        self.kind, self.ctx, self.queue = kind, ctx, BufferedLogQueue()
        self.url = URL
        if kind == "open project":
            self.status("running")
            return
        self.job = SolveJob(id=uuid.uuid4(), project_id="P1", enqueued_at=0.0)
        self.job.project_key = ctx.registry_key
        self.job.status = "running"
        self.job.log_queue = self.queue
        with solve_queue._lock:
            solve_queue._jobs[self.job.id] = self.job
            solve_queue._order.append(self.job.id)
        self.url = f"/api/simulation/queue/{self.job.id}/log_stream"

    def status(self, status, **more):
        if self.kind != "open project":
            self.job.status = status
            return
        with self.ctx.solver_state_lock:
            self.ctx.solver_state.update(
                status=status, log_queue=self.queue, thread=None, **more
            )

    def read(self, http, readers=1):
        """A stream that is open and past its first check."""
        with _checks(1):
            reading = Reading(http, self.url)
            _until(lambda: len(self.queue._subscribers) == readers)
        return reading


def _context(project_id):
    [ctx] = [c for c in PyPSAService._contexts.values() if c.project_uuid == project_id]
    return ctx


@pytest.fixture(params=["open project", "queue job"])
def run(request, as_user, shared):
    solve_queue.reset_for_tests()
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    run = Run(request.param, _context(shared["P1"]), shared["P1"])
    run.http = http
    run.queue.put("one")
    yield run
    solve_queue.reset_for_tests()


def _end_session(shared, **change):
    with shared["session_local"]() as db:
        db.query(Session).filter_by(user_id=shared["editor"]).update(change)
        db.commit()


def _suspend(shared):
    with shared["session_local"]() as db:
        db.get(User, shared["editor"]).status = "disabled"
        db.commit()


ENDS = {
    "project access": _revoke,
    "organisation": lambda s: _revoke(s, "org"),
    "sign-out": lambda s: _end_session(s, revoked_at=datetime.now(UTC)),
    "expiry": lambda s: _end_session(
        s, expires_at=datetime.now(UTC) - timedelta(minutes=1)
    ),
    "account": _suspend,
}


@pytest.mark.parametrize("ends", ENDS)
def test_a_log_stream_ends_when_access_ends(run, shared, ends):
    reading = run.read(run.http)
    run.queue.put("two")
    _until(lambda: not any(run.queue._subscribers.values()))
    ENDS[ends](shared)
    time.sleep(0.4)  # longer than the time between two checks
    run.queue.put("later")
    run.status("completed")

    frames = reading.frames()
    assert _lines(frames) == ["one", "two"]
    assert _names(frames) == ["closed"]
    assert frames[-1] == ("closed", "{}")
    assert run.queue._subscribers == {}


def test_a_reader_with_access_gets_every_line_and_one_done(run):
    first, second = run.read(run.http), run.read(run.http, readers=2)
    for n in range(50):
        run.queue.put(f"line {n}")
    time.sleep(0.3)
    run.status("completed")
    run.queue.put(None)
    time.sleep(0.35)
    run.queue.put("the last line")  # arrives after the status

    expected = ["one", *(f"line {n}" for n in range(50)), "the last line"]
    for reading in (first, second):
        frames = reading.frames()
        assert _lines(frames) == expected
        assert _names(frames) == ["done"]
        assert json.loads(frames[-1][1])["status"] == "completed"
    assert run.queue._subscribers == {}


def test_a_stream_opened_after_the_run_replays_it(run):
    run.queue.put(None)
    run.status("completed")
    frames = Reading(run.http, run.url).frames()
    assert _lines(frames) == ["one"] and _names(frames) == ["done"]


def test_no_database_connection_is_held_while_a_stream_is_open(run, _auth_db):
    engine, _ = _auth_db
    held = []
    out = lambda *a: held.append(1)  # noqa: E731
    back = lambda *a: held.pop()  # noqa: E731
    event.listen(engine, "checkout", out)
    event.listen(engine, "checkin", back)
    try:
        reading = run.read(run.http)
        samples = []
        for _ in range(100):
            samples.append(len(held))
            time.sleep(0.005)
        # A check opens one for a moment; none is held between two checks.
        assert samples.count(0) > 50, samples
        run.status("completed")
        reading.frames()
        assert held == []
    finally:
        event.remove(engine, "checkout", out)
        event.remove(engine, "checkin", back)


@pytest.mark.parametrize("failures", [1, 2])
def test_a_check_that_cannot_answer_is_tried_once_more(run, monkeypatch, failures):
    monkeypatch.setattr(stream_access, "RETRY_SECONDS", 0.5)
    reading = run.read(run.http)
    real, failed = stream_access.access_holds, []

    def flaky(*args):
        if len(failed) < failures:
            failed.append(time.monotonic())
            raise RuntimeError("database is locked")
        return real(*args)

    monkeypatch.setattr(stream_access, "access_holds", flaky)
    _until(lambda: failed)
    run.queue.put("held back")
    time.sleep(0.2)
    # Nothing goes out before the second answer.
    assert [list(dq) for dq in run.queue._subscribers.values()] == [["held back"]]
    _until(lambda: len(failed) == failures)
    time.sleep(0.7)
    run.status("completed")
    frames = reading.frames()
    if failures == 1:
        assert _lines(frames) == ["one", "held back"] and _names(frames) == ["done"]
    else:
        assert _lines(frames) == ["one"] and _names(frames) == ["closed"]


def test_a_draft_saved_during_the_run_is_checked_as_that_project(as_user, shared):
    http = as_user(shared["editor"])
    http.post("/api/network/reset")
    http.get("/api/network/buses")
    drafts = [c for c in PyPSAService._contexts.values() if c.project_uuid is None]
    for ctx in drafts:
        draft = Run("open project", ctx, None)
        reading = Reading(http, URL)
        try:
            _until(lambda q=draft.queue: q._subscribers, 1)
            break
        except AssertionError:
            continue
    else:
        raise AssertionError("no draft is open in this session")
    draft.queue.put("one")
    _until(lambda: not any(draft.queue._subscribers.values()))
    _revoke(shared)
    time.sleep(0.2)
    draft.queue.put("still a draft")
    _until(lambda: not any(draft.queue._subscribers.values()))
    draft.ctx.project_uuid = shared["P1"]  # saved as a project they cannot open
    time.sleep(0.2)
    draft.queue.put("later")
    frames = reading.frames()
    assert _lines(frames) == ["one", "still a draft"]
    assert _names(frames) == ["closed"]


def test_done_is_sent_only_for_the_run_whose_log_was_streamed(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    run = Run("open project", _context(shared["P1"]), shared["P1"])
    reading = run.read(http)
    run.queue.put("one")
    with run.ctx.solver_state_lock:
        run.ctx.solver_state.update(log_queue=BufferedLogQueue(), status="failed")
    frames = reading.frames()
    assert _lines(frames) == ["one"] and _names(frames) == []


def test_a_stream_stays_open_while_the_worker_runs(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    run = Run("open project", _context(shared["P1"]), shared["P1"])
    stop = threading.Event()
    worker = threading.Thread(target=stop.wait, args=(20,), daemon=True)
    worker.start()
    with run.ctx.solver_state_lock:
        run.ctx.solver_state["thread"] = worker
    reading = run.read(http)
    time.sleep(3)  # a long phase without a line
    run.queue.put("after the quiet phase")
    run.status("completed", objective=5.0, solve_time=1.5, condition="optimal")
    stop.set()
    frames = reading.frames()
    assert _lines(frames) == ["after the quiet phase"]
    assert json.loads(frames[-1][1]) == {
        "status": "completed",
        "objective": 5.0,
        "solve_time": 1.5,
        "condition": "optimal",
        "failure": None,
    }


def test_an_outcome_written_just_after_the_worker_ended_is_the_one_sent(
    as_user, shared
):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    run = Run("open project", _context(shared["P1"]), shared["P1"])
    ended = threading.Thread(target=lambda: None)
    ended.start()
    ended.join()
    with run.ctx.solver_state_lock:
        run.ctx.solver_state["thread"] = ended
    reading = run.read(http)
    time.sleep(1)
    run.status("completed")
    assert json.loads(reading.frames()[-1][1])["status"] == "completed"


@pytest.mark.parametrize(
    "job, names",
    [
        ({"status": "running"}, []),
        ({"status": "queued"}, ["done"]),
        ({"status": "running", "capture": object()}, ["done"]),
        ({"status": "running", "kind": "gridspine"}, ["done"]),
        ({"status": "running", "project_key": "another"}, ["done"]),
        ({"status": "running", "own_log": True}, ["done"]),
    ],
)
def test_an_outcome_is_sent_unless_the_next_solve_has_begun(
    as_user, shared, job, names
):
    solve_queue.reset_for_tests()
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    run = Run("open project", _context(shared["P1"]), shared["P1"])
    run.queue.put("one")
    run.status("completed")
    following = Run("queue job", run.ctx, shared["P1"]).job
    if job.pop("own_log", False):
        following.log_queue = run.queue
    for field, value in job.items():
        setattr(following, field, value)
    try:
        frames = run.read(http).frames()
    finally:
        solve_queue.reset_for_tests()
    assert _lines(frames) == ["one"]
    assert _names(frames) == names


@pytest.mark.parametrize("run", ["queue job"], indirect=True)
def test_a_draft_waits_for_no_queued_solve(run):
    run.job.project_key = None
    assert solve_queue.solve_awaits_context(None, BufferedLogQueue()) is False


def test_the_project_of_a_stream_is_the_one_it_was_opened_for(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    run = Run("open project", _context(shared["P1"]), shared["P1"])
    reading = run.read(http)
    run.ctx.project_uuid = shared["P2"]
    _revoke_one(shared, "P1")
    assert _names(reading.frames()) == ["closed"]


class _Request:
    def __init__(self, gone=lambda: False):
        self.gone = gone

    async def is_disconnected(self):
        return self.gone()


async def _yes():
    return True


def _events(request, queue, has_ended=lambda: True):
    return log_events(
        request, queue, may_send=_yes, has_ended=has_ended, done=lambda: "DONE"
    )


@pytest.mark.parametrize("where", ["replay", "live"])
def test_a_stream_ends_when_its_reader_leaves(where):
    q = BufferedLogQueue()
    if where == "replay":
        q.put("one")
        q.put("two")
    got = []

    async def read():
        async for frame in _events(_Request(lambda: bool(got)), q, lambda: False):
            got.append(frame)

    async def go():
        reading = asyncio.create_task(read())
        await asyncio.sleep(0.05)
        if where == "live":
            q.put("one")
            q.put("two")
        await asyncio.wait_for(reading, 5)

    asyncio.run(go())
    assert got == ["data: one\n\n"]
    assert q._subscribers == {}


@pytest.mark.parametrize("run", ["queue job"], indirect=True)
def test_a_job_cleared_from_the_queue_ends_its_stream(run):
    reading = run.read(run.http)
    with solve_queue._lock:
        solve_queue._order.remove(run.job.id)
        del solve_queue._jobs[run.job.id]
    frames = reading.frames()
    assert _lines(frames) == ["one"] and _names(frames) == ["done"]


@pytest.mark.parametrize("where", ["replay", "live"])
def test_no_line_is_sent_once_the_access_check_says_no(where):
    q = BufferedLogQueue()
    if where == "replay":
        for n in range(5):
            q.put(n)
    got = []

    async def may_send():
        return len(got) < 2

    async def read():
        async for frame in log_events(
            _Request(),
            q,
            may_send=may_send,
            has_ended=lambda: False,
            done=lambda: "DONE",
        ):
            got.append(frame)

    async def go():
        reading = asyncio.create_task(read())
        await asyncio.sleep(0.05)
        if where == "live":
            for n in range(5):
                q.put(n)
        await asyncio.wait_for(reading, 5)

    asyncio.run(go())
    assert got == ["data: 0\n\n", "data: 1\n\n", "event: closed\ndata: {}\n\n"]


@pytest.mark.parametrize("where", ["replay", "live"])
def test_a_long_log_is_sent_in_parts(where):
    q = BufferedLogQueue()
    lines = 4000
    order = []

    async def read():
        async for _ in _events(_Request(), q, lambda: True):
            order.append("line")

    async def go():
        if where == "replay":
            for n in range(lines):
                q.put(n)
        reading = asyncio.create_task(read())
        await asyncio.sleep(0)
        if where == "live":
            for n in range(lines):
                q.put(n)
        for _ in range(10):
            await asyncio.sleep(0)
        order.append("other request")
        await reading

    asyncio.run(go())
    assert order.count("line") == lines + 1
    assert order.index("other request") < 100


def test_a_stream_ends_when_the_worker_died_without_an_outcome(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    run = Run("open project", _context(shared["P1"]), shared["P1"])
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    with run.ctx.solver_state_lock:
        run.ctx.solver_state["thread"] = dead
    assert _names(run.read(http).frames()) == ["done"]


def test_the_queue_of_a_log_nobody_empties_stays_bounded():
    q = BufferedLogQueue()
    for n in range(q.SUBSCRIBER_MAXLEN + 50):
        q.put(n)
    assert q.qsize() == q.SUBSCRIBER_MAXLEN
    assert q.get_nowait() == 50


def test_access_is_read_at_an_interval_and_not_for_every_line(run, monkeypatch):
    monkeypatch.setattr(stream_access, "CHECK_SECONDS", 60)
    calls = []
    real = stream_access.access_holds
    monkeypatch.setattr(
        stream_access, "access_holds", lambda *a: calls.append(1) or real(*a)
    )
    for n in range(200):
        run.queue.put(n)
    run.status("completed")
    assert len(_lines(Reading(run.http, run.url).frames())) == 201
    assert len(calls) == 1


def test_a_missing_session_is_no_access_except_in_local_mode(shared):
    def may_read(db, user):
        return True

    reader = stream_access.Reader(shared["editor"], None, local=False)
    assert stream_access.access_holds(reader, may_read) is False
    reader = stream_access.Reader(shared["editor"], None, local=True)
    assert stream_access.access_holds(reader, may_read) is True
    reader = stream_access.Reader(shared["editor"], uuid.uuid4(), local=False)
    assert stream_access.access_holds(reader, may_read) is False
    reader = stream_access.Reader(None, None, local=True)
    assert stream_access.access_holds(reader, may_read) is False


def test_a_stream_ends_when_its_project_is_deleted(shared):
    reader = stream_access.Reader(shared["editor"], None, local=True)
    for project, expected in ((shared["P1"], True), (str(uuid.uuid4()), False)):
        may_read = stream_access.may_read_project(project)
        assert stream_access.access_holds(reader, may_read) is expected


def test_session_lookup_of_an_unknown_cookie(shared):
    with shared["session_local"]() as db:
        assert resolve_session_row(db, "no such token") is None


def test_a_session_of_another_account_is_no_access(shared, seeded_identity):
    with shared["session_local"]() as db:
        _, other = create_session(db, seeded_identity["user_id"])
        reader = stream_access.Reader(shared["editor"], other.id, local=False)
    assert stream_access.access_holds(reader, lambda db, user: True) is False


# ── the progress stream of the chat ──────────────────────────────────────────


@pytest.fixture
def chat(shared):
    chat_service._reset_sessions_for_tests()
    yield chat_service.get_or_create_session(owner_user_id=str(shared["editor"]))
    chat_service._reset_sessions_for_tests()


def _item(chat, line, project):
    chat.append_detached_progress(
        {"tool_use_id": "tu", "line": line, "project_uuid": project}
    )


def _progress(http, chat, last=None):
    headers = {} if last is None else {"Last-Event-ID": last}
    return Reading(http, f"/api/chat/{chat.session_id}/progress", **headers)


def _shown(frames):
    return [json.loads(d)["line"] for name, d in frames if name == "tool_progress"]


def _reason(frames):
    return [json.loads(d)["reason"] for name, d in frames if name == "progress_end"]


@pytest.mark.parametrize("ends", ENDS)
def test_the_progress_stream_ends_when_access_ends(as_user, shared, chat, ends):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    chat.mark_detached_monitor("tu", "run_simulation", active=True)
    _item(chat, "one", shared["P1"])
    with _checks(2):  # the sign-in, then the project of the line
        reading = _progress(http, chat)
    ENDS[ends](shared)
    time.sleep(0.4)
    _item(chat, "later", shared["P1"])
    chat.mark_detached_monitor("tu", "run_simulation", active=False)
    frames = reading.frames()
    assert _shown(frames) == ["one"]
    # Without the project its items are left out; without a sign-in it closes.
    kept_open = ends in ("project access", "organisation")
    assert _reason(frames) == ["monitor_ended" if kept_open else "closed"]
    assert "project_uuid" not in reading.text


def test_a_replayed_item_is_checked_against_the_project_it_came_from(
    as_user, shared, chat
):
    http = as_user(shared["editor"])
    _open(http, shared["P2"], "load")
    _item(chat, "from P2", shared["P2"])
    _item(chat, "from P1", shared["P1"])
    _item(chat, "from P2 again", shared["P2"])
    _revoke_one(shared, "P1")
    reading = _progress(http, chat, f"{chat.progress_epoch()}:0")
    frames = reading.frames()
    assert _shown(frames) == ["from P2", "from P2 again"]
    assert _reason(frames) == ["monitor_ended"]
    assert shared["P1"] not in reading.text and "from P1" not in reading.text


def test_an_open_stream_checks_each_item(as_user, shared, chat):
    http = as_user(shared["editor"])
    _open(http, shared["P2"], "load")
    chat.mark_detached_monitor("tu", "run_simulation", active=True)
    _item(chat, "P1 before", shared["P1"])
    with _checks(2):
        reading = _progress(http, chat)
    _revoke_one(shared, "P1")
    time.sleep(0.4)
    _item(chat, "P1 after", shared["P1"])
    _item(chat, "P2 after", shared["P2"])
    _until(lambda: not chat._detached_progress)
    chat.mark_detached_monitor("tu", "run_simulation", active=False)
    frames = reading.frames()
    assert _shown(frames) == ["P1 before", "P2 after"]
    assert _reason(frames) == ["monitor_ended"]


def test_a_reader_who_resumes_is_not_held_at_an_item_left_out(as_user, shared, chat):
    http = as_user(shared["editor"])
    _open(http, shared["P2"], "load")
    _item(chat, "from P1", shared["P1"])
    _revoke_one(shared, "P1")
    asked = []
    real = chat.progress_since
    chat.progress_since = lambda epoch, seq: asked.append(seq) or real(epoch, seq)
    _progress(http, chat, f"{chat.progress_epoch()}:0").frames()
    assert asked[0] == 0 and set(asked[1:]) == {1}


def test_an_item_says_which_project_it_is_of_or_that_it_is_of_a_draft(
    as_user, shared, chat
):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    _item(chat, "of a draft", stream_access.DRAFT)
    _item(chat, "of nothing", None)
    chat.append_detached_progress({"tool_use_id": "tu", "line": "says nothing"})
    frames = _progress(http, chat).frames()
    assert _shown(frames) == ["of a draft"]
    assert _reason(frames) == ["monitor_ended"]


@pytest.mark.parametrize("failing", ["the lookup", "the sign-in"])
def test_a_replay_closes_when_a_check_has_no_answer(
    as_user, shared, chat, monkeypatch, failing
):
    http = as_user(shared["editor"])
    _open(http, shared["P2"], "load")
    _item(chat, "one", shared["P2"])
    _item(chat, "two", shared["P1"])
    _item(chat, "three", shared["P2"])
    real, calls = stream_access.access_holds, []

    def holds(reader, may_read):
        calls.append(1)
        if len(calls) <= 2:  # the sign-in, then P2
            return real(reader, may_read)
        if failing == "the lookup":
            raise RuntimeError("no database")
        return False  # the sign-in has ended meanwhile

    monkeypatch.setattr(stream_access, "CHECK_SECONDS", 60)
    monkeypatch.setattr(stream_access, "access_holds", holds)
    frames = _progress(http, chat, f"{chat.progress_epoch()}:0").frames()
    assert _shown(frames) == ["one"]
    assert _reason(frames) == ["closed"]


def test_the_sign_in_is_checked_before_each_item(as_user, shared, chat, monkeypatch):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    _item(chat, "one", stream_access.DRAFT)
    _item(chat, "two", stream_access.DRAFT)
    calls = []
    monkeypatch.setattr(stream_access, "CHECK_SECONDS", 0)
    monkeypatch.setattr(
        stream_access, "access_holds", lambda *a: calls.append(1) or len(calls) <= 2
    )
    frames = _progress(http, chat).frames()
    assert _shown(frames) == ["one"] and _reason(frames) == ["closed"]


def test_a_project_is_not_read_again_for_each_of_its_items(
    as_user, shared, chat, monkeypatch
):
    http = as_user(shared["editor"])
    _open(http, shared["P2"], "load")
    for line in ("one", "two", "three"):
        _item(chat, line, shared["P1"])
    _revoke_one(shared, "P1")
    real, calls = stream_access.access_holds, []
    monkeypatch.setattr(stream_access, "CHECK_SECONDS", 60)
    monkeypatch.setattr(
        stream_access, "access_holds", lambda *a: calls.append(1) or real(*a)
    )
    frames = _progress(http, chat).frames()
    assert _shown(frames) == [] and _reason(frames) == ["monitor_ended"]
    assert len(calls) == 3  # the sign-in, the project, the sign-in again


def test_a_project_is_asked_about_again_after_a_while(
    as_user, shared, chat, monkeypatch
):
    http = as_user(shared["editor"])
    _open(http, shared["P2"], "load")
    chat.mark_detached_monitor("tu", "run_simulation", active=True)
    may = {"read": False}
    real = stream_access.may_read_project
    monkeypatch.setattr(
        stream_access,
        "may_read_project",
        lambda p: (lambda db, user: may["read"]) if p == shared["P1"] else real(p),
    )
    _item(chat, "one", shared["P1"])
    with _checks(3):  # the sign-in, the project, the sign-in again
        reading = _progress(http, chat)
    may["read"] = True
    time.sleep(0.4)
    _item(chat, "two", shared["P1"])
    _until(lambda: not chat._detached_progress)
    chat.mark_detached_monitor("tu", "run_simulation", active=False)
    assert _shown(reading.frames()) == ["two"]


def test_a_queue_jobs_end_carries_the_project_of_the_job(chat):
    project, job = str(uuid.uuid4()), str(uuid.uuid4())
    ja._reset_for_tests()
    ja.watch_queue_job(chat, job)
    ja._on_queue_job("terminal", SimpleNamespace(id=job, project_key=f"org:{project}"))
    [item] = chat.drain_detached_progress()
    assert (item["job_id"], item["project_uuid"]) == (job, project)
    for key in ("a name", None):
        ja.watch_queue_job(chat, other := str(uuid.uuid4()))
        ja._on_queue_job("terminal", SimpleNamespace(id=other, project_key=key))
        [item] = chat.drain_detached_progress()
        assert item["project_uuid"] is None
    ja._reset_for_tests()


def _revoke_one(shared, name):
    from db.models import ProjectMembership

    with shared["session_local"]() as db:
        project = db.get(Project, uuid.UUID(shared[name]))
        db.query(ProjectMembership).filter_by(
            user_id=shared["editor"], project_id=project.id
        ).delete()
        db.commit()


def _job_in_p1(shared):
    ja._reset_for_tests()
    ctx = _context(shared["P1"])
    ctx.solver_state["fmea_sweep"] = {"status": "running", "started_at": 1.0}
    return ja.register_study_job(
        study_key="fmea_sweep",
        tool_name="run_fmea_sweep",
        tool_use_id="tu",
        owner_user_id=str(shared["editor"]),
        project_uuid=shared["P1"],
        ctx=ctx,
    )


@pytest.mark.parametrize("ends", [False, True])
def test_the_end_of_a_job_shows_its_result_only_with_access(
    as_user, shared, chat, ends
):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    job = _job_in_p1(shared)
    chat.mark_detached_monitor("tu", "run_fmea_sweep", active=True)
    _item(chat, "one", shared["P1"])
    with _checks(2):  # the sign-in, then the project of the line
        reading = _progress(http, chat)
    if ends:
        _revoke(shared)
        time.sleep(0.2)
    chat.append_detached_progress(
        {
            "frame": "job_terminal",
            "job_id": job,
            "tool_use_id": "tu",
            "project_uuid": shared["P1"],
        }
    )
    _until(lambda: not chat._detached_progress)
    chat.mark_detached_monitor("tu", "run_fmea_sweep", active=False)
    shown = [json.loads(d) for name, d in reading.frames() if name == "job_terminal"]
    if ends:
        assert shown == [] and job not in reading.text
    else:
        [end] = shown
        assert set(end) == {"job_id", "tool_use_id", "cursor", "job"}
        assert end["job"] is not None
    ja._reset_for_tests()


@pytest.mark.parametrize("ends", [False, True])
def test_a_resume_with_a_snapshot_lists_jobs_only_with_access(
    as_user, shared, chat, ends
):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    job = _job_in_p1(shared)
    if ends:
        _revoke(shared)
    ahead = f"{chat.progress_epoch()}:99"  # past the log: answered with a snapshot
    reading = _progress(http, chat, ahead)
    [snapshot] = [json.loads(d) for n, d in reading.frames() if n == "job_snapshot"]
    assert [j["id"] for j in snapshot["jobs"]] == ([] if ends else [job])
    assert not ends or job not in reading.text
    ja._reset_for_tests()


def test_no_snapshot_is_sent_after_access_ended_while_the_stream_was_open(
    as_user, shared, chat, monkeypatch
):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    job = _job_in_p1(shared)
    chat.mark_detached_monitor("tu", "run_fmea_sweep", active=True)
    _item(chat, "one", shared["P1"])
    gap = threading.Event()
    asked = []
    real = chat.progress_since

    def since(epoch, seq):
        asked.append(1)
        return ("snapshot", [], 1) if gap.is_set() else real(epoch, seq)

    monkeypatch.setattr(chat, "progress_since", since)
    reading = _progress(http, chat, f"{chat.progress_epoch()}:0")
    _until(lambda: len(asked) > 2)
    _revoke(shared)
    time.sleep(0.2)
    gap.set()
    chat.mark_detached_monitor("tu", "run_fmea_sweep", active=False)
    frames = reading.frames()
    assert "job_snapshot" not in _names(frames)
    assert _reason(frames) == ["monitor_ended"]
    assert job not in reading.text
    ja._reset_for_tests()


def test_a_stream_whose_checks_hang_starts_two_and_then_ends(run, monkeypatch):
    monkeypatch.setattr(stream_access, "TIMEOUT_SECONDS", 0.1)
    release, started = threading.Event(), []

    def hang(*args):
        started.append(1)
        release.wait(10)
        return True

    reading = run.read(run.http)
    monkeypatch.setattr(stream_access, "access_holds", hang)
    try:
        _until(lambda: started)
        run.queue.put("held back")
        frames = reading.frames()
        time.sleep(0.3)
    finally:
        release.set()
    assert _lines(frames) == ["one"] and _names(frames) == ["closed"]
    assert len(started) == 2


def test_lines_of_the_final_drain_wait_for_the_check(run, monkeypatch):
    reading = run.read(run.http)
    monkeypatch.setattr(
        stream_access, "access_holds", lambda *a: 1 / 0
    )  # no check answers
    time.sleep(0.1)
    run.queue.put("the last line")
    run.status("completed")
    frames = reading.frames()
    assert _lines(frames) == ["one"] and _names(frames) == ["closed"]


def test_the_progress_stream_starts_no_third_check(as_user, shared, chat, monkeypatch):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    chat.append_detached_progress(
        {"frame": "job_terminal", "job_id": "j", "tool_use_id": "tu"}
    )
    _item(chat, "later", shared["P1"])
    calls = []

    def flaky(reader, may_read, real=stream_access.access_holds):
        calls.append(1)
        return real(reader, may_read) if len(calls) == 1 else 1 / 0

    monkeypatch.setattr(stream_access, "access_holds", flaky)
    monkeypatch.setattr(stream_access, "CHECK_SECONDS", 60)
    frames = _progress(http, chat).frames()
    assert _shown(frames) == [] and _reason(frames) == ["closed"]
    assert len(calls) == 3  # the sign-in, then the project twice


def test_the_monitor_records_the_project_of_each_line(chat):
    ctx = SimpleNamespace(
        project_uuid="p-1",
        solver_state_lock=threading.Lock(),
        solver_state={"status": "running", "log_queue": BufferedLogQueue()},
    )
    start_detached_solver_monitor(
        chat, ctx, tool_use_id="tu", tool_name="run_simulation", poll_interval=0.01
    )
    q = ctx.solver_state["log_queue"]
    _until(lambda: q._subscribers)
    q.put("a line")
    _until(lambda: chat._detached_progress)
    ctx.solver_state["status"] = "completed"
    [item] = [i for i in chat.drain_detached_progress() if "line" in i]
    assert item["project_uuid"] == "p-1"
    _until(lambda: not chat.detached_monitor_active())
