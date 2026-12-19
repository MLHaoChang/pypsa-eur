from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

import main
from db.models import AuthToken, OrgMembership, Organization, Session, User
from db import session as db_session_module
from services.auth_service import hash_password, issue_password_token, verify_password
from settings import get_settings

pytestmark = pytest.mark.auth_smoke


@pytest.fixture
def auth_env(monkeypatch):
    monkeypatch.setenv("PYPSA_GUI_AUTH_ENABLED", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:5173")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def auth_session_local(db_engine, monkeypatch, auth_env):
    testing_session_local = sessionmaker(
        autocommit=False, autoflush=False, bind=db_engine
    )
    monkeypatch.setattr(db_session_module, "SessionLocal", testing_session_local)
    return testing_session_local


@pytest.fixture
def auth_client(auth_session_local):
    with TestClient(main.app) as client:
        yield client


def _create_user(
    session_local,
    *,
    password: str | None = None,
    status: str = "active",
) -> User:
    with session_local() as db:
        user = User(
            email=f"{uuid.uuid4()}@example.com",
            password_hash=hash_password(password) if password is not None else None,
            status=status,
            is_super_admin=False,
            created_at=datetime.now(tz=timezone.utc),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def _create_org(session_local, *, name: str | None = None) -> Organization:
    with session_local() as db:
        organization = Organization(
            name=name or f"Org {uuid.uuid4()}",
            created_at=datetime.now(tz=timezone.utc),
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return organization


def _add_membership(session_local, *, user_id, org_id, role: str) -> OrgMembership:
    with session_local() as db:
        membership = OrgMembership(user_id=user_id, org_id=org_id, role=role)
        db.add(membership)
        db.commit()
        db.refresh(membership)
        return membership


@pytest.fixture
def user_with_password(auth_session_local) -> User:
    return _create_user(auth_session_local, password="secret-pass")


def test_login_sets_cookie(auth_client, user_with_password) -> None:
    response = auth_client.post(
        "/api/auth/login",
        json={"email": user_with_password.email, "password": "secret-pass"},
    )

    assert response.status_code == 200
    assert "pypsa_gui_session" in response.cookies
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=lax" in response.headers["set-cookie"]


def test_login_uses_secure_cookie_for_non_local_base_url(
    auth_client,
    auth_session_local,
    monkeypatch,
) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://app.example.com")
    get_settings.cache_clear()
    user = _create_user(auth_session_local, password="secret-pass")

    response = auth_client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "secret-pass"},
    )

    assert response.status_code == 200
    assert "Secure" in response.headers["set-cookie"]


def test_me_requires_auth(auth_client) -> None:
    response = auth_client.get("/api/auth/me")

    assert response.status_code == 401


def test_protected_api_requires_auth_when_enabled(auth_client) -> None:
    response = auth_client.get("/api/changelog/")

    assert response.status_code == 401


def test_login_allows_me_and_logout_revokes_session(
    auth_client,
    auth_session_local,
    user_with_password,
) -> None:
    login_response = auth_client.post(
        "/api/auth/login",
        json={"email": user_with_password.email, "password": "secret-pass"},
    )

    assert login_response.status_code == 200
    # Step 0a: `POST /api/auth/logout` is state-changing and carries a session
    # cookie, so it needs the double-submit token like any other write.
    auth_client.headers["X-CSRF-Token"] = login_response.json()["csrf_token"]

    me_response = auth_client.get("/api/auth/me")

    assert me_response.status_code == 200
    assert me_response.json()["email"] == user_with_password.email
    assert me_response.json()["status"] == "active"

    session_cookie = auth_client.cookies.get("pypsa_gui_session")
    assert session_cookie is not None

    logout_response = auth_client.post("/api/auth/logout")

    assert logout_response.status_code == 200
    assert auth_client.get("/api/auth/me").status_code == 401

    with auth_session_local() as db:
        stored_session = db.scalar(
            select(Session).where(Session.user_id == user_with_password.id)
        )

    assert stored_session is not None
    assert stored_session.revoked_at is not None


def test_login_and_me_include_org_membership(auth_client, auth_session_local) -> None:
    organization = _create_org(auth_session_local, name="Northwind")
    user = _create_user(auth_session_local, password="secret-pass")
    _add_membership(
        auth_session_local, user_id=user.id, org_id=organization.id, role="admin"
    )

    login_response = auth_client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "secret-pass"},
    )

    assert login_response.status_code == 200
    assert login_response.json()["user"]["org_id"] == str(organization.id)
    assert login_response.json()["user"]["role"] == "admin"

    me_response = auth_client.get("/api/auth/me")

    assert me_response.status_code == 200
    assert me_response.json()["org_id"] == str(organization.id)
    assert me_response.json()["role"] == "admin"


def test_forgot_password_returns_generic_success_for_unknown_email(auth_client) -> None:
    response = auth_client.post(
        "/api/auth/forgot-password",
        json={"email": "missing@example.com"},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_forgot_password_issues_reset_token_for_known_email(
    auth_client,
    auth_session_local,
    user_with_password,
) -> None:
    response = auth_client.post(
        "/api/auth/forgot-password",
        json={"email": user_with_password.email},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}

    with auth_session_local() as db:
        token = db.scalar(
            select(AuthToken).where(
                AuthToken.user_id == user_with_password.id,
                AuthToken.purpose == "reset_password",
            )
        )

    assert token is not None
    assert token.used_at is None


def test_set_password_consumes_token_and_activates_user(
    auth_client,
    auth_session_local,
) -> None:
    user = _create_user(auth_session_local, status="invited")
    with auth_session_local() as db:
        raw_token = issue_password_token(db, user.id, "set_password")

    response = auth_client.post(
        "/api/auth/set-password",
        json={"token": raw_token, "password": "new-secret-pass"},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}

    with auth_session_local() as db:
        refreshed_user = db.get(User, user.id)
        stored_token = db.scalar(
            select(AuthToken).where(
                AuthToken.user_id == user.id,
                AuthToken.purpose == "set_password",
            )
        )

    assert refreshed_user is not None
    assert refreshed_user.status == "active"
    assert refreshed_user.password_hash is not None
    assert verify_password("new-secret-pass", refreshed_user.password_hash)
    assert stored_token is not None
    assert stored_token.used_at is not None


def test_set_password_rejects_already_used_token(
    auth_client,
    auth_session_local,
) -> None:
    user = _create_user(auth_session_local, status="invited")
    with auth_session_local() as db:
        raw_token = issue_password_token(db, user.id, "set_password")

    first_response = auth_client.post(
        "/api/auth/set-password",
        json={"token": raw_token, "password": "new-secret-pass"},
    )
    second_response = auth_client.post(
        "/api/auth/set-password",
        json={"token": raw_token, "password": "another-secret-pass"},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 400
    assert second_response.json() == {"detail": "Invalid or expired token"}


def test_reset_password_consumes_token_and_revokes_existing_sessions(
    auth_client,
    auth_session_local,
    user_with_password,
) -> None:
    login_response = auth_client.post(
        "/api/auth/login",
        json={"email": user_with_password.email, "password": "secret-pass"},
    )
    assert login_response.status_code == 200

    with auth_session_local() as db:
        raw_token = issue_password_token(db, user_with_password.id, "reset_password")

    response = auth_client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "password": "changed-secret-pass"},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert auth_client.get("/api/auth/me").status_code == 401

    with auth_session_local() as db:
        refreshed_user = db.get(User, user_with_password.id)
        stored_token = db.scalar(
            select(AuthToken).where(
                AuthToken.user_id == user_with_password.id,
                AuthToken.purpose == "reset_password",
            )
        )
        sessions = db.scalars(
            select(Session).where(Session.user_id == user_with_password.id)
        ).all()

    assert refreshed_user is not None
    assert refreshed_user.password_hash is not None
    assert verify_password("changed-secret-pass", refreshed_user.password_hash)
    assert stored_token is not None
    assert stored_token.used_at is not None
    assert sessions
    assert all(session.revoked_at is not None for session in sessions)


def _login(client, user, password="secret-pass"):
    response = client.post(
        "/api/auth/login", json={"email": user.email, "password": password}
    )
    assert response.status_code == 200
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return response


def test_account_lists_workspace_with_role(auth_client, auth_session_local) -> None:
    organization = _create_org(auth_session_local, name="Northwind")
    user = _create_user(auth_session_local, password="secret-pass")
    _add_membership(
        auth_session_local, user_id=user.id, org_id=organization.id, role="member"
    )
    _login(auth_client, user)

    body = auth_client.get("/api/auth/account").json()

    assert body["email"] == user.email
    assert body["workspaces"] == [
        {"org_id": str(organization.id), "name": "Northwind", "role": "member"}
    ]


def test_account_requires_auth(auth_client) -> None:
    assert auth_client.get("/api/auth/account").status_code == 401


def test_change_password_ends_other_sessions_and_swaps_credentials(
    auth_client, auth_session_local, user_with_password
) -> None:
    _login(auth_client, user_with_password)
    with TestClient(main.app) as other:
        _login(other, user_with_password)
        assert other.get("/api/auth/me").status_code == 200

        response = auth_client.post(
            "/api/auth/change-password",
            json={"current_password": "secret-pass", "new_password": "brand-new-pass"},
        )

        assert response.status_code == 200
        assert other.get("/api/auth/me").status_code == 401
    assert auth_client.get("/api/auth/me").status_code == 200
    with TestClient(main.app) as fresh:
        old = fresh.post(
            "/api/auth/login",
            json={"email": user_with_password.email, "password": "secret-pass"},
        )
        new = fresh.post(
            "/api/auth/login",
            json={"email": user_with_password.email, "password": "brand-new-pass"},
        )
    assert old.status_code == 401
    assert new.status_code == 200


def test_change_password_rejects_wrong_current_password(
    auth_client, auth_session_local, user_with_password
) -> None:
    _login(auth_client, user_with_password)

    response = auth_client.post(
        "/api/auth/change-password",
        json={"current_password": "not-it", "new_password": "brand-new-pass"},
    )

    assert response.status_code == 400
    with auth_session_local() as db:
        stored = db.get(User, user_with_password.id)
        assert verify_password("secret-pass", stored.password_hash)


def test_change_password_rejects_weak_new_password(
    auth_client, auth_session_local, user_with_password
) -> None:
    _login(auth_client, user_with_password)

    response = auth_client.post(
        "/api/auth/change-password",
        json={"current_password": "secret-pass", "new_password": "short"},
    )

    assert response.status_code == 422
    with auth_session_local() as db:
        stored = db.get(User, user_with_password.id)
        assert verify_password("secret-pass", stored.password_hash)


def test_account_leaves_out_orgs_the_user_is_not_in(
    auth_client, auth_session_local
) -> None:
    mine = _create_org(auth_session_local, name="Mine")
    _create_org(auth_session_local, name="Someone else's")
    user = _create_user(auth_session_local, password="secret-pass")
    _add_membership(auth_session_local, user_id=user.id, org_id=mine.id, role="admin")
    _login(auth_client, user)

    names = [
        w["name"] for w in auth_client.get("/api/auth/account").json()["workspaces"]
    ]

    assert names == ["Mine"]


def test_account_has_no_workspaces_without_membership(
    auth_client, user_with_password
) -> None:
    _login(auth_client, user_with_password)

    assert auth_client.get("/api/auth/account").json()["workspaces"] == []


def _wrong_change(client):
    return client.post(
        "/api/auth/change-password",
        json={"current_password": "not-it", "new_password": "brand-new-pass"},
    )


def test_change_password_is_throttled_after_repeated_wrong_current_passwords(
    auth_client, auth_session_local, user_with_password
) -> None:
    _login(auth_client, user_with_password)
    limit = get_settings().login_max_attempts
    for _ in range(limit):
        assert _wrong_change(auth_client).status_code == 400

    blocked = _wrong_change(auth_client)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    # Once blocked, even the right current password is refused and nothing changes.
    right = auth_client.post(
        "/api/auth/change-password",
        json={"current_password": "secret-pass", "new_password": "brand-new-pass"},
    )
    assert right.status_code == 429
    with auth_session_local() as db:
        assert verify_password(
            "secret-pass", db.get(User, user_with_password.id).password_hash
        )


def test_change_password_success_clears_the_failure_counter(
    auth_client, user_with_password
) -> None:
    _login(auth_client, user_with_password)
    limit = get_settings().login_max_attempts
    for _ in range(limit - 1):
        assert _wrong_change(auth_client).status_code == 400
    ok = auth_client.post(
        "/api/auth/change-password",
        json={"current_password": "secret-pass", "new_password": "brand-new-pass"},
    )
    assert ok.status_code == 200

    # The counter was cleared: a full allowance of wrong tries is available again.
    for _ in range(limit - 1):
        assert (
            auth_client.post(
                "/api/auth/change-password",
                json={"current_password": "not-it", "new_password": "brand-new-pass"},
            ).status_code
            == 400
        )


def test_change_password_refuses_with_401_when_the_user_vanishes_mid_request(
    auth_client, auth_session_local, user_with_password, monkeypatch
) -> None:
    import routers.auth as auth_router

    _login(auth_client, user_with_password)

    def verify_then_delete_user(_password, _hash):
        with auth_session_local() as other:
            other.delete(other.get(User, user_with_password.id))
            other.commit()
        return True

    monkeypatch.setattr(auth_router, "verify_password", verify_then_delete_user)

    response = auth_client.post(
        "/api/auth/change-password",
        json={"current_password": "secret-pass", "new_password": "brand-new-pass"},
    )

    assert response.status_code == 401
