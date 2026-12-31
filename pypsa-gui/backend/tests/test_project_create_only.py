"""Blank project creation reserves its own name and leaves the open project alone."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pypsa
import pytest

from db.models import Project
from routers import projects
from services import project_registry, undo_service
from services.auth_service import resolve_session_row
from settings import get_settings
from tests import test_viewer_role_gate as gate

as_user = gate.as_user
URL = "/api/projects/from_template/blank"
REFUSAL = {
    "error_kind": "project_exists",
    "message": "A project with this name already exists.",
}


def _blank(client, name, **kwargs):
    return client.post(URL, params={"name": name}, **kwargs)


def _project(session_local, name):
    with session_local() as db:
        return db.query(Project).filter_by(name=name).one()


def _binding(session_local, client):
    cookie = client.cookies.get(get_settings().session_cookie_name)
    with session_local() as db:
        return resolve_session_row(db, cookie).active_project_id


def _files(folder):
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def _open_project(client, session_ctx, bound_ctx, session_local):
    session_ctx(client).network.add("Bus", "Saved bus")
    response = client.post("/api/projects/Original")
    assert response.status_code == 200, response.text
    with bound_ctx(client) as ctx:
        ctx.network.add("Bus", "Unsaved bus")
        undo_service.push(b"", {})
    return _project(session_local, "Original"), ctx


def test_blank_create_persists_an_empty_network_then_switches_session(
    client, session_ctx, bound_ctx, _auth_db
):
    _, session_local = _auth_db
    original, ctx = _open_project(client, session_ctx, bound_ctx, session_local)
    before = _files(project_registry.project_dir(original))
    undo = tuple(ctx.undo.stack)

    response = _blank(client, "Blank Example")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["imported"] == "Blank Example"
    assert data["summary"]["buses"] == data["summary"]["loads"] == 0
    assert data["solver_config_issues"] == []

    blank = _project(session_local, "Blank Example")
    path = project_registry.project_dir(blank)
    network = pypsa.Network(path / "network.nc")
    assert network.buses.empty and network.loads.empty
    assert "template_id" not in projects._read_meta(path)
    assert "blank" not in projects._TEMPLATE_DEFAULT_NAMES
    assert _binding(session_local, client) == blank.id
    blank_ctx = session_ctx(client)
    assert blank_ctx is not ctx and blank_ctx.network.buses.empty
    assert _files(project_registry.project_dir(original)) == before
    assert list(ctx.network.buses.index) == ["Saved bus", "Unsaved bus"]
    assert tuple(ctx.undo.stack) == undo


def test_blank_refuses_params_and_an_empty_name_before_reserving(
    client, session_ctx, bound_ctx, _auth_db
):
    _, session_local = _auth_db
    original, ctx = _open_project(client, session_ctx, bound_ctx, session_local)
    before = _files(project_registry.project_dir(original))
    assert _blank(client, "Unused", json={}).status_code == 422
    assert _blank(client, "   ").status_code == 422
    with session_local() as db:
        assert db.query(Project).count() == 1
    assert _binding(session_local, client) == original.id
    assert session_ctx(client) is ctx
    assert _files(project_registry.project_dir(original)) == before


def test_taken_name_and_id_alias_preserve_files_and_session(
    client, session_ctx, bound_ctx, as_user, _auth_db, seeded_identity
):
    _, session_local = _auth_db
    original, ctx = _open_project(client, session_ctx, bound_ctx, session_local)
    before = _files(project_registry.project_dir(original))
    undo = tuple(ctx.undo.stack)
    hidden = as_user(gate._member(session_local, seeded_identity["org_id"]))
    for requester, name in (
        (client, original.name),
        (client, str(original.id)),
        (hidden, original.name),
    ):
        response = _blank(requester, name)
        assert response.status_code == 409, response.text
        assert response.json()["detail"] == REFUSAL
    with session_local() as db:
        assert db.query(Project).count() == 1
    assert _files(project_registry.project_dir(original)) == before
    assert _binding(session_local, client) == original.id
    assert _binding(session_local, hidden) is None
    assert session_ctx(client) is ctx
    assert tuple(ctx.undo.stack) == undo


def test_two_blank_creates_share_the_database_name_rule(
    client, as_user, _auth_db, seeded_identity, monkeypatch
):
    _, session_local = _auth_db
    other = as_user(seeded_identity["user_id"])
    clients = (client, other)
    barrier = Barrier(2, timeout=10)
    create_root = project_registry.create_root

    def synchronized_create(*args, **kwargs):
        barrier.wait()
        return create_root(*args, **kwargs)

    monkeypatch.setattr(project_registry, "create_root", synchronized_create)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda tab: _blank(tab, "Shared Blank"), clients))
    assert sorted(response.status_code for response in responses) == [200, 409]
    project = _project(session_local, "Shared Blank")
    assert _files(project_registry.project_dir(project))
    for tab, response in zip(clients, responses, strict=True):
        if response.status_code == 200:
            assert _binding(session_local, tab) == project.id
        else:
            assert _binding(session_local, tab) is None
            assert response.json()["detail"] == REFUSAL


def test_blank_write_failure_releases_only_its_files_and_keeps_open_project(
    client, session_ctx, bound_ctx, _auth_db, seeded_identity, monkeypatch
):
    _, session_local = _auth_db
    original, ctx = _open_project(client, session_ctx, bound_ctx, session_local)
    before = _files(project_registry.project_dir(original))
    undo = tuple(ctx.undo.stack)

    root = get_settings().projects_root
    if project_registry.use_org_segment():
        root = root / str(seeded_identity["org_id"])
    name = "Failed Blank"
    existing = root / name
    existing.mkdir(parents=True)
    existing.joinpath("note.txt").write_text("Existing files")
    attempted = []

    def fail_metadata(folder, *_args, **_kwargs):
        assert folder.joinpath("network.nc").is_file()
        attempted.append(folder)
        raise OSError("Simulated blank metadata write failure")

    with monkeypatch.context() as simulated:
        simulated.setattr(projects, "_write_meta", fail_metadata)
        with pytest.raises(OSError, match="Simulated blank metadata write failure"):
            _blank(client, name)
    assert attempted and not attempted[0].exists()
    assert _files(existing) == {"note.txt": b"Existing files"}
    with session_local() as db:
        assert db.query(Project).count() == 1
    assert _files(project_registry.project_dir(original)) == before
    assert _binding(session_local, client) == original.id
    assert session_ctx(client) is ctx
    assert tuple(ctx.undo.stack) == undo

    retry = _blank(client, name)
    assert retry.status_code == 200, retry.text
    assert _files(existing) == {"note.txt": b"Existing files"}
