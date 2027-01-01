# SPDX-License-Identifier: MIT
"""Exercise the new routes with the real access and write gates, without mounting them in production."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select

import main
from db.models import OrgMembership, Project, ProjectMembership, User
from services import project_registry, project_write_gate as write
from tests import test_viewer_role_gate as gate
from tests.test_viewer_role_gate import _grant, _kind, _member, _org_of, _role

as_user = gate.as_user
baseline = gate.baseline
helpers_state = gate.helpers_state
world = gate.world


@pytest.fixture
def mount(monkeypatch, world):
    from routers import project_edit_requests

    originals = main.app.routes.copy()
    # Precede the SPA catch-all so GETs reach the test-only API registration.
    monkeypatch.setattr(main.app.router, "routes", [])
    main.app.include_router(project_edit_requests.router, prefix="/api/projects")
    main.app.routes.extend(originals)
    root = "/api/projects/{name}/edit-request"
    monkeypatch.setitem(write.RULES, ("POST", root), write.Rule("allow", "Viewer asks"))
    monkeypatch.setitem(
        write.RULES, ("POST", root + "s/{request_id}"), write.Rule("write", "path:name")
    )
    write._full_paths.cache_clear()
    yield f"/api/projects/{world['project']}/edit-request"
    write._full_paths.cache_clear()


def _request_id(client, path):
    result = client.get(path + "s")
    assert result.status_code == 200, result.text
    return result.json()["requests"][0]["id"]


def _answer(client, path, request_id, answer="accept"):
    return client.post(f"{path}s/{request_id}", json={"answer": answer})


def _stored(world):
    from db.models import ProjectEditRequest

    with world["session_local"]() as db:
        return db.scalars(
            select(ProjectEditRequest).where(
                ProjectEditRequest.project_id == UUID(world["project"])
            )
        ).all()


def _make_project(world, name, *, child=False):
    with world["session_local"]() as db:
        origin = db.get(Project, UUID(world["project"]))
        other = Project(
            org_id=origin.org_id,
            name=name,
            storage_path=name,
            created_by=origin.created_by,
            parent_project_id=origin.id if child else None,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        db.add(other)
        db.commit()
        return other.id


def test_viewer_asks_manager_accepts_and_next_write_uses_root_role(
    world, mount, client, as_user
):
    child = _make_project(world, "Example scenario", child=True)
    requester = as_user(world["viewer"])
    scenario = "/api/projects/Example scenario/edit-request"
    assert requester.get(scenario).json()["state"] is None
    assert requester.post(scenario).status_code == 200
    own = requester.get(mount).json()
    assert own.keys() == {
        "project_id",
        "state",
        "asked_at",
        "decided_at",
        "owner_email",
    }
    assert own["project_id"] == world["project"] and own["state"] == "open"
    assert own["owner_email"] and own["asked_at"] and own["decided_at"] is None
    assert _kind(requester.post(mount)) == "already_open"
    listing = client.get(scenario + "s").json()
    assert listing["total"] == 1 and listing["project_id"] == world["project"]
    row = listing["requests"][0]
    assert row.keys() == {"id", "email", "asked_at"} and row["email"].endswith(
        "@example.com"
    )
    assert _answer(client, scenario, row["id"]).status_code == 200
    assert requester.get(mount).json()["state"] == "accepted"
    assert _role(world["session_local"], child, world["viewer"]) == "edit"
    assert _role(world["session_local"], world["project"], world["editor"]) == "edit"
    assert _kind(requester.post(mount)) == "already_editor"
    assert client.delete(f"/api/projects/{child}/lock").status_code in (200, 204)
    assert (
        requester.post(f"/api/projects/{world['project']}/activate").status_code == 200
    )
    changed = requester.patch(
        f"/api/projects/{world['project']}/settings",
        json={"derive_lengths_from_geometry": True},
    )
    assert changed.status_code == 200, changed.text


def test_private_states_and_invalid_ids(
    world, mount, client, as_user, other_org_client, anon_client
):
    viewer = as_user(world["viewer"])
    editor = as_user(world["editor"])
    stranger = as_user(_member(world["session_local"], _org_of(world)))
    assert viewer.post(mount).status_code == 200
    rid = _request_id(client, mount)
    assert editor.get(mount).json()["state"] is None
    for peer in (viewer, editor):
        response = peer.get(mount + "s")
        assert response.status_code == 403 and response.json().keys() == {"detail"}
        invalid = _answer(peer, mount, "invalid")
        valid = _answer(peer, mount, rid)
        assert invalid.status_code == valid.status_code == 403
        assert invalid.json() == valid.json()
    for unable in (stranger, other_org_client, anon_client):
        responses = [
            unable.get(mount),
            unable.post(mount),
            unable.get(mount + "s"),
            _answer(unable, mount, rid),
        ]
        assert all(
            r.status_code == (401 if unable is anon_client else 404) for r in responses
        )
    other = _make_project(world, "Unrelated project")
    for address, bad_id in (
        (mount, "bad"),
        (mount, uuid4()),
        (f"/api/projects/{other}/edit-request", rid),
    ):
        assert _answer(client, address, bad_id).status_code == 404
    extra = client.post(f"{mount}s/{rid}", json={"answer": "accept", "comment": "no"})
    assert extra.status_code == 422
    assert _stored(world)[0].state == "open"


def test_root_creator_can_answer_without_org_admin_role(world, mount, as_user):
    creator = _member(world["session_local"], _org_of(world))
    with world["session_local"]() as db:
        root = db.get(Project, UUID(world["project"]))
        root.created_by = creator
        db.commit()
    assert as_user(world["viewer"]).post(mount).status_code == 200
    manager = as_user(creator)
    assert (
        _answer(manager, mount, _request_id(manager, mount), "refuse").status_code
        == 200
    )


def test_refusal_cooldown_reads_naive_sqlite_time_in_a_new_session(
    world, mount, client, as_user, monkeypatch
):
    from services import project_edit_requests as service

    clock = datetime(2026, 5, 3, 12, tzinfo=UTC)
    monkeypatch.setattr(service, "_now", lambda: clock)
    viewer = as_user(world["viewer"])
    assert viewer.post(mount).status_code == 200
    rid = _request_id(client, mount)
    assert _answer(client, mount, rid, "refuse").status_code == 200
    assert _kind(_answer(client, mount, rid)) == "already_answered"
    assert viewer.get(mount).json()["state"] == "refused"
    clock += timedelta(hours=24, seconds=-1)
    assert _kind(viewer.post(mount)) == "asked_recently"
    clock += timedelta(seconds=1)
    assert viewer.post(mount).status_code == 200
    assert _request_id(client, mount) == rid and len(_stored(world)) == 1


def test_only_viewers_are_listed_in_order_with_total_and_cap(
    world, mount, client, as_user, monkeypatch
):
    from services import project_edit_requests as service

    stamp = datetime(2026, 5, 3, 12, tzinfo=UTC)
    monkeypatch.setattr(service, "_now", lambda: stamp)
    oldest = as_user(world["viewer"])
    assert oldest.post(mount).status_code == 200
    first = _request_id(client, mount)
    for _ in range(2):
        identity = _member(world["session_local"], _org_of(world))
        _grant(
            world["session_local"],
            world["project"],
            identity,
            "viewer",
            by=_creator(world),
        )
        stamp += timedelta(seconds=1)
        assert as_user(identity).post(mount).status_code == 200
    monkeypatch.setattr(service, "LIST_LIMIT", 2)
    response = client.get(mount + "s").json()
    assert (
        response["total"] == 3
        and len(response["requests"]) == 2
        and response["requests"][0]["id"] == first
    )
    with world["session_local"]() as db:
        db.execute(
            delete(OrgMembership).where(OrgMembership.user_id == world["viewer"])
        )
        db.commit()
    response = client.get(mount + "s").json()
    assert response["total"] == 2 and all(
        row["id"] != first for row in response["requests"]
    )


@pytest.mark.parametrize(
    ("qualification", "still_listed"),
    [("creator", False), ("admin", False), ("editor", False), ("empty role", True)],
)
def test_listing_rechecks_whether_each_requester_can_edit(
    world, mount, client, as_user, qualification, still_listed
):
    sessions = world["session_local"]
    org_id = _org_of(world)
    project_id = UUID(world["project"])
    candidate = _member(sessions, org_id)
    _grant(sessions, project_id, candidate, "viewer", by=_creator(world))
    for person in (world["viewer"], candidate):
        assert as_user(person).post(mount).status_code == 200
    requests = {row.user_id: str(row.id) for row in _stored(world)}
    initial = client.get(mount + "s")
    assert initial.status_code == 200, initial.text
    assert {row["id"] for row in initial.json()["requests"]} == set(requests.values())

    # Isolate the listing check from the Members save that purges stale requests.
    with sessions() as db:
        if qualification == "creator":
            db.get(Project, project_id).created_by = candidate
        elif qualification == "admin":
            db.scalar(
                select(OrgMembership).filter_by(user_id=candidate, org_id=org_id)
            ).role = "admin"
        else:
            db.scalar(
                select(ProjectMembership).filter_by(
                    user_id=candidate, project_id=project_id
                )
            ).role = "editor" if qualification == "editor" else None
        db.commit()
    assert all(row.state == "open" for row in _stored(world))

    response = client.get(mount + "s")
    assert response.status_code == 200, response.text
    listing = response.json()
    expected = {requests[world["viewer"]]}
    if still_listed:
        expected.add(requests[candidate])
    assert listing["total"] == len(expected)
    assert {row["id"] for row in listing["requests"]} == expected


def _creator(world):
    with world["session_local"]() as db:
        return db.get(Project, UUID(world["project"])).created_by


@pytest.mark.parametrize("missing", ["organization", "assignment", "during_answer"])
def test_accepting_never_restores_a_removed_member(
    world, mount, client, as_user, monkeypatch, missing
):
    assert as_user(world["viewer"]).post(mount).status_code == 200
    rid = _request_id(client, mount)
    assignment = delete(ProjectMembership).where(
        ProjectMembership.user_id == world["viewer"]
    )
    if missing == "during_answer":
        previous = project_registry.make_editor

        def during_answer(db, root, user_id):
            from db.models import ProjectEditRequest

            assert db.get(ProjectEditRequest, UUID(rid)).state == "accepted"
            db.execute(assignment)
            return previous(db, root, user_id)

        monkeypatch.setattr(project_registry, "make_editor", during_answer)
    else:
        with world["session_local"]() as db:
            statement = (
                delete(OrgMembership).where(OrgMembership.user_id == world["viewer"])
                if missing == "organization"
                else assignment
            )
            db.execute(statement)
            db.commit()
    response = _answer(client, mount, rid)
    assert response.status_code == 409 and _kind(response) == "no_longer_member"
    assert _stored(world)[0].state == "refused"
    assert _role(world["session_local"], world["project"], world["viewer"]) is None


def test_error_after_claim_rolls_back_inside_open_session(
    world, mount, client, as_user, monkeypatch
):
    from db.models import ProjectEditRequest
    from services import project_edit_requests as service

    assert as_user(world["viewer"]).post(mount).status_code == 200
    rid = UUID(_request_id(client, mount))
    original = project_registry.make_editor

    def fail(db, root, user_id):
        assert original(db, root, user_id)
        raise HTTPException(503, "Example interruption")

    monkeypatch.setattr(project_registry, "make_editor", fail)
    with world["session_local"]() as db:
        root = db.get(Project, UUID(world["project"]))
        actor = db.get(User, root.created_by)
        with pytest.raises(HTTPException, match="503"):
            service.answer(db, actor, root, rid, True)
        db.expire_all()
        assert db.get(ProjectEditRequest, rid).state == "open"
        assert (
            _role(world["session_local"], world["project"], world["viewer"]) == "view"
        )


def _race(funcs):
    start = Barrier(2)

    def invoke(func):
        start.wait(timeout=10)
        return func()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(invoke, funcs))


def test_concurrent_asks_and_answers_each_have_one_winner(
    world, mount, client, as_user
):
    first, second = [as_user(world["viewer"]) for _ in range(2)]
    for peer in (first, second):
        assert (
            peer.post(f"/api/projects/{world['project']}/activate").status_code == 200
        )
    results = _race([lambda: first.post(mount), lambda: second.post(mount)])
    assert sorted(r.status_code for r in results) == [200, 409]
    assert len(_stored(world)) == 1
    rid = _request_id(client, mount)
    peer = as_user(_creator(world))
    results = _race(
        [lambda: _answer(client, mount, rid), lambda: _answer(peer, mount, rid)]
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert _kind(next(r for r in results if r.status_code == 409)) == "already_answered"
    assert _stored(world)[0].state == "accepted"


@pytest.mark.parametrize("decision", ["open", "refused"])
@pytest.mark.parametrize("change", ["keep", "change", "remove"])
def test_members_save_only_invalidates_a_changed_or_removed_person(
    world, mount, client, as_user, decision, change
):
    assert as_user(world["viewer"]).post(mount).status_code == 200
    if decision == "refused":
        assert (
            _answer(client, mount, _request_id(client, mount), "refuse").status_code
            == 200
        )
    roles = (
        {}
        if change == "remove"
        else {str(world["viewer"]): "viewer" if change == "keep" else "editor"}
    )
    others = [str(world["editor"])] + list(roles)
    result = client.put(
        f"/api/projects/{world['project']}/members",
        json={"user_ids": others, "roles": roles},
    )
    assert result.status_code == 200, result.text
    assert len(_stored(world)) == (1 if change == "keep" else 0)


def test_listing_accepting_and_saving_members_are_scoped_to_one_project(
    world, mount, client, as_user
):
    sessions = world["session_local"]
    viewer_id = world["viewer"]
    other_id = _make_project(world, "Second project")
    other = f"/api/projects/{other_id}/edit-request"
    _grant(sessions, other_id, viewer_id, "viewer", by=_creator(world))
    viewer = as_user(viewer_id)
    assert viewer.post(mount).status_code == 200
    assert viewer.post(other).status_code == 200

    # The same viewer has two distinct open requests. The manager sees one per project.
    first = client.get(mount + "s")
    second = client.get(other + "s")
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == second.json()["total"] == 1
    (first_request,) = first.json()["requests"]
    (other_request,) = second.json()["requests"]
    assert first_request["id"] != other_request["id"]
    assert first_request["email"] == other_request["email"]
    assert first.json()["project_id"] == world["project"]
    assert second.json()["project_id"] == str(other_id)

    assert _answer(client, mount, first_request["id"]).status_code == 200
    assert _role(sessions, world["project"], viewer_id) == "edit"
    assert _role(sessions, other_id, viewer_id) == "view"
    assert client.get(mount + "s").json()["requests"] == []
    assert viewer.get(mount).json()["state"] == "accepted"

    result = client.put(
        f"/api/projects/{world['project']}/members",
        json={"user_ids": [str(world["editor"])], "roles": {}},
    )
    assert result.status_code == 200, result.text
    assert viewer.get(mount).status_code == 404
    assert _stored(world) == []
    assert viewer.get(other).json()["state"] == "open"
    assert _role(sessions, other_id, viewer_id) == "view"
    remaining = client.get(other + "s")
    assert remaining.status_code == 200, remaining.text
    assert remaining.json() == second.json()


@pytest.mark.parametrize("remove", ["user", "project"])
def test_requests_are_deleted_with_person_or_project(world, mount, as_user, remove):
    assert as_user(world["viewer"]).post(mount).status_code == 200
    with world["session_local"]() as db:
        db.delete(
            db.get(User, world["viewer"])
            if remove == "user"
            else db.get(Project, UUID(world["project"]))
        )
        db.commit()
    assert _stored(world) == []


def test_local_mode_uses_same_implicit_identity_as_members(
    mount, world, anon_client, monkeypatch
):
    import local_mode

    monkeypatch.setenv("PYPSAGUI_LOCAL_MODE", "1")
    with world["session_local"]() as db:
        owner = local_mode.ensure_local_identity(db)
        root = Project(
            org_id=local_mode.LOCAL_ORG_ID,
            name="Example local project",
            storage_path="Example local project",
            created_by=owner.id,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        db.add(root)
        db.commit()
        prefix = f"/api/projects/{root.id}"
    assert anon_client.get(prefix + "/members").json() == []
    assert anon_client.get(prefix + "/edit-requests").json()["total"] == 0
    assert (
        anon_client.get(prefix + "/edit-request").json()["owner_email"]
        == local_mode.LOCAL_USER_EMAIL
    )
    assert _kind(anon_client.post(prefix + "/edit-request")) == "already_editor"


def test_project_lock_protects_the_answer(world, mount, client, as_user):
    assert as_user(world["viewer"]).post(mount).status_code == 200
    rid = _request_id(client, mount)
    editor = as_user(world["editor"])
    response = editor.post(f"/api/projects/{world['project']}/lock")
    assert response.status_code == 200, response.text
    response = _answer(client, mount, rid)
    assert response.status_code == 409 and _kind(response) == "project_locked", (
        response.text
    )
    assert _stored(world)[0].state == "open"


def test_removing_decider_keeps_request_and_clears_private_pointer(
    world, mount, client, as_user
):
    assert as_user(world["viewer"]).post(mount).status_code == 200
    admin = _member(world["session_local"], _org_of(world), org_role="admin")
    assert (
        _answer(as_user(admin), mount, _request_id(client, mount), "refuse").status_code
        == 200
    )
    assert _stored(world)[0].decided_by == admin
    with world["session_local"]() as db:
        db.delete(db.get(User, admin))
        db.commit()
    result = _stored(world)[0]
    assert result.state == "refused" and result.decided_by is None
