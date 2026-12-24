"""
Decision-study routes (guided investment study, MVP-1 S1).

Mounted at ``/api/projects/{name}/studies`` (``main.py``), before the
``projects`` router's ``/{name}`` catch-alls and with the same
``fs_permission.require_file_access`` router guard, because every handler
reads or writes under the projects root.

Authorisation is the PATH project's (review v1 B7):

* every handler takes ``ProjectAccessDep``, which resolves ``{name}`` inside
  the caller's org and ACL and raises **404**, never 403;
* ``{study_id}`` is looked up only inside that project's ``studies/``
  directory (``services/study/store.py``), so a real id addressed through
  another project is 404 — there is no global id index to leak through;
* writes call the check-only ``_check_project_lock`` against the PATH
  project; S4's run and abort will use ``_enforce_project_lock``.

The middleware's solver-in-flight gate exempts these routes by one anchored
pattern (``main._SOLVER_BLOCKING_EXEMPT_PATTERNS``, review v2 BC-3): a study
write never touches the resident network, and the gate reads the ACTIVE
project, which need not be this one. Neither middleware prefix list names
them.

Availability: on in local (single-user) mode, refused in auth (multi-user)
mode (``services.study.decision_studies_enabled``). The env flag that once
also had to be set was dropped in U3, after OPEN-ITEMS 1 closed. The refusal
is a router dependency, so it runs before the project is resolved and cannot
serve as an existence oracle.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, UTC
from types import SimpleNamespace
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import optional_user
from models.study import (
    MVP1_BASIS,
    MVP1_PERSPECTIVES,
    DecisionStudy,
    Fidelity,
    FinancialBasis,
    Perspective,
    StudyBudget,
)
from routers.deps import AuthorizedProject, ProjectAccessDep
from services.http_filenames import content_disposition
from services.study import decision_studies_enabled, store
from services.study import ledger as study_ledger
from services.study import library as study_library
from services.study import forks as study_forks
from services.study import packs
from services.study import questions as study_questions
from services.study import run_hashes
from services.study import runner as study_runner

logger = logging.getLogger(__name__)

def require_decision_studies_enabled() -> None:
    """
    Router dependency: refuse unless local mode.

    404, consistent with the non-member answer and with
    ``local_mode.reject_unless_local_mode``: where the surface is off it does
    not exist.
    """
    if not decision_studies_enabled():
        raise HTTPException(status_code=404, detail={
            "code": "decision_studies_unavailable",
            "message": (
                "Decision studies are not available in multi-user mode yet: a "
                "study builds and solves its own projects in the background, "
                "and that has not been reviewed for several users sharing one "
                "server. Use the desktop app."
            ),
        })


router = APIRouter(dependencies=[Depends(require_decision_studies_enabled)])


def _refuse_unless_enabled() -> None:
    """
    The same refusal, repeated inside every handler. House rule (see
    `_enforce_project_lock` and `chat_tools._route`): a handler called as a
    plain function skips its router dependencies, so the dependency alone
    protects HTTP and nothing else. Looked up on the module at call time so a
    test may replace it; `Depends` above captured the original.
    """
    require_decision_studies_enabled()

# Load-modify-save of one sidecar is not atomic across the threadpool; two
# per-step PATCHes to the same study must not drop each other's answers. The
# S4 runner's worker writes the same sidecar, so both take the store's lock.
_WRITE_LOCK = store.WRITE_LOCK


class StudyCreate(BaseModel):
    """
    ``question_id`` naming a question TEMPLATE (``services/study/questions``)
    creates the study's own base project (S4 M0), named ``project_name``
    (default: the study's name); any other id attaches a record to the path
    project and runs no pack.
    """

    model_config = ConfigDict(extra="forbid")

    question_id: str
    name: str = Field(min_length=1, max_length=120)
    intake: dict[str, Any] = Field(default_factory=dict)
    project_name: str | None = Field(default=None, min_length=1, max_length=64)


class RunRequest(BaseModel):
    """
    ``fidelity`` is recorded on every figure; both are 8760 h of one year in
    MVP-1 (spec decision 14 amended), the field exists for MVP-2.
    ``budget_solves`` caps the run's own campaign when none is open.
    """

    model_config = ConfigDict(extra="forbid")

    fidelity: Fidelity = Fidelity.quick_screen
    budget_solves: int | None = Field(default=None, ge=1, le=120)


class StudySettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    perspective: Perspective | None = None
    basis: FinancialBasis | None = None
    currency_year: int | None = Field(default=None, ge=1900, le=2200)


class StudyPatch(BaseModel):
    """
    Per-step apply (spec decision 18): each PATCH commits what it carries.

    ``intake`` merges key by key into the stored answers. With ``step``, the
    PATCH may only write that step's own key, so one step cannot overwrite
    another's answers.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    step: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_]{0,63}$")
    intake: dict[str, Any] | None = None
    settings: StudySettingsPatch | None = None


def _lock_target(project: AuthorizedProject) -> SimpleNamespace | None:
    """
    Adapt an `AuthorizedProject` into the shape `_check_project_lock` needs.

    Fourth copy of this adapter (`routers/adequacy_worksheet.py`,
    `routers/uploads.py`, `routers/snapshots.py` have the others), local for
    the reason they give: a sibling router should not import another's
    private helper. A non-uuid id cannot come from `require_project_access`,
    only from an in-process caller building the dataclass by hand.
    """
    try:
        return SimpleNamespace(id=uuid.UUID(project.uuid), name=project.name)
    except (TypeError, ValueError):
        return None


def _check_lock(db: DBSession, project: AuthorizedProject, user: User | None) -> None:
    from routers.projects import _check_project_lock

    target = _lock_target(project)
    if target is not None:
        _check_project_lock(db, target, user)


def _project_dir(project: AuthorizedProject):
    if not project.directory.is_dir():
        raise HTTPException(404, f"Project '{project.name}' not found")
    return project.directory


def _load(project: AuthorizedProject, study_id: str) -> DecisionStudy:
    try:
        study = store.load_study(_project_dir(project), study_id)
    except store.StudyNotFound:
        raise HTTPException(404, "Study not found") from None
    except store.StudyUnreadable:
        raise HTTPException(500, detail={
            "code": "study_unreadable",
            "message": "The study record on disk cannot be read.",
        }) from None
    return _adopt(study, project)


_COPIED_FINDINGS = "copied_record_findings_computed_on_the_origin_forks"


def _adopt(study: DecisionStudy, project: AuthorizedProject) -> DecisionStudy:
    """
    The containing project is the study's base project: a copy carried by a
    bundle import, a Save-As, a user scenario or a snapshot must not answer
    with its origin's uuid — nor with its origin's option forks, which the
    copy does not own (fork ownership is verified server-side too,
    `services/study/forks.py`; gate S1 SB-4). A copy's findings and report
    were computed on the origin's forks, so they are marked stale (gate S1
    re-gate carry); the first write persists the adoption. `pack_project`
    is left as it was, so a copy never runs the origin's pack.
    """
    if study.base_project == project.uuid:
        return study
    update: dict[str, Any] = {"base_project": project.uuid, "option_projects": []}
    if study.findings_ref or study.report_ref:
        update["stale"] = True
        update["stale_reasons"] = sorted(set(study.stale_reasons) | {_COPIED_FINDINGS})
    return study.model_copy(update=update)


def _save(project: AuthorizedProject, study: DecisionStudy) -> dict:
    try:
        store.save_study(_project_dir(project), study)
    except store.StudyTooLarge as exc:
        raise HTTPException(413, str(exc)) from None
    return _out(study)


def _out(study: DecisionStudy) -> dict:
    return study.model_dump(mode="json", by_alias=True)


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _refuse_outside_mvp1(settings: StudySettingsPatch | None) -> None:
    """
    A basis or perspective nothing downstream implements is refused, not
    stored and silently ignored (spec decision 7; plan honest scope).
    """
    if settings is None:
        return
    if (settings.perspective is not None
            and settings.perspective not in MVP1_PERSPECTIVES):
        raise HTTPException(422, (
            f"perspective {settings.perspective.value!r} is not implemented; "
            "MVP-1 models the site owner only."))
    if settings.basis is not None and settings.basis != MVP1_BASIS:
        raise HTTPException(422, (
            "MVP-1 reports on one basis only: real terms, pre-tax, without "
            "subsidy."))


def _variant_error(exc) -> HTTPException:
    return HTTPException(exc.status, {"error_kind": exc.kind, "message": exc.message})


def ranking_for_study(project: AuthorizedProject, study_id: str, db: DBSession,
                      variant: str, n: int | None):
    """The option ranking of a stored study report (business-case 19): the study's own
    figures, refused when the compare is stale (409 ``option_compare_stale``)."""
    from services.study import option_ranking as OR

    try:
        OR.check_request(variant, n)
    except OR.VariantError as exc:
        raise _variant_error(exc) from None
    study, report, cases, _ledger, _cash = _report_record(project, study_id)
    reasons = _report_stale(report, study, project, db)
    if reasons:
        raise HTTPException(409, {
            "error_kind": "option_compare_stale",
            "message": ("Out of date: the inputs changed after the last option compare. "
                        "Run the compare again to rank the options."),
            "stale_reasons": list(reasons)})
    try:
        ranking = OR.rank(OR.option_figures(report, cases), variant, n)
    except OR.VariantError as exc:
        raise _variant_error(exc) from None
    from dataclasses import replace
    from services.study import report as study_report
    return replace(ranking, study_id=study_id, money=study_report.money_unit(report))


def report_variants(project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db)) -> dict:
    """What the Reports dialog may offer: the newest study with an assembled report, how many
    of its options carry an NPV or an IRR, and whether its compare is stale."""
    from services.study import option_ranking as OR

    out: dict = {"study_id": None, "rankable_npv": 0, "rankable_irr": 0,
                 "stale": False, "stale_reasons": []}
    if not decision_studies_enabled():
        return out
    for study in sorted(store.list_studies(_project_dir(project)),
                        key=lambda s: s.updated_at, reverse=True):
        try:
            _study, report, cases, _l, _c = _report_record(project, study.study_id)
        except HTTPException:
            continue
        figs = OR.option_figures(report, cases)
        reasons = _report_stale(report, _study, project, db)
        return {"study_id": study.study_id,
                "rankable_npv": sum(f["npv"] is not None for f in figs),
                "rankable_irr": sum(f["irr"] is not None for f in figs),
                "stale": bool(reasons), "stale_reasons": list(reasons)}
    return out


@router.get("/")
def list_studies(project: AuthorizedProject = ProjectAccessDep) -> list[dict]:
    _refuse_unless_enabled()
    return [_out(_adopt(s, project)) for s in store.list_studies(_project_dir(project))]


@router.post("/", status_code=201)
def create_study(body: StudyCreate,
                 project: AuthorizedProject = ProjectAccessDep,
                 db: DBSession = Depends(get_db),
                 user: User | None = Depends(optional_user)) -> dict:
    """
    Create a study.

    * A question TEMPLATE id (S4 M0): a NEW base project is created for the
      study (`_create_pack_study`), holding the question pack's baseline
      network and the sidecar; the path project — the caller's current one —
      is only the authorisation and is never written.
    * Any other id: the record is attached to the path project (S1). Such a
      record runs no pack and cannot be run.
    """
    _refuse_unless_enabled()
    if study_questions.get_question(body.question_id) is not None:
        return _create_pack_study(body, project, db, user)
    _check_lock(db, project, user)
    now = _now()
    try:
        study = DecisionStudy(
            study_id=store.new_study_id(), name=body.name,
            question_id=body.question_id, base_project=project.uuid,
            intake=body.intake,
            created_by=str(user.id) if user is not None else None,
            created_at=now, updated_at=now,
        )
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False,
                                            include_context=False)) from None
    with _WRITE_LOCK:
        return _save(project, study)


# ── S8: what the guided flow's intake reads (no study needed) ────────────
#
# Declared before `/{study_id}` so `library` is never read as a study id.

class PreviewRequest(BaseModel):
    """An intake, answered or not; nothing is stored."""

    model_config = ConfigDict(extra="forbid")

    intake: dict[str, Any] = Field(default_factory=dict)


@router.get("/library")
def get_study_library(project: AuthorizedProject = ProjectAccessDep) -> dict:
    """
    The seed tariffs with their honesty notes AND the sentence behind each
    code (gate S2: the notes are shown wherever the tariff's name appears),
    the sector load profiles, the units an upload may be in, and the
    library's currency year. Read-only; the path project is the
    authorisation only.
    """
    _refuse_unless_enabled()
    library = _library_or_500()
    return {
        "library_version": library.finance.get("library_version"),
        "currency_year": int(library.finance["currency_year"]),
        "default_tariff_id": library.default_tariff_id,
        "tariffs": [t.model_dump(mode="json") for t in library.tariffs.values()],
        "load_profiles": packs.load_profiles(),
        "load_units": list(packs.LOAD_UNITS),
    }


def _not_established(code: str, message: str) -> dict:
    return {"status": "not_established", "error_kind": code, "message": message}


@router.post("/preview")
def preview_intake(body: PreviewRequest,
                   project: AuthorizedProject = ProjectAccessDep) -> dict:
    """
    The intake's load read EXACTLY as the pack will read it (an upload
    through `packs.parse_load_upload`: timestamps, unit, time-series QA; a
    sector profile scaled to its annual MWh) and the baseline bill on that
    load from the Investment Case engine (U2 WP8, gate C6:
    `engine_adapter.bill_meter` on the unsolved baseline pack, import = the
    load, export ≡ 0). The baseline is grid supply only, so its import IS
    the load and no solve is needed; the tariff is the intake's, with the
    defaults' seed values for the ledger rows it prices with (a study's own
    edits to those rows are not applied here). Nothing is written. An upload
    id resolves in the PATH project's uploads, the project a new study's
    upload is copied from and an existing study's runner reads.
    """
    import numpy as np
    import pandas as pd

    from services.study import engine_adapter as study_engine

    _refuse_unless_enabled()
    library = _library_or_500()
    intake = body.intake

    def resolve_upload(file_id: str) -> bytes:
        from services import upload_service
        try:
            return upload_service.get_upload_bytes(project.name, file_id,
                                                   project_dir=project.directory)
        except HTTPException:
            raise packs.PackError("load_upload_unresolved",
                                  f"no upload {file_id!r} in project {project.name!r}") from None

    load_out: dict[str, Any]
    series = None
    try:
        idx = packs.snapshots_for(intake)
        read = packs.read_intake_load(intake, idx, resolve_upload)
        series = pd.Series(read.values, index=idx)
        conn = packs._connection_mw(intake)
        load_out = {
            "status": "ok", "hours": int(len(read.values)), "unit": read.unit,
            "has_timestamps": read.has_timestamps,
            "annual_mwh": float(read.values.sum()), "peak_mw": float(read.values.max()),
            "connection_mw": conn,
            "peak_exceeds_connection": (conn is not None
                                        and float(read.values.max()) > conn + 1e-9),
            "notes": list(read.notes), "warnings": list(read.warnings),
        }
    except packs.PackError as exc:
        load_out = _not_established(exc.code, exc.message)

    if series is None:
        bill_out = _not_established(
            "load_not_established", "the bill needs the load; see the load's reason")
    else:
        try:
            question = study_questions.get_question("bess_at_site") or study_questions.BESS_AT_SITE
            ledger = study_library.seed_ledger(question, intake, library)
            tariff = packs.effective_tariff(intake, ledger, library, series.index)
            _t, tariff_notes = packs.intake_tariff(intake, library)
            baseline = packs.build_site_network(intake, ledger, "none", library=library,
                                                question=question,
                                                resolve_upload=resolve_upload)
            compiled = packs.option_commercial(intake, ledger, library, baseline.snapshots)
            bill = study_engine.bill_meter(baseline, compiled, series,
                                           np.zeros(len(baseline.snapshots)))
            bill_out = {"status": "ok", "bill": bill.model_dump(mode="json"),
                        "tariff": tariff.model_dump(mode="json"),
                        "notes": list(tariff_notes)}
        except (packs.PackError, study_library.LibraryError) as exc:
            bill_out = _not_established(getattr(exc, "code", "tariff_invalid"), str(exc))
    return {"load": load_out, "bill": bill_out}


@router.get("/{study_id}")
def get_study(study_id: str,
              project: AuthorizedProject = ProjectAccessDep) -> dict:
    _refuse_unless_enabled()
    return _out(_load(project, study_id))


def _refuse_bad_patch(body: StudyPatch) -> None:
    """The refusals that need no stored study: an unimplemented basis or perspective, the
    `csv_text` rule and the `step` rule."""
    _refuse_outside_mvp1(body.settings)
    load = (body.intake or {}).get("load")
    if isinstance(load, dict) and "csv_text" in load:
        # Gate S8 re-verification BC-S8-v2-2: `csv_text` carries a DRAFT's
        # file until creation writes it as an upload; a stored study reads
        # its load from an upload, never from text in its record.
        raise HTTPException(422, (
            "load.csv_text is only accepted while creating a study; upload the "
            "file and set load.upload_id instead"))
    if body.step is not None:
        if body.intake is None or set(body.intake) - {body.step}:
            raise HTTPException(422, (
                f"a PATCH for step {body.step!r} may only carry "
                f"intake[{body.step!r}]"))


def _patched_study(study: DecisionStudy, body: StudyPatch) -> DecisionStudy:
    """The study a PATCH would store, validated and re-seeded as the route does. Pure: no
    `updated_at`, no save. `patch_study` and the chat edit card both call it, so the card
    refuses what the route refuses."""
    data = study.model_dump(mode="json", by_alias=True)
    if body.name is not None:
        data["name"] = body.name
    if body.intake is not None:
        data["intake"] = {**data["intake"], **body.intake}
    if body.settings is not None:
        data.update(body.settings.model_dump(mode="json", exclude_unset=True))
    try:
        updated = DecisionStudy.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False,
                                            include_context=False)) from None
    if body.intake is not None and "tariff" in body.intake:
        _refuse_bad_tariff(updated.intake)
        if updated.ledger is not None:
            # Gate S2 [S9]: a tariff change re-seeds the stored ledger, so
            # its tariff rows (the demand-charge price, the energy level)
            # follow the new tariff; a user value that no longer applies
            # is flagged `needs_attention`, and the run refuses it.
            if (study.currency_year is not None
                    and not (body.settings and body.settings.currency_year is not None)
                    and updated.currency_year == study.currency_year
                    and study_ledger.money_years(study.ledger) == [study.currency_year]):
                # Money-year 03: as the ledger PUT re-seed (02), a study year
                # that followed the old ledger's money rows follows the pin;
                # a year the user set apart, or this PATCH sets, stays.
                updated = updated.model_copy(update={
                    "currency_year": int(_library_or_500().finance["currency_year"])})
            try:
                updated = updated.model_copy(update={
                    "ledger": study_ledger.reseed_ledger(
                        updated.ledger, _key_drivers(updated), updated.intake,
                        _library_or_500())})
            except study_library.LibraryError as exc:
                raise HTTPException(422, str(exc)) from None
    if updated.ledger is not None:
        # S2: the badge reads the intake's load too, so an intake step
        # (e.g. a meter upload) moves it without waiting for a ledger PUT.
        updated = updated.model_copy(update={
            "maturity": study_ledger.maturity_from_ledger(
                updated.ledger, study_ledger.load_provenance(updated.intake))})
    return updated


@router.patch("/{study_id}")
def patch_study(study_id: str, body: StudyPatch,
                project: AuthorizedProject = ProjectAccessDep,
                db: DBSession = Depends(get_db),
                user: User | None = Depends(optional_user)) -> dict:
    _refuse_unless_enabled()
    _check_lock(db, project, user)
    _refuse_bad_patch(body)
    with _WRITE_LOCK:
        study = _load(project, study_id)
        updated = _patched_study(study, body).model_copy(update={"updated_at": _now()})
        return _save(project, updated)


@router.delete("/{study_id}", status_code=204)
def delete_study(study_id: str,
                 project: AuthorizedProject = ProjectAccessDep,
                 db: DBSession = Depends(get_db),
                 user: User | None = Depends(optional_user)) -> Response:
    """
    Delete the study record and cascade to the option forks the study OWNS
    (S4) — verified server-side for every candidate (`forks.is_study_owned`:
    the fork's metadata names this study and this base project AND its row's
    parent is this base project), never by trusting ``option_projects``: that
    list is copied by Save-As, user scenarios, snapshots and bundle import.
    Refused (409) while the study is running or while an owned fork cannot
    be removed (an active queue job, or a project branched from it); nothing
    is deleted then.

    Then the study's export series (gate U2-WP6 W1, owner: "kept while the
    base project uses it"): `_cascade_export_series`. The answer stays 204;
    the outcome is in the ``X-Study-Export-Series`` header and the log.
    """
    _refuse_unless_enabled()
    _check_lock(db, project, user)
    with _WRITE_LOCK:
        study = _load(project, study_id)  # 404 before touching anything
        forks = _owned_fork_rows(study, project, db, user)
        _refuse_if_running(project, db, user, study_id)
        for row in forks:
            _refuse_undeletable_fork(row, db)
        for row in forks:
            try:
                study_forks.delete_fork(db, row, study_id=study_id,
                                        base_uuid=project.uuid)
            except study_forks.ForkError as exc:
                raise HTTPException(exc.status, detail={
                    "error_kind": exc.code, "message": exc.message}) from None
        try:
            store.delete_study(_project_dir(project), study_id)
        except store.StudyNotFound:
            raise HTTPException(404, "Study not found") from None
        # The series LAST, after the forks and the record: the runner reads
        # the record before it mints, so once the record is gone no run of
        # this study can mint a version after this delete. A series delete
        # that fails here then leaves only Library rows (removed by the
        # startup sweep once the base row is gone), never a study whose
        # record survives without its series.
        outcome = _cascade_export_series(db, project, study_id,
                                         {str(r.id) for r in forks})
    return Response(status_code=204, headers={"X-Study-Export-Series": outcome})


def _cascade_export_series(db: DBSession, project: AuthorizedProject, study_id: str,
                           fork_ids: set[str]) -> str:
    """
    Delete every version of the study's export series unless a project of
    the org pins it, and return the outcome: ``deleted:<versions>``, the kept
    code (``export_series_kept_in_use`` — the normal case, since the base
    pins it — or ``export_series_pins_unreadable``) or
    ``export_series_delete_failed``. The pin sources are every project
    directory of the org EXCEPT the study's own forks (already deleted; left
    out in case a row lingers); the base is included. Never raises: the
    forks and the record are gone by now.
    """
    from sqlalchemy import select

    from db.models import Project
    from services import project_registry
    from services.study import compile as study_compile

    try:
        org_id = uuid.UUID(str(project.org_id))
        dirs = [project_registry.project_dir(p) for p in db.scalars(
            select(Project).where(Project.org_id == org_id)).all()
            if str(p.id) not in fork_ids]
        out = study_compile.delete_export_series(
            db, org_id, base_uuid=project.uuid, study_id=study_id, project_dirs=dirs)
    except Exception:  # noqa: BLE001 — never fail a delete that already happened
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.exception("study %s deleted; its export series was not", study_id)
        return "export_series_delete_failed"
    outcome = out["kept"] or f"deleted:{out['deleted_versions']}"
    logger.info("study %s deleted; export series %s", study_id, outcome)
    return outcome


def _base_row(project: AuthorizedProject, db: DBSession, user: User | None):
    from services import project_registry

    if user is None:
        return None
    return project_registry.find_project(db, user, project.uuid)


def _owned_fork_rows(study: DecisionStudy, project: AuthorizedProject,
                     db: DBSession, user: User | None) -> list:
    """
    Candidates from the study's list AND from the base's children — every
    one verified by `forks.is_study_owned`, so the list alone never deletes.
    """
    from db.models import Project

    base = _base_row(project, db, user)
    if base is None:
        return []
    rows = {str(r.id): r for r in study_forks.owned_forks(db, base, study.study_id)}
    for ref in study.option_projects:
        try:
            row = db.get(Project, uuid.UUID(str(ref)))
        except (TypeError, ValueError):
            continue
        if row is not None and study_forks.is_study_owned(
                row, study_id=study.study_id, base_uuid=project.uuid):
            rows[str(row.id)] = row
    return list(rows.values())


def _refuse_undeletable_fork(row, db: DBSession) -> None:
    from services import project_registry
    from services.solve_queue import solve_queue

    key = project_registry.registry_key(row)
    if any(j.get("project_key") == key and j.get("status") in ("queued", "running")
           for j in solve_queue.list_jobs()):
        raise HTTPException(409, detail={
            "error_kind": "fork_solving",
            "message": f"the study fork '{row.name}' has an active solve-queue job"})
    if project_registry.direct_children(db, row):
        raise HTTPException(409, detail={
            "error_kind": "fork_has_children",
            "message": (f"a project was branched from the study fork '{row.name}'; "
                        "delete or move it first")})


def _refuse_if_running(project: AuthorizedProject, db: DBSession,
                       user: User | None, study_id: str, *,
                       runs_only: bool = False,
                       message: str = "the study is running; abort it before deleting it",
                       ) -> None:
    """
    409 while this study's run — or, unless ``runs_only``, its tornado —
    holds the base context. A read of the option forks (the case) passes
    ``runs_only``: a tornado never touches them (gate S6 BC-S6-5); a delete
    waits for both.
    """
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_context(project.registry_key)
    if ctx is None:
        return
    with ctx.solver_state_lock:
        rec = ctx.solver_state.get(study_runner.STUDY_KEY)
        if (rec and rec.get("study_id") == study_id and rec.get("status") == "running"
                and (not runs_only or rec.get("kind", "run") == "run")):
            raise HTTPException(409, detail={"error_kind": "study_running",
                                             "message": message})


# ── S4 M0: a question-first study creates its own base project ────────────

_BASE_NAME_RE = re.compile(r"^[A-Za-z0-9_\-. ]{1,48}$")


def _refuse_bad_tariff(intake: dict[str, Any]) -> None:
    """Gate S3 N7 / N-v2-2: the tariff the engine would refuse, refused now."""
    try:
        packs.intake_tariff(intake, _library_or_500())
    except packs.PackError as exc:
        raise HTTPException(422, detail={"error_kind": exc.code,
                                         "message": exc.message}) from None


def _create_pack_study(body: StudyCreate, project: AuthorizedProject,
                       db: DBSession, user: User | None) -> dict:
    """
    M0 (plan S4, review v2 BC-5): ``project_registry.create_root`` →
    ``ensure_project_dir`` → ``PyPSAService.build_context()`` →
    ``_save_context(ctx, name, project_row=row, storage_dir=dir,
    persist_user_ts=False, db, user)``, the first-save claim made inside
    ``PyPSAService.hydrate_or_adopt(key)``. The request's slot, the path
    project and every other project are untouched: the pack is built off to
    the side, the new directory is the only one written, and the process
    `_user_ts` is never read or written (OPEN-ITEMS 1).
    """
    from routers.projects import _save_context
    from services import project_registry
    from services.adequacy import campaign
    from services.pypsa_service import PyPSAService

    project_registry.require_user(user)
    question = study_questions.get_question(body.question_id)
    base_name = (body.project_name or body.name).strip()
    if not _BASE_NAME_RE.fullmatch(base_name):
        raise HTTPException(422, (
            "the study's base project name must be 1-48 letters, digits, spaces, "
            "'_', '-' or '.' (its option forks append '-opt-<option>')"))
    if project_registry.find_project(db, user, base_name) is not None:
        raise HTTPException(409, f"Project '{base_name}' already exists")
    library = _library_or_500()
    _refuse_bad_tariff(body.intake)

    def resolve_upload(file_id: str) -> bytes:
        from services import upload_service
        return upload_service.get_upload_bytes(project.name, file_id,
                                               project_dir=project.directory)

    try:
        ledger = study_library.seed_ledger(question, body.intake, library)
        network = packs.build_site_network(body.intake, ledger, "none",
                                           library=library, question=question,
                                           resolve_upload=resolve_upload)
        tariff = packs.effective_tariff(body.intake, ledger, library, network.snapshots)
    except (packs.PackError, study_library.LibraryError) as exc:
        code = getattr(exc, "code", "intake_invalid")
        raise HTTPException(422, detail={"error_kind": code, "message": str(exc)}) from None
    study_id = store.new_study_id()
    options = study_questions.options_for(question, body.intake)
    solves = campaign.estimate_solves(None, study_runner.STUDY_KEY,
                                      options=[o.option_id for o in options])

    row = project_registry.create_root(db, user, base_name)
    base_dir = project_registry.ensure_project_dir(row)
    key = project_registry.registry_key(row)
    org_id, base_uuid = row.org_id, row.id  # read before a rollback deletes the row
    from services.study import compile as study_compile

    minting = False
    try:
        # U2 WP6: the base project carries the engine's commercial config,
        # bound to the study's export series (minted in the base's org under
        # the owner's name; the run re-uses it), like every option fork.
        try:
            minting = True
            ref = study_compile.mint_export_series(
                db, row.org_id, base_uuid=row.id, study_id=study_id, study_name=body.name,
                base_name=row.name, tariff=tariff, snapshots=network.snapshots)
            bound = packs.bind_option(
                network, packs.option_commercial(body.intake, ledger, library,
                                                 network.snapshots, export_series=ref),
                resolve_ref=study_compile.library_series_resolver(db, row.org_id),
                series_semantics=study_compile.library_semantics_reader(
                    db, row.org_id, project_dir=project_registry.project_dir(row)))
            cfg = packs.option_solver_config(ledger, bound)
        except (study_compile.CompileError, packs.PackError) as exc:
            raise HTTPException(422, detail={"error_kind": exc.code,
                                             "message": exc.message}) from None
        with PyPSAService.hydrate_or_adopt(key) as resident:
            if resident is not None:  # a fresh uuid cannot be resident
                raise HTTPException(409, f"Project '{base_name}' is already open")
            ctx = PyPSAService.build_context()
            ctx.network = network
            ctx.solver_state["solver_config"] = cfg
            _save_context(ctx, row.name, project_row=row, storage_dir=base_dir,
                          persist_user_ts=False, db=db, user=user)
            # The first-save claim re-keys the build context INTO the registry
            # (`rekey_context`); it is a throw-away here, and a resident base
            # would count against the user's resident cap (gate S4 BC-S4-1).
            PyPSAService.drop(key)
        intake = dict(body.intake) if isinstance(body.intake, dict) else {}
        load = intake.get("load")
        if isinstance(load, dict) and isinstance(load.get("csv_text"), str):
            # Gate S8 BC-S8-5: a draft's load file lands in the NEW base
            # project only, as an ordinary upload; the stored intake names it.
            from services import upload_service
            meta = upload_service.add_upload(
                name=row.name, project_dir=base_dir,
                file_bytes=load["csv_text"].encode("utf-8"),
                filename=str(load.get("filename") or "load.csv"), sniffed_mime="text/csv")
            load = {k: v for k, v in load.items() if k != "csv_text"}
            load["upload_id"] = meta.file_id
            intake["load"] = load
        elif isinstance(load, dict) and load.get("upload_id"):
            _copy_upload(project, base_dir, str(load["upload_id"]))
        now = _now()
        study = DecisionStudy(
            study_id=study_id, name=body.name,
            question_id=body.question_id, base_project=str(row.id),
            pack_project=str(row.id), intake=intake,
            ledger=ledger, ledger_version=ledger.ledger_version,
            maturity=study_ledger.maturity_from_ledger(
                ledger, study_ledger.load_provenance(intake)),
            budget=StudyBudget(solves_max=solves),
            currency_year=int(library.finance["currency_year"]),
            created_by=str(user.id), created_at=now, updated_at=now,
        )
        with _WRITE_LOCK:
            store.save_study(base_dir, study)
    except BaseException:
        from routers.projects import _force_rmtree
        try:
            PyPSAService.drop(key)
            project_registry.delete_project_row(db, row)
            _force_rmtree(base_dir)
        except Exception:  # noqa: BLE001
            pass
        if minting:
            # Gate U2-WP6 W2: the mint COMMITTED, so the series outlives the
            # base unless deleted here, after the base is gone (its own
            # binding would keep it). Never masks the original error.
            try:
                _discard_minted_series(db, org_id, base_uuid=base_uuid, study_id=study_id)
            except Exception:  # noqa: BLE001
                pass
        raise
    return {**_out(study), "base_project_name": row.name}


def _discard_minted_series(db: DBSession, org_id, *, base_uuid, study_id: str) -> None:
    """
    Delete every version of a failed creation's export series. The pin check
    reads every OTHER project directory of the org: the base is excluded even
    if its row survived the rollback, since it is dead and its own binding is
    what is being undone.
    """
    from sqlalchemy import select

    from db.models import Project
    from services import project_registry
    from services.study import compile as study_compile

    db.rollback()  # a failure inside the session leaves it unusable until rolled back
    others = [project_registry.project_dir(p) for p in db.scalars(
        select(Project).where(Project.org_id == org_id, Project.id != base_uuid)).all()]
    study_compile.discard_export_series_of_failed_creation(
        db, org_id, base_uuid=base_uuid, study_id=study_id, other_project_dirs=others)


def _copy_upload(project: AuthorizedProject, base_dir, file_id: str) -> None:
    """Carry the intake's load upload into the new base project's uploads/."""
    import shutil

    src = project.directory / "uploads" / file_id
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,128}", file_id) or not src.is_dir():
        return
    shutil.copytree(str(src), str(base_dir / "uploads" / file_id), dirs_exist_ok=True)


# ── S4 M1: run, status, abort ─────────────────────────────────────────────

def _run_error(exc: study_runner.RunRefused) -> HTTPException:
    return HTTPException(exc.status, detail=exc.detail)


@router.post("/{study_id}/run", status_code=202)
def run_study(study_id: str, body: RunRequest | None = None,
              project: AuthorizedProject = ProjectAccessDep,
              db: DBSession = Depends(get_db),
              user: User | None = Depends(optional_user)) -> dict:
    """
    Solve every option of a question-pack study on study-owned forks.

    The middleware's solver-in-flight exemption covers this route (BC-3), so
    the handler takes its own, context-parameterised check: the study mesh
    and the in-flight test run against the STUDY'S base context, claimed
    under its locks (`runner.start_study_run`). 409 while any study or a
    solve holds the base project, and for a record that must not run a
    pack; 409 naming the shortfall when the campaign budget is too small.
    """
    from routers.projects import _enforce_project_lock

    _refuse_unless_enabled()
    body = body or RunRequest()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return study_runner.start_study_run(
            study_id, body.fidelity, base_row=base, user_id=user.id,
            budget_solves=body.budget_solves)
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


@router.get("/{study_id}/run")
def get_study_run(study_id: str,
                  project: AuthorizedProject = ProjectAccessDep,
                  db: DBSession = Depends(get_db),
                  user: User | None = Depends(optional_user)) -> dict:
    _refuse_unless_enabled()
    _load(project, study_id)
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    rec = study_runner.get_study_run(study_id, base_row=base,
                                     base_dir=_project_dir(project))
    if rec is None:
        raise HTTPException(404, detail={"error_kind": "study_never_run",
                                         "message": "this study has not been run"})
    return rec


@router.post("/{study_id}/run/abort")
def abort_study_run(study_id: str,
                    project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db),
                    user: User | None = Depends(optional_user)) -> dict:
    """
    Ask a running study to stop: the running option's queue job is aborted,
    no further option starts, unsolved forks are removed and the options
    never reached are named (`pending_options`). Idempotent, 200 on a
    finished run; 404 when the study was never run.
    """
    from routers.projects import _enforce_project_lock

    _refuse_unless_enabled()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return study_runner.abort_study_run(study_id, base_row=base,
                                            base_dir=_project_dir(project))
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


# ── S2: the assumptions ledger ────────────────────────────────────────────
#
# The ledger lives on the study record (`DecisionStudy.ledger`). Until the
# first PUT it is None and GET answers with a seed computed in memory from the
# library and the intake (`stored: false`), so a read never writes. Every PUT
# stores the ledger and recomputes `maturity` from it and the intake's load.

class LedgerEdit(BaseModel):
    """One user row. The unit is required and must be the row's own."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=128)
    value: float
    unit: str = Field(min_length=1, max_length=64)
    provenance: Literal["user", "measured"] = "user"
    source: str | None = Field(default=None, max_length=500)
    source_year: int | None = Field(default=None, ge=1900, le=2200)
    source_url: str | None = Field(default=None, max_length=2000)
    currency_year: int | None = Field(default=None, ge=1900, le=2200)


class LedgerPut(BaseModel):
    """
    ``rows`` are applied in order over the stored ledger (seeded first when
    there is none). ``reseed`` first re-seeds: library rows refreshed from
    the library and the current intake (e.g. a newly chosen tariff), user
    rows kept, and a user row that no longer applies flagged
    ``needs_attention``. ``reset`` (after the re-seed, before the edits)
    puts the named rows back to their seed, which clears that flag.
    """

    model_config = ConfigDict(extra="forbid")

    rows: list[LedgerEdit] = Field(default_factory=list, max_length=200)
    reseed: bool = False
    reset: list[str] = Field(default_factory=list, max_length=200)


def _key_drivers(study: DecisionStudy) -> tuple[str, ...]:
    """
    The question template's key drivers (gate S2 carry: the template's list,
    not the library stand-in). A custom question has no template; MVP-1 has
    one, the BESS one, and seeds such a record with its drivers.
    """
    question = study_questions.get_question(study.question_id) or study_questions.BESS_AT_SITE
    return tuple(question.key_drivers)


def _library_or_500() -> study_library.Library:
    """
    The guided defaults: the pinned defaults pack (`library.load_defaults`,
    U2 WP8 gate C4), the one source new ledgers seed from. A ledger seeded
    from the legacy library before WP8 is stored on its study and still
    reads; a re-seed moves it onto the pack, keeping the user's rows.
    """
    try:
        return study_library.load_defaults()
    except (study_library.LibraryError, OSError, LookupError, ValueError) as exc:
        raise HTTPException(500, detail={
            "code": "study_library_unreadable", "message": str(exc)}) from None


def _library_for_or_500(ledger) -> study_library.Library:
    """
    The defaults a stored ledger was seeded from (`library.library_for_ledger`,
    money-year 01), so its rows and seed tariff stay in its own money year;
    a ledger naming a pack this build does not ship is a 500 that says so,
    never read against the pin.
    """
    try:
        return study_library.library_for_ledger(ledger)
    except (study_library.LibraryError, OSError, LookupError, ValueError) as exc:
        raise HTTPException(500, detail={
            "code": "study_library_unreadable", "message": str(exc)}) from None


def _current_ledger(study: DecisionStudy):
    """
    (ledger, stored): the stored ledger, or a fresh in-memory seed; either
    names a study currency year that differs from the ledger's (BC-S2-4).
    """
    if study.ledger is not None:
        return study_ledger.with_study_currency_year(study.ledger, study.currency_year), True
    try:
        seeded = study_library.seed_ledger(_key_drivers(study), study.intake,
                                           _library_or_500())
    except study_library.LibraryError as exc:
        raise HTTPException(422, str(exc)) from None
    return study_ledger.with_study_currency_year(seeded, study.currency_year), False


def _ledger_out(study: DecisionStudy, ledger, stored: bool, maturity=None, stale=None, unchecked=None) -> dict:
    maturity = maturity or study_ledger.maturity_from_ledger(
        ledger, study_ledger.load_provenance(study.intake))
    return {
        "study_id": study.study_id,
        "stored": stored,
        "ledger": ledger.model_dump(mode="json", by_alias=True),
        "maturity": maturity.model_dump(mode="json", by_alias=True),
        # provenance-graph 02 (TCU-07): rows whose asset field is out of date on an option fork, as the
        # asset card says it. Beside the ledger, not on its rows, so a stored ledger and its hash stay as they are.
        "stale": stale or {},
        # GK B F1 (P1): the option forks whose costs could not be checked (unreadable, or the graph build
        # raised). Named, never read as fresh, never a 500; their rows get no made-up `stale` verdict.
        "stale_unchecked": unchecked or [],
    }


# U3 rule 5: per fork file (path, mtime, size), the little the ledger view
# reads from it (`asset_view.asset_snapshot`), so a ledger read does not
# re-import every option network. A saved Expert edit rewrites the file, which
# changes the key.
_SNAPSHOTS: dict[tuple[str, int, int], Any] = {}
_SNAPSHOTS_MAX = 64


def _fork_snapshot(row):
    from services import project_registry
    from services.study import asset_view

    path = project_registry.project_dir(row) / "network.nc"
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    snap = _SNAPSHOTS.get(key)
    if snap is None:
        # The snapshot's graph build sits under the same catch as the read (GK B F1): a fork that cannot be
        # read or checked is logged and left out (the ledger names it in `stale_unchecked`), never a 500.
        try:
            n, _hash = study_runner.fork_network_from_disk(row)
            snap = asset_view.asset_snapshot(n)
        except Exception:  # noqa: BLE001 — an unreadable fork shows no edit, never a 500
            logger.warning("rule 5: could not read fork %s", row.name, exc_info=True)
            return None
        if len(_SNAPSHOTS) >= _SNAPSHOTS_MAX:
            _SNAPSHOTS.pop(next(iter(_SNAPSHOTS)))
        _SNAPSHOTS[key] = snap
    return snap


def _with_expert_edits(study: DecisionStudy, ledger, project: AuthorizedProject,
                       db: DBSession, user: User | None):
    """
    Rule 5 (parent plan §3): the ledger as the guided face shows it. A field
    an Expert changed on an option fork (S1a's provenance store says
    `customised` and the value moved) marks its row `customised` by `expert`.
    A view: the stored ledger is not rewritten (`services/study/asset_view`).
    """
    from services.study import asset_view

    edits = {}
    for row in _owned_fork_rows(study, project, db, user):
        snap = _fork_snapshot(row)
        if snap is None:
            continue
        found = asset_view.expert_edits(snap, ledger)
        if found:
            edits[snap.option_id or row.name] = found
    return asset_view.mark_expert_edits(ledger, edits)


def _ledger_stale(study: DecisionStudy, ledger, project: AuthorizedProject,
                  db: DBSession, user: User | None) -> tuple[dict[str, list[dict]], list[dict]]:
    """Per ledger row, each owned fork whose asset field the row compiles to reads out of date (the provenance
    graph's verdict, the one the fork's asset card shows):
    `{key: [{option_id, option_label, component, name, field, stale}]}`. The label names the option the
    person opens to re-price, since the cost lives on that fork, not on the base (UX, provenance-graph 02).
    Second, the forks it could not check, `[{option_id, option_label}]` (GK B F1): an unreadable fork is
    named there and contributes nothing to the first, so it never reads as fresh."""
    from services.study import asset_view

    question = study_questions.get_question(study.question_id)

    def label(option_id: str) -> str:
        try:
            return study_questions.option(question, option_id).label if question else option_id
        except KeyError:
            return option_id

    out: dict[str, list[dict]] = {}
    unchecked: list[dict] = []
    for row in _owned_fork_rows(study, project, db, user):
        snap = _fork_snapshot(row)
        if snap is None:
            # No network meta to read the option from: the fork's name carries it (`forks.fork_name`).
            option_id = row.name.rsplit(study_forks.FORK_SEPARATOR, 1)[-1]
            unchecked.append({"option_id": option_id, "option_label": label(option_id)})
            continue
        option_id = snap.option_id or row.name
        for key, hit in sorted(asset_view.ledger_stale(snap, ledger).items()):
            out.setdefault(key, []).append({"option_id": option_id, "option_label": label(option_id), **hit})
    return out, sorted(unchecked, key=lambda u: u["option_id"])


@router.get("/{study_id}/ledger")
def get_ledger(study_id: str,
               project: AuthorizedProject = ProjectAccessDep,
               db: DBSession = Depends(get_db),
               user: User | None = Depends(optional_user)) -> dict:
    _refuse_unless_enabled()
    study = _load(project, study_id)
    ledger, stored = _current_ledger(study)
    # Maturity is the study's own: an Expert edit to a fork does not make the
    # study's inputs any better known, so it is read from the stored ledger.
    maturity = study_ledger.maturity_from_ledger(
        ledger, study_ledger.load_provenance(study.intake))
    return _ledger_out(study, _with_expert_edits(study, ledger, project, db, user), stored,
                       maturity, *_ledger_stale(study, ledger, project, db, user))


@router.get("/{study_id}/ledger/{key}/why")
def get_ledger_row_why(study_id: str, key: str, option_id: str,
                       project: AuthorizedProject = ProjectAccessDep,
                       db: DBSession = Depends(get_db),
                       user: User | None = Depends(optional_user)) -> dict:
    """Why a Guided ledger row's value is what option `option_id`'s fork holds (provenance-graph 03): the
    provenance graph's walk for each asset field the row compiles to, read from the fork's file as saved (the
    network the ledger's out-of-date note reads). Reads only (COPILOT-1). `why_target_unknown` (404) for a
    row the ledger does not hold, an option with no fork this study owns, or a row with no recorded field."""
    from services.provenance_graph.explain import TargetUnknown, explain_ledger_row, ledger_fields
    from services.provenance_graph.memory import reader_for

    _refuse_unless_enabled()
    study = _load(project, study_id)

    def unknown(message: str, status: int = 404) -> HTTPException:
        return HTTPException(status, detail={"error_kind": "why_target_unknown", "message": message})

    try:
        ledger_fields(key)
    except TargetUnknown as exc:
        raise unknown(str(exc)) from exc
    fork = next((r for r in _owned_fork_rows(study, project, db, user)
                 if r.name.rsplit(study_forks.FORK_SEPARATOR, 1)[-1] == option_id), None)
    if fork is None:
        raise unknown(f"option {option_id} has no fork this study owns")
    network, _hash = study_runner.fork_network_from_disk(fork)
    try:
        out = explain_ledger_row(network, key, reader_for(db, user))
    except TargetUnknown as exc:
        raise unknown(str(exc), exc.status) from exc
    return {**out, "target": {**out["target"], "study_id": study_id, "option_id": option_id}}


def _ledger_after(study: DecisionStudy, ledger, body: "LedgerPut", changed_by: str | None, now):
    """
    The ledger a ``PUT .../ledger`` would store, from the stored (or seeded) ``ledger``;
    nothing is saved. Raises ``LedgerEditError`` / ``LibraryError`` for a refused edit.
    The route and the chat edit card both call this.
    """
    if body.reseed:
        ledger = study_ledger.reseed_ledger(
            ledger, _key_drivers(study), study.intake, _library_or_500())
    if body.reset:
        # The rows come back from the defaults the ledger (after any
        # re-seed above) was seeded from, never another money year.
        ledger = study_ledger.reset_rows(
            ledger, body.reset, _key_drivers(study), study.intake,
            _library_for_or_500(ledger))
    ledger = study_ledger.with_study_currency_year(ledger, study.currency_year)
    for edit in body.rows:
        ledger = study_ledger.apply_user_row(
            ledger, edit.key, edit.value, unit=edit.unit,
            changed_by=changed_by, changed_at=now,
            provenance=edit.provenance, source=edit.source,
            source_year=edit.source_year, source_url=edit.source_url,
            currency_year=edit.currency_year)
    return ledger


@router.put("/{study_id}/ledger")
def put_ledger(study_id: str, body: LedgerPut,
               project: AuthorizedProject = ProjectAccessDep,
               db: DBSession = Depends(get_db),
               user: User | None = Depends(optional_user)) -> dict:
    _refuse_unless_enabled()
    _check_lock(db, project, user)
    with _WRITE_LOCK:
        study = _load(project, study_id)
        ledger, _stored = _current_ledger(study)
        if body.reseed and study.currency_year is not None \
                and study_ledger.money_years(ledger) == [study.currency_year]:
            # Money-year 02: a study year that followed the old ledger's
            # money rows follows the re-seed onto the pin; a year the user
            # set to something else stays (BC-S2-4 then names it).
            study = study.model_copy(update={
                "currency_year": int(_library_or_500().finance["currency_year"])})
        try:
            ledger = _ledger_after(study, ledger, body, str(user.id) if user is not None else None, _now())
        except (study_ledger.LedgerEditError, study_library.LibraryError) as exc:
            raise HTTPException(422, str(exc)) from None
        maturity = study_ledger.maturity_from_ledger(
            ledger, study_ledger.load_provenance(study.intake))
        updated = study.model_copy(update={
            "ledger": ledger, "ledger_version": ledger.ledger_version,
            "maturity": maturity, "updated_at": _now()})
        _save(project, updated)
        return _ledger_out(updated, ledger, True, maturity,
                           *_ledger_stale(updated, ledger, project, db, user))


@router.get("/{study_id}/ledger.csv")
def get_ledger_csv(study_id: str,
                   project: AuthorizedProject = ProjectAccessDep) -> Response:
    """
    The ledger as CSV, export only (import is MVP-2). Text cells a
    spreadsheet would evaluate as a formula are neutralised
    (`services/study/ledger.py::ledger_to_csv`).
    """
    _refuse_unless_enabled()
    study = _load(project, study_id)
    ledger, _stored = _current_ledger(study)
    return Response(
        content=study_ledger.ledger_to_csv(ledger),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": content_disposition(
            f"{study.name} - ledger.csv")},
    )


# ── S5: the investment case (the engine's since U2), JSON and XLSX ─────────

def _option_case(study_id: str, option_id: str, project: AuthorizedProject,
                 db: DBSession, user: User | None):
    """
    (study, ledger, bundle) for one solved option of a finished run: the
    engine's `CaseBundle` (its guided view is `bundle.view`).

    Built on the Investment Case engine (U2 WP7/WP8) from the option fork's
    saved network (its own frames, the engine's bills on its solved meter),
    the run record's asset economics, and the ledger the run was built from —
    a ledger edited since is refused (409), never mixed with results it did
    not produce; so is a fork whose engine inputs moved or were never
    recorded (409 ``engine_inputs_changed_since_run``, plan §2 C10). 404 for
    a study never run, an option the question does not have, and an option
    the run did not solve or whose fork the study does not own; 422 for the
    baseline (every case is measured against it) and for a case the engine
    refuses (a second currency year).
    """
    from db.models import Project
    from services.study import engine_adapter as study_engine

    study = _load(project, study_id)
    base_dir = _project_dir(project)
    try:
        run = store.load_aux(base_dir, study_id, "run")
        findings = store.load_aux(base_dir, study_id, "findings")
    except store.StudyUnreadable:
        raise HTTPException(500, detail={"code": "study_unreadable",
                                         "message": "The run record cannot be read."}) from None
    question = study_questions.get_question(study.question_id)
    if run is None or findings is None or question is None:
        raise HTTPException(404, detail={"error_kind": "study_never_run",
                                         "message": "this study has not been run"})
    if option_id not in {o.option_id for o in question.options}:
        raise HTTPException(404, detail={"error_kind": "option_unknown",
                                         "message": f"the question has no option {option_id!r}"})
    if not any(o.free_assets for o in question.options if o.option_id == option_id):
        raise HTTPException(422, detail={"error_kind": "baseline_has_no_case", "message": (
            f"{option_id!r} is the baseline every case is measured against")})
    _refuse_if_running(project, db, user, study_id, runs_only=True, message=(
        "the study is running; its cases follow when the run finishes"))
    result = next((o for o in findings.get("options") or []
                   if o.get("option_id") == option_id), None)
    if result is None or result.get("solve_status") != "ok" or not result.get("project_ref"):
        raise HTTPException(404, detail={"error_kind": "option_not_solved", "message": (
            f"the last run did not solve option {option_id!r}")})
    if _base_row(project, db, user) is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    try:
        fork = db.get(Project, uuid.UUID(str(result["project_ref"])))
    except (TypeError, ValueError):
        fork = None
    if fork is None or not study_forks.is_study_owned(
            fork, study_id=study_id, base_uuid=project.uuid):
        raise HTTPException(404, detail={"error_kind": "option_not_solved", "message": (
            f"option {option_id!r} has no fork this study owns")})
    hashes = findings.get("hashes") or {}
    ledger, _stored = _current_ledger(study)
    if not run_hashes.ledger_matches(ledger, hashes):
        raise HTTPException(409, detail={"error_kind": "ledger_changed_since_run", "message": (
            "the assumptions ledger changed after the run; re-run the study "
            "before reading its cases (the LP sized the options on the old one)")})
    if not run_hashes.intake_matches(study.intake, hashes):
        raise HTTPException(409, detail={"error_kind": "intake_changed_since_run", "message": (
            "the study's answers (site, load, tariff or PV) changed after the run; "
            "re-run the study before reading its cases")})
    # Gate S5 BC-S5-1: the fork's file, never its resident context, and only
    # when it is the network the run solved — the run record's bills and
    # asset economics belong to that network, and the case's model hash
    # attests it.
    network, disk_hash = study_runner.fork_network_from_disk(fork)
    recorded = (hashes.get("option_network_hashes") or {}).get(str(fork.id))
    if not run_hashes.fork_matches(recorded, disk_hash):
        raise HTTPException(409, detail={"error_kind": "fork_changed_since_run", "message": (
            f"option {option_id!r}'s network changed after the run (opened, "
            "edited or re-solved outside the study); its case would price one "
            "network with another's bills. Re-run the study.")})
    # U2 WP8 (plan §2 C10, gate C6): the engine inputs the run gave the fork
    # are still its own, and the fork is the engine's (solved on its
    # commercial chain, the battery as its two upfront parts). A run before
    # the engine inputs were recorded, a fork written before WP7 or one whose
    # tariff or finance settings were edited since is refused with the plain
    # reason and a re-run offered — never valued on another calculation.
    if not run_hashes.engine_recorded(hashes, run) or not run_hashes.rules_current(
            hashes, question, run_hashes.solved_options(findings)):
        raise HTTPException(409, detail={"error_kind": run_hashes.ENGINE_STALE,
                                         "message": run_hashes.EARLIER_VERSION})
    if not study_engine.engine_ready(network):
        # U2 WP10 (gate WP8a N7): the run recorded its engine inputs, so the
        # fork itself lacks the engine's solve record — not an earlier version.
        raise HTTPException(409, detail={"error_kind": run_hashes.ENGINE_STALE,
                                         "message": run_hashes.not_engine_solved([option_id])})
    if not run_hashes.compiled_matches(hashes, str(fork.id),
                                       run_hashes.fork_engine_digest(fork)):
        raise HTTPException(409, detail={"error_kind": run_hashes.ENGINE_STALE,
                                         "message": run_hashes.edited_since_run([option_id])})
    details = (run.get("details") or {})
    # The defaults the run's ledger was seeded from (money-year 01).
    library = _library_for_or_500(ledger)
    try:
        # The config the fork was solved with (the run's export series).
        compiled = packs.option_commercial(study.intake, ledger, library, network.snapshots,
                                           export_series=run.get("export_series"))
        cfg = packs.option_solver_config(ledger, compiled)
        econ = (details.get(option_id) or {}).get("asset_economics")
        # U2 WP7: the option's ONE FinanceCase on the Investment Case engine,
        # its bills the engine's (the counterfactual is the baseline).
        bundle = study_engine.option_case(
            network, cfg, ledger, compiled=compiled, option_id=option_id,
            study_id=study_id, fidelity=result.get("fidelity"), asset_economics=econ,
            question=question, project_ref=str(fork.id), model_hash=disk_hash,
            study_currency_year=study.currency_year)
    except (packs.PackError, study_engine.EngineRefused) as exc:
        raise HTTPException(422, detail={"error_kind": exc.code,
                                         "message": exc.message}) from None
    return study, ledger, bundle


@router.get("/{study_id}/options/{option_id}/case")
def get_option_case(study_id: str, option_id: str,
                    project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db),
                    user: User | None = Depends(optional_user)) -> dict:
    """
    The option's investment case (plan S5): a year-by-year cash flow on one
    basis, its KPIs, the bill's value streams and the market revenue at
    duals (reported, excluded from the cash flow). ``available`` is false
    when the case is not established (a bill or the asset economics missing).
    """
    _refuse_unless_enabled()
    _study, _ledger, bundle = _option_case(study_id, option_id, project, db, user)
    case = bundle.view
    return {"available": case.status == "ok",
            **case.model_dump(mode="json", by_alias=True)}


@router.get("/{study_id}/options/{option_id}/case.xlsx")
def get_option_case_xlsx(study_id: str, option_id: str,
                         project: AuthorizedProject = ProjectAccessDep,
                         db: DBSession = Depends(get_db),
                         user: User | None = Depends(optional_user)) -> Response:
    """
    The same case as a workbook (U2 WP9): the Investment Case engine's own
    workbook, then the guided sheets — the KPIs, the live-formula view over
    the engine's cash series (the NPV pinned as ``=CF0 + NPV(rate,
    CF1:CFn)``), the ledger and the provenance
    (`engine_adapter.case_workbook`).
    """
    _refuse_unless_enabled()
    from services.study import engine_adapter as study_engine

    study, ledger, bundle = _option_case(study_id, option_id, project, db, user)
    return Response(
        content=study_engine.case_workbook(bundle, ledger, project=study.name),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(
            f"{study.name} - {option_id} - investment case.xlsx")},
    )


# ── S6: findings — verdict, value streams, fixed-size tornado, explain ────

class TornadoRequest(BaseModel):
    """``budget_solves`` caps the tornado's own campaign when none is open."""

    model_config = ConfigDict(extra="forbid")

    budget_solves: int | None = Field(default=None, ge=1, le=120)


def _refuse_while_a_run_runs(project: AuthorizedProject, study_id: str) -> None:
    """
    The findings read the option forks from disk; a RUN of this study is
    replacing them, so reading now would mix two runs (409). A running
    tornado does not touch them (its forks are its own), so it is no bar.
    Context-parameterised: the path project's own context, not the active one.
    """
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_context(project.registry_key)
    if ctx is None:
        return
    with ctx.solver_state_lock:
        rec = ctx.solver_state.get(study_runner.STUDY_KEY)
        if (rec and rec.get("study_id") == study_id and rec.get("status") == "running"
                and rec.get("kind", "run") == "run"):
            raise HTTPException(409, detail={
                "error_kind": "study_running",
                "message": "the study is running; its findings follow when it finishes"})


@router.get("/{study_id}/findings")
def get_findings(study_id: str,
                 project: AuthorizedProject = ProjectAccessDep,
                 db: DBSession = Depends(get_db),
                 user: User | None = Depends(optional_user)) -> dict:
    """
    The findings of the last run (plan S6, `services/study/findings.py::
    assemble_findings`): the battery's value per option, the verdict, the
    named option's value streams, the tornado when one ran on this run's
    forks and ledger, and the sizing explanation of each option's battery
    and PV. ``available`` (ADR-0003) is false when the run did not solve its
    options; each section carries its own status. 404 when never run, 409
    while a run replaces the forks or when the ledger changed since the run.
    """
    from services.study import findings as study_findings

    _refuse_unless_enabled()
    study = _load(project, study_id)
    if _base_row(project, db, user) is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _refuse_while_a_run_runs(project, study_id)
    try:
        findings = study_findings.assemble_findings(study, _project_dir(project), db,
                                                    project.uuid)
    except study_findings.FindingsRefused as exc:
        raise HTTPException(exc.status, detail=exc.detail) from None
    return {"available": (findings.options_status == "ok"
                          and findings.baseline.solve_status == "ok"),
            **findings.model_dump(mode="json", by_alias=True)}


@router.post("/{study_id}/findings/tornado", status_code=202)
def start_findings_tornado(study_id: str, body: TornadoRequest | None = None,
                           project: AuthorizedProject = ProjectAccessDep,
                           db: DBSession = Depends(get_db),
                           user: User | None = Depends(optional_user)) -> dict:
    """
    Start the fixed-size tornado (plan S6): the PV-only references, then
    each key driver at its bounds on the best battery option, sizes held
    fixed, each re-dispatch on a throw-away study-owned fork, charged to the
    study's campaign. The solver-in-flight exemption covers this route
    (BC-3), so it takes its own context-parameterised check: the study mesh
    and the in-flight test on the STUDY'S base context, claimed under its
    locks (`tornado_runner.start_tornado`). 409 while any study or a solve
    holds the base project, when the ledger or an option fork changed since
    the run, and naming the shortfall when the budget is too small.
    """
    from routers.projects import _enforce_project_lock
    from services.study import tornado_runner

    _refuse_unless_enabled()
    body = body or TornadoRequest()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return tornado_runner.start_tornado(study_id, base_row=base, db=db, user_id=user.id,
                                            budget_solves=body.budget_solves)
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


@router.get("/{study_id}/findings/tornado")
def get_findings_tornado(study_id: str,
                         project: AuthorizedProject = ProjectAccessDep,
                         db: DBSession = Depends(get_db),
                         user: User | None = Depends(optional_user)) -> dict:
    """The running tornado's progress, else the last one's record (404 if never run)."""
    from services.study import tornado_runner

    _refuse_unless_enabled()
    _load(project, study_id)
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    rec = tornado_runner.get_tornado(study_id, base_row=base, base_dir=_project_dir(project))
    if rec is None:
        raise HTTPException(404, detail={"error_kind": "tornado_never_run",
                                         "message": "the tornado has not been run"})
    return rec


@router.post("/{study_id}/findings/tornado/abort")
def abort_findings_tornado(study_id: str,
                           project: AuthorizedProject = ProjectAccessDep,
                           db: DBSession = Depends(get_db),
                           user: User | None = Depends(optional_user)) -> dict:
    """
    Ask a running tornado to stop before its next solve: the bars computed
    so far are kept, the drivers never reached are named in
    ``robustness.pending``, and every throw-away fork is removed.
    Idempotent; 404 when the tornado never ran.
    """
    from routers.projects import _enforce_project_lock
    from services.study import tornado_runner

    _refuse_unless_enabled()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return tornado_runner.abort_tornado(study_id, base_row=base,
                                            base_dir=_project_dir(project))
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


# ── homer-parity 03a: the best system per supply architecture ─────────────

class SupplyArchitecturesRequest(BaseModel):
    """``architectures`` names the ones to compare (all when omitted);
    ``budget_solves`` caps the comparison's own campaign when none is open."""

    model_config = ConfigDict(extra="forbid")

    architectures: list[str] | None = Field(default=None, min_length=1, max_length=16)
    budget_solves: int | None = Field(default=None, ge=1, le=120)


@router.post("/{study_id}/supply-architectures", status_code=202)
def start_supply_architectures(study_id: str, body: SupplyArchitecturesRequest | None = None,
                               project: AuthorizedProject = ProjectAccessDep,
                               db: DBSession = Depends(get_db),
                               user: User | None = Depends(optional_user)) -> dict:
    """
    Compare the study base project's supply architectures (homer-parity 03a):
    one throw-away fork per architecture with the other assets omitted, each
    sized by the LP, so each row is that architecture's best system
    (`supply_architecture_runner.start`). 409 while any study or a solve
    holds the base project or it has unsaved edits, or when the budget is too
    small; 422 for an architecture the network does not have.
    """
    from routers.projects import _enforce_project_lock
    from services.study import supply_architecture_runner

    _refuse_unless_enabled()
    body = body or SupplyArchitecturesRequest()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return supply_architecture_runner.start(
            study_id, base_row=base, db=db, user_id=user.id,
            architecture_ids=body.architectures, budget_solves=body.budget_solves)
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


@router.get("/{study_id}/supply-architectures")
def get_supply_architectures(study_id: str,
                             project: AuthorizedProject = ProjectAccessDep,
                             db: DBSession = Depends(get_db),
                             user: User | None = Depends(optional_user)) -> dict:
    """The running comparison's progress, else the last one's table with
    ``stale`` when the base project changed since (404 if never run)."""
    from services.study import supply_architecture_runner

    _refuse_unless_enabled()
    _load(project, study_id)
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    rec = supply_architecture_runner.get(study_id, base_row=base,
                                         base_dir=_project_dir(project))
    if rec is None:
        raise HTTPException(404, detail={
            "error_kind": "supply_architectures_never_run",
            "message": "the supply-architecture comparison has not been run"})
    return rec


@router.post("/{study_id}/supply-architectures/abort")
def abort_supply_architectures(study_id: str,
                               project: AuthorizedProject = ProjectAccessDep,
                               db: DBSession = Depends(get_db),
                               user: User | None = Depends(optional_user)) -> dict:
    """Stop a running comparison before its next solve; the rows not reached
    read ``not_reached`` and every throw-away fork is removed. Idempotent;
    404 when it never ran."""
    from routers.projects import _enforce_project_lock
    from services.study import supply_architecture_runner

    _refuse_unless_enabled()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return supply_architecture_runner.abort(study_id, base_row=base,
                                                base_dir=_project_dir(project))
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


# ── homer-parity 03b: the optimal system type map ──────────────────────────

class SystemTypeMapAxis(BaseModel):
    """One axis: a variable id and the multipliers to try (3 when omitted)."""

    model_config = ConfigDict(extra="forbid")

    variable: str = Field(min_length=1, max_length=64)
    # Any JSON values: `system_type_map.check_axes` judges type, finiteness,
    # range and length, so every refusal carries an error kind (never a bare
    # pydantic 422, and never a coerced True or "1.5").
    values: list[Any] | None = None


class SystemTypeMapRequest(BaseModel):
    """Two different variables, each a multiplier on the base project's own
    value; ``architectures`` names the ones to compare (all when omitted)."""

    model_config = ConfigDict(extra="forbid")

    x: SystemTypeMapAxis
    y: SystemTypeMapAxis
    architectures: list[str] | None = Field(default=None, min_length=1, max_length=16)
    budget_solves: int | None = Field(default=None, ge=1, le=120)


@router.post("/{study_id}/system-type-map", status_code=202)
def start_system_type_map(study_id: str, body: SystemTypeMapRequest,
                          project: AuthorizedProject = ProjectAccessDep,
                          db: DBSession = Depends(get_db),
                          user: User | None = Depends(optional_user)) -> dict:
    """
    The optimal system type map (homer-parity 03b): over two variables, the
    cheapest supply architecture in each cell, each cell one 03a comparison on
    a copy of the saved base (`system_type_map_runner.start`). 409 while any
    study or a solve holds the base project or it has unsaved edits; 422 for
    a variable the project cannot vary, a bad axis or a budget over the
    campaign's limit.
    """
    from routers.projects import _enforce_project_lock
    from services.study import system_type_map_runner

    _refuse_unless_enabled()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return system_type_map_runner.start(
            study_id, base_row=base, db=db, user_id=user.id,
            x=body.x.model_dump(), y=body.y.model_dump(),
            architecture_ids=body.architectures, budget_solves=body.budget_solves)
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


@router.get("/{study_id}/system-type-map")
def get_system_type_map(study_id: str,
                        project: AuthorizedProject = ProjectAccessDep,
                        db: DBSession = Depends(get_db),
                        user: User | None = Depends(optional_user)) -> dict:
    """The running map's progress, else the last one's cells with ``stale``
    when the base project changed since (404 if never run)."""
    from services.study import system_type_map_runner

    _refuse_unless_enabled()
    _load(project, study_id)
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    rec = system_type_map_runner.get(study_id, base_row=base,
                                     base_dir=_project_dir(project))
    if rec is None:
        raise HTTPException(404, detail={
            "error_kind": "system_type_map_never_run",
            "message": "the system type map has not been run"})
    return rec


@router.post("/{study_id}/system-type-map/abort")
def abort_system_type_map(study_id: str,
                          project: AuthorizedProject = ProjectAccessDep,
                          db: DBSession = Depends(get_db),
                          user: User | None = Depends(optional_user)) -> dict:
    """Stop a running map before its next solve; the cells not reached read
    ``not_reached`` and every throw-away fork is removed. Idempotent; 404
    when it never ran."""
    from routers.projects import _enforce_project_lock
    from services.study import system_type_map_runner

    _refuse_unless_enabled()
    base = _base_row(project, db, user)
    if base is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _enforce_project_lock(db, base, user)
    _load(project, study_id)
    try:
        return system_type_map_runner.abort(study_id, base_row=base,
                                            base_dir=_project_dir(project))
    except study_runner.RunRefused as exc:
        raise _run_error(exc) from None


# ── S7: the decision report — JSON, HTML, DOCX, XLSX ─────────────────────
#
# POST assembles the report from the last run's findings and cases (no
# solve) and stores it beside the study (`studies/<id>.report.json`, with the
# cases and the ledger it was built on, so every render is of the SAME
# report); the reads render that record. `stale` is recomputed on every read
# with the ONE hash rule the case route's 409 uses
# (`services/study/run_hashes.py`).
#
# Refusal rule for POST: nothing to report on is refused, typed — never run
# (404 `study_never_run`), the ledger edited since the run (409
# `ledger_changed_since_run`), the baseline's network missing or changed
# (409 `fork_changed_since_run`), a run replacing the forks (409
# `study_running`). A verdict, a tornado or a section that is not
# established is REPORTED as such, never refused: the omission is the
# finding. Only POST reads networks, so only POST takes the in-flight check;
# the reads hash fork files for `stale` and load nothing.

REPORT_AUX = "report"


def _report_record(project: AuthorizedProject, study_id: str):
    """
    (study, report, cases, ledger, engine_cash) of the stored report; 404 when
    never assembled. ``engine_cash`` (U2 WP9) is each engine case's cash series
    for the workbook's formula view; a record stored before WP9 has none.
    """
    from models.study import AssumptionsLedger, DecisionReport, InvestmentCase

    study = _load(project, study_id)
    try:
        raw = store.load_aux(_project_dir(project), study_id, REPORT_AUX)
    except store.StudyUnreadable:
        raise HTTPException(500, detail={"code": "study_unreadable",
                                         "message": "The report record cannot be read."}) from None
    if raw is None:
        raise HTTPException(404, detail={"error_kind": "report_never_assembled", "message": (
            "the report has not been assembled; POST the report first")})
    try:
        report = DecisionReport.model_validate(raw["report"])
        cases = {k: InvestmentCase.model_validate(v) for k, v in (raw.get("cases") or {}).items()}
        ledger = AssumptionsLedger.model_validate(raw["ledger"])
        engine_cash = dict(raw.get("engine_cash") or {})
    except (KeyError, TypeError, ValueError, ValidationError):
        raise HTTPException(500, detail={"code": "study_unreadable",
                                         "message": "The report record cannot be read."}) from None
    return study, report, cases, ledger, engine_cash


def _report_stale(report, study: DecisionStudy, project: AuthorizedProject,
                  db: DBSession) -> list[str]:
    """Live stale reasons: the study's own, the ledger, each option fork (one hash rule)."""
    return _report_read(report, study, project, db)[1]


def _report_read(report, study: DecisionStudy, project: AuthorizedProject, db: DBSession):
    """The report's verdict on the provenance graph and its reasons (PG-05)."""
    from db.models import Project
    from services.provenance_graph import studies
    from services.study import findings as study_findings

    def owned(fork_uuid: str):
        try:
            row = db.get(Project, uuid.UUID(str(fork_uuid)))
        except (TypeError, ValueError):
            return None
        if row is None or not study_forks.is_study_owned(
                row, study_id=study.study_id, base_uuid=project.uuid):
            return None
        return row

    def fork_hash_now(fork_uuid: str) -> str | None:
        row = owned(fork_uuid)
        return None if row is None else run_hashes.fork_file_hash(row)

    def fork_engine_now(fork_uuid: str) -> str | None:
        row = owned(fork_uuid)
        return None if row is None else run_hashes.fork_engine_digest(row)

    return studies.report_verdict(report, study, study_findings.study_ledger(study),
                                  fork_hash_now, fork_engine_now=fork_engine_now)


def _report_out(report, read) -> dict:
    """The report as the routes send it: ``stale`` and ``stale_reasons`` as before, and ``verdict`` (its state and
    broken edges, each with ``needs_run``) so the client never parses the reasons."""
    from services.provenance_graph import studies
    from services.study import report as study_report

    verdict, reasons = read
    return {"available": study_report.report_available(report),
            **report.model_dump(mode="json", by_alias=True),
            "stale": bool(reasons), "stale_reasons": reasons,
            "verdict": studies.verdict_wire(verdict)}


@router.post("/{study_id}/report")
def assemble_report(study_id: str,
                    project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db),
                    user: User | None = Depends(optional_user)) -> dict:
    """
    Assemble the decision report (plan S7) from the last run's findings and
    option cases, read from the option forks' files (no solve), and store
    it. The refusal rule is stated above. Reads the fork networks, so it
    takes its own context-parameterised in-flight check: 409 while a run of
    this study replaces them (the path project's context, not the active
    one).
    """
    from services.study import findings as study_findings
    from services.study import report as study_report

    _refuse_unless_enabled()
    _check_lock(db, project, user)
    study = _load(project, study_id)
    if _base_row(project, db, user) is None:
        raise HTTPException(404, f"Project '{project.name}' not found")
    _refuse_while_a_run_runs(project, study_id)
    try:
        report, inputs = study_report.assemble_decision_report(
            study, _project_dir(project), db, project.uuid)
        study_report.validate_prose(report)
    except study_findings.FindingsRefused as exc:
        raise HTTPException(exc.status, detail=exc.detail) from None
    except study_report.ProseError as exc:
        raise HTTPException(422, detail=exc.detail) from None
    record = {"report": report.model_dump(mode="json", by_alias=True),
              "cases": {k: c.model_dump(mode="json", by_alias=True)
                        for k, c in inputs.cases.items()},
              "ledger": inputs.ledger.model_dump(mode="json", by_alias=True),
              "engine_cash": inputs.engine_cash}
    with _WRITE_LOCK:
        try:
            store.save_aux(_project_dir(project), study_id, REPORT_AUX, record)
        except store.StudyTooLarge as exc:
            raise HTTPException(413, str(exc)) from None
        current = _load(project, study_id)
        _save(project, current.model_copy(update={
            "report_ref": store.aux_ref(study_id, REPORT_AUX), "updated_at": _now()}))
    return _report_out(report, _report_read(report, current, project, db))


@router.get("/{study_id}/report")
def get_report(study_id: str,
               project: AuthorizedProject = ProjectAccessDep,
               db: DBSession = Depends(get_db)) -> dict:
    """
    The stored report with ``stale`` recomputed now. ``available``
    (ADR-0003) is true when its verdict is established; 404
    ``report_never_assembled`` before the first POST.
    """
    _refuse_unless_enabled()
    study, report, _cases, _ledger, _cash = _report_record(project, study_id)
    return _report_out(report, _report_read(report, study, project, db))


def _render_headers(filename: str) -> dict[str, str]:
    return {"Content-Disposition": content_disposition(filename),
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff"}


@router.get("/{study_id}/report.html")
def get_report_html(study_id: str,
                    project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db)) -> Response:
    """The report as printable HTML (escaped, CSP sandbox, charts inline as PNG)."""
    from services.study import report as study_report
    from services.study.render_html import render_html

    _refuse_unless_enabled()
    study, report, _cases, _ledger, _cash = _report_record(project, study_id)
    reasons = _report_stale(report, study, project, db)
    try:
        html = render_html(report, stale=bool(reasons), stale_reasons=reasons)
    except study_report.ProseError as exc:
        raise HTTPException(422, detail=exc.detail) from None
    return Response(content=html, media_type="text/html; charset=utf-8",
                    headers=_render_headers(f"{study.name} - decision report.html"))


@router.get("/{study_id}/report.docx")
def get_report_docx(study_id: str,
                    project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db)) -> Response:
    """The report as a Word document (python-docx)."""
    from services.study import report as study_report
    from services.study.render_docx import render_docx

    _refuse_unless_enabled()
    study, report, _cases, _ledger, _cash = _report_record(project, study_id)
    reasons = _report_stale(report, study, project, db)
    try:
        content = render_docx(report, stale=bool(reasons), stale_reasons=reasons)
    except study_report.ProseError as exc:
        raise HTTPException(422, detail=exc.detail) from None
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=_render_headers(f"{study.name} - decision report.docx"))


@router.get("/{study_id}/report.xlsx")
def get_report_xlsx(study_id: str,
                    project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db)) -> Response:
    """
    The report workbook: verdict, streams, tornado, ledger, provenance and each
    case on the engine's cash series (U2 WP9).
    """
    from services.study import report as study_report
    from services.study.report_xlsx import write_report_xlsx

    _refuse_unless_enabled()
    study, report, cases, ledger, engine_cash = _report_record(project, study_id)
    reasons = _report_stale(report, study, project, db)
    try:
        content = write_report_xlsx(report, cases, ledger, stale=bool(reasons),
                                    stale_reasons=reasons, engine_cash=engine_cash)
    except study_report.ProseError as exc:
        raise HTTPException(422, detail=exc.detail) from None
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=_render_headers(f"{study.name} - decision report.xlsx"))
