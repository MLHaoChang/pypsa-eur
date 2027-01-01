"""Cascade deletion compares descendants with the IDs the user reviewed."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest


from db.models import Project
from routers import projects
from services import project_registry
from tests import test_viewer_role_gate as gate

as_user = gate.as_user


def _save_root(client, session_ctx, name):
    session_ctx(client).network.add("Bus", name)
    response = client.post(f"/api/projects/{name}")
    assert response.status_code == 200, response.text
    return response


def _branch(client, base, name):
    response = client.post(f"/api/projects/{base}/scenarios", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _project(session_local, name):
    with session_local() as db:
        return db.query(Project).filter_by(name=name).one()


def test_new_descendant_after_review_refuses_without_deleting_anything(
    client, session_ctx, _auth_db
):
    _, session_local = _auth_db
    _save_root(client, session_ctx, "Reviewed Root")
    first = _branch(client, "Reviewed Root", "Reviewed Child")
    _branch(client, "Reviewed Child", "Reviewed Grandchild")

    response = client.delete(
        "/api/projects/Reviewed Root",
        params={"cascade": "true", "shown": first["id"]},
    )
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error_kind"] == "scenarios_changed"
    assert detail["descendants"] == ["Reviewed Grandchild"]
    with session_local() as db:
        assert db.query(Project).count() == 3
    for name in ("Reviewed Root", "Reviewed Child", "Reviewed Grandchild"):
        assert project_registry.project_dir(_project(session_local, name)).exists()


def test_shown_ids_allow_cascade_and_shown_without_cascade_is_invalid(
    client, session_ctx, _auth_db
):
    _, session_local = _auth_db
    _save_root(client, session_ctx, "Complete Root")
    child = _branch(client, "Complete Root", "Complete Child")
    grandchild = _branch(client, "Complete Child", "Complete Grandchild")
    invalid = client.delete(
        "/api/projects/Complete Root", params={"shown": child["id"]}
    )
    assert invalid.status_code == 422, invalid.text
    removed = client.delete(
        "/api/projects/Complete Root",
        params={"cascade": "true", "shown": f"{child['id']},{grandchild['id']}"},
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["deleted"] == [
        "Complete Grandchild",
        "Complete Child",
        "Complete Root",
    ]
    with session_local() as db:
        assert db.query(Project).count() == 0


def test_descendant_added_between_the_two_graph_reads_is_refused(
    client, session_ctx, _auth_db, monkeypatch
):
    _, session_local = _auth_db
    _save_root(client, session_ctx, "Two Reads Root")
    shown = _branch(client, "Two Reads Root", "Two Reads Child")
    original_descendants = project_registry.descendants
    reads = []

    def add_before_second_confirmation_read(db, project):
        reads.append(project.id)
        # _delete_project_db performs its initial cascade listing, then the
        # first shown comparison. Add the concurrent child before its final
        # comparison under the deletion lock.
        if len(reads) == 3:
            created = _branch(client, "Two Reads Root", "Late Scenario")
            assert created["name"] == "Late Scenario"
        return original_descendants(db, project)

    monkeypatch.setattr(
        project_registry, "descendants", add_before_second_confirmation_read
    )
    response = client.delete(
        "/api/projects/Two Reads Root",
        params={"cascade": "true", "shown": shown["id"]},
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["descendants"] == ["Late Scenario"]
    with session_local() as db:
        assert db.query(Project).count() == 3


def test_descendant_created_after_second_read_is_detached_and_preserved(
    client, session_ctx, _auth_db, monkeypatch
):
    _, session_local = _auth_db
    _save_root(client, session_ctx, "Late Root")
    shown = _branch(client, "Late Root", "Late Child")
    original_descendants = project_registry.descendants
    reads = []

    def add_after_second_confirmation_read(db, project):
        reads.append(project.id)
        result = original_descendants(db, project)
        if len(reads) == 3:
            # The graph result has been captured; this row lands after the
            # final check, so FK SET NULL must leave its project intact.
            created = _branch(client, "Late Root", "After Check")
            assert created["name"] == "After Check"
        return result

    monkeypatch.setattr(
        project_registry, "descendants", add_after_second_confirmation_read
    )
    response = client.delete(
        "/api/projects/Late Root",
        params={"cascade": "true", "shown": shown["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["deleted"] == ["Late Child", "Late Root"]
    preserved = _project(session_local, "After Check")
    assert preserved.parent_project_id is None
    assert project_registry.project_dir(preserved).exists()


def test_scenario_copy_refuses_a_removed_base_and_cleans_up(
    client, session_ctx, _auth_db, as_user, seeded_identity, monkeypatch
):
    _, session_local = _auth_db
    _save_root(client, session_ctx, "Copy Base")
    copier = as_user(seeded_identity["user_id"])
    copy_started, resume_copy = Event(), Event()
    original_copy = projects._copy_bundle_dirs
    original_descendants = project_registry.descendants
    child_dirs = []
    reads = 0
    pending = None

    def wait_after_copy_started(source, target, **kwargs):
        child_dirs.append(target)
        copy_started.set()
        assert resume_copy.wait(15), "Timed out waiting for the base deletion"
        return original_copy(source, target, **kwargs)

    with ThreadPoolExecutor(max_workers=1) as worker:

        def start_copy_after_confirmation(db, project):
            nonlocal reads, pending
            reads += 1
            children = original_descendants(db, project)
            if reads == 3:
                pending = worker.submit(
                    copier.post,
                    "/api/projects/Copy Base/scenarios",
                    json={"name": "Interrupted Scenario"},
                )
                assert copy_started.wait(15), "Timed out waiting for the scenario copy"
            return children

        monkeypatch.setattr(projects, "_copy_bundle_dirs", wait_after_copy_started)
        monkeypatch.setattr(
            project_registry, "descendants", start_copy_after_confirmation
        )
        try:
            removed = client.delete(
                "/api/projects/Copy Base",
                params={"cascade": "true", "shown": ""},
            )
        finally:
            resume_copy.set()
        assert pending is not None
        response = pending.result(timeout=15)

    assert removed.status_code == 200, removed.text
    assert removed.json()["deleted"] == ["Copy Base"]
    assert response.status_code == 409, response.text
    assert "No scenario was created" in response.json()["detail"]
    with session_local() as db:
        assert db.query(Project).filter_by(name="Interrupted Scenario").count() == 0
    assert len(child_dirs) == 1
    assert not child_dirs[0].exists()


@pytest.mark.parametrize("shown", [",", "550e8400-e29b-41d4-a716-446655440000,"])
def test_shown_rejects_empty_fields(shown, client):
    response = client.delete(
        "/api/projects/Does Not Matter",
        params={"cascade": "true", "shown": shown},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["error_kind"] == "shown_scenarios_invalid"
