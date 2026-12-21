"""
The chain feedback driver's round log and stage records (DC 32; GK B (110) F1-F4, GK A (64) F11).

The log sits in the study chain's own project-meta entry (``study_chain["feedback"]``), so it is carried on
save as the records are. ``start`` makes a run the current one; ``save_round`` writes one finished round, in
one locked write, as the round's row in the log plus, when the round's plan settled, the planning stage record
(artefact ``feedback#<run>/r<k>``, ``constraints_out`` = every cut, firm floor and derate the round's plan held,
each with its source). An unsettled plan writes no record, so the planning record shown stays the earlier one;
a settled one stales the downstream records by the record's own rule, as any planning run does (GK B Q1, Q2);
``finish`` sets the run's final status. Each write runs only while its run is the current, running one: a run
started later takes over, and the earlier run's late writes are refused (``FeedbackSuperseded``) and write
nothing.

WHICH RECORDS. Only planning: the loop's plan IS the planning stage's result, judged with feedback. The RAM
and dispatch checks run on the round's trial capacities, so they stay in the log and never become those stages'
records: the RAM record feeds ``ram_exchange`` (the frontier and coupling loops' floor, and the studies'
staleness, ``study_state._ram_record_changed``), and a dispatch record offers the project's results workbook,
which the loop's private solves did not write.

What the log never reads is ``done``: a run is ``running`` until it ends ``converged``, ``not_converged``,
``failed`` or ``stopped`` (``interrupted`` is the durable task's, when a worker dies, PR2).
"""

from __future__ import annotations

import datetime as _dt
import json
from collections.abc import Mapping
from typing import Any

from services import project_meta, study_chain
from services.adequacy.sizing_loop import CUT_DIRECTIONS
from services.study_chain import record as R

LOG_KEY = "feedback"
RUNNING = "running"
#: The driver's statuses as the log words them (``aborted`` reads ``stopped``).
FINAL = {
    "converged": "converged",
    "not_converged": "not_converged",
    "failed": "failed",
    "aborted": "stopped",
}
LOG_STATUSES = (RUNNING, *FINAL.values(), "interrupted")
ARTEFACT_PREFIX = "feedback#"


class FeedbackSuperseded(study_chain.StudyChainStoreError):
    """A write from a run that is no longer the current, running one."""


def _now() -> str:
    return _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds")


def artefact_id(run_id: str, k: int) -> str:
    return f"{ARTEFACT_PREFIX}{run_id}/r{k}"


def read(project_dir) -> dict | None:
    """The current run's log as stored, or None."""
    stored = project_meta.read_key(project_dir, study_chain.META_KEY)
    log = stored.get(LOG_KEY) if isinstance(stored, Mapping) else None
    return dict(log) if isinstance(log, Mapping) else None


def _log_of(stored) -> dict | None:
    log = stored.get(LOG_KEY) if isinstance(stored, Mapping) else None
    return dict(log) if isinstance(log, Mapping) else None


def _current(stored, run_id: str) -> dict:
    log = _log_of(stored)
    if log is None or log.get("run_id") != run_id:
        raise FeedbackSuperseded(
            f"feedback run {run_id} is no longer the current run; nothing written"
        )
    if log.get("status") != RUNNING:
        raise FeedbackSuperseded(
            f"feedback run {run_id} has ended ({log.get('status')}); nothing written"
        )
    return log


def _base(stored) -> dict:
    _, _, problem = study_chain._parse(stored)
    if problem:
        raise study_chain.StudyChainStoreError(f"{problem}; not overwritten")
    return (
        dict(stored)
        if stored is not None
        else {"schema_version": R.SCHEMA_VERSION, "records": {}}
    )


def start(
    project_dir, run_id: str, *, settings: Mapping | None = None, now: str | None = None
) -> dict:
    """Make ``run_id`` the current run, with no rounds. A run already current is superseded."""
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("a feedback run needs its id")
    log = {
        "run_id": run_id,
        "status": RUNNING,
        "started_at": now or _now(),
        "rounds": [],
        "settings": dict(settings or {}),
    }

    def change(stored: Any) -> dict:
        return {**_base(stored), LOG_KEY: log}

    project_meta.update_key(project_dir, study_chain.META_KEY, change)
    return log


def constraints_out(row: Mapping, run_id: str) -> list[dict]:
    """The planning record's rows for round ``row``: what its plan held, each with its source."""
    held = row.get("held") or {}
    run = artefact_id(run_id, row["round"])
    rows = [
        {
            "key": key,
            "direction": CUT_DIRECTIONS[key],
            "value": float(c["value"]),
            "source": c.get("source") or "no source given",
            "run": run,
        }
        for key, c in sorted((held.get("cuts") or {}).items())
    ]
    firm = held.get("firm")
    if firm:
        f = {
            "key": R.FIRM_FLOOR,
            "direction": R.FIRM_FLOOR_DIRECTION,
            "value": float(firm["value"]),
            "source": firm.get("source") or "no source given",
            "run": run,
        }
        if firm.get("k") is not None:
            f["k"] = firm["k"]
        rows.append(f)
    rows += [
        {
            "key": R.DERATE,
            "direction": R.DERATE,
            "target": target,
            "value": float(d["value"]),
            "source": d.get("source") or "no source given",
            "run": run,
        }
        for target, d in sorted((held.get("derates") or {}).items())
    ]
    return rows


def _json(row: Mapping) -> dict:
    """The row as the log keeps it: plain JSON (a value JSON cannot hold is kept as its text)."""
    return json.loads(json.dumps(row, default=str, allow_nan=False))


def save_round(
    project_dir, run_id: str, row: Mapping, *, network_fingerprint: str | None
) -> dict | None:
    """Write one finished round, while ``run_id`` is current: its log row and, when its plan settled, its
    planning record, together in one locked write. An unsettled plan writes no record, so planning never
    reads done on it and the stored record is left as it was (GK B Q2). Returns the record written, or None."""
    k = int(row["round"])
    logged = {**_json(row), "record": None}

    def guard(stored):
        log = _current(stored, run_id)
        done = [r.get("round") for r in log.get("rounds") or []]
        if k in done:
            raise FeedbackSuperseded(
                f"round {k} of feedback run {run_id} is already written; nothing written"
            )
        return log

    def logged_with(log) -> dict:
        return {**log, "rounds": [*(log.get("rounds") or []), logged]}

    plan = row.get("plan") or {}
    if not plan.get("settled"):

        def change(stored: Any) -> dict:
            return {**_base(stored), LOG_KEY: logged_with(guard(stored))}

        project_meta.update_key(project_dir, study_chain.META_KEY, change)
        return None

    def also(stored, out):
        logged["record"] = R.record_fingerprint(out["records"]["planning"])
        return {LOG_KEY: logged_with(_current(stored, run_id))}

    return study_chain.record_stage(
        project_dir,
        "planning",
        network_fingerprint=network_fingerprint,
        artefacts=[
            {
                "kind": "run",
                "id": artefact_id(run_id, k),
                "label": f"chain feedback round {k}: {plan.get('status')}",
            }
        ],
        constraints_out=constraints_out(row, run_id),
        guard=guard,
        also=also,
    )


def finish(
    project_dir, run_id: str, status: str, verdict: str, *, now: str | None = None
) -> dict:
    """End the current run with the driver's ``status`` (``aborted`` reads ``stopped``)."""
    if status not in FINAL:
        raise ValueError(f"a feedback run ends {', '.join(FINAL)}, not {status}")
    out: dict = {}

    def change(stored: Any) -> dict:
        base = _base(stored)
        log = _current(stored, run_id)
        out.update(log, status=FINAL[status], verdict=verdict, ended_at=now or _now())
        return {**base, LOG_KEY: dict(out)}

    project_meta.update_key(project_dir, study_chain.META_KEY, change)
    return out


def run_and_persist(
    project_dir,
    run_id: str,
    driver,
    *,
    network_fingerprint: str | None,
    settings: Mapping | None = None,
) -> dict:
    """``driver(on_round)`` runs the loop (``feedback.run_feedback`` with its callables bound); every finished
    round is saved as it finishes and the run ends with its status. A raise ends the log ``failed`` with the
    error named, finished rounds kept, and is raised again."""
    start(project_dir, run_id, settings=settings)
    try:
        out = driver(
            lambda row: save_round(
                project_dir, run_id, row, network_fingerprint=network_fingerprint
            )
        )
    except BaseException as exc:
        try:
            finish(
                project_dir, run_id, "failed", f"failed: {type(exc).__name__}: {exc}"
            )
        except study_chain.StudyChainStoreError:
            pass  # superseded or unreadable: the later run's log is left as it is
        raise
    try:
        finish(project_dir, run_id, out["status"], out["verdict"])
    except FeedbackSuperseded:
        pass  # a later run took over; its log is left as it is
    return out
