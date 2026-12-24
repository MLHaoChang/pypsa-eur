"""A request whose project cannot be looked up is refused.

Every case drives `main.app`: the middleware, the app-level dependency and the
route together. The lookup is broken with the pool's own timeout.
"""

from __future__ import annotations

import pytest
from sqlalchemy import exc as sa_exc
from starlette.requests import Request

import deps
import main
from db.models import ProjectLock
from db.models import Session as SessionRow
from services import project_registry
from services.project_context import ProjectContext
from services.pypsa_service import PyPSAService
from tests import test_viewer_role_gate as viewer_role
from tests.test_viewer_role_gate import _disk

baseline = viewer_role.baseline
helpers_state = viewer_role.helpers_state
world = viewer_role.world
as_user = viewer_role.as_user

BUSES = "/api/network/buses"
REFUSAL = {
    "code": "project_lookup_unavailable",
    "detail": (
        "Your project could not be looked up just now, so this request was not "
        "carried out. Try again in a moment."
    ),
}


def _timeout(*_a, **_k):
    raise sa_exc.TimeoutError("QueuePool limit of size 5 overflow 10 reached")


def _no_row(*_a, **_k):
    return None


def _break(monkeypatch, where: str, how=_timeout) -> None:
    if where in ("both", "middleware"):
        monkeypatch.setattr(main, "resolve_request_session", how)
    if where in ("both", "dependency"):
        monkeypatch.setattr(deps, "resolve_request_session", how)


def _open(client, api_project, name="alpha") -> None:
    api_project(name)
    _activate(client, name)


def _activate(client, name) -> None:
    assert client.post(f"/api/projects/{name}/activate").status_code == 200


def _read(client):
    return client.get(BUSES)


def _write(client, name="NEW"):
    return client.post(BUSES, json={"name": name, "v_nom": 380.0})


def _names(response) -> set[str]:
    assert response.status_code == 200, response.text
    return {b["name"] for b in response.json()}


def _refused(response) -> None:
    assert response.status_code == 503, response.text
    assert response.json() == REFUSAL
    assert response.headers["Retry-After"] == "5"


def _state(session_local, ctx) -> tuple:
    """What a refused request must leave as it was."""
    with session_local() as db:
        pointers = sorted(
            (str(s.id), str(s.active_project_id)) for s in db.query(SessionRow)
        )
        locks = sorted(
            (str(k.project_id), str(k.holder_user_id), str(k.expires_at))
            for k in db.query(ProjectLock)
        )
    return (
        ctx.network_revision,
        len(ctx.undo.stack),
        sorted(ctx.network.buses.index),
        pointers,
        locks,
    )


@pytest.mark.parametrize("where", ["both", "middleware"])
def test_a_failed_lookup_refuses_and_changes_nothing(
    client, api_project, monkeypatch, where, session_ctx, _auth_db
):
    _open(client, api_project)
    assert _write(client, "KEPT").status_code == 201  # something to undo
    mine = session_ctx(client)
    before = _state(_auth_db[1], mine)
    with monkeypatch.context() as m:
        _break(m, where)
        _refused(_read(client))
        _refused(_write(client))
    assert session_ctx(client) is mine
    assert _state(_auth_db[1], mine) == before
    assert _write(client).status_code == 201  # and the next one goes through


def test_the_refusal_comes_before_the_solver_gate(client, api_project, monkeypatch):
    _open(client, api_project)
    monkeypatch.setattr("routers.simulation._solver_in_flight", lambda *_a, **_k: True)
    assert _write(client).status_code == 409
    _break(monkeypatch, "middleware")
    _refused(_write(client))


@pytest.mark.parametrize("where", ["both", "middleware"])
def test_a_session_that_ended_between_the_lookups_is_401(
    client, api_project, monkeypatch, where
):
    _open(client, api_project)
    _break(monkeypatch, where, _no_row)
    for response in (_read(client), _write(client)):
        assert response.status_code == 401
        assert response.json() == {"detail": "Authentication required"}


@pytest.mark.parametrize("how", [_timeout, _no_row])
def test_the_middlewares_binding_reaches_the_route(
    client, api_project, monkeypatch, session_ctx, how
):
    _open(client, api_project)
    mine = session_ctx(client)
    _break(monkeypatch, "dependency", how)
    assert _names(_read(client)) == set(mine.network.buses.index)
    assert _write(client).status_code == 201
    assert "NEW" in mine.network.buses.index


@pytest.mark.parametrize("how", [_timeout, _no_row])
def test_a_request_that_arrives_without_a_binding_is_refused(
    client, api_project, monkeypatch, session_ctx, how
):
    """The dependency's own refusal is the safety net: it is reached only when
    the middleware's binding is missing, so the test takes that one away."""
    _open(client, api_project)
    mine = session_ctx(client)
    monkeypatch.setattr(PyPSAService, "bind_request_scope", lambda *_a: None)
    _break(monkeypatch, "dependency", how)
    _refused(_read(client))
    _refused(_write(client))
    assert "NEW" not in mine.network.buses.index


@pytest.mark.parametrize(
    "error",
    [
        sa_exc.TimeoutError("pool"),
        sa_exc.OperationalError("select 1", {}, Exception("gone")),
    ],
)
def test_a_database_error_while_the_project_loads_is_refused(
    client, api_project, monkeypatch, error
):
    _open(client, api_project)
    PyPSAService._contexts.clear()
    real = project_registry.bind_context

    def fail(*_a, **_k):
        raise error

    monkeypatch.setattr(project_registry, "bind_context", fail)
    _refused(_read(client))
    assert not PyPSAService._contexts  # nothing half loaded, no draft
    monkeypatch.setattr(project_registry, "bind_context", real)
    assert _names(_read(client)) == {"B1"}


@pytest.mark.parametrize(
    "target",
    [
        "routers.projects._hydrate_context_from_disk",  # an unreadable file
        "services.project_registry.project_dir",  # an unreadable directory
    ],
)
def test_a_project_that_cannot_be_opened_does_not_lock_its_user_out(
    client, api_project, monkeypatch, target
):
    _open(client, api_project, "beta")
    _open(client, api_project, "alpha")
    PyPSAService._contexts.clear()

    def fail(*_a, **_k):
        raise PermissionError("denied")

    with monkeypatch.context() as m:
        m.setattr(target, fail)
        assert "B1" not in _names(_read(client))  # the draft
    PyPSAService._contexts.clear()
    real = main.active_project._project_context

    def only_alpha_fails(db, session, project):
        if project.name == "alpha":
            fail()
        return real(db, session, project)

    monkeypatch.setattr(main.active_project, "_project_context", only_alpha_fails)
    _activate(client, "beta")
    assert _names(_read(client)) == {"B1"}


def test_no_draft_either_is_refused(client, monkeypatch):
    PyPSAService._contexts.clear()
    monkeypatch.setattr(PyPSAService, "_active", None)

    def fail(*_a, **_k):
        raise RuntimeError("no memory")

    monkeypatch.setattr(PyPSAService, "build_context", fail)
    _refused(_read(client))


# ── Signing out ──────────────────────────────────────────────────────────────


def test_signing_out_works_and_touches_no_network(client, api_project, monkeypatch):
    _open(client, api_project)
    _break(monkeypatch, "both")
    monkeypatch.setattr(PyPSAService, "bind_request_scope", _timeout)
    monkeypatch.setattr(PyPSAService, "_ensure_active", _timeout)
    response = client.post("/api/auth/logout")
    assert response.status_code == 200
    assert "Max-Age=0" in response.headers["set-cookie"]
    monkeypatch.undo()
    assert client.get("/api/auth/me").status_code == 401


def test_signing_out_clears_the_cookie_of_a_session_that_just_ended(
    client, monkeypatch
):
    _break(monkeypatch, "both", _no_row)
    response = client.post("/api/auth/logout")
    assert response.status_code == 200
    assert "Max-Age=0" in response.headers["set-cookie"]


def test_signing_out_is_the_only_exemption():
    exempt = []
    for path, methods in main.app.openapi()["paths"].items():
        for method in methods:
            scope = {
                "type": "http",
                "method": method.upper(),
                "path": path,
                "headers": [],
                "query_string": b"",
                "server": ("testserver", 80),
                "scheme": "http",
            }
            if deps.is_logout(Request(scope)):
                exempt.append((method.upper(), path))
    assert exempt == [("POST", "/api/auth/logout")]


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/api/auth/me"),
        ("GET", "/api/auth/account"),
        ("POST", "/api/auth/change-password"),
        ("GET", "/api/projects/"),
        ("GET", "/api/simulation/status"),
    ],
)
def test_everything_else_is_refused(client, monkeypatch, method, path):
    _break(monkeypatch, "both")
    _refused(client.request(method, path, json={} if method == "POST" else None))


# ── The desktop app ──────────────────────────────────────────────────────────


def test_the_desktop_app_works_without_a_session(anon_client, _auth_db, monkeypatch):
    import local_mode

    monkeypatch.setenv("PYPSAGUI_LOCAL_MODE", "1")
    with _auth_db[1]() as db:
        local_mode.ensure_local_identity(db)
    try:
        assert _write(anon_client).status_code == 201
        assert "NEW" in _names(_read(anon_client))
    finally:
        with _auth_db[1]() as db:
            local_mode.remove_local_identity(db)


# ── Two users ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("first", ["one", "other"])
def test_two_users_at_once(client, other_org_client, monkeypatch, session_ctx, first):
    pair = [client, other_org_client] if first == "one" else [other_org_client, client]
    for user, bus in zip(pair, ("A", "B")):
        assert _write(user, bus).status_code == 201
    contexts = [session_ctx(user) for user in pair]
    with monkeypatch.context() as m:
        _break(m, "both")
        for user in pair:
            _refused(_write(user, "NEW"))
            _refused(_read(user))
    for user, ctx, bus in zip(pair, contexts, ("A", "B")):
        assert "NEW" not in ctx.network.buses.index
        assert bus in _names(_read(user))
    assert "B" not in _names(_read(pair[0]))
    assert "A" not in _names(_read(pair[1]))


# ── A new session's draft ────────────────────────────────────────────────────


@pytest.fixture
def held(monkeypatch):
    """A network left in the process foreground, not installed for a session."""
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "HELD")
    ctx = ProjectContext(network=n)
    monkeypatch.setattr(PyPSAService, "_active", ctx)
    return ctx


@pytest.mark.parametrize("write_first", [False, True])
def test_a_new_session_starts_with_an_empty_draft(
    client, other_org_client, held, write_first, caplog
):
    for user in (client, other_org_client):  # one after the other
        if write_first:
            assert _write(user).status_code == 201
        assert _names(_read(user)) == ({"NEW"} if write_first else set())
    assert PyPSAService._active is held
    assert list(held.network.buses.index) == ["HELD"]
    lines = [
        r.getMessage() for r in caplog.records if "process foreground" in r.getMessage()
    ]
    assert lines and not any("HELD" in line for line in lines)


def test_the_desktop_app_still_takes_the_foreground_over(monkeypatch, held):
    monkeypatch.setenv("PYPSAGUI_LOCAL_MODE", "1")
    assert PyPSAService.adopt_process_foreground() is held
    assert PyPSAService.adopt_process_foreground() is None


def test_no_context_carries_the_mark_on(install_network):
    import pypsa

    install_network(pypsa.Network())
    assert PyPSAService._active.adoptable
    PyPSAService.set_network(pypsa.Network())
    assert not PyPSAService._active.adoptable
    for carry in ("fresh", "copy", "same"):
        PyPSAService._active.adoptable = True
        PyPSAService.reset_network(carry=carry)
        assert not PyPSAService._active.adoptable
    assert not PyPSAService.build_context().adoptable
    PyPSAService._active.adoptable = True
    assert not PyPSAService.adopt_process_foreground().adoptable


@pytest.mark.parametrize("nth", [1, 2])
def test_the_mark_ends_with_its_test(nth):
    # Whichever of the two runs second follows a test that left its mark set.
    assert not PyPSAService.get_active_context().adoptable
    PyPSAService.get_active_context().adoptable = True


def test_the_reset_between_tests_takes_the_mark_off():
    from tests.conftest import _reset_backend_state

    marked = PyPSAService.get_active_context()
    marked.adoptable = True
    _reset_backend_state()
    assert not marked.adoptable
    assert not PyPSAService.get_active_context().adoptable


def test_the_app_never_sets_the_mark():
    """Every line that names the mark outside the tests, in any form."""
    import pathlib

    backend = pathlib.Path(main.__file__).parent
    repo = backend.parents[1]
    assert (repo / "gridspine").is_dir()
    found = sorted(
        (path.name, line.strip())
        for root in (backend, repo / "gridspine")
        for path in root.rglob("*.py")
        if not {"tests", ".venv", "node_modules"} & set(path.relative_to(root).parts)
        for line in path.read_text(encoding="utf-8").splitlines()
        if "adoptable" in line
    )
    assert found == [
        ("project_context.py", "adoptable: bool = False"),
        ("pypsa_service.py", "ctx.adoptable = False"),
        ("pypsa_service.py", "if ctx.adoptable or local_mode.is_local_mode():"),
        (
            "pypsa_service.py",
            "session. The exception is a context marked `adoptable`, which only the",
        ),
    ]


# ── A viewer ─────────────────────────────────────────────────────────────────


def _pool_empty(monkeypatch) -> None:
    """From the dependency's lookup on, no database read is answered."""
    from sqlalchemy.orm import Session as OrmSession

    def lookup(*_a, **_k):
        monkeypatch.setattr(OrmSession, "get", _timeout)
        monkeypatch.setattr(OrmSession, "execute", _timeout)
        monkeypatch.setattr(OrmSession, "query", _timeout)
        _timeout()

    monkeypatch.setattr(deps, "resolve_request_session", lookup)


@pytest.mark.parametrize("target", ["active", "named"])
@pytest.mark.parametrize("fails", ["one lookup", "every read after it"])
def test_a_viewers_write_stays_refused_when_a_lookup_fails(
    world, as_user, monkeypatch, session_ctx, target, fails
):
    viewer = as_user(world["viewer"])
    _activate(viewer, world["project"])
    mine, disk = session_ctx(viewer), _disk(world["path"])
    before = _state(world["session_local"], mine)

    def write():
        if target == "active":
            return _write(viewer)
        return viewer.post(f"/api/projects/{world['project']}", params={"force": True})

    assert write().status_code == 403
    with monkeypatch.context() as m:
        if fails == "one lookup":
            _break(m, "dependency")
        else:
            _pool_empty(m)
        if fails == "one lookup":
            assert write().status_code == 403
        else:
            _refused(write())
    assert _state(world["session_local"], mine) == before
    assert _disk(world["path"]) == disk
    assert write().status_code == 403
