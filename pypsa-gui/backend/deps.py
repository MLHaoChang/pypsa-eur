from __future__ import annotations

import logging

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session as DBSession

from db.models import Session as SessionRow, User
from db.session import get_db
from services.auth_service import resolve_session, resolve_session_row
from settings import get_settings

_MISSING = object()


def resolve_request_user(request: Request, db: DBSession) -> User | None:
    raw_token = request.cookies.get(get_settings().session_cookie_name)
    if not raw_token:
        return None
    return resolve_session(db, raw_token)


def resolve_request_session(request: Request, db: DBSession) -> SessionRow | None:
    """
    The caller's SESSION row, not just the user behind it.

    Step 0b puts `active_project_id` on the session, so the request path needs
    the row. Sessions are per sign-in, so two browsers logged in as the same
    user each keep their own active project — which is the behaviour a user
    expects from two windows, and the reason this keys on the session rather
    than the user.
    """
    raw_token = request.cookies.get(get_settings().session_cookie_name)
    if not raw_token:
        return None
    return resolve_session_row(db, raw_token)


# Signing out needs no project, so it works while projects cannot be looked up.
LOGOUT = ("POST", "/api/auth/logout")

PROJECT_LOOKUP_UNAVAILABLE = "project_lookup_unavailable"
_LOOKUP_REFUSED = (
    "Your project could not be looked up just now, so this request was not "
    "carried out. Try again in a moment."
)


class ProjectLookupUnavailable(Exception):
    """A signed-in request arrived without its project, or its write could not
    be checked. `main` answers it with `project_lookup_refusal`."""


def is_logout(request: Request) -> bool:
    return (request.method, request.url.path) == LOGOUT


def project_lookup_refusal() -> JSONResponse:
    """The fixed answer to a request whose project cannot be looked up."""
    return JSONResponse(
        status_code=503,
        content={"code": PROJECT_LOOKUP_UNAVAILABLE, "detail": _LOOKUP_REFUSED},
        headers={"Retry-After": "5"},
    )


def _require_binding(request: Request) -> None:
    """Refuse a signed-in request that has no project bound.

    Reads the binding itself: only that says whether the middleware's reached
    this task. The desktop app has no session and works on the process network.
    """
    import local_mode
    from services.pypsa_service import PyPSAService

    if (
        getattr(request.state, "auth_user", None) is not None
        and not local_mode.is_local_mode()
        and PyPSAService.get_request_context() is None
    ):
        raise ProjectLookupUnavailable


async def bind_active_project(
    request: Request,
    db: DBSession = Depends(get_db),
) -> None:
    """
    Bind this request to its SESSION's active project (Step 0b).

    Registered as an app-level dependency so it runs for every route without
    any of the ~110 project-less handlers changing. `PyPSAService._ensure_active`
    prefers the binding, so all 133 `get_network()` call sites follow it.

    The middleware in `main` binds the same project first, and the endpoint's
    task starts with a copy of that context, so its binding reaches the route.
    This one is the second line: a failure here is logged and the request goes
    on with the middleware's binding, and a signed-in request that has none is
    refused (`_require_binding`).

    ASYNC is load-bearing. FastAPI runs a SYNC dependency in a threadpool, so a
    `ContextVar.set()` inside one mutates a COPY of the context and is discarded
    when the worker returns. An async dependency runs in the request's own task,
    and the sync endpoint's own threadpool call then copies THAT context.

    The DB work inside is blocking, which is why this would normally be sync;
    the queries are two indexed lookups on SQLite/Postgres and the correctness
    requirement wins. Step 2's async rework is where that trade-off is revisited.

    A route without a session (the public paths) gets no binding, and neither
    does signing out.
    """
    if is_logout(request):
        return
    try:
        session = resolve_request_session(request, db)
        if session is not None:
            from services import active_project
            from services.pypsa_service import PyPSAService

            ctx, slot = active_project.resolve_for_session(db, session)
            PyPSAService.bind_request_context(ctx)
            PyPSAService.bind_request_slot(slot)
            PyPSAService.bind_request_scratch(active_project.scratch_key(session))
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception(
            "could not bind the session's active project"
        )
    _require_binding(request)


def current_session(
    request: Request,
    db: DBSession = Depends(get_db),
) -> SessionRow | None:
    """
    The caller's session row, attached to the REQUEST's DB session.

    Deliberately re-resolved rather than reusing the instance the middleware
    put on `request.state`: that one belongs to a `Session()` the middleware
    has already closed, so writing `active_project_id` through it would either
    raise DetachedInstanceError or commit on a connection the handler does not
    own. One indexed lookup on a hashed token is cheap; a half-attached ORM
    object is not.
    """
    return resolve_request_session(request, db)


def optional_user(
    request: Request,
    db: DBSession = Depends(get_db),
) -> User | None:
    cached_user = getattr(request.state, "auth_user", _MISSING)
    if cached_user is not _MISSING:
        return cached_user

    user = resolve_request_user(request, db)
    request.state.auth_user = user
    return user


def require_user(
    request: Request,
    db: DBSession = Depends(get_db),
) -> User:
    user = optional_user(request, db)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user
