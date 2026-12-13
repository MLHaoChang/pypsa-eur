# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43, slice 1): the six solve-queue tools, read back from the queue's
own state and its persisted rows, never from the tool's return. Same pattern as
``job_readback`` (40d) and ``report_jobs_readback`` (41d), whose helpers
(``_Refused``, ``_MAX_PATHS``, the refusal statuses) this module imports.

The queue is two stores: the process-local ``SolveQueue`` (``_jobs``, read under
its lock, with each job's stop event) and the ``solve_jobs`` table (read with its
own session, so a database that cannot be read raises and reads uncertain; only
a query that succeeds and finds no row means "no row"). The saved state is the
row; the memory is what the dispatcher acts on. The expected value comes from
the arguments and the acting user, taken before the call, and is bound to the
REQUEST: the job id the model gave, or the project the model named (resolved
through the same ACL-gated lookup the route uses, so a similar name or another
org's project is not it).

- ``solve_queue_enqueue``: the project's jobs gain exactly one new row (any
  status: the job may already have run) whose ``project_key`` is the resolved
  project's, queued by the acting user (the kind is not compared), with the
  solver config the route freezes (compared when the route can name one), and
  the memory agrees. A job already queued or running for the project (``already_queued``)
  leaves no new row: uncertain, since the call may have done nothing.
- ``solve_queue_requeue``: the same, for the source job's project key and the
  SOURCE job's config snapshot (the route reuses it), whatever the kind.
- ``solve_queue_abort``: the job the id names. Queued before: ``cancelled`` needs
  memory and row both ``aborted``; running before: ``cancelled`` needs the worker
  to have settled it ``aborted`` in memory and row, ``cancel_requested``
  (``stop_unconfirmed``) a still running job with its stop event set. Whether an
  ``aborted`` job proves its work ended depends on its kind and start
  (``outcomes._queue_stop_confirmed``): a job that never started, or of a kind
  that writes ``aborted`` after its work returned (solve, gridspine,
  profile_gen), is ``cancelled``; any other started kind (blender_scene,
  campus, ic_sensitivity, scenario_bundle) is ``cancel_requested``. A job that
  ended another way meanwhile reads uncertain (late completion is not failure);
  one already finished, or running with no stop set, reads failed; a memory that
  no longer holds the job (a restart) reads uncertain.
- ``solve_queue_cancel_queued``: every queued job the caller may cancel and write
  to reads ``aborted`` in memory and row (``cancelled``); another queued job aborted, or a running one stopped, is
  ``partial`` (``extra_edits``).
- ``solve_queue_clear_finished``: every job terminal before is gone from memory
  and from the table; a job still queued or running that vanished is ``partial``.
- ``solve_queue_dismiss``: the table row of the named job is dismissed by the
  acting user (and the resident job too), by no other user.

A call that had nothing to do reads ``failed`` with its own reason, as an undo
with nothing to undo does (``nothing_to_undo``): ``nothing_to_cancel`` (nothing
queued that the caller may cancel), ``nothing_to_clear`` (nothing finished),
``already_dismissed`` (the job was dismissed by the user before the call). If
anything else in scope changed meanwhile it reads uncertain.

Verdicts of the two tools that read a stop event or a live status
(``solve_queue_abort``, ``solve_queue_cancel_queued``) carry ``check:
process_local``.

Left unverified, and why:

- ``cancel_job``: it routes to any job family (foreground, study, report job,
  queue), so no single store reads it back; its own adapter (``job_adapters``)
  already re-reads the job.
- ``force_reset_simulation``: it resets the foreground simulation of the open
  project, not the queue; no store of this slice holds its effect.

Only the jobs of the request are judged: a row (or resident job) outside them,
with a status this module does not know, does not change a verdict; one inside
them reads uncertain.

Limits: only the jobs of the request are compared (the project's for enqueue and
requeue, the id's for abort and dismiss, the whole queue for the two bulk
tools), so a concurrent enqueue of another project is not seen and a dispatcher
moving an unrelated job during the call can turn a ``failed`` into ``uncertain``.
A stop set before the call (a stop event already set on a running job) reads
``cancel_requested`` with no call at all: the read cannot tell who set it.
``solve_queue_cancel_queued`` reads the queue of this process only
(``check: process_local``): another worker process's queued jobs are not seen,
and the candidates are those the acting user may cancel. Requeue does not bind
the kind (the route does not carry the source's) or the
storage directory. The refusals the route makes only at call time (project lock,
missing network, site location, viewer role on a requeue, study gate) are not
anticipated: such a call raises and reads failed through ``project_raised``. A
dismissal is read as a flag; whether the listing hides the row is the listing's
own job. A dismiss or an abort of a job a restart left only as a row has no
memory to compare: a terminal row is failed (nothing to do), a live row is
uncertain.
"""

from __future__ import annotations

import logging
import time
import uuid

from harness import reports_store_readback as rs
from harness.upload_export_readback import _MAX_PATHS, _Refused

logger = logging.getLogger(__name__)

ENQUEUE = "solve_queue_enqueue"
REQUEUE = "solve_queue_requeue"
ABORT = "solve_queue_abort"
CANCEL_QUEUED = "solve_queue_cancel_queued"
CLEAR = "solve_queue_clear_finished"
DISMISS = "solve_queue_dismiss"
_STARTS = (ENQUEUE, REQUEUE)
_LOCAL = frozenset({ABORT, CANCEL_QUEUED})
_ACTIVE = ("queued", "running")
_KNOWN = ("queued", "running", "completed", "failed", "aborted", "interrupted")
_TERMINAL = ("completed", "failed", "aborted", "interrupted")


class _Unreadable(Exception):
    pass


# ── the two stores ───────────────────────────────────────────────────────────


def _check(state: dict, ids) -> None:
    """Raise unless every status of the given jobs, in either store, is known.

    Only the jobs a call is judged on are checked: a row the request does not
    concern, however odd, does not make the verdict unreadable."""
    for part in ("mem", "rows"):
        for i in ids:
            facts = state[part].get(i)
            if facts is not None and facts["status"] not in _KNOWN:
                raise _Unreadable("job status")


def _text(value) -> str | None:
    return None if value is None else str(value)


def _memory() -> dict[str, dict]:
    """Id -> facts of every job the queue holds, read under its lock."""
    from services import solve_queue as sq

    queue = sq.solve_queue
    with queue._lock:
        return {
            str(jid): {
                "status": job.status,
                "kind": job.kind,
                "started": job.started_at,
                "key": job.project_key,
                "config": job.solver_config_json,
                "owner": _text(job.enqueued_by_user_id),
                "dismissed": _text(job.dismissed_by_user_id),
                "stop": job.stop_event is not None and job.stop_event.is_set(),
            }
            for jid, job in queue._jobs.items()
        }


def _rows() -> dict[str, dict]:
    """Id -> facts of every persisted job, through the table's own session."""
    from sqlalchemy import select

    from db.models import SolveJobRow as Row
    from db.session import SessionLocal

    with SessionLocal() as db:
        found = db.execute(
            select(
                Row.id,
                Row.status,
                Row.project_key,
                Row.solver_config,
                Row.enqueued_by_user_id,
                Row.dismissed_by_user_id,
            )
        ).all()
    return {
        str(r.id): {
            "status": r.status,
            "key": r.project_key,
            "config": r.solver_config,
            "owner": _text(r.enqueued_by_user_id),
            "dismissed": _text(r.dismissed_by_user_id),
        }
        for r in found
    }


def _state() -> dict:
    return {"mem": _memory(), "rows": _rows()}


def _ids_of(state: dict, key) -> set:
    return {
        i
        for part in ("mem", "rows")
        for i, facts in state[part].items()
        if facts["key"] == key
    }


def _scope(note_: dict, *states) -> set:
    """The job ids a call is held to: its project's, its job's, or all."""
    want = note_.get("want") or {}
    if note_["tool"] in _STARTS and "key" in want:
        return set().union(*(_ids_of(s, want["key"]) for s in states))
    if "job" in want:
        return {want["job"]}
    return set().union(*(set(s["mem"]) | set(s["rows"]) for s in states))


def _view(state: dict, ids) -> dict:
    return {i: (state["mem"].get(i), state["rows"].get(i)) for i in sorted(ids)}


def _unchanged(note_, read_) -> bool:
    ids = _scope(note_, note_["state"], read_["state"])
    return _view(note_["state"], ids) == _view(read_["state"], ids)


# ── the request ──────────────────────────────────────────────────────────────


def _job_id(args: dict) -> str:
    try:
        return str(uuid.UUID(str(args.get("job_id"))))
    except ValueError as exc:  # the route answers 404 for a malformed id
        raise _Refused from exc


def _may_see(db, user, key) -> bool:
    """The route's own listing boundary (``_visible_job_or_404``), on the key."""
    from routers import solve_queue as routes
    from services import project_acl

    job = {"project_key": key}
    prefix = routes._org_prefix(db, user)
    allowed = project_acl.accessible_project_ids(
        db, user, [routes._project_uuid(job, prefix)]
    )
    return routes._may_see(job, prefix, allowed)


def _want(tool: str, args: dict, state: dict, db, user) -> dict:
    from fastapi import HTTPException

    from routers import solve_queue as routes
    from services import project_registry

    me = str(user.id)
    if tool == ENQUEUE:
        try:
            project = project_registry.resolve_project(db, user, args.get("project_id"))
        except HTTPException as exc:
            if not rs._refused(exc):
                raise
            raise _Refused from exc
        key = project_registry.registry_key(project)
        folder = project_registry.project_dir(project)
        _check(state, _ids_of(state, key))
        return {
            "key": key,
            "user": me,
            "config": routes.config_snapshot(key, folder),
            **_before(state, key),
        }
    if tool == CLEAR:
        if not user.is_super_admin:
            raise _Refused
        ids = set(state["mem"]) | set(state["rows"])
        _check(state, ids)
        done = {i for i in ids if _live(state, i) in _TERMINAL}
        return {"terminal": done, "live": ids - done}
    if tool == CANCEL_QUEUED:
        _check(state, set(state["mem"]) | set(state["rows"]))
        found = set()
        for i, facts in state["mem"].items():
            job = {"project_key": facts["key"]}
            if (
                facts["status"] == "queued"
                and routes._may_abort(db, user, job)
                and not routes._job_view_only(db, user, job)
            ):
                found.add(i)
        return {"candidates": found}
    job = _job_id(args)
    _check(state, {job})
    mem, row = state["mem"].get(job), state["rows"].get(job)
    known = mem or row
    if known is None:
        raise _Refused
    if tool == ABORT:
        if not routes._may_abort(db, user, {"project_key": known["key"]}):
            raise _Refused
        if mem is not None and routes._job_view_only(
            db, user, {"project_key": known["key"]}
        ):
            raise _Refused
        return {"job": job}
    if not _may_see(db, user, known["key"]) or known["status"] not in _TERMINAL:
        raise _Refused
    if tool == DISMISS:
        owner = (mem or {}).get("owner") or (row or {}).get("owner")
        if owner != me:
            raise _Refused
        stores = [f for f in (mem, row) if f is not None]
        done = all(f["dismissed"] == me for f in stores)
        return {"job": job, "user": me, "already": done}
    # REQUEUE: the new job is the source's project, config and the actor's
    return {
        "job": job,
        "key": known["key"],
        "user": me,
        "config": known["config"],
        **_before(state, known["key"]),
    }


def _before(state: dict, key) -> dict:
    """The project's jobs before the call, and those still queued or running."""
    ids = _ids_of(state, key)
    return {"before": ids, "active": {i for i in ids if _live(state, i) in _ACTIVE}}


def _live(state: dict, job: str) -> str:
    """The job's status as the queue holds it, else as the table does."""
    return (state["mem"].get(job) or state["rows"].get(job))["status"]


# ── note / read ──────────────────────────────────────────────────────────────


def note(tool: str, args: dict) -> dict:
    """The request, who acts, and the queue and table before the call."""
    try:
        from services import chat_tools

        args = dict(args or {})
        state = _state()
        out = {"tool": tool, "state": state, "at": time.time()}
        with chat_tools._acting() as (db, user):
            try:
                out["want"] = _want(tool, args, state, db, user)
            except _Refused:
                out["refused"] = True
        return out
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("solve queue read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        state = _state()
        if not note_.get("refused"):  # only the jobs the call is judged on
            _check(state, _scope(note_, note_["state"], state))
        return {"state": state}
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("solve queue read-back failed", exc_info=True)
        return {"error": "readback_failed"}


# ── classify ─────────────────────────────────────────────────────────────────


def _miss(changed: bool) -> dict:
    return {
        "outcome": "uncertain" if changed else "failed",
        "reason": "not_as_requested",
    }


def _same_config(a, b) -> bool:
    from services import solve_queue as sq

    if isinstance(a, str) and isinstance(b, str):
        return sq._same_config(a, b)
    return a == b


def _start_verdict(note_, read_, changed) -> dict:
    want, now = note_["want"], read_["state"]
    mine = _ids_of(now, want["key"])
    new = sorted(mine - want["before"])
    if not new:
        if mine & want["active"]:  # handed the job already there: not evidenced
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return _miss(changed)
    if len(new) > 1:
        return {"outcome": "partial", "reason": "wrong_count"}
    row, mem = now["rows"].get(new[0]), now["mem"].get(new[0])
    if row is None:  # queued in memory only: not saved
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    # an enqueue compares the config only when the route can name one
    compare = note_["tool"] == REQUEUE or want["config"] is not None
    ok = all(
        f["key"] == want["key"] and f["owner"] == want["user"]
        for f in (row, mem)
        if f is not None
    ) and (not compare or _same_config(row["config"], want["config"]))
    if not ok:
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _stopped_for_good(facts: dict) -> bool:
    """Whether the kind's own order proves an ``aborted`` job's work ended
    (``outcomes._queue_stop_confirmed``, on the job's kind and start)."""
    from harness import outcomes

    detail = {"kind": facts["kind"], "started_at": facts["started"]}
    return outcomes._queue_stop_confirmed({"detail": detail})


def _abort_verdict(note_, read_, changed) -> dict:
    job = note_["want"]["job"]
    was, now = note_["state"], read_["state"]
    mem_b, row_b = was["mem"].get(job), was["rows"].get(job)
    mem_a, row_a = now["mem"].get(job), now["rows"].get(job)
    if mem_b is None:  # the row only: a restart left it, there is nothing live
        if row_b["status"] in _TERMINAL:
            return _miss(changed)
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if mem_a is None:  # cleared or restarted: the stop is not evidenced
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if mem_b["status"] in _TERMINAL:
        return _miss(changed)
    status = mem_a["status"]
    if status == "aborted":
        if row_a is None or row_a["status"] != "aborted":
            return {"outcome": "partial", "reason": "not_as_requested"}
        if _stopped_for_good(mem_a):
            return {"outcome": "cancelled", "reason": None}
        # `aborted` does not prove this kind's work ended (it may still start)
        return {"outcome": "cancel_requested", "reason": "stop_unconfirmed"}
    if status == "running" and mem_a["stop"]:
        return {"outcome": "cancel_requested", "reason": "stop_unconfirmed"}
    if status in _TERMINAL:  # it ended its own way first: late, not failed
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    return _miss(changed)


def _cancel_queued_verdict(note_, read_, changed) -> dict:
    was, now = note_["state"], read_["state"]
    found = note_["want"]["candidates"]
    extra = sorted(
        i
        for i, facts in was["mem"].items()
        if i not in found
        and i in now["mem"]
        and (
            (facts["status"] == "queued" and now["mem"][i]["status"] == "aborted")
            or (not facts["stop"] and now["mem"][i]["stop"])
        )
    )
    states = {"done": 0, "stale": 0, "left": 0, "gone": 0, "late": 0}
    for i in found:
        mem, row = now["mem"].get(i), now["rows"].get(i)
        if mem is None:
            states["gone"] += 1
        elif mem["status"] == "aborted":
            ok = row is not None and row["status"] == "aborted"
            states["done" if ok else "stale"] += 1
        elif mem["status"] == "queued":
            states["left"] += 1
        else:  # claimed by the dispatcher or finished first
            states["late"] += 1
    if states["gone"]:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if states["stale"] or (states["done"] and states["left"]):
        return {"outcome": "partial", "reason": "not_as_requested"}
    if states["late"]:
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    if states["left"]:
        return _miss(changed)
    if extra:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": extra[:_MAX_PATHS],
        }
    if not found:  # nothing queued to cancel: a no-op, not a success
        if changed:
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return {"outcome": "failed", "reason": "nothing_to_cancel"}
    return {"outcome": "cancelled", "reason": None}


def _clear_verdict(note_, read_, changed) -> dict:
    want, was, now = note_["want"], note_["state"], read_["state"]
    left = want["terminal"] & (set(now["mem"]) | set(now["rows"]))
    kept = {p: want["terminal"] & set(now[p]) for p in ("mem", "rows")}
    if want["terminal"] and all(kept[p] == want["terminal"] for p in kept):
        return _miss(changed)  # nothing left either store
    if left:
        return {"outcome": "partial", "reason": "not_as_requested"}
    # a job that was in a store, was not finished and is gone from it
    vanished = sorted(
        i
        for i in want["live"]
        if any(i in was[p] and i not in now[p] for p in ("mem", "rows"))
    )
    if vanished:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": vanished[:_MAX_PATHS],
        }
    if not want["terminal"]:  # nothing finished to clear: a no-op, not a success
        if changed:
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return {"outcome": "failed", "reason": "nothing_to_clear"}
    return {"outcome": "completed", "reason": None}


def _dismiss_verdict(note_, read_, changed) -> dict:
    want, now = note_["want"], read_["state"]
    row, mem = now["rows"].get(want["job"]), now["mem"].get(want["job"])
    if row is None or row["dismissed"] != want["user"]:
        return _miss(changed)
    if mem is not None and mem["dismissed"] != want["user"]:
        return {"outcome": "partial", "reason": "not_as_requested"}
    if want["already"]:  # it was dismissed by this user before: a no-op
        if changed:
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return {"outcome": "failed", "reason": "already_dismissed"}
    return {"outcome": "completed", "reason": None}


_VERDICTS = {
    ENQUEUE: _start_verdict,
    REQUEUE: _start_verdict,
    ABORT: _abort_verdict,
    CANCEL_QUEUED: _cancel_queued_verdict,
    CLEAR: _clear_verdict,
    DISMISS: _dismiss_verdict,
}


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises. The two live-status tools carry ``check: process_local``."""
    try:
        verdict = _classify(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("solve queue read-back: classify failed", exc_info=True)
        verdict = {"outcome": "uncertain", "reason": "readback_failed"}
    if isinstance(note_, dict) and note_.get("tool") in _LOCAL:
        verdict = {**verdict, "check": "process_local"}
    return verdict


def _classify(note_: dict | None, read_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    changed = not _unchanged(note_, read_)
    if note_.get("refused"):
        return _miss(changed)
    return _VERDICTS[note_["tool"]](note_, read_, changed)


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when nothing it could write
    changed."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if "error" not in read_ and _unchanged(note_, read_):
        out = {"outcome": "failed", "reason": None}
    elif verdict["reason"] in ("no_submission", "readback_failed"):
        out = verdict
    else:
        out = {"outcome": "uncertain", "reason": "changed_before_error"}
    if note_ and note_.get("tool") in _LOCAL:
        out = {**out, "check": "process_local"}
    return out
