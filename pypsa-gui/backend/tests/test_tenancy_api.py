from __future__ import annotations

import uuid
import importlib.util
import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

import main
from db import session as db_session_module
from db.models import AuthToken, Organization, OrgMembership, Project, User
from services import email_service
from services.auth_service import hash_password
from settings import get_settings

pytestmark = pytest.mark.auth_smoke


@pytest.fixture
def auth_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPSA_GUI_AUTH_ENABLED", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:5173")
    monkeypatch.setenv("PROJECTS_ROOT", str(tmp_path / "tenant-projects"))
    monkeypatch.setenv("LEGACY_ROOT", str(tmp_path / "legacy-unclaimed"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def auth_session_local(db_engine, monkeypatch, auth_env):
    # The in-memory engine is one StaticPool connection shared by every thread.
    # FastAPI closes a request's `get_db` session in a worker thread that can
    # still be running when TestClient hands the response back, so a test that
    # then opens its own session races that close() on the same connection.
    # `settle()` waits for every session this factory made to be closed.
    lock = threading.Lock()
    open_sessions = {"n": 0}

    class _CountedSession(Session):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            with lock:
                open_sessions["n"] += 1
            self._counted = True

        def close(self):
            super().close()
            with lock:
                if self._counted:
                    self._counted = False
                    open_sessions["n"] -= 1

    testing_session_local = sessionmaker(
        autocommit=False, autoflush=False, bind=db_engine, class_=_CountedSession
    )

    def settle(timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with lock:
                if open_sessions["n"] == 0:
                    return
            time.sleep(0.005)

    testing_session_local.settle = settle
    monkeypatch.setattr(db_session_module, "SessionLocal", testing_session_local)
    return testing_session_local


@pytest.fixture
def mail_outbox():
    email_service.reset_outbox_for_tests()
    yield email_service.OUTBOX
    email_service.reset_outbox_for_tests()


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


def _create_user(
    session_local,
    *,
    email: str | None = None,
    password: str = "secret-pass",
    status: str = "active",
    is_super_admin: bool = False,
) -> User:
    with session_local() as db:
        user = User(
            email=email or f"{uuid.uuid4()}@example.com",
            password_hash=hash_password(password),
            status=status,
            is_super_admin=is_super_admin,
            created_at=datetime.now(tz=timezone.utc),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def _add_membership(
    session_local,
    *,
    user_id,
    org_id,
    role: str,
) -> OrgMembership:
    with session_local() as db:
        membership = OrgMembership(user_id=user_id, org_id=org_id, role=role)
        db.add(membership)
        db.commit()
        db.refresh(membership)
        return membership


def _login(client: TestClient, *, email: str, password: str = "secret-pass") -> None:
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    # Step 0a: state-changing routes require the double-submit CSRF token. The
    # login response carries it in the body precisely so a non-browser client
    # can echo it back without parsing cookies.
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]


@pytest.fixture
def member_client(auth_session_local) -> TestClient:
    org = _create_org(auth_session_local)
    member = _create_user(auth_session_local)
    _add_membership(auth_session_local, user_id=member.id, org_id=org.id, role="member")

    with TestClient(main.app) as client:
        _login(client, email=member.email)
        yield client


@pytest.fixture
def admin_client(auth_session_local) -> TestClient:
    org = _create_org(auth_session_local)
    admin = _create_user(auth_session_local)
    _add_membership(auth_session_local, user_id=admin.id, org_id=org.id, role="admin")

    with TestClient(main.app) as client:
        _login(client, email=admin.email)
        yield client


@pytest.fixture
def super_admin_client(auth_session_local) -> TestClient:
    super_admin = _create_user(auth_session_local, is_super_admin=True)

    with TestClient(main.app) as client:
        _login(client, email=super_admin.email)
        yield client


def test_member_cannot_create_user(member_client) -> None:
    response = member_client.post(
        "/api/admin/users",
        json={"email": "x@example.com", "role": "member"},
    )

    assert response.status_code == 403


def test_admin_creates_user_and_issues_token(
    admin_client, auth_session_local, mail_outbox
) -> None:
    response = admin_client.post(
        "/api/admin/users",
        json={"email": "new@example.com", "role": "member"},
    )

    assert response.status_code == 201
    assert response.json()["email"] == "new@example.com"
    assert response.json()["role"] == "member"
    assert response.json()["status"] == "invited"
    assert response.json()["email_sent"] is True
    assert "set_password_link" not in response.json()
    assert len(mail_outbox) == 1
    assert mail_outbox[0]["to"] == "new@example.com"
    assert mail_outbox[0]["metadata"]["purpose"] == "set_password"
    assert "/set-password?token=" in mail_outbox[0]["body"]

    with auth_session_local() as db:
        created_user = db.scalar(select(User).where(User.email == "new@example.com"))
        assert created_user is not None
        membership = db.scalar(
            select(OrgMembership).where(OrgMembership.user_id == created_user.id)
        )
        token = db.scalar(
            select(AuthToken).where(
                AuthToken.user_id == created_user.id,
                AuthToken.purpose == "set_password",
            )
        )

    assert membership is not None
    assert membership.role == "member"
    assert token is not None
    assert token.used_at is None


def test_admin_create_user_survives_email_failure(
    admin_client, auth_session_local, mail_outbox
) -> None:
    """If SMTP send fails after the user is committed, the admin still gets 201
    with a clear warning (email_sent=False) instead of a dead-end 503."""

    def _failing_hook(_envelope):
        raise email_service.EmailDeliveryError(
            "SMTP delivery failed: connection refused"
        )

    email_service.set_delivery_hook_for_tests(_failing_hook)
    try:
        response = admin_client.post(
            "/api/admin/users",
            json={"email": "noemail@example.com", "role": "member"},
        )
    finally:
        email_service.set_delivery_hook_for_tests(None)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "noemail@example.com"
    assert body["status"] == "invited"
    assert body["email_sent"] is False
    assert "warning" in body and body["warning"]
    # TRIAGE-1201: the hand-over link is for super-admins only.
    assert "set_password_link" not in body
    assert "set_password_expires_at" not in body
    assert "super-admin" in body["warning"]

    # The user + set-password token must still be persisted so resend works.
    auth_session_local.settle()
    with auth_session_local() as db:
        created_user = db.scalar(
            select(User).where(User.email == "noemail@example.com")
        )
        assert created_user is not None
        token = db.scalar(
            select(AuthToken).where(
                AuthToken.user_id == created_user.id,
                AuthToken.purpose == "set_password",
            )
        )
        assert token is not None
        assert token.used_at is None


def test_member_lists_org_members(member_client, auth_session_local) -> None:
    # The logged-in member and a second member of the SAME org should both be
    # returned by the non-admin directory. A user in a DIFFERENT org must not.
    with auth_session_local() as db:
        me = db.scalar(select(User).where(User.is_super_admin.is_(False)))
        assert me is not None
        my_membership = db.scalar(
            select(OrgMembership).where(OrgMembership.user_id == me.id)
        )
        assert my_membership is not None
        my_org_id = my_membership.org_id

    colleague = _create_user(auth_session_local, email="colleague@example.com")
    _add_membership(
        auth_session_local, user_id=colleague.id, org_id=my_org_id, role="admin"
    )

    other_org = _create_org(auth_session_local)
    outsider = _create_user(auth_session_local, email="outsider@example.com")
    _add_membership(
        auth_session_local, user_id=outsider.id, org_id=other_org.id, role="member"
    )

    response = member_client.get("/api/auth/org-members")

    assert response.status_code == 200
    rows = response.json()
    emails = {row["email"] for row in rows}
    assert emails == {me.email, "colleague@example.com"}
    assert "outsider@example.com" not in emails
    for row in rows:
        assert set(row.keys()) == {"id", "email", "role"}
    by_email = {row["email"]: row for row in rows}
    assert by_email["colleague@example.com"]["role"] == "admin"


def test_org_members_requires_authentication(auth_session_local) -> None:
    with TestClient(main.app) as client:
        response = client.get("/api/auth/org-members")

    assert response.status_code == 401


def test_super_admin_creates_organization(
    super_admin_client, auth_session_local
) -> None:
    response = super_admin_client.post(
        "/api/admin/organizations",
        json={"name": "New Org"},
    )

    assert response.status_code == 201
    assert response.json()["name"] == "New Org"

    with auth_session_local() as db:
        created_org = db.scalar(
            select(Organization).where(Organization.name == "New Org")
        )

    assert created_org is not None


def test_a_super_admin_claiming_into_an_unknown_org_is_refused(
    super_admin_client,
) -> None:
    """
    `org_id` is resolved to the Organization ROW, so an id that names nothing
    is a 404 before any work happens.

    CORRECTION — what this change actually did. An earlier version of this
    docstring (and the commit message with it) said the claim "used to proceed"
    and that `storage_paths.taken_names` would "quietly create a directory
    belonging to no organization". Both halves are false, and an independent
    review measured it: `legacy_migrate._validate_claim_request` ALREADY did
    `db.get(Organization, org_id)` and raised `ValidationError("Organization
    not found")` — a 400 — and `taken_names` only does `root.is_dir()` then
    `iterdir()`, never `mkdir`, and runs after that validation anyway.

    So the only behavioural effect is 400 → 404, and the reason to keep the
    change is the CodeQL flow, not a hole: `_resolve_claim_org_id` used to hand
    back the caller's uuid unchecked, which is tainted into a path segment
    (`py/path-injection`), and resolving it to the row removes the taint edge.
    Note the inconsistency this leaves: `tenancy_service.create_user` still
    answers 400 for the identical condition. No frontend caller branches on the
    code — `api/admin.ts` and `LegacyMigratePage.tsx` render `detail` — so this
    is a wart, not a break.

    The second assertion below is kept but proves nothing on its own: it passes
    identically against the old code, because nothing ever created that
    directory.
    """
    legacy_root = get_settings().legacy_root
    (legacy_root / "Orphan").mkdir(parents=True)
    (legacy_root / "Orphan" / "metadata.json").write_text(
        json.dumps({"name": "Orphan", "parent_project": None}),
        encoding="utf-8",
    )
    (legacy_root / "Orphan" / "network.nc").write_text("x", encoding="utf-8")

    response = super_admin_client.post(
        "/api/admin/legacy-projects/Orphan/claim",
        json={
            "owner_id": str(uuid.uuid4()),
            "org_id": "00000000-0000-4000-8000-000000000000",
            "member_ids": [],
            "include_descendants": False,
        },
    )

    assert response.status_code == 404, response.text
    assert "organization" in response.text.lower()
    # And nothing was created for it.
    root = get_settings().projects_root
    assert not (root / "00000000-0000-4000-8000-000000000000").exists()


def test_admin_lists_and_claims_legacy_project_tree(
    admin_client,
    auth_session_local,
) -> None:
    legacy_root = get_settings().legacy_root
    (legacy_root / "Root").mkdir(parents=True)
    (legacy_root / "Child").mkdir(parents=True)
    (legacy_root / "Root" / "metadata.json").write_text(
        json.dumps({"name": "Root", "parent_project": None}),
        encoding="utf-8",
    )
    (legacy_root / "Child" / "metadata.json").write_text(
        json.dumps({"name": "Child", "parent_project": "Root"}),
        encoding="utf-8",
    )
    (legacy_root / "Root" / "network.nc").write_text("root", encoding="utf-8")
    (legacy_root / "Child" / "network.nc").write_text("child", encoding="utf-8")

    listed = admin_client.get("/api/admin/legacy-projects")

    assert listed.status_code == 200
    assert {row["name"] for row in listed.json()} == {"Root", "Child"}

    with auth_session_local() as db:
        admin = db.scalar(select(User).where(User.is_super_admin.is_(False)))
        assert admin is not None
        membership = db.scalar(
            select(OrgMembership).where(OrgMembership.user_id == admin.id)
        )
        assert membership is not None

    claimed = admin_client.post(
        "/api/admin/legacy-projects/Root/claim",
        json={
            "owner_id": str(admin.id),
            "member_ids": [],
            "include_descendants": True,
        },
    )

    assert claimed.status_code == 201, claimed.text
    assert claimed.json()["root"]["name"] == "Root"
    assert {row["name"] for row in claimed.json()["claimed"]} == {"Root", "Child"}

    with auth_session_local() as db:
        root_project = db.scalar(select(Project).where(Project.name == "Root"))
        child_project = db.scalar(select(Project).where(Project.name == "Child"))
        assert root_project is not None
        assert child_project is not None
        assert root_project.org_id == membership.org_id
        assert child_project.parent_project_id == root_project.id


def test_admin_email_status_and_test_email(admin_client, mail_outbox) -> None:
    response = admin_client.get("/api/admin/email/status")

    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is True
    assert body["smtp_host"] == "localhost"
    assert body["smtp_port"] == 1025
    assert body["smtp_from"] == "noreply@localhost"

    test_response = admin_client.post(
        "/api/admin/email/test",
        json={"to": "deliver@example.com"},
    )

    assert test_response.status_code == 200
    assert test_response.json() == {"ok": True, "to": "deliver@example.com"}
    assert len(mail_outbox) == 1
    assert mail_outbox[0]["to"] == "deliver@example.com"
    assert mail_outbox[0]["subject"] == "PyPSA Studio email test"


def test_bootstrap_super_admin_script_creates_active_super_admin(
    tmp_path, monkeypatch
) -> None:
    database_path = tmp_path / "bootstrap-super-admin.db"
    script_path = (
        Path(__file__).resolve().parent.parent / "tools" / "bootstrap_super_admin.py"
    )

    assert script_path.exists()

    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{database_path}")
    monkeypatch.setenv("PYPSA_GUI_AUTH_ENABLED", "true")
    get_settings.cache_clear()

    spec = importlib.util.spec_from_file_location("bootstrap_super_admin", script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    exit_code = module.main(
        ["--email", "owner@example.com", "--password", "super-secret-pass"]
    )

    assert exit_code == 0

    engine = create_engine(get_settings().database_url)
    try:
        testing_session_local = sessionmaker(
            autocommit=False, autoflush=False, bind=engine
        )
        with testing_session_local() as db:
            created_user = db.scalar(
                select(User).where(User.email == "owner@example.com")
            )
            assert created_user is not None
            assert created_user.is_super_admin is True
            assert created_user.status == "active"
            assert created_user.password_hash is not None
    finally:
        engine.dispose()


# ── TRIAGE-1201: a one-time hand-over link when no email goes out ────────────


def _failing_email(_envelope):
    raise email_service.EmailDeliveryError("SMTP delivery failed: connection refused")


@pytest.fixture
def email_down(mail_outbox):
    email_service.set_delivery_hook_for_tests(_failing_email)
    yield mail_outbox
    email_service.set_delivery_hook_for_tests(None)


def _invite_as_super_admin(client: TestClient, org_id, email: str):
    return client.post(
        "/api/admin/users",
        json={"email": email, "role": "member", "org_id": str(org_id)},
    )


def _token_from_link(link: str) -> str:
    return link.split("/set-password?token=", 1)[1]


def _set_password(link_or_token: str, password: str = "brand-new-pass-1"):
    token = (
        _token_from_link(link_or_token) if "?token=" in link_or_token else link_or_token
    )
    with TestClient(main.app) as fresh:
        return fresh.post(
            "/api/auth/set-password", json={"token": token, "password": password}
        )


def test_super_admin_gets_a_one_time_link_when_email_fails(
    super_admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    response = _invite_as_super_admin(
        super_admin_client, org.id, "handover@example.com"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email_sent"] is False
    assert response.headers["cache-control"] == "no-store"
    link = body["set_password_link"]
    assert link.startswith("http://localhost:5173/set-password?token=")
    assert link not in body["warning"]
    expires_at = datetime.fromisoformat(body["set_password_expires_at"])
    ttl = get_settings().password_token_ttl_hours
    remaining = (expires_at - datetime.now(tz=timezone.utc)).total_seconds() / 3600
    assert ttl - 0.1 < remaining <= ttl

    # Stored hashed only: the raw token is nowhere in the token table.
    raw = _token_from_link(link)
    with auth_session_local() as db:
        hashes = db.scalars(select(AuthToken.token_hash)).all()
    assert raw not in hashes


def test_the_shown_expiry_is_the_new_links_own_not_a_decoys(
    super_admin_client, auth_session_local, email_down
) -> None:
    """Three far-future decoys: another user's unused set_password token, the
    invitee's own token for another purpose, and the invitee's used
    set_password token. Only the link just issued may set the expiry shown."""
    org = _create_org(auth_session_local)
    bystander = _create_user(auth_session_local)
    far = datetime(2099, 1, 1, tzinfo=timezone.utc)
    with auth_session_local() as db:
        db.add(
            AuthToken(
                user_id=bystander.id,
                token_hash="decoy-other-user",
                purpose="set_password",
                expires_at=far,
                used_at=None,
            )
        )
        db.commit()

    # Invite once with email up, so the invitee exists; then plant decoys on
    # the invitee and ask for a fresh link through resend with email down.
    email_service.set_delivery_hook_for_tests(None)
    created = _invite_as_super_admin(
        super_admin_client, org.id, "decoy@example.com"
    ).json()
    email_service.set_delivery_hook_for_tests(_failing_email)
    invitee_id = uuid.UUID(created["id"])
    with auth_session_local() as db:
        db.add_all(
            [
                AuthToken(
                    user_id=invitee_id,
                    token_hash="decoy-other-purpose",
                    purpose="reset_password",
                    expires_at=far,
                    used_at=None,
                ),
                AuthToken(
                    user_id=invitee_id,
                    token_hash="decoy-used",
                    purpose="set_password",
                    expires_at=far,
                    used_at=datetime.now(tz=timezone.utc),
                ),
            ]
        )
        db.commit()

    response = super_admin_client.post(
        f"/api/admin/users/{created['id']}/resend-set-password"
    )

    assert response.status_code == 200, response.text
    expires_at = datetime.fromisoformat(response.json()["set_password_expires_at"])
    ttl = get_settings().password_token_ttl_hours
    remaining = (expires_at - datetime.now(tz=timezone.utc)).total_seconds() / 3600
    assert ttl - 0.1 < remaining <= ttl


def test_super_admin_gets_no_link_when_the_email_went_out(
    super_admin_client, auth_session_local, mail_outbox
) -> None:
    org = _create_org(auth_session_local)
    response = _invite_as_super_admin(super_admin_client, org.id, "mailed@example.com")

    assert response.status_code == 201, response.text
    assert response.json()["email_sent"] is True
    assert "set_password_link" not in response.json()
    assert "set_password_expires_at" not in response.json()


def test_the_link_works_once_and_binds_to_the_invited_user_and_org(
    super_admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    other_org = _create_org(auth_session_local)
    bystander = _create_user(auth_session_local)
    _add_membership(
        auth_session_local, user_id=bystander.id, org_id=other_org.id, role="member"
    )
    link = _invite_as_super_admin(
        super_admin_client, org.id, "once@example.com"
    ).json()["set_password_link"]

    first = _set_password(link)
    assert first.status_code == 200, first.text
    reuse = _set_password(link, "another-pass-22")
    assert reuse.status_code == 400

    with auth_session_local() as db:
        invited = db.scalar(select(User).where(User.email == "once@example.com"))
        membership = db.scalar(
            select(OrgMembership).where(OrgMembership.user_id == invited.id)
        )
        other = db.get(User, bystander.id)
        assert invited.status == "active"
        assert membership.org_id == org.id
        assert other.password_hash == bystander.password_hash

    with TestClient(main.app) as fresh:
        _login(fresh, email="once@example.com", password="brand-new-pass-1")


def test_an_expired_link_is_refused(
    super_admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    link = _invite_as_super_admin(
        super_admin_client, org.id, "late@example.com"
    ).json()["set_password_link"]
    with auth_session_local() as db:
        invited = db.scalar(select(User).where(User.email == "late@example.com"))
        token = db.scalar(select(AuthToken).where(AuthToken.user_id == invited.id))
        token.expires_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
        db.commit()

    assert _set_password(link).status_code == 400


def test_resend_with_email_down_gives_a_super_admin_a_fresh_link_and_kills_the_old(
    super_admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    created = _invite_as_super_admin(
        super_admin_client, org.id, "again@example.com"
    ).json()

    response = super_admin_client.post(
        f"/api/admin/users/{created['id']}/resend-set-password"
    )

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["email_sent"] is False
    assert body["set_password_link"] != created["set_password_link"]
    assert body["set_password_expires_at"]
    assert _set_password(created["set_password_link"]).status_code == 400
    assert _set_password(body["set_password_link"]).status_code == 200


def test_a_revoked_link_stops_working(
    super_admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    created = _invite_as_super_admin(
        super_admin_client, org.id, "revoke@example.com"
    ).json()

    response = super_admin_client.post(
        f"/api/admin/users/{created['id']}/revoke-set-password"
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "revoked": 1}
    assert _set_password(created["set_password_link"]).status_code == 400


def test_org_admin_resend_with_email_down_gets_no_link(
    admin_client, auth_session_local, email_down
) -> None:
    created = admin_client.post(
        "/api/admin/users", json={"email": "orgmember@example.com", "role": "member"}
    ).json()

    response = admin_client.post(
        f"/api/admin/users/{created['id']}/resend-set-password"
    )

    assert response.status_code == 503
    assert "set-password?token=" not in response.text


def test_another_orgs_admin_cannot_resend_or_revoke(
    super_admin_client, admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    created = _invite_as_super_admin(
        super_admin_client, org.id, "tenant@example.com"
    ).json()

    for action in ("resend-set-password", "revoke-set-password"):
        response = admin_client.post(f"/api/admin/users/{created['id']}/{action}")
        assert response.status_code == 404, (action, response.text)
    # The org admin's attempts revoked nothing.
    assert _set_password(created["set_password_link"]).status_code == 200


def test_member_cannot_revoke(member_client, auth_session_local) -> None:
    target = _create_user(auth_session_local)
    response = member_client.post(f"/api/admin/users/{target.id}/revoke-set-password")
    assert response.status_code == 403


def test_the_link_is_never_logged_or_kept(
    super_admin_client, auth_session_local, email_down, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    org = _create_org(auth_session_local)
    created = _invite_as_super_admin(
        super_admin_client, org.id, "quiet@example.com"
    ).json()
    resent = super_admin_client.post(
        f"/api/admin/users/{created['id']}/resend-set-password"
    ).json()

    revoked = super_admin_client.post(
        f"/api/admin/users/{created['id']}/revoke-set-password"
    )
    assert revoked.status_code == 200

    # An org admin's failed resend issues (and revokes) a token nobody sees.
    with auth_session_local() as db:
        before = set(db.scalars(select(AuthToken.token_hash)).all())
    org_admin = _create_user(auth_session_local)
    _add_membership(
        auth_session_local, user_id=org_admin.id, org_id=org.id, role="admin"
    )
    with TestClient(main.app) as org_admin_client:
        _login(org_admin_client, email=org_admin.email)
        failed = org_admin_client.post(
            f"/api/admin/users/{created['id']}/resend-set-password"
        )
    assert failed.status_code == 503
    with auth_session_local() as db:
        assert set(db.scalars(select(AuthToken.token_hash)).all()) - before
    assert "set-password?token=" not in caplog.text

    for link in (created["set_password_link"], resent["set_password_link"]):
        assert _token_from_link(link) not in caplog.text


def test_the_default_build_keeps_no_copy_of_an_email(monkeypatch, mail_outbox) -> None:
    monkeypatch.delenv("EMAIL_OUTBOX")
    get_settings.cache_clear()
    try:
        assert get_settings().email_outbox is False
        email_service.send_email(
            to="x@example.com", subject="s", body_text="token=secret"
        )
        assert mail_outbox == []
    finally:
        monkeypatch.setenv("EMAIL_OUTBOX", "true")
        get_settings.cache_clear()


def test_the_link_ignores_a_spoofed_host_header(
    super_admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    response = super_admin_client.post(
        "/api/admin/users",
        json={"email": "host@example.com", "role": "member", "org_id": str(org.id)},
        headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["set_password_link"].startswith(
        "http://localhost:5173/set-password?token="
    )


def test_org_admin_resend_with_email_down_leaves_no_usable_token(
    admin_client, auth_session_local, email_down
) -> None:
    created = admin_client.post(
        "/api/admin/users", json={"email": "nolive@example.com", "role": "member"}
    ).json()
    assert (
        admin_client.post(
            f"/api/admin/users/{created['id']}/resend-set-password"
        ).status_code
        == 503
    )

    with auth_session_local() as db:
        tokens = db.scalars(
            select(AuthToken).where(AuthToken.user_id == uuid.UUID(created["id"]))
        ).all()
    assert len(tokens) == 2
    assert all(token.used_at is not None for token in tokens)


def test_revoking_with_no_live_link_is_a_quiet_200(
    super_admin_client, auth_session_local, email_down
) -> None:
    org = _create_org(auth_session_local)
    created = _invite_as_super_admin(
        super_admin_client, org.id, "twice@example.com"
    ).json()
    url = f"/api/admin/users/{created['id']}/revoke-set-password"

    assert super_admin_client.post(url).json() == {"ok": True, "revoked": 1}
    second = super_admin_client.post(url)
    assert second.status_code == 200
    assert second.json() == {"ok": True, "revoked": 0}


def test_revoke_needs_a_signed_in_admin(auth_session_local) -> None:
    target = _create_user(auth_session_local)
    with TestClient(main.app) as anonymous:
        response = anonymous.post(f"/api/admin/users/{target.id}/revoke-set-password")
    assert response.status_code in (401, 403)
