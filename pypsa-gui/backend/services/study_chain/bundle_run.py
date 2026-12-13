"""
The scenario bundle's lifecycle and its durable run (DC chain 31).

**Create** (``create``) claims the base's index under its metadata lock, so
two creates give one bundle and one 409 (GK B 2). The forks are made outside
the lock, since a fork copies the base's saved files and a save of the base
must not wait on that. The claim then becomes the index. A failed create
deletes the forks it made and drops its own claim, and only its own.

**Run** (``start``) runs the chain on each fork in turn as solve-queue jobs of
kind ``scenario_bundle``, one job per fork and one queued at a time. Each
job runs on the fork's own folder. The next fork is queued once this job is
terminal (``chain``), as the investment case's sensitivities are. The run
record lives in the base's index.

A run shown as running always has a live job (RUN-NEVER-ORPHANED-1):

- a cancel before the job runs stops the run (``job_cancelled``);
- a stop (``abort``) stops the run and aborts the job;
- a failure to queue the next fork stops the run (``chain`` and
  ``chain_failed``);
- a restart leaves a running job ``interrupted``, and the next read
  (``settle``) stops the run, naming why, and fails the fork's stage that
  was running. A queued job is restored from the job table on boot
  (``solve_job_store.reconcile_on_boot``) and runs, so its run goes on;
- a current job that ended completed or failed whose ``chain`` has had its
  turn and left the run on it (``chain`` and ``chain_failed`` both raised)
  is stopped by the next read too;
- a fork deleted while the run waits for it (``forget_fork``, the project
  delete's hook) is marked failed by name, and the run goes on to the next
  fork; ``chain`` does the same for a fork whose row is gone, and
  ``run_queued`` for a step whose fork's row or folder went after its job
  was queued (``fork_deleted``). A deleted base takes the index with it,
  so the chain finds nothing to queue;
- a read that cannot take ``_LOCK`` (``peek``) shows a run whose job is
  gone as it will be stopped, without writing; the next read that gets the
  lock writes it.

Locks: ``_LOCK`` (this process's bundle lock) is always taken first. Under
it a path may take the network lock (``delete``'s fork deletes), the
solve queue's own lock (``_enqueue``) and ``project_meta.locked`` (every
index write), in that order; none of those is ever held while ``_LOCK`` is
taken. ``run_queued`` and its step writes take only the metadata lock.

A fork that fails is marked failed with its reason, and the other forks run
and keep their records (GK A C5).

The chain on one fork is ``bundle_chain.run_fork``.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from services import project_meta
from services.solve_queue import KIND_SCENARIO_BUNDLE as KIND
from services.study_chain import bundle as B
from services.study_chain.bundle_chain import StepAborted, StepRefused, run_fork

logger = logging.getLogger(__name__)

_GONE_REASON = "the fork's run-queue job was stopped or the app restarted"
#: One start, stop, settle, chain or delete at a time in this process. Taken
#: before any other lock, never under one (module docstring).
_LOCK = threading.Lock()
#: Jobs marked before they go terminal whose ``chain`` is still to come
#: (GK A (45) 3): ``clear_finished`` can drop such a job from the queue while
#: its ``chain`` waits on ``_LOCK``, and that is not a gone job. A run still
#: on a completed or failed job that is not here has no job left to move it:
#: its chain has had its turn, or the app restarted before it ran (GK B (83) 1).
_PENDING: set[str] = set()
_UNQUEUED_REASON = "the next fork could not be queued"
#: A step whose fork's row or folder is gone (GK B d).
FORK_DELETED = "fork_deleted"
#: A finished run in which at least one future did not finish (GK B d).
DONE_WITH_FAILURES = "done_with_failures"


def _deleted_step(name: str) -> dict:
    return {
        "status": "failed",
        "error_kind": FORK_DELETED,
        "reason": f"the fork '{name}' was deleted",
    }


def _now() -> str:
    return datetime.now(tz=UTC).isoformat()


# ── the index ──────────────────────────────────────────────────────────────


def read(base_dir) -> dict | None:
    """The base's index, None when it has none; BundleError 409 when it
    cannot be read (unreadable is never absent, GK B 4)."""
    idx, problem = B.read_index(base_dir)
    if problem:
        raise B.BundleError("scenario_bundle_unreadable", problem, 409)
    return idx


def _update(base_dir, bundle_id: str, change: Callable[[dict], None]) -> dict | None:
    """Apply ``change`` to the index when it is still ``bundle_id``'s; the new
    index, or None (nothing written) when it is gone or another's."""
    out: dict = {}

    def write(cur: Any) -> Any:
        if (
            not isinstance(cur, Mapping)
            or B.index_problems(cur)
            or cur.get("bundle_id") != bundle_id
        ):
            return cur
        new = copy.deepcopy(dict(cur))
        change(new)
        out["idx"] = new
        return new

    try:
        project_meta.update_key(base_dir, B.META_KEY, write)
    except FileNotFoundError:
        return None
    return out.get("idx")


def _summary(overrides: Mapping) -> str:
    parts = []
    if B.STRESS_MEMBER in overrides:
        parts.append(f"stress member {overrides[B.STRESS_MEMBER]}")
    if B.LOAD_GROWTH in overrides:
        parts.append(f"load ×{overrides[B.LOAD_GROWTH]:g}")
    if B.FUEL_PRICE in overrides:
        parts.append(f"fuel price ×{overrides[B.FUEL_PRICE]:g}")
    if B.AVAILABILITY_TARGET in overrides:
        parts.append(f"availability target {overrides[B.AVAILABILITY_TARGET]:g}")
    return ", ".join(parts) or "the base as it is"


def _check_bundle(base_dir, name: str) -> None:
    """Build the stress bundle on the base's saved network, for every
    investment period, before any fork is made: a time base the bundle
    cannot host is a 409 naming the cause and the next action, and nothing
    is written (DC coherence C#01; GK A C1-2)."""
    import pathlib

    from services import ic_sensitivity as ics
    from services.adequacy.stress import StressValidationError
    from services.adequacy.stress_bundle import bundles_by_period

    if not (pathlib.Path(base_dir) / "network.nc").exists():
        return  # no saved network: the forks refuse it by name when they run
    try:
        ctx = ics._load_saved(str(base_dir), name)
    except ics.StepStale as exc:
        raise B.BundleError("scenario_bundle_base_stale", exc.reason, 409) from exc
    try:
        bundles_by_period(ctx.network, pathlib.Path(base_dir))
    except (StressValidationError, ValueError) as exc:
        raise B.BundleError(
            "scenario_stress_bundle_refused", B.bundle_refusal(exc), 409
        ) from exc


def create(db, user_id, base_row, forks_raw: list | None = None) -> dict:
    """Make the bundle's three forks and its index (module docstring)."""
    from services import project_registry
    from services.atomic_io import atomic_write_text
    from services.study import forks as F

    base_dir = project_registry.project_dir(base_row)
    members = B.member_ids(base_dir)
    blocks = (
        B.check_forks(forks_raw, members)
        if forks_raw is not None
        else B.default_fork_overrides(members)
    )
    if any(B.STRESS_MEMBER in b for b in blocks):
        _check_bundle(base_dir, base_row.name)
    bundle_id = uuid.uuid4().hex[:12]
    with project_meta.locked(base_dir):
        path = project_meta.meta_path(base_dir)
        try:
            meta = json.loads(path.read_text())
        except FileNotFoundError:
            meta = {}
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            raise B.BundleError(
                "scenario_bundle_unreadable", "the base's metadata cannot be read", 409
            ) from exc
        if not isinstance(meta, dict):
            raise B.BundleError(
                "scenario_bundle_unreadable",
                "the base's metadata is not an object",
                409,
            )
        cur = meta.get(B.META_KEY)
        if cur is not None:
            found = B.index_problems(cur)
            if found:
                raise B.BundleError("scenario_bundle_unreadable", found[0], 409)
            raise B.BundleError(
                "scenario_bundle_exists",
                "This project already has its three futures. Delete them first.",
                409,
            )
        meta[B.META_KEY] = {
            "schema_version": B.SCHEMA_VERSION,
            "bundle_id": bundle_id,
            "status": "creating",
            "created_at": _now(),
            "forks": [],
        }
        atomic_write_text(path, json.dumps(meta, indent=2))
    made = []
    try:
        for slot, overrides in enumerate(blocks, 1):
            row = F.create_bundle_fork(
                db,
                user_id,
                base_row=base_row,
                bundle_id=bundle_id,
                slot=slot,
                overrides=overrides,
                description=f"Scenario bundle future {slot}: {_summary(overrides)}",
            )
            made.append(row)
        entries = [
            {"slot": slot, "project_id": str(row.id), "name": row.name, "overrides": ov}
            for slot, (row, ov) in enumerate(zip(made, blocks), 1)
        ]

        def ready(idx: dict) -> None:
            idx["status"] = "ready"
            idx["forks"] = entries

        idx = _update(base_dir, bundle_id, ready)
        if idx is None:
            raise B.BundleError(
                "scenario_bundle_unreadable",
                "the bundle index was changed while it was made",
                409,
            )
        return idx
    except BaseException:
        for row in made:
            try:
                F.delete_bundle_fork(
                    db, row, bundle_id=bundle_id, base_uuid=str(base_row.id)
                )
            except Exception:  # noqa: BLE001 - logged; the claim still goes
                logger.exception(
                    "scenario bundle: fork %s not removed after a failed create",
                    row.name,
                )
        _drop(base_dir, bundle_id)
        raise


def _drop(base_dir, bundle_id: str) -> None:
    def write(cur: Any) -> Any:
        return (
            None
            if isinstance(cur, Mapping) and cur.get("bundle_id") == bundle_id
            else cur
        )

    try:
        project_meta.update_key(base_dir, B.META_KEY, write)
    except Exception:  # noqa: BLE001
        logger.exception("scenario bundle: claim %s not dropped", bundle_id)


def delete(db, base_row) -> dict:
    """Delete the bundle: its forks, then its index. 409 while it runs, or
    while a fork cannot be deleted (it is solving, or a project was branched
    from it). Forks already deleted stay deleted."""
    from services import project_registry
    from services.study import forks as F

    base_dir = project_registry.project_dir(base_row)
    with _LOCK:  # the check and the deletes are one step against a start
        idx = _settle(base_dir)
        if idx is None:
            raise B.BundleError(
                "scenario_bundle_missing",
                "The three futures have not been made for this project yet.",
                404,
            )
        if (idx.get("run") or {}).get("status") == "running":
            raise B.BundleError(
                "scenario_bundle_running", "the bundle is running; stop it first", 409
            )
        for row in F.bundle_forks(db, base_row, idx["bundle_id"]):
            try:
                F.delete_bundle_fork(
                    db, row, bundle_id=idx["bundle_id"], base_uuid=str(base_row.id)
                )
            except F.ForkError as exc:
                raise B.BundleError(exc.code, exc.message, 409) from exc
        _drop(base_dir, idx["bundle_id"])
    return {"deleted": [f["name"] for f in idx.get("forks", [])]}


def set_overrides(db, base_row, slot: int, raw: Any) -> dict:
    """Replace one fork's overrides, checked as at create (the same bounds on
    every write path, OFFERED-FIELD-BOUNDS-1). A block equal to the fork's
    own is no change: nothing is written, so nothing goes out of date. 409
    while the bundle runs; 404 for a slot the bundle does not have."""
    from services import project_registry

    base_dir = project_registry.project_dir(base_row)
    with _LOCK:
        idx = _settle(base_dir)
        if idx is None:
            raise B.BundleError(
                "scenario_bundle_missing",
                "The three futures have not been made for this project yet.",
                404,
            )
        if (idx.get("run") or {}).get("status") == "running":
            raise B.BundleError(
                "scenario_bundle_running", "the bundle is running; stop it first", 409
            )
        fork = next((f for f in idx["forks"] if f["slot"] == slot), None)
        if fork is None:
            raise B.BundleError(
                "scenario_bundle_fork_missing", f"the bundle has no future {slot}", 404
            )
        overrides = B.validate_overrides(raw, B.member_ids(base_dir))
        others = [
            tuple(sorted(f["overrides"].items()))
            for f in idx["forks"]
            if f["slot"] != slot
        ]
        if tuple(sorted(overrides.items())) in others:
            raise B.BundleError(
                "scenario_bundle_forks_not_distinct",
                "the three forks must differ in their overrides",
            )
        row = _fork_by_id(db, fork, idx["bundle_id"], str(base_row.id))
        if row is None:
            raise B.BundleError(
                "scenario_bundle_fork_missing",
                f"the fork '{fork['name']}' is gone",
                409,
            )
        fork_dir = project_registry.project_dir(row)
        own, problem = B.read_overrides(fork_dir)
        if problem:  # unreadable is never overwritten (GK B 4, GK B (83) 3)
            raise B.BundleError(
                "scenario_bundle_unreadable",
                f"the fork '{fork['name']}' overrides cannot be read: {problem}",
                409,
            )
        if own == overrides and fork["overrides"] == overrides:
            return idx
        project_meta.update_key(fork_dir, B.OVERRIDES_KEY, lambda _cur: dict(overrides))

        def change(new: dict) -> None:
            for f in new["forks"]:
                if f["slot"] == slot:
                    f["overrides"] = dict(overrides)

        return _update(base_dir, idx["bundle_id"], change) or read(base_dir)


def forget_fork(base_dir, fork_id: str) -> None:
    """Remove a deleted fork from the base's index (GK A C8). A running run
    marks the fork's waiting step failed by name (GK B 1), and its chain
    goes on to the next fork."""
    with _LOCK:
        idx, problem = B.read_index(base_dir)
        if problem:
            logger.warning(
                "scenario bundle: fork %s not removed from %s: %s",
                fork_id,
                base_dir,
                problem,
            )
        if problem or idx is None:
            return

        def change(new: dict) -> None:
            gone = [f for f in new["forks"] if f.get("project_id") == fork_id]
            new["forks"] = [f for f in new["forks"] if f.get("project_id") != fork_id]
            run = new.get("run") or {}
            if run.get("status") != "running":
                return
            steps = run.setdefault("steps", {})
            for f in gone:
                if steps.get(str(f["slot"]), {}).get("status") in (None, "queued"):
                    steps[str(f["slot"])] = _deleted_step(f["name"])

        _update(base_dir, idx["bundle_id"], change)


# ── the run ────────────────────────────────────────────────────────────────


def _spec(job) -> dict:
    try:
        spec = json.loads(job.solver_config_json or "{}")
    except (TypeError, ValueError):
        return {}
    return spec if isinstance(spec, dict) else {}


def _enqueue(
    fork: Mapping,
    *,
    project_key: str,
    storage_dir: str,
    base_dir: str,
    run_id: str,
    user_id=None,
):
    from services import solve_queue as sq

    return sq.solve_queue.enqueue_unique(
        fork["name"],
        project_key=project_key,
        storage_dir=storage_dir,
        solver_config_json=json.dumps(
            {"run_id": run_id, "base_dir": str(base_dir), "slot": fork["slot"]}
        ),
        enqueued_by_user_id=user_id,
        kind=KIND,
    )


def _stopped(run: dict, *, status: str, reason: str | None) -> None:
    """Mark ``run`` (a dict) stopped, in place."""
    run.update(status=status, reason=reason, finished_at=_now())
    for step in run.get("steps", {}).values():
        if step.get("status") in ("queued", "running"):
            step["status"] = "stopped"


def _stop(
    base_dir, bundle_id: str, run_id: str, *, status: str, reason: str | None
) -> dict | None:
    def change(idx: dict) -> None:
        run = idx.get("run") or {}
        if run.get("run_id") != run_id or run.get("status") != "running":
            return
        _stopped(run, status=status, reason=reason)

    return _update(base_dir, bundle_id, change)


def settle(base_dir, *, wait: bool = True) -> dict | None:
    """The index, after stopping a running run whose current job is gone.

    Under ``_LOCK``, so it never reads a run between ``start``'s record and
    its job's id, nor a ``chain`` between its steps. ``wait=False`` (the
    GET) does not wait when the lock is busy: it returns ``peek``, and the
    next read that gets the lock settles. Writes only when it stops the
    run."""
    if not _LOCK.acquire(blocking=wait):
        return peek(base_dir)
    try:
        return _settle(base_dir)
    finally:
        _LOCK.release()


def peek(base_dir) -> dict | None:
    """The index as ``settle`` would leave it, computed and never written
    (GK B c): a run whose job is gone reads ``interrupted`` even while
    ``_LOCK`` is busy. A run with no job id yet is a ``start`` holding the
    lock, so it reads as it is."""
    idx = read(base_dir)
    run = (idx or {}).get("run") or {}
    if run.get("status") != "running" or not run.get("job_id"):
        return idx
    verdict = _verdict(run)
    if verdict is None:
        return idx
    shown = copy.deepcopy(idx)
    _stopped(shown["run"], status=verdict[0], reason=verdict[1])
    return shown


def _verdict(run: Mapping) -> tuple[str, str] | None:
    """(status, reason) to stop a running ``run`` with, None while its job
    still moves it. Reads only: the job table and ``_PENDING``."""
    from services import solve_queue as sq

    job_id = run.get("job_id") or ""
    try:
        job = sq.solve_queue.get_job(uuid.UUID(job_id))
    except ValueError:
        job = None  # a start that died before its job was queued
    state = (job or {}).get("status")
    if job is None:
        if job_id in _PENDING:
            return None  # cleared from the queue; its chain is still to come
        return "interrupted", _GONE_REASON
    if state == "interrupted":
        return "interrupted", "the app restarted while the bundle ran"
    if state == "aborted":
        return "aborted", _GONE_REASON
    if state in ("completed", "failed") and job_id not in _PENDING:
        return "aborted", _UNQUEUED_REASON
    return None


def _settle(base_dir) -> dict | None:
    """``settle`` with ``_LOCK`` held."""
    idx = read(base_dir)
    run = (idx or {}).get("run") or {}
    if run.get("status") != "running":
        return idx
    verdict = _verdict(run)
    if verdict is None:
        return idx
    status, reason = verdict
    got = _stop(base_dir, idx["bundle_id"], run["run_id"], status=status, reason=reason)
    if got is not None and status == "interrupted":
        _fail_attempts(got, run)
    return got or read(base_dir)


def _fail_attempts(idx: Mapping, run: Mapping) -> None:
    """Mark the current fork's running stages failed: the process that ran
    them is gone (GK A C5). Logged, never raised: the run is stopped."""
    from db import session as _db
    from services import project_registry, study_chain
    from services.study_chain import record as R

    fork = next((f for f in idx["forks"] if f["slot"] == run.get("slot")), None)
    if fork is None:
        return
    try:
        with _db.SessionLocal() as db:
            row = _fork_by_id(db, fork, idx["bundle_id"])
            if row is None:
                return
            fork_dir = project_registry.project_dir(row)
        for stage in study_chain.chain_state(fork_dir)["stages"]:
            if (stage.get("attempt") or {}).get("status") == R.RUNNING:
                study_chain.mark_attempt(
                    fork_dir, stage["stage"], R.FAILED, reason="interrupted"
                )
    except Exception:  # noqa: BLE001
        logger.exception(
            "scenario bundle: running stages of %s not marked failed", fork["name"]
        )


def start(db, user_id, base_row) -> dict:
    """Record a run and queue its first fork; the index. 409 while one runs,
    while the bundle is being made, or when a fork is gone or busy."""
    from services import project_registry

    base_dir = project_registry.project_dir(base_row)
    with _LOCK:
        idx = _settle(base_dir)
        if idx is None:
            raise B.BundleError(
                "scenario_bundle_missing",
                "The three futures have not been made for this project yet.",
                404,
            )
        if idx.get("status") != "ready":
            raise B.BundleError(
                "scenario_bundle_not_ready", "the bundle is still being made", 409
            )
        prev = idx.get("run")
        if (prev or {}).get("status") == "running":
            raise B.BundleError(
                "scenario_bundle_running",
                "the bundle is already running; wait for it or stop it",
                409,
            )
        forks = idx["forks"]
        rows = [_fork_by_id(db, f, idx["bundle_id"], str(base_row.id)) for f in forks]
        gone = [f["name"] for f, r in zip(forks, rows) if r is None]
        if gone or not forks:
            raise B.BundleError(
                "scenario_bundle_fork_missing",
                f"the bundle's forks are gone: {', '.join(gone) or 'all'}; delete the bundle and make it again",
                409,
            )
        run_id = uuid.uuid4().hex[:12]
        run = {
            "run_id": run_id,
            "status": "running",
            "started_at": _now(),
            "slot": forks[0]["slot"],
            "job_id": None,
            "reason": None,
            "steps": {str(f["slot"]): {"status": "queued"} for f in forks},
        }
        # The run is written before its job is queued, so the job finds it;
        # `_LOCK` keeps `settle` off it until the job's id is written.
        _update(base_dir, idx["bundle_id"], lambda i: i.__setitem__("run", run))
        try:
            job, created = _enqueue(
                forks[0],
                project_key=project_registry.registry_key(rows[0]),
                storage_dir=str(project_registry.project_dir(rows[0])),
                base_dir=base_dir,
                run_id=run_id,
                user_id=user_id,
            )
        except BaseException:
            _update(base_dir, idx["bundle_id"], lambda i: i.__setitem__("run", prev))
            raise
        if not created:
            _update(base_dir, idx["bundle_id"], lambda i: i.__setitem__("run", prev))
            raise B.BundleError(
                "scenario_bundle_fork_busy",
                f"'{forks[0]['name']}' already has a {job.kind} job {job.status}; wait for it or stop it",
                409,
            )
        return _update(
            base_dir,
            idx["bundle_id"],
            lambda i: i["run"].__setitem__("job_id", str(job.id)),
        ) or read(base_dir)


def abort(base_dir) -> dict | None:
    """Stop the running run and abort its job; None when nothing runs."""
    from services import solve_queue as sq

    with _LOCK:
        idx = read(base_dir)
        run = (idx or {}).get("run") or {}
        if run.get("status") != "running":
            return None
        got = _stop(
            base_dir,
            idx["bundle_id"],
            run["run_id"],
            status="aborted",
            reason="stopped",
        )
    try:
        sq.solve_queue.abort(uuid.UUID(run.get("job_id") or ""))
    except ValueError:
        pass
    return got


def _current(base_dir, spec: Mapping) -> tuple[dict, dict] | None:
    """(index, run) when the job's run is the base's running run on its slot."""
    try:
        idx = read(base_dir)
    except B.BundleError:
        logger.warning(
            "scenario bundle: index of %s unreadable", base_dir, exc_info=True
        )
        return None
    run = (idx or {}).get("run") or {}
    if run.get("run_id") != spec.get("run_id") or run.get("status") != "running":
        return None
    if run.get("slot") != spec.get("slot"):
        return None
    return idx, run


def _set_step(base_dir, bundle_id: str, run_id: str, slot: int, **values) -> None:
    def change(idx: dict) -> None:
        run = idx.get("run") or {}
        if run.get("run_id") == run_id:
            run["steps"].setdefault(str(slot), {}).update(values)

    _update(base_dir, bundle_id, change)


def run_queued(job, stop_event: threading.Event, *, solve=None) -> str:
    """The queue's runner body for one fork; the queue status for the job."""
    spec = _spec(job)
    base_dir = spec.get("base_dir")
    got = _current(base_dir, spec) if base_dir else None
    if got is None or not job.storage_dir:
        return "aborted"  # superseded, stopped, or the base is gone
    idx, run = got
    bid, rid, slot = idx["bundle_id"], run["run_id"], spec["slot"]
    fork = next((f for f in idx["forks"] if f["slot"] == slot), None)
    if not _fork_present(fork, bid, job.storage_dir):
        # Deleted after its job was queued, perhaps past the delete route's
        # checks (GK B d): never run on an orphaned folder.
        name = (fork or {}).get("name") or str(job.project_id)
        _set_step(base_dir, bid, rid, slot, **_deleted_step(name))
        return "failed"
    _set_step(base_dir, bid, rid, slot, status="running", job_id=str(job.id))
    try:
        notes = run_fork(job.storage_dir, job.project_id, rid, stop_event, solve=solve)
    except StepAborted:
        _set_step(base_dir, bid, rid, slot, status="stopped")
        return "aborted"
    except StepRefused as exc:
        _set_step(base_dir, bid, rid, slot, status="failed", reason=exc.reason)
        return "failed"
    except Exception:  # noqa: BLE001 - recorded; the chain goes on to the next fork
        logger.exception("scenario bundle: fork %s failed", job.project_id)
        _set_step(
            base_dir,
            bid,
            rid,
            slot,
            status="failed",
            reason="the fork stopped on an internal error",
        )
        return "failed"
    _set_step(base_dir, bid, rid, slot, status="done", notes=notes)
    return "completed"


def chain_pending(job) -> None:
    """Mark ``job`` as one whose ``chain`` will run, before it goes terminal,
    so a read never takes it for gone in between (``_verdict``)."""
    _PENDING.add(str(job.id))


def chain(job) -> None:
    """After a fork's job is terminal: queue the next fork, or finish the run.
    Under ``_LOCK``, so a stop and a new start never land between its read
    of the run and its writes; once it has had its turn, ``settle`` stops a
    run it left on this job (RUN-NEVER-ORPHANED-1)."""
    with _LOCK:
        try:
            _chain(job)
        finally:
            _PENDING.discard(str(job.id))


def _chain(job) -> None:
    from db import session as _db
    from services import project_registry

    spec = _spec(job)
    base_dir = spec.get("base_dir")
    got = _current(base_dir, spec) if base_dir else None
    if got is None:
        return
    idx, run = got
    bid, rid = idx["bundle_id"], run["run_id"]
    later = [f for f in idx["forks"] if f["slot"] > spec["slot"]]
    with _db.SessionLocal() as db:
        for fork in later:
            row = _fork_by_id(db, fork, bid)
            if row is None:
                _set_step(
                    base_dir, bid, rid, fork["slot"], **_deleted_step(fork["name"])
                )
                continue
            # The slot first: with more than one dispatcher the next job can
            # run before its id is written, and it must find its slot.
            slot = fork["slot"]

            def to_slot(i: dict, slot=slot) -> None:
                r = i.get("run") or {}
                if r.get("run_id") == rid and r.get("status") == "running":
                    r["slot"] = slot

            now = (_update(base_dir, bid, to_slot) or {}).get("run") or {}
            if (now.get("run_id"), now.get("status")) != (rid, "running"):
                return  # stopped, or replaced by a new run, meanwhile
            nxt, created = _enqueue(
                fork,
                project_key=project_registry.registry_key(row),
                storage_dir=str(project_registry.project_dir(row)),
                base_dir=base_dir,
                run_id=rid,
                user_id=job.enqueued_by_user_id,
            )
            if not created:
                _stop(
                    base_dir,
                    bid,
                    rid,
                    status="aborted",
                    reason=f"another job of '{fork['name']}' was queued while the bundle ran",
                )
                return

            def moved(i: dict, slot=slot, jid=str(nxt.id)) -> None:
                r = i.get("run") or {}
                if (r.get("run_id"), r.get("status"), r.get("slot")) == (
                    rid,
                    "running",
                    slot,
                ):
                    r["job_id"] = jid

            _update(base_dir, bid, moved)
            return
    _finish(base_dir, bid, rid)


def _fork_by_id(db, fork: Mapping, bundle_id: str, base_id: str | None = None):
    """The fork's row when it still exists and is owned by this bundle and
    base (``forks.is_bundle_owned``). The chain, which has no base row, takes
    the base from the fork's own parent: the metadata must name that parent."""
    from db.models import Project
    from services.study import forks as F

    try:
        row = db.get(Project, uuid.UUID(fork["project_id"]))
    except (ValueError, KeyError):
        return None
    if row is None or row.parent_project_id is None:
        return None
    base = base_id or str(row.parent_project_id)
    return row if F.is_bundle_owned(row, bundle_id=bundle_id, base_uuid=base) else None


def _fork_present(fork: Mapping | None, bundle_id: str, storage_dir) -> bool:
    """True when the fork is still in the index, its row is this bundle's,
    and its folder is the job's and is there."""
    from pathlib import Path

    from db import session as _db
    from services import project_registry

    if fork is None:
        return False
    with _db.SessionLocal() as db:
        row = _fork_by_id(db, fork, bundle_id)
        if row is None:
            return False
        fork_dir = Path(project_registry.project_dir(row))
    return fork_dir.is_dir() and fork_dir.resolve() == Path(storage_dir).resolve()


def _finish(base_dir, bundle_id: str, run_id: str) -> None:
    def change(idx: dict) -> None:
        run = idx.get("run") or {}
        if run.get("run_id") != run_id or run.get("status") != "running":
            return
        failed = [s for s, v in run["steps"].items() if v.get("status") != "done"]
        # A run with a failed future never reads as a plain "done" (GK B d):
        # its own status, and each failed future with its reason as data.
        run.update(
            status=DONE_WITH_FAILURES if failed else "done",
            finished_at=_now(),
            reason=(f"futures {', '.join(failed)} did not finish" if failed else None),
            failed=[
                {
                    "slot": int(s),
                    "status": run["steps"][s].get("status"),
                    "error_kind": run["steps"][s].get("error_kind"),
                    "reason": run["steps"][s].get("reason"),
                }
                for s in failed
            ],
        )

    _update(base_dir, bundle_id, change)


def job_cancelled(job) -> None:
    """The queue cancelled this fork's job before it ran: stop the run."""
    spec = _spec(job)
    with _LOCK:
        got = _current(spec.get("base_dir"), spec) if spec.get("base_dir") else None
        if not got:
            return
        _stop(
            spec["base_dir"],
            got[0]["bundle_id"],
            got[1]["run_id"],
            status="aborted",
            reason=_GONE_REASON,
        )


def chain_failed(job) -> None:
    """`chain` raised: no next fork will be queued, so stop the run."""
    spec = _spec(job)
    with _LOCK:
        try:
            idx = read(spec.get("base_dir")) if spec.get("base_dir") else None
        except B.BundleError:
            logger.warning(
                "scenario bundle: run of job %s not stopped, its index is unreadable",
                job.id,
                exc_info=True,
            )
            return
        run = (idx or {}).get("run") or {}
        if run.get("run_id") == spec.get("run_id"):
            _stop(
                spec["base_dir"],
                idx["bundle_id"],
                run["run_id"],
                status="aborted",
                reason=_UNQUEUED_REASON,
            )
