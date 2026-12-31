"""
The one place the solve queue touches the database.

The dispatcher runs on a worker thread with no request, no user and no session,
and `services/solve_queue.py` deliberately imports no ORM — the module is pure
threading and bookkeeping. This module is the seam: every function opens its own
short-lived `SessionLocal()`, commits, and NEVER raises. A database hiccup must
degrade the queue to its pre-durability behaviour, not fail a solve that is
already running.

The prior design note that `_run_job` never touches the DB is relaxed here, and
deliberately: without a terminal write, every completed job stays `running` in
the table and boot reconciliation would mark it `interrupted`. The isolation the
note protected is preserved by keeping the ORM out of `solve_queue.py` and
behind this seam.
"""
from __future__ import annotations

import json
import logging
import os
import stat
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timezone
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)

# Kept in sync with `services/solve_queue._TERMINAL` by
# `tests/test_solve_jobs_table.py` rather than imported: this module is the
# ORM seam and deliberately imports nothing from the queue at module level.
_TERMINAL = ("completed", "failed", "aborted", "interrupted")


def _dt(epoch: float | None) -> datetime | None:
    """`SolveJob` timestamps are `time.time()` floats; the column is tz-aware."""
    return None if epoch is None else datetime.fromtimestamp(epoch, tz=timezone.utc)


def _capture_json(job: Any) -> str | None:
    """HH-10 (study harness 05): the job's captured-input record, as JSON."""
    capture = getattr(job, "capture", None)
    return json.dumps(capture, sort_keys=True) if capture is not None else None


def record_enqueued(
    job: Any, *, enqueued_by_user_id: uuid.UUID | None, solver_config_json: str | None
) -> None:
    """
    Insert the row for a freshly created job.

    TWO CLASSES OF FAILURE, HANDLED DIFFERENTLY ON PURPOSE.

    An OPERATIONAL failure — the table not migrated yet in web mode, the SQLite
    file locked, the connection dropped — is logged and swallowed. Durability is
    an upgrade to the queue, not a precondition for solving, and refusing an
    enqueue because a bookkeeping write failed would make a new feature able to
    break the old one.

    A PROGRAMMING failure is not swallowed. `except Exception` here would have
    hidden the exact defect this whole plan exists to stop: an id of the wrong
    type binds into `Uuid(as_uuid=True)`, whose bind processor calls
    `value.hex`, and the resulting `AttributeError` would be logged as an
    operational blip while every row silently went unwritten — a silent
    data-loss mode wearing a log line. So the catch is narrowed to
    `SQLAlchemyError`, and BOTH uuid columns this function writes — `job.id`
    AND `enqueued_by_user_id` — are type-checked UP FRONT, before SQLAlchemy
    can wrap the mistake in a `StatementError` that the narrowed catch would
    then swallow anyway. `enqueued_by_user_id` binds into the same
    `Uuid(as_uuid=True)` processor as `job.id`; a caller passing a `str` or an
    `int` here (a dashed-string user id off a serialized payload, say) hits
    the exact `value.hex` -> `AttributeError` -> swallowed-and-logged path
    this module exists to close, one column over from the one already guarded.
    """
    if not isinstance(job.id, uuid.UUID):
        raise TypeError(
            f"solve_jobs.id is a UUID column; got {type(job.id).__name__} "
            f"({job.id!r}). A SolveJob must carry a uuid.UUID id."
        )
    if enqueued_by_user_id is not None and not isinstance(enqueued_by_user_id, uuid.UUID):
        raise TypeError(
            "solve_jobs.enqueued_by_user_id is a UUID column; got "
            f"{type(enqueued_by_user_id).__name__} ({enqueued_by_user_id!r}). "
            "Pass a uuid.UUID or None."
        )
    try:
        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            db.add(SolveJobRow(
                id=job.id,
                project_id=job.project_id,
                project_key=job.project_key,
                storage_dir=job.storage_dir,
                kind=getattr(job, "kind", None),
                status=job.status,
                enqueued_by_user_id=enqueued_by_user_id,
                solver_config=solver_config_json,
                capture=_capture_json(job),
                enqueued_at=_dt(job.enqueued_at) or datetime.now(tz=timezone.utc),
            ))
            db.commit()
    except SQLAlchemyError:
        # Operational only. A programming error reaches the caller.
        logger.exception("solve_job_store: could not persist job %s", getattr(job, "id", None))


def record_status(job: Any) -> bool:
    """Mirror `job`'s status into its row (`_record_status`); a terminal status
    is then announced to the queue's job listeners (live-voice 11e), landed or
    not: the live job is terminal either way, and readers re-read its view."""
    landed = _record_status(job)
    if getattr(job, "status", None) in _TERMINAL:
        from services.solve_queue import notify_job

        notify_job("terminal", job)
    return landed


def _record_status(job: Any) -> bool:
    """
    Mirror a job's current status + result onto its row. Best-effort.

    Returns whether the mirror actually COMMITTED — True only on the write
    that reaches `db.commit()`. False covers every way the mirror did not
    land: the row is missing, the terminal→live regression guard skipped the
    write, or the session raised. This does not change the "never fail a
    solve" contract below — the caller still gets a plain bool back, never an
    exception — it only gives callers that need to know (`abort()`,
    `cancel_if_queued()`) a way to notice and log a silent divergence instead
    of asserting success unconditionally.

    Broad `except Exception` here, unlike `record_enqueued`, and the asymmetry
    is deliberate rather than an oversight: this runs inside a solver worker's
    `finally`, where an escaping exception would replace the job's real outcome
    with a bookkeeping traceback. `_run_job`'s own try/except around this call
    already logs it at `exception` level, so a programming error is loud without
    being fatal — which is the property `record_enqueued` gets by re-raising,
    reached the other way round.

    Called on the running claim and again from `_run_job`'s `finally`, so a
    process that dies mid-solve leaves the row at `running` — which is exactly
    what boot reconciliation reads to mark it `interrupted`.
    """
    try:
        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            row = db.get(SolveJobRow, job.id)
            if row is None:
                return False
            if row.status in _TERMINAL and job.status not in _TERMINAL:
                # A terminal row never regresses to a live status. `abort()`
                # mirrors a job it read as `running` OUTSIDE the queue's lock,
                # so its commit can land AFTER the worker's terminal commit —
                # unguarded, that stale mirror left a finished job's row at
                # `running`, and the next boot flipped it to `interrupted`,
                # discarding the objective it actually produced. Terminal →
                # terminal stays allowed (a re-mirror of the same state is
                # idempotent); a genuine re-run is a NEW row by design (R31).
                return False
            row.status = job.status
            row.objective = job.objective
            row.solve_time = job.solve_time
            row.condition = job.condition
            row.error = job.error
            row.capture = _capture_json(job)
            row.started_at = _dt(job.started_at)
            row.finished_at = _dt(job.finished_at)
            db.commit()
            return True
    except Exception:  # noqa: BLE001 — a bookkeeping failure must not fail a solve
        logger.exception("solve_job_store: could not update job %s", getattr(job, "id", None))
        return False


def load_job(job_id: uuid.UUID) -> dict | None:
    """
    One row by id, as the same plain dict shape `load_by_status` returns, or
    None. Never raises — an unreadable table means "no such row", matching the
    rest of this module.

    Exists for the detail routes (`/log_history`, `/log_stream`, `/abort`):
    the listing merges persisted-only TERMINAL rows in (Task 16a), so an id it
    serves must also resolve when the caller clicks it — resolving through
    `solve_queue.get_job` alone answered the existence-oracle 404 for every
    `interrupted` job after a restart, indistinguishable from a bad id.

    `enqueued_by_user_id` (Task 21 fix round 1) exists here for the same
    reason: `routers.solve_queue.dismiss_job` needs to answer "who owns
    this?" for a job that isn't resident in `_jobs` — every `interrupted`
    job after a restart, and any terminal job from before the last restart —
    and this dict is the only thing it can ask.
    """
    try:
        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            r = db.get(SolveJobRow, job_id)
            if r is None:
                return None
            return {
                "id": r.id,
                "project_id": r.project_id,
                "project_key": r.project_key,
                "storage_dir": r.storage_dir,
                "kind": r.kind,
                "status": r.status,
                "solver_config": r.solver_config,
                "capture": json.loads(r.capture) if r.capture else None,
                "objective": r.objective,
                "solve_time": r.solve_time,
                "condition": r.condition,
                "error": r.error,
                "enqueued_at": r.enqueued_at,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "enqueued_by_user_id": r.enqueued_by_user_id,
            }
    except Exception:  # noqa: BLE001 — an unreadable table means "no such row"
        logger.exception("solve_job_store: could not load job %s", job_id)
        return None


def load_by_status(
    statuses: tuple[str, ...],
    *,
    limit: int | None = None,
    project_key_prefix: str | None = None,
    strict: bool = False,
) -> list[dict]:
    """
    Rows in any of `statuses`, as plain dicts.

    `project_key_prefix`, when given, restricts rows to `project_key`s
    starting with it — the caller's `org_uuid:` half. It exists for the
    LISTING's capped history read: capping globally and filtering visibility
    afterwards let one org's volume evict another org's entire history from
    the panel (all the victim gained in exchange was rows that render fully
    redacted for them). Boot reconciliation and `clear_finished` never pass
    it — those are deliberately process-global.

    Dicts rather than ORM objects so the caller (the dispatcher, a worker
    thread — or the listing route, this module's second caller as of the
    read-side merge in `routers/solve_queue.py`) never holds a detached
    instance whose session is gone.

    Carries every column `SolveJob.to_public()` needs (Task 16a): boot
    reconciliation only ever reads `id` / `project_id` / `project_key` /
    `storage_dir` / `solver_config` / `enqueued_at` off the returned dicts
    (via `.get()`, so extra keys are inert to it), but the listing's merge
    also needs `objective` / `solve_time` / `condition` / `error` /
    `started_at` / `finished_at` to show a persisted TERMINAL job with its
    real result rather than blanks. One query, reused, not a second path.

    UNBOUNDED and OLDEST FIRST by default (`limit=None`). This is boot
    reconciliation's contract — its only caller — and it must see EVERY
    matching row (every `running` row to flip, every `queued` row to resume),
    never a capped recent slice; the ordering happens to not matter to it, but
    is left exactly as it always was so nothing about that path changes.

    `limit`, when given, switches to NEWEST first (`ORDER BY enqueued_at
    DESC`) before capping — the shape `routers/solve_queue.py::_merged_jobs`
    needs (Task 16a review round 1, Important 3): that call sits behind a
    listing polled every 1.5s while a job is active, and an unbounded query
    there would grow O(every terminal job the process has ever recorded) on
    EVERY poll for the life of the process. The caller re-sorts ascending for
    display afterwards; this only bounds what leaves the database.
    """
    try:
        from sqlalchemy import select

        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            stmt = select(SolveJobRow).where(SolveJobRow.status.in_(statuses))
            if project_key_prefix is not None:
                stmt = stmt.where(SolveJobRow.project_key.startswith(project_key_prefix))
            if limit is None:
                stmt = stmt.order_by(SolveJobRow.enqueued_at)
            else:
                stmt = stmt.order_by(SolveJobRow.enqueued_at.desc()).limit(limit)
            rows = db.scalars(stmt).all()
            return [
                {
                    "id": r.id,
                    "project_id": r.project_id,
                    "project_key": r.project_key,
                    "storage_dir": r.storage_dir,
                    # NULL for every row written before the column: `restore`
                    # reads that as a network solve, which is what they are.
                    "kind": r.kind,
                    "status": r.status,
                    "solver_config": r.solver_config,
                    "capture": json.loads(r.capture) if r.capture else None,
                    "objective": r.objective,
                    "solve_time": r.solve_time,
                    "condition": r.condition,
                    "error": r.error,
                    "enqueued_at": r.enqueued_at,
                    "started_at": r.started_at,
                    "finished_at": r.finished_at,
                    # For the listing's `can_dismiss`. A persisted-only row —
                    # every `interrupted` job after a restart, and any terminal
                    # job from before the last one — has no in-memory `SolveJob`
                    # to read the owner off, and those are precisely the rows a
                    # user wants to clear. Answering from `_jobs` alone would
                    # report every one of them un-dismissable while
                    # `POST /dismiss` accepted them. Free here: same query,
                    # same row, no extra round trip. Boot reconciliation reads
                    # this dict via `.get()`, so the extra key is inert to it.
                    "enqueued_by_user_id": r.enqueued_by_user_id,
                }
                for r in rows
            ]
    except Exception:  # noqa: BLE001 — an unreadable table means "nothing to restore"
        logger.exception("solve_job_store: could not load jobs by status %s", statuses)
        if strict:
            # Issue 04 S5 (N4): a caller deciding whether a job is still
            # active must not read an unreadable table as "none".
            raise
        return []


#: How many recent completed rows `load_completed_runs` reads per project+kind.
COMPLETED_RUNS_LIMIT = 50


def _as_utc(value: datetime | None) -> datetime | None:
    """A column value as UTC. SQLite reads `DateTime(timezone=True)` back naive;
    every writer here stamps UTC (`_dt`), so naive means UTC at this seam."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def load_completed_runs(project_key: str, kind: str) -> list[dict]:
    """
    The latest `completed` rows of one project and kind, newest first, for the
    run estimate (`services.run_estimate`). Never raises: an unreadable table
    means "no history", which the estimate reports as unknown.
    """
    try:
        from sqlalchemy import select

        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            stmt = (
                select(SolveJobRow)
                .where(
                    SolveJobRow.project_key == project_key,
                    SolveJobRow.kind == kind,
                    SolveJobRow.status == "completed",
                    SolveJobRow.finished_at.is_not(None),
                )
                .order_by(SolveJobRow.finished_at.desc())
                .limit(COMPLETED_RUNS_LIMIT)
            )
            return [
                {
                    "id": r.id,
                    "status": r.status,
                    "solver_config": r.solver_config,
                    "started_at": _as_utc(r.started_at),
                    "finished_at": _as_utc(r.finished_at),
                }
                for r in db.execute(stmt).scalars()
            ]
    except Exception:  # noqa: BLE001 — an unreadable table means "no history"
        logger.exception("solve_job_store: could not load completed runs for %s", kind)
        return []


def delete_jobs(ids: Iterable[uuid.UUID]) -> int | None:
    """
    Delete rows by id. Returns the number of rows deleted, or None when the
    delete FAILED. Best-effort — never raises.

    The return value is load-bearing: `clear_finished` reports a count to a
    super-admin, and it used to report every id it had intended to delete
    whether or not the delete landed. On a database error the caller was told
    "removed N" while the rows survived and the next listing pulled them
    straight back — and `clear_finished`'s own docstring claimed the number
    was what "actually" left the table. None means "nothing is known to have
    gone", which is what the caller needs in order to say so.

    The only caller is `SolveQueue.clear_finished()`. That is a super-admin,
    process-wide "wipe the terminal jobs" action — and once the listing route
    merges persisted TERMINAL rows back in (Task 16a), removing a job from
    `_jobs` alone is not enough: the very next `GET /api/simulation/queue`
    would pull the same row straight back out of `solve_jobs` and clear_finished
    would silently stop doing anything the caller could observe. So the row
    itself has to go too.

    Deliberately NOT how per-user dismissal works (`dismissed_by_user_id`,
    a later task): that is a per-user flag on a row that survives, because one
    user hiding a job must not affect another user's — or a future requeue's —
    view of it. `clear_finished` is the one place a row is actually deleted,
    matching its existing "empties the queue for every organization" contract.
    """
    id_list = list(ids)
    if not id_list:
        return 0
    try:
        from sqlalchemy import delete

        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            result = db.execute(
                delete(SolveJobRow).where(SolveJobRow.id.in_(id_list))
            )
            db.commit()
        rowcount = getattr(result, "rowcount", None)
        # A driver that does not report `rowcount` returns -1; treat the
        # delete as having landed (it committed) but say nothing false about
        # how many rows it took.
        return len(id_list) if rowcount is None or rowcount < 0 else int(rowcount)
    except Exception:  # noqa: BLE001 — bookkeeping must not fail the clear
        logger.exception("solve_job_store: could not delete jobs %s", id_list)
        return None


def record_dismissed(job_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Persist a dismissal so it survives a restart and reaches other devices."""
    try:
        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            row = db.get(SolveJobRow, job_id)
            if row is None:
                return
            row.dismissed_by_user_id = user_id
            db.commit()
    except Exception:  # noqa: BLE001 — a dismissal is a view preference, not data
        logger.exception("solve_job_store: could not record dismissal of %s", job_id)


def load_dismissed_ids(user_id: uuid.UUID) -> set:
    """
    Every job id `user_id` has dismissed, straight off the table. Never
    raises — an unreadable table means "nothing persisted", matching the rest
    of this module.

    Exists for `SolveQueue.dismissed_ids_for` (Ruling 2 of Task 21): a
    dismissal recorded only in `_jobs` would evaporate the instant a job's id
    fell out of memory — every `interrupted` job after a restart, or any
    terminal job from before the last restart, is served to the listing
    exclusively from this table (`_merged_jobs`), never re-admitted to
    `_jobs`. Reading the persisted flag here is what keeps a dismissal in
    effect after a restart.
    """
    try:
        from sqlalchemy import select

        from db.models import SolveJobRow
        from db.session import SessionLocal

        with SessionLocal() as db:
            stmt = select(SolveJobRow.id).where(
                SolveJobRow.dismissed_by_user_id == user_id
            )
            return set(db.scalars(stmt).all())
    except Exception:  # noqa: BLE001 — an unreadable table means "nothing dismissed"
        logger.exception("solve_job_store: could not load dismissed ids for %s", user_id)
        return set()


def reconcile_on_boot() -> tuple[int, int]:
    """
    Bring the persisted queue back after a restart. Returns `(interrupted, resumed)`.

    Two rules, and the asymmetry between them is the point:

      * every job left `running` becomes `interrupted` and is NEVER re-enqueued.
        The process died under it; nobody stopped it. Auto-retrying is what
        would let a job that crashed the process crash-loop the boot.
      * every job left `queued` is re-enqueued under its own id and the
        dispatcher starts. That is the walk-away promise: a batch queued at
        18:00 survives a restart at 18:05. The exception is a queued job whose
        `storage_dir` is gone (a study fork swept at startup, a project
        deleted on disk): it is marked `failed` with
        `STORAGE_MISSING_CONDITION` and not restored, because the worker
        could only fail it as an untyped `FileNotFoundError`.

    NEVER RAISES. Called from `lifespan`, where `ensure_schema` is local-mode
    only — in web mode Alembic is somebody else's deployment step, so the table
    may legitimately not exist yet, and a boot that dies on a missing table is a
    worse outcome than a queue that starts empty.
    """
    interrupted = 0
    resumed = 0
    storage_missing = 0
    unknown_kind = 0
    try:
        from db.models import SolveJobRow
        from db.session import SessionLocal
        from services.solve_queue import KIND_SOLVE, KINDS, solve_queue

        running = load_by_status(("running",))
        if running:
            with SessionLocal() as db:
                for row in running:
                    orm = db.get(SolveJobRow, row["id"])
                    if orm is None:
                        continue
                    orm.status = "interrupted"
                    orm.finished_at = datetime.now(tz=timezone.utc)
                    orm.condition = "process_exited"
                    interrupted += 1
                db.commit()

        for row in load_by_status(("queued",)):
            if (row.get("kind") or KIND_SOLVE) not in KINDS:
                _fail_unknown_kind(row)
                unknown_kind += 1
                continue
            if _storage_dir_gone(row):
                _fail_storage_missing(row)
                storage_missing += 1
                continue
            _job, created = solve_queue.restore(row)
            if created:
                resumed += 1
    except Exception:  # noqa: BLE001 — R26: this must never fail the boot
        logger.exception("solve-queue boot reconciliation failed; continuing without it")
        return interrupted, resumed
    try:
        # DC 32 PR2 (GK B (112) K2): a feedback run whose job died with the
        # process ends `interrupted` once its lease has expired; one still
        # leased is left for a later read (`feedback_run.settle`).
        from services.solve_queue import KIND_CHAIN_FEEDBACK
        from services.study_chain import feedback_run
        for row in running:
            if row.get("kind") != KIND_CHAIN_FEEDBACK or not row.get("storage_dir"):
                continue
            try:
                feedback_run.settle(row["storage_dir"])
            except Exception:  # noqa: BLE001 — one unreadable log keeps no other from its end
                logger.exception("solve-queue boot reconciliation: a feedback run was not settled")
    except Exception:  # noqa: BLE001 — never fail the boot over a feedback log
        logger.exception("solve-queue boot reconciliation: feedback runs not settled")
    try:
        # The steps of an integrated design whose job died with the process say so.
        from services.integrated_design import run as design
        from services.solve_queue import KIND_INTEGRATED_DESIGN
        for row in running:
            if row.get("kind") != KIND_INTEGRATED_DESIGN or not row.get("storage_dir"):
                continue
            try:
                design.settle(row["storage_dir"], row.get("project_key"))
            except Exception:  # noqa: BLE001 — one unreadable project keeps no other from its end
                logger.exception("solve-queue boot reconciliation: a design was not settled")
    except Exception:  # noqa: BLE001 — never fail the boot over a design
        logger.exception("solve-queue boot reconciliation: designs not settled")
    try:
        # HH-10 (study harness 05, C6g): captures no live job names.
        from services import solve_capture
        live = {str((row.get("capture") or {}).get("id")) for row in load_by_status(("queued", "running"))
                if row.get("capture")}
        solve_capture.sweep(live, min_age_s=solve_capture.SWEEP_MIN_AGE_S)
    except Exception:  # noqa: BLE001 — never fail the boot over a cleanup
        logger.exception("solve-queue boot reconciliation: capture sweep failed")
    logger.info(
        "solve-queue boot reconciliation: %d job(s) marked interrupted, %d resumed, "
        "%d failed (project directory gone), %d failed (unknown job kind)",
        interrupted, resumed, storage_missing, unknown_kind,
    )
    return interrupted, resumed


#: The `condition` a queued job gets at boot when its project directory is
#: gone (a study fork swept while the process was down, a project deleted on
#: disk). Typed, so the listing says why, instead of the worker's untyped
#: `FileNotFoundError` under `queue_error` (gate S9 [N6]).
STORAGE_MISSING_CONDITION = "project_storage_missing"


def _storage_dir_gone(row: dict) -> bool:
    """
    True when the row names a `storage_dir` that is provably not a directory.

    Only a stat that answers "no such path" (`FileNotFoundError`, or
    `NotADirectoryError` for a path under a file) or a path that is not a
    directory counts. A stat that fails for any other reason (the macOS
    privacy gate before the projects root is granted, an unmounted volume,
    EACCES on a parent) leaves the job to be restored as before: that
    directory may come back (gate F1 BC-F1-2, the fork sweep's "unreadable
    is not absent"). A row with no `storage_dir` (a foreground or hand-made
    job) is not judged.
    """
    storage_dir = row.get("storage_dir")
    if not storage_dir:
        return False
    try:
        st = os.stat(storage_dir)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        logger.warning(
            "solve-queue boot reconciliation: storage_dir %r of job %s cannot be "
            "read; restoring the job", storage_dir, row.get("id"))
        return False
    return not stat.S_ISDIR(st.st_mode)


def _fail_unknown_kind(row: dict) -> None:
    """
    Mark a queued row whose kind this build does not know `failed` with
    `UNKNOWN_KIND_CONDITION` (SC-00 N, D04). It is never restored, so it can
    never fall through to an electrical solve.
    """
    from db.models import SolveJobRow
    from db.session import SessionLocal
    from services.solve_queue import UNKNOWN_KIND_CONDITION

    with SessionLocal() as db:
        orm = db.get(SolveJobRow, row["id"])
        if orm is None:
            return
        orm.status = "failed"
        orm.finished_at = datetime.now(tz=UTC)
        orm.condition = UNKNOWN_KIND_CONDITION
        orm.error = (
            f"This queued job has kind {row.get('kind')!r}, which this version "
            "cannot run, so it was not started."
        )
        db.commit()
    logger.warning(
        "solve-queue boot reconciliation: job %s for project %r failed — unknown kind %r",
        row["id"], row.get("project_id"), row.get("kind"),
    )


def _fail_storage_missing(row: dict) -> None:
    """
    Mark the persisted row `failed` with `STORAGE_MISSING_CONDITION`.

    It is never restored: there is nothing on disk to solve.
    """
    from db.models import SolveJobRow
    from db.session import SessionLocal

    with SessionLocal() as db:
        orm = db.get(SolveJobRow, row["id"])
        if orm is None:
            return
        orm.status = "failed"
        orm.finished_at = datetime.now(tz=UTC)
        orm.condition = STORAGE_MISSING_CONDITION
        orm.error = (
            "The project's directory no longer exists, so this queued solve "
            "cannot run. Queue it again from the project if it still exists."
        )
        db.commit()
    logger.warning(
        "solve-queue boot reconciliation: job %s for project %r failed — its "
        "storage_dir %r is gone", row["id"], row.get("project_id"), row.get("storage_dir"),
    )
