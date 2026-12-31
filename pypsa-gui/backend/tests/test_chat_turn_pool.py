"""
Running chat turns have places of their own (SERVER-GROW-1, step 1).

Everything here goes through the real `main.app`. `TestClient` as a context
manager runs one event loop, so requests sent from several threads share the
loop and its thread limiter, as they do on a server. Two such clients are two
loops, which the counts in `turn_pool` have to span.
"""

from __future__ import annotations

import asyncio
import gc
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import anyio
import pytest
from sqlalchemy import event
from starlette.requests import Request
from starlette.testclient import TestClient

import main
from harness import loop, turn_pool
from harness.protocol import LLMEvent
from services import chat_tools
from services.pypsa_service import PyPSAService

STREAM = "/api/chat/stream"
PATIENCE = 20.0


@pytest.fixture(autouse=True)
def _clean():
    loop._reset_sessions_for_tests()
    assert turn_pool.in_use() == {}
    yield
    loop._reset_sessions_for_tests()
    assert turn_pool.in_use() == {}


def until(condition, what: str) -> None:
    deadline = time.monotonic() + PATIENCE
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.01)


def frames(response) -> list[tuple[str, dict]]:
    out = []
    for block in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


class Blocked:
    """A provider or turn that waits until the test lets it go."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self._lock = threading.Lock()
        self.waiting = 0

    def wait(self) -> None:
        with self._lock:
            self.waiting += 1
        assert self.go.wait(PATIENCE * 3)

    def turn(self, session, message, **_kwargs):
        yield "session_init", {"session_id": session.session_id}
        self.wait()
        yield "session_done", {"reason": "complete"}

    def stream(self, _request):
        self.wait()
        yield LLMEvent(type="text_delta", text="Hello")
        yield LLMEvent(type="message_done", blocks=[{"type": "text", "text": "Hello"}])


@pytest.fixture
def blocked(monkeypatch):
    """Turns that block inside the turn generator."""
    b = Blocked()
    monkeypatch.setattr(loop, "run_turn", b.turn)
    yield b
    b.go.set()


@pytest.fixture
def waiting_for_model(monkeypatch):
    """The real turn loop, blocked in the provider."""
    b = Blocked()
    monkeypatch.setattr(loop, "_provider_for_profile", lambda *_a, **_k: (b, None))
    yield b
    b.go.set()


@pytest.fixture
def many_per_user(monkeypatch):
    monkeypatch.setattr(turn_pool, "MAX_TURNS_PER_USER", turn_pool.MAX_TURNS)


@pytest.fixture
def senders():
    pool = ThreadPoolExecutor(max_workers=turn_pool.MAX_TURNS + 10)
    yield pool
    for session in list(loop._SESSIONS.values()):
        session.abort_event.set()
    pool.shutdown(wait=True)


def send(client, name: str, **body):
    return client.post(STREAM, json={"session_id": name, "message": "hello", **body})


# ── The point of it ─────────────────────────────────────────────────────────


def test_a_page_read_while_every_place_is_taken(
    client, blocked, many_per_user, senders
):
    count = turn_pool.MAX_TURNS
    turns = [senders.submit(send, client, f"many-{i}") for i in range(count)]
    try:
        until(lambda: blocked.waiting == count, "every turn to wait at the same time")
        read = senders.submit(client.get, "/api/simulation/status").result(
            timeout=PATIENCE
        )
        assert read.status_code == 200
        assert not any(t.done() for t in turns), "the turns must still be waiting"
    finally:
        blocked.go.set()
    assert all(t.result(timeout=PATIENCE).status_code == 200 for t in turns)


@pytest.mark.parametrize("waits_for", ["model", "card"])
def test_connections_in_use_while_turns_wait(
    client,
    _auth_db,
    waiting_for_model,
    senders,
    waits_for,
):
    engine, _ = _auth_db
    held = []

    def out(*_a):
        held.append(1)

    def back(*_a):
        held.pop()

    event.listen(engine, "checkout", out)
    event.listen(engine, "checkin", back)
    card = {
        "script": [
            {
                "type": "tool_call",
                "tool_use_id": "t1",
                "name": "delete_project",
                "args": {"name": "x"},
                "safety_tier": "destructive",
            },
            {"type": "session_done"},
        ]
    }
    names = [f"db-{waits_for}-{i}" for i in range(5)]
    try:
        body = card if waits_for == "card" else {}
        turns = [senders.submit(send, client, n, **body) for n in names]
        sessions = loop._SESSIONS

        def all_wait():
            if waits_for == "model":
                return waiting_for_model.waiting == 5
            return all(
                n in sessions and sessions[n].pending_confirmations for n in names
            )

        until(all_wait, f"5 turns to wait for a {waits_for}")
        until(lambda: not held, "the turns' requests to give their connections back")
        assert not any(t.done() for t in turns)
    finally:
        waiting_for_model.go.set()
        for n in names:
            client.post(f"/api/chat/{n}/abort")
        event.remove(engine, "checkout", out)
        event.remove(engine, "checkin", back)
    assert all(t.result(timeout=PATIENCE).status_code == 200 for t in turns)


# ── A full pool ─────────────────────────────────────────────────────────────


def assert_refused(response, message):
    assert response.status_code == 200
    assert frames(response) == [
        ("error", {"error_kind": "chat_server_busy", "message": message}),
        ("session_done", {"reason": "chat_server_busy"}),
    ]


def test_one_users_share_is_not_everybodys(
    client,
    other_org_client,
    blocked,
    senders,
    monkeypatch,
):
    monkeypatch.setattr(turn_pool, "MAX_TURNS", 3)
    monkeypatch.setattr(turn_pool, "MAX_TURNS_PER_USER", 2)
    mine = [senders.submit(send, client, f"mine-{i}") for i in range(2)]
    until(lambda: blocked.waiting == 2, "the first user's turns")

    assert_refused(
        send(client, "mine-3"),
        "You already have 2 chats running, the most one user can have at once. "
        "Wait for one to finish, or stop one, then try again.",
    )
    theirs = senders.submit(send, other_org_client, "theirs-1")
    until(lambda: blocked.waiting == 3, "the second user's turn")
    assert_refused(send(other_org_client, "theirs-2"), turn_pool.SERVER_FULL)

    # Nothing about the refused turns exists.
    assert not {"mine-3", "theirs-2"} & set(loop._SESSIONS)
    blocked.go.set()
    for t in [*mine, theirs]:
        assert frames(t.result(timeout=PATIENCE))[-1][0] == "session_done"
    assert frames(send(client, "mine-3"))[-1] == (
        "session_done",
        {"reason": "complete"},
    )


def test_a_limit_of_one_chat_reads_as_one_chat(monkeypatch):
    monkeypatch.setattr(turn_pool, "MAX_TURNS_PER_USER", 1)
    place = turn_pool.take("u")
    try:
        with pytest.raises(turn_pool.NoPlace) as refused:
            turn_pool.take("u")
        assert str(refused.value) == (
            "You already have a chat running, the most one user can have at once. "
            "Wait for it to finish, or stop it, then try again."
        )
    finally:
        place.release()


def test_the_desktop_user_may_use_every_place(
    _auth_db, blocked, senders, monkeypatch, tmp_path
):
    import local_mode

    monkeypatch.setenv("PYPSAGUI_LOCAL_MODE", "1")
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setattr(turn_pool, "MAX_TURNS", 3)
    monkeypatch.setattr(turn_pool, "MAX_TURNS_PER_USER", 1)
    _engine, session_local = _auth_db
    with session_local() as db:
        local_mode.ensure_local_identity(db)
    try:
        with TestClient(main.app) as c:
            turns = [senders.submit(send, c, f"local-{i}") for i in range(3)]
            until(lambda: blocked.waiting == 3, "three turns of the one user")
            assert_refused(send(c, "local-4"), turn_pool.SERVER_FULL)
            blocked.go.set()
            assert all(t.result(timeout=PATIENCE).status_code == 200 for t in turns)
    finally:
        with session_local() as db:
            local_mode.remove_local_identity(db)


def test_stop_and_approval_work_when_the_pool_is_full(
    client, blocked, senders, monkeypatch
):
    monkeypatch.setattr(turn_pool, "MAX_TURNS", 2)
    script = [
        {
            "type": "tool_call",
            "tool_use_id": "t1",
            "name": "delete_project",
            "args": {"name": "x"},
            "safety_tier": "destructive",
        },
        {"type": "session_done"},
    ]
    carded = senders.submit(send, client, "carded", script=script)
    until(
        lambda: getattr(loop._SESSIONS.get("carded"), "pending_confirmations", None),
        "the card",
    )
    running = senders.submit(send, client, "running")
    until(lambda: blocked.waiting == 1, "the running turn")
    assert_refused(send(client, "third"), turn_pool.SERVER_FULL)

    token = next(iter(loop._SESSIONS["carded"].pending_confirmations))
    answer = client.post(
        "/api/chat/carded/confirm", json={"token": token, "decision": "approve"}
    )
    assert answer.status_code == 200, answer.text
    assert frames(carded.result(timeout=PATIENCE))[-1][0] == "session_done"

    assert client.post("/api/chat/running/abort").status_code == 200
    assert loop._SESSIONS["running"].abort_event.is_set()
    blocked.go.set()
    running.result(timeout=PATIENCE)


def test_a_refused_turn_uses_nothing_up(client, monkeypatch):
    """No rate-limit token, utterance, continuation or goal round is spent."""
    from harness import continuation, ratelimit

    ran = []

    def turn(session, message, **kwargs):
        if kwargs.get("continuation_job_id"):
            continuation.claim(session, kwargs["continuation_job_id"])
        ran.append(kwargs)
        yield "session_done", {"reason": "complete"}

    claimed = []
    monkeypatch.setattr(
        continuation, "claim", lambda _s, job: claimed.append(job) or "go on"
    )
    assert send(client, "kept", script=[{"type": "session_done"}]).status_code == 200
    kept = loop._SESSIONS["kept"]
    kept.goal = {
        "objective": "o",
        "max_rounds": 5,
        "rounds_used": 1,
        "phase": "active",
        "reason": None,
        "generation": 0,
    }
    before = (dict(kept.goal), list(kept.messages), kept.profile_id, kept.model)
    from services import utterance_admission

    monkeypatch.setattr(ratelimit, "STREAM_RATE_CAPACITY", 1.0)
    monkeypatch.setattr(ratelimit, "STREAM_RATE_REFILL_PER_SEC", 0.0)
    monkeypatch.setattr(turn_pool, "MAX_TURNS", 0)
    utterance = {"utterance_id": "u-1", "generation": 1}
    assert_refused(send(client, "kept", **utterance), turn_pool.SERVER_FULL)
    assert_refused(
        send(client, "kept", assurance={"version": 1, "mode": "strict"}),
        turn_pool.SERVER_FULL,
    )
    follow_up = {"message": "", "continuation_job_id": "fg:0123abcd"}
    assert_refused(send(client, "kept", **follow_up), turn_pool.SERVER_FULL)
    assert claimed == []
    assert utterance_admission._DEFAULT.active_utterance("kept") is None
    assert (dict(kept.goal), list(kept.messages), kept.profile_id, kept.model) == before

    # The one rate-limit token is still there, and the follow-up still open.
    monkeypatch.setattr(turn_pool, "MAX_TURNS", 1)
    monkeypatch.setattr(loop, "run_turn", turn)
    assert send(client, "kept", **follow_up).status_code == 200
    assert claimed == ["fg:0123abcd"]


def test_a_refused_voice_message_can_be_sent_again(
    client, waiting_for_model, monkeypatch
):
    waiting_for_model.go.set()
    voice = {"utterance_id": "u-again", "generation": 1}
    monkeypatch.setattr(turn_pool, "MAX_TURNS", 0)
    assert_refused(send(client, "voice", **voice), turn_pool.SERVER_FULL)
    monkeypatch.setattr(turn_pool, "MAX_TURNS", 1)
    names = [name for name, _ in frames(send(client, "voice", **voice))]
    assert "token" in names and "error" not in names


# ── Every way out gives the place back (the autouse fixture checks the counts) ─


def test_refusals_after_the_place_was_taken(client, other_org_client, monkeypatch):
    from harness import ratelimit

    script = {"script": [{"type": "session_done"}]}
    assert send(client, "owned", **script).status_code == 200
    assert send(other_org_client, "owned", **script).status_code == 403
    monkeypatch.setattr(loop, "session_replica_allows", lambda _s: False)
    assert send(client, "owned", **script).status_code == 409
    monkeypatch.undo()
    assert send(client, "owned", checked_scope={}).status_code == 422
    monkeypatch.setattr(ratelimit, "STREAM_RATE_CAPACITY", 1.0)
    monkeypatch.setattr(ratelimit, "STREAM_RATE_REFILL_PER_SEC", 0.0)
    assert send(client, "owned", **script).status_code == 200
    assert send(client, "owned", **script).status_code == 429
    assert turn_pool.in_use() == {}


def test_an_exception_before_the_stream(client, monkeypatch):
    from services import llm_config

    def broken(*_a):
        raise RuntimeError("profile store is broken")

    monkeypatch.setattr(llm_config, "resolve_legacy_model", broken)
    with pytest.raises(RuntimeError, match="profile store"):
        send(client, "broken")
    assert turn_pool.in_use() == {}


def test_an_exception_inside_the_turn(client, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("turn failed")
        yield

    monkeypatch.setattr(loop, "run_turn", broken)
    assert frames(send(client, "broken-turn"))[0][1]["error_kind"] == "internal_error"
    until(lambda: turn_pool.in_use() == {}, "the place to come back")


# ── A client that goes away. TestClient cannot, so these speak ASGI. ────────


def _scope(spec: str) -> dict:
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec},
        "http_version": "1.1",
        "method": "POST",
        "path": "/",
        "headers": [],
    }


@pytest.mark.parametrize(
    ("how", "spec"),
    [
        ("disconnect", "2.3"),
        ("send_fails", "2.4"),
        # Up to 2.3 Starlette's task group waits for the step; from 2.4 it has none.
        ("task_cancelled", "2.3"),
        ("task_cancelled", "2.4"),
        # As under an `http` middleware, which runs the app inside a scope.
        ("scope_cancelled", "2.3"),
        ("scope_cancelled", "2.4"),
    ],
)
def test_the_place_is_held_until_the_step_has_ended(how, spec):
    """The client leaves while a step of the turn (a tool call, say) still runs."""
    running, go, log = threading.Event(), threading.Event(), []

    def turn():
        try:
            yield b"first"
            running.set()
            assert go.wait(PATIENCE)
            log.append("step ended")
            yield b"second"
            log.append("ran on")
        finally:
            log.append(
                ("closed", threading.current_thread() is threading.main_thread())
            )

    async def drive():
        response = turn_pool.TurnResponse(
            turn(), turn_pool.take("u"), on_unstarted=lambda: log.append("unstarted")
        )
        gone = asyncio.Event()

        async def receive():
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send_(_message):
            if gone.is_set() and how == "send_fails":
                raise OSError("client left")

        around = anyio.CancelScope()

        async def serve():
            with around:
                await response(_scope(spec), receive, send_)

        task = asyncio.create_task(serve())
        while not running.is_set():
            await asyncio.sleep(0.01)
        gone.set()
        if how == "task_cancelled":
            task.cancel()
        elif how == "scope_cancelled":
            around.cancel()
        await asyncio.sleep(0.2)
        assert turn_pool.in_use() == {"u": 1} and log == []
        go.set()
        await asyncio.wait([task], timeout=PATIENCE)
        assert task.done()
        task.cancelled() or task.exception()

    asyncio.run(drive())
    assert log == ["step ended", ("closed", False)]
    assert turn_pool.in_use() == {}


def test_a_client_gone_before_the_first_frame():
    log = []

    def turn():
        log.append("started")
        yield b"x"

    async def drive():
        async def receive():
            return {"type": "http.disconnect"}

        async def send_(_message):
            raise OSError("client left")

        response = turn_pool.TurnResponse(
            turn(), turn_pool.take("u"), on_unstarted=lambda: log.append("unstarted")
        )
        with pytest.raises(Exception):  # noqa: B017 — Starlette's ClientDisconnect or OSError
            await response(_scope("2.4"), receive, send_)

    asyncio.run(drive())
    assert log == ["unstarted"]
    assert turn_pool.in_use() == {}


def test_a_response_that_is_never_started():
    log = []
    response = turn_pool.TurnResponse(
        iter(()), turn_pool.take("u"), on_unstarted=lambda: log.append("unstarted")
    )
    assert turn_pool.in_use() == {"u": 1}
    del response
    gc.collect()
    assert log == ["unstarted"]
    assert turn_pool.in_use() == {}


@pytest.mark.parametrize("how", ["never_started", "gone_before_the_first_frame"])
def test_a_turn_that_never_ran_stops_watching_its_client(how, monkeypatch):
    """Left on, the watcher would abort the next turn of the same chat."""
    from routers import chat

    watchers = []

    class Watcher(chat._DisconnectWatcher):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, poll_seconds=0, **kwargs)
            watchers.append(self)

    monkeypatch.setattr(chat, "_DisconnectWatcher", Watcher)

    response_over = asyncio.Event()

    async def receive():
        # The client reads as gone only from here on, so a poll during the
        # response cannot set the flag this test reads.
        await response_over.wait()
        return {"type": "http.disconnect"}

    async def send_(_message):
        raise OSError("client left")

    async def drive():
        response = await chat.chat_stream(
            chat.StreamRequest(session_id="unwatched", message="hello"),
            Request(_scope("2.4"), receive),
            acting_session_id=None,
        )
        if how == "never_started":
            del response
            gc.collect()
        else:
            with pytest.raises(Exception):  # noqa: B017 — ClientDisconnect or OSError
                await response(_scope("2.4"), receive, send_)
        response_over.set()
        await asyncio.sleep(0.1)

    asyncio.run(drive())
    assert [w.finished.is_set() for w in watchers] == [True]
    assert not loop._SESSIONS["unwatched"].abort_event.is_set()
    assert turn_pool.in_use() == {}


# ── Who the turn runs as ────────────────────────────────────────────────────


def _bound() -> dict:
    return {
        "user": chat_tools._ACTING_USER_ID.get(),
        "session": chat_tools._ACTING_SESSION_ID.get(),
        "profile": getattr(chat_tools._TURN_PROFILE.get(), "id", None),
        "project": id(PyPSAService.get_active_context()),
    }


def test_two_users_keep_their_own_identity_on_shared_threads(
    client,
    other_org_client,
    seeded_identity,
    second_identity,
    senders,
    monkeypatch,
):
    seen: dict[str, list] = {}
    threads: dict[str, set] = {}

    def turn(session, message, **_kwargs):
        rows, used = seen.setdefault(message, []), threads.setdefault(message, set())
        while len(rows) < 100 or (
            len(threads) == 2
            and len(rows) < 5000
            and not set.intersection(*threads.values())
        ):
            rows.append(_bound())
            used.add(threading.get_ident())
            yield "token", {"delta": "."}
        yield "session_done", {"reason": "complete"}

    # Threads are shared within one event loop, and each TestClient has its own.
    monkeypatch.setattr(other_org_client, "portal", client.portal)

    class Pausing(turn_pool.TurnResponse):
        """Rests after each step, so both threads are free and get swapped."""

        async def _steps(self):
            async for item in super()._steps():
                yield item
                await asyncio.sleep(0.002)

    monkeypatch.setattr(turn_pool, "TurnResponse", Pausing)
    monkeypatch.setattr(loop, "run_turn", turn)
    jobs = [
        senders.submit(send, c, f"id-{who}", message=who)
        for c, who in ((client, "one"), (other_org_client, "two"))
    ]
    assert all(j.result(timeout=PATIENCE).status_code == 200 for j in jobs)

    assert set.intersection(*threads.values()), "the turns never shared a thread"
    for who, identity in (("one", seeded_identity), ("two", second_identity)):
        first = seen[who][0]
        assert str(first["user"]) == str(identity["user_id"])
        assert first["session"] is not None and first["profile"] is not None
        assert all(row == first for row in seen[who]), (
            f"{who}'s binding changed mid-turn"
        )
    assert seen["one"][0]["session"] != seen["two"][0]["session"]
    assert seen["one"][0]["project"] != seen["two"][0]["project"]


def test_a_project_switch_reaches_the_next_steps_and_the_session(
    client,
    api_project,
    session_ctx,
    monkeypatch,
):
    """The request's own database session is closed by now: the switch goes
    through the tool's own one, with the session id the route passed on."""
    api_project("first")
    api_project("second")
    assert client.post("/api/projects/first/activate").status_code == 200
    seen = []

    def turn(session, message, **_kwargs):
        seen.append(PyPSAService.get_active_context().loaded_project)
        yield "token", {"delta": "."}
        chat_tools.DISPATCHERS["activate_project"](project_id="second")
        yield "token", {"delta": "."}
        seen.append(PyPSAService.get_active_context().loaded_project)
        yield "session_done", {"reason": "complete"}

    monkeypatch.setattr(loop, "run_turn", turn)
    assert [n for n, _ in frames(send(client, "switch"))] == [
        "token",
        "token",
        "session_done",
    ]
    assert seen[0] != seen[1]
    assert session_ctx(client).loaded_project == seen[1]


def test_a_turn_without_a_sign_in_is_refused(anon_client):
    assert send(anon_client, "anon").status_code == 401


def test_a_tool_still_checks_access_itself(
    client, other_org_client, api_project, monkeypatch
):
    api_project("private")
    refused = []

    def turn(session, message, **_kwargs):
        yield "token", {"delta": "."}
        try:
            chat_tools.DISPATCHERS["activate_project"](project_id="private")
        except Exception as exc:  # noqa: BLE001 — recorded and asserted below
            refused.append(getattr(exc, "status_code", None))
        yield "session_done", {"reason": "complete"}

    monkeypatch.setattr(loop, "run_turn", turn)
    send(other_org_client, "outsider")
    assert refused == [404]


# ── The settings ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "expected", "logged"),
    [
        (None, 100, False),
        ("1", 1, False),
        ("7", 7, False),
        ("1000", 1000, False),
        ("", 100, True),
        ("0", 100, True),
        ("-5", 100, True),
        ("many", 100, True),
        ("1001", 100, True),
        ("9" * 5000, 100, True),
    ],
)
def test_an_unusable_limit_falls_back(monkeypatch, caplog, raw, expected, logged):
    name = "PYPSA_GUI_CHAT_MAX_TURNS"
    monkeypatch.delenv(name, raising=False)
    if raw is not None:
        monkeypatch.setenv(name, raw)
    assert turn_pool._limit(name, 100) == expected
    assert (name in caplog.text) is logged


def test_the_shipped_limits():
    assert (turn_pool.MAX_TURNS, turn_pool.MAX_TURNS_PER_USER) == (100, 20)
