"""
Report generation routes (WP3) — `/api/projects/{name}/reports/generate…`.

  POST /{name}/reports/generate                                 start the job → {status: "running", report_id}
  GET  /{name}/reports/generate/status                          the job record (204 when never run)
  POST /{name}/reports/generate/abort                           set the stop event (idempotent; 404 never run)
  POST /{name}/reports/{report_id}/sections/{section_id}/regenerate
                                                                one section again → version+1; with no
                                                                `instruction` the section's
                                                                `pending_instruction` (WP12/13) is used
                                                                and cleared on the new version
  POST /{name}/reports/{report_id}/template/plan                the "mapping" job (WP11): propose how an
                                                                untagged template's headings map onto the report

`POST …/generate` takes `template_file_id` (WP11): the new report is bound to
that upload and, when `language` is omitted, the template's detected
language is the report's (else "en").

Mounted under `/api/projects` right after `routers/reports.py` (WP1/WP5),
with the same `ProjectAccessDep` and the same edit-lock check as the
evidence-only POST. The evidence is collected HERE, in the request, exactly
as `routers/reports.py::create_report` collects it (`_current_eh_report`,
`_current_study_report`, the worksheet, WP4's figures) — so the worker
thread never touches result state or the PyPSA lock.

The provider is resolved through the seam the chat harness uses:
`llm_config.resolve_profile(None)` (the ACTIVE profile) and
`chat_service._provider_for_profile`. A profile that cannot be built answers
400 with the seam's own neutral kind (`missing_api_key`,
`sdk_not_installed`, …); the job record carries the profile id and model so
the report says who wrote it.

Job state lives in the session's solver state under `report_job` (the
`eh_study` shape: `thread` and `stop_event` never reach the wire).
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from routers.reports import (
    _bound,
    _check_lock,
    _require_open,
    _current_chapter_sources,
    _current_eh_report,
    _current_study_report,
    _http,
    _latest_or_404,
    _render_figures,
    _resolve_template,
    _template_not_untagged,
    open_project_view,
    store_evidence_only_report,
)
from services.pypsa_service import PyPSAService
from services.reports import store, templates
from services.reports.evidence import DISPLAY_ONLY_KINDS
from services.reports.report_job import (
    ReportJobInFlight,
    SummarySectionUnknown,
    assistant_strict_active,
    interrupted_job,
    pending_instruction_of,
    public_record,
    start_mapping_job,
    start_report_job,
)

logger = logging.getLogger(__name__)
router = APIRouter()

JOB_KEY = "report_job"


class SummaryDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section_id: str
    sections: list[str]


class GenerateReportBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = None
    # None → the template's detected language when one is given, else "en".
    language: str | None = None
    sections: list[str] | None = Field(default=None, min_length=1)
    instruction: str | None = None
    template_file_id: str | None = None
    # AA-05 Y1: each declared summary section and the section ids whose
    # evidence facts it may quote in a strict job.
    summaries: list[SummaryDeclaration] | None = None
    # business-case 19: "top_npv" (with n, 1..10, default 3) or "greatest_irr", ranked over
    # the decision study `study_id` (default: the newest with an assembled report); 19b:
    # "per_participant" with `participant`, read from the stored investment case.
    variant: str | None = None
    n: int | None = None
    study_id: str | None = None
    # business-case 19b: with variant "per_participant", the declared participant id.
    participant: str | None = None


class ProposeMappingBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    # None → the template's detected language, else the report's, else "en".
    language: str | None = None


class RegenerateSectionBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    instruction: str | None = None
    language: str | None = None


# ── seams (module attributes so a test can replace them) ────────────────────


def _resolve_profile() -> Any:
    from services import llm_config
    try:
        return llm_config.resolve_profile(None)
    except llm_config.ActiveProfileUnusableError as exc:
        raise HTTPException(status_code=409, detail={
            "error_kind": "active_profile_unusable",
            "message": (
                f"{exc.problem}. Choose another model in Settings, then make "
                "the report again."
            ),
        }) from exc


def _provider_for_profile(profile: Any) -> tuple[Any, str | None]:
    """`(provider, error_kind|None)` — the chat harness's own factory."""
    from services import chat_service
    return chat_service._provider_for_profile(profile)


def _provider_or_400(profile: Any) -> Any:
    provider, err = _provider_for_profile(profile)
    if provider is not None:
        return provider
    if err == "missing_api_key":
        raise HTTPException(400, {
            "error_kind": "missing_api_key",
            "message": f"The active LLM profile ({profile.id}) has no API key "
                       "configured; add one in the LLM settings or pick another "
                       "profile.",
        })
    if err == "sdk_not_installed":
        raise HTTPException(400, {
            "error_kind": "sdk_not_installed",
            "message": f"The SDK the active LLM profile ({profile.id}) needs is "
                       "not installed in this build.",
        })
    raise HTTPException(400, {
        "error_kind": err or "internal_error",
        "message": f"The active LLM profile ({profile.id}) cannot be used: {err}.",
    })


def _state() -> Any:
    from routers.simulation import _state
    return _state


# ── evidence ────────────────────────────────────────────────────────────────


def _evidence_for(project: AuthorizedProject, *, harness_run: dict | None = None):
    """The session's evidence and WP4's figures, as the evidence-only POST reads them.
    `harness_run` (a run's harness chapter source) is passed only by the
    harness's stage-7 launch (`harness/run_report.py`), never by a route."""
    from services.adequacy.worksheet import load_worksheet
    from services.reports.evidence import collect_evidence

    with open_project_view(project):
        eh_report = _current_eh_report()
        study_report = _current_study_report()
        worksheet = load_worksheet(project.directory)
        evidence = collect_evidence(study_report=study_report, eh_report=eh_report,
                                    worksheet=worksheet, harness_run=harness_run,
                                    **_current_chapter_sources(project))
        figure_pngs = _render_figures(eh_report, project.directory,
                                      charts=harness_run is None and not assistant_strict_active(),
                                      evidence=evidence)
    # Screening, template assumptions and the model summary alone are not
    # evidence to report on; a current solve's network chapters are (LC-21).
    if not any(s.status == "ok" for s in evidence.sections.values()
               if s.kind not in ("grid_readiness", "template_ledger", "harness_run",
                                 *DISPLAY_ONLY_KINDS)
               and s.section_id != "model_summary"):
        raise HTTPException(400, {
            "error_kind": "no_evidence",
            "message": "Nothing to report on: no current solve, no Energy Hub reference "
                       "design, no reliability surface and no expert worksheet rows exist "
                       "in this session. Solve the network, run a study (run_eh_study or "
                       "an adequacy study), or create an evidence-only report.",
        })
    return evidence, figure_pngs


def _in_flight(exc: Exception) -> HTTPException:
    return HTTPException(409, {
        "error_kind": "report_job_in_flight",
        "message": "A report is already being generated — wait for it to "
                   "finish or abort it.",
    })


def _start(project: AuthorizedProject, *, user_id: Any, **kwargs: Any) -> str:
    # AA-05 S4 (V2): strict only from the assistant's in-process switch;
    # no request field reaches it.
    if "strict" not in kwargs and assistant_strict_active():
        kwargs["strict"] = True
    try:
        # Project-viewer-role 02: the requester and the project row's id, so
        # the job reads the role again before it saves.
        return start_report_job(
            project_name=project.name, project_dir=project.directory,
            user_id=user_id, project_id=project.uuid,
            lock=PyPSAService.get_solver_state_lock(), state=_state(), **kwargs)
    except ReportJobInFlight as exc:
        raise _in_flight(exc) from exc
    except store.ReportBusy as exc:
        raise _http(exc) from exc
    except SummarySectionUnknown as exc:
        raise HTTPException(400, {
            "error_kind": "summary_section_unknown",
            "message": f"The summary declaration names the section {exc.args[0]}, which the report does not have.",
        }) from exc
    except KeyError as exc:
        raise HTTPException(404, {
            "error_kind": "report_section_not_found",
            "message": f"The report has no section {exc.args[0]!r}.",
        }) from exc


def _summaries(declared: list[SummaryDeclaration] | None) -> dict[str, list[str]] | None:
    """The body's summary declarations as {section_id: listed ids}; a section
    declared twice refuses, as an unknown one does (AA-05 Y1)."""
    if not declared:
        return None
    out: dict[str, list[str]] = {}
    for item in declared:
        if item.section_id in out:
            raise HTTPException(400, {
                "error_kind": "summary_section_unknown",
                "message": f"The summary section {item.section_id} is declared twice.",
            })
        out[item.section_id] = list(item.sections)
    return out


def _stored_ic_report() -> dict | None:
    """The stored investment-case report as a dump, or None when there is none or it cannot be read."""
    from pydantic import ValidationError

    from services.finance.report import load_ic_report

    try:
        report = load_ic_report(_state())
    except ValidationError:
        logger.warning("reports: the stored investment case could not be read", exc_info=True)
        return None
    return None if report is None else report.model_dump(mode="json")


def _declared_now() -> dict[str, str]:
    """The participants the commercial config declares today: id → name (the role in words
    when it has no name)."""
    from routers.simulation import get_value_flows

    raw = get_value_flows().get("value_flows")
    return {str(p["id"]): str(p.get("name") or "").strip()
            or str(p.get("role") or "").replace("_", " ")
            for p in (raw or {}).get("participants") or []
            if isinstance(p, dict) and p.get("id")}


def _participant_view(body: GenerateReportBody):
    """One participant's view from the stored investment case, 409 when that case is missing
    or out of date (the investment case's own check)."""
    from routers.results import _bc_ic_check
    from services.study import option_ranking as OR

    if body.study_id is not None:
        raise HTTPException(422, {"error_kind": "report_variant_invalid",
                                  "message": "study_id goes with the ranking variants only."})
    _bc_ic_check()
    try:
        return OR.participant_view(_stored_ic_report(), body.participant or "", _declared_now())
    except OR.VariantError as exc:
        raise HTTPException(exc.status, {"error_kind": exc.kind, "message": exc.message}) from None


def _option_ranking(project: AuthorizedProject, db: DBSession, body: GenerateReportBody):
    """The body's report variant as a ranking (business-case 19) or a participant view (19b),
    or None for the standard report. A stray `n`, `study_id` or `participant` without its
    variant refuses as an unknown variant does."""
    from routers import studies
    from services.study import option_ranking as OR

    if body.variant is None:
        if body.n is not None or body.study_id is not None or body.participant is not None:
            raise HTTPException(422, {"error_kind": "report_variant_invalid",
                                      "message": "n, study_id and participant go with a report variant."})
        return None
    try:
        OR.check_request(body.variant, body.n, body.participant)
    except OR.VariantError as exc:
        raise HTTPException(exc.status, {"error_kind": exc.kind, "message": exc.message}) from None
    if body.variant == OR.PER_PARTICIPANT:
        return _participant_view(body)
    study_id = body.study_id or studies.report_variants(project, db)["study_id"]
    if study_id is None:
        raise HTTPException(422, {"error_kind": "report_variant_too_few_options",
                                  "message": "No compared options: run a study first."})
    return studies.ranking_for_study(project, study_id, db, body.variant, body.n)


_NO_LLM_KINDS = ("missing_api_key", "sdk_not_installed")


def _plain_report_if_no_llm(project: AuthorizedProject, profile: Any,
                            body: GenerateReportBody, option_ranking: Any = None,
                            unusable: str | None = None) -> dict | None:
    """TE2E-16-PLAIN-1: with no usable LLM profile (`missing_api_key` or
    `sdk_not_installed` only), Generate report stores the plain evidence-only
    report built from the stored results (no key needed) and answers
    `{status: "done", mode: "plain"}`; no job starts. `None` keeps today's path.

    Never plain: the assistant's strict call (the chat tool polls a job), and a
    body with an LLM-only input — a template, an instruction, summaries, a
    section subset or a language other than English — which a plain report
    cannot honour, so those keep the 400 naming the missing key. `title`
    carries over.

    `unusable` says that and why the chosen profile cannot be read; there is no
    `profile` then, and the answer carries the reason as `model_problem`."""
    if assistant_strict_active():
        return None
    if (body.template_file_id is not None or (body.instruction or "").strip()
            or body.summaries or body.sections
            or (body.language or "en").strip().lower() != "en"):
        return None
    if unusable is None:
        _provider, err = _provider_for_profile(profile)
        if err not in _NO_LLM_KINDS:
            return None
    evidence, figure_pngs = _evidence_for(project)
    stored = store_evidence_only_report(project, evidence, figure_pngs, body.title,
                                        option_ranking=option_ranking)
    out = {"status": "done", "report_id": stored["report_id"], "mode": "plain"}
    return out if unusable is None else {**out, "model_problem": unusable}


# ── routes ──────────────────────────────────────────────────────────────────


@router.get("/{name}/report-variants")
def report_variants(project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db)) -> dict:
    """What Generate report may offer as variants (business-case 19): the newest study with an
    assembled report, how many options carry an NPV or an IRR, and whether its compare is stale."""
    from routers import studies

    from services.study import option_ranking as OR

    out = studies.report_variants(project, db)
    # 19b: the parties of the stored investment case, whatever the studies hold; none while
    # that case is out of date (generate would refuse them with a 409).
    from routers.results import _bc_ic_current

    parties = OR.participants_offered(_stored_ic_report()) if _bc_ic_current() is None else []
    return {**out, "participants": parties}


@router.post("/{name}/reports/generate")
def generate_report(body: GenerateReportBody,
                    project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db),
                    user: User | None = Depends(optional_user)) -> dict:
    """
    Start a generated report (v1) from the session's current result state on
    the active LLM profile. Poll `GET …/generate/status`; read the document
    through `GET /{name}/reports/{report_id}` once `done` or `aborted`.
    """
    _check_lock(project, db, user)
    _require_open(project)
    template_kwargs: dict[str, Any] = {}
    language = body.language
    if body.template_file_id is not None:
        # Resolved BEFORE the provider and the evidence: a bad template is a
        # 4xx with nothing claimed, as an unknown section is.
        _data, outline = _resolve_template(project, body.template_file_id)
        template_kwargs = {
            "template_file_id": body.template_file_id,
            "meta_updates": {"template_mode": outline.mode,
                             "template_language": outline.language},
        }
        language = language or outline.language
    with open_project_view(project):
        option_ranking = _option_ranking(project, db, body)
    try:
        profile = _resolve_profile()
    except HTTPException as exc:
        # Only a report that needs the model stops here.
        plain = _plain_report_if_no_llm(
            project, None, body, option_ranking, unusable=exc.__cause__.problem)
        if plain is None:
            raise
        return plain
    plain = _plain_report_if_no_llm(project, profile, body, option_ranking)
    if plain is not None:
        return plain
    provider = _provider_or_400(profile)
    evidence, figure_pngs = _evidence_for(project)
    report_id = _start(
        project, user_id=user.id if user else None, evidence=evidence, figure_pngs=figure_pngs, profile=profile,
        provider=provider, language=language or "en",
        sections=body.sections, instruction=body.instruction, title=body.title,
        summaries=_summaries(body.summaries), option_ranking=option_ranking,
        **template_kwargs)
    return {"status": "running", "report_id": report_id}


@router.post("/{name}/reports/{report_id}/template/plan")
def propose_template_plan(report_id: str, body: ProposeMappingBody,
                          project: AuthorizedProject = ProjectAccessDep,
                          db: DBSession = Depends(get_db),
                          user: User | None = Depends(optional_user)) -> dict:
    """
    Start the mapping job for the report's bound UNTAGGED template: one
    generation call on the active LLM profile proposes how the template's
    headings map onto the report's sections; the sanitised plan lands in the
    report's meta (`GET …/template` shows it, `PUT …/template/plan` edits
    it, the export uses it). Same slot as generate: `GET …/generate/status`
    (`mode: "mapping"`) and `POST …/generate/abort` cover it.
    """
    doc = _latest_or_404(project, report_id)
    _check_lock(project, db, user)
    # The run record goes to the open project.
    _require_open(project, "The template is mapped in the open project", "map the template")
    _data, outline = _bound(project, doc)
    if outline.mode != "untagged":
        raise _template_not_untagged(outline.mode)
    try:
        # Through the accessor, so a checkout without WP10's module answers
        # here, before anything is claimed, and a test's fake is honoured.
        templates._propose_mapping()
    except ImportError as exc:
        raise HTTPException(500, {
            "error_kind": "tool_error",
            "message": "Untagged templates are not available in this build "
                       "(services.reports.template_untagged is missing).",
        }) from exc
    profile = _resolve_profile()
    provider = _provider_or_400(profile)
    language = body.language or outline.language or doc.language or "en"
    try:
        start_mapping_job(
            project_name=project.name, project_dir=project.directory,
            document=doc, outline=outline, profile=profile, provider=provider,
            language=language, user_id=user.id if user else None, project_id=project.uuid,
            lock=PyPSAService.get_solver_state_lock(), state=_state())
    except ReportJobInFlight as exc:
        raise _in_flight(exc) from exc
    except store.ReportBusy as exc:
        raise _http(exc) from exc
    return {"status": "running", "report_id": report_id}


class ReportActivity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    writing: bool


@router.get("/{name}/reports/generate/in-use")
def get_report_activity(
    response: Response, project: AuthorizedProject = ProjectAccessDep
) -> ReportActivity:
    """Whether this process is writing a report in this project's folder.

    A job in a different folder is private. It can still occupy the shared
    slot and prevent a new start even when this answer is false.
    """
    from services.reports.report_job import running_for

    response.headers["Cache-Control"] = "no-store"
    return ReportActivity(writing=running_for(project.directory))


@router.get("/{name}/reports/generate/status")
def get_generate_status(project: AuthorizedProject = ProjectAccessDep):
    """The job record without its thread handle and stop event; 204 when never run.

    LC48B-RESUME-1: with no record in this process but a job marker on disk
    that still reads running, a restart interrupted that job: 409
    `report_interrupted` (status `interrupted`, its report id). Nothing
    re-runs it; generating again replaces the marker."""
    from starlette.responses import Response

    _require_open(project, "A report job is read in the open project", "read its status")

    with PyPSAService.get_solver_state_lock():
        record = public_record(_state().get(JOB_KEY))
    if record is None:
        lost = interrupted_job(project.directory)
        if lost is not None:
            raise HTTPException(409, {
                "error_kind": "report_interrupted",
                **lost,
                "message": "The report job was interrupted by a server restart "
                           "before it finished.",
                "hint": "generate the report again",
            })
        return Response(status_code=204)
    return record


@router.post("/{name}/reports/generate/abort")
def abort_generate(project: AuthorizedProject = ProjectAccessDep) -> dict:
    """Ask the running job to stop after the current section. Idempotent."""
    _require_open(project, "A report job is stopped in the open project", "stop it")
    with PyPSAService.get_solver_state_lock():
        record = _state().get(JOB_KEY)
        if not record:
            raise HTTPException(404, {
                "error_kind": "report_job_not_found",
                "message": "No report generation has been run in this session.",
            })
        event = record.get("stop_event")
        status = record.get("status")
    if event is not None:
        event.set()
    return {"status": status, "aborting": status == "running"}


@router.post("/{name}/reports/{report_id}/sections/{section_id}/regenerate")
def regenerate_section(report_id: str, section_id: str, body: RegenerateSectionBody,
                       project: AuthorizedProject = ProjectAccessDep,
                       db: DBSession = Depends(get_db),
                       user: User | None = Depends(optional_user)) -> dict:
    """
    Write one section again, with an optional instruction, from the latest
    version of the report; the result is saved as the next version with
    every other section unchanged.

    WP13: when `instruction` is omitted and the section carries a
    `pending_instruction` (a comment the user left in Word, stored by the
    round trip), the job uses it; either way the new version clears it.
    The answer says which was used (`instruction_source`: "body",
    "pending" or null).
    """
    try:
        store.validate_report_id(report_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    _check_lock(project, db, user)
    _require_open(project)
    try:
        base = store.load_report(project.directory, report_id)
    except store.ReportStoreError as exc:
        raise _http(exc) from exc
    section = next((s for s in base.sections if s.section_id == section_id), None)
    if section is None:
        raise HTTPException(404, {
            "error_kind": "report_section_not_found",
            "message": f"Report {report_id} has no section {section_id!r}.",
        })
    instruction = (body.instruction or "").strip() or None
    source: str | None = "body" if instruction else None
    if instruction is None:
        instruction = pending_instruction_of(section)
        source = "pending" if instruction else None
    profile = _resolve_profile()
    provider = _provider_or_400(profile)
    evidence, figure_pngs = _evidence_for(project)
    _start(
        project, user_id=user.id if user else None, evidence=evidence, figure_pngs=figure_pngs, profile=profile,
        provider=provider, language=body.language or base.language or "en",
        instruction=instruction, base_document=base,
        regenerate_section=section_id)
    return {"status": "running", "report_id": report_id, "version": base.version,
            "instruction_source": source}
