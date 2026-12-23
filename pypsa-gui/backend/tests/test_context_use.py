"""Who edited an open project, who is using it, and what a replaced one refuses."""

from __future__ import annotations

import ast
import asyncio
import gc
import pathlib
import threading
import weakref

import anyio
import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import context_use as cu
from services import dirty_state, undo_service
from services.project_context import ProjectContext
from services.pypsa_service import PyPSAService

BACKEND = pathlib.Path(__file__).resolve().parents[1]
A, B = "user-a", "user-b"


@pytest.fixture
def ctx():
    made = ProjectContext(network=pypsa.Network())
    token = PyPSAService.bind_request_context(made)
    cu.agreed(made)
    yield made
    PyPSAService.reset_request_context(token)
    assert cu._NOTES == []


def _series():
    return pd.Series([1.0])


# ── Who has unsaved edits ─────────────────────────────────────────────────────


def test_a_context_without_a_record_answers_unknown():
    fresh = ProjectContext(network=pypsa.Network())
    assert cu.unsaved_by(fresh) == {cu.UNKNOWN}
    assert cu.unsaved_by(object()) == {cu.UNKNOWN}


def test_the_first_change_of_a_context_without_a_record_stays_unknown_too(ctx):
    fresh = ProjectContext(network=pypsa.Network())
    with cu.working(A, fresh):
        dirty_state.bump_revision(fresh)
    assert cu.unsaved_by(fresh) == {A, cu.UNKNOWN}


def test_a_loaded_context_has_nobody(ctx):
    assert cu.unsaved_by(ctx) == frozenset()


@pytest.mark.parametrize(
    "bump", [dirty_state.bump_revision, dirty_state.bump_inputs, dirty_state.mark_dirty]
)
def test_each_counter_names_its_user(ctx, bump):
    with cu.working(A, ctx):
        bump(ctx)
    assert cu.unsaved_by(ctx) == {A}
    with cu.working(B, ctx):
        bump(ctx)
    assert cu.unsaved_by(ctx) == {A, B}


@pytest.mark.parametrize("given", [True, False], ids=["given", "active"])
def test_a_dirty_flag_moves_only_on_its_own_context(ctx, given):
    """The context handed over, else the active one."""
    other = ProjectContext(network=pypsa.Network())
    cu.agreed(other)
    target, left = (other, ctx) if given else (ctx, other)
    args = (other,) if given else ()
    before = left.edits.count
    with cu.working(A, target):
        dirty_state.mark_dirty(*args)
    assert (target.results_unsaved, left.results_unsaved) == (True, False)
    assert (cu.unsaved_by(target), cu.unsaved_by(left)) == ({A}, frozenset())
    assert left.edits.count == before
    left.results_unsaved = True
    dirty_state.clear(*args)
    assert (target.results_unsaved, left.results_unsaved) == (False, True)


def test_an_undo_step_names_its_user(ctx):
    with cu.working(A, ctx):
        undo_service.push(b"n", {})
    assert cu.unsaved_by(ctx) == {A}


def test_dropping_an_undo_step_names_nobody_more(ctx):
    with cu.working(A, ctx):
        first = undo_service.push(b"n", {})
    with cu.working(B, ctx):
        assert undo_service.discard(first) is True
        assert undo_service.discard(first) is False
    assert cu.unsaved_by(ctx) == {A}


def test_a_change_with_no_work_is_unknown(ctx):
    dirty_state.mark_dirty(ctx)
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


def test_a_thread_that_outlives_its_request_is_unknown(ctx):
    import contextvars

    go = threading.Event()

    def study():
        go.wait(5)
        dirty_state.mark_dirty(ctx)

    with cu.working(A, ctx):
        copied = contextvars.copy_context()
        thread = threading.Thread(target=lambda: copied.run(study))
        thread.start()
    go.set()
    thread.join(5)
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


def test_a_work_without_a_user_is_unknown(ctx):
    with cu.working(None, ctx):
        dirty_state.mark_dirty(ctx)
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


@pytest.mark.parametrize(
    "name, value",
    [("network_revision", 7), ("input_generation", 7), ("results_unsaved", True)],
)
def test_a_counter_moved_in_place_is_seen(ctx, name, value):
    setattr(ctx, name, value)
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


def test_settings_that_cannot_be_compared_count_as_changed(ctx):
    class Config:
        def __eq__(self, other):
            raise ValueError("no answer")

    ctx.solver_state["solver_config"] = Config()
    cu.agreed(ctx)
    ctx.solver_state["solver_config"] = Config()
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


def test_a_stand_in_without_a_record_is_left_alone(ctx):
    cu.agreed(object())
    cu.undo_changed(object())
    with cu.working(A) as work:
        work.use(object())
        work.use(None)
        assert cu._NOTES == []


def test_an_unannounced_change_beside_a_save_with_no_user_is_unknown(ctx):
    note = cu.note_save("org:1", ctx)
    ctx.user_ts[("loads", "p_set", "x")] = _series()
    dirty_state.bump_revision(ctx)
    cu.drop_note(note)
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


def test_an_unannounced_change_before_the_users_own_edit_is_theirs(ctx):
    with cu.working(A, ctx):
        ctx.user_ts[("loads", "p_set", "x")] = _series()
        dirty_state.bump_revision(ctx)
    assert cu.unsaved_by(ctx) == {A}


def test_results_without_a_name_are_unknown(ctx):
    ctx.results_unsaved = True
    cu.agreed(ctx)
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


def test_a_series_put_in_place_is_seen(ctx):
    key = ("loads", "p_set", "x")
    ctx.user_ts[key] = _series()
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}
    cu.agreed(ctx)
    ctx.user_ts[key] = _series()  # the same key and values, another object
    assert cu.unsaved_by(ctx) == {cu.UNKNOWN}


def test_an_unannounced_change_from_before_is_not_the_next_users(ctx):
    ctx.user_ts[("loads", "p_set", "x")] = _series()
    with cu.working(A, ctx):
        dirty_state.bump_revision(ctx)
    assert cu.unsaved_by(ctx) == {A, cu.UNKNOWN}


def test_an_unannounced_change_of_one_user_alone_is_theirs(ctx):
    with cu.working(A, ctx):
        ctx.solver_state["solver_config"].solver_name = "gurobi"
    assert cu.unsaved_by(ctx) == {A}


def test_an_unannounced_change_while_two_users_work_is_unknown_too(ctx):
    with cu.working(A, ctx):
        with cu.working(B, ctx):
            pass
        ctx.user_ts[("loads", "p_set", "x")] = _series()
        dirty_state.bump_revision(ctx)
    assert cu.unsaved_by(ctx) == {A, cu.UNKNOWN}


def test_a_user_of_another_project_does_not_make_a_change_unknown(ctx):
    other = ProjectContext(network=pypsa.Network())
    with cu.working(B, other), cu.working(A, ctx):
        ctx.network_revision += 1
    assert cu.unsaved_by(ctx) == {A}


def test_a_work_can_start_while_a_project_is_being_saved(ctx):
    note = cu.note_save("org:one", ctx)
    try:
        with cu.working(A, ctx):
            dirty_state.bump_revision(ctx)
    finally:
        cu.drop_note(note)
    assert cu.unsaved_by(ctx) == {A}


def test_two_works_of_one_user_stay_that_user(ctx):
    with cu.working(A, ctx):
        with cu.working(A, ctx):
            pass
        ctx.user_ts[("loads", "p_set", "x")] = _series()
    assert cu.unsaved_by(ctx) == {A}


def test_the_mark_never_comes_back(ctx):
    seen = [cu.edit_mark(ctx)]
    with cu.working(A, ctx):
        for step in (b"1", b"2"):
            undo_service.push(step, {})
            seen.append(cu.edit_mark(ctx))
            undo_service.pop()
            seen.append(cu.edit_mark(ctx))
        dirty_state.mark_dirty(ctx)
        seen.append(cu.edit_mark(ctx))
        dirty_state.clear(ctx)
        seen.append(cu.edit_mark(ctx))
    assert not any(cu._same(a, b) for i, a in enumerate(seen) for b in seen[i + 1 :])


def test_agreed_keeps_an_edit_made_after_the_export(ctx):
    with cu.working(A, ctx):
        dirty_state.bump_revision(ctx)
        exported = cu.edit_mark(ctx)
    with cu.working(B, ctx):
        dirty_state.bump_revision(ctx)
    cu.agreed(ctx, exported)
    assert B in cu.unsaved_by(ctx)
    cu.agreed(ctx, cu.edit_mark(ctx))
    assert cu.unsaved_by(ctx) == frozenset()


def test_clearing_after_a_save_names_nobody(ctx):
    with cu.working(A, ctx):
        undo_service.push(b"n", {})
        dirty_state.mark_dirty(ctx)
        cu.agreed(ctx, cu.edit_mark(ctx))
        undo_service.clear()
        dirty_state.clear(ctx)
    assert cu.unsaved_by(ctx) == frozenset()


@pytest.mark.parametrize("carry", ["same", "copy"])
def test_a_new_context_for_the_same_work_takes_the_record_over(ctx, carry):
    with cu.working(A, ctx):
        dirty_state.bump_revision(ctx)
        PyPSAService.reset_network(carry=carry)
        new = PyPSAService.get_active_context()
    assert new is not ctx
    assert cu.unsaved_by(new) == cu.unsaved_by(ctx) == {A}


def test_a_replaced_network_takes_the_record_over(ctx):
    with cu.working(A, ctx):
        dirty_state.bump_revision(ctx)
    before = ctx.network_revision
    with cu.working(B, ctx):
        PyPSAService.set_network(pypsa.Network())
        new = PyPSAService.get_active_context()
    assert cu.unsaved_by(new) == {A, B}
    assert new.network_revision == before + 1


def test_a_fresh_context_takes_nothing_over(ctx):
    with cu.working(A, ctx):
        dirty_state.bump_revision(ctx)
        PyPSAService.reset_network()
        assert A not in cu.unsaved_by(PyPSAService.get_active_context())


def test_the_users_are_not_in_the_text_of_a_context(ctx):
    with cu.working("account-1234", ctx):
        dirty_state.bump_revision(ctx)
    assert "account-1234" not in repr(ctx)


#: Every place that sets a field of the mark without `dirty_state`, and what
#: the record makes of it.
DIRECT_WRITES = {
    ("services/dirty_state.py", "network_revision"): "recorded",
    ("services/dirty_state.py", "input_generation"): "recorded",
    ("services/dirty_state.py", "results_unsaved"): "recorded",
    (
        "harness/write_gate.py",
        "results_unsaved",
    ): "a rolled-back write; settled at the next record",
    (
        "harness/write_gate.py",
        "user_ts",
    ): "a rolled-back write; settled at the next record",
    ("routers/projects.py", "network_revision"): "a load; `agreed` follows",
    (
        "routers/projects.py",
        "results_unsaved",
    ): "cleared for a save, put back when it fails",
}


def test_the_places_that_change_a_context_directly_are_known():
    found = set()
    for folder in ("services", "routers", "harness"):
        for path in (BACKEND / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, (ast.Assign, ast.AugAssign)):
                    targets = (
                        node.targets if isinstance(node, ast.Assign) else [node.target]
                    )
                    for t in targets:
                        if isinstance(t, ast.Attribute) and t.attr in (
                            "network_revision",
                            "input_generation",
                            "results_unsaved",
                        ):
                            found.add((path.relative_to(BACKEND).as_posix(), t.attr))
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("clear", "update", "pop")
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "user_ts"
                ):
                    found.add((path.relative_to(BACKEND).as_posix(), "user_ts"))
    assert found == set(DIRECT_WRITES)


# ── Notes of use ──────────────────────────────────────────────────────────────


def test_a_note_stands_while_the_work_runs(ctx):
    with cu.working(A, ctx) as work:
        assert cu.in_use(ctx)
        assert not cu.in_use(ctx, but=work)
        with cu.working(B, ctx):
            assert cu.in_use(ctx, but=work)
    assert not cu.in_use(ctx)


def test_a_note_ends_after_an_error(ctx):
    with pytest.raises(ValueError):
        with cu.working(A, ctx):
            raise ValueError
    assert not cu.in_use(ctx)


def test_a_note_ends_when_settling_fails(ctx, monkeypatch):
    with cu.working(A, ctx):
        monkeypatch.setattr(cu, "_settle", lambda *a: 1 / 0)
    assert not cu.in_use(ctx)


def test_a_note_keeps_no_network_in_memory():
    made = ProjectContext(network=pypsa.Network())
    gone = weakref.ref(made)
    work = cu.Work(A)
    work.use(made)
    del made
    gc.collect()
    assert gone() is None
    assert not cu.in_use(ProjectContext(network=pypsa.Network()))
    work.end()


def test_a_held_work_goes_on_until_the_holder_is_done(ctx):
    with cu.working(A, ctx) as work:
        hold = work.held()
        hold.__enter__()
    assert cu.in_use(ctx)
    dirty_state.bump_revision(ctx)
    hold.__exit__(None, None, None)
    assert not cu.in_use(ctx)
    with work.held():  # over already
        assert work.name() == cu.UNKNOWN
        assert not cu.in_use(ctx)


def test_the_work_follows_a_switch_and_keeps_where_it_began(ctx):
    with cu.working(A, ctx) as work:
        PyPSAService.reset_network()
        new = PyPSAService.get_active_context()
        assert new is not ctx
        assert cu.in_use(new) and cu.in_use(ctx)
        assert not cu.in_use(new, but=work)
    assert not cu.in_use(new)


def test_a_context_is_noted_once(ctx):
    with cu.working(A, ctx) as work:
        work.use(ctx)
        assert len(cu._NOTES) == 1


def test_a_finished_work_takes_no_note(ctx):
    with cu.working(A) as work:
        pass
    work.use(ctx)
    work.use_key("org:1")
    assert cu._NOTES == []


def test_a_key_is_no_use_of_a_context(ctx):
    with cu.working(A) as work:
        work.use_key("org:1")
        assert not cu.in_use(ctx)


def test_a_save_is_noted_for_its_key_and_its_context(ctx):
    note = cu.note_save("org:1", ctx)
    assert cu.in_use(ctx) and cu.in_use(key="org:1")
    cu.drop_note(note)
    assert not cu.in_use(ctx) and not cu.in_use(key="org:1")


def test_a_key_is_noted_until_the_work_ends():
    with cu.working(A) as work:
        work.use_key("org:1")
        work.use_key("org:1")
        assert cu.in_use(key="org:1") and not cu.in_use(key="org:2")
        assert not cu.in_use(key="org:1", but=work)
        assert len(cu._NOTES) == 1
    assert not cu.in_use(key="org:1")


def test_each_work_has_its_own_note_of_a_key():
    with cu.working(A) as first:
        first.use_key("org:1")
        with cu.working(B) as second:
            second.use_key("org:1")
            assert cu.in_use(key="org:1", but=first)
        assert cu.in_use(key="org:1")


def test_a_work_meets_only_the_contexts_it_uses(ctx):
    other = ProjectContext(network=pypsa.Network())
    with cu.working(A, ctx) as first, cu.working(B, other) as second:
        other.retired_by = cu.Work(A)
        assert second.met_replaced()
        assert not first.met_replaced()


def test_a_note_of_a_context_that_is_gone_is_no_use_of_a_key():
    gone = ProjectContext(network=pypsa.Network())
    ref = weakref.ref(gone)
    work = cu.Work(A)
    work.use(gone)
    del gone
    gc.collect()
    try:
        assert ref() is None
        assert not cu.in_use(key="org:1")
    finally:
        work.end()


def test_notes_that_cannot_be_read_count_as_use(ctx, monkeypatch):
    monkeypatch.setattr(cu, "_NOTES", None)
    assert cu.in_use(ctx) is True


@pytest.mark.parametrize("fails", [False, True])
def test_an_evicted_project_is_in_use_until_its_save_has_ended(monkeypatch, fails):
    seen = []

    def save(victim_id, victim):
        seen.append((cu.in_use(key=victim_id), PyPSAService.get_context(victim_id)))
        if fails:
            raise RuntimeError

    monkeypatch.setattr(PyPSAService, "_contexts", {})
    monkeypatch.setattr(PyPSAService, "RESIDENT_CAP", 1)
    monkeypatch.setattr(PyPSAService, "_save_evicted_ctx", staticmethod(save))
    PyPSAService.register("org:1", ProjectContext(network=pypsa.Network()))
    try:
        PyPSAService.register("org:2", ProjectContext(network=pypsa.Network()))
    except RuntimeError:
        assert fails
    assert seen == [(True, None)]
    assert not cu.in_use(key="org:1")


@pytest.mark.parametrize("fails", [False, True])
def test_a_displaced_project_is_in_use_until_its_save_has_ended(monkeypatch, fails):
    seen = []

    def save(victim_id, victim):
        seen.append(cu.in_use(victim, key=victim_id))
        if fails:
            raise RuntimeError

    monkeypatch.setattr(PyPSAService, "_contexts", {})
    monkeypatch.setattr(PyPSAService, "_save_evicted_ctx", staticmethod(save))
    PyPSAService.register("org:1", ProjectContext(network=pypsa.Network()))
    try:
        PyPSAService.register("org:1", ProjectContext(network=pypsa.Network()))
    except RuntimeError:
        assert fails
    assert seen == [True]
    assert not cu.in_use(key="org:1")


# ── The request's work ────────────────────────────────────────────────────────


def _request(app, method="POST", path="/api/x"):
    async def send(message):
        pass

    async def go():
        await cu.ContextUseMiddleware(app)(
            {"type": "http", "method": method, "path": path}, None, send
        )

    return go


def test_a_request_is_noted_until_its_stream_and_thread_are_done(ctx):
    """The client goes away while the handler's thread is still writing."""
    writing, finish = threading.Event(), threading.Event()
    seen = {}

    def handler():
        cu.current().use(ctx)
        writing.set()
        finish.wait(5)
        seen["in_use"] = cu.in_use(ctx)

    async def app(scope, receive, send):
        from starlette.concurrency import run_in_threadpool

        await run_in_threadpool(handler)

    async def run():
        # The scope the framework cancels when the client disconnects.
        async with anyio.create_task_group() as group:
            group.start_soon(_request(app))
            await asyncio.to_thread(writing.wait, 5)
            group.cancel_scope.cancel()
            with anyio.CancelScope(shield=True):
                await anyio.sleep(0.05)
            seen["after_cancel"] = cu.in_use(ctx)
            finish.set()

    asyncio.run(run())
    assert seen == {"in_use": True, "after_cancel": True}
    assert not cu.in_use(ctx)


@pytest.mark.parametrize(
    "method, path, noted",
    [
        ("POST", "/api/x", True),
        ("DELETE", "/api/x", True),
        ("PUT", "/api/x", True),
        ("PATCH", "/api/x", True),
        ("GET", "/api/x", False),
        ("POST", "/other", False),
    ],
)
def test_only_a_changing_api_request_has_a_work(method, path, noted):
    seen = []

    async def app(scope, receive, send):
        seen.append(cu.current() is not None)

    asyncio.run(_request(app, method, path)())
    assert seen == [noted]


# ── The marks ─────────────────────────────────────────────────────────────────


@pytest.fixture(params=["retired_by", "replacing_by"])
def marked(request, ctx):
    ctx_mark = cu.Work(B)
    setattr(ctx, request.param, ctx_mark)
    return ctx_mark


def test_a_counter_reports_a_marked_context_and_never_raises(ctx, marked):
    for bump in (dirty_state.bump_revision, dirty_state.bump_inputs):
        with cu.working(A) as work:
            bump(ctx)
            assert work.reported and work.met_replaced()


def test_a_counter_of_a_marked_context_with_no_work_goes_on(ctx, marked):
    dirty_state.bump_revision(ctx)
    assert cu.current() is None


def test_a_work_knows_its_own_mark(ctx, marked):
    token = cu._WORK.set(marked)
    try:
        marked.use(ctx)
        dirty_state.bump_revision(ctx)
        assert not marked.met_replaced()
        assert cu.replaced(ctx) and not cu.replaced(ctx, but=marked)
    finally:
        cu._WORK.reset(token)
        marked.end()


def test_a_tool_is_refused_before_it_runs(ctx, marked):
    ran = []
    with cu.working(A, ctx), pytest.raises(HTTPException) as refused:
        cu.checked_tool(lambda: ran.append(1), "add_component")()
    assert refused.value.detail["error_kind"] == "project_context_replaced"
    assert ran == []


def test_a_tool_with_no_work_runs(ctx):
    assert cu.checked_tool(lambda: "ok", "add_component")() == "ok"


def test_a_tool_that_leaves_the_project_runs(ctx, marked):
    with cu.working(A, ctx):
        assert cu.checked_tool(lambda: "ok", "activate_project")() == "ok"


def test_a_tool_that_finishes_after_the_mark_is_an_error(ctx):
    def handler():
        ctx.retired_by = cu.Work(B)
        return "ok"

    with cu.working(A, ctx), pytest.raises(HTTPException):
        cu.checked_tool(handler, "add_component")()


def test_a_tool_that_changes_another_marked_context_is_an_error(ctx):
    other = ProjectContext(network=pypsa.Network())
    other.retired_by = cu.Work(B)
    with cu.working(A, ctx):
        with pytest.raises(HTTPException):
            cu.checked_tool(lambda: dirty_state.bump_inputs(other), "add_component")()
        # The next tool starts clean.
        assert cu.checked_tool(lambda: "ok", "add_component")() == "ok"


@pytest.mark.parametrize(
    "tool,runs", [("run_fmea_sweep", False), ("get_component", True)]
)
def test_the_chat_checks_a_tool_that_writes(ctx, marked, monkeypatch, tool, runs):
    from harness import confirm
    from services import chat_service, chat_tools

    ran = []
    monkeypatch.setattr(confirm, "AUTO_APPROVE_TIERS", frozenset({"execution"}))
    monkeypatch.setitem(
        chat_tools.DISPATCHERS, tool, lambda **k: ran.append(tool) or {"ok": True}
    )
    session = chat_service.ChatSession(owner_user_id=A)
    call = {"id": "call-1", "name": tool, "input": {}}
    with cu.working(A, ctx):
        frames = list(chat_service._dispatch_real_tool_call(session, call, []))
    assert frames
    assert ran == ([tool] if runs else [])


def test_the_chat_runs_an_external_tool_whatever_the_project(ctx, marked, monkeypatch):
    from harness import confirm, mcp_client
    from services import chat_service, chat_tools

    ran = []
    tool = "run_fmea_sweep"  # the name the refused case above uses
    # The card has its own tests.
    monkeypatch.setattr(confirm, "confirmation_policy", lambda *a, **k: "none")
    monkeypatch.setattr(mcp_client, "server_for", lambda session, name: "stub")
    monkeypatch.setitem(
        chat_tools.DISPATCHERS, tool, lambda **k: ran.append(tool) or {"ok": True}
    )
    session = chat_service.ChatSession(owner_user_id=A)
    call = {"id": "call-1", "name": tool, "input": {}}
    with cu.working(A, ctx):
        list(chat_service._dispatch_real_tool_call(session, call, []))
    assert ran == [tool]


def test_a_tool_the_turn_left_behind_keeps_its_note(ctx):
    import contextvars

    running, finish = threading.Event(), threading.Event()

    def handler():
        running.set()
        finish.wait(5)

    with cu.working(A, ctx):
        copied = contextvars.copy_context()
        tool = cu.checked_tool(handler, "add_component")
        thread = threading.Thread(target=lambda: copied.run(tool))
        thread.start()
        running.wait(5)
    assert cu.in_use(ctx)
    finish.set()
    thread.join(5)
    assert not cu.in_use(ctx)


def test_a_save_of_a_marked_context_writes_nothing(ctx, marked, tmp_path):
    from routers.projects import _save_context

    ctx.network.add("Bus", "b")
    ctx.loaded_project = "p"
    for owner in (None, marked):  # also inside the work that set the mark
        token = cu._WORK.set(owner)
        try:
            with pytest.raises(HTTPException) as refused:
                _save_context(ctx, "p", storage_dir=tmp_path / "p")
        finally:
            cu._WORK.reset(token)
        assert refused.value.detail["error_kind"] == "project_context_replaced"
    assert not (tmp_path / "p").exists()


def test_a_mark_set_before_the_export_stops_the_save(ctx, tmp_path, monkeypatch):
    from routers import projects

    ctx.network.add("Bus", "b")
    monkeypatch.setattr(
        projects,
        "_refuse_save_during_study",
        lambda c: setattr(c, "retired_by", cu.Work(B)),
    )
    with pytest.raises(HTTPException):
        projects._save_context(ctx, "p", storage_dir=tmp_path / "p")
    assert not (tmp_path / "p" / "network.nc").exists()


def test_no_study_starts_on_a_marked_context(ctx, marked):
    from routers import results
    from services.study import runner

    thread = threading.Thread(target=lambda: None)
    with pytest.raises(HTTPException):
        results._publish_study("mc", {"status": "running"}, thread)
    assert thread.ident is None
    with pytest.raises(runner.RunRefused) as refused:
        runner._refuse_busy(ctx)
    assert refused.value.args


def test_nothing_in_the_app_sets_a_mark():
    """The marks and what they refuse are in place; no Save As sets one yet."""
    for path in BACKEND.rglob("*.py"):
        if "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            targets = node.targets if isinstance(node, ast.Assign) else []
            assert not any(
                isinstance(t, ast.Attribute)
                and t.attr in ("retired_by", "replacing_by")
                for t in targets
            ), path
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "setattr":
                assert not any(
                    getattr(a, "value", None) in ("retired_by", "replacing_by")
                    for a in node.args
                ), path
            if isinstance(node, ast.keyword):
                assert node.arg not in ("retired_by", "replacing_by"), path
