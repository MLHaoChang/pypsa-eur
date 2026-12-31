# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The integrated design of a project (P0): ``GET /api/projects/{name}/integrated-design``.

The read is for everyone who may see the project. It gives the stored result in the words that the page, the report
and the assistant share (``services.integrated_design.words``), and whether it still fits the project. It writes
nothing, opens nothing and waits at most ``QUIET_WAIT_S`` for one that is being changed: it then reads "unknown", as
one that is not open does.

A stored file that is damaged is no error. The answer is then a fixed sentence, and the log has the kind of the
failure without anything from the file.

``GET /{name}/integrated-design/goal`` is the page where the goal is set, and ``POST /{name}/integrated-design/goal/check``
the same page with what the user changed on it. Neither stores anything: the answer has the body for
``PUT /simulation/solver_config``, which has the checks and locks of every other setting.

``POST /{name}/integrated-design/run`` starts a run as a job of the solve queue (202 with the body of the ``GET``),
``GET`` on the same path says where it is (``services.integrated_design.run.view``), and ``POST .../run/abort`` stops it.
``GET .../run/check`` says before a start whether it would be accepted, and everything that stops it or leaves its
answer open, with the place that puts it right (``services.integrated_design.run.can_run``).
A refusal has an ``error_kind``: ``integrated_design_busy``, ``_unsaved`` or ``_not_running`` (409), or
``integrated_design_refused`` (422: the project or its goal cannot be designed).

``GET /{name}/integrated-design/take`` lists what "Use this design" changes in the project, or says why it cannot
(``services.integrated_design.take``). The click is ``POST /api/network/integrated-design/take``: an edit of the open
network like any other, behind the same gates of ``main.py``, which also clears the results. It makes its own undo step.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import time
import traceback
import uuid

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session as DBSession

from db.models import Project, User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import (
    flow_service,
    project_meta,
    reliability_goal,
    study_chain,
)
from services.integrated_design import (
    contracts,
    goal,
    goal_page,
    input_values,
    inputs,
    run,
    store,
    take,
    words,
)
from services.network_read import ctx_read

logger = logging.getLogger(__name__)

router = APIRouter()
#: Mounted under ``/api/network``.
network_router = APIRouter()

#: A larger ``metadata.json`` is not read here. The stored result is at most ``store.MOST_BYTES`` of it.
MOST_FILE_BYTES = 20_000_000


def _now(ctx, directory) -> store.Now:
    """The project as it is now. A page sends its reads together and each holds the project's lock for a moment, so a
    busy project is read again for up to ``QUIET_WAIT_S``: "it cannot be checked" would stay on the page."""

    def read() -> store.Now:
        return dataclasses.replace(
            inputs.now(directory, ctx), inputs=input_values.now(ctx, directory)
        )

    deadline = time.monotonic() + study_chain.QUIET_WAIT_S
    since = study_chain.replacements(ctx)
    now = read()
    while (
        ctx is not None
        and inputs.was_busy(now)
        and study_chain._may_wait(ctx, deadline)
    ):
        time.sleep(study_chain._QUIET_POLL_S)
        if study_chain._quiet(ctx) is not None:
            now = read()
    # Another project state took its place meanwhile: what was read is of the old one.
    if ctx is not None and study_chain.superseded(ctx, since):
        return store.Now()
    return now


def stored_design(proj: AuthorizedProject, most_inputs: int = words.MOST_ROWS) -> dict:
    """The body of the read, for the report and the assistant too. ``most_inputs``: how many assumed inputs it lists."""
    try:
        path = project_meta.meta_path(proj.directory)
        if path.exists() and path.stat().st_size > MOST_FILE_BYTES:
            logger.warning("integrated design: the project's metadata is too large")
            return words.CANNOT_BE_READ
        ctx = study_chain._resident(proj.name, proj.registry_key)
        design = store.read(proj.directory, _now(ctx, proj.directory))
        since = take.note_of(ctx, proj.directory, design)
        out = words.view(design, most_inputs, since)
        # What cannot be written as JSON would fail after this function, where nothing catches it.
        json.dumps(out, allow_nan=False, ensure_ascii=False).encode()
        return out
    except Exception as exc:  # noqa: BLE001 - a stored file must never fail this read
        # The kind and the place, never the message: that of a failed read can hold a piece of the file.
        where = "".join(traceback.format_tb(exc.__traceback__))
        logger.error(
            "integrated design: cannot be read (%s)\n%s", type(exc).__name__, where
        )
        return words.CANNOT_BE_READ


@router.get("/{name}/integrated-design")
def get_integrated_design(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    return stored_design(proj)


_Typed = Annotated[str, StringConstraints(max_length=40)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GoalRowEdit(_Strict):
    on: bool | None = None
    value: _Typed | None = None
    confirmed: bool | None = None


class MakeUpEdit(_Strict):
    value: _Typed | None = None
    confirmed: bool | None = None


class GoalEdits(_Strict):
    """What the user changed on the goal page since it was read (``goal_page.Edits``)."""

    minimise: Literal[contracts.MINIMISE] | None = None
    rows: dict[str, GoalRowEdit] = Field(default_factory=dict, max_length=200)
    make_up: dict[str, MakeUpEdit] = Field(
        default_factory=dict, max_length=contracts.MAX_PRODUCTS
    )


NOT_OPEN = "The project is not open. Open it to see and set its goal."
SOLVING = "A solve is running. The goal can be read when it ends."


def _offer(proj: AuthorizedProject, template: dict | None, config: dict) -> goal.Offer:
    """What the site can be judged on, from its open network. 409 while that is not known: a page without the site's
    products would call the targets on them gone."""
    ctx = study_chain._resident(proj.name, proj.registry_key)
    if ctx is None:
        raise HTTPException(status_code=409, detail=NOT_OPEN)
    _no_solve(ctx)
    try:
        return ctx_read(ctx, lambda n: goal.offer_of(template, n, config))
    finally:
        # One that began during the read has changed the network under it, whatever came of the read.
        _no_solve(ctx)


def _no_solve(ctx) -> None:
    """409 while a solve runs: until it ends the network has its changes, such as loads that have grown already."""
    from routers.simulation import _solver_in_flight_ctx

    if _solver_in_flight_ctx(ctx):
        detail = {"code": "solver_in_flight", "error_kind": "solver_in_flight", "message": SOLVING}  # fmt: skip
        raise HTTPException(status_code=409, detail=detail)


def _goal_page(
    proj: AuthorizedProject, edits: goal_page.Edits = goal_page.Edits()
) -> dict:
    config = reliability_goal.stored_config(proj.directory) or {}
    template = flow_service.read_template(proj.directory)
    if template and not isinstance(template.get("pack_overrides") or {}, dict):
        template = {**template, "pack_overrides": None}
    periods, _ = goal_page.planning_years(config)
    return goal_page.view(
        config, template, _offer(proj, template, config), periods, edits
    )


@router.get("/{name}/integrated-design/goal")
def get_integrated_design_goal(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    return _goal_page(proj)


@router.post("/{name}/integrated-design/goal/check")
def check_integrated_design_goal(
    body: GoalEdits, proj: AuthorizedProject = ProjectAccessDep
) -> dict:
    rows = {k: goal_page.RowEdit(**x.model_dump()) for k, x in body.rows.items()}
    days = {k: goal_page.RowEdit(**x.model_dump()) for k, x in body.make_up.items()}
    return _goal_page(proj, goal_page.Edits(body.minimise, rows, days))


def _may_change(db: DBSession, proj: AuthorizedProject, user: User | None) -> Project:
    from routers.projects import _check_project_lock

    row = db.get(Project, uuid.UUID(proj.uuid))
    if row is None:  # found a moment ago, and gone since
        raise HTTPException(404, f"Project '{proj.name}' not found")
    _check_project_lock(db, row, user)
    return row


def _refused(kind: str, message: str) -> HTTPException:
    status = 422 if kind == run.REFUSED else 409
    return HTTPException(status, {"error_kind": kind, "message": message})


@router.get("/{name}/integrated-design/run")
def get_integrated_design_run(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    return run.view(proj.directory, proj.registry_key)


@router.get("/{name}/integrated-design/run/check")
def check_integrated_design_run(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    try:
        return run.can_run(
            proj.name, project_dir=proj.directory, project_key=proj.registry_key
        )
    except run.StartError as exc:
        raise _refused(exc.kind, str(exc)) from exc


@router.post("/{name}/integrated-design/run", status_code=202)
def start_integrated_design_run(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _may_change(db, proj, user)
    try:
        run.start(
            row,
            project_dir=proj.directory,
            project_key=proj.registry_key,
            user_id=user.id if user else None,
        )
    except run.StartError as exc:
        raise _refused(exc.kind, str(exc)) from exc
    return run.view(proj.directory, proj.registry_key)


@router.post("/{name}/integrated-design/run/abort")
def abort_integrated_design_run(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    _may_change(db, proj, user)
    if not run.abort(proj.directory, proj.registry_key):
        raise _refused(
            run.NOT_RUNNING,
            "No design is running for this project, or its result is being stored.",
        )
    return run.view(proj.directory, proj.registry_key)


def _no_job(project_key: str | None) -> None:
    """409 while a job of the project waits or runs: its result would be about the project as it was."""
    from services import solve_queue as sq

    for job in sq.solve_queue.list_jobs():
        if job.get("project_key") == project_key and job.get("status") in (run.QUEUED, run.RUNNING):  # fmt: skip
            raise _refused(run.BUSY, "A run of this project is waiting or under way. Use the design when it has ended.")  # fmt: skip


@router.get("/{name}/integrated-design/take")
def get_what_the_design_changes(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    ctx = study_chain._resident(proj.name, proj.registry_key)
    if ctx is None:
        raise HTTPException(status_code=409, detail="The project is not open. Open it to use its design.")  # fmt: skip
    _no_solve(ctx)
    try:
        return take.listed(ctx, proj.directory, lambda: _now(ctx, proj.directory))
    finally:
        _no_solve(ctx)


class TakeRequest(_Strict):
    """The project the user looks at, and the ``seen`` of the list they agreed to."""

    project: str = Field(max_length=500)
    seen: str = Field(max_length=200)


@network_router.post("/integrated-design/take")
def use_the_design(body: TakeRequest) -> dict:
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    if ctx.loaded_project != body.project or not ctx.storage_dir:
        raise _refused(run.BUSY, "Another project is open now. Go back to this one, and start again.")  # fmt: skip
    folder = ctx.storage_dir

    def idle() -> None:
        _no_solve(ctx)
        PyPSAService.refuse_if_study_running("use the design", swap=False)
        _no_job(ctx.registry_key)

    idle()
    try:
        return take.put(ctx, folder, lambda: _now(ctx, folder), body.seen, idle)
    except take.Refused as exc:
        said = "" if "othing was changed" in str(exc) else " Nothing was changed."
        raise _refused(run.REFUSED, f"{exc}{said}") from exc


class StoredUndoRequest(_Strict):
    """The project the user looks at."""

    project: str = Field(max_length=500)


@network_router.post("/integrated-design/undo")
def undo_the_taken_design(body: StoredUndoRequest) -> dict:
    """The one stored undo of a taken design: all of it, and only while nothing else has changed."""
    from services.integrated_design import taken
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    if ctx.loaded_project != body.project or not ctx.storage_dir:
        raise _refused(run.BUSY, "Another project is open now. Go back to this one, and start again.")  # fmt: skip

    def idle() -> None:
        _no_solve(ctx)
        PyPSAService.refuse_if_study_running("undo the design", swap=False)
        _no_job(ctx.registry_key)

    idle()
    try:
        units = taken.undo(ctx, ctx.storage_dir, idle)
    except take.Refused as exc:
        raise _refused(run.REFUSED, str(exc)) from exc
    return {
        "undone": True,
        "units": units,
        "note": "The solved results were cleared. Run again to have them.",
    }
