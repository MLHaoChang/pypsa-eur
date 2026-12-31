"""The project's library region: which region's library values the project is offered
(``services/library_region_setting.py``; owner decision LIBRARY-REGION-1)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session as DBSession

from db.models import Project, User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import library_region_setting as setting

router = APIRouter()


class LibraryRegionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region: str = Field(..., min_length=1, max_length=32)


def _row(proj: AuthorizedProject, db: DBSession) -> Project:
    """The project's row: its folder is resolved from the row, never from the name in the path."""
    project = db.get(Project, uuid.UUID(proj.uuid))
    if project is None:
        raise HTTPException(status_code=404, detail=f"Project '{proj.name}' not found")
    return project


def _answer(row: Project) -> dict:
    return {**setting.resolve(row), "options": setting.options()}


@router.get("/{name}/library-region")
def get_library_region(
    proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)
):
    """The region of the project's site for the library: ``{region, option, label, source, fault,
    message, options}``. ``source`` is ``set`` or ``default`` (no setting stored: Europe, shown as not
    chosen yet). With a ``fault`` (``unreadable``, ``unknown_region``) ``region`` is null and ``message``
    says what to do. Read only."""
    return _answer(_row(proj, db))


@router.put("/{name}/library-region")
def put_library_region(
    body: LibraryRegionBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Set the region and return it as GET does. 422 ``unknown_library_region`` for a region the library
    does not have. The same region again writes nothing. Values already in the project are not changed."""
    from routers.projects import _check_project_lock

    _check_project_lock(
        db, SimpleNamespace(id=uuid.UUID(proj.uuid), name=proj.name), user
    )
    row = _row(proj, db)
    try:
        setting.put(row, body.region)
    except setting.UnknownLibraryRegion as exc:
        raise HTTPException(
            status_code=422,
            detail={"error_kind": "unknown_library_region", "message": str(exc)},
        ) from None
    return _answer(row)
