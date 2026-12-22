"""HTTP for the planning → dynamics pipeline. Wrappers, and nothing else.

Increment 4, task 5. Every handler here does two things: resolve and authorize
the project, then call ONE function in `services/gridspine_service.py`. The
copilot's tools call those same functions directly (task 6), so parity between
the UI and the chatbot is structural — a handler that grew logic of its own
would immediately be a second implementation the chatbot does not have.

Authorization is `ProjectAccessDep`, the same dependency every other
project-scoped router uses: 404 (never 403) for both "no such project" and
"not yours", because a 403 would be an existence oracle across orgs. The row
is fetched after that check, never from client input.

    POST   /api/gridspine/projects                       create a study
    POST   /api/gridspine/{name}/dispatch-source         generate | a finished run | a solved project
    GET    /api/gridspine/{name}/config                  the study config as the next run uses it
    PUT    /api/gridspine/{name}/config                  change some of it (refused while a job is active)
    POST   /api/gridspine/{name}/run                     enqueue (returns the job)
    GET    /api/gridspine/{name}/status                  per-stage state
    GET    /api/gridspine/{name}/snapshots               ranked selection
    GET    /api/gridspine/{name}/ledger                  assumptions, as data
    PUT    /api/gridspine/{name}/templates/{unit}/{param} edit one value
    GET    /api/gridspine/{name}/bundles/{hour}          download a handoff bundle
    POST   /api/gridspine/{name}/readback/{hour}         upload PowerFactory results for that bundle
    GET    /api/gridspine/{name}/readback                what has been read back, per hour
    GET    /api/gridspine/{name}/figures/{hour}/{figure} one comparison as data

The run endpoint returns a solve-queue job: watching and aborting it are the
EXISTING `/api/simulation/queue` endpoints, which is the point of giving the
queue a job kind rather than inventing a second one here.
"""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DBSession
from starlette.concurrency import run_in_threadpool

from db.models import Project, User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import gridspine_service as gs
from services import project_registry
from services.upload_guard import UploadBudget

#: Cap for the two client TABLES together (one `UploadBudget` per request),
#: well below the process-wide 512 MB
#: that exists for a clustered `network.nc`. A year of hourly dispatch for 50
#: units is ~440k rows, around 20 MB of CSV, and an Excel workbook of the same
#: is smaller still — so 64 MB is generous for every legitimate file while taking
#: the worst case from two 512 MB buffers (~2 GB in flight once `b"".join`
#: doubles them) down to something a handful of parallel uploads cannot OOM.
TABLE_MAX_BYTES = 64 * 1024 * 1024

router = APIRouter()


class CreateStudy(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    config: dict | None = None


class DispatchSource(BaseModel):
    #: "generate" to solve the unit commitment, "from_dispatch" for a finished
    #: study directory, or "from_project" for the solved network of one of the
    #: caller's capacity-expansion projects (increment 5, D3).
    source: str = "generate"
    from_dispatch: str | None = None
    from_project: str | None = None

    def as_source(self):
        if self.from_project is not None or self.source == "from_project":
            return {"from_project": self.from_project}
        if self.from_dispatch is not None or self.source == "from_dispatch":
            return {"from_dispatch": self.from_dispatch}
        return "generate"


class ConfigPatch(BaseModel):
    """Any subset of the editable study config. `None` means "leave as is" for
    every field but `from_dispatch`, where it means "generate" — so that one
    is carried explicitly by `set_from_dispatch`."""
    hours: int | None = None
    k: int | None = None
    window: int | None = None
    overlap: int | None = None
    screen: bool | None = None
    n2_prune_threshold_pct: float | None = None
    from_dispatch: str | None = None
    set_from_dispatch: bool = False

    def as_patch(self) -> dict:
        patch = {
            key: getattr(self, key)
            for key in ("hours", "k", "window", "overlap", "screen", "n2_prune_threshold_pct")
            if getattr(self, key) is not None
        }
        if self.set_from_dispatch:
            patch["from_dispatch"] = self.from_dispatch
        return patch


class TemplateEdit(BaseModel):
    value: float
    source: str
    #: The spec's ledger provenance. A UI edit is `user`; the chat tool passes
    #: `chat` itself, and never reaches this endpoint.
    edited_by: str = "user"


def _row(proj: AuthorizedProject, db: DBSession) -> Project:
    """The authorized project's row. `proj` has already been ACL-checked."""
    project = db.get(Project, uuid.UUID(proj.uuid))
    if project is None:                      # deleted between the check and here
        raise HTTPException(status_code=404, detail=f"Project '{proj.name}' not found")
    return project


@router.post("/projects")
def create_study(
    body: CreateStudy,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    project_registry.require_user(user)
    return gs.create_study(db, user, body.name, config=body.config)


@router.post("/{name}/dispatch-source")
def set_dispatch_source(
    body: DispatchSource,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    return gs.set_dispatch_source(db, _row(proj, db), body.as_source(), user=user)


@router.get("/{name}/config")
def get_config(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    return gs.get_config(_row(proj, db), db=db)


@router.put("/{name}/config")
def update_config(
    body: ConfigPatch,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    # `db`/`user` are the service's authorization context for `from_dispatch`,
    # which names a directory; every other field in the patch is a scalar.
    return gs.update_config(_row(proj, db), body.as_patch(), db=db, user=user)


@router.post("/{name}/run")
def run_pipeline(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Enqueue the study. Watch or abort it at `/api/simulation/queue`."""
    return gs.run_pipeline(db, _row(proj, db), user=user)


@router.get("/{name}/status")
def get_stage_status(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    row = _row(proj, db)
    if gs.kind_of(row) != gs.PLANNING_DYNAMICS:
        # Expected state, not an error (route-noise issue 15): the service (chat tools) still refuses with 409.
        return {"status": "not_a_study", "project_kind": gs.kind_of(row)}
    return gs.get_stage_status(row)


@router.get("/{name}/snapshots")
def list_ranked_snapshots(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    return gs.list_ranked_snapshots(_row(proj, db))


@router.get("/{name}/ledger")
def get_assumption_ledger(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    return gs.get_assumption_ledger(_row(proj, db))


@router.put("/{name}/templates/{unit_id}/{param}")
def edit_template_param(
    unit_id: str,
    param: str,
    body: TemplateEdit,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    return gs.edit_template_param(
        _row(proj, db), unit_id, param, body.value, body.source, body.edited_by
    )


@router.get("/{name}/bundles/{hour}")
def export_handoff_bundle(
    hour: int,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """The bundle as a zip. The service writes it inside the project directory,
    so the response never streams a path assembled from client input."""
    path = gs.export_handoff_bundle(_row(proj, db), hour)
    # The client may read slowly; the answer holds no connection meanwhile.
    db.close()
    return FileResponse(path, media_type="application/zip", filename=path.name)


@router.post("/{name}/readback/{hour}")
async def upload_readback(
    hour: int,
    bus: UploadFile = File(...),
    branches: UploadFile | None = File(None),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """The engineer's PowerFactory export for hour `hour`'s bundle: the bus
    CSV is required, the branch CSV optional (spec stage 6). Both are read
    under ONE size cap, shared, so two files cannot buffer twice it."""
    budget = UploadBudget()
    bus_bytes = await budget.read(bus)
    branch_bytes = await budget.read(branches) if branches is not None else None
    # Off the event loop: the comparison parses the engineer's CSVs and reads the
    # bundle, and none of that is async. See the note on the external upload.
    return await run_in_threadpool(
        gs.upload_readback,
        _row(proj, db), hour, bus_bytes, bus.filename,
        branch_bytes, branches.filename if branches is not None else None,
    )


@router.post("/{name}/dispatch-source/external")
async def upload_external_dispatch(
    dispatch: UploadFile = File(...),
    loads: UploadFile | None = File(None),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """The client's OWN dispatch and demand tables as this study's source
    (increment 7). Two files, or one Excel workbook with `dispatch` and `loads`
    sheets — the producer decides and says so when the single file cannot carry
    both. Validated on arrival, so a 422 here means the engineer's file needs
    fixing before the study is worth queueing. Both are read under ONE
    `TABLE_MAX_BYTES` budget, shared, so the pair cannot buffer twice it.

    Under `/dispatch-source/` rather than `/uploads/` on purpose: the effect of
    this call is to SET the study's dispatch source, which is what
    `PUT /{name}/dispatch-source` does for the other three.
    """
    budget = UploadBudget(TABLE_MAX_BYTES)
    dispatch_bytes = await budget.read(dispatch)
    loads_bytes = await budget.read(loads) if loads is not None else None
    # Off the event loop. The service call loads case39 and hands the client's
    # bytes to pandas/openpyxl, all of it synchronous and all of it sized by the
    # CLIENT: a crafted workbook that costs minutes to parse would otherwise
    # block every other request this process is serving for that whole time.
    return await run_in_threadpool(
        gs.upload_external_dispatch,
        _row(proj, db), dispatch_bytes, dispatch.filename,
        loads_bytes, loads.filename if loads is not None else None,
    )


class CapacityRequest(BaseModel):
    """One AC connection-capacity search: a bus name and what connects there."""
    bus: str = Field(min_length=1, max_length=64)
    kind: Literal["load", "generation"]


@router.get("/{name}/capacity")
def get_capacity(
    bus: str | None = Query(None, max_length=64),
    kind: Literal["load", "generation"] | None = None,
    hour: int | None = Query(None, ge=0),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """Increment 9: the run's connection-capacity table (DC for every bus, plus
    any AC answers computed since), optionally narrowed by bus, kind and hour."""
    return gs.get_capacity(_row(proj, db), bus=bus, kind=kind, hour=hour)


@router.post("/{name}/capacity")
async def compute_capacity(
    body: CapacityRequest,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """The AC connection capacity at one bus, every selected hour. Seconds of
    CPU (an AC load flow and an N-1 batch per bisection step), so off the event
    loop, as the uploads are."""
    return await run_in_threadpool(gs.compute_capacity, _row(proj, db), body.bus, body.kind)


class FacilityRequest(BaseModel):
    """One facility for the connection-point assessment: a load plus an on-site
    unit (BESS or generator) at one bus."""
    bus: str = Field(min_length=1, max_length=64)
    load_mw: float = Field(ge=0, le=100_000)
    load_pf: float = Field(0.98, gt=0, le=1)
    onsite_mw: float = Field(0.0, ge=0, le=100_000)
    onsite_converter: bool = True
    profile: str = Field("eu_rfg_dcc_ce", min_length=1, max_length=64)


@router.get("/{name}/connection")
def get_connection(
    assessment_id: str | None = Query(None, max_length=64),
    hour: int | None = Query(None, ge=0),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """Increment 10: the stored connection-point assessments."""
    return gs.get_connection(_row(proj, db), assessment_id=assessment_id, hour=hour)


@router.post("/{name}/connection")
async def assess_connection(
    body: FacilityRequest,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """Assess one facility at every selected hour: several AC solves and an N-1
    batch per hour, so off the event loop."""
    return await run_in_threadpool(gs.assess_facility, _row(proj, db), body.model_dump())


@router.get("/{name}/readback")
def get_readback(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    return gs.get_readback(_row(proj, db))


@router.get("/{name}/figures/{hour}/{figure}")
def fetch_result_figure(
    hour: int,
    figure: str,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    return gs.fetch_result_figure(_row(proj, db), figure, hour)
