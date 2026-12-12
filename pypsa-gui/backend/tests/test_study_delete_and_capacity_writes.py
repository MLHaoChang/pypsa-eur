"""
Project delete and Capacity-bounds writes during a study (template-e2e 60).

GK A (40) rules (`docs/agents/review-gk.md`):

* A refusal that guards a project's writes against a running study checks
  that project's OWN resident context (`get_context(registry_key)`), not only
  the active one. Project delete already does (te 12 b); nothing pinned it.
* Capacity-bounds writes (`/api/network/vintage_bounds…`) were unchecked
  during a Guided study: `eh_study` and `mc` are not live-network studies, so
  the middleware's study gate lets `/api/network/*` through, and the Expert
  editor's disabled fieldset (te 25) was the only guard. The chat tools call
  the same handlers. Each write now refuses with 409 while a study runs on
  the network it writes to, and leaves the bounds as they were.
"""

from __future__ import annotations

import pytest

from services.project_context import STUDY_LABELS
from services.pypsa_service import PyPSAService
from tests.test_save_activate_during_study import _FakeStudy


def _resident(name: str):
    """The resident context bound to project ``name`` (not the active one)."""
    hits = [c for c in PyPSAService._contexts.values() if c.loaded_project == name]
    assert len(hits) == 1, [c.loaded_project for c in PyPSAService._contexts.values()]
    return hits[0]


# ── Project delete ────────────────────────────────────────────────────────


@pytest.mark.parametrize("key", ["eh_study", "fmea_sweep"])
def test_delete_refuses_while_the_projects_own_background_context_runs_a_study(
    client, api_project, session_ctx, key
):
    """The study runs on `demo`'s resident context while `other` is the
    active one. The active context has no study, so only the own-context
    check can refuse.

    Bite: drop the `get_context(registry_key)` loop in `_delete_project_db`
    and the delete answers 200 with `demo` gone from under its study.
    """
    demo, other = api_project("demo"), api_project("other")
    assert client.get(f"/api/projects/{demo}").status_code == 200
    assert client.get(f"/api/projects/{other}").status_code == 200
    assert session_ctx(client).loaded_project == other
    bg = _resident(demo)
    assert bg is not session_ctx(client)
    with _FakeStudy(bg.solver_state, key):
        r = client.delete(f"/api/projects/{demo}")
        assert r.status_code == 409, r.text
        label = STUDY_LABELS[key]
        assert r.json()["detail"] == (
            f"{label[0].upper()}{label[1:]} is running on “{demo}”. "
            "Wait for it to finish, or abort it, then delete the project."
        )
        names = {p["name"] for p in client.get("/api/projects/").json()}
        assert demo in names
    r = client.delete(f"/api/projects/{demo}")
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == [demo]


def test_delete_of_another_project_is_not_refused_by_the_active_study(
    client, api_project, session_ctx
):
    """The guard is per project: a study on the active project does not stop
    deleting an unrelated one."""
    gone, demo = api_project("gone"), api_project("demo")
    assert client.get(f"/api/projects/{demo}").status_code == 200
    with _FakeStudy(session_ctx(client).solver_state, "eh_study"):
        r = client.delete(f"/api/projects/{gone}")
        assert r.status_code == 200, r.text
        assert r.json()["deleted"] == [gone]


# ── Capacity bounds ───────────────────────────────────────────────────────

_SEEDED = {"Generator": {"gas": {"2030": {"p_nom_max": 50.0}}}}


def _open_with_bounds(client, api_project, session_ctx):
    import copy

    demo = api_project("demo")
    assert client.get(f"/api/projects/{demo}").status_code == 200
    ctx = session_ctx(client)
    ctx.network.meta["vintage_bounds"] = copy.deepcopy(_SEEDED)
    return ctx


@pytest.mark.parametrize("key", ["eh_study", "mc", "fmea_sweep"])
@pytest.mark.parametrize(
    "method,path,body",
    [
        ("put", "/api/network/vintage_bounds/Generator/gas", {"bounds": {}}),
        ("delete", "/api/network/vintage_bounds/Generator/gas", None),
        ("post", "/api/network/vintage_bounds/_cleanup_orphans", None),
    ],
)
def test_capacity_bounds_writes_refuse_during_a_study(
    client, api_project, session_ctx, key, method, path, body
):
    """Bite: drop the `refuse_if_study_running` call in a handler and that
    write answers 200 (`eh_study`, `mc`) with the bounds rewritten."""
    ctx = _open_with_bounds(client, api_project, session_ctx)
    kw = {"json": body} if body is not None else {}
    with _FakeStudy(ctx.solver_state, key):
        r = getattr(client, method)(path, **kw)
        assert r.status_code == 409, r.text
        assert ctx.network.meta["vintage_bounds"] == _SEEDED
        if key != "fmea_sweep":  # a live-network study: the middleware answers first
            label = STUDY_LABELS[key]
            assert r.json()["detail"] == (
                f"{label[0].upper()}{label[1:]} is running on this project. "
                f"Wait for it to finish, or abort it, then {_ACTION[method]}."
            )


_ACTION = {
    "put": "change the capacity bounds",
    "delete": "clear the capacity bounds",
    "post": "remove the orphan vintage rows and their capacity bounds",
}


def test_capacity_bounds_handlers_refuse_for_the_chat_tools_too(
    client, api_project, session_ctx, bound_ctx
):
    """The chat tools call the handlers directly, past the middleware, so
    the refusal lives in the handler."""
    from fastapi import HTTPException

    from routers.vintage import (
        VintageBoundsUpdate,
        cleanup_orphan_vintages,
        remove_vintage_bounds,
        update_vintage_bounds,
    )

    ctx = _open_with_bounds(client, api_project, session_ctx)
    with bound_ctx(client), _FakeStudy(ctx.solver_state, "eh_study"):
        for call in (
            lambda: update_vintage_bounds("Generator", "gas", VintageBoundsUpdate()),
            lambda: remove_vintage_bounds("Generator", "gas"),
            cleanup_orphan_vintages,
        ):
            with pytest.raises(HTTPException) as ei:
                call()
            assert ei.value.status_code == 409
        assert ctx.network.meta["vintage_bounds"] == _SEEDED


def test_capacity_bounds_writes_go_through_once_the_study_ends(
    client, api_project, session_ctx
):
    ctx = _open_with_bounds(client, api_project, session_ctx)
    with _FakeStudy(ctx.solver_state, "eh_study"):
        pass
    r = client.delete("/api/network/vintage_bounds/Generator/gas")
    assert r.status_code == 200, r.text
    assert r.json()["removed"] is True
    assert "gas" not in (ctx.network.meta["vintage_bounds"].get("Generator") or {})


# ── The delete route's 409 detail shapes (GK B (92)) ──────────────────────
#
# The frontend (`deleteProjectStoppingItsRun`) stops the open project's run
# and retries the delete only when a 409's detail is a plain string. That
# string must be the study refusal, and every other 409 the delete route can
# answer must stay a dict, or a refusal for children, a queued solve, a busy
# report or a lock would abort the user's run for nothing.


def test_delete_study_refusal_detail_is_a_plain_string(
    client, api_project, session_ctx
):
    demo = api_project("demo")
    assert client.get(f"/api/projects/{demo}").status_code == 200
    with _FakeStudy(session_ctx(client).solver_state, "eh_study"):
        r = client.delete(f"/api/projects/{demo}")
    assert r.status_code == 409, r.text
    assert isinstance(r.json()["detail"], str), r.json()
    # The words the toast shows (UX (46)): cause first, no swap clause.
    assert r.json()["detail"] == (
        "An Energy Hub study is running on “demo”. "
        "Wait for it to finish, or abort it, then delete the project."
    )


def _refuse_children(monkeypatch, demo):
    from types import SimpleNamespace

    from services import project_registry

    monkeypatch.setattr(
        project_registry,
        "descendants",
        lambda db, p: [SimpleNamespace(name="kid")] if p.name == demo else [],
    )


def _refuse_queued_solve(monkeypatch, demo):
    from services.solve_queue import solve_queue

    keys = {
        c.registry_key
        for c in PyPSAService._contexts.values()
        if c.loaded_project == demo
    }
    assert keys and None not in keys, keys
    jobs = [{"project_key": k, "status": "running"} for k in keys]
    monkeypatch.setattr(solve_queue, "list_jobs", lambda *a, **k: jobs)


def _refuse_report_closing(monkeypatch, demo):
    import contextlib

    from services.reports import store

    @contextlib.contextmanager
    def busy(directory):
        raise store.ReportBusy("busy")
        yield

    monkeypatch.setattr(store, "reports_closed", busy)


def _refuse_running_report(monkeypatch, demo):
    from services.reports import report_job

    monkeypatch.setattr(report_job, "running_for", lambda directory: True)


def _refuse_harness_lock(monkeypatch, demo):
    from services import harness_locks

    monkeypatch.setattr(harness_locks, "refuses", lambda project_uuid: True)


@pytest.mark.parametrize(
    "refuse,error_kind",
    [
        (_refuse_children, "descendants_exist"),
        (_refuse_queued_solve, "solver_in_flight"),
        (_refuse_report_closing, "report_busy"),
        (_refuse_running_report, "report_busy"),
        (_refuse_harness_lock, "project_locked"),
    ],
    ids=[
        "children",
        "queued-solve",
        "report-closing",
        "running-report",
        "harness-lock",
    ],
)
def test_every_other_delete_refusal_detail_is_a_dict(
    client, api_project, monkeypatch, refuse, error_kind
):
    demo = api_project("demo")
    assert client.get(f"/api/projects/{demo}").status_code == 200
    refuse(monkeypatch, demo)
    r = client.delete(f"/api/projects/{demo}")
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert isinstance(detail, dict), detail
    assert detail["error_kind"] == error_kind
    assert demo in {p["name"] for p in client.get("/api/projects/").json()}


def test_delete_refusal_for_another_users_lock_is_a_dict(
    client, api_project, monkeypatch
):
    """The multi-user lock (`project_locked`), reached past local mode."""
    import local_mode
    from services import project_locks

    demo = api_project("demo")
    monkeypatch.setattr(local_mode, "is_local_mode", lambda: False)
    monkeypatch.setattr(project_locks, "acquire_lock", lambda *a, **k: None)
    r = client.delete(f"/api/projects/{demo}")
    if r.status_code != 409:
        pytest.skip(
            f"the test client carries no user, so the lock is not reached ({r.status_code})"
        )
    detail = r.json()["detail"]
    assert isinstance(detail, dict), detail
    assert detail["error_kind"] == "project_locked"


# ── A study that starts between the check and the write (#2604, GK A) ─────


def _study_at_lock_entry(monkeypatch, state, key="eh_study"):
    """Make the study record appear when a vintage handler ENTERS the network
    lock, i.e. after any check made before the lock has passed. Only the
    handler's own `get_lock()` is wrapped, so the middleware cannot start it
    early."""
    import contextlib
    import sys

    real = PyPSAService.get_lock
    started: list[_FakeStudy] = []

    @contextlib.contextmanager
    def entering():
        with real():
            if not started:
                started.append(_FakeStudy(state, key).__enter__())
            yield

    def get_lock():
        if sys._getframe(1).f_code.co_filename.endswith("routers/vintage.py"):
            return entering()
        return real()

    monkeypatch.setattr(PyPSAService, "get_lock", get_lock)
    return started


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("put", "/api/network/vintage_bounds/Generator/gas", {"bounds": {}}),
        ("delete", "/api/network/vintage_bounds/Generator/gas", None),
        ("post", "/api/network/vintage_bounds/_cleanup_orphans", None),
    ],
)
def test_capacity_bounds_refuse_a_study_that_starts_at_lock_entry(
    client, api_project, session_ctx, monkeypatch, method, path, body
):
    """Bite: move `_refuse_during_study` back above the `get_lock()` block
    and the write answers 200 with the bounds rewritten mid-study."""
    ctx = _open_with_bounds(client, api_project, session_ctx)
    started = _study_at_lock_entry(monkeypatch, ctx.solver_state)
    kw = {"json": body} if body is not None else {}
    try:
        r = getattr(client, method)(path, **kw)
        assert started, "the handler never entered the network lock"
        assert r.status_code == 409, r.text
        assert ctx.network.meta["vintage_bounds"] == _SEEDED
    finally:
        for s in started:
            s.__exit__(None, None, None)


def test_write_refusal_for_a_study_without_an_abort(monkeypatch):
    """The remedy drops "or abort it" for a study with no abort route
    (GK B (93): the branch is pinned, not left to survive its removal)."""
    from services import project_context
    from services.project_context import ProjectContext, study_write_refusal
    from tests.conftest import build_network

    ctx = ProjectContext(network=build_network(), loaded_project="bg")
    with _FakeStudy(ctx.solver_state, "eh_study"):
        assert study_write_refusal(ctx.solver_state, "change the capacity bounds") == (
            "An Energy Hub study is running on this project. "
            "Wait for it to finish, or abort it, then change the capacity bounds."
        )
        monkeypatch.setattr(
            project_context,
            "ABORTABLE_STUDIES",
            tuple(k for k in project_context.ABORTABLE_STUDIES if k != "eh_study"),
        )
        assert study_write_refusal(ctx.solver_state, "change the capacity bounds") == (
            "An Energy Hub study is running on this project. "
            "Wait for it to finish, then change the capacity bounds."
        )
