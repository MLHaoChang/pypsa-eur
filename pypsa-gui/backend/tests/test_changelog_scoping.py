"""The change history across two workspaces, and for a caller with no workspace."""
import uuid as _uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import main
from services import change_log_service
from tests.conftest import attach_session


def _user(auth_db, *, org_id, super_admin=False):
    """A user with a membership in `org_id`, or none when `org_id` is None."""
    from db.models import OrgMembership, User
    from services.auth_service import hash_password

    _engine, session_local = auth_db
    with session_local() as db:
        u = User(
            id=_uuid.uuid4(),
            email=f"u-{_uuid.uuid4().hex[:8]}@example.com",
            password_hash=hash_password("irrelevant"),
            status="active",
            is_super_admin=super_admin,
            created_at=datetime.now(tz=timezone.utc),
        )
        db.add(u)
        db.flush()
        if org_id is not None:
            db.add(OrgMembership(id=_uuid.uuid4(), user_id=u.id,
                                 org_id=org_id, role="admin"))
        db.commit()
        uid = u.id
    c = TestClient(main.app)
    c.__enter__()
    return attach_session(c, session_local, uid), c


@pytest.fixture
def two_orgs_with_history(_auth_db, seeded_identity, second_identity):
    """One project entry in each of two workspaces."""
    change_log_service.clear()
    for name, who in (("org1-entry", seeded_identity), ("org2-entry", second_identity)):
        change_log_service.log(
            action="update", component_type="Bus", name=name, description=name,
            org_id=str(who["org_id"]), project_id=str(_uuid.uuid4()),
        )
    yield
    change_log_service.clear()


@pytest.fixture(params=[False, True], ids=["user", "super_admin"])
def orgless_client(_auth_db, request):
    client, raw = _user(_auth_db, org_id=None, super_admin=request.param)
    yield client
    raw.__exit__(None, None, None)


def _names():
    return sorted(e["name"] for e in change_log_service.get_all())


def test_a_caller_with_no_workspace_and_no_project_open_has_no_history(
    orgless_client, two_orgs_with_history,
):
    r = orgless_client.get("/api/changelog/")
    assert r.status_code == 200, r.text[:200]
    assert r.json() == []


def test_a_caller_with_no_workspace_clears_nothing(orgless_client, two_orgs_with_history):
    assert orgless_client.delete("/api/changelog/").status_code == 204
    assert _names() == ["org1-entry", "org2-entry"]


def test_a_member_with_no_project_open_has_only_their_draft(client, two_orgs_with_history):
    assert client.post("/api/network/reset").status_code < 300
    r = client.post("/api/network/buses", json={"name": "mine", "v_nom": 380.0})
    assert r.status_code in (200, 201), r.text
    seen = client.get("/api/changelog/").text
    assert "mine" in seen and "org1-entry" not in seen and "org2-entry" not in seen
    assert client.delete("/api/changelog/").status_code == 204
    assert _names() == ["org1-entry", "org2-entry"]
