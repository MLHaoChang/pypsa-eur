# SPDX-License-Identifier: MIT
"""Mount under /api/projects when the write-gate and chat inventories are ready."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session as DBSession

from db.models import Project, User
from db.session import get_db
from deps import optional_user
from routers.projects import _enforce_project_lock
from services import project_edit_requests as requests
from services import project_registry

router = APIRouter()
Database = Annotated[DBSession, Depends(get_db)]
Caller = Annotated[User | None, Depends(optional_user)]


def _access(name: str, db: Database, user: Caller) -> tuple[User, Project]:
    actor = project_registry.require_user(user)
    return actor, project_registry.resolve_project(db, actor, name)


Access = Annotated[tuple[User, Project], Depends(_access)]


class AnswerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Literal["accept", "refuse"]


@router.get("/{name}/edit-request")
def get_my_edit_request(access: Access, db: Database) -> dict:
    return requests.mine(db, *access)


@router.post("/{name}/edit-request")
def ask_for_edit_permission(access: Access, db: Database) -> dict:
    return requests.ask(db, *access)


@router.get("/{name}/edit-requests")
def list_edit_requests(access: Access, db: Database) -> dict:
    return requests.open_requests(db, *access)


def _answer_target(
    request_id: str, access: Access, db: Database
) -> tuple[User, Project, uuid.UUID]:
    actor, project = access
    root = requests.manager_root(db, actor, project)
    try:
        uid = uuid.UUID(request_id)
    except ValueError as exc:
        raise HTTPException(404, "Request not found") from exc
    requests.request_in_root(db, root, uid)
    return actor, project, uid


@router.post("/{name}/edit-requests/{request_id}")
def answer_edit_request(
    body: AnswerBody,
    target: Annotated[tuple[User, Project, uuid.UUID], Depends(_answer_target)],
    db: Database,
) -> dict:
    actor, project, uid = target
    _enforce_project_lock(db, project, actor)
    return {"state": requests.answer(db, actor, project, uid, body.answer == "accept")}
