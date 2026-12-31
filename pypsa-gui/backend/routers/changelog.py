from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import require_user
from services import change_log_service, project_acl
from services.pypsa_service import PyPSAService

router = APIRouter()

# Used to select the entries; no reader of the answer needs them.
_STORED_ONLY = frozenset({"project_id", "user_id"})


def _scope(db: DBSession, user: User) -> tuple[str | None, str | None]:
    """The open project, or the caller's own draft when none is open. Both
    routes use it, so Clear empties what is shown. `(None, None)` holds no
    entries."""
    open_id = PyPSAService.get_active_context().project_uuid
    if open_id is None:
        return None, str(user.id)
    project_id = uuid.UUID(str(open_id))
    if project_id not in project_acl.accessible_project_ids(db, user, [project_id]):
        return None, None
    return str(project_id), None


@router.get("/")
def get_changelog(
    user: User = Depends(require_user),
    db: DBSession = Depends(get_db),
) -> list[dict]:
    """The change history of the open project, newest first."""
    entries = change_log_service.entries_for(*_scope(db, user))
    return [{k: v for k, v in e.items() if k not in _STORED_ONLY} for e in entries]


@router.delete("/", status_code=204)
def clear_changelog(
    user: User = Depends(require_user),
    db: DBSession = Depends(get_db),
) -> None:
    """Clear the change history of the open project. Its write rule is
    `write active` (`services/_project_write_rules.py`)."""
    change_log_service.clear_for(*_scope(db, user))
