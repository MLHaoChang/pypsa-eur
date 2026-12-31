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


def test_create_only_solver_refusal_leaves_name_ready_for_retry(
    client, session_ctx, _auth_db, monkeypatch
):
    from routers import simulation

    _, session_local = _auth_db
    ctx = session_ctx(client)
    ctx.network.add("Bus", "Draft")
    with monkeypatch.context() as simulated:
        simulated.setattr(simulation, "_solver_in_flight_ctx", lambda ctx: True)
        response = _save(client, create_only=True)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == "solver_in_flight"
    with session_local() as db:
        assert db.query(Project).filter_by(name="Example").first() is None
    assert _binding(session_local, client) is None
    assert session_ctx(client) is ctx

    retry = _save(client, create_only=True)
    assert retry.status_code == 200, retry.text


def test_create_only_late_write_failure_restores_draft_and_preserves_other_files(
    client, session_ctx, _auth_db, seeded_identity, monkeypatch
):
    from routers import projects

    _, session_local = _auth_db
    ctx = session_ctx(client)
    ctx.network.add("Bus", "Draft")
    root = get_settings().projects_root
    if project_registry.use_org_segment():
        root = root / str(seeded_identity["org_id"])
    existing = root / "Example"
    existing.mkdir(parents=True)
    existing.joinpath("note.txt").write_text("Existing files")

    attempted = []

    def fail_metadata(folder, *_args, **_kwargs):
        assert folder.joinpath("network.nc").is_file()
        attempted.append(folder)
        raise OSError("Simulated metadata write failure")

    with monkeypatch.context() as simulated:
        simulated.setattr(projects, "_write_meta", fail_metadata)
        with pytest.raises(OSError, match="Simulated metadata write failure"):
            _save(client, create_only=True)
    assert attempted and not attempted[0].exists()
    assert _files(existing) == {"note.txt": b"Existing files"}
    with session_local() as db:
        assert db.query(Project).filter_by(name="Example").first() is None
    assert _binding(session_local, client) is None
    assert session_ctx(client) is ctx
    assert list(ctx.network.buses.index) == ["Draft"]

    retry = _save(client, create_only=True)
    assert retry.status_code == 200, retry.text
    assert _files(existing) == {"note.txt": b"Existing files"}


def test_project_id_cannot_be_used_as_a_new_project_name(
    client, session_ctx, _auth_db
):
    _, session_local = _auth_db
    session_ctx(client).network.add("Bus", "Draft")
    assert _save(client, create_only=True).status_code == 200
    project = _project(session_local)
    folder = project_registry.project_dir(project)
    before = _files(folder)

    response = client.post(f"/api/projects/{project.id}", params={"create_only": True})
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == REFUSAL
    assert _files(folder) == before
    assert _binding(session_local, client) == project.id
