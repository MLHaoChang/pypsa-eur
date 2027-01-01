"""
Bounded workflow helpers over the existing project, solve and study services.

No model calls, alternate queue, or confirmation bypass lives here. The sweep
creates saved child projects in isolated contexts; it never activates them.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import re
import threading
import time
from collections import Counter, OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, ValidationError

from services.pypsa_service import PyPSAService
from services.reliability_goal import goal_free_config


def _refuse(kind, message, status=422):
    raise HTTPException(status, {"error_kind": kind, "message": message})


@contextmanager
def _isolated(ctx):
    """A private view even inside an SSE turn's shared binding cell."""
    cell = PyPSAService._turn_cell.set(None)
    binding = PyPSAService.bind_request_context(ctx)
    try:
        yield
    finally:
        PyPSAService.reset_request_context(binding)
        PyPSAService._turn_cell.reset(cell)


def _load_context(project):
    from routers.projects import _hydrate_context_from_disk
    from services import project_registry
    ctx = PyPSAService.build_context()
    ctx.org_id, ctx.project_uuid = str(project.org_id), str(project.id)
    ctx.storage_dir = str(project_registry.project_dir(project))
    _hydrate_context_from_disk(ctx, Path(ctx.storage_dir), project.name)
    return ctx


def use_toolset(domain: str) -> dict:
    from harness.toolsets import DOMAINS
    from services import chat_tools
    if domain not in DOMAINS:
        _refuse("invalid_toolset", "Choose one of: " + ", ".join(DOMAINS))
    session = chat_tools.chat_session()
    if session is None:
        _refuse("no_chat_session", "Toolsets require an active chat session.", 409)
    with session._lock:
        session.toolset = domain
    return {"toolset": domain, "effective": "next_model_request",
            "note": "Project eligibility and the exact offered-tool allowlist still apply."}


_LOG = logging.getLogger(__name__)


def wait_for_job(job_id: str, timeout_seconds: float = 20) -> dict:
    from routers.solve_queue import _visible_job_or_404
    from services import chat_tools
    from services.solve_queue import _TERMINAL
    from harness import job_adapters as ja, run_lifecycle
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not math.isfinite(timeout_seconds) or not 0 <= timeout_seconds <= 25:
        _refuse("invalid_wait_timeout", "timeout_seconds must be between 0 and 25.")
    session = chat_tools.chat_session()
    stop = session.abort_event if session is not None else threading.Event()
    if session is not None:
        with session._lock:
            session.job_wait_progress = None
    # Issue 11 — fg:… / ad:… / rpt:… use neutral adapters; solve-queue UUIDs
    # (incl. GridSpine) keep the ACL path.
    if (
        ja.is_foreground_job_id(job_id)
        or ja.is_study_job_id(job_id)
        or ja.is_report_job_id(job_id)
    ):
        progress: dict = {}
        actor_id = chat_tools.acting_user_id()
        if session is not None:
            # Share the same progress dict the loop polls for tool_progress.
            with session._lock:
                session.job_wait_progress = progress
        if ja.is_foreground_job_id(job_id):
            waiter = ja.wait_foreground_job
        elif ja.is_study_job_id(job_id):
            waiter = ja.wait_study_job
        else:
            waiter = ja.wait_report_job
        try:
            return run_lifecycle.with_triage(waiter(
                job_id, timeout_seconds,
                actor_id=actor_id,
                stop=stop,
                progress_slot=progress,
            ), job_id)
        finally:
            if session is not None:
                with session._lock:
                    if session.job_wait_progress is progress:
                        session.job_wait_progress = None
    started = time.monotonic()
    deadline = started + timeout_seconds
    while True:
        # Fresh authority on every poll: account/ACL revocation during a wait
        # must not turn a terminal result into a disclosure.
        with chat_tools._acting() as (db, user):
            job = _visible_job_or_404(db, user, job_id)
        # live-voice 11e: a session waiting on a queue job watches it (its
        # progress snapshot lists it; its end is logged once). Bound only once
        # the queue's ACL let this actor see it.
        ja.watch_queue_job(session, job_id)
        terminal = job["status"] in _TERMINAL
        cancelled = stop.is_set()
        if session is not None:
            with session._lock:
                session.job_wait_progress = {"job_id": job_id, "status": job["status"], "position": job.get("position")}
        if terminal or cancelled or time.monotonic() >= deadline:
            outcome, warnings = ja.queue_outcome(job)
            return run_lifecycle.with_triage({"job": job, "terminal": terminal, "completed": job["status"] == "completed",
                    "outcome": outcome, "warnings": warnings,
                    "timed_out": not terminal and not cancelled,
                    "wait_cancelled": cancelled, "waited_seconds": round(time.monotonic() - started, 3),
                    "note": "Cancelling this wait does not abort the job; use solve_queue_abort to stop it.",
                    "estimate": queue_estimate(job_id, job)}, job_id)
        stop.wait(min(0.25, max(0, deadline - time.monotonic())))


def queue_estimate(job_id: str, job: dict, *, now: float | None = None, history: dict | None = None) -> dict:
    """
    The run estimate of a solve-queue job (`job`, its public view) in plain
    words, for `wait_for_job` and `solve_queue_list` (run progress slice 6).
    The same source as `GET /api/simulation/queue/{job_id}/estimate`
    (`run_estimate.for_queue_job`), only for a job of the open project. It
    only reads: it never moves a deadline, a poll or the job. A failing read
    is logged and reads as unknown, with the reason in its words.
    """
    from services import run_estimate
    from services.pypsa_service import PyPSAService

    try:
        open_key = getattr(PyPSAService.get_active_context(), "registry_key", None)
        if (blocked := run_estimate.scope_block(job, open_key)) is not None:
            return blocked
        est = run_estimate.for_queue_job(job_id, job, history)
        return run_estimate.words_block(est, job, now=time.time() if now is None else now)
    except Exception:
        # A status tool must still answer: the estimate is unknown, with its reason.
        _LOG.exception("run estimate for job %s could not be read", job_id)
        return run_estimate.unreadable_block()


def _read_json(path):
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text())
        if not isinstance(value, dict):
            raise ValueError("object required")
        return value
    except (OSError, ValueError):
        _refuse("unreadable_study_artifact", "A study artifact cannot be read; rerun or repair the study.", 409)


def _file_stamp(path):
    try:
        stat = path.stat()
        return [stat.st_mtime_ns, stat.st_size]
    except FileNotFoundError:
        return None


def _active_job(project):
    from services import project_registry
    from services.solve_queue import has_own_lane, solve_queue
    key = project_registry.registry_key(project)
    return next((job for job in solve_queue.list_jobs() if job.get("project_key") == key and not has_own_lane(job.get("kind")) and job["status"] in ("queued", "running")), None)


def _study_fingerprint(root, config):
    # Include all top-level result tables and error files. Large source files
    # use identity+mtime+size, so reading a summary never rereads a year of NC.
    paths = [root / "config.json", root / "templates_overlay.json"]
    run = root / "run"
    paths.extend(sorted(p for p in run.glob("*") if p.is_file()))
    for key in ("from_network", "from_external", "from_external_loads"):
        if config.get(key):
            paths.append(Path(config[key]))
    if config.get("from_dispatch"):
        source = Path(config["from_dispatch"])
        paths.extend(source / name for name in ("manifest.json", "dispatch.csv", "loads.csv"))
    stamps = [(str(path), _file_stamp(path)) for path in paths]
    return hashlib.sha256(json.dumps(stamps).encode()).hexdigest()


def _study_state(project):
    from services import gridspine_service as gs, project_registry
    gs.require_planning(project)
    root = project_registry.project_dir(project) / "gridspine"
    if not (root / "config.json").is_file():
        _refuse("study_config_missing", "The study configuration is missing.", 409)
    config = gs.config_for_dir(root).to_json()
    manifest = _read_json(root / "run" / "manifest.json")
    state = gs.get_stage_status(project)
    active = _active_job(project)
    previous = manifest.get("config")
    ignored = {"outdir", "hours"}  # Imported sources determine their own hours.
    config_matches = isinstance(previous, dict) and all(previous.get(k) == v for k, v in config.items() if k not in ignored)
    if not config.get("from_network") and not config.get("from_external") and not config.get("from_dispatch"):
        config_matches = config_matches and isinstance(previous, dict) and previous.get("hours") == config.get("hours")
    modified_overlay = _file_stamp(root / "templates_overlay.json")
    manifest_stamp = _file_stamp(root / "run" / "manifest.json")
    source_paths = [Path(config[k]) for k in ("from_network", "from_external", "from_external_loads") if config.get(k)]
    if config.get("from_dispatch"):
        source_paths += [Path(config["from_dispatch"]) / name for name in ("manifest.json", "dispatch.csv", "loads.csv")]
    stamps = [modified_overlay] + [_file_stamp(p) for p in source_paths]
    source_changed = any(stamp is None for stamp in stamps[1:]) or (manifest_stamp is not None and any(stamp and stamp[0] > manifest_stamp[0] for stamp in stamps))
    fresh = state.get("status") == "completed" and active is None and config_matches and not source_changed
    return root, config, {"status": state.get("status"), "active_job_id": None if active is None else str(active.get("id")),
                          "fresh": fresh, "config_matches_run": config_matches, "source_or_overlay_changed": source_changed,
                          "run_id": hashlib.sha256(json.dumps([str(project.id), manifest_stamp]).encode()).hexdigest()[:20],
                          "fingerprint": _study_fingerprint(root, config),
                          "note": "Freshness uses the saved config and artifact/source file timestamps; this is steady-state evidence, not dynamic compliance."}


def _network_engines(ready, dispatch_fresh, results_current, loadflow_current):
    """LC-19 item 4: the engines a network project can start from chat, named
    from the separability matrix. The load flow seeds from the optimisation's
    dispatch, so it is ready only while that dispatch is fresh; its own results
    are current while the project flow's `freshness_by_kind.loadflow` is fresh."""
    from services.run_separability import MATRIX
    loadflow = {"kind": "loadflow", "label": MATRIX["loadflow"].label, "tool": "run_ac_pf_stage",
                "ready": ready and dispatch_fresh, "results_current": bool(loadflow_current)}
    if not dispatch_fresh:
        loadflow["needs"] = "a current optimisation dispatch (run the optimisation first)"
    return [{"kind": "optimisation", "label": MATRIX["optimisation"].label, "tool": "run_simulation",
             "ready": ready, "results_current": bool(results_current)}, loadflow]


def _engine_choice(engines):
    """`ask_engine` lists the ready engines when there is more than one: a bare
    "run" then asks once (ask_user) instead of picking."""
    ready = [e["kind"] for e in engines if e["ready"]]
    return {"engines": engines, "ask_engine": ready if len(ready) > 1 else None}


def project_readiness(project_id: str | None = None) -> dict:
    from services import chat_tools, dirty_state, gridspine_service as gs, project_registry
    active = PyPSAService.get_active_context()
    project_id = project_id or active.project_uuid
    with chat_tools._acting() as (db, user):
        if project_id is None:
            return {"project_id": None, "kind": "unbound", "ready": False,
                    "blockers": ["Create or save a project first."], "next_tools": ["create_project_from_template", "save_project"]}
        project = project_registry.resolve_project(db, user, project_id)
        identity = {"project_id": str(project.id), "name": project.name, "kind": gs.kind_of(project),
                    "active": str(active.project_uuid) == str(project.id)}
        if gs.kind_of(project) == gs.PLANNING_DYNAMICS:
            try:
                _, _, state = _study_state(project)
            except HTTPException as exc:
                return {**identity, "ready": False, "blockers": [exc.detail], "next_tools": ["gridspine_get_config"]}
            blockers = ["A study job is still active."] if state["active_job_id"] else []
            engines = [{"kind": "gridspine_pipeline", "label": "Planning → dynamics pipeline",
                        "tool": "gridspine_run_pipeline", "ready": not blockers, "results_current": state["fresh"]}]
            return {**identity, "ready": not blockers, "blockers": blockers, "evidence": state,
                    **_engine_choice(engines),
                    "next_tools": ["wait_for_job"] if blockers else (["get_study_evidence"] if state["fresh"] else ["gridspine_get_config", "gridspine_run_pipeline"])}
        saved = (project_registry.project_dir(project) / "network.nc").is_file()
        if not saved and not identity["active"]:
            return {**identity, "saved": False, "ready": False, "blockers": ["The project has no saved network."], "next_tools": ["save_project"]}
        ctx = active if identity["active"] else _load_context(project)
        with _isolated(ctx):
            validation = chat_tools.validate_network()
            cfg = chat_tools.get_solver_config()
            solvers = chat_tools.check_solver_availability()
            status = chat_tools.get_simulation_status()
            freshness = chat_tools.dispatch_status()
            from harness.run_lifecycle import loadflow_current
            lf_current = loadflow_current(ctx)
        blockers = []
        if validation.get("deferred"):
            blockers.append("Validation is deferred while a solver or study is active.")
        if validation.get("errors"):
            blockers.append("Network validation has errors.")
        if not solvers.get(cfg.get("solver_name"), False):
            blockers.append("The selected solver is unavailable.")
        if ctx.user_ts_unreadable:
            blockers.append("The saved user time-series store cannot be read.")
        dirty = dirty_state.is_dirty(ctx)
        from services.provenance_graph import runs

        # A value edit keeps the last run's columns (pg13), so the dispatch's shape stays "fresh"; the
        # load flow seeds from it only while no such edit has left it behind the inputs.
        engines = _network_engines(not blockers, freshness.get("state") == "fresh" and not runs.kept_run_stale(),
                                   solve_freshness(ctx)["results_current"], lf_current)
        return {**identity, "saved": saved, "dirty": dirty, "ready": not blockers, **_engine_choice(engines),
                "blockers": blockers, "validation": {**validation, "issues": validation.get("issues", [])[:12]},
                "validation_issue_count": len(validation.get("issues", [])), "solvers": solvers,
                "solver_name": cfg.get("solver_name"), "simulation": status, "dispatch": freshness,
                "user_timeseries_count": len(ctx.user_ts), "user_timeseries_unreadable": ctx.user_ts_unreadable,
                "next_tools": ["validate_network", "update_solver_config"] if blockers else (["save_project"] if dirty else (["get_study_evidence"] if freshness.get("state") == "fresh" else ["run_simulation"]))}


# A sensitivity case's provenance record, beside its network. In
# `routers.projects._BUNDLE_FILES` (not forked); `test_bundle_provenance` pins it.
SENSITIVITY_CASE_FILE = "sensitivity_case.json"
_EVIDENCE_CACHE = OrderedDict()
_EVIDENCE_LOCK = threading.Lock()


def _fit_evidence_page(out):
    """Keep counts and page cursors visible through the harness result cap."""
    from harness.results import _RESULT_CONTENT_CAP
    def oversized():
        return len(json.dumps(out, default=str)) > _RESULT_CONTENT_CAP - 128
    original_returned = out["returned"]
    while len(out["items"]) > 1 and oversized():
        out["items"].pop()
    if out["items"] and oversized():
        original = out["items"][0]
        width = 512
        while oversized() and width >= 32:
            clipped = [key for key, value in original.items() if isinstance(value, str) and len(value) > width]
            out["items"][0] = {key: value[:width] + "…" if key in clipped else value for key, value in original.items()}
            out["items"][0]["_truncated_fields"] = clipped
            width //= 2
    out["returned"] = len(out["items"])
    out["has_more"] = out["offset"] + out["returned"] < out["total_count"]
    if out["returned"] < original_returned:
        out["limit_clamped_to"] = out["returned"]
    return out


def get_study_evidence(project_id: str | None = None, section: str = "connection", check: str | None = None,
                       status: str | None = None, hour: int | None = None, assessment_id: str | None = None,
                       bus: str | None = None, offset: int = 0, limit: int = 10, compare_to: str | None = None) -> dict:
    from services import chat_tools, gridspine_service as gs, project_registry
    if section not in ("connection", "capacity", "ranked_snapshots", "simulation"):
        _refuse("invalid_evidence_section", "Unknown evidence section.")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        _refuse("invalid_evidence_page", "offset must be non-negative and limit between 1 and 50.")
    if hour is not None and (type(hour) is not int or hour < 0):
        _refuse("invalid_evidence_hour", "hour must be a non-negative integer.")
    if section != "connection" and (check is not None or assessment_id is not None):
        _refuse("invalid_evidence_filter", "check and assessment_id apply only to connection evidence.")
    if section == "ranked_snapshots" and bus is not None:
        _refuse("invalid_evidence_filter", "Ranked snapshots do not have a bus filter.")
    project_id = project_id or PyPSAService.get_active_context().project_uuid
    if not project_id:
        _refuse("project_required", "Activate a project or provide project_id.", 409)
    with chat_tools._acting() as (db, user):
        project = project_registry.resolve_project(db, user, project_id)
        if section == "simulation":
            if any(v is not None for v in (check, status, hour, assessment_id, bus)):
                _refuse("invalid_evidence_filter", "Simulation summaries do not accept study-row filters.")
            ctx = PyPSAService.get_context(project_registry.registry_key(project))
            if ctx is not None and ctx.results_unsaved:
                _refuse("unsaved_results", "Save this project's changes before interpreting saved evidence.", 409)
            summary = chat_tools._model_to_dict(chat_tools.get_project_results_summary(str(project.id)))
            saved = _load_context(project)
            from services.dispatch_status import dispatch_status
            fresh = dispatch_status(saved.network) == "fresh" and _active_job(project) is None
            objective = getattr(saved.network, "_objective", None)
            out = {"project_id": str(project.id), "section": section, "basis": "last_saved_results", "available": fresh,
                   "summary": chat_tools._scenario_headlines(summary), "objective": objective if fresh else None,
                   "fingerprint": _network_input_fingerprint(saved), "cache_hit": False}
            if compare_to:
                # Detailed carrier/period tables can consume the entire result
                # budget. Keep the saved headline deltas; callers can request
                # focused tables through the existing compare_scenarios tool.
                out["comparison"] = chat_tools.compare_scenarios(compare_to, str(project.id), focus="overview")
                out["comparison"].pop("focus_section", None)
            return out
        if compare_to is not None:
            _refuse("invalid_evidence_filter", "compare_to is available for simulation evidence.")
        _, _, evidence = _study_state(project)
        if not evidence["fresh"]:
            return {"project_id": str(project.id), "section": section, "evidence": evidence, "available": False,
                    "items": [], "note": "Wait for the active job or rerun the study before interpreting these results."}
        key = (str(project.id), evidence["fingerprint"], section, check, status, hour, assessment_id, bus, offset, limit)
        with _EVIDENCE_LOCK:
            cached = _EVIDENCE_CACHE.get(key)
            if cached is not None:
                _EVIDENCE_CACHE.move_to_end(key)
                return {**copy.deepcopy(cached), "cache_hit": True}
        if section == "connection":
            rows = gs.get_connection(project, assessment_id=assessment_id, hour=hour)["rows"]
        elif section == "capacity":
            rows = gs.get_capacity(project, bus=bus, hour=hour)["rows"]
            rows = [{**row, "status": ("preexisting_violation" if row.get("binding_preexisting") else "ac_computed" if row.get("method") == "ac" else "dc_only")} for row in rows]
        else:
            rows = gs.list_ranked_snapshots(project)
            run_state = gs.get_stage_status(project)
            converged = set(run_state.get("converged_hours", []))
            rows = [{**row, "status": "converged" if row["hour"] in converged else "not_converged"} for row in rows]
            if hour is not None:
                rows = [r for r in rows if r.get("hour") == hour]
        if bus is not None:
            rows = [r for r in rows if r.get("bus") == bus]
        if check is not None:
            rows = [r for r in rows if r.get("check") == check]
        counts = dict(sorted(Counter(str(r.get("status", "unknown")) for r in rows).items()))
        failed = sum(1 for r in rows if r.get("status") == "fail")
        if status is not None:
            rows = [r for r in rows if r.get("status") == status]
        page = chat_tools._paginate(rows, offset, limit)
        # Detect writes during the read. Never cache a mixed run under an old stamp.
        _, _, after = _study_state(project)
        if after["fingerprint"] != evidence["fingerprint"] or not after["fresh"]:
            _refuse("study_changed_during_read", "The study changed during this read; retry after completion.", 409)
        out = {"project_id": str(project.id), "section": section, "available": True, "evidence": evidence,
               "counts_before_status_filter": counts, "failed_count_before_status_filter": failed,
               **page, "cache_hit": False,
               "note": "Counts cover every matching row before the status filter, not just this page. Use check='connection' for overall connection pass/fail counts."}
        out = _fit_evidence_page(out)
        with _EVIDENCE_LOCK:
            _EVIDENCE_CACHE[key] = copy.deepcopy(out)
            while len(_EVIDENCE_CACHE) > 32:
                _EVIDENCE_CACHE.popitem(last=False)
        return out


_ATTRIBUTES = {
    "Generator": {"marginal_cost", "capital_cost", "p_nom", "p_nom_min", "p_nom_max", "p_nom_extendable", "p_min_pu", "p_max_pu", "efficiency"},
    "Load": {"p_set", "q_set"},
    "Line": {"s_nom", "s_nom_min", "s_nom_max", "s_nom_extendable", "s_max_pu", "capital_cost", "r", "x"},
    "Link": {"p_nom", "p_nom_min", "p_nom_max", "p_nom_extendable", "capital_cost", "marginal_cost", "efficiency", "p_min_pu", "p_max_pu"},
    "StorageUnit": {"p_nom", "p_nom_min", "p_nom_max", "p_nom_extendable", "capital_cost", "marginal_cost", "max_hours", "efficiency_store", "efficiency_dispatch"},
    "Store": {"e_nom", "e_nom_min", "e_nom_max", "e_nom_extendable", "capital_cost", "marginal_cost", "e_min_pu", "e_max_pu"},
}


class SensitivityChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    component_class: Literal["Generator", "Load", "Line", "Link", "StorageUnit", "Store"]
    names: list[str] = Field(min_length=1, max_length=100)
    attribute: str
    value: StrictBool | StrictFloat | StrictInt


class SensitivityCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_name: str = Field(min_length=1, max_length=64)
    changes: list[SensitivityChange] = Field(min_length=1, max_length=20)


def _plain_frame_json(frame, iso=False):
    """`frame.to_json()` (`date_format="iso"` with `iso`), the plain fingerprint's text. A frame with no columns
    (most of a network's series) is written from an empty copy: pandas writes the same `{}` for it, without first
    formatting every row label it never writes (issue 225). Only on a unique index: on any other pandas refuses
    the frame ("index must be unique"), and still does."""
    if frame.shape[1] == 0 and frame.index.is_unique:
        frame = frame.iloc[:0].reset_index(drop=True)
    return frame.to_json(date_format="iso") if iso else frame.to_json()


# Issue 225: the index texts one fingerprint walk has encoded, by their bytes (see `_exact_frame_json`). Set by
# `_input_digests` for its walk only and reset after it, so no text crosses walks. A ContextVar, not a parameter:
# `_exact_frame_json(frame)` stays the one-argument seam the parity tests swap for master's encoder.
_INDEX_TEXTS: ContextVar[dict | None] = ContextVar("exact_index_texts", default=None)


def _exact_frame_json(frame):
    """Encode typed input values without pandas' JSON float rounding.

    The text is exactly `json.dumps` of the per-value `scalar` encoding below
    (sort_keys, default separators). Issue 225: a column or index of a plain
    numpy dtype is written straight to that text (no per-value lists, no float
    maths), and everything else falls back to `scalar`, column by column.
    Inside a fingerprint walk (`_INDEX_TEXTS`) it reuses an index's text
    for the next frame whose index has the same bytes: a network's series
    each carry their own copy of the snapshots."""
    from datetime import date, datetime
    import numpy as np
    import pandas as pd

    def scalar(value):
        if value is None or value is pd.NA or value is pd.NaT:
            return ['missing']
        if isinstance(value, tuple):
            return ['tuple', [scalar(item) for item in value]]
        if isinstance(value, (datetime, date)):
            return ['datetime', value.isoformat()]
        if hasattr(value, 'item'):
            value = value.item()
        if isinstance(value, bool):
            return ['bool', value]
        if isinstance(value, int):
            return ['int', str(value)]
        if isinstance(value, float):
            return ['float', value.hex()]
        if isinstance(value, str):
            return ['str', value]
        _refuse('input_capture_unavailable', 'An input has an unsupported scalar type; exact preflight is unavailable.', 409)

    def items(values):
        """Each value's `json.dumps(scalar(value))` text, for an Index or a Series."""
        if isinstance(values, pd.MultiIndex):
            if not any((codes == -1).any() for codes in values.codes):
                # Each used level value once, then taken by code: the tuples master iterates.
                # Unused level values (left by a slice) are never encoded, as in master.
                values = values.remove_unused_levels()
                levels = [items(level) for level in values.levels]
                taken = [[text[code] for code in codes.tolist()] for text, codes in zip(levels, values.codes)]
                return ['["tuple", [' + ', '.join(row) + ']]' for row in zip(*taken)]
        elif isinstance(values.dtype, np.dtype):
            kind = values.dtype.kind
            if kind == 'f' and values.dtype.itemsize <= 8:  # .tolist() gives Python floats, widened exactly
                return ['["float", "' + v.hex() + '"]' for v in values.tolist()]
            if kind in 'iu':
                return ['["int", "' + str(v) + '"]' for v in values.tolist()]
            if kind == 'b':
                return ['["bool", true]' if v else '["bool", false]' for v in values.tolist()]
            if kind == 'M' and not values.isna().any():
                stamps = values.to_numpy()
                seconds = stamps.astype('datetime64[s]')
                # Whole seconds in years 1-9999 only: there numpy's text is Timestamp.isoformat()'s.
                if ((seconds == stamps).all() and (seconds >= np.datetime64('0001-01-01T00:00:00', 's')).all()
                        and (seconds <= np.datetime64('9999-12-31T23:59:59', 's')).all()):
                    return ['["datetime", "' + v + '"]' for v in np.datetime_as_string(seconds, unit='s').tolist()]
        return [json.dumps(scalar(v)) for v in values.tolist()]

    def array(texts):
        return '[' + ', '.join(texts) + ']'

    def signature(index):
        """Everything `items` reads from an index, as exact bytes: its type, its numpy dtype (kind, itemsize
        and datetime unit, all in `dtype.str`) and its values; for a MultiIndex each level's own signature and
        each codes array's dtype and bytes. The names too, which `items` does not read (the frame's text
        writes them apart, as `index_names`), so two indexes that differ in anything share no text. None for
        an index of objects or extension dtypes (tz-aware stamps among them), whose text is never reused."""
        names = tuple(repr(name) for name in index.names)
        if isinstance(index, pd.MultiIndex):
            levels = [signature(level) for level in index.levels]
            if None in levels:
                return None
            return ('multi', names, tuple(levels), tuple((c.dtype.str, c.tobytes()) for c in index.codes))
        if isinstance(index.dtype, np.dtype) and index.dtype.kind in 'iufbM':
            values = index.to_numpy()
            return (type(index).__name__, names, values.dtype.str, values.tobytes())
        return None

    def index_items(index):
        indexes = _INDEX_TEXTS.get()
        key = signature(index) if indexes is not None else None
        if key is None:
            return items(index)
        if key not in indexes:
            indexes[key] = items(index)
        return indexes[key]

    # The keys in sort_keys order, as json.dumps(..., sort_keys=True, allow_nan=False) wrote them.
    return ('{"columns": ' + json.dumps([scalar(v) for v in frame.columns.tolist()], allow_nan=False)
            + ', "dtypes": ' + json.dumps([str(v) for v in frame.dtypes])
            + ', "index": ' + array(index_items(frame.index))
            + ', "index_names": ' + json.dumps([scalar(v) for v in frame.index.names], allow_nan=False)
            + ', "values_by_column": ' + array(array(items(frame.iloc[:, position]))
                                               for position in range(len(frame.columns))) + '}')


def solve_freshness(ctx=None, after_pf=False):
    """LC-12: whether results describe the current inputs, for result reads.

    `inputs_changed_since_solve` is the optimisation's verdict on the
    provenance graph (`provenance_graph.runs`): True when stale (the inputs
    changed, the dispatch no longer matches the network, or the current inputs
    cannot be read: fail closed), False when fresh, None when no solve recorded
    its inputs, or not its island settings: no claim either way. `results_current` is Check answers' own
    guard (`calculations.solve_matches_inputs`), so every read agrees on it; a
    stale verdict is never current. `after_pf` (study harness 15) also accepts
    the solve's own AC power flow as current. `only_rules_changed` is there, and
    true, when the solve is stale and yet no input changed: the app's own solve
    rules did (`runs.only_rules_changed`), so a text must not blame the inputs.
    `frequency_cuts_note` is there when the solve rests on frequency cuts not
    known to be found for this site (`solver.cut_origin`)."""
    from harness.calculations import solve_matches_inputs
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService
    from services.solver import cut_origin
    ctx = ctx or PyPSAService.get_active_context()
    read = runs.read(ctx)
    if read.solved is None:
        return {"inputs_changed_since_solve": None, "results_current": False}
    verdict = runs.results_verdicts(read)["optimisation"]
    if read.island_unrecorded and verdict.state != "stale":
        return {"inputs_changed_since_solve": None, "results_current": False}
    changed = verdict.state != "fresh"
    cuts_note = cut_origin.note(ctx)
    return {"inputs_changed_since_solve": changed,
            "results_current": not changed and solve_matches_inputs(ctx, after_pf=after_pf),
            **({"only_rules_changed": True} if changed and runs.only_rules_changed(ctx) else {}),
            **({"frequency_cuts_note": cuts_note} if cuts_note else {})}


_EXTRA_PORT = re.compile(r"(bus|efficiency)(\d+)")


def _unused_extra_ports(component):
    """The bus{k} / efficiency{k} attributes (k >= 2) of extra Link ports no row of this network uses.

    PyPSA registers extra ports on process-wide defaults once any network uses them, so every
    network built later carries them at their defaults. Skipping them keeps a network's
    fingerprint independent of what else the process loaded. A port is unused only when its
    bus{k} and static efficiency{k} hold the defaults on every row and efficiency{k} has no series.
    """
    ports = {int(m.group(2)) for name in component.defaults.index
             if (m := _EXTRA_PORT.fullmatch(name)) and int(m.group(2)) >= 2}
    skip = set()
    for k in ports:
        attrs = (f"bus{k}", f"efficiency{k}")
        static_default = all(a not in component.static.columns
                             or component.static[a].eq(component.defaults.at[a, "default"]).all() for a in attrs)
        series = component.dynamic.get(f"efficiency{k}")
        if static_default and (series is None or series.empty):
            skip.update(attrs)
    return skip


def _canonical_branch_carriers(n):
    """PyPSA also gives a Line or Transformer without a carrier its sub-network's
    ("AC") while solving. That assignment is no edit: without this a solve on a
    project of Lines moves its own input identity (study harness 15). Only an
    empty Line/Transformer carrier is read as "AC", on the fingerprint's private
    copy `n`; every other carrier and component hashes as before."""
    for branches in (n.lines, n.transformers):
        if "carrier" in branches.columns:
            branches.loc[branches["carrier"] == "", "carrier"] = "AC"


# Issue 225: a caller that reads both forms back to back (the run envelope's identity, the solve's stamp) wraps
# the two reads, and nothing else, in `one_input_walk()`. Inside it the first read of a context hashes both forms
# in one walk and keeps the other form for that context's next read of it: served once, then dropped, and dropped
# with the scope. Precondition: nothing writes the inputs between the two reads (both run under one lock). The
# kept form is served only to the same context object holding the same network object, whose frame shapes and
# series are as they were (`_walk_guard`, a cheap backstop: an in-place value write between the reads is not
# seen, which the precondition rules out). Outside the scope every read walks the network itself, as before.
_ONE_WALK: ContextVar[list | None] = ContextVar("one_input_walk", default=None)


@contextmanager
def one_input_walk():
    """Both input fingerprints of a context from one walk of its network, for the two reads made in this block
    (see `_ONE_WALK`)."""
    token = _ONE_WALK.set([])
    try:
        yield
    finally:
        _ONE_WALK.reset(token)


def _walk_guard(ctx):
    """The context's inputs' shapes: every component frame's and every uploaded series' length."""
    return (tuple((component.name, component.static.shape,
                   tuple(sorted((name, frame.shape) for name, frame in component.dynamic.items())))
                  for component in ctx.network.components),
            tuple(sorted((str(key), len(series)) for key, series in ctx.user_ts.items())))


def _solve_read_config(cfg) -> dict:
    """`goal_free_config` with the finance inputs cut to the currency, the one
    finance input a solve reads (`commercial.binding.project_currency` refuses a
    tariff or reserve price in another currency before the solve). The rest is
    read only by the investment case, which keys on it itself, so a finance edit
    leaves the optimisation current (finance-2 walkthrough 05). A project
    without finance inputs keeps its null, and so hashes as it always has.

    The finance keys kept are those `commercial.field_tags.FINANCE_TAGS` tags as
    read by the LP (GK B F1). Recipe v2 is frozen (FP-OLD-1), so
    `tests/test_finance_not_in_solve_fingerprint.py` pins that set: a retag
    needs a new recipe, never a changed v2."""
    from services.commercial.binding import project_currency
    from services.commercial.field_tags import FINANCE_TAGS

    d = goal_free_config(cfg)
    finance = d.get("finance")
    if finance is not None:
        d["finance"] = {key: project_currency(finance) if key == "currency" else finance.get(key)
                        for key, tag in sorted(FINANCE_TAGS.items()) if tag.cls != "commercial"}
    return d


@dataclass(frozen=True)
class InputRecipe:
    """One version of what the solve input fingerprint hashes (FP-OLD-1). Every recipe walks the same network
    parts; they differ only in the config line (`config`: the solver config to the dict hashed) and in which
    user time series the tail hashes (`ts_kept(n, key, series)`, `n` being the walk's private copy).

    `narrows_previous`: this recipe hashes a subset of what the next older one hashes, so any edit that moves
    this recipe's digest moves the older one's too, and the older one may vouch for a stamp (GK B R1). A recipe
    that hashes a new input sets it False: stamps older than it then never match through an older recipe, or
    the new input would go unseen for them."""

    version: int
    config: Callable[[dict], dict]
    ts_kept: Callable[[object, object, object], bool]
    narrows_previous: bool


def _hashed_series(component, unused=None) -> list[str]:
    """The series attributes of `component` the input walk hashes, in walk order: its input attributes that
    hold a series table, less the unused extra ports (`_unused_extra_ports`). The walk and recipe v3's copy
    rule both read this one list."""
    defaults = component.defaults
    unused = _unused_extra_ports(component) if unused is None else unused
    return [name for name in sorted(component.dynamic)
            if name in defaults.index and "Input" in str(defaults.at[name, "status"]) and name not in unused]


def _keep_every_series(n, key, series) -> bool:
    return True


def _keep_unless_network_copy(n, key, series) -> bool:
    """Recipe v3's tail rule (dc 17, FP-COPY-1): drop a stored user series that is an exact copy of the
    network's own column, which the network parts already hash. A save seeds `user_ts` with those copies
    (`user_timeseries._backup_network_ts_to_user_ts`), so without this rule the first save after a solve moved
    the fingerprint although no input changed.

    Dropped only under GK B's B1-B3: the key names a component, attribute and asset whose column the walk
    hashes (`_hashed_series`, the walk's own list); both indexes equal the snapshots exactly; and the
    values are byte-identical in the same dtype. Anything else is kept, so a doubt reads stale, never
    current."""
    if not (isinstance(key, tuple) and len(key) == 3):
        return True
    comp, attr, asset = key
    component = getattr(n.components, str(comp), None) if isinstance(comp, str) else None
    if component is None:
        return True
    if attr not in _hashed_series(component):
        return True
    frame = component.dynamic[attr]
    if asset not in frame.columns or not frame.columns.is_unique:
        return True
    column = frame[asset]
    if not (series.index.equals(n.snapshots) and column.index.equals(n.snapshots)):
        return True
    if series.dtype != column.dtype or series.dtype == object:
        return True
    return series.to_numpy().tobytes() != column.to_numpy().tobytes()


# The recipes, newest first. A recorded fingerprint is current when it equals the current inputs' digest under
# ANY of them (`matching_input_fingerprint`), so a recipe change never makes a project read "Out of date".
# Append-only in meaning: a new recipe goes in front, an old one is never edited (its digests are pinned by
# `tests/fixtures/input_fingerprint_v1/`, MASTER-FIXTURE-IMMUTABLE-1).
INPUT_RECIPES: tuple[InputRecipe, ...] = (
    # dc 17: a stored series that copies the network's own column leaves the tail, a subset of v2's tail.
    InputRecipe(3, _solve_read_config, _keep_unless_network_copy, narrows_previous=True),
    # finance-2 05: the finance inputs cut to the currency, a subset of v1's whole finance block.
    InputRecipe(2, _solve_read_config, _keep_every_series, narrows_previous=True),
    InputRecipe(1, goal_free_config, _keep_every_series, narrows_previous=False),  # the first: nothing older
)


def vouching_recipes() -> tuple[InputRecipe, ...]:
    """The recipes whose digest may vouch for a recorded fingerprint: the newest, then each older one while
    the recipe before it narrows it (`InputRecipe.narrows_previous`), stopping at the first that does not."""
    chain = [INPUT_RECIPES[0]]
    for older in INPUT_RECIPES[1:]:
        if not chain[-1].narrows_previous:
            break
        chain.append(older)
    return tuple(chain)


def matching_input_fingerprint(ctx, recorded, *, exact=False):
    """The context's current input fingerprint to compare with `recorded` (FP-OLD-1): `recorded` itself when
    it equals the current inputs' digest under any recipe that may vouch for it (`vouching_recipes`), else the
    newest recipe's digest.

    Each comparing site passes the value it compares against and keeps its own comparison, so an input edit
    still reads as stale and a project stamped under an older recipe reads as current. One walk hashes every
    vouching recipe (GK B: one code path; it costs 1.1-1.4x the newest-only walk on a full year), served from
    `one_input_walk` like the newest digest."""
    if len(vouching_recipes()) == 1:
        return _network_input_fingerprint(ctx, exact=exact)
    current, digests = input_digest_set(ctx, exact=exact)
    return recorded if recorded is not None and recorded in digests else current


def only_rules_changed(ctx) -> bool:
    """Whether the stored solve is out of date only because the app's solve rules changed."""
    from services.provenance_graph import runs

    return runs.only_rules_changed(ctx)


def solve_is_current(ctx, *, exact=False) -> bool | None:
    """Whether the last solve's figures are those of today's inputs AND of the solve rules the app has today
    (`solve_rules`); None when no solve recorded its inputs. A reader that judges a stored solve asks this one
    function, so it cannot forget one half. `exact`: against the exact fingerprint."""
    from services.solver import solve_rules

    key = "assistant_solve_exact_input_fingerprint" if exact else "assistant_solve_input_fingerprint"
    recorded = (getattr(ctx.network, "meta", None) or {}).get(key)
    if not recorded:
        return None
    return recorded == matching_input_fingerprint(ctx, recorded, exact=exact) and not solve_rules.outdated_in(ctx)


def _digest_sets(ctx, forms):
    """`{exact: (newest digest, frozenset of every vouching recipe's digest)}` for each form, from one walk.

    A second walk vouches for a run recorded before `inactive_parts`, when PyPSA could give the slack role to a
    switched-off generator: its digest holds that choice, with the same inputs. Only a network with one needs it."""
    found = _recipe_digest_sets(ctx, forms)
    if not _has_inactive_generator(ctx):
        return found
    from services.solver.inactive_parts import pypsa_topology
    earlier = _input_digests(ctx, forms, vouching_recipes(), topology=pypsa_topology)
    return {exact: (newest, known | {digest for (form, _), digest in earlier.items() if form == exact})
            for exact, (newest, known) in found.items()}


def _has_inactive_generator(ctx) -> bool:
    snapshot = _solve_snapshot(ctx.network)
    return not (ctx.network if snapshot is None else snapshot).generators["active"].astype(bool).all()


def _recipe_digest_sets(ctx, forms):
    """`_digest_sets` under the topology step this process runs."""
    vouching = vouching_recipes()
    if len(vouching) == 1:
        digests = _input_digests(ctx, forms)
        return {exact: (digests[exact], frozenset((digests[exact],))) for exact in forms}
    digests = _input_digests(ctx, forms, vouching)
    return {exact: (digests[(exact, vouching[0].version)],
                    frozenset(digests[(exact, recipe.version)] for recipe in vouching)) for exact in forms}


def input_digest_set(ctx, *, exact=False):
    """`(newest digest, frozenset of the digests under every vouching recipe)` of the context's current inputs:
    the one walk behind `_network_input_fingerprint` and `matching_input_fingerprint`. Inside
    `one_input_walk` the other form comes from the same walk."""
    kept = _ONE_WALK.get()
    if kept is None:
        return _digest_sets(ctx, (exact,))[exact]
    network = ctx.network
    for i, (owner, net, guard, form, found) in enumerate(kept):
        if owner is ctx and net is network and form == exact:
            del kept[i]
            if guard == _walk_guard(ctx):
                return found
            break
    try:
        found = _digest_sets(ctx, (False, True))
    except Exception:  # noqa: BLE001 — the form asked for answers (or raises) on its own
        return _digest_sets(ctx, (exact,))[exact]
    kept.append((ctx, network, _walk_guard(ctx), not exact, found[not exact]))
    return found[exact]


def _network_input_fingerprint(ctx, *, exact=False):
    """Hash model inputs, excluding solver outputs so a solve can be reused. The newest recipe
    (`INPUT_RECIPES[0]`); a site that compares with a recorded value reads `matching_input_fingerprint`."""
    return input_digest_set(ctx, exact=exact)[0]


def _input_digests(ctx, forms, recipes=None, **walk):
    """`{exact: digest}` for each form in `forms` (False: plain, True: exact) under the newest recipe, from one
    private copy and one pass over it: the copy, the topology and every read outside the frames are shared, and
    each form's parts are the text and order its own hash has always had. The walk's index texts
    (`_INDEX_TEXTS`) live for it alone. Given `recipes`, `{(exact, version): digest}` for each form and recipe,
    still from the one walk."""
    token = _INDEX_TEXTS.set({})
    try:
        return _walk_digests(ctx, forms) if recipes is None else _walk_digests(ctx, forms, recipes, **walk)
    finally:
        _INDEX_TEXTS.reset(token)


def island_inputs_unrecorded(ctx, recorded) -> bool:
    """Whether a solve with the island rows on stamped `recorded` before the stamp held what those rows read
    (`solver.island.fingerprint_part`): everything else it was solved with is unchanged."""
    from services.solver.island import fingerprint_part

    if fingerprint_part(ctx.solver_state["solver_config"], getattr(ctx, "storage_dir", None), ()) is None:
        return False
    return recorded in digest_set_less_island(ctx)[1]


def digest_set_less_island(ctx):
    """`input_digest_set`'s plain form without what the island rows read outside the network and the config."""
    from services.solver.inactive_parts import pypsa_topology

    vouching = vouching_recipes()
    found = _input_digests(ctx, (False,), vouching, island=False)
    known = set(found.values())
    if _has_inactive_generator(ctx):
        known.update(_input_digests(ctx, (False,), vouching, island=False, topology=pypsa_topology).values())
    return found[(False, vouching[0].version)], frozenset(known)


def _walk_digests(ctx, forms, recipes=None, island=True, topology=None):
    """`_input_digests`' walk: `{exact: digest}` under the newest recipe, or, given `recipes`,
    `{(exact, version): digest}`. The network parts are written once; each recipe adds its own config line and
    user time-series tail. ``topology`` replaces the network's own topology step."""
    # PyPSA assigns a slack control while solving. Canonicalise controls on a
    # private copy, retaining user PV/slack choices, rather than mistaking the
    # deterministic PQ→Slack assignment for a parameter edit.
    # Issue 30: while a solve holds this network, hash the inputs it started
    # from, never its own transient changes (the reader's config still counts).
    snapshot = _solve_snapshot(ctx.network)
    n = _network_copy(ctx.network if snapshot is None else snapshot)
    n.determine_network_topology() if topology is None else topology(n)
    for subnet in n.sub_networks.obj:
        subnet.find_bus_controls()
    _canonical_branch_carriers(n)
    parts = {exact: [] for exact in forms}

    def both(text):
        for form in parts.values():
            form.append(text)


    def frame(value, iso=False):
        """A frame as each form writes it: `_plain_frame_json` or `_exact_frame_json`."""
        for exact, form in parts.items():
            form.append(_exact_frame_json(value) if exact else _plain_frame_json(value, iso))

    if True in parts:
        parts[True].extend(['exact-network-input/1', _exact_frame_json(n.snapshots.to_series().to_frame()),
                            _exact_frame_json(n.snapshot_weightings),
                            _exact_frame_json(n.investment_period_weightings)])
    if False in parts:
        # Preserve existing run/chart/cache identities byte-for-byte.
        parts[False].extend([n.snapshots.to_series().to_json(date_format="iso"), n.snapshot_weightings.to_json(),
                             n.investment_period_weightings.to_json()])
    # The goal fields the LP never reads stay out (W3b-R), so a saved goal
    # leaves this fingerprint, and every one computed before it, unchanged.
    # The config line sits here in every recipe's text; `prefix` closes before it, the network parts after it.
    prefix = {exact: form[:] for exact, form in parts.items()}
    for form in parts.values():
        form.clear()
    for component in n.components:
        defaults = component.defaults
        unused = _unused_extra_ports(component)
        columns = [name for name in defaults.index if "Input" in str(defaults.at[name, "status"]) and name in component.static.columns
                   and name not in unused]
        if True in parts:
            parts[True].append(str(component.name))
            parts[True].append(_exact_frame_json(defaults.loc[columns, ['type', 'unit', 'status']]))
        frame(component.static[columns])
        for name in _hashed_series(component, unused):
            frame(component.dynamic[name], iso=True)
    # AS-02: a split storage's custom Store columns (hours, C-rate) change the
    # LP. Appended only when a Store carries them, so the fingerprint of a
    # network without one stays byte-identical.
    from services.solver.split_storage import split_storage_tags
    tags = split_storage_tags(n)
    if tags is not None:
        both("split-storage/1")
        frame(tags)
    # AS-03: the envelope-floor flags and run-hour caps, likewise only when present.
    from services.solver.envelope_floors import GENERATOR_COLUMNS, STORE_COLUMNS, UNIT_COLUMNS, smoothing_units
    for table, cols in ((n.stores, STORE_COLUMNS), (n.generators, GENERATOR_COLUMNS)):
        present = [c for c in cols if c in table.columns]
        if present:
            both("envelope-floors/1")
            frame(table[present])
    # E6-18: the same flag on a StorageUnit, only when one is marked.
    marked = smoothing_units(n)
    if marked:
        both("envelope-floors-units/1")
        frame(n.storage_units.loc[marked, list(UNIT_COLUMNS)])
    # AS-02, template-e2e 02b: the energization schedule in MW, which a solve turns into p_max_pu
    # (`energization.apply_energization`). Not a PyPSA input, so the loop above skips it: a schedule edited or
    # uploaded left the fingerprint as it was. Appended only when the column holds a value.
    from services.adequacy.energization import energization_frame
    schedule = energization_frame(n)
    if schedule is not None and schedule.notna().any().any():
        both("energization/1")
        frame(schedule, iso=True)
    # AS-02, homer-parity 02a: a generator fuel curve's inputs, which the solve staging turns into marginal_cost
    # and stand_by_cost (both already hashed as PyPSA columns). Appended only when present.
    # homer-parity 02b: the O&M per running hour rides in the same block (a lifetime in running hours is the
    # investment case's, `finance_case.owner_assets_digest`).
    from services.fuel_curve import LP_COLUMNS as FUEL_CURVE_COLUMNS
    present = [c for c in FUEL_CURVE_COLUMNS if c in n.generators.columns]
    if present:
        both("fuel-curve/1")
        frame(n.generators[present])
    # TCU 08: a composite asset's investment parts, which the solve staging turns into capital_cost, fom_cost and
    # lifetime (hashed as PyPSA columns). A backstop for a writer that sets a part without re-deriving (the
    # legacy Excel sheet import). Appended only when a part column holds a value.
    from services.asset_schema.schema import CLASS_ATTR, COMPOSITE, part_columns
    for comp_class in COMPOSITE:
        table = getattr(n, CLASS_ATTR[comp_class])
        present = [c for c in part_columns(comp_class) if c in table.columns]
        if present and table[present].notna().any().any():
            both(f"composite-parts/{comp_class}/1")
            frame(table[present])
    # AS-05: the PCS/STATCOM tags and their costs change the LP rows and the
    # objective. Appended only when a Store or Link carries one.
    from services.solver.pcs_statcom import pcs_statcom_tags
    for label, tags in zip(("pcs-statcom-stores/1", "pcs-statcom-links/1"), pcs_statcom_tags(n)):
        if tags is not None:
            both(label)
            frame(tags)
        if tags is not None and label.startswith("pcs-statcom-links"):
            # LOAD-PF-2: the power factors its rows take from the campus file or a default. Only when one is taken.
            from services import load_reactive
            home = getattr(ctx, "storage_dir", None)
            found = [load_reactive.solve_tags(n, k, Path(home) if home else None)
                     for k in tags.index]
            if any(found):
                both("load-pf/1")
                both(json.dumps(found))
            # The Mvar a load states grow with its MW (GK #3323); before, a solve left them. Only where both are there.
            if grown := load_reactive.grown_tags(n, ctx.solver_state.get("solver_config")):
                both("load-growth-mvar/1")
                both(json.dumps(grown))
    # AS-06: the sizing loop's cut tags, likewise only when a Store or Link carries one.
    from services.solver.sizing_cuts import sizing_cuts_tags
    for label, tags in zip(("sizing-cuts-stores/1", "sizing-cuts-links/1"), sizing_cuts_tags(n)):
        if tags is not None:
            both(label)
            frame(tags)
    # DC chain 73: the BESS requirement floors and the Store roles their rows group by, only when a floor is set.
    from services.solver.sizing_cuts import bess_cut_tags
    for label, tags in bess_cut_tags(n):
        both(label)
        frame(tags)
    # DC chain 04: the StorageUnit battery roles and the load-side smoothing schedule change the LP
    # rows (a Store's role does not; the MC stamp reads it). Not PyPSA inputs, so the loop above skips them;
    # appended only when a role or a schedule is set, so a network without either stays byte-identical.
    from services.solver.bess_roles import fingerprint_tags as _bess_role_tags
    for label, tags in _bess_role_tags(n):
        both(label)
        frame(tags, iso=label.startswith("bess-schedule"))
    # BATTERY-RELIEF-2: a battery's stated control at the grid connection, appended only when one is entered.
    from services.adequacy.grid_connection import control_tags
    for label, tags in control_tags(n):
        both(label)
        frame(tags)
    # DC 07 S2: the curtailable load's price, share and duration come from the saved DC
    # spec, outside the network and the config; appended only when curtailment is on.
    from services.solver import dc_curtailment as _dcc
    terms = _dcc.terms_for(getattr(ctx, "storage_dir", None))
    if terms is not None:
        both("dc-curtailment/1")
        both(json.dumps([terms.price, terms.share, terms.max_duration_h]))
    # DC 06: the reserve rows read floors from the saved DC spec, outside the network
    # and the config; appended only when the config has reserve products.
    from services.solver import reserve_products as _rp
    try:
        products = _rp.products_of(ctx.solver_state["solver_config"])
    except ValueError:
        products, invalid = [], True
    else:
        invalid = False
    if products or invalid:
        both("reserve-products/1")
        if invalid:
            both("invalid")
        else:
            floors, strings = _rp.derive_backup(
                n, getattr(ctx, "storage_dir", None),
                _rp.attested_of(ctx.solver_state["solver_config"]))
            both(json.dumps({"inputs": _rp.inputs_digest(products, floors),
                             "strings": sorted(strings)}, sort_keys=True))
    # DC 07: an operational run keys on the capacity run's recorded sizes, so a
    # new plan makes it stale (C7). Appended only for an operational run.
    from services.solver import operational as _op
    digest = _op.sizes_digest(n, ctx.solver_state["solver_config"])
    if digest is not None:
        both("operational-sizes/1")
        both(digest)
    # DC 26: the contingency scenarios' resolved inputs (outaged sets, f, D, the sidecar's critical loads, the
    # common cause rates) live partly outside the network and the config. Appended only when scenarios are set.
    from services.solver import contingency_dispatch as _cd
    part = _cd.fingerprint_part(n, ctx.solver_state["solver_config"], getattr(ctx, "storage_dir", None))
    if part is not None:
        both("contingency-dispatch/1")
        both(part)
    # Microgrid walkthrough issue 04: the island rows read the project's island settings, the applied cuts and the
    # campus frequency, all outside the network and the config. Appended only when the rows are on.
    from services.solver.island import fingerprint_part as _island_part
    part = (_island_part(ctx.solver_state["solver_config"], getattr(ctx, "storage_dir", None), n.snapshots)
            if island else None)
    if part is not None:
        both("island-rows/1")
        both(part)
    # Task 83: the plan takes a process unit out in its planned stops, which are stored beside the network.
    # Appended only when a saved window names a process unit, so a plan from before reads out of date only then.
    from services.adequacy import planned_stops as _stops
    part = _stops.fingerprint_part(n, getattr(ctx, "storage_dir", None))
    if part is not None:
        both("planned-stops/1")
        both(part)
    # Grid audit 01: a run solved before `inactive_parts` kept a switched-off line or transformer in its
    # loops, so its flows and cost may be wrong. The mark makes such a run out of date; appended only when
    # a passive branch is switched off (`active` itself is hashed above).
    if any((~n.static(cls)["active"].astype(bool)).any() for cls in n.passive_branch_components):
        both("inactive-branches/1")
    newest_only = recipes is None
    recipes = INPUT_RECIPES[:1] if newest_only else recipes
    cfg = ctx.solver_state["solver_config"]
    entries = sorted(ctx.user_ts.items())
    # Each recipe judges each entry once, whatever the number of forms.
    kept = {recipe.version: [recipe.ts_kept(n, key, series) for key, series in entries] for recipe in recipes}
    digests = {}
    for exact, middle in parts.items():
        tail = [str(key) + (_exact_frame_json(series.to_frame()) if exact else series.to_json(date_format="iso"))
                for key, series in entries]
        for recipe in recipes:
            text = [*prefix[exact], json.dumps(recipe.config(cfg), sort_keys=True, default=str), *middle,
                    *(line for line, keep in zip(tail, kept[recipe.version]) if keep)]
            digests[(exact, recipe.version)] = hashlib.sha256("\n".join(text).encode()).hexdigest()
    return {exact: digests[(exact, recipes[0].version)] for exact in forms} if newest_only else digests


_SWEEP_LOCK = threading.Lock()


def cost_the_parts_own_problem(n, change) -> str | None:
    """Why a change sets a cost a target's investment parts own (the single edit's rule and words,
    `network_crud.check_parts_own_costs`), naming the target; None when it does not. The sweep (TCU 09) and the
    experiment preflight copy (TCU 11) share it, each refusing with its own kind."""
    from services.asset_schema.derive import number, split_parts
    from services.asset_schema.schema import CLASS_ATTR, COMPOSITE
    from services.network_crud import check_parts_own_costs

    frame = getattr(n, CLASS_ATTR[change.component_class])
    if change.attribute == "capital_cost" and "overnight_cost" in frame.columns:
        for name in change.names:
            if name in frame.index and number(frame.at[name, "overnight_cost"]) is not None:
                return (f"{change.component_class} {name}: its yearly cost comes from its upfront cost, so this change "
                        "would have no effect. Change the upfront cost instead.")
    if change.component_class not in COMPOSITE:
        return None
    for name in change.names:
        if name not in frame.index:
            continue  # the caller's own write refuses an unknown name
        before = frame.loc[name].to_dict()
        _, parts = split_parts(change.component_class, before)
        try:
            check_parts_own_costs(change.component_class, parts, before=before,
                                  submitted={change.attribute: change.value})
        except HTTPException as exc:
            return f"{change.component_class} {name}: {exc.detail}"
    return None


def _refuse_cost_the_parts_own(n, change) -> None:
    """TCU 09: a case that sets a cost a target's investment parts own would build a child identical to the
    baseline, since the bulk write re-derives it; refused before any case exists, in the single edit's words."""
    if problem := cost_the_parts_own_problem(n, change):
        _refuse("invalid_sensitivity_cases", problem)


def run_sensitivity_sweep(baseline_project_id: str, cases: list[dict]) -> dict:
    """Preflight all cases, then persist/enqueue isolated children. No activation."""
    from models.schemas import CreateScenarioRequest
    from services import chat_tools, dirty_state, gridspine_service as gs, project_registry
    from services.safe_names import fold
    if not isinstance(cases, list) or not 1 <= len(cases) <= 4:
        _refuse("invalid_sensitivity_cases", "Provide between 1 and 4 cases per sweep.")
    if any(isinstance(case, dict) and not case.get("new_name") for case in cases):
        # LC-17: a case without a name takes the one its card showed.
        from harness import sweep_card
        with chat_tools._acting() as (db, user):
            base = chat_tools._project_for_edit(db, user, baseline_project_id)
            cases = sweep_card.named(cases, _load_context(base).network)
    from harness.experiment_execution import assert_sweep_admission
    from harness.experiment_reconciliation import checkpoint
    assert_sweep_admission(baseline_project_id, cases)
    try:
        parsed = [SensitivityCase.model_validate(case) for case in cases]
        requests = [CreateScenarioRequest(name=case.new_name, description="Harness sensitivity scenario") for case in parsed]
    except ValidationError:
        _refuse("invalid_sensitivity_cases", "Cases require valid unique names and typed component changes.")
    if len({fold(request.name) for request in requests}) != len(parsed):
        _refuse("invalid_sensitivity_cases", "Scenario names must be unique.")
    if not _SWEEP_LOCK.acquire(blocking=False):
        _refuse("sensitivity_busy", "Another sweep is being prepared; retry later.", 409)
    outcomes = []
    try:
        with chat_tools._acting() as (db, user):
            base = chat_tools._project_for_edit(db, user, baseline_project_id)
            if gs.kind_of(base) != gs.CAPACITY_EXPANSION:
                _refuse("unsupported_sensitivity_project", "This sweep supports network component parameters; use the Planning → dynamics config tools for study refinement.", 409)
            resident = PyPSAService.get_context(project_registry.registry_key(base))
            if resident is None and str(PyPSAService.get_active_context().project_uuid) == str(base.id):
                resident = PyPSAService.get_active_context()
            if resident is not None and (dirty_state.is_dirty(resident) or resident.solver_state.get("status") == "running"):
                _refuse("baseline_not_saved", "Save the baseline and wait for its solve before branching.", 409)
            if _active_job(base) is not None:
                _refuse("baseline_busy", "Wait for the baseline's queued job before branching.", 409)
            base_dir = project_registry.project_dir(base)
            base_files = [base_dir / name for name in ("network.nc", "solver_config.json", "user_ts.json")]
            base_stamps = [_file_stamp(path) for path in base_files]
            base_ctx = _load_context(base)
            # STUDY-GATE-1: the sweep solves forks of this baseline, so an unlocated one is refused like a run.
            from services import site_location
            if refusal := site_location.refusal(base_ctx.network, base_dir):
                raise HTTPException(422, refusal)
            base_fingerprint, base_digests = input_digest_set(base_ctx)
            prepared = []
            # All changes are validated on disposable copies before creating any project.
            for case, request in zip(parsed, requests):
                ctx = PyPSAService.build_context()
                ctx.network = base_ctx.network.copy()
                ctx.org_id = base_ctx.org_id
                ctx.user_ts = copy.deepcopy(base_ctx.user_ts)
                ctx.solver_state["solver_config"] = copy.deepcopy(base_ctx.solver_state["solver_config"])
                with _isolated(ctx):
                    for change in case.changes:
                        if change.attribute not in _ATTRIBUTES[change.component_class]:
                            _refuse("invalid_sensitivity_attribute", "The attribute is outside the supported engineering input allowlist.")
                        boolean = change.attribute.endswith("_extendable")
                        if boolean != isinstance(change.value, bool) or (not boolean and not math.isfinite(change.value)):
                            _refuse("invalid_sensitivity_value", "Use finite numbers for numeric inputs and booleans for extendable flags.")
                        _refuse_cost_the_parts_own(ctx.network, change)
                        chat_tools.bulk_update_components(change.component_class, change.names, {change.attribute: change.value})
                    validation = chat_tools.validate_network()
                    if not validation.get("ok") or validation.get("deferred"):
                        _refuse("sensitivity_preflight_failed", "A sensitivity case fails network validation; no cases were created.", 409)
                expected, expected_digests = input_digest_set(ctx)
                spec = {"baseline_id": str(base.id), "baseline_fingerprint": base_fingerprint, "case": case.model_dump(), "input_fingerprint": expected}
                existing = project_registry.find_project(db, user, case.new_name)
                if existing is not None:
                    # find_project checks org/name uniqueness, not tree ACLs.
                    # Authorize BEFORE reading any existing case's provenance.
                    existing = project_registry.resolve_project(db, user, str(existing.id))
                    old = _read_json(project_registry.project_dir(existing) / SENSITIVITY_CASE_FILE)
                    # A case stored under an older recipe keeps its fingerprints (FP-OLD-1): each is matched
                    # against the inputs it was taken from, under every vouching recipe.
                    old_base, old_input = old.get("baseline_fingerprint"), old.get("input_fingerprint")
                    stored = {**spec,
                              "baseline_fingerprint": old_base if old_base in base_digests else base_fingerprint,
                              "input_fingerprint": old_input if old_input in expected_digests else expected}
                    if existing.parent_project_id != base.id or any(old.get(k) != v for k, v in stored.items()) or matching_input_fingerprint(_load_context(existing), stored["input_fingerprint"]) != stored["input_fingerprint"]:
                        _refuse("sensitivity_name_conflict", "A case name already exists with different inputs; choose a new name.", 409)
                    existing_ctx = PyPSAService.get_context(project_registry.registry_key(existing))
                    if existing_ctx is not None and dirty_state.is_dirty(existing_ctx):
                        _refuse("sensitivity_case_dirty", "An existing sensitivity case has unsaved edits.", 409)
                prepared.append((ctx, request, spec, existing))
            if [_file_stamp(path) for path in base_files] != base_stamps:
                _refuse("baseline_changed", "The saved baseline changed during preparation; retry from its current state.", 409)
            for ctx, request, spec, existing in prepared:
                if chat_tools.chat_session() is not None and chat_tools.chat_session().abort_event.is_set():
                    return {"baseline_project_id": str(base.id), "status": "cancelled", "cases": outcomes}
                result = {"name": request.name, "created": existing is None, "reused": False}
                try:
                    if [_file_stamp(path) for path in base_files] != base_stamps:
                        _refuse("baseline_changed", "The saved baseline changed during preparation; inspect saved cases before retrying.", 409)
                    if existing is None:
                        checkpoint('effect_started')
                        # The fork helper (study harness 14, GK B (57)): the steps this block ran inline.
                        # Called by name so the write-lock verifier follows them.
                        from harness.shipped_fork import create as create_fork, save as save_fork
                        info = create_fork(db, user, base, request.name, request.description)
                        result["project_id"] = str(info.id)
                        existing = project_registry.resolve_project(db, user, str(info.id))
                        checkpoint('child_created', case_project_id=str(existing.id))
                        save_fork(ctx, existing, spec, db=db, user=user)
                        checkpoint('child_saved')
                    result["project_id"] = str(existing.id)
                    saved_ctx = _load_context(existing)
                    from services.dispatch_status import dispatch_status
                    solved = dispatch_status(saved_ctx.network) == "fresh" and getattr(saved_ctx.network, "objective", None) is not None and _active_job(existing) is None
                    if solved:
                        # Four reusable cases must still fit the harness result
                        # cap. Read comparisons separately with evidence tools.
                        result.update(reused=True, status="completed", objective=saved_ctx.network.objective)
                    else:
                        checkpoint('queue_started')
                        job = chat_tools.solve_queue_enqueue(str(existing.id))
                        checkpoint('job_recorded', job_id=job.get('id'))
                        result.update(status="queued", job=job)
                    outcomes.append(result)
                except Exception as exc:
                    result.update(status="failed", error_kind=(exc.detail.get("error_kind", "sensitivity_failed") if isinstance(exc, HTTPException) and isinstance(exc.detail, dict) else "sensitivity_failed"))
                    outcomes.append(result)
                    return {"baseline_project_id": str(base.id), "status": "partial", "cases": outcomes,
                            "note": "Completed preparations remain saved. Inspect failed cases and retry; nothing was deleted."}
            return {"baseline_project_id": str(base.id), "baseline_fingerprint": base_fingerprint, "status": "submitted", "cases": outcomes,
                    "next_tools": ["wait_for_job", "get_study_evidence"],
                    "note": "Baseline and active project are unchanged. After jobs finish, read simulation evidence with compare_to=baseline_project_id. Static parameter changes preserve existing time-series overrides."}
    finally:
        _SWEEP_LOCK.release()


def _network_copy(network):
    """Clone inputs/results without copying or detaching a native solver model."""
    model = getattr(network, "_model", None)
    if model is None:
        return network.copy()
    # deepcopy's memo cuts the model edge on the PRIVATE copy; live model and
    # component→network references are preserved on the original.
    return copy.deepcopy(network, {id(model): None})


def _owning_context(network):
    """The context whose network this is: the active one, or the one a queued
    solve of another project runs in (`solving_context(ctx)`). None for a
    private copy."""
    active = PyPSAService.get_active_context()
    solving = PyPSAService._transient_target(ensure=False)
    return next((c for c in (active, solving) if c is not None and c.network is network), None)


# Issue 30 (SH-06 (b)): a solve changes its network's inputs in place while it
# runs (horizon-scaled capital_cost and fom_cost, the discount_rate/lifetime
# fill, the CO2 adder, VOLL slack, capacity freezes, ...) and reverts them
# before it releases the mutation lock. A reader that does not hold that lock
# (the envelope's settle right after a solve starts) hashed the transients.
# While a solve holds a network, `_network_input_fingerprint` hashes the
# snapshot taken before its first change instead. Sound because every edit
# waits on the mutation lock the solve holds: the only input changes in that
# window are the solve's own. Kept off `network.meta` (it is exported to
# netCDF); keyed by id with a weak reference checked for identity, as
# `periodized_costs._FOM_SCALED` is. Entry: [weakref, snapshot, holders].
_SOLVE_INPUTS: dict[int, list] = {}
_SOLVE_INPUTS_LOCK = threading.Lock()


def _solve_snapshot(network):
    with _SOLVE_INPUTS_LOCK:
        entry = _SOLVE_INPUTS.get(id(network))
        return entry[1] if entry is not None and entry[0]() is network else None


class _SolveInputsHold:
    """What `hold_solve_inputs` returns. Calling it releases the hold
    (idempotent); `refresh()` retakes the snapshot (SP-1)."""

    __slots__ = ("_network", "_key", "_entry", "_outermost", "_released")

    def __init__(self, network=None, key=None, entry=None, outermost=False):
        self._network = network
        self._key = key
        self._entry = entry
        self._outermost = outermost
        self._released = entry is None  # a no-op hold has nothing to release

    def __call__(self) -> None:
        with _SOLVE_INPUTS_LOCK:
            if self._released:
                return
            self._released = True
            entry = self._entry
            entry[2] -= 1
            if entry[2] <= 0 and _SOLVE_INPUTS.get(self._key) is entry:
                del _SOLVE_INPUTS[self._key]

    def refresh(self) -> None:
        """SP-1 (GK B S2/S3/S5): retake the snapshot as the network's inputs
        are now, after the solve's lasting normalisations, so a reader sees
        the inputs the solve started from or the normalised ones, never a mix.
        Only the outermost hold may, while it is still the registered one;
        the copy is complete before one reference swap publishes it."""
        if self._released or not self._outermost:
            return
        snapshot = _network_copy(self._network)  # complete before any reader can see it
        with _SOLVE_INPUTS_LOCK:
            if not self._released and _SOLVE_INPUTS.get(self._key) is self._entry:
                self._entry[1] = snapshot


def hold_solve_inputs(network, lock):
    """Register `network`'s inputs as they are now, before a solve changes
    them; returns a hold: call it to release (idempotent), `.refresh()` to
    retake the snapshot after the solve's lasting normalisations (SP-1).
    Re-entrant: a nested solve on the same network keeps the outermost
    snapshot (its refresh is a no-op), and only the last release drops it.

    Only while the calling thread holds `lock` and, for a project's network,
    `lock` is that project's mutation lock; otherwise nothing is registered
    (a no-op hold), since an edit could then land unseen behind the
    snapshot. A private copy no context owns needs only its own lock held."""
    import weakref

    owner = _owning_context(network)
    is_owned = getattr(lock, "_is_owned", None)
    if not (callable(is_owned) and is_owned()) or (owner is not None and owner.mutation_lock is not lock):
        return _SolveInputsHold()
    key = id(network)
    with _SOLVE_INPUTS_LOCK:
        entry = _SOLVE_INPUTS.get(key)
        if entry is not None and entry[0]() is network:
            entry[2] += 1
            return _SolveInputsHold(network, key, entry)
    snapshot = _network_copy(network)  # complete before any reader can see it
    with _SOLVE_INPUTS_LOCK:
        entry = _SOLVE_INPUTS.get(key)
        if entry is not None and entry[0]() is network:
            entry[2] += 1
            return _SolveInputsHold(network, key, entry)
        entry = [weakref.ref(network), snapshot, 1]
        _SOLVE_INPUTS[key] = entry
    return _SolveInputsHold(network, key, entry, outermost=True)


def _record_solve_inputs(network, config):
    """Called under the existing solve lock, after modelling inputs restore."""
    # When this solve ran (UTC), saved with the project: the Results source-run line names it
    # (control-strategy walkthrough 06). Stamped first, so a fingerprint failure after it (the caller then
    # drops both fingerprints) never leaves the previous solve's time on this new dispatch.
    network.meta["assistant_solve_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    # A queued solve of another project runs in `solving_context(ctx)`: its
    # own uploaded series (user_ts) belong in the fingerprint, as every later
    # read hydrates them from disk (LC-18).
    owner = _owning_context(network)
    if owner is not None:
        ctx = copy.copy(owner)
        ctx.solver_state = {**owner.solver_state, "solver_config": config}
    else:
        ctx = PyPSAService.build_context()
        ctx.network = network
        ctx.solver_state["solver_config"] = config
    from services.adequacy import planned_stops

    with planned_stops.as_read(network), one_input_walk():  # issue 225: the two reads, and nothing between them
        plain_digest = _network_input_fingerprint(ctx)
        exact_digest = _network_input_fingerprint(ctx, exact=True)
    network.meta.pop("assistant_edit_kept_run", None)  # this solve's dispatch matches its inputs again
    network.meta["assistant_solve_input_fingerprint"] = plain_digest
    network.meta["assistant_solve_exact_input_fingerprint"] = exact_digest
    from services.solver import cut_origin, solve_rules

    solve_rules.record(network, config)
    cut_origin.record(network, config, ctx)
