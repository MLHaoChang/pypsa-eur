"""
Sequential multi-project solve queue (Phase A / capability C1).

The user can queue several saved projects; they solve one after another,
unattended, and their results are persisted to disk so they survive without the
project being foreground. This is the "open multiple projects and solve in a
sequential fashion" headline value.

DESIGN — per-project context (B4.3, supersedes the swap-based single slot).
It no longer drains jobs through the foreground slot
(the old `load_project(id) -> run_simulation(active) -> save_project(id)`
pipeline, which co-opted the active `_active` context and its module-global
`_state`). Each job is solved on ITS OWN `ProjectContext` so the foreground —
a possibly-DIFFERENT project the user is editing — is never touched:

    active project (project_id == active id) → solve the RESIDENT instance in
        place (unsaved foreground edits included);
    other project → `build_context()` (own network + own mutation_lock + own
        solver_state) → `_hydrate_context_from_disk` → run_simulation →
        `_save_context(ctx, …)` — the active foreground ctx stays put.

The plumbing that makes this work, all per-context: `ctx.network` /
`ctx.mutation_lock` are passed to `run_simulation`; lifecycle + side-results are
written via a `ctx_state_update` sink onto `ctx.solver_state` (not the foreground
`_state`); `PyPSAService.solving_context(ctx)` retargets the transient-row
registry to the solving ctx; `_save_context` is the ctx-parameterised save (the
public `save_project` is a thin active-ctx wrapper over it). The netCDF I/O lock
stays GLOBAL — it guards process-global HDF5 state, so a background save and a
foreground save can't race on the file even though their mutation locks differ.

The integrated design is not in this order: it has a thread and a queue of its own.

Serialization: `PYPSA_GUI_MAX_CONCURRENT_SOLVES` (default 1) dispatcher threads
share one `queue.Queue` of job ids and pop it strictly FIFO. At the default the
behaviour is exactly what it always was — one job runs to completion (or abort)
before the next is popped. Above it, several run at once, which is safe because
the protection was never "one job at a time": it is
`PyPSAService._netcdf_io_lock`, a single process-global lock that serialises
every netCDF read and write because netCDF4/h5py share thread-unsafe HDF5 state.
That lock is narrower than the old claim — it guards the FILE I/O, not the
solve — and each job already runs on its own `ProjectContext` with its own
`mutation_lock`, which `build_context` guarantees ("that distinctness IS the
concurrency").

Known Phase-A limitation (documented, not fenced): a foreground `/run` started
concurrently with a queued solve of the SAME project both claim that one ctx's
`solver_state` (the resident in-place path) — the last writer wins. The save
path's identity guard (`expect=`) plus `_save_context`'s `_solver_in_flight_ctx`
gate still prevent a wrong-project overwrite, so the worst case is a redundant
solve — acceptable for the walk-away batch model.
"""
from __future__ import annotations

import json
import logging
import os
import contextlib
import pathlib
import queue
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import timezone
from typing import Any
from services import solve_snapshot
from services.failure_taxonomy import classify_failure

logger = logging.getLogger(__name__)

# How many jobs may solve at once. Overridable via env at import time, matching
# the `PYPSA_GUI_RESIDENT_CAP` precedent (`services/pypsa_service.py:52`) rather
# than the `PYPSAGUI_` prefix `app_paths` uses.
#
# DEFAULT 1, and the default is the contract: at 1 this module behaves exactly
# as it did before the pool existed, which is what makes raising it an opt-in
# rather than a silent change to everyone's queue.
MAX_CONCURRENT_SOLVES: int = int(os.environ.get("PYPSA_GUI_MAX_CONCURRENT_SOLVES", "1"))

#: How long `reset_for_tests` waits for aborted jobs to unwind. A test solve
#: aborts in well under a second; the bound only stops a job that ignores its
#: stop event from hanging the suite.
_RESET_JOIN_TIMEOUT_S = 30.0
# Queue item that tells one dispatcher thread to exit (test pool shrink).
_RETIRE = object()


def _row_epoch(value: Any) -> float:
    """
    A `SolveJobRow` timestamp column, as a `time.time()`-style epoch float.

    SQLite's `DateTime(timezone=True)` reads back a NAIVE datetime (SQLite has
    no timezone-aware storage) even though every writer stamps it with
    `datetime.now(tz=timezone.utc)` / `datetime.fromtimestamp(..., tz=
    timezone.utc)`. `datetime.timestamp()` on a naive value silently assumes
    LOCAL time rather than UTC — no exception, just a wrong epoch shifted by
    the machine's UTC offset. Treat a naive value as UTC before converting;
    a genuinely tz-aware value (a non-SQLite backend) is unaffected either way.
    """
    if value is None or not hasattr(value, "timestamp"):
        return time.time()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


# A job in one of these states is finished and won't be processed (or re-aborted).
# `interrupted` is one of them: the process died under a running job and nobody
# stopped it. It is a distinct FACT from `aborted` (which means a user did), but
# it is finished all the same, so `clear_finished`, `_position_locked` and the
# dispatcher's pop-time re-check all treat it exactly like the other three.
_TERMINAL = ("completed", "failed", "aborted", "interrupted")

# live-voice 11e: who hears that a job was handed to a caller ("handed": every
# enqueue, a duplicate's existing job included) or that a terminal status was
# recorded ("terminal": `solve_job_store.record_status`, which writes every
# terminal status). Listeners run outside the queue's lock; a listener's fault
# is logged and never fails an enqueue or a solve.
_JOB_LISTENERS: list = []


def add_job_listener(fn) -> None:
    if fn not in _JOB_LISTENERS:
        _JOB_LISTENERS.append(fn)


def notify_job(event: str, job: SolveJob) -> None:
    for fn in list(_JOB_LISTENERS):
        try:
            fn(event, job)
        except Exception:  # noqa: BLE001 - a listener must not fail the queue
            logger.exception("solve_queue: job listener failed on %s %s", event, getattr(job, "id", None))

# What a job RUNS. The queue owns one dispatcher thread, one status vocabulary
# and one abort; a second job system would duplicate all three, which the
# gridspine spec rules out ("the backend wraps drivers in the existing solve
# queue — same status/abort machinery, no second job system"). So the job says
# what it is and `_run_job` picks the runner.
#
# NULL/absent means `solve`: rows written before the column, and every job any
# existing caller creates, are network solves.
KIND_SOLVE = "solve"
KIND_GRIDSPINE = "gridspine"
# The campus electrical study of a hub project (E2E demo plan 2026-10-14, D1):
# it reads the SAVED network and writes under the project directory, like a
# GridSpine study. Its run settings ride as the job's `solver_config_json`.
KIND_CAMPUS = "campus"
# A renewable-profile generation (spec: profile generator, Task 6): the runner
# (`services/profile_gen/job.py`) downloads/prepares weather data and writes a
# PENDING artifact under the project's storage_dir — it never touches a
# network. The spec rides as the job's `solver_config_json`, like campus.
KIND_PROFILE_GEN = "profile_gen"
# A site-scene Blender run (issue 06, Q-SS-2): `site_scene/blender_job.py` runs
# the pinned Blender in its container wrapper on the native export GLB and
# stores a download-only artifact under the project directory. It never
# touches a network or the scene. The site id rides as `solver_config_json`.
KIND_BLENDER_SCENE = "blender_scene"
# One step of the investment case's sensitivities (business-case 20,
# TRIAGE-1201): `services/ic_sensitivity.py` re-solves a copy of the
# SAVED project with one driver changed and prices the case on it; it writes
# only `investment_sensitivity.json`, never the network or a run record. The
# step (run id, step key) rides as `solver_config_json`; the next step is
# queued when this one has finished (GK B (80): chained, never all at once).
KIND_IC_SENSITIVITY = "ic_sensitivity"
# One fork of a scenario bundle (DC chain 31): `study_chain/bundle_run.py`
# runs the chain on the fork's SAVED project and writes its stage records and
# its planning table; it never touches the base. The run id, the base folder
# and the fork's slot ride as `solver_config_json`; the next fork is queued
# when this one has finished, as the sensitivities chain.
KIND_SCENARIO_BUNDLE = "scenario_bundle"
# One fork of a mix comparison (DC chain 21): the same lifecycle and runner as
# the scenario bundle (`bundle_run.Family`), under its own index and kind.
KIND_MIX_COMPARISON = "mix_comparison"
# The study chain's feedback loop (DC 32 PR2): `study_chain/feedback_run.py`
# runs plan → RAM → dispatch rounds on a private copy of the SAVED project and
# writes only the study chain's feedback log, its planning attempt and, when it
# converges, its planning record. The run id, the request and the bound input
# fingerprint ride as `solver_config_json`. One job is the whole run.
KIND_CHAIN_FEEDBACK = "chain_feedback"
# The integrated design of a project (P0): `integrated_design/run.py` works on
# a private copy of the SAVED project and writes only the study chain's
# `design` part. One job is the whole run.
KIND_INTEGRATED_DESIGN = "integrated_design"
KINDS = (KIND_SOLVE, KIND_GRIDSPINE, KIND_CAMPUS, KIND_PROFILE_GEN, KIND_BLENDER_SCENE,
         KIND_IC_SENSITIVITY, KIND_SCENARIO_BUNDLE, KIND_MIX_COMPARISON, KIND_CHAIN_FEEDBACK,
         KIND_INTEGRATED_DESIGN)
# Kinds that are steps of a chained run, not runs of their project: they
# record no run evidence (business-case 20, GK B (80) C1). The feedback loop
# and the integrated design write no run of the project either: their solves
# are private copies.
CHAINED_KINDS = (KIND_IC_SENSITIVITY, KIND_SCENARIO_BUNDLE, KIND_MIX_COMPARISON, KIND_CHAIN_FEEDBACK,
                 KIND_INTEGRATED_DESIGN)

# Any other kind is refused, never run as a solve (SC-00 N, decision D04): a
# kind added by a later build, or a corrupt row, must not fall through to
# `_run_solve_job`. The value is the job error/condition, not a tool error kind.
UNKNOWN_KIND_CONDITION = "unknown_job_kind"


def check_kind(kind: str) -> None:
    """Raise `ValueError` naming `UNKNOWN_KIND_CONDITION` unless `kind` is in `KINDS`."""
    if kind not in KINDS:
        raise ValueError(f"{UNKNOWN_KIND_CONDITION}: {kind!r} is not one of {KINDS}")


def _capture_public(record: dict) -> dict:
    from services import solve_capture
    return solve_capture.public(record)



@contextlib.contextmanager
def _owning_org(project_key: str | None, requested_by=None):
    """Bind the change log to the org and project a job was queued for, never the
    foreground's (the dispatcher thread has no request, so the active context
    is the process foreground). Every route queues an `org:uuid` key, local
    mode included (its one org). A key with no org (a hand-made job's name, or
    None) has no owner to log under, so its writes log nothing (SQ-FG). The
    author is the job's requester."""
    from services import change_log_service

    org, _, rest = (project_key or "").partition(":")
    with (change_log_service.owning_project(org, rest) if org and rest
          else change_log_service.suppressed()), change_log_service.written_by(requested_by):
        yield


class SiteLocationRefused(Exception):
    """A queued solve's project has no site location; `detail` is the typed 422
    dict of `site_location.refusal`."""

    def __init__(self, detail: dict):
        super().__init__(detail["message"])
        self.detail = detail


@dataclass
class SolveJob:
    """One queued solve of a single saved project."""

    # UUID, matching every model in `db/models.py`. Per-process integers from
    # `itertools.count(1)` made two replicas both issue id 1 — harmless while
    # ids died with the process, and not harmless once `solve_jobs` outlives it.
    id: uuid.UUID
    # Human-readable project NAME. What the UI shows and what the API has
    # always called `project_id`; kept under that key in `to_public` so the
    # frontend contract is unchanged.
    project_id: str
    # Resident-registry key (`org:uuid`) for the same project — the identity
    # the eviction protected-set and the activate guard compare against. Step 0a
    # split the two: names are unique per ORG, the registry is per PROCESS, so a
    # name is no longer an identity here.
    project_key: str | None = None
    # Authorized org-scoped storage directory, resolved at enqueue time by the
    # route that checked the caller's ACL. The dispatcher must NOT re-derive a
    # path from the name — it runs on a worker thread with no request, no user,
    # and no way to authorize anything.
    storage_dir: str | None = None
    # JSON snapshot of the SolverConfig this job was ENQUEUED with. The
    # dispatcher used to read `ctx.solver_state["solver_config"]` at RUN time,
    # so a `PUT /api/simulation/solver_config` after enqueue silently changed
    # what a queued job solved, and which config a job got depended on whether
    # the project happened to be resident. Resolved once, by the route that has
    # the request and the authorized directory. None means "fall back to the
    # context's config", which is the pre-snapshot behaviour and what a
    # hand-made job gets.
    solver_config_json: str | None = None
    # `solve` (a PyPSA network solve) or `gridspine` (a planning → dynamics
    # study). Chosen at enqueue and persisted: a restart must not turn a study
    # into a network solve.
    kind: str = KIND_SOLVE
    status: str = "queued"          # queued | running | completed | failed | aborted
    objective: Any = None
    solve_time: Any = None
    condition: Any = None
    error: str | None = None
    enqueued_at: float = 0.0
    started_at: float | None = None
    finished_at: float | None = None
    # threading.Event handed to run_simulation; set by abort() of a RUNNING job.
    stop_event: Any = None
    # True when abort() cancelled a job that was still QUEUED (skipped on pop).
    cancelled: bool = False
    # Who queued this. Stamped inside `enqueue_unique`'s `SolveJob(...)`
    # construction from the `enqueued_by_user_id` kwarg it already receives —
    # the route is the only place with an acting identity (the dispatcher has
    # no request and no user). The queue becomes auditable as a side effect:
    # before this, a shared instance could not say who started a solve.
    enqueued_by_user_id: Any = None
    # Who has hidden this row from their own listing. Only the enqueuer may
    # dismiss, so one column expresses "hidden from that user only" without a
    # join table and without touching anyone else's view.
    dismissed_by_user_id: Any = None
    # The BufferedLogQueue this job's solve wrote to. Lives for the LIFE OF THE
    # JOB, not the life of the context: the log used to be stored only on the
    # ctx (`ctx_state_update(log_queue=…)`), so it was unreachable by job id,
    # unreachable once the ctx was evicted, and overwritten by the next solve of
    # the same project. Deliberately NOT in `to_public` — it is an object, not
    # JSON, and the two log endpoints reach it through `get_log_queue`.
    log_queue: Any = None
    # HH-10 (study harness 05): the captured input an envelope-admitted solve
    # solves, `{id, dir, identity, files, exact, network_revision}`, and once
    # settled `applied` (and `reason` when not). None for every other job.
    capture: dict | None = None

    def to_public(self, position: int | None) -> dict:
        """
        JSON-safe view for the status/list endpoints. `position` is the
        1-based place in the queue for a still-queued job, else None.
        """
        return {
            "id": str(self.id),
            "project_id": self.project_id,
            "project_key": self.project_key,
            "kind": self.kind,
            "status": self.status,
            "position": position,
            "objective": self.objective,
            "solve_time": self.solve_time,
            "condition": self.condition,
            "error": self.error,
            "enqueued_at": self.enqueued_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            **({"capture": _capture_public(self.capture)} if self.capture is not None else {}),
        }


def _same_config(a: str, b: str) -> bool:
    """Equal as JSON (key order and whitespace are not a difference); raw text if either is not JSON."""
    try:
        return json.loads(a) == json.loads(b)
    except ValueError:
        return a == b


class SolveConfigConflict(Exception):
    """An active job exists for the project and the new call's solver config differs."""

    def __init__(self, existing: SolveJob):
        super().__init__("a solve with other settings is already queued or running")
        self.existing = existing


def _enqueuer_may_not_write(job: "SolveJob") -> bool:
    """True when the person who queued `job` may no longer write its project:
    they now only view it, their membership is gone, or their account is.

    Read fresh from the database at the moment the job runs; a lost membership
    fails closed like a demotion (GK B F3 on #1622). A job with no recorded
    requester or project (local mode, unkeyed jobs) is not judged here, nor is
    a deleted project.
    """
    key, requester = job.project_key, job.enqueued_by_user_id
    if not key or requester is None or ":" not in key:
        return False
    from services import project_write_gate

    return project_write_gate.requester_may_not_write(requester, key.split(":", 1)[1])


def has_own_lane(kind: str | None) -> bool:
    """Whether jobs of this kind run beside the others: on a private copy, so they hold nothing of their project."""
    return kind == KIND_INTEGRATED_DESIGN


def _tell_stopped_while_waiting(job: SolveJob) -> None:
    """A design that is stopped before it runs never reaches its runner, so its page is told here. Outside `_lock`."""
    if job.kind == KIND_INTEGRATED_DESIGN:
        from services.integrated_design import run as design

        design.stopped_while_waiting(job)


class SolveQueue:
    """FIFO dispatcher: enqueue saved projects, solve them one at a time."""

    def __init__(self) -> None:
        # Guards _jobs / _order / _running_ids / _dispatchers. Held only for
        # short bookkeeping — never across a solve (that would serialise the
        # status endpoints behind a multi-minute LP).
        self._lock = threading.Lock()
        self._jobs: dict[uuid.UUID, SolveJob] = {}
        self._order: list[uuid.UUID] = []            # insertion order, stable listing
        self._q: queue.Queue[uuid.UUID] = queue.Queue()
        # The ids currently being solved. PLURAL: `_current_id` was one slot, so
        # `reset_for_tests` could reach exactly one in-flight solve's stop event
        # and the rest bled into the next test — the precise failure its
        # docstring says it exists to prevent.
        self._running_ids: set = set()
        self._dispatchers: list[threading.Thread] = []
        # The integrated design has a lane of its own (owner decision DESIGN-QUEUE-1): one design at a time, and every
        # other job goes on beside it, also one of the same project.
        self._design_q: queue.Queue[uuid.UUID] = queue.Queue()
        self._design_ids: set = set()
        self._design_dispatcher: threading.Thread | None = None
        # Live admission control, wrapping `_lock` (NOT a second lock — a
        # `Condition` bound to an existing lock shares it, so every plain
        # `with self._lock:` critical section elsewhere is still exclusive
        # with this one). Bounding concurrency by a LIVE count check here,
        # rather than solely by how many dispatcher threads happen to be
        # alive, matters because `_ensure_dispatcher_locked` only ever tops
        # threads UP, never down: a test (or a future ops change) that raises
        # `MAX_CONCURRENT_SOLVES` and later lowers it again leaves the extra
        # thread(s) permanently alive (parked on `self._q.get()`), and without
        # this check they would keep claiming jobs at the OLD, higher
        # concurrency forever — silently breaking R33's "default behaves
        # exactly as before" guarantee for every dispatch after that point.
        self._slot_free = threading.Condition(self._lock)
        # Set by `stop_dispatching()` during a desktop quit. While set, a job
        # the dispatcher pops is left `queued` instead of started — see the
        # check in `_run_job`'s claim block for why it lives THERE.
        self._draining = threading.Event()
        # Pause gate. SET means "running"; a dispatcher worker waits on it after
        # popping and before claiming, so pausing stops the queue STARTING work
        # without touching work already in flight — a running solve is minutes
        # of solver time that a pause must not throw away. Waiting AFTER the pop
        # is what preserves FIFO across a pause: the parked worker is holding
        # the head of the queue, so resume continues exactly where it stopped.
        # DIFFERENT gate from `_draining`: `_draining` is one-way (desktop quit),
        # this is user-toggleable in both directions.
        self._resumed = threading.Event()
        self._resumed.set()

    # ── public API ──────────────────────────────────────────────────────────
    def enqueue(self, project_id: str, **kwargs: Any) -> SolveJob:
        """Queue `project_id` (see `_enqueue`); listeners hear the job was handed out."""
        job = self._enqueue(project_id, **kwargs)
        notify_job("handed", job)
        return job

    def _enqueue(
        self,
        project_id: str,
        *,
        project_key: str | None = None,
        storage_dir: str | None = None,
        solver_config_json: str | None = None,
        kind: str = KIND_SOLVE,
    ) -> SolveJob:
        """Append a job for `project_id` and ensure the dispatcher is running."""
        check_kind(kind)
        with self._lock:
            jid = uuid.uuid4()
            job = SolveJob(
                id=jid,
                project_id=project_id,
                project_key=project_key,
                storage_dir=storage_dir,
                solver_config_json=solver_config_json,
                kind=kind,
                enqueued_at=time.time(),
            )
            self._jobs[jid] = job
            self._order.append(jid)
            self._lane(kind).put(jid)
            self._ensure_dispatcher_locked()
        logger.info("solve_queue: enqueued job %s for project %r", jid, project_id)
        return job

    def enqueue_unique(self, project_id: str, **kwargs: Any) -> tuple[SolveJob, bool]:
        """See `_enqueue_unique`; listeners hear of the job handed back, new or existing."""
        job, created = self._enqueue_unique(project_id, **kwargs)
        notify_job("handed", job)
        return job, created

    def _enqueue_unique(
        self,
        project_id: str,
        *,
        project_key: str | None = None,
        storage_dir: str | None = None,
        solver_config_json: str | None = None,
        enqueued_by_user_id: Any = None,
        kind: str = KIND_SOLVE,
        capture: dict | None = None,
        refuse_config_conflict: bool = False,
    ) -> tuple[SolveJob, bool]:
        """
        Enqueue `project_id` UNLESS it already has a queued or running job.

        Returns `(job, created)`. When `created` is False the returned job is
        the existing one, untouched, and nothing was appended — `solver_config_json`
        is silently discarded in that case, so a re-enqueue of an already-active
        project can never overwrite the config the FIRST enqueue snapshotted.
        With `refuse_config_conflict=True` a re-enqueue of the same `kind`
        whose snapshot differs from the active job's raises
        `SolveConfigConflict` instead, so the caller is told its settings
        were not used. Identical (or missing) snapshots stay idempotent.

        This is the enforcement point. `enqueue` appended unconditionally and
        the one-active-job-per-project invariant lived in three separate client
        guards, each racing its own 1.5 s poll, with none at all on the
        `solve_queue_enqueue` chat tool. On these models a double click is
        minutes of wasted solve, and the second run overwrites the first's
        results.

        Identity is `project_key` (`org:uuid`) whenever the caller supplied one
        — the same identity the registry and the eviction protected-set key on,
        and the only one that survives a rename. The display name is the
        fallback, which is all a legacy unkeyed job carries.

        `solver_config_json` is a CONSTRUCTOR argument, not a post-construction
        assignment (R24). The job becomes visible to the dispatcher the moment
        `self._q.put(jid)` runs, on a background thread that is woken by that
        same call — so a caller that built the job with `SolveJob(...)` and
        only assigned `.solver_config_json` afterwards leaves a window where an
        idle dispatcher can win the race, read `solver_config_json is None`,
        and fall back to the live context — the exact defect this snapshot
        exists to close, just for one job in one narrow window. Taking it as a
        constructor argument means the job is never in `self._jobs` / `self._q`
        in a state where the snapshot is missing but was supplied.

        `enqueue` is deliberately left in place and unchanged in shape: it is
        the raw append the test harness uses to build queue states directly.

        THE ROW IS INSERTED HERE TOO, BEFORE `self._q.put(jid)` — the same
        happens-before the constructor argument establishes for the config,
        applied to persistence. The route used to call `record_enqueued`
        after this method returned, but `put` wakes the dispatcher: a job
        that fails fast could go terminal before the route's INSERT
        committed, both `record_status` mirrors no-oped on the missing row,
        and the row then landed as `queued` — so boot reconciliation re-ran a
        job that had already run and failed. Registration in `_jobs`/`_order`
        (dedupe visibility) happens under `_lock`; the INSERT happens outside
        it (`_lock` is never held across I/O).

        PUBLICATION IS CONDITIONAL ON THE INSERT NOT RAISING. `record_enqueued`
        draws a line between two failure classes: an OPERATIONAL failure (table
        not migrated, SQLite locked) is swallowed internally and returns
        normally — durability is an upgrade to the queue, not a precondition
        for solving, so that case still publishes exactly as before. A
        PROGRAMMING failure (its `TypeError`s on a malformed id) propagates
        deliberately — and publishing anyway on THAT path used to mean the
        route surfaced a 500 while the job was quietly dispatched and solved
        with no row at all, invisible to boot reconciliation. So a raised
        exception here is caught, the half-registered job is undone (popped
        from `_jobs`/`_order` under `_lock`) so it cannot dedupe every future
        enqueue of its project forever, and the exception is re-raised
        unchanged — the caller still sees the programming error, but nothing
        was published or left resident.
        """
        check_kind(kind)
        with self._lock:
            existing = self._active_job_locked(project_id, project_key, kind)
            if existing is not None:
                if (
                    refuse_config_conflict
                    and existing.kind == kind
                    and solver_config_json is not None
                    and existing.solver_config_json is not None
                    and not _same_config(existing.solver_config_json, solver_config_json)
                ):
                    raise SolveConfigConflict(existing)
                logger.info(
                    "solve_queue: %r already has active job %s (%s) — not queuing a second",
                    project_id, existing.id, existing.status,
                )
                return existing, False
            jid = uuid.uuid4()
            job = SolveJob(
                id=jid,
                project_id=project_id,
                project_key=project_key,
                storage_dir=storage_dir,
                solver_config_json=solver_config_json,
                kind=kind,
                enqueued_at=time.time(),
                enqueued_by_user_id=enqueued_by_user_id,
                capture=capture,
            )
            self._jobs[jid] = job
            self._order.append(jid)
        try:
            from services import solve_job_store

            solve_job_store.record_enqueued(
                job,
                enqueued_by_user_id=enqueued_by_user_id,
                solver_config_json=solver_config_json,
            )
        except Exception:
            with self._lock:
                self._jobs.pop(jid, None)
                if jid in self._order:
                    self._order.remove(jid)
            raise
        with self._lock:
            self._lane(kind).put(jid)
            self._ensure_dispatcher_locked()
        logger.info("solve_queue: enqueued job %s for project %r", jid, project_id)
        return job, True

    def _active_job_locked(
        self, project_id: str, project_key: str | None, kind: str
    ) -> SolveJob | None:
        """
        The queued-or-running job for this project in the lane of `kind`, if any. Caller holds _lock.

        The check and the append must be ONE critical section or two concurrent
        enqueues both find nothing and both append — which is the exact race the
        client-side latches were trying and failing to close from outside.
        """
        for jid in self._order:
            job = self._jobs.get(jid)
            if job is None or job.status not in ("queued", "running"):
                continue
            if has_own_lane(job.kind) != has_own_lane(kind):
                continue
            if project_key is not None:
                if job.project_key == project_key:
                    return job
            elif job.project_key is None and job.project_id == project_id:
                return job
        return None

    def list_jobs(self) -> list[dict]:
        with self._lock:
            return [self._jobs[jid].to_public(self._position_locked(jid))
                    for jid in self._order if jid in self._jobs]

    def owners(self) -> dict[str, Any]:
        """
        `str(job id)` -> `enqueued_by_user_id`, for every RESIDENT job.

        Deliberately NOT a field on `to_public()`: that payload goes to every
        caller who can see the queue, and another user's id in it would let a
        plain member enumerate which colleague queued which job. The listing
        turns this map into a per-caller `can_dismiss` boolean instead, which
        answers the only question a client has and discloses nothing about
        anyone else.

        One lock acquisition for the whole listing rather than a lookup per
        job — `GET /api/simulation/queue` is polled every 1.5s while a job is
        active. Persisted-only rows are not here by construction; the listing
        reads their owner off the row (`solve_job_store.load_by_status`).
        """
        with self._lock:
            return {str(jid): job.enqueued_by_user_id for jid, job in self._jobs.items()}

    def get_job(self, job_id: uuid.UUID) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_public(self._position_locked(job_id)) if job else None

    def get_log_queue(self, job_id: uuid.UUID) -> Any | None:
        """
        The BufferedLogQueue this job's solve wrote to, or None.

        Retained after the job goes terminal — the queue's 5000-line ring
        buffer IS the retained log, and serving it is what makes a finished
        job's output readable at all. Retention is uniform across every
        terminal status, `interrupted` included.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            return job.log_queue if job is not None else None

    def solve_awaits_context(self, project_key: str | None, log_queue: Any) -> bool:
        """
        True while a solve of this project runs whose log is not `log_queue`:
        its job is `running`, and the project's state still shows the run
        before it. A `capture` job solves a copy and never takes that state.
        """
        with self._lock:
            return project_key is not None and any(
                job.project_key == project_key
                and job.kind == KIND_SOLVE
                and job.status == "running"
                and job.capture is None
                and job.log_queue is not log_queue
                for job in self._jobs.values()
            )

    def abort(self, job_id: uuid.UUID) -> dict | None:
        """
        Abort a RUNNING job (signal its stop_event) or cancel a QUEUED one
        (skip on pop). No-op on an already-terminal job. Returns the job view,
        or None if there is no such job.
        """
        ev = None
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            waited = job.status == "queued"
            if job.status == "running":
                ev = job.stop_event
            elif job.status == "queued":
                job.cancelled = True
                job.status = "aborted"
                job.finished_at = time.time()
            pub = job.to_public(self._position_locked(job_id))
        # Mirror to the table OUTSIDE `_lock`, same discipline as `_run_job`.
        # A QUEUED job cancelled here never reaches `_run_job` at all — the
        # dispatcher pops it, sees `cancelled`, and `continue`s straight past
        # both `record_status` call sites in `_run_job` — so this is the ONLY
        # place that terminal transition is ever persisted. Without it the row
        # stays `status="queued"` forever, and boot reconciliation (which
        # re-enqueues everything still `queued`) would resurrect a job the
        # user explicitly cancelled. Unconditional, not gated on which branch
        # fired above: for a RUNNING job this just re-mirrors the still-current
        # `running` status (idempotent, and cheap insurance against drift);
        # for a job with no row yet (never went through the router) it is a
        # harmless no-op (`record_status` returns early on a missing row).
        try:
            from services import solve_job_store

            landed = solve_job_store.record_status(job)
        except Exception:  # noqa: BLE001 — bookkeeping must not fail an abort
            logger.exception("solve_queue: could not persist job %s", job.id)
            landed = False
        if not landed:
            # A swallowed mirror leaves the row at its PREVIOUS status (e.g.
            # still `queued` after this job transitioned to `aborted` in
            # memory) — exactly the divergence `restore()`'s active-job guard
            # exists to survive, but silent otherwise. Loud enough to
            # diagnose, not loud enough to fail the abort: the in-memory
            # transition already satisfied the caller's intent.
            logger.warning(
                "solve_queue: abort of job %s did not land in the table "
                "(row missing, terminal-regression guard, or a DB error) — "
                "status may read stale until the next mirror", job.id,
            )
        # Signal outside the lock — stop_event.set() never blocks, but keep the
        # discipline that no external call happens while holding _lock.
        if ev is not None:
            try:
                ev.set()
            except Exception:
                pass
        if waited:
            _tell_stopped_while_waiting(job)
        return pub

    def cancel_if_queued(self, job_id: uuid.UUID) -> bool:
        """
        Cancel this job ONLY IF it is still QUEUED at the instant this call
        takes `_lock`. Returns False for anything else — running, terminal,
        or missing — and, unlike `abort()`, has NO running branch at all: it
        never reads or touches `stop_event`.

        Exists for `routers.solve_queue.cancel_queued` (R29, fix round 1
        after review). That route snapshots the queue, filters to `queued`,
        then runs a per-job `_may_abort` DB read BEFORE cancelling — a window
        wide enough for the dispatcher to claim the job (queued -> running)
        in between. Calling `abort()` there took its RUNNING branch and SET
        THE STOP EVENT, killing an in-flight solve that a bulk cancel has no
        business touching (`abort()`'s single-job route is the only place
        that is allowed to stop a running job). Re-checking `status ==
        "queued"` under the SAME lock that performs the transition closes
        that window: whichever of "the sweep" and "the dispatcher's claim"
        reaches `_lock` first wins, and the loser is a clean no-op.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != "queued":
                return False
            job.cancelled = True
            job.status = "aborted"
            job.finished_at = time.time()
        # Mirror to the table OUTSIDE `_lock`, same discipline as `abort()`.
        # Without this the row stays `status="queued"` forever and boot
        # reconciliation resurrects a job the bulk cancel just cancelled.
        try:
            from services import solve_job_store

            landed = solve_job_store.record_status(job)
        except Exception:  # noqa: BLE001 — bookkeeping must not fail a cancel
            logger.exception("solve_queue: could not persist job %s", job.id)
            landed = False
        if not landed:
            # Same divergence risk as `abort()`'s mirror — see its comment.
            logger.warning(
                "solve_queue: cancel of job %s did not land in the table "
                "(row missing, terminal-regression guard, or a DB error) — "
                "status may read stale until the next mirror", job.id,
            )
        _tell_stopped_while_waiting(job)
        return True

    def pause(self) -> None:
        """Start no more jobs. Running jobs are untouched and finish normally."""
        self._resumed.clear()
        logger.info("solve_queue: paused")

    def resume(self) -> None:
        """Continue in FIFO order."""
        self._resumed.set()
        logger.info("solve_queue: resumed")

    def is_paused(self) -> bool:
        return not self._resumed.is_set()

    def stop_dispatching(self) -> None:
        """
        Stop starting new jobs; already-running jobs are unaffected.

        One-way by design — the only caller is the desktop quit
        (`desktop/gui.py:_abort_everything`), after which the process exits.
        Without this gate, the quit's abort of the RUNNING job frees the
        dispatcher, which immediately pops the next queued job and flips it to
        `running`; the process exit then kills it mid-solve, boot marks it
        `interrupted`, and R25 never resumes an interrupted job — the exact
        work loss R28 exists to prevent, reintroduced through a one-job window.
        A job parked by this gate keeps its `queued` row and is re-enqueued at
        the next boot. (`reset_for_tests` clears the flag for the harness.)
        """
        self._draining.set()

    def clear_finished(self) -> int:
        """
        Drop terminal jobs from the listing. Returns the count removed.

        UNCONDITIONALLY GLOBAL, and there is no per-caller variant on purpose.
        One queue serves the whole process, so this empties EVERY org's finished
        jobs; any route reaching it must therefore be gated on an instance-wide
        role, not an org-scoped one (`routers/solve_queue.py:clear_finished`
        gates on `User.is_super_admin`). A `predicate=` parameter here would
        read like a second, weaker authorization path that no caller uses.

        Also deletes the matching `solve_jobs` ROWS (Task 16a), not just the
        in-memory entries. Once the listing route merges persisted TERMINAL
        rows back in, popping `_jobs` alone would not be visible to a caller:
        the very next `GET /api/simulation/queue` would pull the same jobs
        straight back out of the table, and this super-admin "wipe" would
        silently do nothing from the listing's point of view.

        THE ROWS TO DELETE ARE NOT `removed` ALONE (fixed in review round 1,
        Important 1). `removed` derives exclusively from `_order` — jobs the
        process currently holds resident. A job that is persisted but NOT
        resident (every `interrupted` job, by construction: R25's crash-loop
        guard means one can never be re-admitted to `_jobs`; and any job whose
        process outlived it, i.e. everything from before the last restart)
        was, before this fix, permanently un-prunable through this route —
        `delete_jobs(removed)` never saw its id, the row survived the "clear",
        and the very next poll pulled it straight back in, with the
        super-admin told `removed: 0`. So this queries the TABLE for every
        `_TERMINAL` row — resident or not — and deletes that set. The return
        value is the count of DISTINCT jobs actually removed from the
        caller's point of view: the union of what left memory and what left
        the table (usually the same ids, since a normal solve mirrors its
        terminal status to both — but not always, e.g. a job whose row lagged
        behind a status forced directly in memory).

        "Actually" is enforced, not assumed. `delete_jobs` swallows database
        errors, and this used to return the union whether or not the delete
        landed — so on a failure the super-admin was told the table had been
        cleared while the rows survived and the next poll pulled them back.
        A failed delete now reports only what left MEMORY, which is the part
        that is true.
        """
        with self._lock:
            removed = [jid for jid in self._order
                       if self._jobs.get(jid) and self._jobs[jid].status in _TERMINAL]
            for jid in removed:
                self._jobs.pop(jid, None)
                self._order.remove(jid)
        # Resolve + delete OUTSIDE `_lock`, same discipline as `abort()` /
        # `_run_job`: the store opens a database session, and `_lock` is
        # documented as short bookkeeping only, never held across I/O.
        # Best-effort — a DB hiccup must not stop the in-memory clear the
        # caller already observed via `removed`.
        to_delete = set(removed)
        try:
            from services import solve_job_store

            to_delete |= {row["id"] for row in solve_job_store.load_by_status(_TERMINAL)}
            if to_delete:
                deleted = solve_job_store.delete_jobs(to_delete)
                if deleted is None:
                    # The rows are still there and the next listing will pull
                    # them back, so report only what LEFT MEMORY. Reporting
                    # `len(to_delete)` here told a super-admin the table had
                    # been cleared when it had not.
                    return len(removed)
        except Exception:  # noqa: BLE001 — bookkeeping must not fail the clear
            logger.exception("solve_queue: could not delete persisted jobs %s", to_delete)
            return len(removed)
        return len(to_delete)

    def dismiss(self, job_id, user_id) -> bool:
        """
        Hide a TERMINAL job from `user_id`'s listing. Returns False when the job
        is unknown to `_jobs` or not terminal.

        A job resolved only from a persisted row — every `interrupted` job
        after a restart, and any terminal job from before the last restart —
        is NOT passed here at all: the caller (`routers.solve_queue.
        dismiss_job`) checks residency first and, for a non-resident job,
        writes the dismissal straight to the row via
        `solve_job_store.record_dismissed` without ever calling this method.
        That is why this method has no persisted-row fallback of its own —
        the one call site that would need it routes around it instead.

        Only hides — the row stays in the table and in every other user's view.
        `clear_finished` remains the unconditionally-global, instance-wide
        operation it was documented as; this is the separate per-caller control
        it deliberately is not.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in _TERMINAL:
                return False
            job.dismissed_by_user_id = user_id
            return True

    def dismissed_ids_for(self, user_id) -> set:
        """
        Job ids this user has dismissed — in-memory AND persisted.

        A dismissal must stay in effect across a restart. `_merged_jobs`
        (`routers/solve_queue.py`) serves every `interrupted` job — and any
        terminal job from before the last restart — from the `solve_jobs`
        table rather than from `_jobs`, because boot reconciliation never
        re-admits a terminal row to memory. A filter that only ever consulted
        `_jobs` would therefore let a dismissed row reappear the moment its id
        fell out of memory, which defeats the durability this feature exists
        to provide. The DB read is best-effort and happens OUTSIDE `_lock`,
        same discipline as every other I/O in this class — a bookkeeping
        failure degrades to "nothing persisted", never to a queue error.
        """
        with self._lock:
            ids = {
                jid for jid, job in self._jobs.items()
                if job.dismissed_by_user_id is not None
                and str(job.dismissed_by_user_id) == str(user_id)
            }
        try:
            from services import solve_job_store

            ids |= solve_job_store.load_dismissed_ids(user_id)
        except Exception:  # noqa: BLE001 — a listing must not fail over bookkeeping
            logger.exception(
                "solve_queue: could not load persisted dismissals for %s", user_id
            )
        return ids

    def reset_for_tests(self) -> None:
        """
        Drain pending jobs + clear all bookkeeping. Leaves the dispatcher
        thread parked on an empty queue (it is a daemon; killing it is neither
        possible nor necessary). Used by the pytest harness between tests.

        Signals the stop_event of EVERY job currently mid-solve (a pool can
        have more than one) so each aborts (run_simulation returns "aborted" ->
        no save) rather than bleeding its solve into the next test — and then
        WAITS, bounded, for those jobs to unwind. Signalling alone was not
        enough: an aborted job still runs its status write, which opens
        `db.session.SessionLocal` at call time, and returning early let that
        write land after the next test had patched `SessionLocal` onto its own
        single-connection engine. On macOS it rolled back the next test's
        seeding and surfaced as a 404 two tests away.
        """
        events = []
        with self._lock:
            in_flight_ids = [str(jid) for jid in self._running_ids]
            for jid in (*self._running_ids, *self._design_ids):
                job = self._jobs.get(jid)
                if job is not None and job.stop_event is not None:
                    events.append(job.stop_event)
            for q in (self._q, self._design_q):
                try:
                    while True:
                        q.get_nowait()
                        q.task_done()
                except queue.Empty:
                    pass
            self._jobs.clear()
            self._order.clear()
            self._running_ids.clear()
            self._design_ids.clear()
            # Wake any worker parked on the cap: the set just emptied, so every
            # slot is free. `notify_all`, not `notify` — a reset can free
            # several slots at once, and leaving extras parked would strand
            # them for the whole next test.
            self._slot_free.notify_all()
            self._draining.clear()
        self._resumed.set()
        for ev in events:
            try:
                ev.set()
            except Exception:
                pass
        # Every popped job ends in the dispatcher's `task_done()` (the drain
        # above balanced its own), so the queue's counter reaching zero means
        # every in-flight job has finished its finally-block writes. Several
        # tests swap `_q` for a stand-in that swallows work; nothing is
        # dispatched from one, so there is nothing to wait for.
        deadline = time.monotonic() + _RESET_JOIN_TIMEOUT_S
        for q in (self._q, self._design_q):
            all_done = getattr(q, "all_tasks_done", None)
            if all_done is None:
                continue
            with all_done:
                while q.unfinished_tasks:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        logger.warning(
                            "solve_queue.reset_for_tests: %d job(s) still unwinding after %ss",
                            q.unfinished_tasks, _RESET_JOIN_TIMEOUT_S,
                        )
                        break
                    all_done.wait(remaining)
        self._retire_surplus_dispatchers_for_tests(in_flight_ids)

    def _retire_surplus_dispatchers_for_tests(self, in_flight_ids=()) -> None:
        """Shrink the pool back to `MAX_CONCURRENT_SOLVES`.

        `_ensure_dispatcher_locked` only tops the pool up, so a test that raised
        the cap left extra dispatchers alive for the rest of the process. Two
        dispatchers pop the queue concurrently, which loses FIFO start order for
        every later test. A sentinel per surplus thread ends it; bounded wait.
        """
        if getattr(self._q, "all_tasks_done", None) is None:
            return  # a stand-in `_q` dispatches nothing
        with self._lock:
            self._dispatchers = [t for t in self._dispatchers if t.is_alive()]
            surplus = len(self._dispatchers) - max(1, MAX_CONCURRENT_SOLVES)
            for _ in range(max(0, surplus)):
                self._q.put(_RETIRE)
        deadline = time.monotonic() + _RESET_JOIN_TIMEOUT_S
        while time.monotonic() < deadline:
            with self._lock:
                alive = [t for t in self._dispatchers if t.is_alive()]
                if len(alive) <= max(1, MAX_CONCURRENT_SOLVES):
                    self._dispatchers = alive
                    return
            time.sleep(0.01)
        logger.warning(
            "solve_queue.reset_for_tests: surplus dispatchers still busy after "
            "%ss; jobs running at reset: %s",
            _RESET_JOIN_TIMEOUT_S, ", ".join(in_flight_ids) or "none",
        )

    def restore(self, row: dict) -> tuple[SolveJob, bool]:
        """
        Re-admit a persisted `queued` job into the in-memory queue.

        Returns `(job, created)`. `created` is True only when this call
        actually admitted a NEW job into `_jobs`/`_order`/`_q` — the caller
        (`solve_job_store.reconcile_on_boot`, whose `resumed` count comes
        straight off this) must be able to tell an actual resume apart from
        either no-op below, or its boot log lies about how many jobs it put
        back to work.

        Keeps the job's OWN id rather than minting a new one, so a client (or a
        chat transcript) holding the id from before the restart can still abort
        it, and so the row and the in-memory job never diverge.

        Only ever called with a `queued` row. A `running` one is deliberately
        NOT restored — see `solve_job_store.reconcile_on_boot`.

        IDEMPOTENT on the job id: restoring an id that is already resident
        returns the existing job untouched, `created=False`. Unguarded, any
        re-entry of the lifespan (a second `TestClient` context in one
        interpreter, a re-run of the startup hook) appended the same id to
        `_order`/`_q` twice — the listing showed one job as two rows and the
        dispatcher ran the same solve twice back to back.

        PER-PROJECT DEDUPE (the OTHER `created=False` path, and the more
        important one). Before admitting a genuinely new row, check
        `_active_job_locked` for an already-active (queued or running) job on
        the SAME project — the identical collision check `enqueue_unique`
        performs before it appends. Without it, two persisted `queued` rows
        for one project both restore into two active jobs, which is the exact
        invariant `enqueue_unique` exists to enforce, just reached through the
        boot path instead of a double-click. Reachable in practice: a
        best-effort `record_status` mirror fails (see `abort()` /
        `cancel_if_queued()`'s WARNING log for this), so a job memory has
        already moved to a terminal status still reads `queued` in the table;
        `enqueue_unique` then sees nothing active IN MEMORY (correctly — at
        that moment nothing is) and legitimately inserts a second row for the
        same project; a restart then tries to restore both. At
        `MAX_CONCURRENT_SOLVES=1` that would be a duplicate wasted solve; above
        it, the two jobs would `hydrate_or_adopt` the SAME resident context and
        share one `mutation_lock`, racing `_save_context` — a direct R35
        violation. The row for a skipped duplicate is left exactly as
        persisted (still `queued`, untouched) — nothing about the skip needs
        undoing, and the row is reconsidered the next time reconciliation runs
        once the project's active job goes terminal.

        A row whose kind is not in `KINDS` raises `ValueError`; boot
        reconciliation fails such a row before it gets here.
        """
        check_kind(row.get("kind") or KIND_SOLVE)
        with self._lock:
            existing = self._jobs.get(row["id"])
            if existing is not None:
                logger.info(
                    "solve_queue: job %s already resident — restore is a no-op",
                    row["id"],
                )
                return existing, False
            active = self._active_job_locked(
                row["project_id"], row.get("project_key"), row.get("kind") or KIND_SOLVE)
            if active is not None:
                logger.warning(
                    "solve_queue: not restoring job %s for project %r — job %s "
                    "(%s) is already active for that project; skipping to avoid "
                    "two active jobs for one project",
                    row["id"], row["project_id"], active.id, active.status,
                )
                return active, False
            job = SolveJob(
                id=row["id"],
                project_id=row["project_id"],
                project_key=row.get("project_key"),
                storage_dir=row.get("storage_dir"),
                solver_config_json=row.get("solver_config"),
                kind=row.get("kind") or KIND_SOLVE,
                enqueued_at=_row_epoch(row.get("enqueued_at")),
                capture=row.get("capture"),
            )
            self._jobs[job.id] = job
            self._order.append(job.id)
            self._lane(job.kind).put(job.id)
            self._ensure_dispatcher_locked()
        logger.info("solve_queue: restored job %s for project %r", job.id, job.project_id)
        return job, True

    # ── internals ───────────────────────────────────────────────────────────
    def _ensure_dispatcher_locked(self) -> None:
        """
        Lazily start dispatcher workers on first enqueue (caller holds _lock).

        Tops the pool back up to `MAX_CONCURRENT_SOLVES` live threads rather
        than starting exactly one, so a worker lost to a fatal plumbing bug is
        replaced on the next enqueue instead of shrinking the pool for the life
        of the process.
        """
        self._dispatchers = [t for t in self._dispatchers if t.is_alive()]
        while len(self._dispatchers) < max(1, MAX_CONCURRENT_SOLVES):
            t = threading.Thread(
                target=self._dispatch_loop,
                name=f"solve-queue-dispatcher-{len(self._dispatchers)}",
                daemon=True,
            )
            self._dispatchers.append(t)
            t.start()
        if self._design_dispatcher is None or not self._design_dispatcher.is_alive():
            self._design_dispatcher = threading.Thread(
                target=self._dispatch_loop, args=(True,),
                name="solve-queue-design-dispatcher", daemon=True,
            )
            self._design_dispatcher.start()

    def _lane(self, kind: str) -> queue.Queue:
        return self._design_q if has_own_lane(kind) else self._q

    def _position_locked(self, job_id: uuid.UUID) -> int | None:
        """
        1-based position among the lane's not-yet-finished jobs in FIFO order. None for
        a running/terminal job (only queued jobs have a meaningful position).
        """
        job = self._jobs.get(job_id)
        if job is None or job.status != "queued":
            return None
        pos = 1
        for jid in self._order:
            j = self._jobs.get(jid)
            if j is None or j.status in _TERMINAL or has_own_lane(j.kind) != has_own_lane(job.kind):
                continue
            if jid == job_id:
                return pos
            pos += 1
        return pos

    def _dispatch_loop(self, designs: bool = False) -> None:
        running = self._design_ids if designs else self._running_ids
        while True:
            q = self._design_q if designs else self._q
            jid = q.get()
            if jid is _RETIRE:
                # `reset_for_tests` retiring a surplus dispatcher.
                q.task_done()
                return
            try:
                # Honour a pause here — after the pop, before the claim. This
                # worker now holds the head of the queue and blocks on it, so
                # resume continues in FIFO order rather than letting a later
                # job overtake.
                self._resumed.wait()
                with self._slot_free:
                    # Live admission control (see `_slot_free`'s docstring in
                    # __init__) rather than relying solely on "there are only
                    # MAX_CONCURRENT_SOLVES dispatcher threads": that invariant
                    # holds on the normal ramp-up path (`_ensure_dispatcher_locked`
                    # only ever tops threads UP) but not if `MAX_CONCURRENT_SOLVES`
                    # is ever lowered at runtime with extra threads still alive.
                    while not designs and len(running) >= max(1, MAX_CONCURRENT_SOLVES):
                        self._slot_free.wait()
                    job = self._jobs.get(jid)
                    if job is None or job.cancelled or job.status in _TERMINAL:
                        continue
                    running.add(jid)
                self._run_job(job)
            except BaseException:
                # A job failure is recorded inside _run_job; this only catches a
                # bug in the dispatcher plumbing itself. Never let it kill the
                # thread or the whole queue stalls FOREVER (the symptom: a job
                # goes terminal but the next never starts and the queue shows
                # "nothing running"). BaseException — not just Exception — because
                # a stray async KeyboardInterrupt from the abort watcher must NOT
                # be able to unwind the `while True` and terminate the dispatcher.
                # (The watcher is single-shot now, so this is belt-and-braces.)
                logger.exception("solve_queue: dispatcher error on job %s", jid)
            finally:
                # Discard AND notify under the SAME condition variable. The
                # claim block above parks on `self._slot_free.wait()` when the
                # cap is already met; without a notify here that wait is never
                # woken and the worker hangs forever. Not hypothetical: this
                # module's own test suite monkeypatches `MAX_CONCURRENT_SOLVES`
                # UP for a concurrency test, and monkeypatch reverts the value
                # at teardown while the threads it caused `_ensure_dispatcher_
                # locked` to spawn stay alive — leaving more live workers than
                # the (restored) cap, which is exactly the state that reaches
                # the wait. `_slot_free` wraps `self._lock`, so this acquires
                # the same lock the discard always took; no lock-order change.
                with self._slot_free:
                    running.discard(jid)
                    self._slot_free.notify()
                q.task_done()

    def _run_job(self, job: SolveJob) -> None:
        """Dispatch on the job's kind. Everything else about a job — claiming
        it, the log queue, the stop event, the persisted status — is the same
        whichever runner takes it."""
        # The integrated design asks this itself and leaves the reason in the project (`integrated_design.job`).
        if job.kind != KIND_INTEGRATED_DESIGN and _enqueuer_may_not_write(job):
            # The role is read again here, at execution: a person made a
            # viewer, or removed, after queueing does not get the solve saved
            # (project-viewer-role 01, GK B R3).
            from services import project_write_gate

            self._finish(job, "failed", error=f"{project_write_gate.KIND}: {project_write_gate.MESSAGE}")
            return
        if job.kind == KIND_GRIDSPINE:
            self._run_gridspine_job(job)
        elif job.kind == KIND_CAMPUS:
            self._run_campus_job(job)
        elif job.kind == KIND_PROFILE_GEN:
            self._run_profile_gen_job(job)
        elif job.kind == KIND_BLENDER_SCENE:
            self._run_blender_scene_job(job)
        elif job.kind == KIND_IC_SENSITIVITY:
            self._run_ic_sensitivity_job(job)
        elif job.kind in (KIND_SCENARIO_BUNDLE, KIND_MIX_COMPARISON):
            self._run_scenario_bundle_job(job)
        elif job.kind == KIND_CHAIN_FEEDBACK:
            self._run_chain_feedback_job(job)
        elif job.kind == KIND_INTEGRATED_DESIGN:
            self._run_integrated_design_job(job)
        elif job.kind == KIND_SOLVE:
            self._run_solve_job(job)
        else:
            logger.error("solve_queue: job %s has unknown kind %r; not run", job.id, job.kind)
            self._finish(job, "failed", error=f"{UNKNOWN_KIND_CONDITION}: {job.kind!r}")

    def _claim(self, job: SolveJob, stop_event, log_queue) -> str:
        """Flip a popped job to `running` and publish its handles.

        Returns ``"claimed"``, ``"cancelled"`` (an abort landed in the
        pop->claim window) or ``"parked"`` (a desktop quit is draining the
        queue; the job stays `queued`, row untouched, and boot re-enqueues it).
        A tri-state, not a bool: a parked job must NOT be finished, and a
        `False` would have sent it down the abort path, which records a
        terminal status and loses it.

        This docstring used to say it was "extracted from `_run_solve_job` so
        both runners claim identically". `_run_solve_job` never called it — it
        kept its own inline claim, and the drain check landed only there — so
        a gridspine job popped after `stop_dispatching()` claimed and started
        under a process that was exiting, and `interrupted` jobs are never
        resumed. The check below is the inline one's, placed the same way and
        for the same reason: in the SAME critical section as the status flip,
        so either we see the flag or the quit thread's job snapshot sees us.
        """
        with self._lock:
            if job.cancelled:
                return "cancelled"
            if self._draining.is_set():
                return "parked"
            job.status = "running"
            job.started_at = time.time()
            job.stop_event = stop_event
            job.log_queue = log_queue
        try:
            from services import solve_job_store

            solve_job_store.record_status(job)
        except Exception:  # noqa: BLE001
            logger.exception("solve_queue: could not persist job %s", job.id)
        # Issue 06 — running marker under the project's storage_dir. A
        # sensitivity step is not a run of the project: it records none
        # (business-case 20, GK B (80) C1).
        try:
            from services import run_evidence as _re
            if job.kind not in CHAINED_KINDS:
                _re.start_queue_run(job)
        except Exception:  # noqa: BLE001 — evidence must never stall the queue
            logger.exception("solve_queue: run evidence start failed for %s", job.id)
        return "claimed"

    def _finish(self, job: SolveJob, status: str, *, error: str | None = None) -> None:
        """Record a terminal state once, the same way for both runners."""
        with self._lock:
            job.error = error
        # Evidence BEFORE the status flip: `wait_for_job` returns as soon as
        # the status is terminal, and its caller reads the evidence next.
        try:
            from services import run_evidence as _re
            if job.kind not in CHAINED_KINDS:
                _re.publish_queue_run(job, status=status)
        except Exception:  # noqa: BLE001
            logger.exception("solve_queue: run evidence publish failed for %s", job.id)
        with self._lock:
            job.status = status
            job.finished_at = time.time()
        try:
            from services import solve_job_store

            solve_job_store.record_status(job)
        except Exception:  # noqa: BLE001
            logger.exception("solve_queue: could not persist job %s", job.id)

    def _run_gridspine_job(self, job: SolveJob) -> None:
        """Run one planning → dynamics study.

        No `ProjectContext` and no `pypsa.Network`: a study is a directory of
        artifacts, not a resident network, so none of the hydrate / adopt /
        save machinery below applies. What it shares with a solve is exactly
        what the queue provides — one at a time, a log the SSE endpoints
        already stream, a stop event, and a persisted status.

        The study directory comes from `storage_dir`, resolved by the route
        that checked the caller's ACL. The dispatcher must not derive a path
        from a project NAME: it runs with no request and no user, and cannot
        authorize anything.
        """
        from routers import simulation as sim
        from services import gridspine_service, saved_solve

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            # Left `queued` for boot to re-enqueue — NOT finished. No consumer
            # ever saw this log queue, so there is no stream to close.
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            return

        def progress(stage: str, done: int, total: int) -> None:
            # One line per event, machine-readable prefix first: the AppHeader
            # and the chat SSE bridge both read this stream, and a stage line
            # that needs parsing prose would break the moment the wording did.
            log_queue.put(f"Planning → dynamics {stage} {done}/{total}")

        status, error = "failed", None
        try:
            # Inside the `try`, so the `finally` closes the stream. This check
            # used to sit between `_claim` — which had already PUBLISHED the
            # log queue — and the `try`, and returned through `_finish` alone:
            # anything streaming the job's log waited for an end-of-stream
            # sentinel that was never sent.
            if not job.storage_dir:
                error = "Planning → dynamics job has no authorized storage directory"
                return
            log_queue.put(f"Planning → dynamics run starting for {job.project_id}")
            gridspine_service.run_study_dir(
                pathlib.Path(job.storage_dir) / gridspine_service.GRIDSPINE_SUBDIR,
                progress=progress,
                stop_event=stop_event,
            )
            status = "completed"
            log_queue.put("Planning → dynamics run completed")
        except BaseException as exc:  # noqa: BLE001 - recorded, never re-raised
            if type(exc).__name__ == "StudyAborted":
                status = "aborted"
                log_queue.put("Planning → dynamics run aborted")
            else:
                error = saved_solve.sentence(exc)
                log_queue.put(f"Planning → dynamics run failed: {error}")
                logger.exception("solve_queue: gridspine job %s failed", job.id)
        finally:
            log_queue.put(None)          # close the SSE stream, as a solve does
            self._finish(job, status, error=error)

    def _run_campus_job(self, job: SolveJob) -> None:
        """Run one campus electrical study (``campus_electrical_service.run``)
        on the project the job's authorized ``storage_dir`` names: the same
        claim, log, stop event and persisted status as a GridSpine study. The
        stop event is read between the run's stages."""
        from routers import simulation as sim
        from services import campus_electrical_service as ce
        from services import saved_solve

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            return

        def progress(stage: str, done: int, total: int) -> None:
            log_queue.put(f"campus {stage} {done}/{total}")

        status, error = "failed", None
        try:
            if not job.storage_dir:
                error = "campus job has no authorized storage directory"
                return
            log_queue.put(f"campus electrical study starting for {job.project_id!r}")
            ce.run_queued(job, progress, stop_event)
            status = "completed"
            log_queue.put("campus electrical study completed")
        except BaseException as exc:  # noqa: BLE001 - recorded, never re-raised
            if isinstance(exc, ce.CampusRunAborted):
                status = "aborted"
                log_queue.put("campus electrical study aborted")
            else:
                error = saved_solve.sentence(exc)
                log_queue.put(f"campus electrical study failed: {error}")
                logger.exception("solve_queue: campus job %s failed", job.id)
        finally:
            log_queue.put(None)
            self._finish(job, status, error=error)

    def _run_profile_gen_job(self, job: SolveJob) -> None:
        """Run one renewable-profile generation (`profile_gen.job.run_queued`)
        on the project the job's authorized ``storage_dir`` names: the same
        claim, log, stop event and persisted status as every other kind. The
        runner writes a pending artifact and never touches a network; the stop
        event reaches the CDS download and is polled between stages.

        One FIFO, by decision: a profile job queues behind a running solve
        (MAX_CONCURRENT_SOLVES default 1) rather than riding a second worker
        pool — generation is seconds for the synthetic source and the honesty
        of one queue beats a delicate second admission path."""
        from routers import simulation as sim
        from services.profile_gen import job as pg_job

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            return

        status, error = "failed", None
        try:
            log_queue.put(f"profile generation starting for {job.project_id!r}")
            nc, _meta = pg_job.run_queued(job, None, stop_event)
            status = "completed"
            log_queue.put(f"profile generation completed: {nc.name}")
        except BaseException as exc:  # noqa: BLE001 - recorded, never re-raised
            if isinstance(exc, (pg_job.ProfileGenAborted,
                                pg_job.CutoutDownloadAborted)):
                status = "aborted"
                log_queue.put("profile generation aborted")
            else:
                detail = getattr(exc, "detail", None)
                error = f"{type(exc).__name__}: {detail if detail is not None else exc}"
                log_queue.put(f"profile generation failed: {error}")
                logger.exception("solve_queue: profile_gen job %s failed", job.id)
        finally:
            log_queue.put(None)
            self._finish(job, status, error=error)

    def _run_ic_sensitivity_job(self, job: SolveJob) -> None:
        """Run one step of the investment case's sensitivities
        (`ic_sensitivity.run_queued`) on the project the job's authorized
        ``storage_dir`` names, then queue the run's next step (`chain`) once
        this job is terminal, so the queue holds at most one of them."""
        from routers import simulation as sim
        from services import ic_sensitivity as ics

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            try:
                ics.job_cancelled(job)
            except Exception:  # noqa: BLE001 - `settle` stops the run on its next read
                logger.exception("solve_queue: ic_sensitivity cancel of %s not recorded", job.id)
            return
        status, error = "failed", None
        try:
            if not job.storage_dir:
                error = "sensitivity job has no authorized storage directory"
                return
            log_queue.put(f"investment case sensitivity step starting for {job.project_id}")
            status = ics.run_queued(job, stop_event)
            log_queue.put(f"investment case sensitivity step {status}")
        except BaseException as exc:  # noqa: BLE001 - recorded, never re-raised
            error = f"{type(exc).__name__}: {exc}"
            logger.exception("solve_queue: ic_sensitivity job %s failed", job.id)
        finally:
            log_queue.put(None)
            self._finish(job, status, error=error)
            if status != "aborted":
                try:
                    ics.chain(job)
                except Exception:  # noqa: BLE001 - the run is stopped, never left running
                    logger.exception("solve_queue: ic_sensitivity chain after %s failed", job.id)
                    try:
                        ics.chain_failed(job)
                    except Exception:  # noqa: BLE001
                        logger.exception("solve_queue: ic_sensitivity stop after %s failed", job.id)

    def _run_scenario_bundle_job(self, job: SolveJob) -> None:
        """Run the chain on one fork of a scenario bundle
        (`bundle_run.run_queued`), then queue the next fork (`chain`) once
        this job is terminal, so the queue holds at most one of them. A chain
        that raises stops the run (`chain_failed`), never leaving it running."""
        from routers import simulation as sim
        from services.study_chain import bundle_run as br

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            try:
                br.job_cancelled(job)
            except Exception:  # noqa: BLE001 - `settle` stops the run on its next read
                logger.exception("solve_queue: scenario_bundle cancel of %s not recorded", job.id)
            return
        status, error = "failed", None
        try:
            if not job.storage_dir:
                error = "scenario bundle job has no authorized storage directory"
                return
            log_queue.put(f"scenario bundle: chain starting on {job.project_id}")
            status = br.run_queued(job, stop_event)
            log_queue.put(f"scenario bundle: {job.project_id} {status}")
        except BaseException as exc:  # noqa: BLE001 - recorded, never re-raised
            error = f"{type(exc).__name__}: {exc}"
            logger.exception("solve_queue: scenario_bundle job %s failed", job.id)
        finally:
            log_queue.put(None)
            if status != "aborted":
                br.chain_pending(job)  # before terminal: a cleared job is not gone
            self._finish(job, status, error=error)
            if status != "aborted":
                try:
                    br.chain(job)
                except Exception:  # noqa: BLE001 - the run is stopped, never left running
                    logger.exception("solve_queue: scenario_bundle chain after %s failed", job.id)
                    try:
                        br.chain_failed(job)
                    except Exception:  # noqa: BLE001
                        logger.exception("solve_queue: scenario_bundle stop after %s failed", job.id)

    def _run_chain_feedback_job(self, job: SolveJob) -> None:
        """Run the study chain's feedback loop (`feedback_run.run_queued`) as
        one job. A cancel before it runs writes nothing: the run's log is
        written by the job itself. A raise is recorded, never re-raised."""
        from routers import simulation as sim
        from services.study_chain import feedback_run as fr

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            return
        status, error = "failed", None
        try:
            if not job.storage_dir:
                error = "chain feedback job has no authorized storage directory"
                return
            log_queue.put(f"chain feedback: starting on {job.project_id}")
            status, error = fr.run_queued(job, stop_event)
            log_queue.put(f"chain feedback: {job.project_id} {status}")
        except BaseException as exc:  # noqa: BLE001 - recorded, never re-raised
            error = fr.FS.public_text(f"{type(exc).__name__}: {exc}")
            logger.exception("solve_queue: chain_feedback job %s failed", job.id)
        finally:
            log_queue.put(None)
            self._finish(job, status, error=error)
            try:
                # An end the run could not write (a busy lock, a lost lease): the job is over, so its log is too.
                if job.storage_dir:
                    fr.settle(job.storage_dir)
            except Exception:  # noqa: BLE001 - the next read settles it
                logger.exception("solve_queue: chain_feedback log of %s not settled", job.id)

    def _run_integrated_design_job(self, job: SolveJob) -> None:
        """Run the integrated design (`integrated_design.run.run_queued`) as
        one job. A cancel before it runs writes nothing. Whether the person who
        queued it may still write the project is asked again before the result
        is stored: a design can take long."""
        from routers import simulation as sim
        from services.integrated_design import run as design

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            return
        status, error = "failed", None
        try:
            if not job.storage_dir:
                error = "integrated design job has no authorized storage directory"
                return
            log_queue.put(f"integrated design: starting on {job.project_id}")
            status, error = design.run_queued(job, stop_event, lambda: not _enqueuer_may_not_write(job))
            log_queue.put(f"integrated design: {job.project_id} {status}")
        except BaseException:  # noqa: BLE001 - recorded, never re-raised
            # The kind of the failure is in the log: its text can hold a piece of the project's files.
            error = design.job.CRASHED
            logger.exception("solve_queue: integrated_design job %s failed", job.id)
        finally:
            log_queue.put(None)
            self._finish(job, status, error=error)
            try:
                # An end the run could not write (a busy metadata lock): the job is over, so its steps are too.
                if job.storage_dir:
                    design.settle(job.storage_dir, job.project_key)
            except Exception:  # noqa: BLE001 - the next start of the app settles it
                logger.exception("solve_queue: integrated_design steps of %s not settled", job.id)

    def _run_blender_scene_job(self, job: SolveJob) -> None:
        """Run one site-scene Blender job (`site_scene.blender_job.run_queued`).

        The same claim, log, stop event and persisted status as every other
        kind. The worker is bounded by a wall timeout, and a cancel kills its
        process group within the grace period, so a queued solve behind it
        starts promptly (one dispatcher, by decision)."""
        from routers import simulation as sim
        from services.site_scene import blender_job
        from services.site_scene import blender_worker as bw
        from services.site_scene.contract import SceneError

        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()
        claim = self._claim(job, stop_event, log_queue)
        if claim == "parked":
            return
        if claim == "cancelled":
            self._finish(job, "aborted")
            return

        status, error = "failed", None
        try:
            log_queue.put(f"Blender scene run starting for {job.project_id}")
            meta = blender_job.run_queued(job, stop_event)
            status = "completed"
            log_queue.put(f"Blender scene artifact stored: {meta['artifact_id']}")
        except BaseException as exc:  # noqa: BLE001 - recorded, never re-raised
            if isinstance(exc, bw.WorkerError) and exc.kind == bw.CANCELLED:
                status = "aborted"
                log_queue.put("Blender scene run aborted")
            else:
                # A WorkerError or SceneError message names no host path; anything
                # else (an OSError's filename) is logged here and served by class only.
                if isinstance(exc, (bw.WorkerError, SceneError)):
                    error = str(exc)
                else:
                    error = f"{bw.FAILED}: an internal error stopped the run ({type(exc).__name__})"
                    logger.exception("solve_queue: blender_scene job %s failed", job.id)
                log_queue.put(f"Blender scene run failed: {error}")
        finally:
            log_queue.put(None)
            self._finish(job, status, error=error)

    def _apply_capture(self, job: SolveJob, solved, manifest, final_status) -> None:
        """HH-10 write-back (C6e, C6f): the captured solve's result becomes the
        project's only when, under the project's locks, its full identity
        (exact input fingerprint, edit counter, sidecar sha256) still equals
        the capture's. Otherwise nothing is written: the user's edit stays and
        the job records `applied: false`, so its result is never read as the
        project's."""
        from routers.projects import _hydrate_context_from_disk, _save_context
        from services import solve_capture
        from services.commercial import market_packs
        from services.pypsa_service import PyPSAService

        def settle(applied, reason=None):
            with self._lock:
                job.capture = {**job.capture, "applied": applied, **({"reason": reason} if reason else {})}

        if final_status != "completed":
            settle(False, "not_completed")
            return
        project_dir = pathlib.Path(job.storage_dir)
        with contextlib.ExitStack() as stack:
            key = job.project_key
            resident = stack.enter_context(PyPSAService.hydrate_or_adopt(key)) if key else None
            if resident is not None:
                stack.enter_context(resident.mutation_lock)
                stack.enter_context(resident.solver_state_lock)
                probe = resident
            else:
                probe = PyPSAService.build_context()
                _hydrate_context_from_disk(probe, project_dir, job.project_id)
                probe.storage_dir = str(project_dir)  # the identity reads project files through it
            config = probe.solver_state["solver_config"]
            rule_files = solve_capture.rule_file_hashes(project_dir, config)  # before the compare reads them
            now = solve_capture.current(probe, project_dir)
            if not solve_capture.unchanged(manifest, now):
                settle(False, "inputs_changed")
                return
            # The solved context was hydrated from the capture; it saves into
            # the project's own directory, so `_save_context` keeps that
            # directory's settings table and study-fork owner keys.
            solved.storage_dir = str(project_dir)
            solved.solver_state["eh_study"] = self._study_to_keep(probe, project_dir)
            try:
                # The project's config as it is now, not the job's: `unchanged`
                # passed, so they agree on everything the solve reads, and a
                # finance or business-case edit made meanwhile is kept.
                _save_context(solved, job.project_id, expect=job.project_id,
                              solver_config_override=config,
                              persist_user_ts=True, storage_dir=project_dir)
            except BaseException:
                settle(False, "write_back_failed")  # never read as the project's
                raise
            if resident is not None:
                unwritten = self._write_pending_pin(resident, project_dir, job.project_id)
                _hydrate_context_from_disk(resident, project_dir, job.project_id)
                if unwritten is not None:  # the re-hydrate cleared it: the next save retries
                    resident.solver_state[market_packs.PENDING_KEY] = unwritten
            # Sidecar writers (campus and island routes, the island-cuts apply
            # loop, grid limits, the common-cause groups) hold no context lock,
            # so one may have landed between the compare and the save: the
            # result is then not the project's (GK B, 4 Nov).
            if (solve_capture.sidecar_hashes(project_dir) != now["sidecars"]
                    or solve_capture.rule_file_hashes(project_dir, config) != rule_files):
                settle(False, "inputs_changed")
                return
            settle(True)

    @staticmethod
    def _study_to_keep(probe, project_dir: pathlib.Path) -> dict | None:
        """The project's finished Energy Hub study, for the save of a captured
        solve: its private context holds none, and a save without it drops the
        record from disk. While a study runs, the finished one on disk stays."""
        from routers.compare import _saved_results_state
        from services.study_state import finished_study_record, record_is_running

        study = probe.solver_state.get("eh_study")
        if record_is_running(study):
            return _saved_results_state(project_dir).get("eh_study_record")
        return finished_study_record(study)

    @staticmethod
    def _write_pending_pin(resident, project_dir: pathlib.Path, name: str) -> dict | None:
        """Write the open project's pending market-pack pin beside the config a
        captured solve just saved (SCU06B-PIN-1); the pin when it could not be
        written, else None. The caller holds the solver lock since the identity
        compare, which covers every commercial setting a pack writes, so the
        saved config holds the values this pin names."""
        from services import change_log_service
        from services.commercial import market_packs

        pending = resident.solver_state.get(market_packs.PENDING_KEY)
        if not pending or pending["dir"] != str(project_dir):
            return None
        try:
            market_packs.flush_pending(pending, project_dir)
        except OSError as exc:
            message = f"The market-pack pin could not be written ({exc}); it stays pending."
            logger.warning("market-pack pin not written for %r", name, exc_info=True)
            change_log_service.log("warn", "Project", name, message)
            return pending
        return None

    def _run_solve_job(self, job: SolveJob) -> None:
        """
        Solve one queued project on ITS OWN ProjectContext and persist the
        result. Runs in the dispatcher thread; one job at a time.

        B4.3 — per-project isolation. The dispatcher no longer drains jobs
        through the foreground slot (the old swap-based load_project ->
        run_simulation -> save_project pipeline, which co-opted the active ctx).
        Instead it resolves the right context:

          * project IS the foreground (project_id == active id) → solve the
            RESIDENT in-memory instance in place, so unsaved foreground edits
            are included;
          * project is NOT the foreground → build a fresh background ctx (own
            network + own mutation_lock + own solver_state), hydrate it from
            disk, solve it, and save it — leaving the foreground active ctx
            (a DIFFERENT project) completely untouched.

        All lifecycle/result writes target the SOLVING ctx's solver_state (via
        `ctx_state_update`), never the foreground's `_state`. The transient-row
        marks land on the solving ctx via `PyPSAService.solving_context(ctx)`.
        """
        # Lazy imports: services must not import routers at module load (routers
        # import services -> cycle). The dispatcher is an orchestrator, so
        # reaching into the route-handler logic here is intentional.
        from routers import simulation as sim
        from routers.projects import (
            _hydrate_context_from_disk,
            _safe_project_dir,
            _save_context,
        )
        from services.project_context import may_rewrite_user_ts
        from services.pypsa_service import PyPSAService
        from services.solver_service import run_simulation

        project_id = job.project_id
        me = threading.current_thread()
        stop_event = threading.Event()
        log_queue = sim.BufferedLogQueue()

        final_status = "failed"
        condition: Any = None
        objective: Any = None
        solve_time: Any = None
        error: str | None = None
        t0 = time.time()
        ctx = None
        parked = False
        try:
            # Claim under the bookkeeping lock — but honour an abort that landed
            # in the pop->claim window (abort() flips a still-queued job to
            # cancelled+aborted; the dispatcher already vetted `cancelled` when it
            # popped, but an abort can arrive in the gap between that pop and this
            # claim). Without this re-check the unconditional status="running"
            # below would clobber the abort and the job would solve anyway. The
            # `finally` records the terminal state; returning here skips the solve.
            with self._lock:
                if job.cancelled:
                    final_status = "aborted"
                    return
                if self._draining.is_set():
                    # A desktop quit is in progress (`stop_dispatching`). Leave
                    # the job `queued` — row untouched, boot re-enqueues it.
                    # The check lives HERE, in the same critical section as the
                    # status flip, and not only in `_dispatch_loop`: the quit
                    # thread sets the flag and THEN snapshots `list_jobs()` to
                    # signal every running job, so under this lock either we
                    # see the flag (park) or our flip to `running` completes
                    # first and the snapshot sees and signals us. A check
                    # outside this section leaves a window where the job turns
                    # `running` after the snapshot and nothing ever stops it.
                    parked = True
                    return
                job.status = "running"
                job.started_at = time.time()
                job.stop_event = stop_event
                # Publish the log queue with the status flip, in the SAME
                # critical section. A consumer that sees `running` can then
                # always reach the queue — the microsecond gap between the flip
                # and `ctx_state_update(log_queue=…)` is the race the AppHeader
                # carries a bounded retry for.
                job.log_queue = log_queue

            # Persist `running` before the solve starts. A process that dies
            # mid-solve leaves the row here, which is precisely what boot
            # reconciliation reads to mark the job `interrupted`.
            try:
                from services import solve_job_store

                solve_job_store.record_status(job)
            except Exception:  # noqa: BLE001
                logger.exception("solve_queue: could not persist job %s", job.id)

            # 1. Resolve the context to solve. If the queued project IS the
            #    foreground, solve the resident instance in place (unsaved edits
            #    included). Otherwise build a fresh background ctx and hydrate it
            #    from disk — its own network + mutation_lock + solver_state, so
            #    the foreground active ctx (a different project) is never touched.
            # Step 0b: "is this the foreground?" is no longer a single answer —
            # each SESSION has its own active project. The rule that still means
            # what it meant is RESIDENCY: if this project already has a live
            # in-memory context, solve THAT one in place so the user's unsaved
            # edits are included; otherwise hydrate a private copy from disk.
            # One ProjectContext per project, ALWAYS. This used to build and
            # hydrate a context here and never register it, so
            # `get_context(job.project_key)` answered None for the whole solve
            # and `activate_project` built a SECOND context for the same
            # project — the user edited that copy and the next ordinary save
            # wiped this job's dispatch off disk (defect D-1). Route the miss
            # through the shared hydrate-or-adopt lock and REGISTER what we
            # build, exactly like the other three cold paths.
            # Lock order: hydrate -> _registry_lock -> solve_queue._lock.
            key = job.project_key
            manifest = None

            def _hydrate_fresh():
                fresh = PyPSAService.build_context()
                # Use the directory the ENQUEUING request authorized. Falling
                # back to a name-derived path would resolve under the shared
                # projects root and could land on another org's project.
                src = (
                    pathlib.Path(job.storage_dir)
                    if job.storage_dir
                    else _safe_project_dir(project_id)
                )
                with _owning_org(key, job.enqueued_by_user_id):
                    _hydrate_context_from_disk(fresh, src, project_id)
                return fresh

            if job.capture is not None:
                # HH-10 (study harness 05): solve the captured input on a private
                # context, never the resident one and never registered; its
                # island and template files are the capture's (`storage_dir`).
                from services import solve_capture
                manifest = solve_capture.verify(job.capture)
                ctx = PyPSAService.build_context()
                with _owning_org(key, job.enqueued_by_user_id):
                    _hydrate_context_from_disk(ctx, pathlib.Path(job.capture["dir"]), project_id)
                ctx.storage_dir = job.capture["dir"]
            elif key is None:
                # A legacy or hand-made job carries no registry identity: there
                # is nothing to adopt and no key to register under. Unchanged
                # behaviour for those, which `_may_see` already treats as
                # local-mode-only artefacts.
                ctx = _hydrate_fresh()
            else:
                with PyPSAService.hydrate_or_adopt(key) as resident:
                    if resident is not None:
                        # Resident → solve THAT instance in place so the user's
                        # unsaved foreground edits are included (B4.3).
                        ctx = resident
                    else:
                        ctx = _hydrate_fresh()
                        # Bind UNCONDITIONALLY, and as a unit. `register` below
                        # is unconditional, so a context whose identity was
                        # only half-applied would sit in `_contexts[key]` with
                        # a `registry_key` that falls back to the DISPLAY NAME
                        # (project_context.py:198-200) — the registry saying
                        # one thing and the context another, which is the
                        # re-keying trap CLAUDE.md records. `bind_project`
                        # moves name + org_id + project_uuid + storage_dir
                        # together, so `ctx.registry_key == key` holds for a
                        # job with a storage_dir and for one without.
                        org, sep, uuid_part = key.partition(":")
                        keyed = bool(sep and org and uuid_part)
                        PyPSAService.bind_project(
                            project_id,
                            # A key that is not `org:uuid` can only come from a
                            # hand-made job; name-keying it back is what
                            # `registry_key` does for an unbound context, so
                            # the two still agree.
                            org_id=org if keyed else None,
                            project_uuid=uuid_part if keyed else None,
                            storage_dir=job.storage_dir,
                            ctx=ctx,
                        )
                        PyPSAService.register(key, ctx)

            n = ctx.network
            lock = ctx.mutation_lock
            # THIS job's config, snapshotted at enqueue — not whatever the
            # context holds now. Falling back to the context's config keeps
            # hand-made jobs (and any row written before 0005) working.
            config = ctx.solver_state["solver_config"]
            if job.solver_config_json:
                try:
                    from routers.projects import _solver_config_from_dict

                    config = _solver_config_from_dict(json.loads(job.solver_config_json))
                except Exception:  # noqa: BLE001 — a bad snapshot must not fail the solve
                    logger.exception(
                        "solve_queue: job %s has an unreadable config snapshot; "
                        "falling back to the context's config", job.id,
                    )

            # `_state`-style writer scoped to THIS ctx (the per-context analogue
            # of sim._state_update). run_simulation pushes its side-results
            # through this sink, so they land on the solving ctx — for a
            # background solve that is NOT the foreground's state.
            @solve_snapshot.keeper  # the project's own state: a successful solve keeps its copy (pg 14)
            def ctx_state_update(**kw):
                with ctx.solver_state_lock:
                    ctx.solver_state.update(kw)

            # STUDY-GATE-1 (issue 48): re-checked on the network this job is
            # about to solve, so a job queued or persisted before the enqueue
            # gate (or whose anchor was since withdrawn) fails typed and is
            # never solved. BEFORE the claim and the study check below
            # (template-e2e 55): a refused job never shows the context as
            # `running` nor wipes its results, and a project that is both
            # unlocated and mid-study reads the location refusal. The card goes
            # onto the context here, results untouched, unless a live worker or
            # study owns it (its state is theirs; the job row says why).
            from services import site_location
            from services.project_context import running_study_key

            _no_location = site_location.refusal(
                n, pathlib.Path(job.storage_dir) if job.storage_dir else None)
            if _no_location:
                _kind = _no_location["error_kind"]
                with ctx.solver_state_lock:
                    if (ctx.solver_state.get("thread") is None
                            and running_study_key(ctx.solver_state) is None):
                        ctx.solver_state.update(
                            status="failed", condition=_kind,
                            last_failure=classify_failure("failed", _kind),
                        )
                raise SiteLocationRefused(_no_location)

            # 2. Claim the ctx lifecycle: status=running + a live worker handle
            #    (this thread) so a concurrent foreground /run on the SAME ctx
            #    409s, and wipe stale results so the fresh solve starts clean.
            # Fix review, F3: a live adequacy study on this ctx refuses the
            # claim — checked and claimed under ONE hold of the state lock, so
            # a study publishing concurrently (which holds that lock too)
            # cannot slip between the check and the claim.
            from services.project_context import (
                STUDY_LABELS as _STUDY_LABELS,
                cleared_result_state,
                result_state_after_no_plan,
                running_study_key as _running_study_key,
            )
            with ctx.solver_state_lock:
                _study = _running_study_key(ctx.solver_state)
                if _study is not None:
                    raise RuntimeError(
                        f"{_STUDY_LABELS.get(_study, _study)} is running on "
                        "this project — a queued solve would re-solve the "
                        "network it is measuring. Wait for it to finish, or "
                        "abort it, and queue again.")
                # The claim, under the SAME hold. Fix review (second pass, P7):
                # a separate `ctx_state_update(...)` call re-acquired the RLock
                # after this block had released it, and a study POST landing
                # in that gap was admitted and then solved over. One
                # acquisition, check and claim.
                _earlier_state = {key: ctx.solver_state.get(key) for key in cleared_result_state()}
                ctx.solver_state.update(dict(
                status="running", condition=None, objective=None, solve_time=None,
                last_failure=None,
                stop_event=stop_event, log_queue=log_queue,
                thread=me,
                # Which KIND of worker owns `thread`, mirroring `/run`'s
                # `kind="lopf"` (routers/simulation.py:591-599). Load-bearing now
                # that the context is REGISTERED: without it a background queue
                # solve reads as `"active"` to `shutdown._context_solves()`,
                # which reports it as abortable through `/api/simulation/abort`
                # — it is not; only `solve_queue.abort` can stop it — and it
                # would be counted a second time by `solves_in_flight()`.
                kind="queue",
                # Every per-solve result, DERIVED — see `cleared_result_state`.
                # This list was typed out here and drifted from `/run`'s: it was
                # missing all five `eh_*` keys, so a queued re-solve kept the
                # previous plan's energy-hub tables and persisted them beside
                # the new dispatch. The comment this replaces stated the very
                # invariant the omission broke.
                **cleared_result_state(),
                ))

            # 3. Solve (synchronous; honours stop_event). Writes LOPF dispatch
            #    onto n's _t tables and side-results into ctx.solver_state via the
            #    injected sink. `solving_context(ctx)` retargets the transient-row
            #    registry to THIS ctx so the VOLL-slack / vintage-clone marks (and
            #    the restore-time clear) land on the solving ctx, not the
            #    foreground — the core B4.3 isolation guarantee.
            from services.study_chain.run_record import RunRecord

            # A captured solve runs on the capture's own files, the assumption rows included.
            study_record = RunRecord(
                job.storage_dir, config, log_queue,
                read_from=job.capture["dir"] if manifest is not None else None,
            )
            with PyPSAService.solving_context(ctx):
                status, condition = run_simulation(
                    config, n, lock, stop_event, log_queue,
                    state_update=study_record.through(ctx_state_update),
                )
            solve_time = round(time.time() - t0, 2)
            # Price with THIS job's config, not the foreground's — the myopic
            # branch reads capital_cost defaults (overnight_cost / discount_rate
            # fills) off it, and this runs outside `solving_context(ctx)`.
            # Only for a solve that actually produced one. PyPSA assigns
            # `n._objective` on a SUCCESSFUL solve alone and it survives in the
            # netcdf, so after a failure or an abort it still holds the
            # PREVIOUS run's value — which the queue was publishing onto the
            # job row and the context, showing a cost for an infeasible run.
            objective = (sim._compute_run_objective(n, config)
                         if status in ("ok", "optimal") else None)
            if status == "aborted":
                final_status = "aborted"
            elif status in ("ok", "optimal"):
                final_status = "completed"
            else:
                final_status = "failed"

            # 4. Reflect the result in the ctx lifecycle AND disown the worker
            #    handle (thread=None) so `_save_context`'s `_solver_in_flight_ctx`
            #    gate passes — the solve is done and restore_modelling() reverted
            #    the transient LP transforms, so the network is clean to
            #    serialise. Per-ctx thread-identity guard exactly like the /run
            #    worker: if something disowned us mid-solve (nulls thread), honour
            #    the abandon — don't clobber its state and don't persist.
            if ctx.solver_state.get("thread") is not me:
                # Disowned: a newer run (a concurrent foreground /run on the same
                # project, or a reset) claimed this ctx's solver_state mid-solve.
                # Our result is discarded. Record it as SUPERSEDED — distinct
                # from a user abort, and accurate vs leaving the stale solve
                # `condition` (e.g. "optimal") under status="aborted". We do NOT
                # write ctx.solver_state: a live successor may own it and we'd
                # clobber its in-flight state (the SSE/_state view belongs to the
                # successor now; job.status here is the authoritative queue view).
                final_status = "aborted"
                condition = "superseded"
                error = "Superseded by a newer run on the same project"
            else:
                if final_status != "completed":
                    ctx_state_update(**result_state_after_no_plan(_earlier_state, ctx.solver_state))
                ctx_state_update(
                    status=final_status, condition=condition,
                    objective=objective, solve_time=solve_time, thread=None,
                    # Clear the OWNERSHIP mark with the worker handle it
                    # describes. `kind` outlives `thread` otherwise, and the
                    # context is a plain foreground one again the moment this
                    # returns. `/run` and `run_ac_pf` happen to overwrite
                    # `kind` on their own claim, but `shutdown._context_solves`
                    # skips on `kind` ALONE — so any future worker that claims
                    # `thread` without setting `kind` would inherit an
                    # invisible solve from the last queue job.
                    kind=None,
                )
                # 5. Persist only a clean, successful solve, via `_save_context`
                #    bound to THIS ctx (NOT save_project — that saves the active
                #    foreground). network.nc carries the LOPF dispatch;
                #    results_state.pkl carries AC-PF + lost-load (built from
                #    ctx.solver_state). expect=project_id arms the identity guard.
                #    The save is logged under THIS job's project (`_owning_org`).
                with _owning_org(job.project_key, job.enqueued_by_user_id):
                    if manifest is not None:
                        self._apply_capture(job, ctx, manifest, final_status)
                        if job.capture.get("applied"):  # only then is it a run of the project
                            study_record.write()
                    elif final_status == "completed":
                        _save_context(
                            ctx, project_id, expect=project_id,
                            # THIS job's config — the snapshot it actually solved
                            # with — so `solver_config.json` describes the solve
                            # that `network.nc` holds. Without it the two files
                            # disagreed whenever the context's config had moved on.
                            solver_config_override=config,
                            # The solved project's own series; see `may_rewrite_user_ts`.
                            persist_user_ts=may_rewrite_user_ts(ctx),
                            storage_dir=(
                                pathlib.Path(job.storage_dir) if job.storage_dir else None
                            ),
                        )
                        study_record.write()
        except Exception as exc:  # noqa: BLE001 — record + continue draining
            final_status = "failed"
            error = f"{type(exc).__name__}: {exc}"
            condition = "queue_error"
            from services import solve_capture as _capture
            if isinstance(exc, _capture.CaptureMismatch):
                condition = _capture.MISMATCH  # HH-10 (C6a): nothing was solved
            if isinstance(exc, SiteLocationRefused):
                condition = exc.detail["error_kind"]  # nothing was solved
                error = f"{condition}: {exc.detail['message']}"
            logger.exception("solve_queue: job %s (%r) failed", job.id, project_id)
            try:
                if ctx is not None and ctx.solver_state.get("thread") is me:
                    with ctx.solver_state_lock:
                        # `kind` goes with `thread` here for the same reason as
                        # on the success path above: this context stops being
                        # queue-owned the instant we disown the worker.
                        ctx.solver_state.update(
                            status="failed", condition="queue_error",
                            thread=None, kind=None,
                        )
            except Exception:
                pass
        finally:
            # Release the context if we still own it. The `except Exception`
            # above releases it on the error path and `ctx_state_update` on the
            # success path, so reaching here still holding it means a
            # BaseException escaped — `SystemExit` from admin-enabled user code,
            # or the abort watcher's injected interrupt landing after `disarm()`.
            # `_dispatch_loop` catches BaseException and carries on, which is
            # right for the DISPATCHER and fatal for the CONTEXT: `thread` would
            # stay pointed at the dispatcher, which never exits, so
            # `_solver_in_flight_ctx` read True forever and every save,
            # activate and load of the project 409'd until a restart.
            if ctx is not None:
                try:
                    with ctx.solver_state_lock:
                        if ctx.solver_state.get("thread") is me:
                            ctx.solver_state.update(
                                status="failed", condition="queue_error",
                                thread=None, kind=None,
                            )
                except Exception:  # noqa: BLE001 — never mask the original
                    pass
            # A PARKED job (quit-time drain, see the claim block) skips all of
            # this: it is still `queued`, not terminal — writing `final_status`
            # would turn the park into a bogus `failed` — and no consumer ever
            # saw its log queue (published only with the status flip we never
            # reached), so there is no SSE stream to close.
            if not parked:
                with self._lock:
                    job.condition = condition
                    job.objective = objective
                    job.solve_time = solve_time
                    job.error = error
                # Evidence BEFORE the status flip, as in `_finish`: a caller
                # that sees the terminal status reads the evidence next.
                try:
                    from services import run_evidence as _re
                    _re.publish_queue_run(job, status=final_status, ctx=ctx)
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "solve_queue: run evidence publish failed for %s", job.id,
                    )
                if job.capture is not None:
                    # C6g: settled; the record stays on the job. Removed BEFORE
                    # the status flip so a caller that sees the terminal status
                    # never finds the directory still there.
                    from services import solve_capture
                    solve_capture.remove(job.capture)
                with self._lock:
                    job.status = final_status
                    job.finished_at = time.time()
                # Mirror the terminal record to the job table, OUTSIDE `_lock`:
                # the store opens a database session and `_lock` is documented as
                # short bookkeeping only, never held across I/O.
                try:
                    from services import solve_job_store

                    solve_job_store.record_status(job)
                except Exception:  # noqa: BLE001 — bookkeeping must not fail a solve
                    logger.exception("solve_queue: could not persist job %s", job.id)
                # Close the SSE log stream for this job so the foreground consumer's
                # `done` event fires (run_simulation pushes None on its own success
                # path, but the abort/error paths above may not have).
                try:
                    log_queue.put(None)
                except Exception:
                    pass


# Module-level singleton — the router imports this instance.
solve_queue = SolveQueue()
