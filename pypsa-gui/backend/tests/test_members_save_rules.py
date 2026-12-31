# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Save the root project's members without overwriting somebody else's changes."""

from uuid import UUID

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from db.models import OrgMembership, Project, ProjectMembership
from services import project_acl, project_registry
from tests import test_viewer_role_members as fixtures
from tests.test_viewer_role_gate import _grant, _member, _org_of, _set_role
from tests.test_viewer_role_members import _add_child, _facts, _stored

as_user = fixtures.as_user
baseline = fixtures.baseline
helpers_state = fixtures.helpers_state
world = fixtures.world


def path(world):
    return f"/api/projects/{world['project']}/members"


def people(world):
    return [world["viewer"], world["editor"]]


def save(client, world, ids=None, roles=None, **fields):
    body = {"user_ids": [str(uid) for uid in (people(world) if ids is None else ids)]}
    if roles is not None:
        body["roles"] = {str(uid): role for uid, role in roles.items()}
    response = client.put(path(world), json={**body, **fields})
    return response


def members(client, world):
    response = client.get(path(world))
    assert response.status_code == 200, response.text
    return response.json()


def snapshot(client, world):
    return {
        row["user_id"]: row["role"]
        for row in members(client, world)
        if not row["role_fixed"]
    }


def ok(response):
    assert response.status_code == 200, response.text


def changed(response, latest):
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {
        "error_kind": "members_changed",
        "message": "Someone else changed the people of this project. Here is the new list.",
        "members": latest,
    }


def set_org_role(world, uid, role):
    with world["session_local"].begin() as db:
        row = db.scalar(select(OrgMembership).where(OrgMembership.user_id == uid))
        row.role = role


def set_creator(world, creator):
    with world["session_local"].begin() as db:
        db.get(Project, UUID(world["project"])).created_by = creator


def fixed(world, via):
    uid = _member(
        world["session_local"],
        _org_of(world),
        org_role="admin" if via == "admin" else "member",
    )
    if via == "creator":
        set_creator(world, uid)
    return uid


@pytest.mark.parametrize("via", ["admin", "creator"])
def test_fixed_viewer_row_survives_omission_and_explicit_editor(
    world, client, via, seeded_identity
):
    uid = fixed(world, via)
    _grant(world["session_local"], world["project"], uid, "viewer", by=world["editor"])
    ok(save(client, world))
    assert _stored(world, uid) == "viewer"
    ok(save(client, world, [*people(world), uid], {uid: "editor"}))
    assert _stored(world, uid) == "viewer"
    if via == "admin":
        set_org_role(world, uid, "member")
    else:
        set_creator(world, seeded_identity["user_id"])
    assert _facts(world, uid)["my_access"] == "view"


@pytest.mark.parametrize("via", ["admin", "creator"])
def test_fixed_person_with_no_row_is_never_added(world, client, via):
    uid = fixed(world, via)
    ok(save(client, world, [*people(world), uid]))
    assert all(row["user_id"] != str(uid) for row in members(client, world))


def test_fixed_viewer_change_refuses_the_whole_save(world, client):
    uid, viewer = fixed(world, "admin"), world["viewer"]
    _grant(world["session_local"], world["project"], uid, "viewer", by=world["editor"])
    before = members(client, world)
    response = save(
        client, world, [*people(world), uid], {uid: "viewer", viewer: "editor"}
    )
    assert response.status_code == 400, response.text
    assert "fixed" in response.json()["detail"].lower()
    assert members(client, world) == before


def test_own_role_matches_the_editor_role_shown_in_the_list(
    world, client, seeded_identity
):
    actor = seeded_identity["user_id"]
    _grant(
        world["session_local"], world["project"], actor, "viewer", by=world["editor"]
    )
    before = members(client, world)
    assert (
        save(client, world, [*people(world), actor], {actor: "viewer"}).status_code
        == 400
    )
    assert members(client, world) == before
    ok(save(client, world, [*people(world), actor], {actor: "editor"}))
    assert _stored(world, actor) == "viewer"


def test_former_org_member_with_stale_assignment_is_not_fixed(world, client):
    uid = fixed(world, "creator")
    _grant(world["session_local"], world["project"], uid, "viewer", by=world["editor"])
    with world["session_local"].begin() as db:
        db.delete(db.scalar(select(OrgMembership).where(OrgMembership.user_id == uid)))
    ok(save(client, world))
    assert all(row["user_id"] != str(uid) for row in members(client, world))


def test_fixed_roles_are_resolved_on_root_when_scenario_is_named(
    world, client, monkeypatch
):
    viewer = world["viewer"]
    child_id = _add_child(world, viewer)
    with world["session_local"]() as db:
        child_name = db.get(Project, child_id).name
    original = project_acl.role_is_fixed
    checked = []

    def observed(db, user, project):
        if user.id == viewer:
            checked.append(project.id)
        return original(db, user, project)

    monkeypatch.setattr(project_acl, "role_is_fixed", observed)
    ok(save(client, {**world, "project": child_name}, roles={viewer: "editor"}))
    assert set(checked) == {UUID(world["project"])}
    assert _stored(world, viewer) == "editor"


def test_two_pages_compare_before_any_membership_write_then_retry(
    world, client, as_user, seeded_identity, monkeypatch
):
    viewer, editor = people(world)
    other_page = as_user(seeded_identity["user_id"])
    first_read, second_read = snapshot(client, world), snapshot(other_page, world)
    ok(save(client, world, roles={viewer: "editor"}, read_roles=first_read))
    latest = members(client, world)
    newcomer = _member(world["session_local"], _org_of(world))
    attempted = []
    next_ids = [viewer, newcomer]

    def record(target, *args):
        if isinstance(target, ProjectMembership):
            attempted.append(target)

    with monkeypatch.context() as patches:
        for method in ("add", "delete"):
            original = getattr(Session, method)

            def track(db, instance, *args, _original=original, **kwargs):
                record(instance)
                return _original(db, instance, *args, **kwargs)

            patches.setattr(Session, method, track)
        event.listen(ProjectMembership.role, "set", record)
        try:
            response = save(
                other_page, world, next_ids, {viewer: "viewer"}, read_roles=second_read
            )
        finally:
            event.remove(ProjectMembership.role, "set", record)
    changed(response, latest)
    assert attempted == []
    assert members(client, world) == latest
    ok(
        save(
            other_page,
            world,
            next_ids,
            {viewer: "viewer"},
            read_roles=snapshot(client, world),
        )
    )
    assert _stored(world, viewer) == "viewer"
    assert _stored(world, newcomer) == "editor"
    assert _stored(world, editor) is None


@pytest.mark.parametrize("difference", ["new", "missing", "empty"])
def test_membership_set_differences_conflict_even_with_empty_snapshot(
    world, client, difference
):
    read = snapshot(client, world)
    if difference == "new":
        newcomer = _member(world["session_local"], _org_of(world))
        _grant(
            world["session_local"],
            world["project"],
            newcomer,
            "viewer",
            by=world["editor"],
        )
    elif difference == "missing":
        ok(save(client, world, [world["editor"]], read_roles=read))
    else:
        read = {}
    latest = members(client, world)
    changed(save(client, world, read_roles=read), latest)
    assert members(client, world) == latest
    ok(save(client, world))


def test_fixed_people_are_filtered_from_both_comparison_sides(world, client):
    viewer, editor = people(world)
    old_admin = fixed(world, "admin")
    _grant(world["session_local"], world["project"], old_admin, "viewer", by=editor)
    read = snapshot(client, world)
    set_org_role(world, viewer, "admin")
    ok(save(client, world, [editor], read_roles=read))
    assert _stored(world, viewer) == "viewer"
    assert _stored(world, old_admin) == "viewer"
    read = snapshot(client, world)
    set_org_role(world, old_admin, "member")
    changed(save(client, world, [editor], read_roles=read), members(client, world))


def test_empty_role_compares_as_viewer_and_no_intent_keeps_storage(world, client):
    viewer = world["viewer"]
    _set_role(world["session_local"], world["project"], viewer, None)
    read = snapshot(client, world)
    assert read[str(viewer)] == "viewer"
    ok(save(client, world, read_roles=read))
    assert snapshot(client, world) == read
    assert _stored(world, viewer) is None


@pytest.mark.parametrize("invalid", ["id", "alias", "role", "null"])
def test_invalid_read_roles_are_rejected_without_changing_rows(world, client, invalid):
    viewer = world["viewer"]
    invalid_read, status = {
        "id": ({"invalid": "viewer"}, 400),
        "alias": ({str(viewer): "viewer", viewer.hex.upper(): "editor"}, 400),
        "role": ({str(viewer): "admin"}, 422),
        "null": (None, 422),
    }[invalid]
    before = members(client, world)
    response = save(client, world, roles={viewer: "editor"}, read_roles=invalid_read)
    assert response.status_code == status, response.text
    assert members(client, world) == before


@pytest.mark.parametrize("stale", ["project", "organization"])
def test_comparison_refreshes_preloaded_identities(world, client, monkeypatch, stale):
    viewer = world["viewer"]
    if stale == "organization":
        set_org_role(world, viewer, "admin")
    read = snapshot(client, world)
    original = project_registry.set_root_members

    def save_after_changes(db, *args, **kwargs):
        model = ProjectMembership if stale == "project" else OrgMembership
        cached = db.scalar(select(model).where(model.user_id == viewer))
        if stale == "project":
            _set_role(world["session_local"], world["project"], viewer, "editor")
            assert cached.role == "viewer"
        else:
            set_org_role(world, viewer, "member")
            assert cached.role == "admin"
        return original(db, *args, **kwargs)

    monkeypatch.setattr(project_registry, "set_root_members", save_after_changes)
    response = save(client, world, read_roles=read)
    changed(response, members(client, world))


# Desired membership cannot cross organization boundaries or partially apply valid edits.
def test_desired_user_from_another_org_is_refused_atomically(
    world, client, second_identity
):
    viewer = world["viewer"]
    outsiders = [*people(world), second_identity["user_id"]]
    before = members(client, world)
    response = save(client, world, outsiders, {viewer: "editor"})
    assert response.status_code == 400, response.text
    assert "not a member of this organization" in response.json()["detail"]
    assert members(client, world) == before


# The comparison includes identities that occur only in read_roles. A current fixed
# person may appear there even when there is no assigned row and no intended change.
def test_fixed_user_only_in_read_roles_without_assignment_is_ignored(world, client):
    uid = fixed(world, "admin")
    before = members(client, world)
    read = {**snapshot(client, world), str(uid): "editor"}
    ok(save(client, world, read_roles=read))
    assert members(client, world) == before


# A project can be resolved by the route and then disappear before the locked read.
# Returning 404 prevents continuing the save with an obsolete in-memory Project.
def test_disappearing_root_at_the_locked_read_returns_404(world, client):
    from sqlalchemy import delete

    root_id = UUID(world["project"])
    removed = []

    def remove_before_lock(execution):
        stmt = execution.statement
        if getattr(stmt, "_for_update_arg", None) is not None:
            target = stmt.column_descriptions[0]["entity"]
            if target is Project:
                with world["session_local"].begin() as db:
                    db.execute(delete(Project).where(Project.id == root_id))
                removed.append(root_id)

    event.listen(Session, "do_orm_execute", remove_before_lock)
    try:
        response = save(client, world, roles={world["viewer"]: "editor"})
    finally:
        event.remove(Session, "do_orm_execute", remove_before_lock)
    assert removed == [root_id]
    assert response.status_code == 404, response.text


# The service is called directly as well as through Pydantic. It must reject malformed
# role maps before staging even a valid role from the other map.
@pytest.mark.parametrize("field", ["roles", "read_roles"])
def test_service_rejects_invalid_roles_before_writes(
    world, client, seeded_identity, field
):
    from fastapi import HTTPException

    from db.models import User

    viewer, editor = people(world)
    before = members(client, world)
    arguments = {
        "roles": {editor: "viewer"},
        field: {editor: "viewer", viewer: "invalid"},
    }
    with world["session_local"]() as db:
        actor = db.get(User, seeded_identity["user_id"])
        root = db.get(Project, UUID(world["project"]))
        with pytest.raises(HTTPException) as refusal:
            project_registry.set_root_members(
                db, actor, root, people(world), **arguments
            )
        assert refusal.value.status_code == 400
        assert not db.new and not db.dirty and not db.deleted
    assert members(client, world) == before
