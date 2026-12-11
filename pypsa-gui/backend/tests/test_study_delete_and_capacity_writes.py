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
        assert f"delete '{demo}'" in str(r.json()["detail"])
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
