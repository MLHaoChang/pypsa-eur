"""Verified outcomes of blocking foreground jobs (assistant assurance issue 04, S1).

`classify` is a pure function. Its two inputs are the call's own submission
record, captured when the loop minted the job handle, and an independent read
of live state taken after the call: the solver record bound to the handle and
the run's evidence marker. It never reads the handler's returned status
fields (GK B J1). Every unreadable, missing or other-identity input gives
"uncertain", never "completed" (#1079, J2/J3).

Scope: run_simulation, run_ac_pf_stage, wait_for_job on an `fg:` handle and
abort_simulation. wait_for_job on study (`ad:`), report (`rpt:`) or queue
jobs (S7) maps job_adapters' neutral view through `classify_job`.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

# Version 2 (issue 11 S2) adds "unverified"; a version-1 block never carries it,
# so readers accept both (frontend toolOutcome.ts).
VERSION = 2
JOB_TOOLS = frozenset(
    {"run_simulation", "run_ac_pf_stage", "wait_for_job", "abort_simulation"}
)
OUTCOMES = (
    "submitted",
    "running",
    "completed",
    "partial",
    "failed",
    "cancel_requested",
    "cancelled",
    "denied",
    "uncertain",
    "unverified",
)

_LOCK = threading.Lock()
_SUBMISSIONS: OrderedDict[str, dict] = OrderedDict()
_MAX = 512


def note_submission(job_id: str, ctx: Any, token: dict | None) -> None:
    """Record the call's own identity when the loop mints a foreground handle.

    `token` is run_evidence.start_foreground_run's return; None (an unsaved
    scratch network) leaves no run marker, so the job can never read completed.
    """
    from harness import job_adapters as ja

    with ja._LOCK:
        handle = ja._FOREGROUND.get(job_id)
        binding = ja._ACTIVITY_BINDINGS.get(job_id)
    record = {
        "job_id": job_id,
        "tool_use_id": handle.tool_use_id if handle else None,
        "project": str(handle.project_uuid) if handle and handle.project_uuid else None,
        "ctx": binding[0] if binding else None,
        "worker": binding[2] if binding else None,
        "run_id": token.get("run_id") if token else None,
        "started_at": token.get("started_at") if token else None,
        "evidence": (token["root"], token["project_id"]) if token else None,
    }
    with _LOCK:
        _SUBMISSIONS[job_id] = record
        while len(_SUBMISSIONS) > _MAX:
            _SUBMISSIONS.popitem(last=False)


def denied(kind: str) -> dict:
    """The `_outcome` of a pre-effect refusal (S4a): nothing ran, `reason` is its kind."""
    return {"version": VERSION, "outcome": "denied", "reason": kind}


def submission(job_id: Any) -> dict | None:
    with _LOCK:
        return (
            dict(_SUBMISSIONS[job_id])
            if isinstance(job_id, str) and job_id in _SUBMISSIONS
            else None
        )


def _by_tool_use(tool_use_id: str) -> dict | None:
    with _LOCK:
        found = [r for r in _SUBMISSIONS.values() if r["tool_use_id"] == tool_use_id]
    return dict(found[-1]) if found else None


def _bound_to_live_record() -> dict | None:
    """The submission whose worker is the live solver record's own (abort's target)."""
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    with ctx.solver_state_lock:
        worker = ctx.solver_state.get("thread")
    with _LOCK:
        found = [
            r
            for r in _SUBMISSIONS.values()
            if worker is not None and r["worker"] is worker and r["ctx"] == id(ctx)
        ]
    return dict(found[-1]) if found else None


def read_live(expected: dict) -> dict:
    """Independent read after the call. Raises nothing: a failure is a read error."""
    try:
        from services import run_evidence
        from services.pypsa_service import PyPSAService

        ctx = PyPSAService.get_active_context()
        with ctx.solver_state_lock:
            state = ctx.solver_state
            live = {
                k: state.get(k)
                for k in (
                    "status",
                    "kind",
                    "ac_pf_error",
                    "ac_pf_converged_count",
                    "ac_pf_total_snapshots",
                )
            }
            live["worker"] = state.get("thread")
        live["ctx"] = id(ctx)
        live["project"] = str(ctx.project_uuid) if ctx.project_uuid else None
        run = None
        if expected.get("evidence") and expected.get("run_id"):
            root, project_id = expected["evidence"]
            run = run_evidence._load_run(root, project_id, expected["run_id"])
        live["run"] = (
            {k: run.get(k) for k in ("run_id", "job_id", "started_at")}
            if isinstance(run, dict)
            else None
        )
        return live
    except Exception as exc:  # noqa: BLE001 -- an unreadable outcome is uncertain (#1079)
        return {"error": type(exc).__name__}


def _counts(read: dict) -> tuple[int, int] | None:
    ok, total = read.get("ac_pf_converged_count"), read.get("ac_pf_total_snapshots")
    if (
        type(ok) is not int
        or type(total) is not int
        or total < 1
        or not 0 <= ok <= total
    ):
        return None
    return ok, total


def classify(
    tool: str, expected: dict | None, read: dict | None, *, abort: bool = False
) -> dict:
    """Pure: the outcome of one job call from its own submission and an independent read."""

    def out(outcome, reason=None):
        return {"outcome": outcome, "reason": reason}

    if expected is None:
        return out("uncertain", "no_submission")
    if not isinstance(read, dict) or "error" in read:
        return out("uncertain", "read_failed")
    if expected.get("ctx") is None or read.get("ctx") != expected["ctx"]:
        return out("uncertain", "other_context")
    if expected.get("project") is None or read.get("project") != expected["project"]:
        return out("uncertain", "other_project")
    if expected.get("worker") is None or read.get("worker") is not expected["worker"]:
        return out("uncertain", "other_job")
    run = read.get("run")
    if expected.get("run_id") is None or not isinstance(run, dict):
        return out("uncertain", "no_run_record")
    if (
        run.get("run_id") != expected["run_id"]
        or run.get("job_id") != expected["job_id"]
    ):
        return out("uncertain", "other_run")
    if run.get("started_at") != expected.get("started_at"):
        return out("uncertain", "other_start")
    status = read.get("status")
    if status == "running":
        return out("cancel_requested" if abort else "running")
    if status == "queued":
        return out("cancel_requested" if abort else "submitted")
    if status == "aborted":
        return out("cancelled")
    if status == "failed":
        return out("failed")
    if status == "completed":
        if read.get("kind") != "ac_pf":
            return out("completed")
        from services.run_grid_pf import flow_failed

        if flow_failed(read):
            return out("failed")
        counts = _counts(read)
        if counts is None:
            return out("uncertain", "convergence_unknown")
        return (
            out("completed")
            if counts[0] == counts[1]
            else out("partial", "snapshots_not_converged")
        )
    return out("uncertain", "status_unknown")


# ── S7: nonblocking jobs (wait_for_job on `ad:`, `rpt:` and queue handles) ───
#
# job_adapters' neutral outcome -> this module's outcome. `None` (still live)
# is read from the native status in `classify_job`. Keyed by every member of
# `job_adapters.OUTCOMES`, which a test checks, so a neutral outcome added
# later has no tool outcome until someone names one here.
NEUTRAL_OUTCOMES: dict[str, tuple[str, str | None]] = {
    "succeeded": ("completed", None),
    "failed": ("failed", None),
    # Only once a re-read still says so and the worker exited (`read_job`).
    "cancelled": ("cancelled", None),
    # A loop that finished without meeting its target: ran, not a success.
    "not_met": ("partial", "target_not_met"),
    # The study refused to start: no result. Not `denied`, which only the
    # confirm/guard modules emit for a refusal before the call (S4a).
    "refused": ("failed", "job_refused"),
    # A queue worker died mid-job: what it wrote is not known.
    "interrupted": ("uncertain", "interrupted"),
    "unknown": ("uncertain", "status_unknown"),
}
_LIVE_STATUS = {"running": "running", "queued": "submitted"}


def _queue_stop_confirmed(view: dict) -> bool:
    """Whether a queue job's `aborted` proves its work stopped.

    A queue job binds no worker thread here, so only the kind's own order can
    prove it: these kinds write `aborted` after their work returned. A Blender
    scene job does not: a stop before Popen returns raises CANCELLED while the
    container may still start (blender_worker `_spawn`). A job cancelled while
    still queued never started.
    """
    from services import solve_queue as sq

    detail = view.get("detail") or {}
    if detail.get("started_at") is None:
        return True
    return detail.get("kind") in (sq.KIND_SOLVE, sq.KIND_GRIDSPINE, sq.KIND_PROFILE_GEN)


def in_open_project(view: dict, ctx: Any) -> bool:
    """Whether a job's neutral view belongs to the project open in `ctx`.

    The queue's ACL is the org's, so a visible queue job may be another
    project's: it is bound to the open project's registry key. A native
    handle's project is checked by job_status (job_project_mismatch); this
    requires it to be named at all.
    """
    from harness import job_adapters as ja

    if view.get("family") == ja.QUEUE_FAMILY:
        bound = (view.get("detail") or {}).get("project_key")
        active = getattr(ctx, "registry_key", None)
    else:
        bound, active = view.get("project_id"), getattr(ctx, "project_uuid", None)
    return bound is not None and active is not None and str(bound) == str(active)


def read_job(job_id: Any) -> dict:
    """An independent read of one nonblocking job, as the acting user.

    `job_adapters.job_status` is the identity-bound `_snapshot_bound_job` read
    for study and report handles (the handle's own worker and start, its
    project) and the queue route's own ACL read for queue UUIDs. A `cancelled`
    read is taken again after checking that the handle's worker exited: an
    abort route may flip `aborted` before its worker leaves native code.
    """
    from fastapi import HTTPException

    from harness import job_adapters as ja
    from services import chat_tools

    from services.pypsa_service import PyPSAService

    actor = chat_tools.acting_user_id()
    try:
        view = ja.job_status(job_id, actor_id=actor)
        if view.get("outcome") == "cancelled":
            exited = (
                _queue_stop_confirmed(view)
                if view.get("family") == ja.QUEUE_FAMILY
                else ja._worker_exited(job_id)
            )
            view = {**ja.job_status(job_id, actor_id=actor), "worker_exited": exited}
        same = in_open_project(view, PyPSAService.get_active_context())
        return {**view, "same_project": same}
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        kind = detail.get("error_kind")
        if kind == "job_project_mismatch":
            return {"error": "other_project"}
        if exc.status_code == 404:
            return {"error": "job_not_found"}
        return {"error": "read_failed"}
    except Exception:  # noqa: BLE001 -- an unreadable job is uncertain (#1079).
        return {"error": "read_failed"}


def classify_job(job_id: Any, read: dict | None) -> dict:
    """Pure: the outcome of a wait on one nonblocking job from its neutral view."""

    def out(outcome, reason=None):
        return {"outcome": outcome, "reason": reason}

    if not isinstance(read, dict):
        return out("uncertain", "read_failed")
    if "error" in read:
        error = read["error"]
        return out(
            "uncertain",
            error if error in ("other_project", "job_not_found") else "read_failed",
        )
    if read.get("id") != job_id:
        return out("uncertain", "other_job")
    if read.get("same_project") is not True:
        return out("uncertain", "other_project")
    neutral = read.get("outcome")
    if neutral is None:
        live = _LIVE_STATUS.get(read.get("status"))
        return out(live) if live else out("uncertain", "status_unknown")
    if neutral == "cancelled" and read.get("worker_exited") is not True:
        return out("cancel_requested", "stop_unconfirmed")
    return out(*NEUTRAL_OUTCOMES.get(neutral, ("uncertain", "status_unknown")))


def project(tool: str, args: dict, tool_use_id: str) -> dict:
    """The `_outcome` block for one job tool result (ordinary turns)."""
    if tool == "wait_for_job":
        job_id = args.get("job_id")
        if not (isinstance(job_id, str) and job_id.startswith("fg:")):
            # S7: study, report and queue handles (named whichever way it reads).
            return {
                "version": VERSION,
                **classify_job(job_id, read_job(job_id)),
                "job_id": job_id if isinstance(job_id, str) else None,
            }
        expected = submission(job_id)
    elif tool == "abort_simulation":
        expected = _bound_to_live_record()
    else:
        expected = _by_tool_use(tool_use_id)
    verdict = classify(
        tool,
        expected,
        read_live(expected) if expected else None,
        abort=tool == "abort_simulation",
    )
    return {
        "version": VERSION,
        **verdict,
        "job_id": expected["job_id"] if expected else None,
    }


def _reset_for_tests() -> None:
    with _LOCK:
        _SUBMISSIONS.clear()


# ── S2: requested versus actual for component writes ─────────────────────────
#
# `note_write` runs in the dispatch seam after the edit counter's bump and
# before the handler: it records, per requested item, whether the row existed
# and (bulk update) the requested value coerced by the bulk path's own column
# rules. `read_write` reads the live network back under the PyPSA lock,
# between two reads of the edit counter. `classify_write` is pure. The
# handler's returned JSON is never read (GK B W1–W7).

ROW_WRITE_TOOLS = frozenset(
    {
        "bulk_update_components",
        "batch_create_components",
        "delete_component",
        "batch_delete_components",
    }
)
# Issue 04 S3: tools whose read-back compares the whole network with a snapshot.
IMPORT_FORMATS = {
    "import_network_nc": "netcdf",
    "import_csv_bundle": "csv_bundle",
    "import_excel": "excel",
    "import_matpower": "matpower",
}
EXPORT_FORMATS = {
    "export_network_nc": "netcdf",
    "export_csv_bundle": "csv_bundle",
    "export_excel": "excel",
    "export_matpower": "matpower",
}
# import_uploaded_network names its format in `format`.
IMPORT_TOOLS = frozenset(IMPORT_FORMATS) | {"import_uploaded_network"}
EXPORT_TOOLS = frozenset(EXPORT_FORMATS)
SNAPSHOT_TOOLS = frozenset({"undo_last"}) | IMPORT_TOOLS | EXPORT_TOOLS
# AA 42: tools whose read-back compares the user-series store (harness.series_readback).
SERIES_TOOLS = frozenset(
    {
        "upload_timeseries",
        "delete_timeseries",
        "generate_exemplary_timeseries",
        "upload_load_profile",
        "upload_generator_profile",
        "upload_link_profile",
        # AA 42 slice 2, group A: a pending profile applied, a provenance stamp.
        "apply_generated_profile",
        "apply_generated_profiles",
        "apply_default_series",
        "confirm_unrecorded_series",
    }
)
# AA 42 slice 2b: tools that write only the pending-profile store
# (harness.pending_readback): the job directory and the queue are read back.
PENDING_TOOLS = frozenset(
    {
        "generate_load_profile",
        "generate_availability_profile",
        "generate_series_profile",
        "generate_renewable_profile",
        "preview_default_series",
        "pending_profile_from_current",
        "refine_generated_profile",
        "upload_series_file",
        "upload_load_profiles_file",
    }
)
# AA 42 slice 2c: tools outside the network, read from their own store
# (harness.library_readback): a Library series, the active LLM profile.
STORE_TOOLS = frozenset({"import_library_series", "set_active_profile"})
# AA 40 (a): campus tools that write one file under the project folder, read
# back from the file (harness.campus_file_readback).
UPLOAD_EXPORT_TOOLS = frozenset(
    {"export_to_csv", "export_to_excel", "export_preview_png", "build_delivery"}
)  # AA 41a: harness.upload_export_readback
# AA 41b: derived exports saved as agent_export uploads
# (harness.derived_export_readback); export_eh_report_docx stays unverified.
DERIVED_EXPORT_TOOLS = frozenset(
    {
        "export_run_evidence",
        "export_experiment_comparison",
        "export_sensitivity_comparison",
        "export_asset_results",
        "export_results_workbook",
    }
)
# AA 41c: the report store's writers, read back from reports/<id>/
# (harness.reports_store_readback).
REPORTS_STORE_TOOLS = frozenset(
    {
        "create_evidence_report",
        "delete_report",
        "set_report_template",
        "set_report_mapping",
        "import_edited_report",
        "export_report_docx",
        "export_report_pdf",
    }
)
# AA 41d: the report-job tools and the study report, read back from the job
# registry, the reports store and the study files (harness.report_jobs_readback).
REPORT_JOB_TOOLS = frozenset(
    {
        "generate_report",
        "regenerate_report_section",
        "propose_report_mapping",
        "abort_report_generation",
        "generate_study_report",
    }
)
# AA 43b: the project-lifecycle tools that write the project store (registry
# rows, project folder files), read back from it
# (harness.project_lifecycle_readback).
PROJECT_LIFECYCLE_TOOLS = frozenset(
    {
        "update_project_layout",
        "update_project_settings",
        "update_project_scenario_metadata",
        "rename_project",
        "delete_project",
        "create_project_snapshot",
        "delete_project_snapshot",
    }
)
# AA 43e: the Library item tools and attach_tariff, read back from the Library
# store and the active commercial config (harness.library_item_readback).
LIBRARY_ITEM_TOOLS = frozenset(
    {"put_library_item", "import_urdb_tariff", "attach_tariff"}
)
# AA 43e: the upload-removing tools, read back from the project's uploads/
# folder (harness.upload_store_readback).
UPLOAD_STORE_TOOLS = frozenset({"delete_upload", "clear_uploads"})
# AA 43g: the grid-compliance tools, read back from the project's tracker file
# (harness.grid_compliance_readback).
GRID_COMPLIANCE_TOOLS = frozenset(
    {
        "grid_compliance_set_status",
        "grid_compliance_set_data",
        "grid_compliance_freeze",
        "grid_compliance_log_comment",
        "grid_compliance_answer_comment",
        "grid_compliance_build_pack",
    }
)
# AA 43d: the decision-study record tools, read back from the study's sidecar
# (harness.decision_study_readback).
DECISION_STUDY_TOOLS = frozenset(
    {"update_decision_study", "set_study_parameter", "delete_decision_study"}
)
# AA 43 slice 1: the solve-queue tools, read back from the queue's memory and
# its persisted rows (harness.solve_queue_readback).
SOLVE_QUEUE_TOOLS = frozenset(
    {
        "solve_queue_abort",
        "solve_queue_cancel_queued",
        "solve_queue_clear_finished",
        "solve_queue_dismiss",
        "solve_queue_enqueue",
        "solve_queue_requeue",
    }
)
# AA 43 slice f: the task, experiment and campaign tools, read back from the
# plan stores (harness.plan_store_readback).
PLAN_STORE_TOOLS = frozenset(
    {
        "start_task",
        "cancel_task",
        "resolve_task_step",
        "start_experiment",
        "prepare_experiment",
        "advance_experiment",
        "cancel_experiment",
        "start_campaign",
        "end_campaign",
    }
)
CAMPUS_FILE_TOOLS = frozenset(
    {
        "campus_save_campus",
        "campus_draft_campus",
        "campus_set_library",
        "campus_reset_library",
        "campus_set_switchgear_bays",
        "campus_set_island_config",
        "campus_run_island_study",
        "campus_set_grid_limit",
        "campus_reset_grid_limit",
    }
)
# AA 40 (b): grid-code tools, read back from the files under grid_codes/
# (harness.grid_code_readback).
GRID_CODE_TOOLS = frozenset(
    {
        "campus_upload_grid_code_document",
        "campus_delete_grid_code_document",
        "campus_extract_grid_code",
        "campus_new_grid_code_draft",
        "campus_save_grid_code_draft",
        "campus_confirm_grid_code_limit",
        "campus_delete_grid_code_draft",
        "campus_publish_grid_code",
        "campus_delete_published_grid_code",
    }
)
# AA 40 (c): gridspine study tools, read back from the project's gridspine/
# folder (harness.gridspine_readback).
GRIDSPINE_TOOLS = frozenset(
    {
        "gridspine_update_config",
        "gridspine_set_dispatch_source",
        "gridspine_create_study",
        "gridspine_edit_template_param",
        "gridspine_upload_external_dispatch",
        "gridspine_upload_readback",
        "gridspine_export_handoff_bundle",
        "gridspine_compute_capacity",
        "gridspine_assess_connection",
    }
)
# AA 40 (d): job start, job stop and cut tools, read back from the queue rows,
# the registries and the files they change (harness.job_readback).
CAMPUS_JOB_TOOLS = frozenset(
    {
        "campus_run_study",
        "campus_recommend_gfm_settings",
        "gridspine_run_pipeline",
        "campus_apply_gfm_settings",
        "campus_apply_island_cuts",
        "campus_remove_island_cut",
        "campus_clear_island_cuts",
        "campus_start_milp",
        "campus_cancel_milp",
        "campus_cancel_island_cuts",
    }
)
# AA 43 slice c: network-edit tools read back from the live network
# (harness.network_edit_readback).
NETWORK_EDIT_TOOLS = frozenset(
    {
        "create_component",
        "create_carrier",
        "update_component",
        "cascade_delete_bus",
        "set_snapshots",
        "set_multi_period_snapshots",
        "set_investment_periods",
        "set_snapshot_weightings",
        "set_investment_period_weightings",
    }
)
# Every tool that gets a write `_outcome`; the loop's projection reads this.
WRITE_TOOLS = (
    ROW_WRITE_TOOLS
    | SNAPSHOT_TOOLS
    | SERIES_TOOLS
    | PENDING_TOOLS
    | STORE_TOOLS
    | CAMPUS_FILE_TOOLS
    | UPLOAD_EXPORT_TOOLS
    | DERIVED_EXPORT_TOOLS
    | REPORTS_STORE_TOOLS
    | REPORT_JOB_TOOLS
    | SOLVE_QUEUE_TOOLS
    | GRID_CODE_TOOLS
    | GRIDSPINE_TOOLS
    | CAMPUS_JOB_TOOLS
    | PROJECT_LIFECYCLE_TOOLS
    | NETWORK_EDIT_TOOLS
    | LIBRARY_ITEM_TOOLS
    | UPLOAD_STORE_TOOLS
    | PLAN_STORE_TOOLS
    | DECISION_STUDY_TOOLS
    | GRID_COMPLIANCE_TOOLS
)
_MAX_PATHS = 5


class _Uncomparable:
    """A requested value the column rules refuse, or an attr with no column (W2)."""

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "UNCOMPARABLE"


UNCOMPARABLE = _Uncomparable()


def _static(n, component_class):
    from services.chat_tools import _GENERIC_CRUD_ATTRS

    attr = (
        "global_constraints"
        if component_class == "GlobalConstraint"
        else _GENERIC_CRUD_ATTRS.get(component_class)
    )
    if not attr:
        raise KeyError(component_class)
    return getattr(n, attr)


def _coerce(df, component_class, attr, value, name=None):
    """`value` as the bulk path would write it into `df[attr]`, or UNCOMPARABLE.

    `name` is the row a cell write lands on: a value it already stores is
    not refused (01a-3a, R4), as in the bulk loop."""
    from services.network_bulk import _coerce_bulk_value

    if attr not in df.columns:
        return UNCOMPARABLE
    try:
        targets = [name] if name is not None and name in df.index else None
        return _coerce_bulk_value(df, attr, value, component_class, targets)
    except Exception:  # noqa: BLE001 - a refused value is not comparable
        return UNCOMPARABLE


def _requested(tool: str, args: dict) -> tuple[str, list[dict]]:
    """(component_class, items) from the call's own arguments; ValueError when malformed."""
    cls = args.get("component_class")
    if not isinstance(cls, str):
        raise ValueError("component_class")
    if tool == "bulk_update_components":
        names, updates = args.get("names"), args.get("updates")
        if not isinstance(names, list) or not isinstance(updates, dict) or not updates:
            raise ValueError("bulk_args")
        return cls, [
            {"kind": "cell", "name": str(name), "attr": str(attr), "requested": value}
            for name in names
            for attr, value in updates.items()
        ]
    if tool == "batch_create_components":
        entries = args.get("components")
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) and isinstance(e.get("name"), str) for e in entries
        ):
            raise ValueError("create_args")
        return cls, [
            {
                "kind": "create",
                "name": e["name"],
                "attrs": {k: v for k, v in e.items() if k != "name"},
            }
            for e in entries
        ]
    names = [args.get("name")] if tool == "delete_component" else args.get("names")
    if not isinstance(names, list) or not all(isinstance(x, str) for x in names):
        raise ValueError("delete_args")
    return cls, [{"kind": "delete", "name": name} for name in names]


def note_write(tool: str, args: dict) -> dict | None:
    """The call's own request and the rows' prior presence, before the handler runs."""
    if tool == "undo_last":
        return note_undo()
    if tool in IMPORT_TOOLS:
        return note_import(tool, args)
    if tool in EXPORT_TOOLS:
        return note_export(tool)
    if tool in SERIES_TOOLS:
        from harness import series_readback

        return series_readback.note(tool, args)
    if tool in PENDING_TOOLS:
        from harness import pending_readback

        return pending_readback.note(tool, args)
    if tool in STORE_TOOLS:
        from harness import library_readback

        return library_readback.note(tool, args)
    if tool in CAMPUS_FILE_TOOLS:
        from harness import campus_file_readback

        return campus_file_readback.note(tool, args)
    if tool in UPLOAD_EXPORT_TOOLS:
        from harness import upload_export_readback

        return upload_export_readback.note(tool, args)
    if tool in DERIVED_EXPORT_TOOLS:
        from harness import derived_export_readback

        return derived_export_readback.note(tool, args)
    if tool in REPORTS_STORE_TOOLS:
        from harness import reports_store_readback

        return reports_store_readback.note(tool, args)
    if tool in REPORT_JOB_TOOLS:
        from harness import report_jobs_readback

        return report_jobs_readback.note(tool, args)
    if tool in PROJECT_LIFECYCLE_TOOLS:
        from harness import project_lifecycle_readback

        return project_lifecycle_readback.note(tool, args)
    if tool in LIBRARY_ITEM_TOOLS:
        from harness import library_item_readback

        return library_item_readback.note(tool, args)
    if tool in UPLOAD_STORE_TOOLS:
        from harness import upload_store_readback

        return upload_store_readback.note(tool, args)
    if tool in GRID_COMPLIANCE_TOOLS:
        from harness import grid_compliance_readback

        return grid_compliance_readback.note(tool, args)
    if tool in DECISION_STUDY_TOOLS:
        from harness import decision_study_readback

        return decision_study_readback.note(tool, args)
    if tool in SOLVE_QUEUE_TOOLS:
        from harness import solve_queue_readback

        return solve_queue_readback.note(tool, args)
    if tool in GRID_CODE_TOOLS:
        from harness import grid_code_readback

        return grid_code_readback.note(tool, args)
    if tool in GRIDSPINE_TOOLS:
        from harness import gridspine_readback

        return gridspine_readback.note(tool, args)
    if tool in CAMPUS_JOB_TOOLS:
        from harness import job_readback

        return job_readback.note(tool, args)
    if tool in NETWORK_EDIT_TOOLS:
        from harness import network_edit_readback

        return network_edit_readback.note(tool, args)
    if tool in PLAN_STORE_TOOLS:
        from harness import plan_store_readback

        return plan_store_readback.note(tool, args)
    if tool not in ROW_WRITE_TOOLS:
        return None
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    try:
        ctx = PyPSAService.get_active_context()
        cls, items = _requested(tool, args)
        with PyPSAService.get_lock():
            df = _static(ctx.network, cls)
            for item in items:
                item["before_present"] = item["name"] in df.index
                if item["kind"] == "cell":
                    item["expected"] = _coerce(
                        df, cls, item["attr"], item["requested"], item["name"]
                    )
            revision = dirty_state.revision(ctx)
            state = _live_state(ctx)  # S4b: the whole state before (G5/G6)
            carriers = sorted(str(c) for c in ctx.network.carriers.index)
            list_name = ctx.network.components[cls].list_name
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        return {"tool": tool, "error": True}
    return {
        "tool": tool,
        "ctx": ctx,  # the object, compared with `is` (GK B (26) R2)
        "cls": cls,
        "items": items,
        "revision": revision,
        "state": state,
        "carriers_before": carriers,
        "list_name": list_name,  # the user series key of `cls` ("generators")
    }


def read_write(note: dict | None) -> dict:
    """An independent read of the live rows the call named; never the handler's JSON."""
    if not note or note.get("error"):
        return {"error": "no_note"}
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    gate = note.get("gate") or {}
    try:
        active = PyPSAService.get_active_context()
        # A write the gate ran was pinned to the noted context (AA 49), so its
        # read judges that one even after the turn switched projects.
        ctx = note["ctx"] if gate and not gate.get("refused") else active
        if ctx is not note["ctx"]:
            return {"error": "other_context"}
        with ctx.mutation_lock:
            start = dirty_state.revision(ctx)
            df = _static(ctx.network, note["cls"])
            rows = {}
            for item in note["items"]:
                name = item["name"]
                present = name in df.index
                row = {"present": present}
                if present and item["kind"] == "cell":
                    row["value"] = (
                        df.at[name, item["attr"]]
                        if item["attr"] in df.columns
                        else UNCOMPARABLE
                    )
                    if item["attr"] == "carrier" and "carrier" in df.columns:
                        row["carrier"] = str(df.at[name, "carrier"])
                elif present and item["kind"] == "create":
                    if "carrier" in df.columns:
                        row["carrier"] = str(df.at[name, "carrier"])
                    row["attrs"] = {
                        attr: (
                            _coerce(df, note["cls"], attr, value),
                            df.at[name, attr] if attr in df.columns else UNCOMPARABLE,
                        )
                        for attr, value in item["attrs"].items()
                    }
                rows[name if item["kind"] != "cell" else f"{name}/{item['attr']}"] = row
            state = _live_state(ctx)
            end = dirty_state.revision(ctx)
    except Exception:  # noqa: BLE001 - an unreadable network reads uncertain
        return {"error": "readback_failed"}
    read = {"revision_start": start, "revision_end": end, "rows": rows, "state": state}
    if ctx is not active:  # the write stands in a project no longer open
        read["project"] = ctx.loaded_project
    return read


def _same(expected, actual) -> bool | None:
    """True/False, or None when the two cannot be compared."""
    import math

    if expected is UNCOMPARABLE or actual is UNCOMPARABLE:
        return None
    import numbers

    import numpy as np

    if isinstance(expected, (bool, np.bool_)) or isinstance(actual, (bool, np.bool_)):
        try:
            return (
                isinstance(expected, (bool, np.bool_))
                and isinstance(actual, (bool, np.bool_))
                and bool(expected) == bool(actual)
            )
        except Exception:  # noqa: BLE001
            return None
    if isinstance(expected, numbers.Real):
        try:
            a = float(actual)
        except (TypeError, ValueError):
            return False
        e = float(expected)
        if math.isnan(e) or math.isnan(a):
            return math.isnan(e) and math.isnan(a)
        return e == a
    if isinstance(expected, str):
        return isinstance(actual, str) and expected == actual
    if expected is None:
        return actual is None
    return None


def _path(cls: str, item: dict) -> str:
    return f"/{cls}/{item['name']}" + (
        f"/{item['attr']}" if item["kind"] == "cell" else ""
    )


def classify_write(note: dict | None, read: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain / denied for one write call.
    A write that stands in a project no longer open names it (AA 49)."""
    verdict = _classify_write(note, read)
    if isinstance(read, dict) and "project" in read:
        verdict["project"] = read["project"]
    return verdict


def _classify_write(note: dict | None, read: dict | None) -> dict:

    def out(outcome, reason=None, **extra):
        return {"outcome": outcome, "reason": reason, **extra}

    if not note or note.get("error"):
        return out("uncertain", "no_submission")
    gate = note.get("gate") or {}
    if gate.get("rolled_back"):
        # AA 39 (b): the gate found paths the call did not name and restored the
        # state from before it (`harness.write_gate`): nothing it asked stands.
        extra = gate.get("paths_extra") or []
        return out(
            "denied",
            "extra_edits",
            counts={"requested": len(note["items"]), "extra": len(extra)},
            paths_extra=extra[:_MAX_PATHS],
        )
    if not isinstance(read, dict) or "error" in read:
        return out("uncertain", "readback_failed")
    if (
        read.get("revision_start") != note["revision"]
        or read.get("revision_end") != note["revision"]
    ):
        return out("uncertain", "revision_moved")
    rows = read.get("rows") or {}
    done, not_done, unknown = [], [], []
    for item in note["items"]:
        key = (
            item["name"] if item["kind"] != "cell" else f"{item['name']}/{item['attr']}"
        )
        row = rows.get(key)
        if row is None:
            unknown.append(item)
            continue
        if item["kind"] == "delete":
            (
                done if item["before_present"] and not row["present"] else not_done
            ).append(item)
            continue
        if item["kind"] == "create":
            if item["before_present"] or not row["present"]:
                not_done.append(item)
                continue
            verdicts = [_same(e, a) for e, a in (row.get("attrs") or {}).values()]
            if any(v is None for v in verdicts):
                unknown.append(item)
            elif all(verdicts):
                done.append(item)
            else:
                not_done.append(item)
            continue
        # A cell: the row must have existed, and the value must read as requested.
        # A requested value equal to the old value counts as changed (GK B (24)).
        if not item["before_present"] or not row["present"]:
            not_done.append(item)
            continue
        verdict = _same(
            item.get("expected", UNCOMPARABLE), row.get("value", UNCOMPARABLE)
        )
        (unknown if verdict is None else done if verdict else not_done).append(item)
    counts = {
        "requested": len(note["items"]),
        "done": len(done),
        "not_done": len(not_done),
        "unknown": len(unknown),
    }
    paths = [_path(note["cls"], i) for i in not_done[:_MAX_PATHS]]
    if unknown:
        return out("uncertain", "not_comparable", counts=counts, paths_not_done=paths)
    # S4b: the whole-state diff. A path the call did not name is an extra edit
    # (G6); `failed` needs nothing changed at all (G5).
    diff = changed_paths(
        note.get("state", UNCOMPARABLE), read.get("state", UNCOMPARABLE)
    )
    if isinstance(diff, _Uncomparable):
        return out("uncertain", "not_comparable", counts=counts, paths_not_done=paths)
    if not done and not_done:
        # Nothing as asked: failed only when nothing changed at all (H8).
        if diff:
            return out(
                "uncertain", "not_as_requested", counts=counts, paths_not_done=paths
            )
        return out("failed", counts=counts, paths_not_done=paths)
    carriers = _new_carriers(note, read)
    before = note.get("state")
    extra = [
        p
        for p in diff
        if not _allowed(note, p, carriers, diff)
        and not _output_emptied(p, before, read.get("state"))
    ]
    if extra:
        return out(
            "partial",
            # A staged write with an extra edit is rolled back above; one the
            # gate could not back up (over its size cap) says so (AA 39 (b)).
            "unstaged_size_cap" if gate and not gate.get("staged") else "extra_edits",
            counts={**counts, "extra": len(extra)},
            paths_not_done=paths,
            paths_extra=extra[:_MAX_PATHS],
        )
    if not not_done:
        return out("completed", counts=counts, paths_not_done=[])
    return out("partial", counts=counts, paths_not_done=paths)


# ── Issue 04 S4b: the whole-state map (G6) and the raise path (G5) ─────────
#
# `state_map` hashes every static cell, every series column, the snapshots,
# both weightings, `n.meta` and each user series, keyed by path. Two maps are
# compared path by path: a path only one side has reads as the missing value,
# so a column added with nothing in it on other rows is no change. A row write
# may change only the paths of what it named; any other changed path is an
# extra edit (partial `extra_edits`). On a raise, `failed` needs the map equal.

_MISSING = "-"


def _flag(column: str, value) -> bool:
    """A flag cell as the app's normaliser reads it (unparseable: False):
    occurrence.flag_is_set for the outage flag, eh_columns._as_bool otherwise."""
    from services.adequacy.eh_columns import _as_bool
    from services.adequacy.occurrence import FLAG_COL, flag_is_set

    try:
        return bool(flag_is_set(value) if column == FLAG_COL else _as_bool(value))
    except ValueError:
        return False


def _cell_hashes(s) -> list[str]:
    """One identity per cell of a static column (`_canon_col`), `_MISSING` for
    a missing value."""
    import numpy as np

    c = _canon_col(s)
    if c.dtype == float:
        # The float's own bits are its identity (+0.0 folds -0.0).
        values = c.to_numpy() + 0.0
        bits = values.view(np.uint64)
        return [
            _MISSING if v != v else format(int(b), "x")
            for v, b in zip(values.tolist(), bits.tolist())
        ]
    return [_MISSING if v is None else f"{type(v).__name__}:{v}" for v in c.tolist()]


def _tree_paths(out: dict, prefix: str, value: Any, levels: int) -> None:
    """A nested dict by path, `levels` keys deep (`n.meta` down to
    /meta/<store>/<class>/<name>, user series down to /user_ts/<list>/<attr>/<name>).
    An empty container or None is the missing value: a store created empty is
    no change."""
    import hashlib
    import json

    if isinstance(value, dict) and levels > 0:
        for key, item in value.items():
            _tree_paths(out, f"{prefix}/{key}", item, levels - 1)
        return
    if value is None or (isinstance(value, (dict, list, str)) and not value):
        return
    out[prefix] = hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode()
    ).hexdigest()


def state_map(n, user_ts: dict | None) -> dict | _Uncomparable:
    """Path -> hash of the whole live state a row write could touch (G6)."""
    import hashlib

    import numpy as np
    import pandas as pd

    def floats(df) -> np.ndarray:
        # Canonical values (GK B (28) H7): float, +0.0 folds -0.0, one NaN.
        values = df.to_numpy(dtype=float) + 0.0
        values[np.isnan(values)] = np.nan
        return values

    def frame_hash(df) -> str:
        # The values by column name; the index is the snapshots' own path.
        df = df.sort_index(axis=1)
        return hashlib.sha256(
            repr([str(c) for c in df.columns]).encode()
            + np.ascontiguousarray(floats(df)).tobytes()
        ).hexdigest()

    from services.adequacy.eh_columns import _all_columns
    from services.adequacy.occurrence import FLAG_COL

    eh_kinds = _all_columns()
    out: dict[str, str] = {}
    try:
        out["/snapshots"] = hashlib.sha256(
            pd.util.hash_pandas_object(pd.Index(n.snapshots).to_frame(), index=False)
            .to_numpy()
            .tobytes()
        ).hexdigest()
        out["/snapshot_weightings"] = frame_hash(n.snapshot_weightings)
        out["/investment_period_weightings"] = frame_hash(
            n.investment_period_weightings
        )
        meta = dict(n.meta or {})
        # The identity store nests one level deeper (uids/<class>/<name>): by
        # row, so a create or delete owns only its own uid (AA 39 (b)).
        ids = meta.pop(_IDENTITY_STORE, None)
        _tree_paths(out, "/meta", meta, 3)
        _tree_paths(out, f"/meta/{_IDENTITY_STORE}", ids, 3)
        for cls in sorted(set(n.all_components) - DERIVED_CLASSES):
            static = n.static(cls)
            names = [str(x) for x in static.index]
            flags = {c for c, kind in eh_kinds.get(cls, {}).items() if kind == "bool"}
            if cls == "Generator":
                flags.add(FLAG_COL)
            for attr in static.columns:
                column = static[attr]
                if attr in flags:
                    # A flag reads as the app's normalisers write it
                    # (normalise_eh_columns, normalise_flag_column at every
                    # export and create): missing is False, its default.
                    column = column.map(lambda v: True if _flag(attr, v) else None)
                for name, h in zip(names, _cell_hashes(column)):
                    if h != _MISSING:
                        out[f"/{cls}/{name}/{attr}"] = h
            for attr, df in n.dynamic(cls).items():
                if df.empty:
                    continue
                # One digest per component's column, straight from the float
                # array (a per-column pandas hash costs ~0.1 ms each).
                columns = np.ascontiguousarray(floats(df).T)
                for name, column in zip(df.columns, columns):
                    out[f"/{cls}/{name}/{attr}@series"] = hashlib.blake2b(
                        column.tobytes(), digest_size=16
                    ).hexdigest()
        for key, value in (user_ts or {}).items():
            # {list: {attr: {name: series}}}, and "$meta" one level deeper.
            _tree_paths(out, f"/user_ts/{key}", value, 3 if key == "$meta" else 2)
    except (TypeError, ValueError):
        return UNCOMPARABLE
    return out


def changed_paths(before, after) -> list[str] | _Uncomparable:
    """Sorted paths whose hash differs; an absent path is the missing value."""
    if isinstance(before, _Uncomparable) or isinstance(after, _Uncomparable):
        return UNCOMPARABLE
    if not isinstance(before, dict) or not isinstance(after, dict):
        return UNCOMPARABLE
    return sorted(
        p
        for p in set(before) | set(after)
        if before.get(p, _MISSING) != after.get(p, _MISSING)
    )


def _new_carriers(note: dict, read: dict) -> set[str]:
    """Carriers the call added for its own rows: absent before, named after by a
    created row (pypsa adds a Bus's "AC" carrier) or by a row whose `carrier`
    cell the call wrote (`ensure_carrier`). The only implied rows (G6)."""
    named = {
        row["carrier"]
        for row in (read.get("rows") or {}).values()
        if row.get("present") and row.get("carrier")
    }
    return named - set(note.get("carriers_before") or ())


_PROVENANCE_STORE = "asset_params"  # services.asset_schema.provenance._KEY
_IDENTITY_STORE = "component_ids"  # services.component_identity._KEY
_EDIT_KEPT_KEY = "assistant_edit_kept_run"  # services.dispatch_status.EDIT_KEPT_KEY


def _allowed(
    note: dict, path: str, carriers: set[str] = frozenset(), diff=frozenset()
) -> bool:
    """A path the call named: a cell write its cell, a create/delete its rows,
    and the new carriers its rows name (`_new_carriers`). `diff`: every changed path."""
    cls = note["cls"]
    if path == f"/meta/{_EDIT_KEPT_KEY}" and all(
        i["kind"] == "cell" for i in note["items"]
    ):
        return True  # an in-place cell write's kept-run marker (`dispatch_status.note_edit_kept`, pg 13/15)
    for carrier in carriers:
        head = f"/Carrier/{carrier}/"
        if path.startswith(head) and "/" not in path[len(head) :]:
            return True
    for item in note["items"]:
        store, _, entry = path.removeprefix("/meta/").partition("/")
        if (
            path.startswith("/meta/")
            and entry == f"{cls}/{item['name']}"
            # A create or delete may own its entry in any per-asset store; a cell
            # write only the provenance store (what `mark_customised` writes).
            and (item["kind"] != "cell" or store == _PROVENANCE_STORE)
        ):
            return True
        if (
            item["kind"] != "cell"
            and path == f"/meta/{_IDENTITY_STORE}/uids/{cls}/{item['name']}"
        ):
            return True  # the row's own uid, minted or dropped with it
        if item["kind"] == "cell":
            if path == f"/{cls}/{item['name']}/{item['attr']}":
                return True
            # A rating write owns that row's own marker cell (psse-import 05): entering
            # s_nom / p_nom marks it stated. Only that cell, only on the row written.
            # When it does, a transformer's impedance follows, since it is per unit of the rating.
            from services.assumed_rating import SOURCE_COLUMN

            if item["attr"] in SOURCE_COLUMN:
                row = f"/{cls}/{item['name']}/"
                marker = row + SOURCE_COLUMN[item["attr"]]
                if path == marker or (
                    cls == "Transformer"
                    and marker in diff
                    and path in {row + field for field in ("r", "x", "g", "b")}
                ):
                    return True
        elif path.startswith("/user_ts/") and _own_series(note, item, path):
            return True
        elif path.startswith(f"/{cls}/{item['name']}/"):
            rest = path[len(f"/{cls}/{item['name']}/") :]
            if "/" not in rest:
                return True
    return False


def _own_series(note: dict, item: dict, path: str) -> bool:
    """/user_ts/<list>/<attr>/<name> or /user_ts/$meta/<list>/<attr>/<name> of the row."""
    parts = path.split("/")[2:]
    if parts[:1] == ["$meta"]:
        parts = parts[1:]
    return (
        len(parts) == 3
        and parts[0] == note.get("list_name")
        and parts[2] == item["name"]
    )


def extra_paths(note: dict, before, read: dict) -> list[str] | _Uncomparable:
    """The changed paths the call did not name, between `before` and `read`'s
    state (`read_write`'s shape): what the write gate rolls back (AA 39 (b))."""
    if not isinstance(read, dict) or "error" in read:
        return UNCOMPARABLE
    diff = changed_paths(before, read.get("state", UNCOMPARABLE))
    if isinstance(diff, _Uncomparable):
        return diff
    carriers = _new_carriers(note, read)
    after = read.get("state")
    return [
        p
        for p in diff
        if not _allowed(note, p, carriers, diff)
        and not _output_emptied(p, before, after)
    ]


def _output_emptied(path: str, before, after) -> bool:
    """What clearing the run drops (pg 15): a solver-output series, or the kept-run marker once no output is left,
    that was there and is gone. A rewritten output, a marker dropped while the outputs stay, or a marker set by a
    write that is not a cell write, stays an extra edit."""
    if path not in before or path in after:
        return False
    if path == f"/meta/{_EDIT_KEPT_KEY}":
        # Dropped with the run only: no solver output it marked is left behind.
        return not any(_is_output_path(p) for p in after)
    return _is_output_path(path)


def _is_output_path(path: str) -> bool:
    """A state-map path of a solver-output series (`dispatch_status.is_dispatch_output`)."""
    if not path.endswith("@series"):
        return False
    from services.dispatch_status import is_dispatch_output

    series_cls, _, rest = path[1:].partition("/")
    return is_dispatch_output(
        series_cls, rest.rsplit("/", 1)[-1].removesuffix("@series")
    )


def _live_state(ctx) -> dict | _Uncomparable:
    """`state_map` of the context's network and the active user series; the
    caller holds the PyPSA lock."""
    from services.user_timeseries import _serialize_user_ts

    return state_map(ctx.network, _serialize_user_ts())


def read_state(note: dict | None) -> dict:
    """The live state map between two edit-counter reads, for a note that holds
    `ctx`, `revision` and `state` (an import on the raise path)."""
    if not note or note.get("error") or "state" not in note:
        return {"error": "no_note"}
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    try:
        ctx = PyPSAService.get_active_context()
        if ctx is not note["ctx"]:
            return {"error": "other_context"}
        with PyPSAService.get_lock():
            start = dirty_state.revision(ctx)
            state = _live_state(ctx)
            end = dirty_state.revision(ctx)
    except Exception:  # noqa: BLE001 - an unreadable network reads uncertain
        return {"error": "readback_failed"}
    return {"revision_start": start, "revision_end": end, "state": state}


# Every uncertain reason the raise and timeout paths emit (classify_raised,
# timed_out); test_p3_denied_words checks each has its words.
RAISE_REASONS = (
    "no_submission",
    "other_context",
    "readback_failed",
    "revision_moved",
    "not_comparable",
    "changed_before_error",
    "tool_timeout",
    "tool_not_started",
)


# Issue 11 S2: the handler's own fields that say it did not finish. A result
# carrying one gets no "unverified" block (it did not claim the effect).
_NOT_DONE_STATUS = frozenset({"failed", "error", "aborted", "partial"})


def unverified(tool: str, result: Any, receipted: bool = False) -> dict | None:
    """The `_outcome` of an effectful call with no read-back adapter
    (`effect_map.EFFECTS[tool] == "unverified"`): it ran, and nothing
    independent checked its effect, so it never reads completed. None for a
    tool with a stronger adapter or none at all, a result that reports its own
    failure, and a call the harness's edit card receipted (`receipted`; a
    `_edit_receipt` key in the result alone is the handler's word). A string
    or list result is unverified too."""
    from harness import effect_map

    if effect_map.EFFECTS.get(tool) != "unverified":
        return None
    if receipted:
        return None  # the edit card's own read-back (harness.edit_card)
    if isinstance(result, dict):
        if (
            # A structured (dict or list) status is no failure word.
            (
                isinstance(result.get("status"), str)
                and result["status"] in _NOT_DONE_STATUS
            )
            or result.get("ok") is False
            or result.get("success") is False
            or result.get("error")
        ):
            return None
    return {"version": VERSION, "outcome": "unverified", "reason": "no_read_back"}


def timed_out(kind: str) -> dict:
    """A timeout or a call that never started: never read back, always uncertain (G5)."""
    return {"version": VERSION, "outcome": "uncertain", "reason": kind}


def classify_raised(note: dict | None, read: dict | None) -> dict:
    """Pure: a write whose handler raised reads failed only when its note's
    read-back compared the state before and after and found them equal (G5)."""

    def out(outcome, reason=None):
        return {"outcome": outcome, "reason": reason}

    if not note or note.get("error"):
        return out("uncertain", "no_submission")
    refused = (note.get("gate") or {}).get("refused")
    if refused:
        # AA 49: the write gate refused a project switch, before the handler
        # ran or by rolling it back: nothing it asked stands.
        return out("failed", refused)
    if note.get("tool") == "undo_last":
        verdict = classify_undo(note, read)
        if verdict["outcome"] in ("failed", "uncertain"):
            return verdict
        return out("uncertain", "changed_before_error")
    if not isinstance(read, dict) or "error" in read:
        other = isinstance(read, dict) and read["error"] == "other_context"
        return out("uncertain", "other_context" if other else "readback_failed")
    if (
        read.get("revision_start") != note["revision"]
        or read.get("revision_end") != note["revision"]
    ):
        return out("uncertain", "revision_moved")
    diff = changed_paths(note.get("state"), read.get("state"))
    if isinstance(diff, _Uncomparable):
        return out("uncertain", "not_comparable")
    if diff:
        return out("uncertain", "changed_before_error")
    return out("failed")


def project_raised(note: dict | None) -> dict | None:
    """The `_outcome` of a write whose handler raised, or None for an export,
    which changes no project state and has no proof yet (AA04-P9)."""
    if not isinstance(note, dict):
        return None
    tool = note.get("tool")
    if tool == "undo_last":
        return {"version": VERSION, **classify_raised(note, read_undo(note))}
    if tool in ROW_WRITE_TOOLS:
        return {"version": VERSION, **classify_raised(note, read_write(note))}
    if tool in IMPORT_TOOLS:
        return {"version": VERSION, **classify_raised(note, read_state(note))}
    if tool in SERIES_TOOLS:
        from harness import series_readback

        return {"version": VERSION, **series_readback.project_raised(note)}
    if tool in PENDING_TOOLS:
        from harness import pending_readback

        return {"version": VERSION, **pending_readback.project_raised(note)}
    if tool in STORE_TOOLS:
        from harness import library_readback

        return {"version": VERSION, **library_readback.project_raised(note)}
    if tool in CAMPUS_FILE_TOOLS:
        from harness import campus_file_readback

        return {"version": VERSION, **campus_file_readback.project_raised(note)}
    if tool in UPLOAD_EXPORT_TOOLS:
        from harness import upload_export_readback

        return {"version": VERSION, **upload_export_readback.project_raised(note)}
    if tool in DERIVED_EXPORT_TOOLS:
        from harness import derived_export_readback

        return {"version": VERSION, **derived_export_readback.project_raised(note)}
    if tool in REPORTS_STORE_TOOLS:
        from harness import reports_store_readback

        return {"version": VERSION, **reports_store_readback.project_raised(note)}
    if tool in REPORT_JOB_TOOLS:
        from harness import report_jobs_readback

        return {"version": VERSION, **report_jobs_readback.project_raised(note)}
    if tool in PROJECT_LIFECYCLE_TOOLS:
        from harness import project_lifecycle_readback

        return {"version": VERSION, **project_lifecycle_readback.project_raised(note)}
    if tool in LIBRARY_ITEM_TOOLS:
        from harness import library_item_readback

        return {"version": VERSION, **library_item_readback.project_raised(note)}
    if tool in UPLOAD_STORE_TOOLS:
        from harness import upload_store_readback

        return {"version": VERSION, **upload_store_readback.project_raised(note)}
    if tool in GRID_COMPLIANCE_TOOLS:
        from harness import grid_compliance_readback

        return {"version": VERSION, **grid_compliance_readback.project_raised(note)}
    if tool in DECISION_STUDY_TOOLS:
        from harness import decision_study_readback

        return {"version": VERSION, **decision_study_readback.project_raised(note)}
    if tool in SOLVE_QUEUE_TOOLS:
        from harness import solve_queue_readback

        return {"version": VERSION, **solve_queue_readback.project_raised(note)}
    if tool in GRID_CODE_TOOLS:
        from harness import grid_code_readback

        return {"version": VERSION, **grid_code_readback.project_raised(note)}
    if tool in GRIDSPINE_TOOLS:
        from harness import gridspine_readback

        return {"version": VERSION, **gridspine_readback.project_raised(note)}
    if tool in CAMPUS_JOB_TOOLS:
        from harness import job_readback

        return {"version": VERSION, **job_readback.project_raised(note)}
    if tool in NETWORK_EDIT_TOOLS:
        from harness import network_edit_readback

        return {"version": VERSION, **network_edit_readback.project_raised(note)}
    if tool in PLAN_STORE_TOOLS:
        from harness import plan_store_readback

        return {"version": VERSION, **plan_store_readback.project_raised(note)}
    return None


def project_write(note: dict | None, result=None) -> dict:
    """The `_outcome` block for one write tool result (ordinary turns).

    `result` is the handler's result: an export reads only the file it names."""
    if note and note.get("tool") == "undo_last":
        return {"version": VERSION, **classify_undo(note, read_undo(note))}
    if note and note.get("tool") in IMPORT_TOOLS:
        return {"version": VERSION, **classify_import(note, read_import(note))}
    if note and note.get("tool") in EXPORT_TOOLS:
        return {"version": VERSION, **classify_export(note, read_export(note, result))}
    if note and note.get("tool") in SERIES_TOOLS:
        from harness import series_readback

        return {"version": VERSION, **series_readback.project(note)}
    if note and note.get("tool") in PENDING_TOOLS:
        from harness import pending_readback

        return {"version": VERSION, **pending_readback.project(note)}
    if note and note.get("tool") in STORE_TOOLS:
        from harness import library_readback

        return {"version": VERSION, **library_readback.project(note)}
    if note and note.get("tool") in CAMPUS_FILE_TOOLS:
        from harness import campus_file_readback

        return {"version": VERSION, **campus_file_readback.project(note)}
    if note and note.get("tool") in UPLOAD_EXPORT_TOOLS:
        from harness import upload_export_readback

        return {"version": VERSION, **upload_export_readback.project(note)}
    if note and note.get("tool") in DERIVED_EXPORT_TOOLS:
        from harness import derived_export_readback

        return {"version": VERSION, **derived_export_readback.project(note)}
    if note and note.get("tool") in REPORTS_STORE_TOOLS:
        from harness import reports_store_readback

        return {"version": VERSION, **reports_store_readback.project(note)}
    if note and note.get("tool") in REPORT_JOB_TOOLS:
        from harness import report_jobs_readback

        return {"version": VERSION, **report_jobs_readback.project(note)}
    if note and note.get("tool") in PROJECT_LIFECYCLE_TOOLS:
        from harness import project_lifecycle_readback

        return {"version": VERSION, **project_lifecycle_readback.project(note)}
    if note and note.get("tool") in LIBRARY_ITEM_TOOLS:
        from harness import library_item_readback

        return {"version": VERSION, **library_item_readback.project(note)}
    if note and note.get("tool") in UPLOAD_STORE_TOOLS:
        from harness import upload_store_readback

        return {"version": VERSION, **upload_store_readback.project(note)}
    if note and note.get("tool") in GRID_COMPLIANCE_TOOLS:
        from harness import grid_compliance_readback

        return {"version": VERSION, **grid_compliance_readback.project(note)}
    if note and note.get("tool") in DECISION_STUDY_TOOLS:
        from harness import decision_study_readback

        return {"version": VERSION, **decision_study_readback.project(note)}
    if note and note.get("tool") in SOLVE_QUEUE_TOOLS:
        from harness import solve_queue_readback

        return {"version": VERSION, **solve_queue_readback.project(note)}
    if note and note.get("tool") in GRID_CODE_TOOLS:
        from harness import grid_code_readback

        return {"version": VERSION, **grid_code_readback.project(note)}
    if note and note.get("tool") in GRIDSPINE_TOOLS:
        from harness import gridspine_readback

        return {"version": VERSION, **gridspine_readback.project(note)}
    if note and note.get("tool") in CAMPUS_JOB_TOOLS:
        from harness import job_readback

        return {"version": VERSION, **job_readback.project(note)}
    if note and note.get("tool") in NETWORK_EDIT_TOOLS:
        from harness import network_edit_readback

        return {"version": VERSION, **network_edit_readback.project(note)}
    if note and note.get("tool") in PLAN_STORE_TOOLS:
        from harness import plan_store_readback

        return {"version": VERSION, **plan_store_readback.project(note)}
    return {"version": VERSION, **classify_write(note, read_write(note))}


# ── Issue 04 S3: snapshot read-backs (undo_last, network import/export) ────


def _meta_text(n) -> str:
    """The network's `meta` dict as canonical text (asset provenance lives there).

    The assistant's import stamp (AA-05 S3) is left out: it is the assistant's
    own bookkeeping with a fresh id per import, not content a file carries."""
    import json

    from services.assurance_artifacts import _IMPORT_KEY

    meta = {key: value for key, value in (n.meta or {}).items() if key != _IMPORT_KEY}
    return json.dumps(meta, sort_keys=True, default=str)


# Topology pypsa derives on demand (determine_network_topology): SubNetwork
# rows hold a Python object whose str carries a memory address, and no file
# format stores them, so they are never compared (GK B (26) E4).
DERIVED_CLASSES = frozenset({"SubNetwork"})


def network_digest(n) -> str | _Uncomparable:
    """A content hash of the network: snapshots, static and time-varying frames.

    Rows and columns are sorted so order alone never reads as a change. A frame
    pandas cannot hash (a list in a cell) makes the whole digest UNCOMPARABLE.
    """
    import hashlib

    import pandas as pd

    def frame(h, label: str, df) -> None:
        df = df.sort_index().sort_index(axis=1)
        h.update(label.encode())
        h.update(repr(list(df.columns)).encode())
        h.update(pd.util.hash_pandas_object(df, index=True).values.tobytes())

    h = hashlib.sha256()
    try:
        h.update(
            pd.util.hash_pandas_object(
                pd.Index(n.snapshots).to_frame(), index=False
            ).values.tobytes()
        )
        # Network-level state an undo or import restores too (weightings, meta).
        frame(h, "snapshot_weightings", n.snapshot_weightings)
        frame(h, "investment_period_weightings", n.investment_period_weightings)
        h.update(_meta_text(n).encode())
        for cls in sorted(set(n.all_components) - DERIVED_CLASSES):
            static = n.static(cls)
            if static.empty:
                continue
            frame(h, f"{cls}:static", static)
            for attr, df in sorted(n.dynamic(cls).items()):
                if not df.empty:
                    frame(h, f"{cls}:{attr}", df)
    except TypeError:
        return UNCOMPARABLE
    return h.hexdigest()


_UNBOUND = (None, None)  # `_binding()` of a context no saved project owns


def _binding() -> tuple:
    """The project the active context is bound to. An undo re-imports into a new
    context object (`reset_network(carry="same")`), so `id(ctx)` cannot be used."""
    from services.pypsa_service import PyPSAService

    return (
        PyPSAService.get_active_context().project_uuid,
        PyPSAService.get_loaded_project(),
    )


def _load_netcdf(data: bytes):
    """A scratch Network read from snapshot bytes with the app's own reader."""
    import pathlib
    import tempfile

    import pypsa

    from services.pypsa_service import PyPSAService

    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as handle:
        path = pathlib.Path(handle.name)
        handle.write(data)
    try:
        n = pypsa.Network()
        with PyPSAService.get_netcdf_io_lock():
            PyPSAService.import_network_from_netcdf(n, path)
        return n
    finally:
        path.unlink(missing_ok=True)


def note_undo() -> dict:
    """The entry undo_last should restore (W4/W5) and the state before it."""
    from services import dirty_state, growth_placeholders, undo_service
    from services.pypsa_service import PyPSAService
    from services.user_timeseries import _serialize_user_ts

    try:
        top = undo_service.peek_entry()
        expected = None
        if top is not None:
            sha, _pops, entry = top
            expected = {
                "sha": sha,
                "digest": network_digest(_load_netcdf(entry["netcdf"])),
                "user_ts": entry["user_ts"],
                "template_meta": entry["template_meta"],
                "template_rows": growth_placeholders.undo_rows(entry["template_meta"]),
            }
        with PyPSAService.get_lock():
            ctx = PyPSAService.get_active_context()
            pops, depth = undo_service.pops_and_depth()
            note = {
                "tool": "undo_last",
                "binding": _binding(),
                "revision": dirty_state.revision(ctx),
                "pops": pops,
                "depth": depth,
                "digest_before": network_digest(ctx.network),
                "meta_before": growth_placeholders.snapshot_meta(),
                "expected": expected,
                "user_ts_before": _serialize_user_ts(),
            }
        # Last, so a failed note leaves no watch behind (X2: per call, not global).
        note["own_pops"], note["watch"] = undo_service.watch_pops()
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        return {"tool": "undo_last", "error": True}
    return note


def release_note(note: dict | None) -> None:
    """Stop the note's per-call watch, once; the loop calls it on the error path."""
    if not isinstance(note, dict):
        return
    token = note.pop("watch", None)
    if token is None:
        return
    if note.get("tool") == "undo_last":
        from services import undo_service

        undo_service.unwatch_pops(token)
    else:
        from services import upload_service

        upload_service.unwatch_uploads(token)


def read_undo(note: dict | None) -> dict:
    """An independent read of the whole live state after undo_last."""
    if not note or note.get("error"):
        return {"error": "no_note"}
    from services import dirty_state, growth_placeholders, undo_service
    from services.pypsa_service import PyPSAService
    from services.user_timeseries import _serialize_user_ts

    release_note(note)
    try:
        if _binding() != note["binding"]:
            return {"error": "other_context"}
        with PyPSAService.get_lock():
            ctx = PyPSAService.get_active_context()
            start = dirty_state.revision(ctx)
            pops, depth = undo_service.pops_and_depth()
            digest = network_digest(ctx.network)
            meta = growth_placeholders.snapshot_meta()
            rows = growth_placeholders.undo_rows(meta)
            user_ts = _serialize_user_ts()
            end = dirty_state.revision(ctx)
    except Exception:  # noqa: BLE001 - an unreadable network reads uncertain
        return {"error": "readback_failed"}
    return {
        "revision_start": start,
        "revision_end": end,
        "pops": pops,
        "own_pops": list(note["own_pops"]),
        "depth": depth,
        "digest": digest,
        "template_meta": meta,
        "template_rows": rows,
        "user_ts": user_ts,
    }


#: What a completed undo's read-back does not compare (#1170): the template
#: marker outside the keys an undo restores, which the undo leaves as they are.
UNDO_NOT_COMPARED = (
    "template_meta outside growth_inputs and the placeholder ledger rows",
)


def classify_undo(note: dict | None, read: dict | None) -> dict:
    """Pure: completed / failed / uncertain for one undo_last call (W4/W5)."""

    def out(outcome, reason=None):
        return {"outcome": outcome, "reason": reason}

    if not note or note.get("error"):
        return out("uncertain", "no_submission")
    if not isinstance(read, dict) or "error" in read:
        return out("uncertain", "readback_failed")
    if (
        read.get("revision_start") != note["revision"]
        or read.get("revision_end") != note["revision"]
    ):
        return out("uncertain", "revision_moved")
    own = read.get("own_pops") or []
    if read.get("pops", 0) - note["pops"] != len(own):
        # Another session popped between the note and the read-back (X2).
        return out("uncertain", "entry_moved")
    if not own:
        # Nothing was taken off the stack: failed only when nothing changed.
        unchanged = (
            read.get("depth") == note["depth"]
            and read.get("digest") == note["digest_before"]
            and not isinstance(note["digest_before"], _Uncomparable)
            and read.get("template_meta") == note["meta_before"]
            and read.get("user_ts") == note["user_ts_before"]
        )
        if not unchanged:
            return out("uncertain", "not_restored")
        return out("failed", None if note["expected"] else "nothing_to_undo")
    expected = note.get("expected")
    if len(own) != 1 or not expected or own[0] != expected["sha"]:
        return out("uncertain", "entry_moved")
    if isinstance(expected["digest"], _Uncomparable) or isinstance(
        read.get("digest"), _Uncomparable
    ):
        return out("uncertain", "not_comparable")
    if (
        read.get("digest") != expected["digest"]
        or read.get("user_ts") != expected["user_ts"]
        # Only the marker keys an undo restores are compared (UM10-UNDO-1,
        # GK B K3): a later write it keeps, such as the DC backup, is not a
        # miss. Unreadable rows compare unequal.
        or read.get("template_rows") != expected.get("template_rows")
    ):
        return out("uncertain", "not_restored")
    return {**out("completed"), "not_compared": list(UNDO_NOT_COMPARED)}


# ── Issue 04 S3: network import and export (GK B (26) X4–X8) ───────────────
#
# An import is checked against the file the call named, read into a scratch
# Network with the route's own reader steps; an export against the one new
# upload the call wrote, read back the same way. Excel and MATPOWER use their
# routes' readers too (X6, rows AA04-P1..P5): a workbook carries no `n.meta`
# and 15 significant digits; MATPOWER carries only its own fields (below).
#
# Saved vs live (X7): both read the LIVE network. An import lands as an unsaved
# draft bound to no project, so it has no saved copy; an export writes the live
# network, so its outcome says the file matches the live network, not the
# project's saved files.

# X4: the rows an import route adds beyond the file's own, as (class, name).
# Measured empty: the netcdf and csv routes add columns (normalise_eh_columns)
# but no rows, on ieee39 and the EH templates. Any other extra reads partial.
IMPORT_EXTRAS: frozenset[tuple[str, str]] = frozenset()
# X5: a csv bundle stores floats as text, which can move a value by an ulp
# (95626.80260584055 → …57). The export check compares floats within this
# relative tolerance; a change smaller than it is not seen (named open row).
# An xlsx cell keeps 15 significant digits, so the Excel export uses it too.
CSV_RTOL = 1e-12


def _read_file(fmt: str, data: bytes, *, filename=None, export: bool = False):
    """A scratch Network from file bytes, with the import route's reader steps.

    An export's read-back (`export`) skips the routes' fixing steps:
    `normalise_eh_columns` coerces an unreadable cell to its default (row
    AA04-P7), and the workbook route's `rederive_imported_parts` rewrites a
    priced row's costs from its parts; either could match a live value the
    file does not hold. The workbook is then read by the input reader alone."""
    if fmt == "netcdf":
        return _load_netcdf(data)
    if fmt == "excel" and export:
        import pathlib
        import tempfile

        from services import excel_workbook

        _, reader, _ = excel_workbook._gs()
        options = {
            "custom_columns": excel_workbook.custom_columns(),
            "columns": excel_workbook.catalogue(),
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "export.xlsx"
            path.write_bytes(data)
            return reader.read_excel(path, options).network
    if fmt == "excel":
        from services import excel_workbook

        return excel_workbook.prepare(
            data, filename or "network.xlsx", new_project=False
        ).network
    if fmt == "matpower":
        from routers.io import _parse_candidate, _parse_matpower

        text = data.decode("utf-8")
        return _parse_candidate(
            "MATPOWER case", lambda c: _parse_matpower(c, text), check_names=False
        )
    import io
    import tempfile
    import zipfile

    import pypsa

    from routers.io import _map_csv_folder, _unescape_formula
    from services import new_unit_fill
    from services.adequacy.eh_columns import normalise_eh_columns
    from services.upload_guard import safe_extract

    n = pypsa.Network()
    with tempfile.TemporaryDirectory() as folder:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            safe_extract(archive, folder)
        _map_csv_folder(folder, _unescape_formula)
        n.import_from_csv_folder(folder)
        if not export:
            # As the import route does: a storage unit's empty cells hold what a new unit gets in the app.
            new_unit_fill.fill(n, new_unit_fill.empty_cells_csv(folder))
    if not export:
        normalise_eh_columns(n)
    return n


# MATPOWER (row AA04-P5) carries one snapshot: buses, their summed loads and shunts,
# generators, lines and transformers, sizes and powers rounded to 4 decimals;
# nothing else. `_matpower_holds` compares
# those fields of the parsed file with the live network, by position (the
# file numbers buses 1..N in the live order), written apart from the exporter.
MATPOWER_CLASSES = frozenset(
    {"Bus", "Load", "Generator", "Line", "Transformer", "ShuntImpedance"}
)
# Rows in every network, never content a file carries.
_STANDARD_TYPES = frozenset({"LineType", "TransformerType"})
# A field the file rounds to 4 decimals is within half a unit of the 4th
# decimal, plus float error (GK B (73)); the test pins it.
MATPOWER_ABS = 5e-5 + 1e-12


# MATPOWER bus types (its case format): 1 PQ, 2 PV, 3 reference.
_MATPOWER_BUS_TYPE = {"PQ": 1, "PV": 2, "Slack": 3}


def _matpower_bus_types(text: str) -> list[int]:
    """The `type` column of the file's bus table, which the import parser drops."""
    import re

    table = re.search(r"mpc\.bus\s*=\s*\[(.*?)\]", text, re.DOTALL)
    rows = [
        re.sub(r"%.*", "", line).strip().rstrip(";").split()
        for line in table[1].splitlines()
    ]
    return [int(float(row[1])) for row in rows if row]


def _want_bus_types(gens, circuits, buses) -> list[int]:
    """The bus types of the generators that are on: in each part of the network
    joined by circuits that are on, the bus of the first Slack generator (or the
    first of any) is the reference, and the other Slack and PV ones hold a voltage."""
    import networkx as nx

    graph = nx.Graph()
    graph.add_nodes_from(buses)
    graph.add_edges_from(
        row[:2] for rows in circuits.values() for row in rows if row[-1]
    )
    part = {b: k for k, own in enumerate(nx.connected_components(graph)) for b in own}
    out, first, slack = dict.fromkeys(buses, 1), {}, {}
    for gen in gens.itertuples():
        if gen.control in ("PV", "Slack"):
            out[gen.bus] = 2
        first.setdefault(part[gen.bus], gen.bus)
        if gen.control == "Slack":
            slack.setdefault(part[gen.bus], gen.bus)
    out |= dict.fromkeys((first | slack).values(), 3)
    return [out[bus] for bus in buses]


def _transformer_without_size(live):
    """Which transformers have neither a size nor a type that gives one: MATPOWER
    cannot hold them, since their impedance is per unit of that size."""
    import numpy as np

    size = live.transformers.s_nom
    return (live.transformers.type == "") & ~((size > 0) & np.isfinite(size))


def _branch_circuits(n):
    """The circuits of `n` on 1 MVA, by class, and what each bus has to earth.

    `n` is a throwaway: PyPSA's own calculation (types, a transformer's own base,
    T model) writes to it. A circuit is (bus on the tap's side, other bus,
    impedance, charging, ratio, angle, on), so that a transformer with its tap at
    either end reads the same. The iron losses count at the buses at its ends."""
    n.calculate_dependent_values()
    earth = dict.fromkeys(n.buses.index, 0j)
    for shunt in n.shunt_impedances.itertuples():
        if shunt.active:
            earth[shunt.bus] += complex(shunt.g_pu, shunt.b_pu)
    circuits = {"Line": [], "Transformer": []}
    for cls, out in circuits.items():
        for row in n.static(cls).itertuples():
            ends, ratio, angle = (row.bus0, row.bus1), 1.0, 0.0
            if cls == "Transformer":
                ratio, angle = row.tap_ratio or 1.0, row.phase_shift
                if row.tap_side:
                    ends, angle = ends[::-1], -angle
            if row.active:
                earth[ends[0]] += row.g_pu / 2 / ratio**2
                earth[ends[1]] += row.g_pu / 2
            out.append(
                (*ends, row.r_pu, row.x_pu, row.b_pu, ratio, angle, bool(row.active))
            )
    return circuits, earth


def _matpower_snapshot(live, text: str):
    """The live snapshot that the file names in its header, on one line of at most 100 characters. None: it names
    none, or one that several snapshots read as."""
    import re

    def shown(at) -> str:
        words = " ".join(str(x) for x in (at if isinstance(at, tuple) else (at,)))
        plain = "".join(c if c.isprintable() else " " for c in words)
        return " ".join(plain.split())[:100]

    named = re.search(r"^%% Snapshot: (.*?)\. Demand", text, re.MULTILINE)
    found = [at for at in live.snapshots if named and named[1] == shown(at)]
    return found[0] if len(found) == 1 else None


def _in_service(live, at):
    """``live`` with only the rows that exist and are on in the snapshot ``at`` left on."""
    from services.period_utils import active_assets
    from services.period_utils import static_private_copy

    # PyPSA refuses to copy a network that still holds its solver model.
    without_model = static_private_copy(live)
    without_model._model = None
    copy = without_model.copy(snapshots=live.snapshots[:0])
    for cls in MATPOWER_CLASSES - {"Bus"}:
        mask = active_assets(live, cls, at[0] if isinstance(at, tuple) else None)
        copy.static(cls)["active"] = mask.reindex(copy.static(cls).index).astype(bool)
    return copy


def _as_built(live, at):
    """``live`` with the sizes its solve chose by the snapshot ``at``, for a file that says it has those (a copy that
    shares the time series), and the limits of its built transformers. None where that cannot be true: nothing is
    sized, there is no solve, or its inputs have changed since."""
    import numpy as np

    from services.adequacy.activity import period_capacities
    from services.provenance_graph import runs
    from services.solver import built_rings
    from services.period_utils import static_private_copy

    if not live.is_solved or runs.kept_run_withheld(live):
        return None
    n, sized, limits = static_private_copy(live), 0, {}
    for cls, comp, nom in (
        ("Generator", "generators", "p_nom"),
        ("Line", "lines", "s_nom"),
        ("Transformer", "transformers", "s_nom"),
    ):
        table = n.static(cls)
        steps = (
            period_capacities(live, comp, cls, nom, int(at[0]))
            if isinstance(at, tuple)
            else {}
        )
        for name in table.index[table[f"{nom}_extendable"].astype(bool)]:
            size = float(table.at[name, f"{nom}_opt"])
            if not np.isfinite(size):
                return None
            sized += 1
            if name in steps:
                size = steps[name]
                table.at[name, "build_year"] = int(at[0])
                table.at[name, "lifetime"] = 1.0
            if size <= built_rings.HELD:
                table.at[name, "active"] = False
                continue
            if cls == "Line":
                built_rings.fix(n, {(cls, name): size})
            elif cls == "Transformer":
                limits[name] = size
                if kind := table.at[name, "type"]:
                    own = float(n.transformer_types.at[kind, "s_nom"])
                    table.at[name, "num_parallel"] = size / own
            table.at[name, nom] = size
    return (n, limits) if sized else None


def _matpower_holds(live, parsed, text: str) -> bool | _Uncomparable:
    """The live network's MATPOWER fields against the parsed file, at the snapshot the file names.

    Not compared: Pg (a generator's fixed output, else a guess), and the
    fields of carried classes that MATPOWER has no column for (carrier,
    coordinates, line length...)."""
    import math

    def same(a, b) -> bool:
        return math.isclose(float(a), float(b), rel_tol=CSV_RTOL, abs_tol=1e-12)

    def rounded(file_value, live_value) -> bool:
        return abs(float(file_value) - float(live_value)) <= MATPOWER_ABS

    def ratings_hold(rows, read) -> bool:
        """0 is "no limit" in the file: it stands for a rating that an importer assumed, and for one that is
        none (0, infinite). The reader gives it an assumed one of its own; every other rating is the live one."""
        for (_, a), (_, b) in zip(rows.iterrows(), read.iterrows(), strict=True):
            stated = 0 < a.s_nom < math.inf and (
                a.get("s_nom_source") != "assumed" or bool(a.get("own_rating"))
            )
            if (b.s_nom_source != "assumed") != stated:
                return False
            if stated and not rounded(b.s_nom, a.s_nom):
                return False
        return True

    try:
        at = _matpower_snapshot(live, text)
        if at is None:
            return False
        limits = {}
        if "%% Sizes are the ones the last run chose" in text:
            built = _as_built(live, at)
            if built is None:
                return False
            live, limits = built

        def value(cls, attr):
            return live.get_switchable_as_dense(cls, attr).loc[at]

        now = _in_service(live, at)
        buses = list(live.buses.index)
        name = {bus: f"bus_{i + 1}" for i, bus in enumerate(buses)}
        if list(parsed.buses.index) != [name[b] for b in buses]:
            return False
        for bus in buses:
            if not same(
                parsed.buses.at[name[bus], "v_nom"], live.buses.at[bus, "v_nom"]
            ) or not same(
                parsed.buses.at[name[bus], "v_mag_pu_set"],
                value("Bus", "v_mag_pu_set")[bus],
            ):
                return False
        # Demand sits on the bus: one load per bus with any, the sums of those on.
        want = {}
        for i, bus in enumerate(buses):
            rows = now.loads.index[(now.loads.bus == bus) & now.loads.active]
            pd_, qd = (
                -float((value("Load", attr)[rows] * live.loads.sign[rows]).sum())
                for attr in ("p_set", "q_set")
            )
            if round(pd_, 4) or round(qd, 4):
                want[f"load_{i + 1}"] = (name[bus], pd_, qd)
        got = {
            load: (row.bus, float(row.p_set), float(row.q_set))
            for load, row in parsed.loads.iterrows()
        }
        if set(got) != set(want) or any(
            got[k][0] != want[k][0]
            or not rounded(got[k][1], want[k][1])
            or not rounded(got[k][2], want[k][2])
            for k in want
        ):
            return False
        gens = list(live.generators.index)
        if list(parsed.generators.index) != [f"gen_{i + 1}" for i in range(len(gens))]:
            return False
        most, least = value("Generator", "p_max_pu"), value("Generator", "p_min_pu")
        for i, gen in enumerate(gens):
            a, b = live.generators.loc[gen], parsed.generators.loc[f"gen_{i + 1}"]
            if (
                b.bus != name.get(a.bus)
                or bool(b.active) != bool(now.generators.at[gen, "active"])
                or not rounded(b.p_nom, float(most[gen]) * float(a.p_nom))
                or (b.p_nom and not rounded(b.p_min_pu * b.p_nom, least[gen] * a.p_nom))
                or not rounded(b.marginal_cost, a.marginal_cost)
            ):
                return False
        lines = list(live.lines.index)
        if list(parsed.lines.index) != [f"line_{i + 1}" for i in range(len(lines))]:
            return False
        if not ratings_hold(live.lines, parsed.lines):
            return False
        # The live network as it is: PyPSA's calculation works on copies.
        ours, theirs = now, parsed.copy(snapshots=parsed.snapshots[:0])
        ours.remove(
            "Transformer", live.transformers.index[_transformer_without_size(live)]
        )
        (want_c, want_e), (got_c, got_e) = (
            _branch_circuits(ours),
            _branch_circuits(theirs),
        )
        types = _want_bus_types(now.generators[now.generators.active], want_c, buses)
        if _matpower_bus_types(text) != types:
            return False
        # The controls that the parsed network has at each bus say the same.
        for bus, kind in zip(buses, types, strict=True):
            on = parsed.generators[parsed.generators.active]
            read = on.control[on.bus == name[bus]].map(_MATPOWER_BUS_TYPE)
            if max(read, default=1) != kind:
                return False
        for cls, rows in want_c.items():
            if len(rows) != len(got_c[cls]):
                return False
            for a, b in zip(rows, got_c[cls], strict=True):
                if (
                    b[:2] != (name.get(a[0]), name.get(a[1]))
                    or b[-1] != a[-1]
                    or not all(
                        same(y, x) for x, y in zip(a[2:-1], b[2:-1], strict=True)
                    )
                ):
                    return False
        # A type brings its own rating (`_branch_circuits` has read it into `ours`).
        sized = ours.transformers.assign(own_rating=ours.transformers["type"] != "")
        for one, size in limits.items():  # the size that the run chose, not the type's
            if one in sized.index:
                sized.at[one, "s_nom"] = size
        if not ratings_hold(sized, theirs.transformers):
            return False
        if not all(
            same(got_e[name[bus]].real, value.real)
            and same(got_e[name[bus]].imag, value.imag)
            for bus, value in want_e.items()
        ):
            return False
    except (TypeError, ValueError, KeyError):
        return UNCOMPARABLE
    return True


def _matpower_not_carried(live) -> dict[str, int]:
    """{class: rows} MATPOWER cannot carry, and "series": the non-empty time series."""
    unsized = int(_transformer_without_size(live).sum())
    out = {
        cls: len(live.static(cls))
        for cls in (
            set(live.all_components)
            - DERIVED_CLASSES
            - MATPOWER_CLASSES
            - _STANDARD_TYPES
        )
        if not live.static(cls).empty
    }
    series = sum(
        not frame.empty
        for cls in live.all_components
        for frame in live.dynamic(cls).values()
    )
    if unsized:
        out["Transformer"] = unsized
    return dict(sorted(out.items())) | ({"series": series} if series else {})


def _rows(n) -> dict[str, set[str]]:
    return {
        cls: {str(x) for x in n.static(cls).index}
        for cls in set(n.all_components) - DERIVED_CLASSES
        if not n.static(cls).empty
    }


def _canon_col(s):
    """A column as the formats carry it: numbers and flags as float, None as NaN,
    and in a text column None, NaN and "" as one missing value."""
    import numpy as np
    import pandas as pd

    if pd.api.types.is_bool_dtype(s) or pd.api.types.is_numeric_dtype(s):
        return s.astype(float)
    present = s.dropna()
    if all(isinstance(v, (bool, int, float, np.number)) for v in present):
        return s.astype(object).where(s.notna(), np.nan).astype(float)
    # A file stores a missing string as "" (netcdf, csv): the two are one value.
    return s.astype(object).where(s.notna() & (s != ""), None)


def _eq_col(a, b, rtol: float):
    """Elementwise equality of two canonical columns (`_canon_col`), as a bool array."""
    import numpy as np

    if a.dtype == float and b.dtype == float:
        x, y = a.to_numpy(), b.to_numpy()
        eq = (x == y) | (np.isnan(x) & np.isnan(y))
        if rtol:
            with np.errstate(invalid="ignore"):
                eq |= np.isclose(x, y, rtol=rtol, atol=0)
        return eq
    if a.dtype == float:
        a = a.astype(object).where(a.notna(), None)
    if b.dtype == float:
        b = b.astype(object).where(b.notna(), None)
    # An array cell makes `bool(x == y)` raise ValueError: uncomparable.
    return np.array(
        [
            x is y if x is None or y is None else bool(x == y)
            for x, y in zip(a.tolist(), b.tolist())
        ],
        dtype=bool,
    )


def _eq_rows(a, b, rtol: float):
    """Per-row equality of two frames over the same index, every column."""
    import numpy as np
    import pandas as pd

    eq = np.ones(len(a), dtype=bool)
    for col in set(a.columns) | set(b.columns):
        ca = a[col] if col in a.columns else pd.Series(np.nan, index=a.index)
        cb = b[col] if col in b.columns else pd.Series(np.nan, index=b.index)
        eq &= _eq_col(_canon_col(ca), _canon_col(cb), rtol)
    return eq


def _same_frame(a, b, rtol: float) -> bool:
    """Equal on what a file format carries (GK B (26) E1).

    Index and column names, dtypes, and None against NaN are not compared; a
    column one side lacks reads as all missing.
    """
    if set(a.index) != set(b.index):
        return False
    a = a.sort_index()
    return bool(_eq_rows(a, b.sort_index().loc[a.index], rtol).all())


def _with_default_columns(a, b, default):
    """`a` and `b` with each column only the other holds added at `default`.

    Both keep their own index: pypsa keys every series by the snapshots, and a
    snapshot difference is `_match`'s own check."""
    for col in set(b.columns) - set(a.columns):
        a = a.assign(**{col: default})
    for col in set(a.columns) - set(b.columns):
        b = b.assign(**{col: default})
    return a, b


def _match(
    live, expected, *, rtol: float = 0.0, drop=(), meta: bool = True
) -> bool | _Uncomparable:
    """True when `live` (less the `drop` rows) holds `expected`'s snapshots, rows and series.

    Compared on what a file format carries (`_same_frame`): order, dtypes,
    index names and None/NaN are not. Floats agree within `rtol` (0 is
    exact). `meta=False` skips `n.meta`, for a format that cannot carry it.
    A cell that cannot be compared reads UNCOMPARABLE.
    """
    import pandas as pd

    dropped: dict[str, list[str]] = {}
    for cls, name in drop:
        dropped.setdefault(cls, []).append(name)
    try:
        if not pd.Index(live.snapshots).equals(pd.Index(expected.snapshots)):
            return False
        if meta and _meta_text(live) != _meta_text(expected):
            return False
        for attr in ("snapshot_weightings", "investment_period_weightings"):
            a, b = getattr(live, attr), getattr(expected, attr)
            if not (a.empty and b.empty) and not _same_frame(a, b, rtol):
                return False
        classes = (
            set(live.all_components) | set(expected.all_components)
        ) - DERIVED_CLASSES
        for cls in sorted(classes):
            gone = dropped.get(cls, [])
            a, b = live.static(cls), expected.static(cls)
            a = a.drop(index=[x for x in gone if x in a.index])
            if a.empty and b.empty:
                continue
            if not _same_frame(a, b, rtol):
                return False
            series_a, series_b = live.dynamic(cls), expected.dynamic(cls)
            defaults = live.components[cls].defaults["default"]
            for attr in sorted(set(series_a) | set(series_b)):
                da = series_a.get(attr, pd.DataFrame())
                da = da.drop(columns=[x for x in gone if x in da.columns])
                db = series_b.get(attr, pd.DataFrame())
                if da.empty and db.empty:
                    continue
                # A file does not write a series at its attribute's default (a
                # solved bus's all-zero `p`), and a load fills it back with that
                # default: a column one side lacks holds the default, not missing.
                if attr in defaults.index:
                    da, db = _with_default_columns(da, db, defaults[attr])
                if not _same_frame(da, db, rtol):
                    return False
    except (TypeError, ValueError):
        return UNCOMPARABLE
    return True


def _rows_already_equal(live, expected) -> list[tuple[str, str]]:
    """The file's rows the live network already holds with equal static values."""
    out = []
    for cls, names in _rows(expected).items():
        a, b = live.static(cls), expected.static(cls)
        common = sorted(set(a.index) & set(b.index))
        if not common:
            continue
        try:
            eq = _eq_rows(a.loc[common], b.loc[common], 0.0)
        except (TypeError, ValueError):
            continue
        out.extend((cls, str(name)) for name, same in zip(common, eq) if same)
    return out


def _import_bytes(tool: str, args: dict) -> tuple[str, bytes, str | None]:
    """(format, the bytes the handler will import, the filename it passes)."""
    import base64
    import hashlib

    fmt = IMPORT_FORMATS.get(tool) or args.get("format")
    if tool != "import_uploaded_network":
        return fmt, base64.b64decode(args["bytes_b64"]), args.get("filename")
    from services.assistant_tools import _file

    _, _, _, meta, path = _file(args["file_id"])
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != meta.sha256:
        raise ValueError("upload_changed")  # the handler refuses it too
    return fmt, data, meta.filename


def note_import(tool: str, args: dict) -> dict:
    """The file's network, and the live state it will replace, before the handler runs.

    The prior state (digest, revision, the file's rows it already holds equal)
    lets a no-op read failed, or completed when the prior state already was the
    file (GK B (26) E2/E3).
    """
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    try:
        fmt, data, filename = _import_bytes(tool, args)
        if fmt not in IMPORT_FORMATS.values():
            raise ValueError(fmt)
        expected = _read_file(fmt, data, filename=filename)
        # The route re-derives a priced row's owned costs from its parts (TCU 10): so does the read-back's copy,
        # else a stale cost in the file reads as not landed. A file the route refuses raises here: uncertain.
        # The Excel reader re-derives inside `prepare`; MATPOWER carries no prices.
        from services.network_crud import rederive_imported_parts

        if fmt in ("netcdf", "csv_bundle"):
            rederive_imported_parts(expected)
        want = _rows(expected)
        # Imports keep the revision counter, so the revision alone cannot tell
        # two projects apart (GK B (27) E3): bind the project, as note_undo does.
        binding = _binding()
        with PyPSAService.get_lock():
            ctx = PyPSAService.get_active_context()
            revision = dirty_state.revision(ctx)
            digest = network_digest(ctx.network)
            already = set(_rows_already_equal(ctx.network, expected))
            state = _live_state(ctx)  # S4b (H5): the raise path's before
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        return {"tool": tool, "error": True}
    return {
        "tool": tool,
        "format": fmt,
        "expected": expected,
        "binding": binding,
        "revision": revision,
        "digest_before": digest,
        "ctx": ctx,
        "state": state,
        # The rows this import must change: the file's rows not already equal.
        "need": sorted(
            (cls, name)
            for cls, names in want.items()
            for name in names
            if (cls, name) not in already
        ),
        "file_rows": sum(len(names) for names in want.values()),
    }


def read_import(note: dict | None) -> dict:
    """An independent read of the live network after an import."""
    if not note or note.get("error"):
        return {"error": "no_note"}
    from services import dirty_state
    from services.pypsa_service import PyPSAService
    from services.user_timeseries import _serialize_user_ts

    expected = note["expected"]
    want = _rows(expected)
    try:
        # A landed import publishes an UNBOUND context (`routers.io._unbind_session`);
        # one that did not land leaves the note's own binding. Any other is
        # another project, whatever its revision (GK B (27) E3).
        if _binding() not in (note.get("binding"), _UNBOUND):
            return {"error": "other_context"}
        with PyPSAService.get_lock():
            ctx = PyPSAService.get_active_context()
            start = dirty_state.revision(ctx)
            have = _rows(ctx.network)
            extras = sorted(
                (cls, name)
                for cls, names in have.items()
                for name in names - want.get(cls, set())
            )
            missing = sorted(
                (cls, name)
                for cls, names in want.items()
                for name in names - have.get(cls, set())
            )
            match = _match(ctx.network, expected, drop=extras) if not missing else False
            # The file's rows the live network now holds equal (GK B (27) E2).
            equal = _rows_already_equal(ctx.network, expected)
            digest = network_digest(ctx.network)
            user_ts = _serialize_user_ts()
            end = dirty_state.revision(ctx)
    except Exception:  # noqa: BLE001 - an unreadable network reads uncertain
        return {"error": "readback_failed"}
    return {
        "revision_start": start,
        "revision_end": end,
        "missing": missing,
        "extras": extras,
        "equal": equal,
        "match": match,
        "digest": digest,
        "user_ts": user_ts,
    }


def classify_import(note: dict | None, read: dict | None, allowed=None) -> dict:
    """Pure: completed / partial / failed / uncertain for one import call (X4).

    D5: an import that left the live state unchanged reads completed only when
    that state already was the file, and failed otherwise. `requested` and
    `done` count only the rows the import had to change.
    """
    allowed = IMPORT_EXTRAS if allowed is None else allowed

    def out(outcome, reason=None, **extra):
        return {"outcome": outcome, "reason": reason, **extra}

    if not note or note.get("error"):
        return out("uncertain", "no_submission")
    if not isinstance(read, dict) or "error" in read:
        if isinstance(read, dict) and read["error"] == "other_context":
            return out("uncertain", "other_context")
        return out("uncertain", "readback_failed")
    if (
        read.get("revision_start") != note["revision"]
        or read.get("revision_end") != note["revision"]
    ):
        return out("uncertain", "revision_moved")
    need = {tuple(x) for x in note.get("need") or []}
    missing = {tuple(x) for x in read.get("missing") or []}
    # Done: a needed row the live network now holds equal to the file (E2).
    equal = {tuple(x) for x in read.get("equal") or []}
    extras = [tuple(x) for x in read.get("extras") or []]
    named = [f"{cls}/{name}" for cls, name in extras if (cls, name) in allowed]
    unexpected = [f"{cls}/{name}" for cls, name in extras if (cls, name) not in allowed]
    counts = {
        "requested": len(need),
        "done": len((need & equal) - missing),
        "extra": len(unexpected),
        "allowed_extras": named[:_MAX_PATHS],
    }
    if isinstance(read.get("match"), _Uncomparable):
        return out("uncertain", "not_comparable", counts=counts)
    before = note.get("digest_before")
    if isinstance(before, str) and before == read.get("digest"):
        # Nothing changed: the import either was a no-op or did not land (D5).
        if read.get("match") is True and not read.get("user_ts"):
            return out("completed", counts=counts)
        return out("failed", counts=counts)
    if missing or unexpected:
        if need and counts["done"] == 0:
            return out("uncertain", "not_as_file", counts=counts)
        reason = "rows_missing" if missing else "extra_rows"
        return out(
            "partial", reason, counts=counts, paths_extra=unexpected[:_MAX_PATHS]
        )
    if read.get("match") is not True or read.get("user_ts"):
        # Values on the file's own rows differ, or user series survived the import.
        return out("uncertain", "not_as_file", counts=counts)
    return out("completed", counts=counts)


def _export_store() -> tuple[str, Any] | None:
    """(project name, project dir) where `_save_agent_export` writes, or None."""
    from services.pypsa_service import PyPSAService

    name = PyPSAService.get_loaded_project()
    if not name:
        return None
    if PyPSAService.get_active_context().project_uuid:
        from services.assistant_tools import _project

        project, directory, _owner = _project()
        return project.name, directory
    return name, None


def _store_files(store) -> set[str]:
    """Every upload in the project's store, of any kind (row AA04-P6): an export
    equal to the person's own upload dedups onto that file, which stays theirs."""
    from services import upload_service

    name, directory = store
    return {m.file_id for m in upload_service.list_uploads(name, project_dir=directory)}


def note_export(tool: str) -> dict:
    """Where the export lands, the edit counter, and a watch on this call's uploads (X5)."""
    from services import dirty_state, upload_service
    from services.pypsa_service import PyPSAService

    fmt = EXPORT_FORMATS[tool]
    try:
        store = _export_store()
        if store is None:
            raise ValueError("no_project")  # the handler refuses it too
        ctx = PyPSAService.get_active_context()
        with PyPSAService.get_lock():
            revision = dirty_state.revision(ctx)
            state = _live_state(ctx)  # S4b (H8): an export edits nothing
        note = {
            "tool": tool,
            "format": fmt,
            "store": store,
            "ctx": ctx,
            "revision": revision,
            "state": state,
        }
        # Last, so a failed note leaves no watch behind (as note_undo).
        note["own"], note["watch"] = upload_service.watch_uploads()
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        return {"tool": tool, "error": True}
    return note


def read_export(note: dict | None, result=None) -> dict:
    """The one new export file read back, and the live network it should hold.

    The file is the one upload this call added (any kind: row AA04-P6), and
    the call's own result must name it (GK B (73) Q2). The result's file_id is
    the one field read from the handler: it can only narrow the read to that
    file, never decide the outcome (a wrong or missing id reads uncertain)."""
    if not note or note.get("error"):
        return {"error": "no_note"}
    import hashlib

    from services import assumed_rating, dirty_state, upload_service
    from services.pypsa_service import PyPSAService

    release_note(note)
    try:
        # The uploads THIS call added (a dedup hit included), still in the
        # project's store: never another session's file.
        new = sorted(set(note["own"]) & _store_files(note["store"]))
        if len(note["own"]) != 1 or len(new) != 1:
            return {
                "new_files": len(new) if len(note["own"]) == 1 else len(note["own"])
            }
        if not isinstance(result, dict) or result.get("file_id") != new[0]:
            return {"new_files": 0}  # the result names no file, or another one
        name, directory = note["store"]
        meta = upload_service.get_upload_meta(name, new[0], project_dir=directory)
        data = upload_service.get_upload_bytes(name, new[0], project_dir=directory)
        if hashlib.sha256(data).hexdigest() != meta.sha256:
            return {"error": "readback_failed"}
        fmt = note["format"]
        exported = _read_file(fmt, data, filename=meta.filename, export=True)
        not_carried = None
        with PyPSAService.get_lock():
            ctx = PyPSAService.get_active_context()
            start = dirty_state.revision(ctx)
            if fmt == "matpower":
                match = _matpower_holds(ctx.network, exported, data.decode("utf-8"))
                not_carried = _matpower_not_carried(ctx.network)
            else:
                # A workbook carries no `n.meta` and 15 significant digits.
                live = ctx.network
                if fmt == "excel":  # the sheet names the number of an assumed rating
                    live = assumed_rating.with_the_number(live)
                match = _match(
                    live,
                    exported,
                    rtol=0.0 if fmt == "netcdf" else CSV_RTOL,
                    meta=fmt != "excel",
                )
            state = _live_state(ctx)
            end = dirty_state.revision(ctx)
    except Exception:  # noqa: BLE001 - an unreadable file reads uncertain
        return {"error": "readback_failed"}
    return {
        "new_files": 1,
        "same_ctx": ctx is note["ctx"],
        "revision_start": start,
        "revision_end": end,
        "match": match,
        "state": state,
        **({"not_carried": not_carried} if not_carried is not None else {}),
    }


def classify_export(note: dict | None, read: dict | None) -> dict:
    """Pure: completed / uncertain for one export call (X5)."""

    def out(outcome, reason=None):
        return {"outcome": outcome, "reason": reason}

    if not note or note.get("error"):
        return out("uncertain", "no_submission")
    if not isinstance(read, dict) or "error" in read:
        return out("uncertain", "readback_failed")
    if read.get("new_files") != 1:
        # No agent_export upload by this call, or more than one: which is the export?
        return out("uncertain", "export_file_count")
    if not read.get("same_ctx"):
        return out("uncertain", "readback_failed")
    if (
        read.get("revision_start") != note["revision"]
        or read.get("revision_end") != note["revision"]
    ):
        return out("uncertain", "revision_moved")
    if isinstance(read.get("match"), _Uncomparable):
        return out("uncertain", "not_comparable")
    if read.get("match") is not True:
        return out("uncertain", "not_as_network")
    # S4b (H8): an export changes nothing in the live state; any change is extra.
    diff = changed_paths(
        note.get("state", UNCOMPARABLE), read.get("state", UNCOMPARABLE)
    )
    if isinstance(diff, _Uncomparable):
        return out("uncertain", "not_comparable")
    if diff:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "counts": {"requested": 1, "done": 1, "extra": len(diff)},
            "paths_extra": diff[:_MAX_PATHS],
        }
    if read.get("not_carried") is not None:
        # MATPOWER: the carried fields match; name what the format cannot hold.
        # GK B (73) Q1: the missing classes reach the text the model reads.
        missing = read["not_carried"]
        named = ", ".join(f"{cls} ({n})" for cls, n in missing.items())
        return {
            **out("completed"),
            "counts": {"not_carried": list(missing), "not_carried_rows": missing},
            **(
                {
                    "notice": "MATPOWER holds only some fields of buses, loads, "
                    "generators and lines; not in the file (rows): " + named + "."
                }
                if missing
                else {}
            ),
        }
    return out("completed")
