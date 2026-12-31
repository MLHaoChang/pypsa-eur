"""The shared shapes of a project (``services/shapes``), read only.

Mounted under /api/projects before the ``/{name}`` catch-all. The project is resolved and authorized by
``ProjectAccessDep``; only its directory and registry key are used.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Query

from routers.deps import AuthorizedProject, ProjectAccessDep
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


@router.get("/{name}/shapes/{kind}")
def get_project_shape(
    kind: str,
    offset: int = Query(0, ge=0),
    only: str | None = Query(None, alias="row", max_length=200),
    proj: AuthorizedProject = ProjectAccessDep,
):
    shape = kinds().get(kind)
    if shape is None:
        raise HTTPException(
            404,
            f"There is no such shape. The shapes are: {', '.join(sorted(kinds()))}.",
        )
    try:
        with (
            _one_read(proj.registry_key),
            open_or_saved(proj.registry_key, proj.directory) as source,
        ):
            body = shape.read(source, offset=offset, only=only)
            return {
                "shape": kind,
                "read_from": source.state,
                "solved": source.solved,
                "out_of_date": source.out_of_date,
                "cannot_be_read": sorted(source.problems),
                **body,
            }
    except ShapeUnavailable as exc:
        raise HTTPException(exc.status, str(exc)) from None
