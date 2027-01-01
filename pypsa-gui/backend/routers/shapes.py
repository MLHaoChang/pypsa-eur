"""The shared shapes of a project (``services/shapes``), read only.

Mounted under /api/projects before the ``/{name}`` catch-all. The project is resolved and authorized by
``ProjectAccessDep``; only its directory and registry key are used.
"""

from __future__ import annotations

import gc
import threading
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session as DBSession

from db.models import Project, User
from db.session import get_db
from routers.deps import AuthorizedProject, ProjectAccessDep, optional_user
from services.shapes.common import name as shown_name
from services.shapes.source import ShapeUnavailable, kinds, open_or_saved

router = APIRouter()

# A large network takes seconds to read: one read per project and two in the process, the rest are refused.
_reading: set[str] = set()
_reading_lock = threading.Lock()


@contextmanager
def _one_read(key: str):
    with _reading_lock:
        if key in _reading or len(_reading) >= 2:
            raise ShapeUnavailable(
                409,
                "Another read of this kind is running. Try again when it has ended.",
            )
        _reading.add(key)
    try:
        yield
    finally:
        with _reading_lock:
            _reading.discard(key)


def _parent(db: DBSession, user: User | None, proj: AuthorizedProject):
    """The project this one was branched from, only when the caller may open it; else None, as if there were none."""
    from services import project_registry

    row = db.get(Project, uuid.UUID(proj.uuid))
    if row is None or row.parent_project_id is None:
        return None
    try:
        return project_registry.resolve_project(db, user, str(row.parent_project_id))
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        return None


def _compared(shape, proj: AuthorizedProject, parent, *, offset, only):
    """``(the branch's source, the body)``; the two projects are held one after the other, never both."""
    from services import project_registry

    with open_or_saved(proj.registry_key, proj.directory) as source:
        mine = shape.table(source, proj.directory) if parent is not None else None
    # Only what the answer's head reads is kept: the branch's network goes before the parent's is loaded.
    source = SimpleNamespace(
        state=source.state,
        solved=source.solved,
        out_of_date=source.out_of_date,
        problems=source.problems,
    )
    gc.collect()  # a PyPSA network holds itself in cycles
    if parent is None:
        return source, shape.cannot_compare(shape.NO_PARENT)
    directory = project_registry.project_dir(parent)
    try:
        with open_or_saved(project_registry.registry_key(parent), directory) as other:
            theirs = shape.table(other, directory)
    except ShapeUnavailable as exc:
        return source, shape.cannot_compare(f"The parent cannot be read: {exc}")
    body = shape.compare(mine, theirs, offset=offset, only=only)
    return source, {
        "parent": shown_name(parent.name),
        "parent_read_from": other.state,
        **body,
    }


def _answer(kind: str, source, body: dict) -> dict:
    return {
        "shape": kind,
        "read_from": source.state,
        "solved": source.solved,
        "out_of_date": source.out_of_date,
        "cannot_be_read": sorted(source.problems),
        **body,
    }


@router.get("/{name}/shapes/{kind}")
def get_project_shape(
    kind: str,
    offset: int = Query(0, ge=0),
    only: str | None = Query(None, alias="row", max_length=200),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    shape = kinds().get(kind)
    if shape is None:
        raise HTTPException(
            404,
            f"There is no such shape. The shapes are: {', '.join(sorted(kinds()))}.",
        )
    try:
        with _one_read(proj.registry_key):
            if getattr(shape, "NEEDS_PARENT", False):
                parent = _parent(db, user, proj)
                source, body = _compared(shape, proj, parent, offset=offset, only=only)
                return _answer(kind, source, body)
            with open_or_saved(proj.registry_key, proj.directory) as source:
                return _answer(
                    kind, source, shape.read(source, offset=offset, only=only)
                )
    except ShapeUnavailable as exc:
        raise HTTPException(exc.status, str(exc)) from None
