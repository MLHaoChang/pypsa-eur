"""Create-only project saves use the same refusal before and during a race."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from db.models import Project
from services import project_registry, undo_service
from services.auth_service import resolve_session_row
from settings import get_settings
from tests import test_viewer_role_gate as gate

as_user = gate.as_user

URL = "/api/projects/Example"
REFUSAL = {
    "error_kind": "project_exists",
    "message": "A project with this name already exists.",
}


def _save(client, **params):
    return client.post(URL, params=params)


def _project(session_local):
    with session_local() as db:
        return db.query(Project).filter_by(name="Example").one()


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


def test_free_name_and_unchanged_default_save(client, session_ctx, _auth_db):
    _, session_local = _auth_db
    ctx = session_ctx(client)
    ctx.network.add("Bus", "Original")
    response = _save(client, create_only=True)
    assert response.status_code == 200, response.text
    project = _project(session_local)
    assert _binding(session_local, client) == project.id
    folder = project_registry.project_dir(project)
    before = _files(folder)
    assert before

    ctx.network.add("Bus", "Added by default save")
    response = _save(client)
    assert response.status_code == 200, response.text
    assert _project(session_local).id == project.id
    assert _binding(session_local, client) == project.id
    assert _files(folder) != before


@pytest.mark.parametrize("access", ["owner", "hidden", "viewer"])
def test_taken_name_keeps_folder_binding_and_undo(
    client, as_user, session_ctx, bound_ctx, _auth_db, seeded_identity, access
):
    _, session_local = _auth_db
    session_ctx(client).network.add("Bus", "Saved")
    saved = _save(client)
    assert saved.status_code == 200, saved.text
    project = _project(session_local)
    folder = project_registry.project_dir(project)
    before = _files(folder)
    assert before

    owner = seeded_identity["user_id"]
    requester = (
        owner
        if access == "owner"
        else gate._member(session_local, seeded_identity["org_id"])
    )
    if access == "viewer":
        gate._grant(session_local, project.id, requester, "viewer", by=owner)
    draft = as_user(requester)
    with bound_ctx(draft) as ctx:
        ctx.network.add("Bus", "Draft")
        undo_service.push(b"", {})
    stack = tuple(ctx.undo.stack)
    assert stack
    assert _binding(session_local, draft) is None

    response = _save(draft, create_only=True, rebind=True)
    assert _files(folder) == before
    assert _project(session_local).id == project.id
    assert _binding(session_local, draft) is None
    assert session_ctx(draft) is ctx
    assert tuple(ctx.undo.stack) == stack
    if access == "viewer":
        assert response.status_code == 403, response.text
        return
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == REFUSAL


def test_concurrent_creates_commit_one_project(
    client, as_user, session_ctx, _auth_db, seeded_identity, monkeypatch
):
    _, session_local = _auth_db
    other = as_user(seeded_identity["user_id"])
    clients = (client, other)
    for index, tab in enumerate(clients):
        session_ctx(tab).network.add("Bus", f"Draft {index}")

    # Both requests reach the actual insert before either may create the row.
    barrier = Barrier(2, timeout=10)
    create_root = project_registry.create_root

    def synchronized_create(*args, **kwargs):
        barrier.wait()
        return create_root(*args, **kwargs)

    monkeypatch.setattr(project_registry, "create_root", synchronized_create)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda tab: _save(tab, create_only=True), clients))

    assert sorted(response.status_code for response in responses) == [200, 409]
    project = _project(session_local)
    assert _files(project_registry.project_dir(project))
    for tab, response in zip(clients, responses, strict=True):
        if response.status_code == 200:
            assert _binding(session_local, tab) == project.id
        else:
            assert _binding(session_local, tab) is None
            assert response.json()["detail"] == REFUSAL
