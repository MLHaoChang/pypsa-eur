"""
Print cookies of a signed-in test user, making the user on the first call.

Only for an empty test database that `alembic upgrade head` has prepared.
A sign-in expires after a while: run this again when every answer is a 401.
"""

import uuid
from datetime import UTC, datetime

import security
from db.models import Organization, OrgMembership, User
from db.session import SessionLocal
from services.auth_service import create_session
from settings import get_settings

EMAIL = "bench@example.com"

with SessionLocal() as db:
    user = db.query(User).filter_by(email=EMAIL).one_or_none()
    if user is None:
        now = datetime.now(tz=UTC)
        org = Organization(id=uuid.uuid4(), name="bench", created_at=now)
        user = User(
            id=uuid.uuid4(),
            email=EMAIL,
            password_hash="x",
            status="active",
            is_super_admin=False,
            created_at=now,
        )
        db.add_all([org, user])
        db.flush()
        db.add(
            OrgMembership(id=uuid.uuid4(), user_id=user.id, org_id=org.id, role="admin")
        )
        db.commit()
    token, _ = create_session(db, user.id)
    names = get_settings()
    print(
        names.session_cookie_name,
        token,
        names.csrf_cookie_name,
        security.new_csrf_token(),
    )
