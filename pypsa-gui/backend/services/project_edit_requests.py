# SPDX-License-Identifier: MIT
"""Private permission requests attached to a project's tree root."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from db.models import (
    OrgMembership,
    Project,
    ProjectEditRequest,
    ProjectMembership,
    User,
)
from services import project_acl, project_registry

COOLDOWN = timedelta(hours=24)
LIST_LIMIT = 200


def _now() -> datetime:
    return datetime.now(UTC)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _conflict(kind: str, message: str) -> HTTPException:
    return HTTPException(409, {"error_kind": kind, "message": message})


def manager_root(db: DBSession, actor: User, project: Project) -> Project:
    if not project_acl.can_manage_membership(db, actor, project):
        raise HTTPException(
            403, "You do not have permission to manage members on this project"
        )
    return project_acl.resolve_tree_root(db, project)


def _lock_root(db: DBSession, root_id: uuid.UUID) -> Project:
    # Take the same PostgreSQL row lock as set_root_members, before any request
    # or membership writes. SQLite serializes the conditional writes themselves.
    root = db.scalar(select(Project).where(Project.id == root_id).with_for_update())
    if root is None:
        raise HTTPException(404, "Project not found")
    return root


def _mine_row(db: DBSession, root: Project, user: User) -> ProjectEditRequest | None:
    return db.scalar(
        select(ProjectEditRequest)
        .where(
            ProjectEditRequest.project_id == root.id,
            ProjectEditRequest.user_id == user.id,
        )
        .execution_options(populate_existing=True)
    )


def mine(db: DBSession, user: User, project: Project) -> dict:
    if project_acl.project_role(db, user, project) is None:
        raise HTTPException(404, "Project not found")
    root = project_acl.resolve_tree_root(db, project)
    row = _mine_row(db, root, user)
    return {
        "project_id": root.id,
        "state": row.state if row else None,
        "asked_at": _utc(row.asked_at) if row else None,
        "decided_at": _utc(row.decided_at) if row else None,
        "owner_email": project_acl.owner_email(db, root),
    }


def ask(db: DBSession, user: User, project: Project) -> dict:
    root_id = project_acl.resolve_tree_root(db, project).id
    for _ in range(2):
        root = _lock_root(db, root_id)
        role = project_acl.project_role(db, user, project)
        if role is None:
            raise HTTPException(404, "Project not found")
        if role != project_acl.VIEW:
            raise _conflict("already_editor", "You can already edit this project.")

        row = _mine_row(db, root, user)
        now = _now()
        if row is not None and row.state == "open":
            date = f"{row.asked_at.day} {row.asked_at:%B}"
            raise _conflict(
                "already_open", f"You asked on {date}. The request is still open."
            )
        if row is not None and row.state == "refused":
            decided = _utc(row.decided_at)
            if decided is None or now < decided + COOLDOWN:
                raise _conflict(
                    "asked_recently",
                    "You can ask again 24 hours after the request was refused.",
                )

        values = dict(state="open", asked_at=now, decided_at=None, decided_by=None)
        if row is None:
            try:
                db.execute(
                    insert(ProjectEditRequest).values(
                        project_id=root.id, user_id=user.id, **values
                    )
                )
            except IntegrityError:
                # A parallel ask can win the unique insert. Read the winning
                # row in a fresh transaction so it gets the same already-open reply.
                db.rollback()
                continue
        else:
            changed = db.execute(
                update(ProjectEditRequest)
                .where(
                    ProjectEditRequest.id == row.id,
                    ProjectEditRequest.state == row.state,
                    ProjectEditRequest.decided_at == row.decided_at,
                )
                .values(**values)
            ).rowcount
            if not changed:
                db.rollback()
                continue
        db.commit()
        return mine(db, user, project)
    raise _conflict("already_answered", "The request changed. Read it again.")


def open_requests(db: DBSession, actor: User, project: Project) -> dict:
    root = manager_root(db, actor, project)
    request = ProjectEditRequest
    eligible = (
        select(request.id, User.email, request.asked_at)
        .join(User, User.id == request.user_id)
        .join(
            ProjectMembership,
            (ProjectMembership.user_id == User.id)
            & (ProjectMembership.project_id == root.id),
        )
        .join(
            OrgMembership,
            (OrgMembership.user_id == User.id) & (OrgMembership.org_id == root.org_id),
        )
        .where(
            request.project_id == root.id,
            request.state == "open",
            User.id != root.created_by,
            OrgMembership.role != "admin",
            or_(ProjectMembership.role != "editor", ProjectMembership.role.is_(None)),
        )
    )
    rows = db.execute(
        eligible.add_columns(func.count().over().label("all_requests"))
        .order_by(request.asked_at, request.id)
        .limit(LIST_LIMIT)
    ).all()
    return {
        "project_id": root.id,
        "total": rows[0].all_requests if rows else 0,
        "requests": [
            {"id": row.id, "email": row.email, "asked_at": _utc(row.asked_at)}
            for row in rows
        ],
    }


def request_in_root(
    db: DBSession, root: Project, request_id: uuid.UUID
) -> ProjectEditRequest:
    row = db.scalar(
        select(ProjectEditRequest)
        .where(
            ProjectEditRequest.id == request_id,
            ProjectEditRequest.project_id == root.id,
        )
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise HTTPException(404, "Request not found")
    return row


def answer(
    db: DBSession, actor: User, project: Project, request_id: uuid.UUID, accept: bool
) -> str:
    root_id = manager_root(db, actor, project).id
    state = "accepted" if accept else "refused"
    removed = False
    try:
        root = _lock_root(db, root_id)
        manager_root(db, actor, project)
        row = request_in_root(db, root, request_id)
        changed = db.execute(
            update(ProjectEditRequest)
            .where(ProjectEditRequest.id == row.id, ProjectEditRequest.state == "open")
            .values(state=state, decided_by=actor.id, decided_at=_now())
        ).rowcount
        if not changed:
            raise _conflict("already_answered", "This request was already answered.")
        if accept:
            membership = db.scalar(
                select(OrgMembership.id)
                .where(
                    OrgMembership.user_id == row.user_id,
                    OrgMembership.org_id == root.org_id,
                )
                .with_for_update()
            )
            removed = membership is None or not project_registry.make_editor(
                db, root, row.user_id
            )
            if removed:
                db.execute(
                    update(ProjectEditRequest)
                    .where(ProjectEditRequest.id == row.id)
                    .values(state="refused")
                )
        db.commit()
    except Exception:
        db.rollback()
        raise
    if removed:
        raise _conflict(
            "no_longer_member", "This person is no longer a member of this project."
        )
    return state
