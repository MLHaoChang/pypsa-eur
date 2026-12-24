"""
The study chain's feedback loop as a durable task (DC 32 PR2): ``/api/projects/{name}/chain-feedback``.

Authorized like every project route (``ProjectAccessDep``: unknown and not-yours both read 404); the writes are
refused for a viewer by the app's write gate (``project_view_only``) and check the edit lock.

- ``POST``: start the run. Body ``{"inputs": {SizingInputs fields}, "max_rounds"?, "budget_s"?, "grid_code"?}``;
  the inputs are resolved on the project as the preference comparison resolves them. 202 with the queued job.
- ``GET``: the run's log, its job, round x of N and the elapsed time (``feedback_run.view``). A polled read: it
  never waits on the run's lock, and says so (``checked: false``) when it could not check the run's job.
- ``POST .../abort``: stop the run's job, queued or running.

Refusals carry an ``error_kind``: ``chain_feedback_running``, ``chain_feedback_project_busy``,
``chain_feedback_unsaved`` (409), ``chain_feedback_refused`` (422: the driver's settings or the inputs),
``chain_feedback_store`` (409: the study chain's stored entry cannot be read), ``chain_feedback_not_running``
(409, abort) and ``project_metadata_busy`` (409).
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session as DBSession

from db.models import Project, User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import project_meta, study_chain
from services.study_chain import feedback as F
from services.study_chain import feedback_run as FR

router = APIRouter()


class ChainFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inputs: dict = Field(default_factory=dict)
    max_rounds: Any = F.DEFAULT_ROUNDS
    budget_s: Any = None
    grid_code: str | None = Field(default=None, max_length=64)


def _row(db: DBSession, proj: AuthorizedProject) -> Project:
    row = db.get(Project, uuid.UUID(proj.uuid))
    if row is None:  # resolved a moment ago; gone since
        raise HTTPException(404, f"Project '{proj.name}' not found")
    return row


def _refuse(detail: dict, status: int):
    raise HTTPException(status, detail)


def _key(row: Project) -> str:
    from services import project_registry

    return project_registry.registry_key(row)


def _write_gate(db: DBSession, row: Project, user: User | None) -> None:
    from routers.projects import _check_project_lock

    _check_project_lock(db, row, user)


@router.get("/{name}/chain-feedback")
def get_chain_feedback(
    proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)
) -> dict:
    row = _row(db, proj)
    try:
        return FR.view(proj.directory, _key(row), wait=False)
    except study_chain.StudyChainStoreError as exc:
        _refuse({"error_kind": "chain_feedback_store", "message": str(exc)}, 409)
    except TimeoutError as exc:
        raise HTTPException(409, project_meta.busy_detail()) from exc


@router.post("/{name}/chain-feedback", status_code=202)
def start_chain_feedback(
    body: ChainFeedbackRequest,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    from services.adequacy.sizing_loop_runner import (
        SizingLoopRefusal,
        TransformerSizesRefusal,
    )
    from services.compare.intent_inputs import IntentInputsRefusal

    row = _row(db, proj)
    _write_gate(db, row, user)
    try:
        job = FR.start(
            row,
            project_dir=proj.directory,
            project_key=_key(row),
            request=body.inputs,
            max_rounds=body.max_rounds,
            budget_s=body.budget_s,
            grid_code=body.grid_code,
            user_id=user.id if user else None,
        )
    except FR.FeedbackRunError as exc:
        _refuse(exc.detail, exc.status)
    except F.FeedbackRefusal as exc:
        message = str(exc)[:300]  # it quotes the value sent
        _refuse({"error_kind": "chain_feedback_refused", "message": message}, 422)
    except (IntentInputsRefusal, TransformerSizesRefusal) as exc:
        _refuse({"error_kind": "chain_feedback_refused", "message": str(exc)}, 422)
    except study_chain.StudyChainStoreError as exc:
        _refuse({"error_kind": "chain_feedback_store", "message": str(exc)}, 409)
    except TimeoutError as exc:
        raise HTTPException(409, project_meta.busy_detail()) from exc
    except (SizingLoopRefusal, TypeError, ValueError, KeyError, OverflowError) as exc:
        _refuse(
            {
                "error_kind": "chain_feedback_refused",
                "message": f"The feedback loop cannot run: {exc}",
            },
            422,
        )
    return {"job": job}


@router.post("/{name}/chain-feedback/abort")
def abort_chain_feedback(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _row(db, proj)
    _write_gate(db, row, user)
    if not FR.abort(proj.directory, _key(row)):
        _refuse(
            {
                "error_kind": "chain_feedback_not_running",
                "message": "the chain feedback loop is not running",
            },
            409,
        )
    return {"stopping": True}
