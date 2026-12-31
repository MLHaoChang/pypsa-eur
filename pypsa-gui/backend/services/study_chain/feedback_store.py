"""
The chain feedback driver's round log and stage records (DC 32; GK B (110) F1-F4, GK A (64) F11).

The log sits in the study chain's own project-meta entry (``study_chain["feedback"]``), so it is carried on
save as the records are. ``start`` makes a run the current one; ``save_round`` writes one finished round's row
to the log; ``finish`` sets the run's final status and, for a converged run only, writes its last round as the
planning stage record in the same locked write (artefact ``feedback#<run>/r<k>``, ``constraints_out`` = every
cut, firm floor and derate that plan held, each with its source; GK A G3, GK B Q1/Q2). A run that ends any
other way leaves the planning record exactly as it was before it. Each write runs only while its run is the
current, running one: a run started later takes over, and the earlier run's late writes are refused
(``FeedbackSuperseded``) and write nothing.

WHICH RECORDS. Only planning: the loop's plan IS the planning stage's result, judged with feedback. The RAM
and dispatch checks run on the round's trial capacities, so they stay in the log and never become those stages'
records: the RAM record feeds ``ram_exchange`` (the frontier and coupling loops' floor, and the studies'
staleness, ``study_state._ram_record_changed``), and a dispatch record offers the project's results workbook,
which the loop's private solves did not write.

What the log never reads is ``done``: a run is ``running`` until it ends ``converged``, ``not_converged``,
``failed`` or ``stopped``, or one of the durable task's own ends (PR2, ``feedback_run``): ``budget_ended`` (the
wall-clock budget ran out), ``inputs_changed`` (the project changed during the run; its rounds are from the
inputs at start), ``inputs_unverified`` (the project's inputs could not be read to compare) and ``interrupted``
(its worker is gone). None of those is converged, so each leaves the planning record as it was (GK B (112) a).

THE LEASE (PR2; GK B (112) K1). ``begin_attempt``, ``save_round``, ``finish`` and ``renew`` take
``lease(log)``, called on the log inside the same locked change before anything is written; it raises ``FeedbackSuperseded`` when the run's
worker no longer holds it, and nothing is written.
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
#: The one stage this run records.
STAGE = "planning"
RUNNING = "running"
#: The driver's statuses as the log words them (``aborted`` reads ``stopped``).
FINAL = {
    "converged": "converged",
    "not_converged": "not_converged",
    "failed": "failed",
    "aborted": "stopped",
    "budget_ended": "budget_ended",
    "inputs_changed": "inputs_changed",
    "inputs_unverified": "inputs_unverified",
}
INTERRUPTED = "interrupted"
LOG_STATUSES = (RUNNING, *FINAL.values(), INTERRUPTED)
ARTEFACT_PREFIX = "feedback#"
#: How often a round or an end is tried while another writer holds the metadata lock (up to 5 s each).
WRITE_TRIES = 3


class FeedbackSuperseded(study_chain.StudyChainStoreError):
    """A write from a run that is no longer the current, running one."""


class FeedbackHeld(study_chain.StudyChainStoreError):
    """The stored log is another run's that may still move: a new run does not replace it."""


class PlanningChanged(FeedbackSuperseded):
    """The planning record is no longer the one the run started from (another writer replaced it)."""


SUPERSEDED_NOTE = "; superseded: the planning record changed during the run, so this plan was not written"


def _planning_of(stored) -> str | None:
    """The fingerprint of the stored planning record, or None when there is none."""
    records = stored.get("records") if isinstance(stored, Mapping) else None
    rec = records.get(STAGE) if isinstance(records, Mapping) else None
    return R.record_fingerprint(rec) if isinstance(rec, Mapping) else None


def _now() -> str:
    return _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds")


def artefact_id(run_id: str, k: int) -> str:
    return f"{ARTEFACT_PREFIX}{run_id}/r{k}"


def read(project_dir) -> dict | None:
    """The current run's log as stored, or None; a part no run of ours writes is left out (``_clean``)."""
    return _log_of(project_meta.read_key(project_dir, study_chain.META_KEY))


def _log_of(stored) -> dict | None:
    log = stored.get(LOG_KEY) if isinstance(stored, Mapping) else None
    return _clean(log) if isinstance(log, Mapping) else None


def _plain(value) -> bool:
    try:
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
    except (TypeError, ValueError, RecursionError):  # half a surrogate pair included
        return False
    return True


def _clean(log: Mapping) -> dict:
    """The log without the parts of the wrong shape: it travels in a project bundle, so an imported one can hold
    anything. A log of ours comes back unchanged."""
    out = {k: v for k, v in log.items() if _plain(v) or k in ("rounds", "settings")}
    for key in ("run_id", "status", "verdict", "started_at", "ended_at", "record"):
        if not isinstance(out.get(key, ""), str):
            del out[key]
    if "settings" in out:
        st = out["settings"]
        out["settings"] = (
            {k: v for k, v in st.items() if _plain(v)}
            if isinstance(st, Mapping)
            else {}
        )
    for key in ("rounds", "not_run"):
        if key in out and not isinstance(out[key], list):
            out[key] = []
    if "rounds" in out:
        out["rounds"] = [r for r in out["rounds"] if _is_round(r)]
    return out


def _is_round(row) -> bool:
    return (
        isinstance(row, Mapping)
        and type(row.get("round")) is int
        and isinstance(row.get("checks") or {}, Mapping)
        and _plain(row)
    )


def public_text(text: str) -> str:
    """``text`` without the server's storage roots, as an answer can carry it: the log is read by viewers and leaves
    with a bundle export."""
    from harness.results import _redact_storage_roots

    return R.carried(_redact_storage_roots(text))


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
    project_dir,
    run_id: str,
    *,
    settings: Mapping | None = None,
    now: str | None = None,
    may_replace=None,
) -> dict:
    """Make ``run_id`` the current run, with no rounds. A run already current is superseded, unless
    ``may_replace(log)``, called on a running one inside the locked change, refuses by raising."""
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
        base = _base(stored)
        held = _log_of(stored)
        if may_replace is not None and held and held.get("status") == RUNNING:
            may_replace(held)
        log["planning_at_start"] = _planning_of(base)
        return {**base, LOG_KEY: dict(log)}

    project_meta.update_key(project_dir, study_chain.META_KEY, change)
    return log


def begin_attempt(project_dir, run_id: str, *, lease=None) -> None:
    """Mark planning running for ``run_id``, and note that attempt in its log: the run's end then fails this
    attempt and no other (``_ended``)."""
    attempt = R.build_attempt(R.RUNNING)

    def change(records: dict, attempts: dict, stored: Any) -> None:
        _leased(stored, run_id, lease)
        attempts[STAGE] = attempt

    study_chain._write(
        project_dir,
        STAGE,
        change,
        lambda stored, out: {LOG_KEY: {**_log_of(stored), "attempt": attempt}},
    )


def _ended(stored, log: Mapping, reason: str) -> dict:
    """The stored entry with ``log`` as its ended log and the attempt that run began failed with ``reason``: one
    write, so an ended log never leaves its attempt running."""
    base = _base(stored)
    attempts = dict(base.get("attempts") or {})
    if log.get("attempt") and attempts.get(STAGE) == log["attempt"]:
        attempts[STAGE] = R.build_attempt(
            R.FAILED, reason=public_text(f"chain feedback {reason}")
        )
        base["attempts"] = attempts
    return {**base, LOG_KEY: dict(log)}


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
        if firm.get("by_period"):
            f["by_period"] = firm["by_period"]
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
    """The row as the log keeps it: plain JSON (a value JSON cannot hold is kept as its text), no storage root."""
    return json.loads(public_text(json.dumps(row, default=str, allow_nan=False)))


def _leased(stored, run_id: str, lease) -> dict:
    """The current, running log, once ``lease`` (when given) has passed it."""
    log = _current(stored, run_id)
    if lease is not None:
        lease(log)
    return log


def _guarded(run_id: str, k: int, lease=None):
    def guard(stored) -> dict:
        log = _leased(stored, run_id, lease)
        if k in [r.get("round") for r in log.get("rounds") or []]:
            raise FeedbackSuperseded(
                f"round {k} of feedback run {run_id} is already written; nothing written"
            )
        return log

    return guard


def save_round(project_dir, run_id: str, row: Mapping, *, lease=None) -> None:
    """Write one finished round's row to the log, while ``run_id`` is current. No stage record: only the
    plan of a run that ends converged becomes the planning record (``finish``; GK A G3, GK B Q2)."""
    guard = _guarded(run_id, int(row["round"]), lease)
    logged = _json(row)

    def change(stored: Any) -> dict:
        log = guard(stored)
        return {
            **_base(stored),
            LOG_KEY: {**log, "rounds": [*(log.get("rounds") or []), logged]},
        }

    project_meta.update_key(project_dir, study_chain.META_KEY, change)


def finish(
    project_dir,
    run_id: str,
    status: str,
    verdict: str,
    *,
    not_run=(),
    network_fingerprint: str | None = None,
    network=None,
    solve_rules: Mapping[str, int] | None = None,
    now: str | None = None,
    lease=None,
) -> dict:
    """End the current run with the driver's ``status`` (``aborted`` reads ``stopped``). A converged run's last
    logged round becomes the planning record, in the same locked write (artefact ``feedback#<run>/r<k>``); any
    other end leaves the planning record as it was before the run and fails the run's planning attempt in the same
    write. Returns the log as written."""
    if status not in FINAL:
        raise ValueError(f"a feedback run ends {', '.join(FINAL)}, not {status}")
    out: dict = {}
    verdict = public_text(str(verdict))

    def ended(log) -> dict:
        out.clear()
        out.update(
            log,
            status=FINAL[status],
            verdict=verdict,
            not_run=sorted(map(str, not_run)),
            ended_at=now or _now(),
        )
        return dict(out)

    def end_log_only() -> dict:
        def change(stored: Any) -> dict:
            log = ended(_leased(stored, run_id, lease))
            return _ended(stored, log, f"{log['status']}: {verdict}")

        project_meta.update_key(project_dir, study_chain.META_KEY, change)
        return out

    if status != "converged":
        return end_log_only()

    last = (
        _current(project_meta.read_key(project_dir, study_chain.META_KEY), run_id).get(
            "rounds"
        )
        or [None]
    )[-1]
    if last is None:
        raise ValueError(f"feedback run {run_id} has no round to converge on")
    k = int(last["round"])

    def guard(stored):
        log = _leased(stored, run_id, lease)
        rounds = log.get("rounds") or []
        if not rounds or rounds[-1] != last:
            raise FeedbackSuperseded(
                f"feedback run {run_id}'s last round changed while it ended; nothing written"
            )
        if _planning_of(stored) != log.get("planning_at_start"):
            raise PlanningChanged(f"feedback run {run_id}: planning record replaced")

    def also(stored, rec):
        ended(_current(stored, run_id))
        out["record"] = R.record_fingerprint(rec["records"][STAGE])
        return {LOG_KEY: dict(out)}

    try:
        _write_planning(
            project_dir,
            run_id,
            k,
            last,
            network_fingerprint,
            solve_rules,
            guard,
            also,
            network,
        )
    except PlanningChanged:
        # Another writer replaced planning mid-run: its record stays; the run ends converged, saying so.
        verdict = verdict + SUPERSEDED_NOTE
        return end_log_only()
    return out


def _write_planning(
    project_dir,
    run_id,
    k,
    last,
    network_fingerprint,
    solve_rules,
    guard,
    also,
    network=None,
):
    study_chain.record_stage(
        project_dir,
        STAGE,
        network_fingerprint=network_fingerprint,
        network=network,
        artefacts=[
            {
                "kind": "run",
                "id": artefact_id(run_id, k),
                "label": f"chain feedback round {k}: converged",
            }
        ],
        constraints_out=constraints_out(last, run_id),
        solve_rules=solve_rules,
        guard=guard,
        also=also,
    )


def renew(project_dir, run_id: str, lease, until: float) -> None:
    """Move the current run's ``lease_until`` to ``until`` while ``lease`` passes (PR2's heartbeat)."""

    def change(stored: Any) -> dict:
        log = _leased(stored, run_id, lease)
        return {**_base(stored), LOG_KEY: {**log, "lease_until": float(until)}}

    project_meta.update_key(project_dir, study_chain.META_KEY, change)


def interrupt(
    project_dir, run_id: str, reason: str, *, when=None, now: str | None = None
):
    """End ``run_id`` ``interrupted`` with ``reason`` when it is still the current, running run and ``when(log)``
    (read inside the lock) holds; the log as written, or None when nothing was written. Never a planning record."""
    out: dict = {}

    def change(stored: Any) -> Any:
        log = _log_of(stored)
        if log is None or log.get("run_id") != run_id or log.get("status") != RUNNING:
            raise FeedbackSuperseded(f"feedback run {run_id} is not running")
        if when is not None and not when(log):
            raise FeedbackSuperseded(f"feedback run {run_id} still holds its lease")
        out.update(
            log, status=INTERRUPTED, verdict=reason, not_run=[], ended_at=now or _now()
        )
        return _ended(stored, out, f"interrupted: {reason}")

    try:
        project_meta.update_key(project_dir, study_chain.META_KEY, change)
    except FeedbackSuperseded:
        return None
    return out


def patiently(write):
    """``write()``, tried again while the metadata lock is busy: a long run is not lost to one slow writer."""
    for _ in range(WRITE_TRIES - 1):
        try:
            return write()
        except TimeoutError:
            pass
    return write()


def run_and_persist(
    project_dir,
    run_id: str,
    driver,
    *,
    network_fingerprint: str | None,
    network=None,
    solve_rules: Mapping[str, int] | None = None,
    settings: Mapping | None = None,
    lease=None,
    may_replace=None,
) -> dict:
    """``driver(on_round)`` runs the loop (``feedback.run_feedback`` with its callables bound); every finished
    round is saved as it finishes and the run ends with its status. A raise ends the log ``failed`` with the
    error named, finished rounds kept, and is raised again. ``written`` in the result says whether the end was."""
    start(project_dir, run_id, settings=settings, may_replace=may_replace)
    try:
        out = driver(
            lambda row: patiently(
                lambda: save_round(project_dir, run_id, row, lease=lease)
            )
        )
    except BaseException as exc:
        try:
            reason = f"failed: {type(exc).__name__}: {exc}"
            patiently(
                lambda: finish(project_dir, run_id, "failed", reason, lease=lease)
            )
        except (study_chain.StudyChainStoreError, TimeoutError):
            pass  # superseded, unreadable or busy: the log is left as it is, for ``interrupt``
        raise
    try:
        logged = patiently(
            lambda: finish(
                project_dir,
                run_id,
                out["status"],
                out["verdict"],
                not_run=out.get("not_run") or (),
                network_fingerprint=network_fingerprint,
                network=network,
                solve_rules=solve_rules,
                lease=lease,
            )
        )
        out["verdict"] = logged["verdict"]
        out["written"] = True
    except FeedbackSuperseded:
        out["written"] = False  # a later run or a lost lease; the log is left as it is
    return out
