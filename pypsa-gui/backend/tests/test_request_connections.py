"""
How many database connections a request holds, and until when.

The app-level steps (`deps.bind_active_project` and
`project_write_gate.check_project_write`) each use a session of their own and
close it before the route starts. Everything here goes through `main.app`.
"""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import deps
from services import active_project, project_write_gate
from services.auth_service import resolve_session_row
from services.pypsa_service import PyPSAService
from settings import get_settings
from tests import test_viewer_role_gate as roles
from tests.slow_reader import connections  # noqa: F401 (fixture)

baseline = roles.baseline
helpers_state = roles.helpers_state
world = roles.world
as_user = roles.as_user

STATUS = "/api/simulation/status"


@pytest.fixture
def at_route_start(connections, monkeypatch):
    """Connections held when the status route's own code runs."""
    from routers import simulation

    held = []
    real = simulation._state_snapshot

    def snapshot():
        held.append(connections.held)
        return real()

    monkeypatch.setattr(simulation, "_state_snapshot", snapshot)
    return held


def test_nothing_is_held_when_the_route_starts(client, connections, at_route_start):
    assert client.get(STATUS).status_code == 200
    assert at_route_start and set(at_route_start) == {0}
    assert (connections.most, connections.held) == (1, 0)


def test_nothing_is_held_when_the_binding_raises(
    client, connections, at_route_start, monkeypatch
):
    def broken(db, session):
        assert session.user_id and connections.held == 1
        raise RuntimeError("cannot resolve")

    monkeypatch.setattr(active_project, "resolve_for_session", broken)
    refused = client.get(STATUS)
    assert (refused.status_code, refused.json()["code"]) == (
        503,
        deps.PROJECT_LOOKUP_UNAVAILABLE,
    )
    assert at_route_start == [], "the route never runs"
    assert connections.held == 0


def test_a_refused_write_gives_its_connection_back(world, as_user, connections):
    viewer = as_user(world["viewer"])
    connections.most = 0
    refused = viewer.patch(f"/api/projects/{world['project']}/settings", json={})
    assert refused.status_code == 403
    assert refused.json()["detail"]["error_kind"] == project_write_gate.KIND
    assert (connections.most, connections.held) == (1, 0)


def test_a_write_whose_route_uses_the_database(world, client, connections):
    url = f"/api/projects/{world['project']}/activate"
    assert client.post(url).status_code == 200
    connections.most = 0
    assert client.post(url).status_code == 200
    assert (connections.most, connections.held) == (1, 0)


def test_a_write_check_that_raises_gives_its_connection_back(
    world, client, connections, monkeypatch
):
    def broken(db, user, project):
        db.connection()
        raise RuntimeError("cannot decide")

    monkeypatch.setattr(project_write_gate, "require_writable", broken)
    with pytest.raises(RuntimeError, match="cannot decide"):
        client.patch(f"/api/projects/{world['project']}/settings", json={})
    assert connections.held == 0


def test_the_steps_use_the_session_factory_of_the_moment(client, monkeypatch):
    from db import session as db_session_module

    real, opened = db_session_module.SessionLocal, []

    def factory():
        opened.append(1)
        return real()

    monkeypatch.setattr(db_session_module, "SessionLocal", factory)
    client.get(
        STATUS
    )  # registers the session's network, which asks the database once more
    opened.clear()
    client.get(STATUS)
    assert len(opened) == 4, "two in the middleware, the binding, the write check"


def test_an_access_withdrawn_between_two_requests_is_seen_at_the_next(
    world, as_user, _auth_db
):
    _, session_local = _auth_db
    editor = as_user(world["editor"])
    assert editor.post(f"/api/projects/{world['project']}/activate").status_code == 200
    url = f"/api/projects/{world['project']}/settings"
    assert editor.patch(url, json={}).status_code != 403
    roles._set_role(session_local, world["project"], world["editor"], "viewer")
    assert editor.patch(url, json={}).status_code == 403

    with session_local() as db:
        db.query(roles.ProjectMembership).filter_by(user_id=world["editor"]).delete()
        db.commit()
    assert editor.get(STATUS).status_code == 200
    raw = editor.cookies.get(get_settings().session_cookie_name)
    with session_local() as db:
        assert resolve_session_row(db, raw).active_project_id is None


def test_a_project_loaded_from_disk_during_the_binding(
    world, client, session_ctx, connections
):
    """One connection at a time then too, and no database object stays behind."""
    assert client.post(f"/api/projects/{world['project']}/activate").status_code == 200
    first = session_ctx(client)
    PyPSAService.drop(f"{first.org_id}:{first.project_uuid}")
    connections.most = 0
    assert client.get("/api/network/generators").status_code == 200
    assert (connections.most, connections.held) == (1, 0)
    ctx = session_ctx(client)
    assert ctx is not first, "the binding has to load it again"
    second = client.get("/api/network/generators")
    assert second.status_code == 200 and second.json()
    for name, value in vars(ctx).items():
        assert not hasattr(value, "_sa_instance_state"), name
    for name in ("loaded_project", "org_id", "project_uuid", "storage_dir"):
        assert type(getattr(ctx, name)) is str, name


@pytest.mark.parametrize("signed_in", [False, True])
def test_only_a_signed_in_request_is_refused_when_the_database_is_gone(
    monkeypatch, caplog, signed_in
):
    from db import session as db_session_module

    def gone():
        raise RuntimeError("no database")

    monkeypatch.setattr(db_session_module, "SessionLocal", gone)
    request = SimpleNamespace(
        method="GET",
        url=SimpleNamespace(path=STATUS),
        state=SimpleNamespace(auth_user=object() if signed_in else None),
    )
    refused = pytest.raises(deps.ProjectLookupUnavailable)
    with refused if signed_in else nullcontext():
        asyncio.run(deps.bind_active_project(request))
    assert "could not bind" in caplog.text
