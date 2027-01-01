"""`/api/campus-electrical`: the campus electrical study of a hub project
(plan C6).

A wrapper layer like ``/api/gridspine``. Each handler resolves and
authorizes the project, checks the edit lock on a write, and calls one
function in ``services/campus_electrical_service.py``, the same functions
the copilot's tools call. Drafting and running parse a network and solve
load flows, which takes seconds of CPU, so they run off the event loop.

The asset library the investment step buys from (plan C9) is under
``/{name}/library``: ``GET``, ``PUT`` (validated by the engine's loader; 422
names the entry and field, 413 over 1 MB) and ``POST /library/reset``. The
rated current and price of its switchgear bays alone are under ``/{name}/switchgear-bays``.

The joint optimisation (plan C12, the MILP of C11) is a background job:
``POST /{name}/milp`` starts it with the run settings (202 with its record;
409 while a job runs for any project; the least-cost run is made first, in
the request, unless a fresh one with these settings exists), ``GET
/{name}/milp`` is its record (``null`` when none has run since the backend
started) and ``POST /{name}/milp/cancel`` asks it to stop, keeping its best
point (404 when none has run). Starting and cancelling check the edit lock.

``GET /{name}/owner-assets`` (part three D2) lists what the investment run
bought as the extra owner assets of the investment case, with the study's
``source_hash``, a ``stale`` flag and the run's ``study_method`` (the joint
optimisation when it is fresh with a choice of its own, else least cost; owner
decision 2026-10-12), and the needs that run could not meet (owner decision
2026-10-13): ``{assets, source_hash, stale, study_method, unresolved,
preliminary}``. Read only.

``GET /{name}/grid-readiness?profile=`` (DC grid readiness 02) is the
advisory grid-readiness scorecard (``services/adequacy/grid_readiness.py``).
``PUT /{name}/grid-readiness/limits/{item}`` sets the user's own limit (DC 03
slice 6, ``services/adequacy/grid_limits.py``): ``{value, source, note}`` for
``connection_ramp`` and ``oscillation``, ``{source, note}`` for
``fault_level``; 422 with an ``error_kind`` for a refused one. ``DELETE`` the
same path resets it to the template's value or the placeholder. Both check the
edit lock; neither writes ``eh_template.json``.

The project's own grid codes (plan C10) are under ``/{name}/grid-codes``,
wrapping ``services/campus_grid_code_service.py``:

* ``GET /grid-codes``: the shipped, published and draft profiles, the
  uploaded documents, and whether extraction is available;
* ``POST /grid-codes/documents`` (multipart ``file``, optional ``page_ranges``) and
  ``DELETE /grid-codes/documents/{document_id}``;
* ``POST /grid-codes/documents/{document_id}/extract``: the copilot's draft;
* ``POST /grid-codes/drafts``: a blank draft to fill in by hand;
* ``GET``, ``PUT`` and ``DELETE /grid-codes/drafts/{profile_id}``;
* ``POST /grid-codes/drafts/{profile_id}/confirm`` and ``.../publish``;
* ``GET`` and ``DELETE /grid-codes/published/{profile_id}``.

The upload is read under one ``UploadBudget`` of the PDF cap; parsing it and
the extraction (one API call, up to minutes) run off the event loop.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session as DBSession
from starlette.concurrency import run_in_threadpool

from db.models import Project, User
from db.session import get_db
from models.flex_archetypes import BackupMode
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import campus_bay_ratings
from services import campus_electrical_service as ce
from services import campus_grid_code_service as gc
from services import campus_judgment
from services import equipment_schedule
from services.http_filenames import content_disposition
from services.upload_guard import UploadBudget, read_capped

router = APIRouter()


class DraftRequest(BaseModel):
    overwrite: bool = False


class CampusText(BaseModel):
    yaml: str = Field(max_length=ce.MAX_CAMPUS_BYTES)


class BayRating(BaseModel):
    vn_kv: float
    #: None and values outside the range are refused by the service, in words.
    i_rated_a: float | None


class BayPrice(BaseModel):
    #: A switchgear entry of the library. The service refuses any other, and shortens a long one in its answer; a
    #: refusal of this model would repeat it in full.
    id: str
    price_eur: float | None


class BayRatings(BaseModel):
    levels: list[BayRating] = Field(default=[], max_length=50)
    prices: list[BayPrice] = Field(default=[], max_length=200)


class LibraryText(BaseModel):
    #: No ``max_length``: the service answers 413 over ``MAX_LIBRARY_BYTES``,
    #: where a model constraint would answer 422.
    yaml: str


class IslandPresetBody(BaseModel):
    #: A control preset name (gridspine's ``PRESETS``), or None to clear it;
    #: gridspine refuses an unknown name (422).
    preset: str | None = None


class IslandPatchBody(BaseModel):
    #: The fields to change, by name: ``{units?: {unit: {field: value}},
    #: requirements?: {field: value}}``; the service merges, checks and saves.
    patch: dict
    #: The ``revision`` the editor read (GET); a changed sidecar is a 409.
    base: str | None = None


class IslandConfigBody(BaseModel):
    #: The raw sidecar; gridspine's schema validates it in the service (422
    #: naming the field) and the service caps its size (413).
    config: dict
    #: The ``revision`` the editor read (GET); a changed sidecar is a 409, so a
    #: whole-config save cannot drop a change made since (optional, as on PATCH).
    base: str | None = None


class IslandStudyBody(BaseModel):
    scenarios: list[Literal["ups_bridged", "seamless", "planned"]] | None = Field(
        None, min_length=1, max_length=3)


class RunSettings(BaseModel):
    k: int = Field(ce.DEFAULTS["k"], ge=1, le=50)
    pf: float | None = Field(None, gt=0, le=1)
    #: None: the project's grid code when one is set, else the default (GRID-04). A named one is checked
    #: against a set grid code in ``campus_electrical_service._settings``.
    profile: str | None = Field(None, min_length=1, max_length=64)
    margin: float = Field(ce.DEFAULTS["margin"], ge=0, le=2)
    n_minus_1: bool = True
    #: Buy the electrical assets from the library after sizing (plan C9).
    invest: bool = True
    #: The grid operator pays the bay of the grid connection, so it is not bought or costed.
    pcc_switchgear_by_operator: bool = False
    #: Who moves the PCC transformer's on-load taps (plan C15): the campus, or
    #: the grid operator (they then stay at the campus file's position).
    pcc_tap_control: Literal["campus", "grid_operator"] = "campus"
    #: The share of its rated current a library cable may carry as laid, in the investment and the schedule.
    cable_derating: float = Field(ce.DEFAULTS["cable_derating"], gt=0, le=1)


class ExtractRequest(BaseModel):
    #: The draft's id; omitted, one is derived from the document's hash.
    profile_id: str | None = Field(None, min_length=1, max_length=64)
    overwrite: bool = False


class NewDraft(BaseModel):
    profile_id: str = Field(min_length=1, max_length=64)
    title: str | None = Field(None, max_length=200)
    overwrite: bool = False


class ProfileText(BaseModel):
    yaml: str = Field(max_length=gc.MAX_PROFILE_BYTES)


class ConfirmLimit(BaseModel):
    #: ``voltage_bands[i]``, ``q_range_demand``, ``rvc_limit_pct`` or ``campus_voltage``.
    limit: str = Field(min_length=1, max_length=64)


class Publish(BaseModel):
    allow_unconfirmed: bool = False


def _row(proj: AuthorizedProject, db: DBSession) -> Project:
    project = db.get(Project, uuid.UUID(proj.uuid))
    if project is None:
        raise HTTPException(status_code=404, detail=f"Project '{proj.name}' not found")
    return project


def _check_lock(proj: AuthorizedProject, db: DBSession, user: User | None) -> None:
    from routers.projects import _check_project_lock

    try:
        target = SimpleNamespace(id=uuid.UUID(proj.uuid), name=proj.name)
    except (TypeError, ValueError):
        return
    _check_project_lock(db, target, user)


@router.get("/{name}")
def get_state(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The campus file, the grid-code profiles, the last settings and results."""
    return ce.get_state(_row(proj, db))


@router.post("/{name}/draft")
async def draft(
    body: DraftRequest,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Draft the campus file from the project's solved network."""
    _check_lock(proj, db, user)
    return await run_in_threadpool(ce.draft, _row(proj, db), body.overwrite)


@router.put("/{name}/campus")
def save_campus(
    body: CampusText,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Save the user's campus file, validated by building it."""
    _check_lock(proj, db, user)
    return ce.save_campus(_row(proj, db), body.yaml)


@router.post("/{name}/run", status_code=202)
async def run(
    body: RunSettings,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Queue the study (prepare, rank and size the campus at its critical
    hours, then buy the electrical assets from the library unless ``invest``
    is false) as a solve-queue job of kind ``campus``, and answer the job. It
    runs for minutes: follow it in ``GET /{name}`` (``run_job``, with its
    stage) or the solve queue, and abort it there."""
    _check_lock(proj, db, user)
    return await run_in_threadpool(ce.enqueue_run, _row(proj, db), body.model_dump(), user)


# ── the joint optimisation (MILP) as a background job (plan C12) ────────────

@router.post("/{name}/milp", status_code=202)
async def start_milp(
    body: RunSettings,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Start the joint optimisation (MILP, minutes) with these run settings;
    poll ``GET /{name}/milp``."""
    _check_lock(proj, db, user)
    return await run_in_threadpool(ce.start_milp_job, _row(proj, db), body.model_dump())


@router.get("/{name}/milp")
def milp_status(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The job's record: state, iteration, best cost against the least-cost one."""
    return ce.milp_job_status(_row(proj, db))


@router.post("/{name}/milp/cancel")
def cancel_milp(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Ask the running job to stop; it keeps the least-cost choice."""
    _check_lock(proj, db, user)
    return ce.cancel_milp_job(_row(proj, db))


# ── the grid-readiness scorecard (DC grid readiness 02) ─────────────────────

@router.get("/{name}/grid-readiness")
async def get_grid_readiness(profile: str | None = None, proj: AuthorizedProject = ProjectAccessDep,
                             db: DBSession = Depends(get_db)):
    """The project's grid-readiness scorecard against grid-code ``profile``
    (default: the project's grid code, ``grid_code_setting.resolve``):
    rows ``{id, requirement, limit, unit, source, project_value, verdict,
    assumed, note, section, target}``, and ``network`` (``live``, ``saved`` or
    ``out_of_date``). Advisory and read only: it scores a copy of the loaded
    network (unsaved edits included), or the saved netCDF when the project is
    not loaded or a run holds it (DC walkthrough 04), off the event loop. 422
    for an unknown profile."""
    from services.adequacy.grid_readiness import grid_readiness_for

    return await run_in_threadpool(grid_readiness_for, _row(proj, db), profile)


# ── the project's grid code (owner decision GRID-04) ────────────────────────

class GridCodeBody(BaseModel):
    profile: str = Field(..., min_length=1, max_length=64)


@router.get("/{name}/grid-code-setting")
def get_grid_code(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The grid code the project is held to, as every reader resolves it:
    ``{id, title, source, missing, process, trgc}``. ``source`` is ``set``
    (the project's setting), ``last_run`` (the campus study's last run) or
    ``default``; ``missing`` when the stored id no longer loads; ``trgc`` when
    the profile puts the SAGC/TRGC submission chain in force. Read only: it
    writes nothing. 409 for a project that is not a hub."""
    from services import grid_code_setting

    row = _row(proj, db)
    ce.require_capacity_expansion(row)
    return grid_code_setting.resolve(row)


@router.put("/{name}/grid-code-setting")
def put_grid_code(
    body: GridCodeBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Set the project's grid code to ``profile`` (a shipped or published
    profile id) and return it resolved, as GET does. 422
    ``unknown_grid_code_profile`` for any other id. The same id again writes
    nothing. A campus study held to another profile reads as changed since
    its run (``grid_code_changed``)."""
    from services import grid_code_setting

    _check_lock(proj, db, user)
    row = _row(proj, db)
    ce.require_capacity_expansion(row)
    try:
        return grid_code_setting.put(row, body.profile)
    except grid_code_setting.UnknownProfile as exc:
        raise HTTPException(status_code=422, detail={"error_kind": "unknown_grid_code_profile", "message": str(exc)})


class LimitBody(BaseModel):
    model_config = {"extra": "forbid"}

    value: float | None = None
    #: Optional here so a missing source is the service's 422 with its error_kind.
    source: str | None = None
    note: str = ""


def _limit_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail={"error_kind": exc.kind, "message": exc.message})


@router.put("/{name}/grid-readiness/limits/{item}")
def put_grid_readiness_limit(
    item: str,
    body: LimitBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Set the user's own grid-readiness limit ``item``; returns the stored
    entry ``{value, source, note, set_by, set_at, default}``."""
    from services import project_registry
    from services.adequacy import grid_limits

    _check_lock(proj, db, user)
    try:
        return grid_limits.set_limit(project_registry.project_dir(_row(proj, db)), item,
                                     value=body.value, source=body.source, note=body.note,
                                     set_by=getattr(user, "email", None))
    except grid_limits.LimitError as exc:
        raise _limit_error(exc) from exc


@router.delete("/{name}/grid-readiness/limits/{item}")
def delete_grid_readiness_limit(
    item: str,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Reset ``item`` to the template's value or the generic placeholder."""
    from services import project_registry
    from services.adequacy import grid_limits

    _check_lock(proj, db, user)
    try:
        cleared = grid_limits.clear_limit(project_registry.project_dir(_row(proj, db)), item)
    except grid_limits.LimitError as exc:
        raise _limit_error(exc) from exc
    return {"item": item, "cleared": cleared}


# ── the data-centre backup (DC grid readiness 03) ───────────────────────────

class DcBackupAssessBody(BaseModel):
    model_config = {"extra": "forbid"}

    #: None assesses the stored mode; a mode here is a what-if, never stored.
    mode: BackupMode | None = None


def _dc_backup_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail={
        "error_kind": "dc_backup_invalid", "message": str(exc), "field": exc.field})


def _eh_templates():
    from routers.projects import _eh_templates_module

    tpl = _eh_templates_module()
    if tpl is None:
        raise HTTPException(status_code=503, detail="the Energy Hub templates are not shipped")
    return tpl


@router.put("/{name}/dc-backup")
def save_dc_backup(
    body: dict = Body(...),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Store the data-centre project's backup setting (``mode`` genset, bess
    or hybrid, and the BESS assumptions) after the create body's checks;
    returns the stored backup. Writes ``eh_template.json`` only: the saved
    network and the investment case are untouched. 422 ``dc_backup_invalid``
    for a refused setting or a project that is not a data centre."""
    from services import project_registry
    from services.adequacy import dc_backup

    _check_lock(proj, db, user)
    try:
        return dc_backup.save_backup(project_registry.project_dir(_row(proj, db)),
                                     _eh_templates(), body)
    except dc_backup.DcBackupError as exc:
        raise _dc_backup_error(exc) from exc
    except dc_backup.DcBackupBusy as exc:
        # Retryable: another marker write or an undo holds the lock
        # (UM10-UNDO-1). Nothing was stored.
        raise HTTPException(status_code=409, detail={
            "error_kind": "dc_backup_busy", "message": str(exc)}) from exc


@router.put("/{name}/dc-load")
def save_dc_load(
    body: dict = Body(...),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Change a data-centre project's IT load (``phases``: each phase's
    ``it_mw``, the COD dates fixed; te 20), PUE at design, critical share,
    backup mode (``backup.mode``) or power ``architecture`` after creation
    (te 04), or the cooling plant (DC 13): ``cooling`` null turns the plant
    off (with every phase's override), an object replaces the spec-level block
    whole (a field it leaves out takes its default, marked assumed in the
    ledger), and ``phases[i].cooling`` does the same for one phase. ``layout``
    (DC 14) null removes the deployment-unit layout and an object replaces it
    whole; it moves the marker only, never the network (no undo step). The merged
    spec passes the create body's checks over every phase; an IT load, PUE,
    critical-share or cooling-plant change rewrites the IT and cooling series
    and the plant on the open project's network
    (one undo step), and the stored spec, envelope and ledger follow, all or
    nothing. ``overwrite_series`` replaces a series the user edited (else 409
    ``dc_series_edited``). The gas and fuel-cell candidates (DC COH 12b:
    ``ccgt_candidate``, ``scgt_candidate``, ``fuel_cell_candidate``) move each
    changed unit's generators, ledger rows and finance settings together, in
    one undo step.
    422 ``dc_load_invalid`` names the field; 409
    ``project_not_open`` / ``study_running`` / ``dc_load_busy`` /
    ``dc_range_shortened`` (the snapshots leave out steps of the stored load) /
    ``dc_candidate_pack``; 500 ``dc_load_write_failed`` after a full rollback."""
    from services import dirty_state, project_registry
    from services.dc_candidates import KEYS as CANDIDATE_KEYS
    from services.dc_load_update import (
        SERIES_KEYS,
        WORKLOAD_KEYS,
        DcLoadUpdateError,
        update_dc_load,
    )
    from services.dispatch_status import clear_dispatch
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService
    from services.undo_service import pop as pop_undo

    _check_lock(proj, db, user)
    patch = dict(body)
    overwrite = bool(patch.pop("overwrite_series", False))
    # Before any write: a live study reads the network this edits.
    row = _row(proj, db)
    own = PyPSAService.get_context(project_registry.registry_key(row))
    if own is not None:
        PyPSAService.refuse_if_study_running("change the data-centre load", ctx=own)
    PyPSAService.refuse_if_study_running("change the data-centre load")
    ctx = PyPSAService.get_active_context()
    # Only the project open in the foreground: an unsaved draft or another
    # project's network is never rewritten by a PUT naming this one.
    resident = ctx.loaded_project == proj.name and ctx.network is not None
    project_dir = project_registry.project_dir(row)
    pushed = False

    try:
        with PyPSAService.get_lock():
            if resident and any(k in patch for k in (*SERIES_KEYS, *CANDIDATE_KEYS)):
                # The series are rewritten: one undo step. A marker-only edit
                # (backup mode, architecture) is not on the stack, as dc-backup.
                push_undo_snapshot()
                pushed = True
            try:
                out = update_dc_load(
                    project_dir,
                    _eh_templates(),
                    patch,
                    ctx.network if resident else None,
                    overwrite_series=overwrite,
                    solver_state=ctx.solver_state if resident else None,
                )
            except Exception:
                # Any failure after the push (a refusal, a busy marker, a
                # failed write) leaves the undo depth as it was (GK A F1).
                if pushed:
                    pop_undo()
                raise
            if out["series_changed"]:
                clear_dispatch(ctx.network)
                dirty_state.bump_inputs(ctx)
                dirty_state.bump_revision(ctx)
                dirty_state.mark_dirty(ctx)
            elif (
                resident
                and out.get("spec_changed")
                and any(k in patch for k in WORKLOAD_KEYS)
            ):
                # DC COH 05a: a workload or ambient change moves the input
                # fingerprint even when it left both series as they were.
                dirty_state.bump_inputs(ctx)
                dirty_state.mark_dirty(ctx)
            if pushed and not out["series_changed"]:
                pop_undo()  # same values: nothing changed, no step
            return out
    except DcLoadUpdateError as exc:
        status = (
            409
            if exc.kind
            in (
                "project_not_open",
                "dc_series_edited",
                "dc_range_shortened",
                "dc_candidate_pack",
            )
            else 422
        )
        raise HTTPException(
            status_code=status,
            detail={"error_kind": exc.kind, "message": str(exc), "field": exc.field},
        ) from exc
    except TimeoutError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "dc_load_busy",
                "message": "the project's template metadata is busy; try again",
            },
        ) from exc
    except OSError as exc:  # after update_dc_load's rollback (GK B (99) 7)
        raise HTTPException(
            status_code=500,
            detail={
                "error_kind": "dc_load_write_failed",
                "message": "The change could not be saved: the project's files could "
                "not be written. Nothing changed; try again.",
            },
        ) from exc


@router.get("/{name}/dc-load")
def get_dc_load(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The data-centre load inputs with their source and unit (DC COH 05a): IT
    per phase, workload kind and mix, critical share (a fraction, with its %
    for display), PUE at design and the three ambient fields. Each carries
    ``source``: ``template default`` or ``user``; with the cooling plant on,
    PUE reads ``cooling plant (derived)``. Read only. 422 ``dc_load_invalid``
    for a project that is not a data centre with a load spec."""
    from services import project_registry
    from services.adequacy.dc_backup import DcBackupError
    from services.adequacy.eh_report import EH_REPORT_STORE_KEY
    from services.dc_load_inputs import read_inputs
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    net = ctx.network if ctx.loaded_project == proj.name else None
    tpl = _eh_templates()  # slow to build: not under the lock, or other reads are refused as busy
    try:
        with PyPSAService.get_lock():
            return read_inputs(
                project_registry.project_dir(_row(proj, db)),
                tpl,
                net,
                studied=net is not None and bool(ctx.solver_state.get(EH_REPORT_STORE_KEY)),
            )
    except DcBackupError as exc:
        raise HTTPException(status_code=422, detail={
            "error_kind": "dc_load_invalid", "message": str(exc), "field": exc.field}) from exc


@router.get("/{name}/dc-cooling-plant")
def get_dc_cooling_plant(proj: AuthorizedProject = ProjectAccessDep):
    """The data-centre cooling plant's outputs (DC 13) on the project open in
    the foreground: ``{"plant": null}`` with the plant off; else ``plant``
    (``dc_cooling_plant.outputs``: hourly PUE, null in hours without IT load,
    and per period PUE, water, WUE, chiller size and assumed fields, with
    each period's cooling ``type`` and ``water_modelled``), ``basis``
    (``solved`` or unsolved), ``run_state`` and ``cooling_plant_note``. Read
    only. 409 ``project_not_open`` when the project is not the one open."""
    from services import dc_cooling_plant
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    if ctx.loaded_project != proj.name or ctx.network is None:
        raise HTTPException(
            status_code=409,
            detail={
                "error_kind": "project_not_open",
                "message": "dc_load: open the project to read its cooling plant",
                "field": None,
            },
        )
    with PyPSAService.get_lock():
        return dc_cooling_plant.view(ctx.network, ctx)


@router.post("/{name}/dc-backup/assess")
async def assess_dc_backup(
    body: DcBackupAssessBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Size the backup in ``mode`` (default: the stored one), prove it over
    the outage window and price it against the genset fleet: ``{sizing,
    window, proof, cost_delta, ...}``. Read only: solves run on a private
    copy of the saved network. Lock-checked as the island study is."""
    from services import project_registry
    from services.adequacy import dc_backup

    _check_lock(proj, db, user)
    project_dir = project_registry.project_dir(_row(proj, db))
    tpl = _eh_templates()
    try:
        return await run_in_threadpool(dc_backup.assess_project, project_dir, tpl, body.mode)
    except dc_backup.DcBackupError as exc:
        raise _dc_backup_error(exc) from exc
    except dc_backup.DcBackupBusy as exc:
        raise HTTPException(status_code=409, detail={
            "error_kind": "dc_backup_busy", "message": str(exc)}) from exc


class DcArchitectureCompareBody(BaseModel):
    """The power-architecture screen's one input (DC 05): the price per MWh of
    facility energy. None reads the project's tariff energy component."""

    model_config = ConfigDict(extra="forbid")
    energy_price_per_mwh: float | None = None


@router.post("/{name}/dc-architecture/compare")
async def compare_dc_architecture(
    body: DcArchitectureCompareBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Screen the four power architectures (AC, MV UPS, 800 VDC, SST) against
    the project's own on the saved network: energy, effective PUE, peak within
    the import limit, capex and the NPV delta at the range ends, and the grid
    services each can offer with the scorecard's verdicts. No solve; writes
    nothing. 422 with a ``dc_architecture_*`` error kind for each refusal."""
    from services import dc_architecture, project_registry

    _check_lock(proj, db, user)
    project_dir = project_registry.project_dir(_row(proj, db))
    tpl = _eh_templates()
    try:
        return await run_in_threadpool(dc_architecture.compare_project, project_dir, tpl,
                                       energy_price_per_mwh=body.energy_price_per_mwh)
    except dc_architecture.DcArchitectureError as exc:
        raise HTTPException(status_code=422, detail={
            "error_kind": exc.kind, "message": str(exc), "field": exc.field}) from exc


# ── the PSS/E hand-off bundles of the latest run (grid-compliance 23) ───────

@router.get("/{name}/psse")
def list_psse_bundles(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The latest campus run's PSS/E bundles, and whether the run is stale."""
    return ce.psse_bundles(_row(proj, db))


@router.get("/{name}/psse/{bundle}/download")
def download_psse_bundle(bundle: str, proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """One bundle as a zip. The name must be in the listing, so no path
    assembled from client input is opened; a bundle of a stale run is served
    with ``X-Run-Stale: true``."""
    data, stale = ce.psse_bundle_zip(_row(proj, db), bundle)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": content_disposition(f"{bundle}.zip"),
                             "X-Run-Stale": "true" if stale else "false"})


# ── the pack read-back judgment of the latest run (grid-compliance 22) ──────

@router.post("/{name}/psse/{bundle}/emt/results")
async def upload_pack_results(
    bundle: str,
    files: list[UploadFile] = File(...),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """The engineer's EMT results for one bundle's pack (``<case id>.csv``,
    ``.inf``, ``.out`` or ``_NN.out``, and a case's ``.status.txt`` poll log): saved into the pack, then the pack is
    judged against the run (GC-07 read-back). All files share one size cap."""
    _check_lock(proj, db, user)
    if len(files) > campus_judgment.MAX_RESULT_FILES:
        raise HTTPException(status_code=413, detail={
            "error_kind": "campus_results_too_many",
            "message": f"at most {campus_judgment.MAX_RESULT_FILES} result files per upload"})
    got, used = [], 0
    for f in files:  # each file under its own cap and all of them under the total, refused while reading
        per_file = campus_judgment.MAX_RESULT_FILE_BYTES
        left = campus_judgment.MAX_RESULT_BYTES - used
        try:
            data = await read_capped(f, min(per_file, left))
        except HTTPException as exc:
            if exc.status_code != 413:
                raise
            if per_file <= left:
                raise HTTPException(status_code=413, detail={
                    "error_kind": "campus_result_too_large",
                    "message": f"{f.filename} exceeds {per_file // (1024 * 1024)} MB"}) from exc
            raise HTTPException(status_code=413, detail={
                "error_kind": "campus_results_too_large",
                "message": f"the result files exceed {campus_judgment.MAX_RESULT_BYTES // (1024 * 1024)} MB together",
            }) from exc
        used += len(data)
        got.append((f.filename or "", data))
    return await run_in_threadpool(campus_judgment.add_results, _row(proj, db), bundle, got)


@router.post("/{name}/psse/{bundle}/emt/judge")
async def judge_pack(bundle: str, proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db),
                     user: User | None = Depends(optional_user)):
    """Judge one bundle's pack again on the results it holds; replaces the stored judgment."""
    _check_lock(proj, db, user)
    return await run_in_threadpool(campus_judgment.judge, _row(proj, db), bundle)


@router.get("/{name}/judgment")
def get_pack_judgment(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The latest run's stored pack judgment, as the read-back wrote it, with its status counts."""
    return campus_judgment.get_judgment(_row(proj, db))


# ── the PowerFactory (DGS) hand-off (grid-compliance 09, item 6) ──

@router.get("/{name}/powerfactory")
def list_powerfactory_bundles(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The latest campus run's PowerFactory (DGS) bundles, and whether the run is stale."""
    return ce.powerfactory_bundles(_row(proj, db))


@router.get("/{name}/powerfactory/{bundle}/download")
def download_powerfactory_bundle(bundle: str, proj: AuthorizedProject = ProjectAccessDep,
                                 db: DBSession = Depends(get_db)):
    """One PowerFactory bundle as a zip, picked from the listing as the PSS/E download is."""
    data, stale = ce.powerfactory_bundle_zip(_row(proj, db), bundle)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": content_disposition(f"{bundle}.zip"),
                             "X-Run-Stale": "true" if stale else "false"})


# ── the control-settings sheet of the picked intent-comparison row, beside the packs (DC 10a) ──

@router.get("/{name}/control-settings")
def get_control_settings(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The picked sheet as the pack listing shows it (`ce.control_settings_sheet`); the PSS/E listing carries it too."""
    return ce.control_settings_sheet(_row(proj, db))


@router.get("/{name}/control-settings/{file}")
def download_control_settings(file: str, proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """``control_settings.csv`` or ``control_settings.json`` of the picked row, checked against the sha256 the pick
    recorded; ``X-Sheet-State`` is fresh, stale or unknown against the latest campus run."""
    data, media, state = ce.control_settings_file(_row(proj, db), file)
    return Response(data, media_type=media,
                    headers={"Content-Disposition": content_disposition(file), "X-Sheet-State": state})


# ── the background voltage harmonics at the PCC (grid-compliance 29) ──

@router.get("/{name}/background-harmonics")
def get_background_harmonics(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The stored field measurement of the background harmonics at the PCC, if any."""
    return ce.get_background(_row(proj, db))


@router.put("/{name}/background-harmonics")
async def put_background_harmonics(
    file: UploadFile = File(...),
    source: str = Form(""),
    measured_on: str = Form(""),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """A field measurement (CSV of harmonic order and % of the nominal fundamental) with who measured it and
    when; checked now against the campus PCC, taken by the next campus run. At most the cap plus one byte is
    read into memory, so the service refuses anything longer by its length (the server has already spooled the
    body by then)."""
    _check_lock(proj, db, user)
    data = await file.read(ce.MAX_BACKGROUND_BYTES + 1)
    return await run_in_threadpool(ce.put_background, _row(proj, db), data, source, measured_on, file.filename)


@router.delete("/{name}/background-harmonics")
def delete_background_harmonics(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db),
                                user: User | None = Depends(optional_user)):
    """Remove the stored measurement; the next campus run has none."""
    _check_lock(proj, db, user)
    return ce.delete_background(_row(proj, db))


@router.get("/{name}/contingency-list")
def get_contingency_list(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The stored TSO contingency list's record and its upload report (grid compliance GC-26), if any."""
    return ce.get_contingency_list(_row(proj, db))


@router.put("/{name}/contingency-list")
async def put_contingency_list(
    file: UploadFile = File(...),
    conmap: UploadFile | None = File(None),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """The TSO's contingency list (a PSS/E ``.con``, with its ``.conmap.csv`` label map when the ``.con`` is
    marked, or a CSV), checked now against the saved campus and taken by the next campus run's planning
    screen. The answer reports each unmatched or unsupported element with its line. At most the cap plus one
    byte of each file is read into memory, so the service refuses anything longer by its length."""
    _check_lock(proj, db, user)
    data = await file.read(ce.MAX_CONTINGENCY_BYTES + 1)
    mapping = await conmap.read(ce.MAX_CONTINGENCY_BYTES + 1) if conmap is not None else None
    return await run_in_threadpool(ce.put_contingency_list, _row(proj, db), data, file.filename, mapping)


@router.delete("/{name}/contingency-list")
def delete_contingency_list(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db),
                            user: User | None = Depends(optional_user)):
    """Remove the stored list; the next campus run screens the campus N-1."""
    _check_lock(proj, db, user)
    return ce.delete_contingency_list(_row(proj, db))


# ── the island sidecar and study (campus island plan, I9a) ──────────────────

@router.get("/{name}/island")
def get_island(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The island sidecar as written, and the last island study."""
    return ce.get_island(_row(proj, db))


@router.get("/{name}/island/report")
def island_report(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The island report: its tables, each with the model behind it, the
    screening caveat and the rows that rest on assumed values."""
    from services.campus_island_report import island_report as _report
    return _report(_row(proj, db))


@router.put("/{name}/island")
def save_island(
    body: IslandConfigBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Save the island sidecar, validated by gridspine's schema. A stale
    ``base`` is a 409 ``island_config_changed``."""
    _check_lock(proj, db, user)
    return ce.save_island(_row(proj, db), body.config, body.base)


@router.patch("/{name}/island")
def patch_island(
    body: IslandPatchBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Change some island settings (a unit's controls, a requirement) without
    resending the rest: merged into the stored sidecar, validated, saved. A
    stale ``base`` is a 409 ``island_config_changed``."""
    _check_lock(proj, db, user)
    return ce.patch_island(_row(proj, db), body.patch, body.base)


@router.post("/{name}/island/preset")
def select_island_preset(
    body: IslandPresetBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Select the project's ESS/UPS/converter control preset in its island
    sidecar (data-centre grid readiness, ticket 04)."""
    _check_lock(proj, db, user)
    return ce.select_island_preset(_row(proj, db), body.preset)


@router.post("/{name}/island/study")
async def run_island_study(
    body: IslandStudyBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Solve the islanding variants (a baseline and one solve per scenario)
    and report the cost of island capability and of seamless islanding."""
    _check_lock(proj, db, user)
    return await run_in_threadpool(ce.run_island_study, _row(proj, db), body.scenarios)


# ── the frequency cuts (campus island plan, I7; owner Q6: manual) ──────────

CutKind = Literal["inertia", "headroom_up", "headroom_down", "droop_gain"]


@router.get("/{name}/island/cuts")
def get_island_cuts(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The cuts the last campus run proposes, each with its primal estimate;
    the applied cuts and the trials; the limit (bridge energy gets no cut)."""
    from services import campus_island_cuts as cic
    return cic.get_cuts(_row(proj, db))


@router.post("/{name}/island/cuts/apply", status_code=202)
def apply_island_cuts(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Apply the proposed cuts, re-solve the hub and rerun the campus study,
    up to three trials (a background job); poll ``GET .../apply``."""
    from services import campus_island_cuts as cic
    _check_lock(proj, db, user)
    return cic.start_apply_job(_row(proj, db), user_id=user.id if user else None)


@router.get("/{name}/island/cuts/apply")
def island_cuts_status(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The apply job's record: state, trials so far, why it stopped."""
    from services import campus_island_cuts as cic
    return cic.apply_status(_row(proj, db))


@router.post("/{name}/island/cuts/apply/cancel")
def cancel_island_cuts(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Stop the apply job after the trial in hand."""
    from services import campus_island_cuts as cic
    _check_lock(proj, db, user)
    return cic.cancel_apply_job(_row(proj, db))


@router.delete("/{name}/island/cuts/{period}/{hour}/{kind}")
def remove_island_cut(
    period: int,
    hour: int,
    kind: CutKind,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Take one applied cut back; the next solve no longer has it."""
    from services import campus_island_cuts as cic
    _check_lock(proj, db, user)
    return cic.remove_cut(_row(proj, db), period=period, hour=hour, kind=kind)


@router.delete("/{name}/island/cuts")
def clear_island_cuts(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Take every cut back, and the trials with them."""
    from services import campus_island_cuts as cic
    _check_lock(proj, db, user)
    return cic.clear_cuts(_row(proj, db))


# ── recommended GFM settings (E2E demo plan §7.2, GFM-b) ───────────────────


class GfmSettingsBody(BaseModel):
    allow_i_max: bool = False


@router.get("/{name}/island/gfm-settings")
def get_gfm_settings(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The last recommendation (heuristic screening) and whether it is still
    the campus run's: ``{state: not_run|ready|stale, reason, recommendation}``."""
    from services import campus_island_tuning as cit
    return cit.get_settings(_row(proj, db))


@router.post("/{name}/island/gfm-settings", status_code=202)
def recommend_gfm_settings(
    body: GfmSettingsBody | None = None,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Recommend GFM settings for every hour of the last campus run, as a
    campus job of the solve queue; follow it on the campus state's run job."""
    from services import campus_island_tuning as cit
    _check_lock(proj, db, user)
    return cit.enqueue_settings(_row(proj, db), user,
                                allow_i_max=bool(body.allow_i_max) if body else False)


GFM_APPLY_TOOL = "campus_apply_gfm_settings"


class GfmApplyIn(BaseModel):
    digest: str  # the card the user approved; required (ticket 29)


@router.get("/{name}/island/gfm-settings/card")
def gfm_settings_card(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
):
    """The edit card for applying the recommendation (old → new per unit, the consequences):
    the one the copilot shows for ``campus_apply_gfm_settings``. Writes nothing."""
    from harness import edit_card
    with edit_card.for_project(_row(proj, db)):
        return edit_card.preview(GFM_APPLY_TOOL, {}, with_state=False)


@router.post("/{name}/island/gfm-settings/apply")
def apply_gfm_settings(
    body: GfmApplyIn,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Write the recommended settings into the island sidecar and the campus
    file (tagged assumed); the island study goes, and the hub must be
    re-solved: ``{changes, hub_resolve_needed, receipt}``. The body carries the
    digest of the card the user approved (``…/card``), which must still be current
    (a 422 without it); the ``receipt`` holds the values read back from both files."""
    from harness import edit_card
    from services import campus_island_tuning as cit
    _check_lock(proj, db, user)
    project = _row(proj, db)
    with edit_card.for_project(project):
        card = edit_card.preview(GFM_APPLY_TOOL, {}, with_state=False)
        edit_card.require_current(GFM_APPLY_TOOL, {}, {"digest": body.digest})
        out = cit.apply_settings(project)
        return {**out, "receipt": edit_card.receipt(card, {})}


# ── the grid-connected control strategy (DC 12 slice 12b) ──────────────────

CONTROL_APPLY_TOOL = "campus_apply_control_strategy"


@router.get("/{name}/island/control-strategy")
def get_control_strategy(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The proposed GFM/GFL control per converter from the last campus run's grid strength
    (screening; confirm in EMT/RMS): ``{state: not_run|unknown|stale|not_evaluated|incomplete|ready,
    reason, cause, label, rows, poc, escr_eff, reachable, ledger, missing, k_gfm_assumed,
    cut_off, loss, applied}``. ``loss``: what the run's island check found for the outages in
    ``cut_off``; ``applied``: the values from before an apply whose study then failed."""
    from services import control_strategy as cst
    return cst.proposal(_row(proj, db))


@router.get("/{name}/island/control-strategy/card")
def control_strategy_card(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The edit card for applying the proposal (old → new per unit and field, the ledger as
    notes): the one the copilot shows for ``campus_apply_control_strategy``. Writes nothing."""
    from harness import edit_card
    with edit_card.for_project(_row(proj, db)):
        return edit_card.preview(CONTROL_APPLY_TOOL, {}, with_state=False)


@router.post("/{name}/island/control-strategy/apply")
def apply_control_strategy(
    body: GfmApplyIn,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Write the proposed modes into the island sidecar and the campus file (preset values
    tagged assumed): ``{changes, hub_resolve_needed, ledger, receipt}``. The body carries the
    digest of the card the user approved (``…/card``), which must still be current; the server
    recomputes the rows and never takes them from the client."""
    from harness import edit_card
    from services import control_strategy as cst
    _check_lock(proj, db, user)
    project = _row(proj, db)
    with edit_card.for_project(project):
        card = edit_card.preview(CONTROL_APPLY_TOOL, {}, with_state=False)
        with cst.apply_lock(project):
            edit_card.require_current(CONTROL_APPLY_TOOL, {}, {"digest": body.digest})
            out = cst.apply(project)
        return {**out, "receipt": edit_card.receipt(card, {})}


# ── the asset library (plan C9) ────────────────────────────────────────────

@router.get("/{name}/library")
def get_library(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The asset library a study buys from: the project's copy, else the shipped default."""
    return ce.get_library(_row(proj, db))


@router.put("/{name}/library")
def save_library(
    body: LibraryText,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Keep the user's library as the project's copy, validated by the engine's loader."""
    _check_lock(proj, db, user)
    return ce.save_library(_row(proj, db), body.yaml)


@router.post("/{name}/library/reset")
def reset_library(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Delete the project's copy; the shipped default is used again."""
    _check_lock(proj, db, user)
    return ce.reset_library(_row(proj, db))


@router.get("/{name}/switchgear-bays")
def get_switchgear_bays(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The rated current and price of a switchgear bay per voltage level, from the library a study buys from."""
    return campus_bay_ratings.get_bay_ratings(_row(proj, db))


@router.put("/{name}/switchgear-bays")
def save_switchgear_bays(
    body: BayRatings,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Keep the user's rated current and price per bay in the project's copy of the library; 422 says which value is
    wrong."""
    _check_lock(proj, db, user)
    asked = body.model_dump()
    return campus_bay_ratings.save_bay_ratings(_row(proj, db), campus_bay_ratings.by_voltage(asked["levels"]),
                                               campus_bay_ratings.by_entry(asked["prices"]))


# ── the equipment schedule (DC review 09) ─────────────────────────────────

@router.get("/{name}/equipment-schedule")
def get_equipment_schedule(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """Every electrical asset of the last DC Grid study: rating, quantity,
    governing criterion, source (computed / declared / assumed / not sized)
    and capex; declared ratings below the chosen ones flagged."""
    return equipment_schedule.for_project(_row(proj, db))


@router.get("/{name}/equipment-schedule.xlsx")
def get_equipment_schedule_xlsx(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The equipment schedule as a workbook: a Schedule and an Assumptions sheet."""
    row = _row(proj, db)
    blob = equipment_schedule.to_xlsx(equipment_schedule.for_project(row))
    return Response(content=blob,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": content_disposition(f"{row.name}_equipment_schedule.xlsx")})


# ── the chosen equipment as owner assets (plan, part three D2) ──────────────

@router.get("/{name}/owner-assets")
def owner_assets(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """What the investment run bought, as the extra owner assets of the
    investment case: ``{"assets": [...], "source_hash": str | None, "stale": bool,
    "study_method": "milp" | "least_cost" | None, "unresolved": [{"need", "reason"}],
    "not_costed": int | None}`` (``owner_assets_response``); no assets, no hash, no method and no unresolved
    need before an investment run. Read only."""
    return ce.owner_assets_response(_row(proj, db))


# ── the project's grid codes (plan C10) ────────────────────────────────────

@router.get("/{name}/grid-codes")
def list_grid_codes(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The shipped, published and draft profiles and the uploaded documents."""
    return gc.list_grid_codes(_row(proj, db))


@router.post("/{name}/grid-codes/documents")
async def upload_grid_code_document(
    file: UploadFile = File(...),
    page_ranges: str | None = Form(None, max_length=200),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Upload a grid code as a PDF; it is kept in the project by its hash.
    ``page_ranges`` (``"1-40,120-180"``) selects the pages to read."""
    _check_lock(proj, db, user)
    data = await UploadBudget(gc.MAX_PDF_BYTES).read(file)
    return await run_in_threadpool(gc.upload_document, _row(proj, db), data, file.filename, file.content_type,
                                   page_ranges)


@router.delete("/{name}/grid-codes/documents/{document_id}")
def delete_grid_code_document(
    document_id: str,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    _check_lock(proj, db, user)
    return gc.delete_document(_row(proj, db), document_id)


@router.post("/{name}/grid-codes/documents/{document_id}/extract")
async def extract_grid_code(
    document_id: str,
    body: ExtractRequest,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Draft a profile from the document (one API call); every limit is
    extracted until a person confirms it."""
    _check_lock(proj, db, user)
    return await run_in_threadpool(gc.extract, _row(proj, db), document_id, body.profile_id, body.overwrite)


@router.post("/{name}/grid-codes/drafts")
def new_grid_code_draft(
    body: NewDraft,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """A blank draft, every limit assumed, to fill in by hand."""
    _check_lock(proj, db, user)
    return gc.new_draft(_row(proj, db), body.profile_id, body.title, body.overwrite)


@router.get("/{name}/grid-codes/drafts/{profile_id}")
def get_grid_code_draft(profile_id: str, proj: AuthorizedProject = ProjectAccessDep,
                        db: DBSession = Depends(get_db)):
    return gc.get_draft(_row(proj, db), profile_id)


@router.put("/{name}/grid-codes/drafts/{profile_id}")
def save_grid_code_draft(
    profile_id: str,
    body: ProfileText,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Save the user's edit of a draft, validated by the profile loader."""
    _check_lock(proj, db, user)
    return gc.save_draft(_row(proj, db), profile_id, body.yaml)


@router.delete("/{name}/grid-codes/drafts/{profile_id}")
def delete_grid_code_draft(
    profile_id: str,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    _check_lock(proj, db, user)
    return gc.delete_draft(_row(proj, db), profile_id)


@router.post("/{name}/grid-codes/drafts/{profile_id}/confirm")
def confirm_grid_code_limit(
    profile_id: str,
    body: ConfirmLimit,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Confirm one extracted limit against its quote: it becomes code."""
    _check_lock(proj, db, user)
    return gc.confirm(_row(proj, db), profile_id, body.limit)


@router.post("/{name}/grid-codes/drafts/{profile_id}/publish")
def publish_grid_code(
    profile_id: str,
    body: Publish,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Publish a draft for the study; 409 while a limit is unconfirmed unless
    allow_unconfirmed."""
    _check_lock(proj, db, user)
    return gc.publish(_row(proj, db), profile_id, body.allow_unconfirmed)


@router.get("/{name}/grid-codes/published/{profile_id}")
def get_published_grid_code(profile_id: str, proj: AuthorizedProject = ProjectAccessDep,
                            db: DBSession = Depends(get_db)):
    return gc.get_published(_row(proj, db), profile_id)


@router.delete("/{name}/grid-codes/published/{profile_id}")
def delete_published_grid_code(
    profile_id: str,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    _check_lock(proj, db, user)
    return gc.delete_published(_row(proj, db), profile_id)


# ── the step-2 load views: the stored smoothing run (study-chain 09) ───────────

def _smoothing_ctx(proj: AuthorizedProject):
    """The resident context of the project open in the foreground; 409 ``project_not_open`` otherwise."""
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    if ctx.loaded_project != proj.name or ctx.network is None:
        raise HTTPException(
            status_code=409,
            detail={"error_kind": "project_not_open",
                    "message": "dc_load: open the project to read its smoothing run", "field": None},
        )
    return ctx


def _quiet_read(ctx, read):
    """``read(network, timezone)`` under the context's write epoch (``study_chain.quiet_read``), never under
    the mutation lock a solve holds: a write in flight, or one that lands during the read, is retried for up to
    ``QUIET_WAIT_S`` (another read holds the lock too), then a 409 ``network_busy`` (GK B (98) 5)."""
    from services import study_chain
    from services.profile_gen.apply import commercial_timezone

    try:
        return study_chain.quiet_read(ctx, lambda: read(ctx.network, commercial_timezone(ctx)))
    except study_chain.NetworkBusy:
        raise HTTPException(409, detail={"error_kind": "network_busy",
                                         "message": "The network is being changed; try again.",
                                         "field": None}) from None


def _smoothing_call(name, proj: AuthorizedProject, db: DBSession, *args):
    """Run view ``name`` on the open project's network with the connection ramp the server resolves from the
    project's grid-readiness row (never one the caller sends) and the project's ``commercial.timezone``."""
    from services.adequacy.grid_readiness import RampUnreadable, connection_ramp
    from services.solver import load_smoothing_view as v

    ctx = _smoothing_ctx(proj)

    def read(n, tz):
        # The ramp is read with the network, so a wait never pairs an old one with a newer network.
        try:
            ramp, problem = connection_ramp(_row(proj, db)), None
        except RampUnreadable as err:
            if name != "state_view":
                raise
            # DC 40c R3: the state reads as it does with no ramp, and says why the ramp cannot be read.
            ramp, problem = None, str(err)
        return getattr(v, name)(proj.directory, n, *args, ramp, timezone=tz), problem

    try:
        out, problem = _quiet_read(ctx, read)
        return {**out, "ramp_problem": problem} if problem is not None else out
    except RampUnreadable as err:
        _hires_refuse(409, {"error_kind": "ramp_limit_unreadable", "message": str(err)})
    except v.RunNotCurrent as err:
        if err.state == "stale":
            detail = {"error_kind": "smoothing_run_stale", "message": v.STALE_WORDS, "field": None}
        else:
            detail = {"error_kind": "smoothing_run_none", "message": v.NONE_WORDS, "field": None}
        raise HTTPException(409, detail=detail) from err
    except v.RunChanged as err:
        raise HTTPException(409, detail={"error_kind": "smoothing_run_changed",
                                         "message": "The load profile was just regenerated. Read it again.",
                                         "field": None}) from err
    except v.WindowOutOfRange as err:
        raise HTTPException(404, detail={"error_kind": "smoothing_window_not_found",
                                         "message": "dc_load: no such window in the stored run",
                                         "field": "index"}) from err


@router.get("/{name}/dc-load/smoothing")
def get_dc_load_smoothing(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The stored smoothing run on the project open in the foreground: ``state`` (``none``, ``stale`` or
    ``current``) and, for a current run only, its settings, requirement rows, reconciliation and window list.
    The run is current only when the connection ramp the server resolves from the project still matches the
    run's (``ramp_as_run``); without a ramp (islanded) a run reads ``stale`` with ``reason`` ``ramp_unknown``.
    A ramp limit that cannot be read reads the same, with ``ramp_problem`` saying why (DC 40c R3); the window
    and export views refuse it with a 409 ``ramp_limit_unreadable``. Read only, no lock."""
    return _smoothing_call("state_view", proj, db)


@router.get("/{name}/dc-load/smoothing/windows/{index}")
def get_dc_load_smoothing_window(index: int, proj: AuthorizedProject = ProjectAccessDep,
                                 db: DBSession = Depends(get_db)):
    """One window of a current run: load, POC and BESS power, thinned to at most 2000 points. 409 when the
    run is stale or missing; 404 for an index outside the run's windows."""
    return _smoothing_call("window_view", proj, db, index)


@router.get("/{name}/dc-load/smoothing/export.csv")
def download_dc_load_smoothing(proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)):
    """The hourly BESS schedule of a current run as CSV. A stale or missing run is refused (409)."""
    text = _smoothing_call("export_csv", proj, db)
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": content_disposition("bess-schedule.csv")})


# ── the sub-second load settings and the Generate run (study-chain 06b) ──────

class HiresSettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: The ``revision`` the editor read (GET); a changed block is a 409 ``dc_hires_settings_changed``.
    base: str
    #: `models.dc_hires_spec.HiresLoadSettings`: the seed is required.
    load: dict
    #: `models.load_smoothing.SmoothingSettings`.
    smoothing: dict


def _hires_refuse(status: int, detail: dict):
    """Raise ``detail`` (a literal ``{"error_kind": ..., "message": ...}`` at each call, so the tool-error
    manifest sees the kind) with ``field`` defaulting to None."""
    raise HTTPException(status, detail={"field": None, **detail})


def _hires_settings_parse(raw_body: dict):
    """The body's ``(base, load, smoothing)``; every refusal is a 422 ``dc_hires_settings_invalid`` naming the
    field (``load.seed``, ``smoothing.recovery_s``, ``base``), never FastAPI's bare 422."""
    from pydantic import ValidationError

    from models.dc_hires_spec import HiresLoadSettings
    from models.load_smoothing import SmoothingSettings

    try:
        body = HiresSettingsBody.model_validate(raw_body)
    except ValidationError as err:
        first = err.errors()[0]
        loc = ".".join(str(p) for p in first.get("loc", ())) or None
        _hires_refuse(422, {"error_kind": "dc_hires_settings_invalid", "message": first.get("msg", "invalid"), "field": loc})
    parsed = [body.base]
    for group, model, raw in (("load", HiresLoadSettings, body.load),
                              ("smoothing", SmoothingSettings, body.smoothing)):
        try:
            parsed.append(model.model_validate(raw))
        except ValidationError as err:
            first = err.errors()[0]
            loc = ".".join(str(p) for p in first.get("loc", ()))
            _hires_refuse(422, {"error_kind": "dc_hires_settings_invalid", "message": f"{group}: {first.get('msg', 'invalid')}", "field": f"{group}.{loc}" if loc else group})
    return parsed


@router.get("/{name}/dc-load/hires-settings")
def get_dc_hires_settings(proj: AuthorizedProject = ProjectAccessDep):
    """The effective sub-second load settings (``load``: resolution, seed, windows and shape terms;
    ``smoothing``: the controller): the stored ones, or the seed-1 defaults with ``assumed`` true while none are
    stored (null with ``stored_invalid`` for a stored block that no longer validates); ``revision`` to save
    against; the defaults; each field's bounds; and the spec's
    workload terms (read only). Read only, no lock."""
    from services import dc_hires_settings
    from services.solver.load_smoothing_view import project_spec

    return dc_hires_settings.settings_view(proj.directory, project_spec(proj.directory))


@router.put("/{name}/dc-load/hires-settings")
def save_dc_hires_settings(
    body: dict = Body(...),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Store the sub-second load settings. Nothing runs: the stored load profile then reads out of date until
    it is generated again. 422 ``dc_hires_settings_invalid`` names the field (the seed is required); 409
    ``dc_hires_settings_changed`` when ``base`` is not the stored revision, ``dc_hires_settings_busy`` when the
    marker stays locked, ``study_running`` while a study runs."""
    from services import dc_hires_settings
    from services.pypsa_service import PyPSAService

    _check_lock(proj, db, user)
    # The body is checked first (GK B): a malformed save is a 422 naming its field even while a study runs.
    base, load, smoothing = _hires_settings_parse(body)
    PyPSAService.refuse_if_study_running("change the load profile settings")
    try:
        dc_hires_settings.save(proj.directory, load, smoothing, base)
    except dc_hires_settings.SettingsChanged:
        _hires_refuse(409, {"error_kind": "dc_hires_settings_changed", "message": "The settings were changed since you opened them. Reload them and save again.", "field": "base"})
    except dc_hires_settings.SettingsUnreadable:
        _hires_refuse(409, {"error_kind": "dc_load_spec_missing", "message": "This project has no data-centre load to set."})
    except TimeoutError:
        _hires_refuse(409, {"error_kind": "dc_hires_settings_busy", "message": "The project settings are being saved. Try again."})
    from services.solver.load_smoothing_view import project_spec

    return dc_hires_settings.settings_view(proj.directory, project_spec(proj.directory))


@router.post("/{name}/dc-load/hires-run")
def run_dc_hires(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
):
    """Generate the load profile: the sub-second windows (DC 06) from the effective settings, then the smoothing
    run (DC 07) for the first load-side BESS, both stored under ``<project>/dc_hires/``; answers the run's
    ``digest`` and ``view`` (the ``state_view``, or null when it cannot be read just now). It writes no
    settings: with none stored it runs with the seed-1 defaults (assumed), so a sensitivity case never leaves
    its base's marker.
    Every input is read once, before anything is written. A stored run marks the load stage of the study chain, and one
    that fails after it began marks it as failed (`load_record`). The earlier refusals, in order, write nothing: 423 locked;
    409 ``study_running``, ``project_not_open``, ``smoothing_ramp_unknown``, ``smoothing_no_scheduled_bess``,
    ``dc_load_spec_missing``, ``load_profile_run_in_progress``, ``network_busy``,
    ``dc_hires_settings_stored_invalid`` (a stored block that no longer validates is kept, never defaulted);
    422 ``load_profile_unbuildable`` when the engine refuses the inputs (the generate step only); 500
    ``load_profile_store_failed`` when the run cannot be written. Both carry a fixed sentence, never the
    engine's text. The run guard (`single_flight`) is per process."""
    from services import dc_hires_settings
    from services.adequacy.grid_readiness import RampUnreadable, connection_ramp
    from services.pypsa_service import PyPSAService
    from services.solver import load_smoothing_run as R
    from services.solver import load_smoothing_store as S
    from services.solver import load_smoothing_view as v
    from services import study_chain
    from services.study_chain import load_record

    _check_lock(proj, db, user)
    PyPSAService.refuse_if_study_running("generate the load profile")
    ctx = _smoothing_ctx(proj)

    def take(n, tz):
        ramp = connection_ramp(_row(proj, db))
        unit = v.run_unit(n)
        return (ramp, unit, S._unit_params(n, unit) if unit is not None else None, tz)

    try:
        ramp, unit, params, timezone = _quiet_read(ctx, take)
    except RampUnreadable as err:
        _hires_refuse(409, {"error_kind": "ramp_limit_unreadable", "message": str(err)})
    if ramp is None:
        _hires_refuse(409, {"error_kind": "smoothing_ramp_unknown", "message": "Set the connection ramp limit in Connection, then generate the load profile."})
    if unit is None:
        _hires_refuse(409, {"error_kind": "smoothing_no_scheduled_bess", "message": "Add a load-side battery to smooth the load, then generate the load profile."})
    spec = v.project_spec(proj.directory)
    if spec is None:
        _hires_refuse(409, {"error_kind": "dc_load_spec_missing", "message": "This project has no data-centre load to generate."})
    try:
        with R.single_flight(proj.directory):
            try:
                limits = study_chain.stage_limits(proj.directory, load_record.STAGE)
            except Exception:  # noqa: BLE001 - said by `load_record.write`; the run needs the ramp alone
                limits = None
            try:
                load, smoothing, assumed = dc_hires_settings.for_run(proj.directory)
            except dc_hires_settings.StoredSettingsInvalid as err:
                _hires_refuse(409, {"error_kind": "dc_hires_settings_stored_invalid", "message": f"The stored load profile settings are no longer valid ({err}). Change them in Expert, then generate again.", "field": err.field})
            try:
                digest = R.generate_and_store(proj.directory, spec, load, smoothing,
                                              ramp_mw_per_min=ramp, timezone=timezone, unit=params)
            except R.Unbuildable:
                load_record.failed(proj.directory, load_record.NOT_BUILT)
                _hires_refuse(422, {"error_kind": "load_profile_unbuildable", "message": "The load profile cannot be made from these settings. Change them in Expert, then generate again."})
            except OSError:
                load_record.failed(proj.directory, load_record.NOT_STORED)
                _hires_refuse(500, {"error_kind": "load_profile_store_failed", "message": "The load profile could not be saved. Try again."})
            except Exception:
                load_record.failed(proj.directory, load_record.NOT_FINISHED)
                raise
            load_record.write(proj.directory, digest, limits, defaults=assumed)
    except R.RunInProgress:
        _hires_refuse(409, {"error_kind": "load_profile_run_in_progress", "message": "The load profile is already being generated. Wait for it to finish."})
    # The run is stored: a read that cannot be made now (a write in flight, the project closed, a newer run)
    # never turns a stored run into a failure. ``view`` is null then, and the card reads the state again.
    try:
        view = _smoothing_call("state_view", proj, db)
    except HTTPException as err:
        if err.status_code != 409:
            raise
        view = None
    return {"digest": digest, "view": view}
