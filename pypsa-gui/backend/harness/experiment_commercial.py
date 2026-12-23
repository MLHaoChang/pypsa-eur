"""
Live-voice 24 PR-B: the commercial experiment adapter.

A commercial plan of one case with one `commercial.sensitivity.<driver>` change
(`experiments.commercial_step`) advances through ONE investment-case sensitivity
step: `run_investment_sensitivity_step` (always carded, PR-A), then the bounded
`wait_for_job`. Its ledger sits where a network case's does
(`experiment_execution/<id>.json`) and follows the same rules: the plan reserves
it first, every attempt is recorded before its handler runs, an interrupted or
repeated submission is never replayed, and cancel stops advancement, not its job.

A case reads `completed` only when its queue job completed AND its run evidence
(kind `ic_sensitivity_step`) is intact and carries the exact step, basis, saved
input fingerprint and base assumptions hash the preflight froze (GK B (109) C8).
"""

from __future__ import annotations

import copy
import json
import math
import re
import uuid

from harness import experiment_execution as engine
from harness.durable import network_guard
from services import experiments as ex

TOOL = "run_investment_sensitivity_step"
EVIDENCE_KIND = "ic_sensitivity_step"
_RUN_ID = re.compile(r"ics-[0-9a-f]{24}")
_JOB_STATUSES = (
    None,
    "queued",
    "running",
    "completed",
    "failed",
    "aborted",
    "interrupted",
)


def _submission(ledger):
    driver, _, side = ledger["key"].partition(":")
    return {"driver": driver, "side": side}


def _new(record):
    return {
        "version": 1,
        "adapter": ex.COMMERCIAL_STEP_ADAPTER,
        "experiment_id": record["experiment_id"],
        "project_id": record["project_id"],
        "owner_id": record["owner_id"],
        "plan_sha256": record["plan_sha256"],
        "preflight_sha256": ex._digest(record["preflight"]),
        "key": ex.commercial_key(record["cases"]),
        "status": "ready",
        "cancelled": False,
        "started_at": engine._clock(),
        "attempts": [],
        "job_id": None,
        "job_status": None,
        "run_id": None,
        "evidence_sha256": None,
        "npv": None,
        "irr": None,
        "currency": None,
        "last_error": None,
    }


def _finite(value):
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _validate(record, data):
    try:
        if (
            set(data) - {"irr_note"} != set(_new(record))
            or not isinstance(data.get("irr_note", ""), str)
            or type(data["version"]) is not int
            or data["version"] != 1
            or data["adapter"] != ex.COMMERCIAL_STEP_ADAPTER
            or any(
                data[k] != record[k]
                for k in ("experiment_id", "project_id", "owner_id", "plan_sha256")
            )
            or data["preflight_sha256"] != ex._digest(record["preflight"])
            or data["key"] != ex.commercial_key(record["cases"])
            or data["status"] not in engine._STATES
            or type(data["cancelled"]) is not bool
            or not _finite(data["started_at"])
            or not isinstance(data["attempts"], list)
            or len(data["attempts"]) > record["limits"]["max_tool_attempts"]
            or data["job_status"] not in _JOB_STATUSES
            or (data["job_id"] is not None and not ex._valid_id(data["job_id"]))
            or (
                data["run_id"] is not None
                and (
                    not isinstance(data["run_id"], str)
                    or not _RUN_ID.fullmatch(data["run_id"])
                )
            )
            or (
                data["evidence_sha256"] is not None
                and (
                    not isinstance(data["evidence_sha256"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", data["evidence_sha256"])
                )
            )
            or any(data[k] is not None and not _finite(data[k]) for k in ("npv", "irr"))
            or (
                data["currency"] is not None
                and (
                    not isinstance(data["currency"], str) or len(data["currency"]) > 16
                )
            )
            or (
                data["last_error"] is not None
                and (
                    not isinstance(data["last_error"], str)
                    or len(data["last_error"]) > 100
                )
            )
        ):
            raise ValueError()
        ids = set()
        for attempt in data["attempts"]:
            if (
                set(attempt) != {"id", "tool", "status", "started_at"}
                or not re.fullmatch(r"[0-9a-f]{32}", attempt["id"])
                or attempt["id"] in ids
                or attempt["tool"] not in (TOOL, "wait_for_job")
                or attempt["status"] not in ("reserved", "returned", "uncertain")
                or not _finite(attempt["started_at"])
            ):
                raise ValueError()
            ids.add(attempt["id"])
        submissions = [a for a in data["attempts"] if a["tool"] == TOOL]
        if len(submissions) > 1 or (
            data["status"] not in ("ready", "budget_stopped") and not submissions
        ):
            raise ValueError()
        if (data["job_id"] or data["run_id"]) and not (
            data["job_id"] and data["run_id"] and submissions
        ):
            raise ValueError()
        if data["status"] == "completed" and (
            data["job_status"] != "completed"
            or not data["run_id"]
            or not data["evidence_sha256"]
            or data["npv"] is None
        ):
            raise ValueError()
        if data["status"] == "ready" and data["attempts"]:
            raise ValueError()
    except (KeyError, ValueError, TypeError, AttributeError, ex.HTTPException):
        ex._refuse(
            "experiment_checkpoint_unreadable",
            "Execution state is invalid; no operation was replayed.",
        )
    return data


def _read(root, record):
    path = engine._path(root, record["experiment_id"])
    if not path.exists() and not path.is_symlink():
        if record.get("operations"):
            ex._refuse(
                "experiment_checkpoint_unreadable",
                "The reserved execution ledger is missing; no replacement was created.",
            )
        return None
    if not record.get("operations"):
        ex._refuse(
            "experiment_checkpoint_unreadable",
            "The execution ledger has no matching plan reservation.",
        )
    return _validate(record, ex._read_json(path))


def _save(root, record, ledger):
    ex._save(engine._path(root, record["experiment_id"]), ledger)


def _evidence_mismatch(record, data, root, manifest):
    """Why the step's run evidence cannot complete the case, or None (C8)."""
    from services import ic_sensitivity, run_evidence
    from services.finance import sensitivity as S

    preflight = record["preflight"]
    key = data["key"]
    if (
        not isinstance(manifest, dict)
        or manifest.get("status") != "completed"
        or manifest.get("kind") != EVIDENCE_KIND
        or manifest.get("run_id") != data["run_id"]
        or manifest.get("job_id") != data["run_id"]
        or manifest.get("mode") != key
        or manifest.get("actor_id") != record["owner_id"]
        or not run_evidence._evidence_available(root, manifest)
    ):
        return "experiment_evidence_unavailable"
    blob, reason = run_evidence._section_state(root, manifest, "step")
    step = json.loads(blob) if blob is not None and reason is None else None
    driver, side = S.split_key(key)
    npv = ((manifest.get("metrics") or {}).get("npv") or {}).get("value")
    if (
        not isinstance(step, dict)
        or manifest.get("fingerprint") != preflight["input_fingerprint"]
        or step.get("key") != key
        or step.get("driver") != driver.key
        or step.get("side") != side
        or step.get("step") != S.signed_step(key)
        or step.get("basis") != ic_sensitivity.STEP_BASIS
        or step.get("base_case") is not False
        or step.get("base_assumptions_hash")
        != preflight["baseline"]["assumptions_hash"]
        or step.get("input_fingerprint") != preflight["input_fingerprint"]
        or not _finite(npv)
    ):
        return "experiment_evidence_mismatch"
    return None


def _job_run_id(job_id):
    """The run id the queued job itself carries (its spec's `chat_step`), or None when the queue no longer
    holds the job in memory (a restart keeps only its public row)."""
    from contextlib import nullcontext

    from services.solve_queue import solve_queue

    with getattr(solve_queue, "_lock", None) or nullcontext():
        job = (getattr(solve_queue, "_jobs", None) or {}).get(uuid.UUID(job_id))
        spec = getattr(job, "solver_config_json", None) if job is not None else None
    if job is None:
        return None
    step = (json.loads(spec) if isinstance(spec, str) else {}).get("chat_step")
    return step.get("run_id") if isinstance(step, dict) else ""


def _claimed_elsewhere(root, record, data):
    """Whether another ledger in this project's store records the same job or run (P5)."""
    directory = engine._path(root, record["experiment_id"]).parent
    for path in directory.glob("*.json"):
        if path.stem == record["experiment_id"] or path.is_symlink():
            continue
        try:
            other = ex._read_json(path)
        except (OSError, ValueError, ex.HTTPException):
            continue
        if isinstance(other, dict) and (
            other.get("job_id") == data["job_id"]
            or other.get("run_id") == data["run_id"]
        ):
            return True
    return False


def _observe(record, ledger):
    """Read authoritative state; a submitted receipt never proves completion."""
    from routers.solve_queue import _visible_job_or_404
    from services import chat_tools, project_registry, run_evidence

    data = copy.deepcopy(ledger)
    if not data["job_id"]:
        if data["status"] == "submitting":
            data["status"] = "uncertain"
        return data
    try:
        with chat_tools._acting() as (db, user):
            base = project_registry.resolve_project(db, user, record["project_id"])
            job = _visible_job_or_404(db, user, data["job_id"])
            # P5: this ledger's own job (its id, kind and the baseline project), carrying this ledger's run.
            if (
                str(job.get("id")) != data["job_id"]
                or job.get("kind") != "ic_sensitivity"
                or job.get("project_key") != project_registry.registry_key(base)
                or _job_run_id(data["job_id"]) not in (None, data["run_id"])
            ):
                raise ValueError()
            root = project_registry.project_dir(base)
        if _claimed_elsewhere(root, record, data):
            raise ValueError()
        data["job_status"] = job["status"]
        if job["status"] in ("queued", "running"):
            data.update(
                status="submitted" if job["status"] == "queued" else "running",
                last_error=None,
            )
            return data
        if job["status"] != "completed":
            # An aborted, stale or failed step keeps no values (its row has none either).
            data.update(
                status="failed",
                last_error="experiment_job_not_completed",
                npv=None,
                irr=None,
                currency=None,
            )
            return data
        manifest = run_evidence._load_run(root, record["project_id"], data["run_id"])
        reason = _evidence_mismatch(record, data, root, manifest)
        if reason:
            data.update(status="unavailable", last_error=reason)
            return data
        digest = ex._digest(manifest)
        if data["evidence_sha256"] and data["evidence_sha256"] != digest:
            data.update(status="unavailable", last_error="experiment_evidence_changed")
            return data
        metrics = manifest.get("metrics") or {}
        irr = (metrics.get("irr") or {}).get("value")
        currency = metrics["npv"].get("unit")
        data.update(
            status="completed",
            evidence_sha256=digest,
            npv=metrics["npv"]["value"],
            irr=irr if _finite(irr) else None,
            currency=currency
            if isinstance(currency, str) and len(currency) <= 16
            else None,
            last_error=None,
        )
        # The step's warning on an IRR that hangs on its early income (`ic_sensitivity.run_queued`).
        for text in manifest.get("warnings") or []:
            if str(text).startswith("IRR: "):
                data["irr_note"] = str(text)[len("IRR: ") :]
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        OSError,
        ex.HTTPException,
    ):
        data.update(status="unavailable", last_error="experiment_source_unavailable")
    return data


def _view(record, data):
    job_status = data["job_status"]
    executed = (
        True
        if job_status in ("running", "completed", "failed")
        else None
        if job_status in ("interrupted", "aborted")
        or data["status"] in ("submitting", "uncertain", "unavailable")
        else False
    )
    out = {
        k: data[k]
        for k in (
            "experiment_id",
            "project_id",
            "job_id",
            "job_status",
            "run_id",
            "evidence_sha256",
            "status",
            "cancelled",
            "last_error",
            "key",
        )
    }
    out.update(
        case_project_id=None,
        adapter=ex.COMMERCIAL_STEP_ADAPTER,
        executed=executed,
        execution_available=True,
        result_available=data["status"] == "completed",
        attempts_used=len(data["attempts"]),
        case_effects_reserved=any(a["tool"] == TOOL for a in data["attempts"]),
        note="Execute next_call through ordinary harness admission; the step shows its own confirmation card. "
        "Cancel stops advancement, not its job. The NPV and IRR are this step's absolute values, "
        "never the base case's.",
    )
    if data["status"] == "completed":
        out.update(
            npv=data["npv"],
            irr=data["irr"],
            **{k: data[k] for k in ("irr_note",) if k in data},
            currency=data["currency"],
            evidence_kind=EVIDENCE_KIND,
            metric_basis="absolute",
            evidence_tools={
                "get_run_evidence": {"run_id": data["run_id"]},
                "export_run_evidence": {"run_id": data["run_id"]},
            },
        )
    if not data["cancelled"] and engine._budget(record, data):
        if data["status"] == "ready":
            out["next_call"] = {"tool": TOOL, "args": _submission(data)}
        elif data["status"] in ("submitted", "running"):
            remaining = record["limits"]["max_elapsed_seconds"] - (
                engine._clock() - data["started_at"]
            )
            out["next_call"] = {
                "tool": "wait_for_job",
                "args": {
                    "job_id": data["job_id"],
                    "timeout_seconds": min(20, max(0, remaining)),
                },
            }
    return out


def describe(root, record):
    ledger = _read(root, record)
    return None if ledger is None else _view(record, _observe(record, ledger))


def advance(root, record, session):
    """Arm the one step (plan reference first, then the ledger) or read the armed one again."""
    ledger = _read(root, record)
    # Before the step is submitted, every advance re-reads the preflight (GK B (111) P8); once it is
    # submitted the running step itself keeps the panel's guards busy, so only its receipt is read.
    if (ledger is None or ledger["status"] == "ready") and (
        record.get("version") != 2
        or ex._public_preflight(record).get("status") != "validated"
    ):
        ex._refuse(
            "experiment_preflight_required",
            "Prepare the unchanged saved project and its current investment case before advancing.",
        )
    if ledger is None:
        ledger = _new(record)
        record["operations"] = [
            {
                "kind": ex.COMMERCIAL_STEP_ADAPTER,
                "version": 1,
                "preflight_sha256": ex._digest(record["preflight"]),
            }
        ]
        ex._save(root / "experiments" / (record["experiment_id"] + ".json"), record)
        _save(root, record, ledger)
    session.experiment_id = record["experiment_id"]
    session.experiment_project_id = record["project_id"]
    return _view(record, _observe(record, ledger))


def refresh(root, record):
    ledger = _read(root, record)
    if ledger is None:
        ex._refuse(
            "experiment_not_armed",
            "Use advance_experiment before observing case execution.",
        )
    ledger = _observe(record, ledger)
    _save(root, record, ledger)
    return _view(record, ledger)


def cancel(root, record):
    ledger = _read(root, record)
    if ledger is None:
        ex._refuse(
            "experiment_not_armed", "This experiment has no advancement to cancel."
        )
    ledger["cancelled"] = True
    _save(root, record, ledger)
    return _view(record, _observe(record, ledger))


def invoke(session, record, tool, args, handler):
    """The step and its wait, from a chat bound to a commercial experiment. A sweep, or a wait for
    another job, stays ordinary."""
    eid = record["experiment_id"]
    if tool == "wait_for_job":
        with network_guard():
            root, record = engine._load(eid)
            with ex._LOCK, ex._transaction(root):
                ledger = _read(root, record)
                tracked = ledger is not None and args.get("job_id") == ledger["job_id"]
        if not tracked:
            return engine._ordinary(session, args, handler)
    elif tool != TOOL:
        return engine._ordinary(session, args, handler)
    return _invoke(session, eid, tool, args, handler)


def _invoke(session, eid, tool, args, handler):
    with network_guard():
        root, record = engine._load(eid)
        if record["project_id"] != session.experiment_project_id:
            ex._refuse(
                "experiment_context_changed",
                "The experiment's project binding changed.",
            )
        with ex._LOCK, ex._transaction(root):
            ledger = _read(root, record)
            if ledger is None:
                ex._refuse(
                    "experiment_checkpoint_unreadable",
                    "The armed execution checkpoint is missing.",
                )
            if tool == "wait_for_job" and args.get("job_id") != ledger["job_id"]:
                ex._refuse(
                    "experiment_context_changed",
                    "The tracked job changed before its wait.",
                )
            if tool == TOOL and ex._digest(args) != ex._digest(_submission(ledger)):
                ex._refuse(
                    "experiment_call_mismatch", "Use the exact returned case arguments."
                )
            if not engine._budget(record, ledger):
                ex._refuse(
                    "experiment_budget_exhausted",
                    "The advancement attempt/time cap was reached. Read receipts or cancel; existing jobs are not aborted.",
                )
            if ledger["cancelled"] or (tool == TOOL and ledger["status"] != "ready"):
                ex._refuse(
                    "experiment_effect_already_reserved",
                    "This case cannot be submitted again; inspect its existing receipt.",
                )
            if tool == TOOL and not ex.commercial_current(record):
                ex._refuse(
                    "experiment_context_changed",
                    "The saved project or its investment case changed after preflight.",
                )
            timeout = args.get("timeout_seconds", 20)
            if tool == "wait_for_job" and (
                ledger["status"] not in ("submitted", "running")
                or not _finite(timeout)
                or not 0
                <= timeout
                <= min(
                    25,
                    record["limits"]["max_elapsed_seconds"]
                    - (engine._clock() - ledger["started_at"]),
                )
            ):
                ex._refuse(
                    "experiment_wait_unavailable",
                    "Wait only for the submitted case within its remaining time cap.",
                )
            attempt = {
                "id": uuid.uuid4().hex,
                "tool": tool,
                "status": "reserved",
                "started_at": engine._clock(),
            }
            ledger["attempts"].append(attempt)
            if tool == TOOL:
                ledger["status"] = "submitting"
            _save(root, record, ledger)
    # No network lock is held across the queue call or a job wait.
    try:
        result = handler(**args)
    except BaseException:
        with ex._LOCK, ex._transaction(root):
            ledger = _read(root, record)
            next(a for a in ledger["attempts"] if a["id"] == attempt["id"])[
                "status"
            ] = "uncertain"
            if tool == TOOL:
                ledger.update(
                    status="uncertain", last_error="experiment_submission_unconfirmed"
                )
            _save(root, record, ledger)
        raise
    with ex._LOCK, ex._transaction(root):
        ledger = _read(root, record)
        next(a for a in ledger["attempts"] if a["id"] == attempt["id"])["status"] = (
            "returned"
        )
        if tool == TOOL:
            ledger.update(
                status="uncertain", last_error="experiment_submission_unconfirmed"
            )
            job_id = result.get("job_id") if isinstance(result, dict) else None
            run_id = result.get("run_id") if isinstance(result, dict) else None
            if (
                isinstance(result, dict)
                and result.get("status") == "queued"
                and ex._valid_id(job_id)
                and isinstance(run_id, str)
                and _RUN_ID.fullmatch(run_id)
            ):
                ledger.update(
                    job_id=job_id, run_id=run_id, status="submitted", last_error=None
                )
        _save(root, record, ledger)
    return result


def comparison_case(root, record, out):
    """(out, basis) for one commercial case of a comparison: its observed receipt, with the step's
    values only when it completed on intact evidence. Writes nothing."""
    basis = None
    try:
        ledger = _read(root, record)
        if ledger is not None:
            data = _observe(record, ledger)
            view = _view(record, data)
            out.update(
                {
                    k: view[k]
                    for k in (
                        "status",
                        "case_project_id",
                        "job_id",
                        "run_id",
                        "evidence_sha256",
                        "cancelled",
                        "last_error",
                        "case_effects_reserved",
                    )
                }
            )
            if data["status"] == "completed":
                out.update(
                    result_available=True,
                    key=data["key"],
                    npv=data["npv"],
                    irr=data["irr"],
                    currency=data["currency"],
                    **{k: data[k] for k in ("irr_note",) if k in data},
                )
                basis = {
                    "evidence_kind": EVIDENCE_KIND,
                    "metric_basis": "absolute",
                    "currency": data["currency"],
                }
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, ex.HTTPException):
        out.update(
            status="unavailable",
            result_available=False,
            last_error="experiment_source_unavailable",
        )
        for key in ("key", "npv", "irr", "irr_note", "currency"):
            out.pop(key, None)
    return out, basis


def deltas(case, base):
    """Case minus baseline_case for the step's NPV (and IRR when both have one), or None when a delta is not
    finite. delta_pct is relative to |baseline|, and null for a zero or vanishing baseline."""
    out = {}
    for metric, unit in (("npv", case.get("currency")), ("irr", "fraction")):
        a, b = case.get(metric), base.get(metric)
        if a is None or b is None:
            continue
        delta = a - b
        if not math.isfinite(delta):
            return None
        # Against |baseline|, so a gain on a negative NPV reads positive; null when it would not be finite.
        pct = delta / abs(b) * 100 if b else None
        if pct is not None and not math.isfinite(pct):
            pct = None
        out[metric] = dict(
            case=dict(value=a, unit=unit),
            baseline_case=dict(value=b, unit=unit),
            delta=dict(value=delta, unit=unit),
            delta_pct=pct,
        )
    return out
