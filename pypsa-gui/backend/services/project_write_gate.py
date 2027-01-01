"""The read-only project viewer role, enforced on every HTTP write.

Project-viewer-role 01 (owner decision VIEWER-ROLE-1). A project member is an
editor or a viewer (`project_acl.project_role`). A viewer may open a project and
read everything in it; every write is refused with one kind,
``project_view_only``.

`check_project_write` is an app-level dependency (``main.app``), so it runs
before every handler. It denies by default: every POST/PUT/PATCH/DELETE route
has a row in `RULES` (`tests/test_viewer_role_gate.py` fails on a route with no
row and on a row whose route is gone), and a route the table does not know is
treated as a write to the active project.

A row is one of:

* ``write <target>``: refused for a viewer of the target project. The target
  is declared, never inferred (GK B R1):
  - ``path:<param>``: the project named by that path parameter. Ids nested
    under it (snapshot, report, study, upload, site) live in that project's
    own storage, so the path project is the one written.
  - ``active``: the caller's active project (the network routes and every
    route that names no project).
  - ``handler``: the project is named in the body or by a job id, which a
    dependency cannot see; the handler calls `require_writable` itself.
* ``allow <reason>``: may run for a viewer, with the reason written down.
* ``none <reason>``: writes no project (account, org and personal state, or a
  new project the caller creates).

A caller with no access to the target, or in another org, is never told
``project_view_only``: the gate passes them through and the handler's own 404
stands (GK B R2).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DBSession

from db.models import Project, User
from services import project_acl

logger = logging.getLogger(__name__)

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
KIND = "project_view_only"
MESSAGE = "You can view this project. Ask its owner for edit access."
REFUSAL = f"{KIND}: {MESSAGE}"  # a run's `error` when its requester lost edit access


def message(owner_email: str | None = None) -> str:
    """The refusal sentence, naming the owner when known (the GUI banner's words)."""
    return MESSAGE.replace("its owner", owner_email) if owner_email else MESSAGE


def refusal(owner_email: str | None = None) -> HTTPException:
    # The kind is spelled out: the tool-error manifest test derives kinds from literals.
    return HTTPException(
        403, {"error_kind": "project_view_only", "message": message(owner_email)}
    )


def require_writable(db: DBSession, user: User | None, project: Project | None) -> None:
    """Refuse `user` writing `project` when they only view it.

    No user (local mode), no project, or no access at all passes: the caller's
    own 401/404 decides those, so a stranger never learns the project exists.
    """
    if user is None or project is None:
        return
    if project_acl.project_role(db, user, project) == project_acl.VIEW:
        raise refusal(project_acl.owner_email(db, project))


def is_viewer(db: DBSession, user: User | None, project_uuid: str | None) -> bool:
    """True when `user` only views the project with id `project_uuid`."""
    import uuid

    if user is None or not project_uuid:
        return False
    project = db.get(Project, uuid.UUID(str(project_uuid)))
    return (
        project is not None
        and project_acl.project_role(db, user, project) == project_acl.VIEW
    )


class RequesterViewOnly(RuntimeError):
    """A run's requester may no longer write its project (project-viewer-role 02)."""

    code = KIND

    def __init__(self) -> None:
        super().__init__(REFUSAL)


def requester_may_not_write(user_id, project_id) -> bool:
    """True when the person who started a run may no longer write its project:
    they now only view it, their membership is gone, or their account is.

    Read fresh from the database each call, so a run asks again before each
    write: an editor made a viewer, or removed, mid-run gets nothing saved
    (project-viewer-role 02; GK B F3 on #1622: a lost membership fails closed
    like a demotion). A run with no recorded requester or project (local mode)
    is not judged here, nor is a deleted project.
    """
    import uuid

    if user_id is None or project_id is None:
        return False
    try:
        uid, pid = uuid.UUID(str(user_id)), uuid.UUID(str(project_id))
    except ValueError:
        return False
    from db import session as db_session

    try:
        db = db_session.SessionLocal()
        try:
            user, project = db.get(User, uid), db.get(Project, pid)
            if project is None:
                return False
            if user is None:
                return True
            return project_acl.project_role(db, user, project) != project_acl.EDIT
        finally:
            db.close()
    except Exception:  # noqa: BLE001 — a role that cannot be read refuses
        logger.exception("reading the role of %s on %s failed; refusing", uid, pid)
        return True


def check_requester(user_id, project_id) -> None:
    """Raise `RequesterViewOnly` when `requester_may_not_write` holds."""
    if requester_may_not_write(user_id, project_id):
        raise RequesterViewOnly()


@dataclass(frozen=True)
class Rule:
    kind: str  # "write" | "allow" | "none"
    detail: str  # write: the target; allow/none: the reason


def _parse(table: str) -> dict[tuple[str, str], Rule]:
    rules: dict[tuple[str, str], Rule] = {}
    for raw in table.strip().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        method, path, kind, detail = line.split(None, 3)
        key = (method, path)
        if key in rules:
            raise ValueError(f"route listed twice: {method} {path}")
        if kind not in {"write", "allow", "none"}:
            raise ValueError(f"unknown kind {kind} for {method} {path}")
        if kind == "write" and not re.fullmatch(r"active|handler|path:\w+", detail):
            raise ValueError(f"unknown write target {detail} for {method} {path}")
        rules[key] = Rule(kind, detail)
    return rules


from services._project_write_rules import TABLE  # noqa: E402  (data module)

RULES = _parse(TABLE)
_FAIL_CLOSED = Rule("write", "active")


@cache
def _full_paths(app) -> dict[int, tuple[tuple[str, re.Pattern], ...]]:
    """Map each route object to the full path(s) it is mounted at.

    Inside a dependency `request.scope["route"]` is the router's own APIRoute,
    whose `path` lacks the include prefix; FastAPI's effective route contexts
    carry the full path.
    """
    found: dict[int, list[tuple[str, re.Pattern]]] = {}

    def walk(routes):
        for route in routes:
            effective = getattr(route, "effective_route_contexts", None)
            if callable(effective):
                walk(effective())
                continue
            original = getattr(route, "original_route", route)
            path = getattr(route, "path", None)
            if path is None:
                continue
            pattern = re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")
            found.setdefault(id(original), []).append((path, pattern))

    walk(app.routes)
    return {k: tuple(v) for k, v in found.items()}


def route_path(request: Request) -> str | None:
    route = request.scope.get("route")
    if route is None:
        return None
    candidates = _full_paths(request.app).get(id(route), ())
    url_path = request.scope.get("path", "")
    for path, pattern in candidates:
        if pattern.match(url_path):
            return path
    return candidates[0][0] if candidates else getattr(route, "path", None)


def rule_for(method: str, path: str | None) -> Rule:
    """The route's row; a route the table does not know is a write to the active project."""
    return RULES.get((method, path), _FAIL_CLOSED)


def _path_projects(db: DBSession, user: User, value: str) -> list[Project]:
    """Every project `value` could name: by id and by exact name.

    Handlers resolve `{name}` either way (`resolve_project` with or without
    `name_only`); checking both means a viewer cannot reach a project through
    the reading the gate did not take.
    """
    from services import project_registry

    found = []
    for name_only in (False, True):
        project = project_registry.find_project(db, user, value, name_only=name_only)
        if project is not None and project not in found:
            found.append(project)
    return found


def _active_project(db: DBSession) -> Project | None:
    import uuid

    from services.pypsa_service import PyPSAService

    try:  # an unsaved (scratch) context has no project id: ValueError
        return db.get(
            Project, uuid.UUID(str(PyPSAService.get_active_context().project_uuid))
        )
    except ValueError:
        return None


@cache
def _handler_routes(app) -> dict:
    """Each route's handler with the (method, full path) pairs it serves."""
    found: dict = {}

    def walk(routes):
        for route in routes:
            effective = getattr(route, "effective_route_contexts", None)
            if callable(effective):
                walk(effective())
                continue
            endpoint = getattr(
                getattr(route, "original_route", route), "endpoint", None
            )
            methods = getattr(getattr(route, "original_route", route), "methods", None)
            for method in methods or ():
                found.setdefault(endpoint, set()).add((method, route.path))

    walk(app.routes)
    return found


def require_handler_write(
    app, db: DBSession, user: User | None, handler, arguments: Mapping[str, Any]
) -> None:
    """`require_project_write` for a route's handler called in this process.

    The rows of the handler's own route decide. A handler that serves no route
    counts as a write to the active project."""
    from routers.deps import AuthorizedProject

    # No route: the row of a route the table does not know (`rule_for`).
    for method, path in _handler_routes(app).get(handler, {("POST", None)}):
        rule = rule_for(method, path)
        if method not in WRITE_METHODS or rule.kind != "write":
            continue
        if rule.detail == "handler":
            continue  # it calls `require_writable` itself
        named = [v.uuid for v in arguments.values() if isinstance(v, AuthorizedProject)]
        value = arguments.get(rule.detail.partition(":")[2])
        if isinstance(value, str):
            named.append(value)
        if rule.detail == "active" or not named:
            projects = [_active_project(db)]
        else:
            projects = [p for v in named for p in _path_projects(db, user, v)]
        for project in projects:
            require_writable(db, user, project)


def require_project_write(request: Request, db: DBSession) -> None:
    """Refuse a viewer's write; `check_project_write` runs it before the handler."""
    method = request.method.upper()
    if method not in WRITE_METHODS:
        return
    rule = rule_for(method, route_path(request))
    if rule.kind != "write" or rule.detail == "handler":
        return
    from deps import ProjectLookupUnavailable, optional_user

    user = optional_user(request, db)
    if user is None:
        return
    try:
        if rule.detail == "active":
            projects = [p for p in [_active_project(db)] if p is not None]
        else:
            value = request.path_params.get(rule.detail.split(":", 1)[1])
            projects = _path_projects(db, user, str(value)) if value is not None else []
        for project in projects:
            require_writable(db, user, project)
    except SQLAlchemyError as exc:
        logger.exception("could not read the caller's role; refusing the write")
        raise ProjectLookupUnavailable from exc


def check_project_write(request: Request) -> None:
    """App-level dependency: `require_project_write` on a session of its own.

    It is closed before the route starts, also when the write is refused.
    """
    from db import session as db_session

    with db_session.SessionLocal() as db:
        require_project_write(request, db)


_CX137_MANIFEST_PROBE = {"error_kind": "cx137_manifest_probe"}
