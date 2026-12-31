# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures are imported, then named as parameters
"""A chat turn ends when its user's session or project access ends.

The turns run against a scripted model over a mocked transport. `ends` changes
what the user may use at a chosen moment of the turn.
"""

import ast
import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, update

from db.models import Project, ProjectMembership, Session, User
from harness import budget, continuation, job_holds, outcomes, solver_bridge
from harness import loop as chat_service
from services import assistant_tasks, chat_tools, run_evidence, stream_access
from services.auth_service import create_session
from services.pypsa_service import PyPSAService
from tests import test_viewer_role_chat as turns
from tests.test_viewer_role_chat import (  # noqa: F401 - fixtures
    as_user,
    baseline,
    helpers_state,
    world,
)

MARK = "a value of the project"
READ = ("list_components", {"component_class": "Bus"})
WRITE = (
    "update_component",
    {"component_class": "Generator", "name": "G1", "attrs": {"marginal_cost": 7}},
)


@pytest.fixture(autouse=True)
def quick_retry(monkeypatch):
    monkeypatch.setattr(stream_access, "RETRY_SECONDS", 0.01)


@pytest.fixture
def access(world):
    with world["session_local"]() as db:
        _, row = create_session(db, world["editor"])
        db.commit()
        reader = stream_access.Reader(world["editor"], row.id, local=False)
    return stream_access.TurnAccess(reader)


def _end(world, what):
    statement = {
        "project access": delete(ProjectMembership).where(
            ProjectMembership.user_id == world["editor"]
        ),
        "account": update(User)
        .where(User.id == world["editor"])
        .values(status="disabled"),
        "sign-in": update(Session)
        .where(Session.user_id == world["editor"])
        .values(revoked_at=datetime.now(UTC)),
    }[what]
    with world["session_local"]() as db:
        db.execute(statement)
        db.commit()


ENDS = ["project access", "account", "sign-in"]


def _tool(monkeypatch, name, body):
    monkeypatch.setitem(chat_tools.DISPATCHERS, name, body)


def _marked(monkeypatch, then=lambda: None, name="list_components"):
    calls = []

    def handler(**args):
        calls.append(args)
        then()
        return {"found": MARK}

    _tool(monkeypatch, name, handler)
    return calls


def _ended(out):
    kinds = [kind for kind, _ in out["frames"]]
    assert kinds[-2:] == ["error", "session_done"]
    error = out["frames"][-2][1]
    assert error["error_kind"] == "chat_access_ended"
    assert MARK not in json.dumps([out["frames"], out["bodies"]], default=str)
    assert MARK not in json.dumps(out["session"].messages, default=str)
    return kinds


def test_a_turn_with_access_goes_on(world, as_user, access, monkeypatch):
    calls = _marked(monkeypatch)
    out = {}
    turns._turn(world, as_user, "editor", "anthropic", READ, out, access=access)
    assert len(calls) == 1 and len(out["bodies"]) == 2
    assert MARK in json.dumps(out["bodies"][1])
    assert out["session"].turn_access is None


@pytest.mark.parametrize("ends", ENDS)
def test_a_turn_ends_when_access_ends_during_a_tool(
    world, as_user, access, monkeypatch, ends
):
    _marked(monkeypatch, lambda: _end(world, ends))
    out = {}
    turns._turn(
        world,
        as_user,
        "editor",
        "anthropic",
        READ,
        out,
        access=access,
        last="session_done",
    )
    assert "tool_result" not in _ended(out)
    assert len(out["bodies"]) == 1, "the model is not asked again"
    [result] = out["session"].messages[-1]["content"]
    assert result["type"] == "tool_result" and result["is_error"] is True


@pytest.mark.parametrize("ends", ENDS)
def test_a_turn_checks_access_before_a_tool(world, as_user, access, monkeypatch, ends):
    calls = _marked(monkeypatch)
    real = chat_service._dispatch_tool_uses

    def dispatch(*args, **kwargs):
        _end(world, ends)
        return (yield from real(*args, **kwargs))

    monkeypatch.setattr(chat_service, "_dispatch_tool_uses", dispatch)
    out = {}
    turns._turn(
        world,
        as_user,
        "editor",
        "anthropic",
        READ,
        out,
        access=access,
        last="session_done",
    )
    kinds = _ended(out)
    assert calls == [] and "tool_request" not in kinds
    assert len(out["bodies"]) == 1


def test_a_turn_checks_access_after_the_model_has_answered(
    world, as_user, access, monkeypatch
):
    real = chat_service._stream_assistant_message

    def stream(*args, **kwargs):
        outcome = yield from real(*args, **kwargs)
        _end(world, "sign-in")
        return outcome

    monkeypatch.setattr(chat_service, "_stream_assistant_message", stream)
    out = {}
    turns._turn(
        world,
        as_user,
        "editor",
        "anthropic",
        None,
        out,
        access=access,
        last="session_done",
    )
    _ended(out)
    assert [m["role"] for m in out["session"].messages] == ["user"]


def test_a_turn_without_access_asks_the_model_nothing(world, as_user, access):
    out = {}
    activate = as_user(world["editor"])
    assert activate.post(f"/api/projects/{world['project']}/activate").is_success
    access.ended(str(uuid.uuid4()))  # a project that does not exist
    turns._turn(
        world,
        as_user,
        "editor",
        "anthropic",
        READ,
        out,
        access=access,
        last="session_done",
    )
    _ended(out)
    assert out["bodies"] == []


def _dispatch(world, session, name, args, collector):
    binding = PyPSAService.bind_request_context(world["ctx"])
    chat_tools.set_acting_user(world["editor"])
    try:
        yield from chat_service.dispatch_tool_call(
            session, {"id": "call", "name": name, "input": args}, collector
        )
    finally:
        PyPSAService.reset_request_context(binding)


def _session(world, access):
    session = chat_service.ChatSession(owner_user_id=str(world["editor"]))
    session.turn_access = access
    return session


def _assert_kept_nothing(collector):
    assert [(r["is_error"], r["content"]) for r in collector] == [
        (True, "chat_access_ended")
    ]


def test_no_card_is_shown_without_access(world, access):
    _end(world, "sign-in")
    collector = []
    frames = list(
        _dispatch(
            world,
            _session(world, access),
            "delete_component",
            {"component_class": "Generator", "name": "G1"},
            collector,
        )
    )
    assert "tool_pending_confirmation" not in [kind for kind, _ in frames]
    _assert_kept_nothing(collector)


@pytest.mark.parametrize("ends", ENDS)
def test_a_turn_checks_access_after_a_card(world, access, ends):
    session = _session(world, access)
    collector, kinds = [], []
    before = world["ctx"].network.generators.copy()
    for kind, payload in _dispatch(
        world,
        session,
        "delete_component",
        {"component_class": "Generator", "name": "G1"},
        collector,
    ):
        kinds.append(kind)
        if kind == "tool_pending_confirmation":
            _end(world, ends)
            session.record_decision(payload["confirmation_token"], "approve")
    assert "tool_pending_confirmation" in kinds and "tool_result" not in kinds
    assert world["ctx"].network.generators.equals(before)
    assert collector[0]["is_error"] is True


def test_a_turn_checks_access_after_a_failed_tool(world, access, monkeypatch):
    def handler(**_):
        _end(world, "project access")
        raise ValueError(MARK)

    _tool(monkeypatch, "list_components", handler)
    collector = []
    frames = list(_dispatch(world, _session(world, access), *READ, collector))
    assert MARK not in json.dumps(frames, default=str)
    _assert_kept_nothing(collector)


def _approve_all(world, session, call, collector):
    kinds = []
    for kind, payload in _dispatch(world, session, *call, collector):
        kinds.append(kind)
        if kind == "tool_pending_confirmation":
            session.record_decision(payload["confirmation_token"], "approve")
    return kinds


def test_a_plan_step_reads_that_access_ended(world, access, monkeypatch):
    finished, released = [], []
    monkeypatch.setattr(assistant_tasks, "begin_step", lambda *a: "ticket")
    monkeypatch.setattr(assistant_tasks, "register_worker", lambda *a: None)
    monkeypatch.setattr(
        assistant_tasks, "finish_step", lambda *a, **k: finished.append((a, k))
    )
    monkeypatch.setattr(outcomes, "release_note", released.append)
    _marked(monkeypatch, lambda: _end(world, "account"), name="update_component")
    collector = []
    kinds = _approve_all(world, _session(world, access), WRITE, collector)
    assert "tool_result" not in kinds
    _assert_kept_nothing(collector)
    assert finished == [(("ticket",), {"error": "chat_access_ended"})]
    assert [note["tool"] for note in released] == ["update_component"]


class _Ends:
    """A turn's access that ends when told to."""

    now = False

    def ended(self, project_uuid, max_age=0.0):
        return self.now


@pytest.mark.parametrize("ends", [False, True])
def test_a_turn_checks_access_before_a_late_result(world, monkeypatch, ends):
    access, collector = _Ends(), []
    _marked(monkeypatch, name="update_component")

    def serve_late(*_):
        access.now = ends
        return {"ended": "result", "result": {"found": MARK}, "outcome": None}

    monkeypatch.setattr(job_holds, "serve_late", serve_late)
    monkeypatch.setattr(
        chat_service,
        "_served_late",
        lambda *a: iter([("tool_result", {"found": MARK})]),
    )
    kinds = _approve_all(world, _session(world, access), WRITE, collector)
    assert ("tool_result" in kinds) is not ends
    if ends:
        _assert_kept_nothing(collector)


def test_a_waiting_tool_shows_its_progress_only_with_access(world, monkeypatch):
    access, collector, shown = _Ends(), [], []
    session = _session(world, access)
    go = threading.Event()

    def handler(job_id, **_):
        for status in ("queued", "running", "finishing"):
            go.clear()
            access.now = status == "finishing"
            session.job_wait_progress = {"job_id": job_id, "status": status}
            go.wait(1)
        return {"found": MARK}

    _tool(monkeypatch, "wait_for_job", handler)
    for kind, payload in _dispatch(
        world, session, "wait_for_job", {"job_id": "j"}, collector
    ):
        if kind == "tool_progress":
            shown.append(payload["line"])
            go.set()
    assert shown == ["Job j: queued", "Job j: running"]
    _assert_kept_nothing(collector)


def test_a_plans_solve_shows_its_lines_only_with_access(world, monkeypatch):
    access, collector, shown = _Ends(), [], []
    state = world["ctx"].solver_state
    kept = dict(state)

    def lines(*_, **__):
        yield {"line": "one", "kind": "INFO"}
        access.now = True
        yield {"line": "two", "kind": "INFO"}

    _tool(
        monkeypatch,
        "run_simulation",
        lambda **_: state.update(status="running") or {"status": "started"},
    )
    monkeypatch.setattr(assistant_tasks, "begin_step", lambda *a: "ticket")
    monkeypatch.setattr(assistant_tasks, "finish_step", lambda *a, **k: None)
    monkeypatch.setattr(assistant_tasks, "await_job", lambda *a: "path")
    monkeypatch.setattr(continuation, "follow_job", lambda *a, **k: threading.Event())
    monkeypatch.setattr(chat_service, "solver_log_bridge", lines)
    monkeypatch.setattr(
        solver_bridge, "start_detached_solver_monitor", lambda *a, **k: None
    )
    monkeypatch.setattr(run_evidence, "start_foreground_run", lambda *a, **k: None)
    session = _session(world, access)
    try:
        for kind, payload in _dispatch(world, session, "run_simulation", {}, collector):
            if kind == "tool_pending_confirmation":
                session.record_decision(payload["confirmation_token"], "approve")
            if kind == "tool_progress":
                shown.append(payload["line"])
    finally:
        state.clear()
        state.update(kept)
    assert shown == ["one"]
    _assert_kept_nothing(collector)


def test_a_started_solve_stays_with_its_project(world, access, monkeypatch):
    """The solve is registered, followed and recorded for the project as
    always; the conversation gets nothing of it."""
    state = world["ctx"].solver_state
    kept = dict(state)
    followed, recorded = [], []

    def handler(**_):
        state["status"] = "running"
        _end(world, "project access")
        return {"status": "started", "found": MARK}

    _tool(monkeypatch, "run_simulation", handler)
    monkeypatch.setattr(
        solver_bridge,
        "start_detached_solver_monitor",
        lambda session, ctx, **k: followed.append((ctx.project_uuid, k["job_id"])),
    )
    monkeypatch.setattr(
        run_evidence,
        "start_foreground_run",
        lambda ctx, **k: recorded.append((ctx.project_uuid, k["job_id"])),
    )
    collector = []
    try:
        kinds = _approve_all(
            world, _session(world, access), ("run_simulation", {}), collector
        )
        assert state["status"] == "running"
    finally:
        state.clear()
        state.update(kept)
    assert "tool_result" not in kinds
    _assert_kept_nothing(collector)
    [(project, job)] = followed
    assert str(project) == world["project"] and job
    assert recorded == followed


def test_a_turn_set_to_view_only_goes_on_and_changes_nothing(
    world, as_user, access, monkeypatch
):
    calls = _marked(monkeypatch, name="update_component")
    real = chat_service._dispatch_tool_uses

    def dispatch(*args, **kwargs):
        with world["session_local"]() as db:
            db.execute(
                update(ProjectMembership)
                .where(ProjectMembership.user_id == world["editor"])
                .values(role="viewer")
            )
            db.commit()
        return (yield from real(*args, **kwargs))

    monkeypatch.setattr(chat_service, "_dispatch_tool_uses", dispatch)
    out = {}
    turns._turn(world, as_user, "editor", "anthropic", WRITE, out, access=access)
    assert calls == [] and len(out["bodies"]) == 2


@pytest.mark.parametrize("then", ["deleted", "another", "a draft"])
def test_a_turn_that_leaves_its_own_project_goes_on(world, access, monkeypatch, then):
    with world["session_local"]() as db:
        row = db.get(Project, uuid.UUID(world["project"]))
        other = Project(
            id=uuid.uuid4(),
            name="Another",
            org_id=row.org_id,
            created_by=world["editor"],
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            storage_path=row.storage_path + "-other",
        )
        db.add(other)
        db.commit()
        other_id = str(other.id)

    def handler(**_):
        if then == "deleted":
            _end(world, "project access")
        world["ctx"].project_uuid = other_id if then == "another" else None
        return {"found": MARK}

    _tool(monkeypatch, "list_components", handler)
    kept = world["ctx"].project_uuid
    collector = []
    try:
        frames = list(_dispatch(world, _session(world, access), *READ, collector))
    finally:
        world["ctx"].project_uuid = kept
    assert "tool_result" in [kind for kind, _ in frames]
    assert MARK in json.dumps(collector)


@pytest.mark.parametrize("ends", [None, "project access"])
def test_a_late_result_is_kept_only_with_access(world, access, monkeypatch, ends):
    monkeypatch.setattr(budget, "PER_TOOL_TIMEOUT_SECONDS", 0.3)
    release, done = threading.Event(), threading.Event()

    def handler(**_):
        release.wait(10)
        done.set()
        return {"found": MARK}

    _tool(monkeypatch, "update_component", handler)
    session = _session(world, access)
    collector = []
    kinds = []
    for kind, payload in _dispatch(world, session, *WRITE, collector):
        kinds.append((kind, payload.get("error_kind")))
        if kind == "tool_pending_confirmation":
            session.record_decision(payload["confirmation_token"], "approve")
    assert ("tool_error", "tool_timeout") in kinds
    [hold] = session.job_holds.values()
    if ends:
        _end(world, ends)
    release.set()
    assert hold.settled.wait(10)
    assert bool(job_holds._late(session)) is (ends is None)
    assert session.job_holds == {}


def test_a_failed_check_is_tried_once_more(access, monkeypatch, world):
    real, calls = stream_access.access_holds, []
    monkeypatch.setattr(
        stream_access.time, "sleep", lambda s: calls.append(f"wait {s}")
    )

    def flaky(*args):
        calls.append(1)
        if len(calls) in (1, 4, 6):
            raise RuntimeError("no database")
        return real(*args)

    monkeypatch.setattr(stream_access, "access_holds", flaky)
    assert access.ended(world["project"]) is False
    assert calls == [1, "wait 0.01", 1]
    assert access.ended(world["project"]) is True
    assert calls == [1, "wait 0.01", 1] * 2
    assert access.ended(world["project"]) is True and len(calls) == 6


def test_a_recent_answer_counts_for_the_same_project_only(access, monkeypatch, world):
    real, calls, asked = stream_access.access_holds, [], []
    monkeypatch.setattr(
        stream_access, "access_holds", lambda *a: calls.append(1) or real(*a)
    )
    for project, max_age in [
        (world["project"], 60),
        (world["project"], 60),
        (None, 60),
        (None, 0),
    ]:
        assert access.ended(project, max_age) is False
        asked.append(len(calls))
    assert asked == [1, 1, 2, 3]


def test_a_turn_without_a_browser_session_checks_account_and_project(world):
    access = stream_access.TurnAccess.without_sign_in(str(world["editor"]))
    _end(world, "sign-in")
    assert access.ended(world["project"]) is False
    _end(world, "project access")
    assert access.ended(world["project"]) is True


STARTS = {"run_turn", "loop.run_turn", "chat_service.run_turn"}


def test_every_turn_the_app_starts_says_whose_access_it_checks():
    """`access=` is written out at each call, also where nobody is asked."""
    backend = Path(chat_service.__file__).parents[1]
    calls = []
    for path in backend.rglob("*.py"):
        if {"tests", "smoke"} & set(path.relative_to(backend).parts):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and ast.unparse(node.func) in STARTS:
                calls.append(path.name)
                assert "access" in {k.arg for k in node.keywords}, (
                    path.name,
                    node.lineno,
                )
    assert len(calls) == 9


@pytest.mark.parametrize(
    "checked, said",
    [
        (None, False),
        (SimpleNamespace(approved=None), True),
        (SimpleNamespace(approved={"answer_id": "a"}), False),
    ],
    ids=["ordinary", "checked", "answer-saved"],
)
def test_a_checked_turn_says_when_no_answer_was_published(checked, said):
    from harness import loop

    frames = list(loop._end_access(SimpleNamespace(assurance_turn=checked)))
    assert [event for event, _ in frames] == ["error", "session_done"]
    general = (
        "Your sign-in or your access to this project may have ended. "
        "Reload the page to check."
    )
    assert frames[0][1] == {
        "error_kind": "chat_access_ended",
        "message": ("No answer was published. " if said else "") + general,
    }
