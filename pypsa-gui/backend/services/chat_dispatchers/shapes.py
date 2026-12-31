"""
The dispatcher of the assistant's read of a project shape.

It calls the route function itself on the active project, resolved and authorized as the route's
``ProjectAccessDep`` does, so chat says what a page says. A read: nothing is written.
Schema: `harness/catalogue_tools/shapes.py`.
"""

from __future__ import annotations

from fastapi import HTTPException


def get_project_shape(shape: str, offset: int = 0, row: str | None = None) -> dict:
    from routers.shapes import get_project_shape as _h
    from services.chat_tools import _route
    from services.study_chain.chat_scope import active_project

    bad = (
        not isinstance(shape, str)
        or isinstance(offset, bool)
        or not isinstance(offset, int)
        or offset < 0
        or (row is not None and (not isinstance(row, str) or len(row) > 200))
    )
    if bad:
        raise HTTPException(
            422,
            detail={
                "error_kind": "invalid_tool_args",
                "message": "shape is a text, offset a count from 0, row a name.",
            },
        )
    return _route(_h, kind=shape, offset=offset, only=row, proj=active_project())


DISPATCHERS = {"get_project_shape": get_project_shape}
