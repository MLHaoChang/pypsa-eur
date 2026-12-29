"""
Study-report routes (WP1) — `/api/projects/{name}/reports…`.

Mounted under `/api/projects` BEFORE the `/{name}` catch-all, with the same
`ProjectAccessDep` authorization as the FMEA worksheet: the handler never
derives a path from client input. Every path is `AuthorizedProject.directory`
plus an id the store validated against an anchored regex.

  GET    /{name}/reports                                   list (ReportMeta, newest first)
  GET    /{name}/reports/{report_id}[?version=N]           the document (latest by default)
  GET    /{name}/reports/{report_id}/versions/{v}          one version
  GET    /{name}/reports/{report_id}/figures/{figure_id}   PNG, inline
  DELETE /{name}/reports/{report_id}                       edit-lock checked
  POST   /{name}/reports                                   evidence-only report (WP5), edit-lock checked
  POST   /{name}/reports/{report_id}/export                the .docx as an agent_export upload (WP5);
                                                           rendered into the bound template (WP11)
  POST   /{name}/reports/{report_id}/template              bind {file_id} / unbind {null} (WP11)
  GET    /{name}/reports/{report_id}/template              the outline + the stored mapping plan
  PUT    /{name}/reports/{report_id}/template/plan         a user-edited mapping plan (validated)
  GET    /{name}/reports/capabilities                      {pdf: bool} — LibreOffice on PATH (WP13)
  POST   /{name}/reports/{report_id}/roundtrip             an edited Word copy merged back as the
                                                           next version (WP13; synchronous)
  GET    /{name}/reports/{report_id}/versions/{a}/diff/{b} per-section change between two versions
  GET    /{name}/reports/evidence_hash                     {evidence_hash, sections_ok,
                                                           sections_total} of the CURRENT session
                                                           evidence (the viewer's staleness badge)

The mapping job (`POST …/template/plan`) lives in `routers/report_jobs.py`
with the other job routes. `capabilities` and `evidence_hash` are declared
BEFORE the `/{report_id}` routes: a literal segment must win over the id
parameter.

`evidence_hash` (the follow-up the plan's WP7 recorded) hashes exactly the
evidence the evidence-only POST would store right now — the same collector
over the same session state — so the viewer's "evidence changed since vN"
compares a document against the live evidence rather than against the
newest evidence-only report. It never answers 204: with nothing established
the empty evidence still has a hash, and a document written from it is
current until something is measured.

Increment 3 (WP13): the export body takes `format: "docx"|"pdf"` — a PDF is
LibreOffice's headless conversion of the rendered `.docx` (501
`pdf_not_available` without it, 500 `pdf_conversion_failed` when it fails),
saved as an `agent_export` upload with MIME `application/pdf`. The round
trip reads an upload of kind `report_roundtrip` (any `.docx` upload works)
through WP12's reader and merge (`services/reports/roundtrip_service.py`
reaches them through lazy accessors), writes the merge as the next version
and binds the file as the report's template unless `bind_as_template` is
false.

A template is an ordinary upload of kind `report_template` (or any `.docx`
upload); binding it is a NEW VERSION of the document carrying
`template_file_id` (a version file is never rewritten) plus the mode and
language on the meta. A template is DATA: its text goes through the
untrusted-data fence when the mapping job shows it to the model, and nothing
in it is ever executed or followed.

`POST /{name}/reports` accepts only `mode: "evidence_only"` in phase 1 — the
generated mode (WP3's job) answers 400 `report_mode_not_supported` until it
lands. The evidence is read from the CURRENT session's result state exactly
the way the chat tools read it (`get_eh_reference_design`, the adequacy
`build_study_report`, the project's FMEA worksheet), never re-run.

Tenancy: another org's project is 404 from `ProjectAccessDep`, never 403.
The store's refusals map to `invalid_report_id` (400), `report_not_found`
(404) and `figure_not_found` (404); a malformed figure id is a 404 too, since
an id outside the slug charset cannot name a figure that exists.
"""
from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import uuid
from types import SimpleNamespace

from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session as DBSession
from starlette.responses import FileResponse

from db.models import User
from db.session import get_db
from deps import optional_user
from models.report import FIGURES_FORMAT, ReportDocument
from routers.deps import AuthorizedProject, ProjectAccessDep
from routers.integrated_design import stored_design
from services import project_write_gate
from services.http_filenames import content_disposition
from services.reports import integrated_design_chapter, pdf, roundtrip_service, store, templates
from services.reports.docx_reader import TemplateOutline
from services.reports.report_job import assistant_strict_active, disclosure_texts, missing_disclosures

if TYPE_CHECKING:
    from services.reports.evidence import Evidence

logger = logging.getLogger(__name__)
router = APIRouter()


def _lock_target(project: AuthorizedProject) -> SimpleNamespace | None:
    """
    Adapt an `AuthorizedProject` into the shape `_check_project_lock` needs —
    the same local adapter `routers/adequacy_worksheet.py` keeps, for the same
    reason (a sibling router should not import a private helper from another).
    None when the uuid is not a real one, i.e. a unit test calling the handler
    directly; not a bypass, since an HTTP caller cannot choose this value.
    """
    try:
        return SimpleNamespace(id=uuid.UUID(project.uuid), name=project.name)
    except (TypeError, ValueError):
        return None


def _http(exc: store.ReportStoreError) -> HTTPException:
    """One place that maps the store's refusals to the wire."""
    if isinstance(exc, store.InvalidReportId):
        return HTTPException(400, {
            "error_kind": "invalid_report_id",
            "message": "Report ids are 16 lowercase hex characters.",
        })
    if isinstance(exc, (store.FigureNotFound, store.InvalidFigureId)):
        return HTTPException(404, {
            "error_kind": "figure_not_found",
            "message": "This report has no such figure.",
        })
    if isinstance(exc, store.ReportBusy):
        return HTTPException(409, {
            "error_kind": "report_busy",
            "message": "This report is being written; try again in a moment.",
        })
    if isinstance(exc, store.ReportProjectGone):
        return HTTPException(404, {
            "error_kind": "report_not_found",
            "message": "This project was deleted or renamed while its report was "
                       "being written; nothing was saved here.",
        })
    if isinstance(exc, store.ReportVersionConflict):
        return HTTPException(409, {
            "error_kind": "report_version_conflict",
            "message": "The report changed while this was being saved (a newer "
                       "version exists); nothing was written. Reload and try again.",
        })
    if isinstance(exc, store.ReportNotFound):
        return HTTPException(404, {
            "error_kind": "report_not_found",
            "message": "No such report (or version) in this project. "
                       "Generate one first.",
        })
    logger.warning("reports: unmapped store error %r", exc)
    return HTTPException(500, {"error_kind": "tool_error", "message": str(exc)})


@router.get("/{name}/reports")
def list_reports(project: AuthorizedProject = ProjectAccessDep) -> list[dict]:
    return [m.model_dump() for m in store.list_reports(project.directory)]


@router.get("/{name}/reports/capabilities")
def get_report_capabilities(project: AuthorizedProject = ProjectAccessDep) -> dict:
    """
    What this host can do beyond the `.docx`: `{"pdf": bool}` — true when
    LibreOffice (`soffice` or `libreoffice`) is on PATH, so the viewer shows
    a PDF button only where `export {format: pdf}` can answer 200. Declared
    before the `/{report_id}` routes so the literal segment wins.
    """
    return {"pdf": pdf.pdf_available()}


@router.get("/{name}/reports/evidence_hash")
def get_evidence_hash(project: AuthorizedProject = ProjectAccessDep) -> dict:
    """
    The hash of the session's CURRENT evidence — what the evidence-only POST
    would store as `evidence_hash` right now — plus how many sections are
    established (`sections_ok` of `sections_total`). The viewer compares a
    document's `evidence_hash` against it for "evidence changed since vN".
    Never 204: the empty evidence hashes too. Declared before the
    `/{report_id}` routes so the literal segment wins (`evidence_hash` is not
    16 hex characters, and must never be answered as `invalid_report_id`).
    """
    from services.reports.evidence import evidence_hash

    evidence, _eh_report = _current_evidence(project)
    sections = list(evidence.sections.values())
    return {
        "evidence_hash": evidence_hash(evidence),
        "sections_ok": sum(1 for s in sections if s.status == "ok"),
        "sections_total": len(sections),
    }


@router.get("/{name}/reports/{report_id}")
def get_report(report_id: str, version: int | None = None,
               project: AuthorizedProject = ProjectAccessDep) -> dict:
    try:
        return store.load_report(project.directory, report_id, version).model_dump()
    except store.ReportStoreError as exc:
        raise _http(exc) from exc


@router.get("/{name}/reports/{report_id}/versions/{version}")
def get_report_version(report_id: str, version: int,
                       project: AuthorizedProject = ProjectAccessDep) -> dict:
    try:
        return store.load_report(project.directory, report_id, version).model_dump()
    except store.ReportStoreError as exc:
        raise _http(exc) from exc


@router.get("/{name}/reports/{report_id}/figures/{figure_id}")
def get_report_figure(report_id: str, figure_id: str,
                      project: AuthorizedProject = ProjectAccessDep) -> FileResponse:
    """The figure PNG, inline — the viewer's `<img src>` and nothing else."""
    try:
        path = store.figure_path(project.directory, report_id, figure_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    return FileResponse(
        path=str(path),
        media_type="image/png",
        headers={"Content-Disposition": content_disposition(
            f"{figure_id}.png", disposition="inline",
        )},
    )


@router.delete("/{name}/reports/{report_id}")
def delete_report(report_id: str,
                  project: AuthorizedProject = ProjectAccessDep,
                  db: DBSession = Depends(get_db),
                  user: User | None = Depends(optional_user)) -> dict:
    """
    Remove a report and every version of it.

    A live FOREIGN edit lock refuses this the way `put_worksheet` is refused:
    `ProjectAccessDep` answers "may this caller see the project", not "may they
    destroy part of it while someone else is editing". Check-only, not acquire —
    deleting a report is not claiming the project.
    """
    from routers.projects import _check_project_lock

    # The id is validated BEFORE the lock check so a malformed id is a 400 on
    # a locked project too, and nothing is looked up for it.
    try:
        store.validate_report_id(report_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    _lock = _lock_target(project)
    if _lock is not None:
        _check_project_lock(db, _lock, user)
    try:
        store.delete_report(project.directory, report_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    return {"deleted": True, "report_id": report_id}


# ── WP5: evidence-only report + .docx export ────────────────────────────────

class CreateReportBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mode: str = "evidence_only"
    title: str | None = None


ExportFormat = Literal["docx", "pdf"]


class ExportReportBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    version: int | None = None
    filename: str | None = None
    # WP13: a PDF is LibreOffice's conversion of the rendered .docx.
    format: ExportFormat = "docx"


def _check_lock(project: AuthorizedProject, db: DBSession, user: User | None) -> None:
    from routers.projects import _check_project_lock

    _lock = _lock_target(project)
    if _lock is not None:
        _check_project_lock(db, _lock, user)


def _check_lock_unless_viewer(project: AuthorizedProject, db: DBSession,
                              user: User | None) -> bool:
    """`_check_lock`, skipped for a viewer (VIEWER-ROLE-1 Q3/Q4, GK B F1 on #1622).
    Returns whether the caller is a viewer, so a handler reuses this one read.

    A viewer can never take the edit lock, so without the skip an editor's
    open project would refuse every viewer comment and export. The skip is
    safe: a comment writes only the report's comments file under
    `store.report_lock` (cross-process, honours a directory close), and an
    export renders the saved version from disk into a new upload, never the
    editor's in-memory state or the report's files. The role is read once per
    request, here, before the report lock is taken (R3: per request, never
    cached); an editor keeps the foreign-lock refusal."""
    viewer = project_write_gate.is_viewer(db, user, project.uuid)
    if not viewer:
        _check_lock(project, db, user)
    return viewer


def _current_eh_report() -> dict | None:
    """The stored EH `ReferenceDesignReport` of the session, as the chat tool reads it."""
    from routers import results as results_router

    body = results_router.get_eh_reference_design()
    if getattr(body, "status_code", None) == 204:
        return None
    return body


def _study_run(study_report: dict | None) -> bool:
    """True when a reliability study that runs as a job (one with an abort
    handler: Monte Carlo, frontier, the loops, the FMEA sweep) has a surface
    established. ``adequacy``, ``reserve_margin`` and ``copt`` are computed on
    demand or stashed by any solve (``chat_tools._ADEQUACY_ABORT_HANDLER_NAMES``),
    so they never count as a study run."""
    from services.chat_tools import _ADEQUACY_ABORT_HANDLER_NAMES

    sections = (study_report or {}).get("sections") or []
    return any(isinstance(s, dict) and s.get("status") == "ok"
               and s.get("id") in _ADEQUACY_ABORT_HANDLER_NAMES for s in sections)


def _current_study_report() -> dict | None:
    """
    The adequacy write-up, through the SAME reader the chat tool uses
    (`chat_tools.build_study_report`: `get_adequacy_results` per surface, the
    campaign status, the asset-health provenance). None when the session has
    nothing to read from — the collector then states every surface as not
    established, which is the finding, not an error.
    """
    from services import chat_tools

    try:
        return chat_tools.build_study_report()
    except HTTPException as exc:
        logger.info("reports: no adequacy study report for this session: %s", exc.detail)
        return None


def _render_figures(eh_report: dict | None,
                    project_dir: pathlib.Path | None = None, *,
                    charts: bool = True, evidence: Evidence | None = None) -> dict[str, bytes]:
    """
    WP4's three PNGs from the EH sections that are established, each may be
    absent; plus the 3D site view's capture (`sites/<id>/thumb.png`, plan 3
    S5) when `project_dir` is given and a site has one. With `charts` and a
    `project_dir`, the result is a `ReportFigures`: the charts the user saved
    from Results (`chart_snapshots`) ride on its `.charts`, and their PNGs sit
    in the dict. A strict (assistant) report passes `charts=False`. With
    `evidence`, the picture of its integrated design too.
    """
    out = _base_figures(eh_report, project_dir)
    if evidence is not None and (picture := integrated_design_chapter.png(evidence)):
        out[integrated_design_chapter.FIGURE_ID] = picture
    if not charts or project_dir is None:
        return out
    from services.reports import chart_snapshots

    found = chart_snapshots.report_figures(project_dir, chart_snapshots.active_solve_fingerprint())
    figures = chart_snapshots.ReportFigures(out, found)
    figures.update({c.figure_id: c.png for c in found if c.png is not None})
    return figures


def _base_figures(eh_report: dict | None, project_dir: pathlib.Path | None) -> dict[str, bytes]:
    from services import site_service
    from services.reports.assemble import SITE_FIGURE_ID
    from services.reports.figures import capacity_mix_png, fmea_pareto_png, frontier_png
    from services.reports.evidence import fmea_top_modes

    out: dict[str, bytes] = {}
    if project_dir is not None:
        thumb = site_service.first_thumbnail(project_dir)
        if thumb:
            out[SITE_FIGURE_ID] = thumb
    if not isinstance(eh_report, dict):
        return out
    sections = eh_report.get("sections") or {}

    def payload(name: str) -> dict:
        state = sections.get(name) or {}
        if state.get("status") != "ok" or not isinstance(state.get("payload"), dict):
            return {}
        return state["payload"]

    fmea = payload("fmea_top")
    frontier = payload("frontier")
    sizing = payload("sizing")
    for figure_id, png in (
        ("fmea_pareto", fmea_pareto_png(fmea_top_modes(fmea)) if fmea else None),
        ("frontier", frontier_png(frontier.get("points"), frontier.get("knee_index"))
         if frontier else None),
        ("capacity_mix", capacity_mix_png(sizing.get("by_carrier")) if sizing else None),
    ):
        if png:
            out[figure_id] = png
    return out


def _is_hub_project(d: pathlib.Path) -> bool:
    """A hub project: a template marker (its base's, for a sensitivity case,
    UM07-KIND-1) beside a saved network."""
    from services.template_marker import present

    return present(d) and (d / "network.nc").is_file()


_TIME_BASE_KINDS = {"time_base_not_open": "not_open", "time_base_not_linked": "not_linked",
                    "time_base_unreadable": "unreadable"}


def _study_time_base_source(project: AuthorizedProject) -> dict[str, Any]:
    """The time-base chapter's source (DC chain 33): the figures GET /time-base-fidelity returns, read through
    the route's own function, never recomputed. Every refusal is a named state with its plain message."""
    from routers import time_base_fidelity as tbf_router
    from services import study_chain

    ctx = study_chain._resident(project.name, project.registry_key)
    try:
        before = getattr(ctx, "network_revision", None)
        figures = tbf_router.get_time_base_fidelity(project)
        after_ctx = study_chain._resident(project.name, project.registry_key)
        after = getattr(after_ctx, "network_revision", None)
        # An edit, or a network swap that replaces the context object, during the read: the figures may be a mix.
        if after_ctx is not ctx or before != after:
            logger.warning("reports: time base not read: network revision moved %r -> %r", before, after)
            return {"time_base": {"state": "busy", "message": "The network was edited while its time base was read."}}
        return {"time_base": {"state": "current", "figures": figures, "network_revision": after}}
    except HTTPException as exc:
        d = exc.detail if isinstance(exc.detail, dict) else {}
        state = _TIME_BASE_KINDS.get(d.get("error_kind"), "busy" if d.get("error_kind") == "network_busy" else "unknown")
        logger.warning("reports: time base not read: %s", exc.detail)
        return {"time_base": {"state": state, "message": str(d.get("message") or "")}}
    except (OSError, ValueError):
        logger.warning("reports: time base not read", exc_info=True)
        return {"time_base": {"state": "unreadable", "message": ""}}


def _ram_sidecar_digests(project_dir) -> dict[str, str | None]:
    """sha256 of each saved reliability-input file's bytes (None when there is no file). The files' writes do not
    move the network revision, so the read is bracketed by these as well."""
    import hashlib

    from services.adequacy.ram_inputs import CC_FILE, MW_FILE

    out: dict[str, str | None] = {}
    for name in (CC_FILE, MW_FILE):
        path = pathlib.Path(project_dir) / name if project_dir else None
        out[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path is not None and path.is_file() else None
    return out


def _ram_sweep_stamp(record) -> tuple | None:
    """What identifies the contingency-sweep record the FMECA payload cross-references: its finish time and
    status (the record's own identity is compared by the caller). A sweep that finishes during the read changes it."""
    if not isinstance(record, dict):
        return None
    return (record.get("finished_at"), record.get("status"))


def _study_ram_source(project: AuthorizedProject) -> dict[str, Any]:
    """The three RAM chapters' source (DC chain 33): the FMECA worksheet's payload as GET /results/fmeca builds it,
    read through the route's own function, never recomputed. Every refusal is a named state."""
    from routers import results as results_router
    from services import study_chain
    from services.adequacy.fmea_sweep_runner import FmecaRefusal
    from services.pypsa_service import PyPSAService

    ctx = study_chain._resident(project.name, project.registry_key)
    if ctx is None or PyPSAService.get_active_context() is not ctx:
        return {"ram": {"state": "not_open", "message": ""}}
    busy = {"ram": {"state": "busy", "message": "The network or its saved reliability inputs were edited while "
                                                "the reliability model was read."}}
    try:
        # The worksheet also reads the solver configuration (the value of lost load) and the contingency-sweep
        # record, and replacing either does not move the network revision: both are held and compared by identity.
        sweep, cfg = results_router._state.get("fmea_sweep"), results_router._state.get("solver_config")
        before = (getattr(ctx, "network_revision", None), _ram_sidecar_digests(getattr(ctx, "storage_dir", None)),
                  _ram_sweep_stamp(sweep))
        figures = results_router._fmeca_payload()
        after_ctx = study_chain._resident(project.name, project.registry_key)
        after = (getattr(after_ctx, "network_revision", None),
                 _ram_sidecar_digests(getattr(after_ctx, "storage_dir", None)),
                 _ram_sweep_stamp(results_router._state.get("fmea_sweep")))
        moved = (results_router._state.get("fmea_sweep") is not sweep
                 or results_router._state.get("solver_config") is not cfg)
        # An edit, a sidecar write (which does not move the revision), a new or replaced sweep record or a swap
        # that replaces the context object during the read: the figures may be a mix.
        if after_ctx is not ctx or PyPSAService.get_active_context() is not ctx or moved \
                or before != after:
            logger.warning("reports: reliability model not read: network or inputs moved during the read")
            return busy
        out = {"state": "current", "figures": figures, "network_revision": after[0], "digests": after[1]}
        if isinstance(figures, dict) and figures.get("sweep_reference") == "current" and before[2] is not None:
            out["sweep_finished_at"] = before[2][0]
        return {"ram": out}
    except FmecaRefusal as exc:
        return {"ram": {"state": "refused", "message": exc.plain}}
    except HTTPException as exc:
        d = exc.detail if isinstance(exc.detail, dict) else {}
        logger.warning("reports: reliability model not read: %s", exc.detail)
        if d.get("error_kind") == "network_busy":
            return busy
        if exc.status_code == 422 and isinstance(exc.detail, str):
            # The route's refusal for a network with no reliability diagram.
            return {"ram": {"state": "refused", "message": exc.detail}}
        if d:
            return {"ram": {"state": "unreadable", "message": str(d.get("message") or "")}}
        return {"ram": {"state": "unknown", "message": ""}}
    except (OSError, ValueError):
        logger.warning("reports: reliability model not read", exc_info=True)
        return {"ram": {"state": "unreadable", "message": ""}}


def _staged(chain: dict[str, Any]) -> bool | None:
    """Whether the network behind ``study_chain.chain_state`` has investment periods; None when it was not read."""
    from services import study_chain

    network = chain.get("network")
    if not network or network.get("note") == study_chain.NOT_OPEN:
        return None
    return bool(network.get("staged"))


def _study_record_sources(project: AuthorizedProject, d: pathlib.Path, *, staged: bool | None = False,
                          scheduled: bool = False) -> dict[str, Any]:
    """The two stored records the study chapters print as stored (DC chain 33): the latest intent comparison's
    BESS requirement table (one locked read of the in-memory record, keyed on this project; nothing is started or
    recomputed) and the study-chain RAM stage record file. No file is no source; one that cannot be read is
    ``{"record": None}``, which the chapter says in words. ``staged``: the network has investment periods, so a RAM
    record without them reads as out of date; ``scheduled``: it has one period and a connection schedule, so one
    that did not count it does."""
    import json

    from services.compare import intent_jobs

    out: dict[str, Any] = {"bess_record": intent_jobs.bess_requirements(project.uuid)}
    path = d / "scenario_bundle_ram.json"
    if path.is_file():
        try:
            record = json.loads(path.read_bytes().decode("utf-8"))
        except (OSError, ValueError, RecursionError):   # UnicodeDecodeError is a ValueError; deep nesting recurses
            logger.warning("reports: RAM stage record not read", exc_info=True)
            record = None
        out["ram_record"] = {"record": record if isinstance(record, dict) else None,
                             **({} if staged is False else {"staged": staged}),
                             **({"scheduled": True} if scheduled else {})}
    return out


def _study_load_sources(project: AuthorizedProject, d: pathlib.Path) -> dict[str, Any]:
    """The inputs chapter's rows (the route's own payload) and the high-resolution load chapter's stored
    smoothing run (DC chain 33). A read that fails is an empty source, which each chapter states as not
    established; the smoothing run is read only for the project open in the foreground."""
    from types import SimpleNamespace

    from routers import campus_electrical, study_chain as study_chain_router
    from services.pypsa_service import PyPSAService

    out: dict[str, Any] = {}
    try:
        out["study_assumptions"] = study_chain_router.assumptions_payload(project)
    except HTTPException as exc:                # network_busy: say so in the report
        logger.warning("reports: assumptions not read: %s", exc.detail)
        out["study_assumptions"] = {}
    except (OSError, ValueError):               # as the study chain above: stated, with its cause in the log
        logger.warning("reports: assumptions not read", exc_info=True)
        out["study_assumptions"] = {}
    ctx = PyPSAService.get_active_context()
    if getattr(ctx, "loaded_project", None) != project.name or getattr(ctx, "network", None) is None:
        out["dc_load"] = {"message": "Open the project to read its load run."}
        return out
    from services.adequacy.grid_readiness import RampUnreadable, connection_ramp
    from services.dc_cooling_plant import CoolingPlantUnreadable
    from services.solver import load_smoothing_view as v

    row = SimpleNamespace(name=project.name, storage_path=str(d), project_kind=None,
                          org_id=project.org_id, id=project.uuid)
    try:
        out["dc_load"] = campus_electrical._quiet_read(
            ctx, lambda n, tz: v.state_view(d, n, connection_ramp(row), timezone=tz))
    except RampUnreadable as exc:
        out["dc_load"] = {"message": f"The load run was not checked. {exc}"}
    except CoolingPlantUnreadable as exc:
        logger.warning("reports: load run not read, cooling plant unreadable: %s", exc, exc_info=True)
        out["dc_load"] = {"message": "The load run could not be checked: the cooling plant's figures "
                                     "cannot be read."}
    except (HTTPException, v.RunChanged) as exc:
        logger.warning("reports: load run not read: %s", exc)
        out["dc_load"] = {"message": "The load run could not be read just now."}
    return out


def _current_chapter_sources(project: AuthorizedProject) -> dict[str, Any]:
    """
    The investment-case and island chapters' sources (`services/reports/
    chapters`, D8), as `collect_evidence` keywords: the stored investment
    case report and its staleness when one is stored; the campus island
    report and the GFM settings when the project has island data on disk (an
    island sidecar or a campus frequency check). Neither → no chapter, so the
    report of any other project keeps its evidence. A hub project (one with
    the template's ``eh_template.json`` beside a saved network) also gets the
    grid-readiness scorecard (DC grid readiness 02); a scorecard that cannot
    be read is a chapter stated not established.
    """
    from types import SimpleNamespace

    from routers import results as results_router
    from services.finance.investment_case_runner import case_source_unrecorded
    from services.pypsa_service import PyPSAService

    out: dict[str, Any] = {"figures_format": FIGURES_FORMAT}
    try:
        body = results_router.get_investment_case_report(detail="full")
        if getattr(body, "status_code", None) != 204 and isinstance(body, dict):
            out["ic_report"] = body
            if case_source_unrecorded(body):
                out["figures_format"] = None
            status = results_router.get_investment_case()
            out["ic_stale"] = bool(((status or {}).get("report") or {}).get("stale")) \
                if isinstance(status, dict) else None
    except HTTPException as exc:
        logger.info("reports: no investment case for this project: %s", exc.detail)
    except (AttributeError, TypeError, ValueError):         # malformed: stated as not established
        logger.warning("reports: the stored investment case could not be read", exc_info=True)
        out.update(figures_format=None, ic_report={}, ic_stale=None)
    d = pathlib.Path(project.directory)
    from services.flow_service import read_template

    template = read_template(d)
    if template is not None:
        out["template_ledger"] = template
        # A generation-only plant with no load (template-e2e 27): no reliability chapters.
        from services.flow_scope import no_verdict_site, project_no_load

        if project_no_load(d, template):
            out["no_reliability"] = True
        # A site type with no reliability verdict (RPT-04): no chapter or caveat
        # for a study it does not offer, unless one was run and stored (either kind).
        elif no_verdict_site(template) and _current_eh_report() is None \
                and not _study_run(_current_study_report()):
            out["no_reliability"] = True
        # What the last study run assumed (template-e2e 08), from its record;
        # a record from before the list existed, or a stored study report
        # whose record is gone, says "not recorded".
        # The study record is the open project's; another project's is not read.
        try:
            is_open = str(PyPSAService.get_active_context().project_uuid or "") \
                == str(getattr(project, "uuid", ""))
        except Exception:                                   # noqa: BLE001 - no open project
            is_open = False
        if is_open:
            from services.reports.chapters import load_growth_rows

            try:
                from services.workflow_tools import solve_freshness

                growth = load_growth_rows(PyPSAService.get_active_context().solver_state["solver_config"],
                                          bool(solve_freshness().get("results_current")))
            except Exception:                               # noqa: BLE001 - say so in the report
                logger.warning("reports: the load growth settings could not be read", exc_info=True)
                growth = {"unreadable": True}
            if growth:
                out["load_growth"] = growth
        record = results_router._state.get("eh_study") or {}
        if is_open and record.get("report") is not None:
            out["run_assumptions"] = {"recorded": "assumptions" in record,
                                      "rows": record.get("assumptions") or []}
        elif is_open and _current_eh_report() is not None:
            out["run_assumptions"] = {"recorded": False, "rows": []}
    if template is not None:
        # The Study chain's stages, as GET /study-chain returns them (DC chain 33); a chain that cannot be
        # read is a chapter stated not established.
        from services import study_chain

        try:
            out["study_chain"] = study_chain.chain_state(
                d, study_chain.network_probe(project.name, project.registry_key))
        except (OSError, ValueError):
            # chain_state returns problems and BUSY rather than raising; a real read failure is stated as
            # not established, with its cause in the log. Any other error is a bug and surfaces.
            logger.warning("reports: study chain not read", exc_info=True)
            out["study_chain"] = {}
        out.update(_study_load_sources(project, d))
        out.update(_study_time_base_source(project))
        out.update(_study_ram_source(project))
        out.update(_study_record_sources(project, d, staged=_staged(out["study_chain"]),
                                         scheduled=bool((out["study_chain"].get("network") or {}).get("scheduled"))))
    if (d / "island_config.json").is_file() \
            or (d / "campus_electrical" / "run" / "campus_freq_events.csv").is_file():
        import importlib

        from services import campus_island_report

        row = SimpleNamespace(name=project.name, storage_path=str(d), project_kind=None,
                              org_id=project.org_id, id=project.uuid)
        island: dict[str, Any] = {"report": None, "gfm": None}
        readers = [("report", campus_island_report.island_report)]
        try:                                    # the GFM settings service (GFM-b, #303)
            readers.append(("gfm", importlib.import_module("services.campus_island_tuning").get_settings))
        except ModuleNotFoundError:
            pass
        for key, read in readers:
            try:
                island[key] = read(row)
            except Exception as exc:                        # noqa: BLE001 - stated as not established
                logger.info("reports: island %s not read: %s", key, exc)
        out["island"] = island
    if _is_hub_project(d):
        from services.adequacy.grid_readiness import grid_readiness_for

        row = SimpleNamespace(name=project.name, storage_path=str(d), project_kind=None,
                              org_id=project.org_id, id=project.uuid)
        try:
            # The saved project, as the report's other chapters read it (walkthrough 04).
            out["grid_readiness"] = grid_readiness_for(row, source="saved")
        except Exception as exc:                            # noqa: BLE001 - stated as not established
            logger.info("reports: grid readiness not read: %s", exc)
            out["grid_readiness"] = {}
    if followed := _campus_file_lines(d, project):
        # once: in the scorecard's chapter, or the island's where there is no scorecard
        chapter = next((out[k] for k in ("grid_readiness", "island") if out.get(k)), None)
        if chapter is not None:
            chapter["campus_follow"] = followed
    risk = _grid_risk_source(project, d)
    if risk is not None:
        out["grid_risk"] = risk
    out["integrated_design"] = _design_source(project)
    from services.network_read import NetworkBusy
    from services.reports import network_chapters

    try:
        network = network_chapters.read_sources(d)
    except NetworkBusy:
        raise                                               # AA 39: busy is not "not established"
    except Exception as exc:                                # noqa: BLE001 - stated as not established
        logger.info("reports: network chapters not read: %s", exc)
        network = None
    if network is not None:
        out["network"] = network
    return out


def _campus_file_lines(d: pathlib.Path, project: AuthorizedProject) -> list[str]:
    """What the last campus run took from the solve and what it kept of the campus file (GridSpine coherence 02)."""
    if not (d / "campus_electrical" / "run").is_dir():
        return []
    from types import SimpleNamespace

    from services import campus_follow

    return campus_follow.run_texts(SimpleNamespace(name=project.name, storage_path=str(d), project_kind=None,
                                                   org_id=project.org_id, id=project.uuid))


def _design_source(project: AuthorizedProject) -> dict:
    """The stored integrated design. Its read never waits, and "unknown" can only mean that a change was in flight:
    then once more after it (``NetworkBusy`` when it does not end)."""
    from services import study_chain
    from services.network_read import WAIT_S, NetworkBusy, ctx_read

    most = integrated_design_chapter.MOST_INPUTS
    found = stored_design(project, most_inputs=most)
    if found["state"] == "unknown":
        ctx = study_chain._resident(project.name, project.registry_key)
        if ctx is not None:
            if not ctx.mutation_lock.acquire(timeout=WAIT_S):
                raise NetworkBusy()
            ctx.mutation_lock.release()
            ctx_read(ctx, lambda _: None)
            found = stored_design(project, most_inputs=most)
    return found


def _grid_risk_source(project: AuthorizedProject, d: pathlib.Path) -> dict | None:
    """The grid risk to production section (grid-to-process 13) when ``project`` is the open one (its network is
    the session's): the payload, or None (another project open, or no process unit: no chapter). The project is
    already authorized (``ProjectAccessDep``)."""
    from types import SimpleNamespace

    from routers.results import grid_risk_production_of
    from services.network_read import NetworkBusy, ctx_read
    from services.pypsa_service import PyPSAService
    from services.solver.process_uc import process_mask

    def read_links(n):
        links = getattr(n, "links", None)
        return None if links is None else links.copy()

    try:
        ctx = PyPSAService.get_active_context()
        if str(ctx.project_uuid or "") != str(project.uuid):
            return None
        links = ctx_read(ctx, read_links)  # AA 39: through the context's write epoch
    except NetworkBusy:
        raise                                               # busy is not "no chapter"
    except Exception:                                       # noqa: BLE001 - no open project: no chapter
        return None
    if links is None or links.empty or not process_mask(links).any():
        return None                                         # no process unit: the section is omitted
    row = SimpleNamespace(name=project.name, storage_path=str(d), project_kind=None,
                          org_id=project.org_id, id=project.uuid)
    try:
        out = grid_risk_production_of(row, str(project.uuid))
    except Exception as exc:                                # noqa: BLE001 - stated as not established
        logger.info("reports: grid risk to production not read: %s", exc)
        return {}
    return None if out.get("omitted") == "no_process_unit" else out


def _current_evidence(project: AuthorizedProject) -> tuple[Evidence, dict | None]:
    """
    The session's current evidence — the EH reference design (204 → None),
    the adequacy study report and the project's FMEA worksheet through
    `collect_evidence` — plus the raw EH report the figure renderer reads.
    ONE reader for the evidence-only POST and `GET …/evidence_hash`, so the
    hash the badge compares against is the hash a report made now would carry.
    """
    from services.adequacy.worksheet import load_worksheet
    from services.reports.evidence import collect_evidence

    eh_report = _current_eh_report()
    study_report = _current_study_report()
    worksheet = load_worksheet(project.directory)
    evidence = collect_evidence(study_report=study_report, eh_report=eh_report,
                                worksheet=worksheet, **_current_chapter_sources(project))
    return evidence, eh_report


def _open_project_uuid() -> str:
    from services.pypsa_service import PyPSAService

    try:
        return str(PyPSAService.get_active_context().project_uuid or "")
    except Exception:                                       # noqa: BLE001 - no session context
        return ""


def _require_open(
    project: AuthorizedProject,
    why: str = "A report is written from the open project",
    then: str = "create the report",
) -> None:
    """409 `project_not_open` unless the session holds this project. A report's
    evidence, a chart's solve and a job's run record are the session's, so
    they would cross between this project and the open one, where the members
    of each read them. `why` and `then` word the refusal for the route."""
    if _open_project_uuid() != str(project.uuid):
        raise HTTPException(409, {
            "error_kind": "project_not_open",
            "message": f"{why}, and {project.name} is not open here. "
                       f"Open it, then {then}."})


@contextlib.contextmanager
def open_project_view(project: AuthorizedProject):
    """The open project's own view while a report's figures are read. A project switch elsewhere does
    not reach it; one made inside it answers `_require_open`'s 409, before anything is stored."""
    from services.pypsa_service import PyPSAService
    from services.workflow_tools import _isolated

    with _isolated(PyPSAService.get_active_context()):
        yield
        _require_open(project)


@router.post("/{name}/reports")
def create_report(body: CreateReportBody,
                  project: AuthorizedProject = ProjectAccessDep,
                  db: DBSession = Depends(get_db),
                  user: User | None = Depends(optional_user)) -> dict:
    """
    Build and store the evidence-only report (v1) from the session's current
    result state. Returns the `ReportMeta` fields plus `document`.
    """
    if body.mode != "evidence_only":
        raise HTTPException(400, {
            "error_kind": "report_mode_not_supported",
            "message": f"Report mode {body.mode!r} is not available yet: "
                       "generation lands in phase 2. Use mode 'evidence_only'.",
        })
    _check_lock(project, db, user)
    _require_open(project)

    with open_project_view(project):
        evidence, eh_report = _current_evidence(project)
        figure_pngs = _render_figures(eh_report, project.directory, charts=not assistant_strict_active(),
                                      evidence=evidence)
    return store_evidence_only_report(project, evidence, figure_pngs, body.title)


def store_evidence_only_report(project: AuthorizedProject, evidence: Evidence,
                               figure_pngs: dict, title: str | None,
                               option_ranking: Any = None) -> dict:
    """Build the evidence-only document from `evidence`, store it as v1 with
    its figures and return the `ReportMeta` fields plus `document`. The one
    builder behind `POST /{name}/reports` and the no-LLM `Generate report`."""
    from services.reports.assemble import DEFAULT_TITLE, evidence_only_document

    title = (title or "").strip() or f"{DEFAULT_TITLE} — {project.name}"
    doc = evidence_only_document(evidence, title=title,
                                 report_id=store.new_report_id(),
                                 figure_pngs=figure_pngs, option_ranking=option_ranking)
    if option_ranking is not None:
        doc = doc.model_copy(update={"variant": option_ranking.meta()})
    try:
        meta = store.create_report(project.directory, doc)
        for figure_id, png in figure_pngs.items():
            if figure_id in doc.figures:
                store.write_figure(project.directory, doc.report_id, figure_id, png)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    stored = store.load_report(project.directory, doc.report_id)
    return {**meta.model_dump(), "document": stored.model_dump()}


def _stale(doc, reason: str, message: str) -> HTTPException:
    return HTTPException(409, {
        "error_kind": "report_stale",
        "reason": reason,
        "version": doc.version,
        "message": message,
        "hint": "generate the report again, then export",
    })


def _refuse_stale(project: AuthorizedProject, doc) -> None:
    """409 `report_stale` when this version cannot be shown to match the study
    now (owner decision LC48B-STALE-1); nothing is rendered or saved. The
    `reason` says which:

    - `no_evidence_hash`: the version stored no hash, so it cannot be compared;
    - `project_not_open`: the evidence is read from the session, which holds
      another project (or none), so the comparison would be with the wrong
      project's study (GK B F1 on #1514);
    - `evidence_unreadable`: reading the evidence now failed;
    - `study_changed`: its stored `evidence_hash` is not the hash of the
      project's evidence now, the comparison the viewer shows as "evidence
      changed since vN".

    The process holds one open project per session, so the session's evidence
    is the open project's (single-process reading, GK B N2)."""
    from services.reports.evidence import evidence_hash

    if not doc.evidence_hash:
        raise _stale(doc, "no_evidence_hash",
                     f"Version {doc.version} of this report stored no evidence hash, so it "
                     "cannot be checked against the study.")
    if _open_project_uuid() != str(project.uuid):
        raise _stale(doc, "project_not_open",
                     f"Version {doc.version} is checked against the open project's study, "
                     f"and {project.name} is not the open project; open it, then export.")
    from services.network_read import NetworkBusy

    try:
        evidence, _eh_report = _current_evidence(project)
        now = evidence_hash(evidence)
    except NetworkBusy:
        raise                                               # AA 39: busy, not stale; try again
    except Exception as exc:                                # noqa: BLE001 - stated, never a 500
        logger.warning("reports: evidence not read for the stale check: %s", exc, exc_info=True)
        raise _stale(doc, "evidence_unreadable",
                     f"The study's evidence could not be read, so version {doc.version} "
                     "cannot be checked against it.") from exc
    if doc.evidence_hash != now:
        raise _stale(doc, "study_changed",
                     f"Version {doc.version} of this report was written before the "
                     "study changed, so its figures no longer match the project.")


@router.post("/{name}/reports/{report_id}/export")
def export_report(report_id: str, body: ExportReportBody,
                  project: AuthorizedProject = ProjectAccessDep,
                  db: DBSession = Depends(get_db),
                  user: User | None = Depends(optional_user)) -> dict:
    """
    Render one version of a report to `.docx` and save it as an `agent_export`
    upload of the project, so it shows as a chip and downloads through the
    existing blob route. Returns the `UploadMeta` dict.

    WP11: the version's bound template (`template_file_id`) is honoured — a
    tagged one is filled (400 `tagged_render_error` when a tag cannot be), an
    untagged one gets its body rebuilt from the stored mapping plan (or the
    code-only default mapping when none was accepted); no template → the
    default writer, unchanged.

    WP13: `format: "pdf"` converts the rendered `.docx` with LibreOffice —
    501 `pdf_not_available` when it is not on PATH (checked BEFORE the lock
    and the render, so a host without it answers the same whatever the
    state), 500 `pdf_conversion_failed` with the head of stderr when the
    conversion fails — and saves the PDF as the `agent_export` upload.
    """
    from services import upload_service
    from services.reports.docx_writer import DOCX_MIME

    try:
        store.validate_report_id(report_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    if body.format == "pdf" and not pdf.pdf_available():
        raise HTTPException(501, {
            "error_kind": "pdf_not_available",
            "message": "PDF export needs LibreOffice (soffice) on this host's PATH, "
                       "and it is not installed here. Export the .docx instead.",
        })
    _check_lock_unless_viewer(project, db, user)
    try:
        doc = store.load_report(project.directory, report_id, body.version)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    _refuse_stale(project, doc)
    figure_bytes: dict[str, bytes] = {}
    for figure_id in doc.figures:
        try:
            figure_bytes[figure_id] = store.figure_path(
                project.directory, report_id, figure_id).read_bytes()
        except (store.ReportStoreError, OSError):
            continue  # the writer states the figure was not produced
    template: bytes | None = None
    plan: dict | None = None
    if doc.template_file_id is not None:
        template, _upload = _template_upload(project, doc.template_file_id)
        meta = store.load_meta(project.directory, report_id)
        mark = meta.settings_unrecorded or {}
        if "mapping_plan" in mark.get("fields", ()):
            # 07f-b (GK B E2, F1): the meta's one mapping is null while marked, and
            # every version's export reads it (E5), so any version is refused:
            # never the code-only default in its place, unsaid.
            raise HTTPException(409, {
                "error_kind": "report_settings_unrecorded",
                "message": f"The template mapping of version {mark.get('version')} was not "
                           "recorded (its write stayed busy), and every export reads the "
                           "report's latest mapping. Map the template again, then export.",
            })
        plan = meta.mapping_plan
        if (plan is not None and doc.version < meta.latest_version
                and templates.read_outline(template).mode != "tagged"):
            # The meta keeps one mapping plan, the latest version's; none is stored per
            # version, so an older version would borrow a plan made for a later outline.
            raise HTTPException(409, {
                "error_kind": "report_settings_unrecorded",
                "message": f"The template mapping that applied to version {doc.version} was not "
                           "kept: the report stores only its latest mapping "
                           f"(version {meta.latest_version}). Export the latest version, or "
                           "map the template again.",
            })
    if body.format == "pdf":
        # DC 51: no source code or detailed formulation reaches a delivered PDF.
        from services.reports import deliverable_check

        if findings := deliverable_check.check(doc):
            raise HTTPException(422, {
                "error_kind": "report_not_deliverable_safe",
                "message": deliverable_check.refusal_text(findings),
                "sections": sorted({f.section_id for f in findings}),
            })
    try:
        data, _mode = templates.render_with_template(
            doc, template, figure_bytes=figure_bytes, plan=plan)
    except templates.TaggedRenderError as exc:
        raise HTTPException(400, {
            "error_kind": "tagged_render_error",
            "message": f"The template's tags could not be filled: {exc}",
        }) from exc
    except templates.TemplateReadError as exc:
        raise _template_unreadable(exc) from exc
    strict = assistant_strict_active()
    docx = data
    ext, mime = (".pdf", pdf.PDF_MIME) if body.format == "pdf" else (".docx", DOCX_MIME)
    if body.format == "pdf":
        try:
            data = pdf.convert_docx_to_pdf(data)
        except pdf.PdfConversionError as exc:
            logger.warning("reports: pdf conversion failed for %s v%s: %s",
                           report_id, doc.version, exc)
            raise HTTPException(500, {
                "error_kind": "pdf_conversion_failed",
                "message": f"LibreOffice could not convert the document to PDF: {exc}. "
                           "The .docx export still works.",
            }) from exc
    target = (body.filename or "").strip() or f"report_{report_id}_v{doc.version}{ext}"
    if not target.lower().endswith(ext):
        target += ext
    if strict:
        # AA-05 S4b (GK B X1): render, convert, check the disclosures, then
        # the quarantine, then seal. No unsealed upload exists on this path.
        _check_disclosures(doc, docx)
        from services.reports.sealed_export import publish_sealed_report

        return publish_sealed_report(project, doc, body.format, data, target, mime,
                                     figure_bytes=figure_bytes, template=template, plan=plan)
    meta = upload_service.add_upload(project.name, data, target, mime,
                                     kind="agent_export", project_dir=project.directory)
    return meta.model_dump()


def _check_disclosures(doc: Any, data: bytes) -> None:
    """AA-05 S4 (P4, V5): an assistant export carries every required
    disclosure of the stored version it renders, or is refused (409) before
    anything is saved. The PDF is checked on the Word document it converts."""
    from services.reports.docx_reader import body_text

    try:
        text = body_text(data)
        lost = missing_disclosures(disclosure_texts(doc), text)
    except Exception:  # noqa: BLE001 -- fail closed: an export that cannot be read back is not shown complete
        logger.warning("reports: the export could not be read back for its disclosure check")
        lost = ["(unreadable export)"]
    if lost:
        raise HTTPException(409, {
            "error_kind": "report_disclosure_missing",
            "message": f"The export lost {len(lost)} required disclosure(s) of this report version; "
                       "nothing was saved.",
        })


# ── WP11: user templates ────────────────────────────────────────────────────

class BindTemplateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    file_id: str | None = None


def _template_unreadable(exc: Exception) -> HTTPException:
    return HTTPException(400, {
        "error_kind": "template_unreadable",
        "message": f"The template could not be read as a Word document: {exc}",
    })


def _template_upload(project: AuthorizedProject, file_id: str) -> tuple[bytes, Any]:
    """
    The template's bytes and `UploadMeta`. 404 `upload_not_found` is the
    upload service's own (also for a bound file deleted since); a file that
    is neither of kind `report_template` nor a `.docx` by MIME is 400
    `template_not_a_template`.
    """
    from services import upload_service

    meta = upload_service.get_upload_meta(project.name, file_id, project_dir=project.directory)
    if meta.kind != templates.REPORT_TEMPLATE_KIND and meta.mime != templates.DOCX_MIME:
        raise HTTPException(400, {
            "error_kind": "template_not_a_template",
            "message": f"Upload {file_id} ({meta.filename}, {meta.mime}) is not a report "
                       "template: upload a .docx with ?kind=report_template.",
        })
    data = upload_service.get_upload_bytes(project.name, file_id, project_dir=project.directory)
    return data, meta


def _outline_or_400(data: bytes) -> TemplateOutline:
    try:
        return templates.read_outline(data)
    except templates.TemplateReadError as exc:
        raise _template_unreadable(exc) from exc


def _resolve_template(project: AuthorizedProject, file_id: str) -> tuple[bytes, TemplateOutline]:
    """One call for the routes and the job router: bytes + outline, or the 4xx."""
    data, _meta = _template_upload(project, file_id)
    return data, _outline_or_400(data)


def _latest_or_404(project: AuthorizedProject, report_id: str) -> ReportDocument:
    try:
        store.validate_report_id(report_id)
        return store.load_report(project.directory, report_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc


def _no_template() -> HTTPException:
    return HTTPException(400, {
        "error_kind": "no_template",
        "message": "This report has no template bound; bind one with "
                   "POST …/template {file_id} (or set_report_template) first.",
    })


def _template_not_untagged(mode: str | None) -> HTTPException:
    return HTTPException(400, {
        "error_kind": "template_not_untagged",
        "message": f"The bound template is {mode or 'not untagged'}: a tagged template "
                   "fills its own tags and needs no mapping plan.",
    })


def _bound(project: AuthorizedProject, doc: ReportDocument) -> tuple[bytes, TemplateOutline]:
    """The bound template of `doc` (bytes + outline), or 400 `no_template`."""
    if doc.template_file_id is None:
        raise _no_template()
    return _resolve_template(project, doc.template_file_id)


@router.post("/{name}/reports/{report_id}/template")
def bind_template(report_id: str, body: BindTemplateBody,
                  project: AuthorizedProject = ProjectAccessDep,
                  db: DBSession = Depends(get_db),
                  user: User | None = Depends(optional_user)) -> dict:
    """
    Bind an upload as the report's template (`file_id`), or unbind it (null).

    The binding is a NEW VERSION of the document with `template_file_id`
    set — a version file is never rewritten — unless the same file is already
    bound (then nothing changes). The meta records the mode and the detected
    language; a change of template clears the stored mapping plan (its
    heading indices belong to the old outline). Edit-lock checked, like the
    evidence-only POST. 409 `report_version_conflict` when another writer saved
    a version after this one read its base (nothing written).
    """
    doc = _latest_or_404(project, report_id)
    _check_lock(project, db, user)
    if body.file_id is None:
        if doc.template_file_id is not None:
            try:
                store.save_version(project.directory,
                                   doc.model_copy(update={"template_file_id": None}),
                                   expected_base=doc.version)
                store.update_meta(project.directory, report_id, template_mode=None,
                                  template_language=None, mapping_plan=None)
            except store.ReportStoreError as exc:
                raise _http(exc) from exc
        return {"template_file_id": None, "mode": None, "language": None, "outline": None}

    data, outline = _resolve_template(project, body.file_id)
    changed = doc.template_file_id != body.file_id
    try:
        if changed:
            store.save_version(project.directory,
                               doc.model_copy(update={"template_file_id": body.file_id}),
                               expected_base=doc.version)
        meta_updates: dict[str, Any] = {"template_mode": outline.mode,
                                        "template_language": outline.language}
        if changed:
            meta_updates["mapping_plan"] = None
        store.update_meta(project.directory, report_id, **meta_updates)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    return {"template_file_id": body.file_id, "mode": outline.mode,
            "language": outline.language, "outline": outline.model_dump()}


@router.get("/{name}/reports/{report_id}/template")
def get_template(report_id: str,
                 project: AuthorizedProject = ProjectAccessDep) -> dict:
    """The bound template's outline and the stored plan; all null when none is bound."""
    doc = _latest_or_404(project, report_id)
    if doc.template_file_id is None:
        return {"template_file_id": None, "mode": None, "language": None,
                "outline": None, "plan": None}
    _data, outline = _resolve_template(project, doc.template_file_id)
    meta = store.load_meta(project.directory, report_id)
    return {"template_file_id": doc.template_file_id,
            "mode": meta.template_mode or outline.mode,
            "language": meta.template_language or outline.language,
            "outline": outline.model_dump(),
            "plan": meta.mapping_plan}


def _validated_plan(project: AuthorizedProject, doc: ReportDocument,
                    body: dict[str, Any]) -> tuple[dict[str, Any], TemplateOutline]:
    """
    The plan `put_template_plan` would store for `body`, with the bound
    template's outline: the pure half of the route (nothing is written), so
    the edit card shows exactly what the route stores.
    """
    _data, outline = _bound(project, doc)
    if outline.mode != "untagged":
        raise _template_not_untagged(outline.mode)
    raw = dict(body)
    strict = bool(raw.pop("strict", False))
    try:
        plan, notes = templates.sanitise_plan(raw, outline, doc)
    except templates.InvalidMappingPlan as exc:
        raise HTTPException(400, {
            "error_kind": "invalid_mapping_plan",
            "message": f"Not a mapping plan: {exc}",
            "notes": [str(exc)],
        }) from exc
    if strict and notes:
        raise HTTPException(400, {
            "error_kind": "invalid_mapping_plan",
            "message": "The plan refers to headings or sections the template or the "
                       "report does not have (strict mode refuses it): "
                       + "; ".join(notes),
            "notes": notes,
        })
    return plan, outline


@router.put("/{name}/reports/{report_id}/template/plan")
def put_template_plan(report_id: str, body: dict[str, Any],
                      project: AuthorizedProject = ProjectAccessDep,
                      db: DBSession = Depends(get_db),
                      user: User | None = Depends(optional_user)) -> dict:
    """
    Store a user-edited mapping plan (a `MappingPlan` as JSON), sanitised by
    the same rule the job applies: an entry the outline cannot place is
    dropped with a note. With `strict: true` in the body a plan that needed
    sanitising is refused instead (400 `invalid_mapping_plan` with the notes),
    so an editor can show the user what would be lost. 409
    `report_job_in_flight` while a report job runs: a mapping job stores its
    proposal when it finishes and would overwrite a plan saved meanwhile.
    """
    doc = _latest_or_404(project, report_id)
    _check_lock(project, db, user)
    if _job_slot_busy():
        raise HTTPException(409, {
            "error_kind": "report_job_in_flight",
            "message": "A report job is running — wait for it to finish (or abort "
                       "it) before saving a mapping plan; a mapping job would "
                       "overwrite it when it finishes.",
        })
    plan, _outline = _validated_plan(project, doc, body)
    try:
        store.update_meta(project.directory, report_id, mapping_plan=plan)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    return plan


# ── WP13: the round trip and the version diff ───────────────────────────────

class RoundTripBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    file_id: str
    bind_as_template: bool = True


def _http_version(exc: store.ReportStoreError) -> HTTPException:
    """A missing VERSION of an existing report → 404 `report_version_not_found`."""
    if isinstance(exc, store.ReportNotFound):
        return HTTPException(404, {
            "error_kind": "report_version_not_found",
            "message": f"{exc}. list_reports shows each report's latest_version.",
        })
    return _http(exc)


def _job_slot_busy() -> bool:
    """A report job is writing (or about to write) a version: the round trip must wait."""
    from routers.report_jobs import _state
    from services.pypsa_service import PyPSAService
    from services.reports.report_job import slot_is_busy

    with PyPSAService.get_solver_state_lock():
        return slot_is_busy(_state())


@contextlib.contextmanager
def _roundtrip_refusals(meta: Any, file_id: str, report_id: str):
    """The round trip's refusals as the route answers them (the edit card raises the same)."""
    try:
        yield
    except ImportError as exc:
        raise HTTPException(500, {
            "error_kind": "tool_error",
            "message": "The round trip is not available in this build "
                       "(services.reports.roundtrip is missing).",
        }) from exc
    except templates.TemplateReadError as exc:
        raise HTTPException(400, {
            "error_kind": "roundtrip_unreadable",
            "message": f"Upload {file_id} ({meta.filename}) could not be read as a "
                       f"Word document: {exc}. Export the report, edit the .docx in "
                       "Word and upload that file.",
        }) from exc
    except roundtrip_service.RoundTripNotAReport as exc:
        raise HTTPException(400, {
            "error_kind": "roundtrip_not_a_report",
            "message": f"Upload {file_id} ({meta.filename}) is not an edited copy of "
                       f"report {report_id}: {exc}. Nothing was merged.",
        }) from exc
    except store.ReportStoreError as exc:
        raise _http(exc) from exc


@router.post("/{name}/reports/{report_id}/roundtrip")
def roundtrip_report(report_id: str, body: RoundTripBody,
                     project: AuthorizedProject = ProjectAccessDep,
                     db: DBSession = Depends(get_db),
                     user: User | None = Depends(optional_user)) -> dict:
    """
    Merge an edited Word copy of the report (an upload, normally of kind
    `report_roundtrip`) back into it as the NEXT version, synchronously:
    tracked changes accepted, changed sections marked `user_edit` with their
    new text, comments stored as each section's `pending_instruction`, and
    the file bound as the report's template (unless `bind_as_template` is
    false) so the styling the user changed survives the next export.

    Returns `{report_id, version, result: RoundTripResult, template_file_id}`
    — `result.unmatched` lists content the reader could not place. Errors,
    all before anything is written: 404 `report_not_found` /
    `upload_not_found`, 400 `roundtrip_unreadable` (not a Word document),
    400 `roundtrip_not_a_report` (nothing matched a section), 409
    `project_locked`, 409 `report_job_in_flight`, and 409
    `report_version_conflict` when another writer saved a version after this
    one read its base (nothing written).
    """
    from services import upload_service

    _latest_or_404(project, report_id)
    _check_lock(project, db, user)
    if _job_slot_busy():
        raise HTTPException(409, {
            "error_kind": "report_job_in_flight",
            "message": "A report job is writing this project's reports — wait for "
                       "it to finish (or abort it) before merging an edited copy.",
        })
    meta = upload_service.get_upload_meta(project.name, body.file_id,
                                          project_dir=project.directory)
    data = upload_service.get_upload_bytes(project.name, body.file_id,
                                           project_dir=project.directory)
    with _roundtrip_refusals(meta, body.file_id, report_id):
        doc, result = roundtrip_service.run_round_trip(
            project.directory, report_id, data,
            bind_as_template=body.bind_as_template, file_id=body.file_id)
    return {
        "report_id": report_id,
        "version": doc.version,
        "result": result.model_dump(mode="json") if hasattr(result, "model_dump") else result,
        "template_file_id": doc.template_file_id,
    }


@router.get("/{name}/reports/{report_id}/versions/{a}/diff/{b}")
def diff_report_versions(report_id: str, a: int, b: int,
                         project: AuthorizedProject = ProjectAccessDep) -> dict:
    """
    Per-section change between two stored versions: `{a, b, sections:
    [{section_id, heading, change: unchanged|changed|added|removed,
    source_a, source_b, pending_instruction, comments}]}`. 404
    `report_version_not_found` when either version does not exist.
    """
    try:
        store.validate_report_id(report_id)
        store.load_meta(project.directory, report_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    try:
        a_doc = store.load_report(project.directory, report_id, a)
        b_doc = store.load_report(project.directory, report_id, b)
    except store.ReportStoreError as exc:
        raise _http_version(exc) from exc
    return {"a": a_doc.version, "b": b_doc.version,
            "sections": roundtrip_service.diff_versions(a_doc, b_doc)}


# ── comments → revisions (study harness 07c) ────────────────────────────────

class CommentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    anchor: dict
    #: 07g: the digest the caller read the report at; a newer latest version
    #: refuses the comment `revision_stale_base` (409). Omitted: no check.
    base_digest: str | None = None


class AddressBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_digest: str
    edit: dict


def _revision_http(exc: Exception) -> HTTPException:
    from services.reports import revisions

    if isinstance(exc, revisions.RevisionError):
        detail: dict = {"error_kind": exc.kind, "message": exc.message}
        if exc.reasons:
            detail["reasons"] = exc.reasons
        return HTTPException(exc.status, detail)
    return _http(exc)


def _validated(model: Any, value: Any, what: str) -> Any:
    from pydantic import TypeAdapter, ValidationError

    try:
        return TypeAdapter(model).validate_python(value)
    except ValidationError as exc:
        raise HTTPException(422, {
            "error_kind": f"invalid_{what}",
            "message": f"The {what} is not valid: {exc.errors()[0].get('msg')}",
        }) from exc


@router.get("/{name}/reports/{report_id}/comments")
def list_report_comments(report_id: str,
                         project: AuthorizedProject = ProjectAccessDep) -> dict:
    """The report's comments, oldest first, and the latest version's digest
    a revision is made against: `{report_id, latest_version, digest,
    comments}`. 409
    `report_comments_unreadable` when the stored file is malformed."""
    from services.reports import revisions

    try:
        store.validate_report_id(report_id)
        comments = revisions.load_comments(project.directory, report_id)
        latest = store.load_meta(project.directory, report_id).latest_version
        digest = store.version_sha256(project.directory, report_id, latest)
    except (revisions.RevisionError, store.ReportStoreError) as exc:
        raise _revision_http(exc) from exc
    return {"report_id": report_id, "latest_version": latest, "digest": digest,
            "comments": [c.model_dump(mode="json") for c in comments]}


@router.post("/{name}/reports/{report_id}/comments")
def add_report_comment(report_id: str, body: CommentBody,
                       project: AuthorizedProject = ProjectAccessDep,
                       db: DBSession = Depends(get_db),
                       user: User | None = Depends(optional_user)) -> dict:
    """Store a comment on one part of the latest version: `anchor` is
    `{section_id, block_index?}` or `{section_id, table_id}`. A comment on a
    part outside the closed edit set is stored open with its `reason`. 422
    `report_comment_anchor_invalid` when the anchor names nothing; 409
    `revision_stale_base` when `base_digest` is given and is not the latest
    version's digest."""
    from services.reports import revisions

    _latest_or_404(project, report_id)
    _check_lock_unless_viewer(project, db, user)
    text = body.text.strip()
    if not text or len(text) > revisions.MAX_COMMENT_CHARS:
        raise HTTPException(422, {
            "error_kind": "invalid_comment",
            "message": f"A comment is 1 to {revisions.MAX_COMMENT_CHARS} characters."})
    anchor = _validated(revisions.Anchor, body.anchor, "anchor")
    try:
        comment = revisions.add_comment(project.directory, report_id, text, anchor,
                                        user=getattr(user, "email", None),
                                        base_digest=body.base_digest)
    except (revisions.RevisionError, store.ReportStoreError) as exc:
        raise _revision_http(exc) from exc
    return comment.model_dump(mode="json")


@router.post("/{name}/reports/{report_id}/comments/{comment_id}/withdraw")
def withdraw_report_comment(report_id: str, comment_id: str,
                            project: AuthorizedProject = ProjectAccessDep,
                            db: DBSession = Depends(get_db),
                            user: User | None = Depends(optional_user)) -> dict:
    """Withdraw an open comment. 409 `report_comment_closed` when it is
    already addressed or withdrawn."""
    from services.reports import revisions

    _latest_or_404(project, report_id)
    viewer = _check_lock_unless_viewer(project, db, user)
    # A viewer may withdraw only their own comment (owner decision VIEWER-ROLE-1, Q3).
    if viewer:
        mine = [c for c in revisions.load_comments(project.directory, report_id)
                if c.comment_id == comment_id and c.created_by == getattr(user, "email", None)]
        if not mine:
            raise project_write_gate.refusal()
    try:
        comment = revisions.withdraw(project.directory, report_id, comment_id)
    except (revisions.RevisionError, store.ReportStoreError) as exc:
        raise _revision_http(exc) from exc
    return comment.model_dump(mode="json")


@router.post("/{name}/reports/{report_id}/comments/{comment_id}/address")
def address_report_comment(report_id: str, comment_id: str, body: AddressBody,
                           project: AuthorizedProject = ProjectAccessDep,
                           db: DBSession = Depends(get_db),
                           user: User | None = Depends(optional_user)) -> dict:
    """
    Address an open comment with one edit of the closed set, saved as the
    NEXT version against `base_digest` (the latest version's
    `version_sha256`). `edit` is `{kind: paragraph_text, md}`, `{kind:
    bullet_text, items}`, `{kind: table_text, caption, columns}` or `{kind:
    table_cells, rows}`. Returns `{comment, version, digest, document}`.

    409 `revision_stale_base` (another version came first, or the commented
    block changed; nothing written), 409 `report_comment_closed`, 409
    `report_job_in_flight`, 422 `report_revision_unsupported` with
    `reasons` (the comment stays open with them).
    """
    from services.reports import revisions

    _latest_or_404(project, report_id)
    _check_lock(project, db, user)
    if _job_slot_busy():
        raise HTTPException(409, {
            "error_kind": "report_job_in_flight",
            "message": "A report job is writing this project's reports; wait for it to "
                       "finish (or abort it) before revising.",
        })
    edit = _validated(revisions.Edit, body.edit, "edit")
    try:
        comment, doc = revisions.address(project.directory, report_id, comment_id,
                                         body.base_digest, edit)
    except (revisions.RevisionError, store.ReportStoreError) as exc:
        raise _revision_http(exc) from exc
    return {"comment": comment.model_dump(mode="json"), "version": doc.version,
            "digest": comment.revision.digest, "document": doc.model_dump(mode="json")}


# ── model-drafted revisions (study harness 07d) ────────────────────────────


class RunDraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str


def _own_run(project: AuthorizedProject, user: User | None, task_id: str) -> pathlib.Path:
    """The caller's own harness run in this project, named by the caller:
    never inferred from the report (SH-07). Anything else is
    `task_not_found` (404), the same bytes for every miss."""
    import json

    missing = HTTPException(404, {"error_kind": "task_not_found", "message": "No such run in this project."})
    try:
        canonical = str(uuid.UUID(task_id)) == task_id
    except (ValueError, TypeError):
        canonical = False
    if user is None or not canonical:
        raise missing
    # Realpath plus a prefix check: the run file must resolve directly inside
    # `assistant_tasks/` (the form CodeQL reads as a py/path-injection
    # barrier; the uuid check above is correct but not one it models).
    root = os.path.realpath(os.path.join(project.directory, "assistant_tasks"))
    target = os.path.realpath(os.path.join(root, f"{task_id}.json"))
    if not target.startswith(root + os.sep) or os.path.dirname(target) != root:
        raise missing
    path = pathlib.Path(target)
    try:
        task = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise missing from None
    if (not isinstance(task, dict) or task.get("version") != 3 or not task.get("run")
            or task.get("owner_id") != str(user.id) or task.get("project_id") != project.uuid):
        raise missing
    return path


def _draft_http(exc: Exception) -> HTTPException:
    from harness import run_revise

    if isinstance(exc, run_revise.DraftError):
        return HTTPException(exc.status, {"error_kind": exc.kind, "message": exc.message})
    return _revision_http(exc)


@router.post("/{name}/reports/{report_id}/comments/{comment_id}/drafts")
def request_revision_draft(report_id: str, comment_id: str, body: RunDraftBody,
                           project: AuthorizedProject = ProjectAccessDep,
                           db: DBSession = Depends(get_db),
                           user: User | None = Depends(optional_user)) -> dict:
    """
    Ask the named run (`task_id`, the caller's own, completed) to draft an
    edit for an open comment on the report that run made. Charges nothing:
    the harness drafts it on the run's own lease and budget, and nothing is
    applied until the draft's confirm. Returns the request row.

    404 `task_not_found`; 409 `revision_draft_not_run_report`,
    `revision_draft_run_state`, `revision_draft_limit`,
    `report_comment_closed`, `revision_stale_base`; 422
    `report_revision_unsupported`.
    """
    from harness import run_revise
    from services.reports import revisions

    _latest_or_404(project, report_id)
    _check_lock(project, db, user)
    path = _own_run(project, user, body.task_id)
    try:
        row = run_revise.request(path, project.directory, report_id, comment_id, by=str(user.id))
    except (run_revise.DraftError, revisions.RevisionError, store.ReportStoreError) as exc:
        raise _draft_http(exc) from exc
    return {"draft": row}


@router.post("/{name}/reports/{report_id}/drafts/{draft_id}/confirm")
def confirm_revision_draft(report_id: str, draft_id: str, body: RunDraftBody,
                           project: AuthorizedProject = ProjectAccessDep,
                           db: DBSession = Depends(get_db),
                           user: User | None = Depends(optional_user)) -> dict:
    """
    Apply the run's drafted edit as 07c's address does, against the digest
    the draft was made from. Returns `{comment, version, digest, document}`.

    404 `task_not_found`, `revision_draft_not_found`; 409
    `revision_draft_not_drafted`, `revision_stale_base`,
    `report_comment_closed`, `report_job_in_flight`; 422
    `report_revision_unsupported` with `reasons` (the comment stays open).
    """
    from harness import run_revise
    from services.reports import revisions

    _latest_or_404(project, report_id)
    _check_lock(project, db, user)
    if _job_slot_busy():
        raise HTTPException(409, {
            "error_kind": "report_job_in_flight",
            "message": "A report job is writing this project's reports; wait for it to "
                       "finish (or abort it) before revising.",
        })
    path = _own_run(project, user, body.task_id)
    try:
        comment, doc = run_revise.confirm(path, project.directory, draft_id, report_id=report_id,
                                          by=str(user.id))
    except (run_revise.DraftError, revisions.RevisionError, store.ReportStoreError) as exc:
        raise _draft_http(exc) from exc
    return {"comment": comment.model_dump(mode="json"), "version": doc.version,
            "digest": comment.revision.digest, "document": doc.model_dump(mode="json")}


@router.post("/{name}/reports/{report_id}/drafts/{draft_id}/discard")
def discard_revision_draft(report_id: str, draft_id: str, body: RunDraftBody,
                           project: AuthorizedProject = ProjectAccessDep,
                           db: DBSession = Depends(get_db),
                           user: User | None = Depends(optional_user)) -> dict:
    """Set a drafted edit aside; the comment stays open. 404
    `task_not_found`, `revision_draft_not_found`; 409
    `revision_draft_not_drafted`."""
    from harness import run_revise

    _check_lock(project, db, user)
    path = _own_run(project, user, body.task_id)
    try:
        row = run_revise.discard(path, draft_id, report_id=report_id, by=str(user.id))
    except run_revise.DraftError as exc:
        raise _draft_http(exc) from exc
    return {"draft": row}
