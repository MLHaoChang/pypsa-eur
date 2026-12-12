# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""template-e2e 37: another user's edit lock refuses an edit over the real HTTP
API, and the 409 names the holder.

Two users sign in over the real login route; user A takes the project lock
through its route; user B then sends `PUT /api/projects/{name}/flow/energization`
(the 02b-1 route). B gets 409 ``project_locked`` with A's email as the holder
and ``yours: false``, and A's lock is unchanged. The lock check runs before the
project is opened, so B's body need not be valid."""

from __future__ import annotations

from sqlalchemy import select

from db.models import ProjectLock
from tests.test_project_locks import (  # noqa: F401 -- fixtures
    _add_membership,
    _client_for,
    _create_org,
    _create_project,
    _create_user,
    lock_env,
    session_local,
)


def test_user_b_edit_under_user_a_lock_is_409_naming_the_holder(
    session_local,  # noqa: F811 -- the imported fixture
):
    org = _create_org(session_local)
    user_a = _create_user(session_local, email="a@example.com")
    user_b = _create_user(session_local, email="b@example.com")
    for u in (user_a, user_b):
        _add_membership(session_local, user_id=u.id, org_id=org.id, role="admin")
    project = _create_project(session_local, org=org, creator=user_a, name="Alpha")

    with _client_for(user_a.email) as client_a, _client_for(user_b.email) as client_b:
        assert client_a.post(f"/api/projects/{project.id}/lock").status_code == 200

        r = client_b.put(
            "/api/projects/Alpha/flow/energization",
            json={"link": "grid_import", "period": 2030, "mw": 30},
        )
        assert r.status_code == 409, r.text
        detail = r.json()["detail"]
        assert detail["error_kind"] == "project_locked"
        assert detail["lock"] == {"holder_email": user_a.email, "yours": False}

    with session_local() as db:
        lock = db.scalar(
            select(ProjectLock).where(ProjectLock.project_id == project.id)
        )
        assert lock is not None and lock.holder_user_id == user_a.id
