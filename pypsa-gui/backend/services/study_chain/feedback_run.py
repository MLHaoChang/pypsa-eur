"""
The chain feedback loop as one durable solve-queue task (DC 32 PR2; GK B (110) F5-F10, GK B (112) K1-K9).

``start`` checks the request and queues one job of kind ``chain_feedback`` for the project; ``run_queued`` is
that job's body; ``settle`` and ``view`` are what the status route reads; ``abort`` stops it.

**Private copy (F5, K7).** The job loads the project's SAVED files into a private context
(``ic_sensitivity._load_saved``), reads its sidecars from a private snapshot (``front_runner._snapshot_sidecars``)
and runs the whole driver, every restore included, under ``PyPSAService.solving_context`` of that context. The
live project, its solver state and its investment-case cache are never read or written; the saved files change
only under the study chain's meta key (the feedback log, the planning attempt and, for a converged run, the
planning record).

**Bound inputs (F6, K4).** ``start`` binds the saved network's input fingerprint, and refuses when the open
project differs from its save. After each finished round (that round saved first) the live project is probed
without waiting (``study_chain.network_probe``): a different fingerprint, or a changed save of a project that is
not open, stops the run ``inputs_changed``; a probe that cannot read (busy, no fingerprint) stops it
``inputs_unverified``. A converged end needs one more fresh probe equal to the bound fingerprint, else it ends the
same way and writes no planning record. Either way the finished rounds stay, from the inputs at start.

**Lease (K1, K2).** The log names its worker's process (``owner_replica_id``), its job and a ``lease_until`` that a
heartbeat renews every ``RENEW_S``. A round, the end and each renewal are written only while this process owns
the log, the lease is unexpired, the job is running and the run is current, all read in the one locked change
(``feedback_store``'s ``lease``). ``settle`` ends a running log ``interrupted`` when its own job is gone from this
process, or, for another process's log, only once its lease has expired; a lease further ahead than any worker sets
(an imported log can hold one) counts as expired.

**Admission (F7, K3).** One job per project (``enqueue_unique``) is the exclusion across processes; ``_LOCK`` only
orders this process's start, settle and abort. A #3008 sensitivity chain between its steps holds no job, so its
record is read too (``ic_sensitivity.settle``); a sensitivity start meets this job through ``enqueue_unique``.

**Every end settles (F8, K6).** The planning attempt is marked running at the start and failed, with the run's
end named, on every end but converged (whose record replaces it), a raise included.
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any

from services.study_chain import feedback as F
from services.study_chain import feedback_store as FS

logger = logging.getLogger(__name__)

#: How long a lease lasts, and how often the worker renews it.
LEASE_S = 120.0
RENEW_S = 30.0
#: How far another process's clock may run ahead: a lease further off than ``LEASE_S`` plus this is none of ours.
CLOCK_MARGIN_S = 60.0
STAGE = "planning"
COULD_NOT_CHECK = (
    "could not check the run's job just now: this shows the log as last written"
)
_LOCK = threading.Lock()

#: Every log status a reader maps (GK B (112) a): the words, and whether its rounds are from the inputs at start
#: only. An unknown status reads as not converged.
STATUS_WORDS = {
    FS.RUNNING: "running",
    "converged": "converged",
    "not_converged": "not converged",
    "failed": "failed",
    "stopped": "stopped",
    FS.INTERRUPTED: "interrupted: its worker stopped",
    "budget_ended": "not converged: the time budget ended",
    "inputs_changed": "not converged: the project changed during the run",
    "inputs_unverified": "not converged: the project's inputs could not be checked",
}
EARLIER_INPUTS = ("inputs_changed", "inputs_unverified")


class FeedbackRunError(Exception):
    """A refused start: ``detail`` is the route's ``{"error_kind", "message"}``."""

    def __init__(self, detail: dict, status: int = 409):
        super().__init__(detail["message"])
        self.detail, self.status = detail, status
        self.code, self.message = detail["error_kind"], detail["message"]


def outcome(status: Any) -> dict:
    """How a reader shows a log ``status``: ``{"status", "words", "converged", "settled"}``."""
    known = status in STATUS_WORDS
    return {
        "status": status if known else "unknown",
        "words": STATUS_WORDS[status]
        if known
        else f"not converged (status {status} is not known)",
        "converged": status == "converged",
        "settled": status != FS.RUNNING,
    }


def _kind() -> str:
    from services.solve_queue import KIND_CHAIN_FEEDBACK

    return KIND_CHAIN_FEEDBACK


def _replica() -> str:
    import security

    return security.replica_id()


def _settings(log: Mapping) -> dict:
    return dict(log.get("settings") or {})


def _lease_until(log: Mapping) -> float:
    try:
        return float(log.get("lease_until") or _settings(log).get("lease_until") or 0.0)
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _job_status(job_id: Any) -> str | None:
    from services import solve_queue as sq

    try:
        got = sq.solve_queue.get_job(uuid.UUID(str(job_id)))
    except ValueError:
        return None
    return (got or {}).get("status")


def lease_for(job_id: str, owner: str, clock: Callable[[], float] = time.time):
    """The K1 lease check on a log: this process owns it, the lease is unexpired, the job runs."""

    def lease(log: Mapping) -> None:
        st = _settings(log)
        if st.get("owner_replica_id") != owner:
            raise FS.FeedbackSuperseded(
                "another process owns this feedback run; nothing written"
            )
        if _lease_until(log) <= clock():
            raise FS.FeedbackSuperseded(
                "this feedback run's lease has expired; nothing written"
            )
        if st.get("job_id") != job_id or _job_status(job_id) != "running":
            raise FS.FeedbackSuperseded(
                "this feedback run's job is not running; nothing written"
            )

    return lease


# ── status ──────────────────────────────────────────────────────────────────


def _gone(log: Mapping, clock: Callable[[], float] = time.time) -> str | None:
    """Why a running ``log`` is to end interrupted, or None while its worker may still move it (K2)."""
    st = _settings(log)
    if st.get("owner_replica_id") == _replica():
        state = _job_status(st.get("job_id"))
        if state in ("queued", "running"):
            return None
        return f"its job is {state or 'gone'} and the run did not record its end"
    if 0 < _lease_until(log) - clock() <= LEASE_S + CLOCK_MARGIN_S:
        return None  # another process's live lease: never settled from here
    return "its worker's lease expired (the app restarted or the worker stopped)"


def _fail_attempt(project_dir, reason: str, run_id: str) -> None:
    """Mark the planning attempt failed, only while ``run_id`` is still the log's run: a run started later owns the
    attempt from then on (its own ``mark_attempt``), and a late worker never fails it."""
    from services import study_chain
    from services.study_chain import record as R

    try:
        if (FS.read(project_dir) or {}).get("run_id") != run_id:
            return
        state = study_chain.chain_state(project_dir)
        row = next((s for s in state["stages"] if s["stage"] == STAGE), {})
        if (row.get("attempt") or {}).get("status") == R.RUNNING:
            study_chain.mark_attempt(
                project_dir, STAGE, R.FAILED, reason=FS.public_text(reason)
            )
    except Exception:  # noqa: BLE001 - the log already says why; the attempt is best kept
        logger.exception(
            "chain feedback: planning attempt of %s not marked failed", project_dir
        )


def _settle(project_dir) -> dict | None:
    log = FS.read(project_dir)
    if not log or log.get("status") != FS.RUNNING:
        return log
    reason = _gone(log)
    if reason is None:
        return log
    got = FS.interrupt(
        project_dir, log.get("run_id"), reason, when=lambda now: _gone(now) is not None
    )
    if got is not None:
        _fail_attempt(
            project_dir, f"chain feedback interrupted: {reason}", log.get("run_id")
        )
    return FS.read(project_dir)


def settle(project_dir, *, wait: bool = True) -> tuple[dict | None, bool]:
    """(the log, checked): a running log whose worker is gone is ended ``interrupted`` first. ``wait=False`` (the
    polled GET; K5) never waits on ``_LOCK``: when it is held, the log is returned as written, unchecked."""
    if not _LOCK.acquire(blocking=wait):
        return FS.read(project_dir), False
    try:
        return _settle(project_dir), True
    except TimeoutError:
        if wait:
            raise
        return FS.read(
            project_dir
        ), False  # the meta lock stayed busy: unchecked, the next read settles
    finally:
        _LOCK.release()


def _active_job(project_key: str) -> dict | None:
    from services import solve_queue as sq

    for job in sq.solve_queue.list_jobs():
        if (
            job.get("kind") == _kind()
            and job.get("project_key") == project_key
            and job.get("status") in ("queued", "running")
        ):
            return job
    return None


def view(project_dir, project_key: str, *, wait: bool = False) -> dict:
    """What the status route serves: the run's log as settled, its job, round x of N and elapsed time."""
    log, checked = settle(project_dir, wait=wait)
    job = _active_job(project_key)
    out: dict = {
        "checked": checked,
        "note": None if checked else COULD_NOT_CHECK,
        "job": job,
    }
    if not log:
        out.update(run=None, state=None)
        return out
    st = _settings(log)
    rounds = list(log.get("rounds") or [])
    status = log.get("status")
    out["state"] = outcome(status)
    out["run"] = {
        "run_id": log.get("run_id"),
        "verdict": log.get("verdict"),
        "started_at": log.get("started_at"),
        "ended_at": log.get("ended_at"),
        "round": len(rounds),
        "of": st.get("max_rounds"),
        "elapsed_s": _elapsed(log),
        # F9: one planning run per round plus each check that ran on it.
        "stages_run": sum(1 + len(r.get("checks") or {}) for r in rounds),
        "rounds": rounds,
        "cost_drops": [r["round"] for r in rounds if r.get("cost_drop")],
        "from_inputs_at_start": status in EARLIER_INPUTS,
        "inputs_fingerprint": st.get("fingerprint"),
        "not_run": list(log.get("not_run") or []),
    }
    return out


def _elapsed(log: Mapping) -> float | None:
    import datetime as dt

    try:
        t0 = dt.datetime.fromisoformat(log["started_at"])
        t1 = (
            dt.datetime.fromisoformat(log["ended_at"])
            if log.get("ended_at")
            else dt.datetime.now(dt.UTC)
        )
    except (KeyError, TypeError, ValueError):
        return None
    return round((t1 - t0).total_seconds(), 1)


# ── start and stop ─────────────────────────────────────────────────────────


def _fingerprint(ctx) -> tuple[str | None, frozenset]:
    from services.provenance_graph import runs

    return runs.input_digest_set(ctx, exact=False)


def _load(storage_dir: str, name: str):
    """The saved project as a private context; FeedbackRunError ``chain_feedback_unsaved`` when it has none."""
    from services import ic_sensitivity as ics

    try:
        return ics._load_saved(storage_dir, name)
    except ics.StepStale as exc:
        raise FeedbackRunError(
            {"error_kind": "chain_feedback_unsaved", "message": exc.reason}
        ) from exc
    except FileNotFoundError as exc:
        raise FeedbackRunError(
            {
                "error_kind": "chain_feedback_unsaved",
                "message": "the project has no saved network: save it first",
            }
        ) from exc


def check_settings(max_rounds, budget_s) -> tuple[int, float | None]:
    """The driver's own refusals (F8), before anything is queued."""
    return F._rounds(max_rounds), F._budget_s(budget_s)


def resolve_inputs(
    row, storage_dir: str, network, request: Mapping, grid_code=None
) -> tuple[Any, dict]:
    """(solver config, ``SizingInputs`` fields) for the project, as the preference comparison resolves them."""
    import pathlib

    from routers import compare as C

    directory = pathlib.Path(storage_dir)
    config = C._project_solver_config(directory)
    inputs, *_ = C.project_sizing_inputs(
        row,
        SimpleNamespace(directory=directory),
        network,
        config,
        dict(request),
        grid_code=grid_code,
    )
    return config, inputs


def start(
    row,
    *,
    project_dir,
    project_key: str,
    request: Mapping,
    max_rounds=F.DEFAULT_ROUNDS,
    budget_s=None,
    grid_code=None,
    user_id=None,
    resolve=None,
) -> dict:
    """Queue the run (F7): the job's public view. Refusals raise FeedbackRunError (409) or FeedbackRefusal."""
    from services import ic_sensitivity as ics
    from services import solve_queue as sq
    from services import study_chain

    rounds, budget = check_settings(max_rounds, budget_s)
    if "ram_rows" in request:
        raise FeedbackRunError(
            {
                "error_kind": "chain_feedback_refused",
                "message": "RAM rows: the feedback loop does not take them from the request; its RAM check makes them",
            },
            422,
        )
    sd = str(project_dir)
    with _LOCK:
        log = _settle(sd)
        if (log or {}).get("status") == FS.RUNNING:
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_running",
                    "message": "the chain feedback loop is already running; wait for it or stop it",
                }
            )
        if (ics.settle(sd) or {}).get("status") == "running":
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_project_busy",
                    "message": "the investment case's sensitivities are running; wait for them or stop them",
                }
            )
        ctx = _load(sd, row.name)
        fp, _ = _fingerprint(ctx)
        if fp is None:
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_unsaved",
                    "message": "the saved network's inputs cannot be read",
                }
            )
        probe = study_chain.network_probe(row.name, project_key)
        if probe.fingerprint is None and probe.note != study_chain.NOT_OPEN:
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_project_busy",
                    "message": f"the open project cannot be compared with its save ({probe.note})",
                }
            )
        if probe.fingerprint is not None and probe.matching(fp) != fp:
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_unsaved",
                    "message": "the open project has changes that are not saved: save it first",
                }
            )
        _, inputs = (resolve or resolve_inputs)(
            row, sd, ctx.network, request, grid_code
        )
        if inputs.get("availability_target") is None:
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_refused",
                    "message": "the study basis holds no availability target, which the RAM check judges against",
                },
                422,
            )
        spec = {
            "run_id": uuid.uuid4().hex[:12],
            "project_uuid": str(row.id),
            "request": dict(request),
            "grid_code": grid_code,
            "max_rounds": rounds,
            "budget_s": budget,
            "fingerprint": fp,
        }
        job, created = sq.solve_queue.enqueue_unique(
            row.name,
            project_key=project_key,
            storage_dir=sd,
            solver_config_json=json.dumps(spec),
            enqueued_by_user_id=user_id,
            kind=_kind(),
        )
        if not created:
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_project_busy",
                    "message": f"the project already has a {job.kind} job {job.status}; wait for it or stop it",
                }
            )
        return sq.solve_queue.get_job(job.id) or {
            "id": str(job.id),
            "status": job.status,
        }


def abort(project_dir, project_key: str) -> bool:
    """Stop the run's job (queued or running); False when nothing runs."""
    from services import solve_queue as sq

    with _LOCK:
        job = _active_job(project_key)
    if job is None:
        return False
    sq.solve_queue.abort(uuid.UUID(job["id"]))
    return True


# ── the job ────────────────────────────────────────────────────────────────


def _row(project_uuid: str):
    from db import session as _db
    from db.models import Project

    with _db.SessionLocal() as db:
        row = db.get(Project, uuid.UUID(project_uuid))
        if row is not None:
            db.expunge(row)
        return row


def _sidecars(storage_dir) -> dict:
    from services import solve_capture

    return solve_capture.sidecar_hashes(storage_dir)


def inputs_now(
    name: str, project_key: str, bound: str, storage_dir: str, stamp0, sidecars0=None
) -> str | None:
    """None while the project's inputs are the bound ones, else the end status (K4): ``inputs_changed`` or
    ``inputs_unverified``. Never waits on the project's writer lock (``network_probe``). A solve sidecar that
    changed since the snapshot (an island save moves no edit counter) is a change too."""
    from services import ic_sensitivity as ics
    from services import study_chain

    if sidecars0 is not None and _sidecars(storage_dir) != sidecars0:
        return "inputs_changed"
    probe = study_chain.network_probe(name, project_key)
    if probe.fingerprint is not None:
        return None if probe.matching(bound) == bound else "inputs_changed"
    if probe.note == study_chain.NOT_OPEN:
        return None if ics._saved_stamp(storage_dir) == stamp0 else "inputs_changed"
    return "inputs_unverified"


_ENDS = {
    "inputs_changed": "the project changed during the run; its finished rounds are from the project as it was "
    "when the run started",
    "inputs_unverified": "the project's inputs could not be checked against the run's; its finished rounds are "
    "from the project as it was when the run started",
}


def _budget_ended(out: Mapping, budget_s) -> bool:
    return (
        budget_s is not None
        and out.get("status") == F.NOT_CONVERGED
        and float(out.get("seconds") or 0.0) >= float(budget_s)
        and "budget ended" in str(out.get("verdict") or "")
    )


def run_queued(
    job,
    stop_event: threading.Event,
    *,
    load=None,
    resolve=None,
    sizing=None,
    probe=inputs_now,
    clock: Callable[[], float] = time.time,
) -> str:
    """The queue's body for one run; the queue status for the job."""
    from services.adequacy import front_runner
    from services.adequacy.sizing_loop_runner import SizingInputs
    from services.pypsa_service import PyPSAService
    from services.study_chain import feedback_template as FT
    from services.study_chain import record as R

    from services import ic_sensitivity as ics
    from services import study_chain

    spec = json.loads(job.solver_config_json or "{}")
    sd, run_id, bound = job.storage_dir, spec["run_id"], spec["fingerprint"]
    owner, job_id = _replica(), str(job.id)
    lease = lease_for(job_id, owner, clock)
    ended: dict = {}
    snap = None
    beat_stop = threading.Event()
    marked = False
    try:
        stamp0 = ics._saved_stamp(sd)
        ctx = (load or _load)(sd, job.project_id)
        fp, _ = _fingerprint(ctx)
        row = _row(spec["project_uuid"])
        if row is None:
            raise FeedbackRunError(
                {
                    "error_kind": "chain_feedback_project_missing",
                    "message": "the project is gone",
                }
            )
        # The private snapshot first; the inputs are resolved from the project folder after it, and a sidecar that
        # moved in between ends the run before any round (the inputs then match the snapshot every plan reads).
        snap, sidecars0 = front_runner._snapshot_sidecars(sd)
        config, inputs = (resolve or resolve_inputs)(
            row, sd, ctx.network, spec["request"], spec.get("grid_code")
        )
        resolved_on_snapshot = _sidecars(sd) == (sidecars0 or {})
        template = FT.Template(
            ctx.network,
            config,
            SizingInputs(**inputs),
            run_id=run_id,
            target_availability=inputs["availability_target"],
            stop_event=stop_event,
            storage_dir=snap,
            sizing=sizing,
        )

        def check_inputs() -> str | None:
            try:
                return probe(
                    job.project_id, job.project_key, bound, sd, stamp0, sidecars0
                )
            except Exception:  # noqa: BLE001 - a probe that fails cannot vouch for the inputs
                logger.warning(
                    "chain feedback %s: inputs not checked", run_id, exc_info=True
                )
                return "inputs_unverified"

        def driver(on_round):
            nonlocal marked
            if fp != bound or not resolved_on_snapshot:
                ended["status"] = "inputs_changed"
                return {
                    "status": "inputs_changed",
                    "verdict": _ENDS["inputs_changed"],
                    "rounds": [],
                }
            study_chain.mark_attempt(sd, STAGE, R.RUNNING)
            marked = True
            beat = threading.Thread(
                target=_heartbeat,
                args=(sd, run_id, lease, beat_stop, stop_event, clock),
                daemon=True,
                name=f"chain-feedback-lease-{run_id}",
            )
            beat.start()

            def on_round_checked(round_row):
                on_round(
                    round_row
                )  # the finished round is saved first: it stays whatever comes next
                changed = check_inputs()
                if changed and not ended:
                    ended["status"] = changed
                    stop_event.set()

            with PyPSAService.solving_context(ctx):
                out = F.run_feedback(
                    template.plan,
                    template.checks(),
                    derate_targets=template.derate_targets,
                    max_rounds=spec["max_rounds"],
                    budget_s=spec["budget_s"],
                    stop_event=stop_event,
                    on_round=on_round_checked,
                )
            if out["status"] == F.CONVERGED and not ended:
                changed = (
                    check_inputs()
                )  # K4: a converged end needs a fresh read equal to the bound one
                if changed:
                    ended["status"] = changed
            if ended:
                return {
                    **out,
                    "status": ended["status"],
                    "verdict": _ENDS[ended["status"]],
                    "not_run": [],
                }
            if _budget_ended(out, spec["budget_s"]):
                return {**out, "status": "budget_ended"}
            return out

        settings = {
            "job_id": job_id,
            "owner_replica_id": owner,
            "lease_until": clock() + LEASE_S,
            "max_rounds": spec["max_rounds"],
            "budget_s": spec["budget_s"],
            "fingerprint": bound,
        }
        out = FS.run_and_persist(
            sd,
            run_id,
            driver,
            network_fingerprint=bound,
            settings=settings,
            lease=lease,
        )
        ended["final"] = out["status"]
        if out["status"] == F.CONVERGED and not _wrote_planning(sd, run_id):
            # The end or the record was refused (a lost lease, a planning record replaced mid-run): not this
            # run's plan, so its attempt is not left running.
            ended["final"] = "converged_unwritten"
            ended["reason"] = "its plan was not written as the planning record"
    except FeedbackRunError as exc:
        logger.warning(
            "chain feedback %s on %s: %s", run_id, job.project_id, exc.message
        )
        ended["final"] = "failed"
        ended["reason"] = exc.message
    except Exception as exc:  # noqa: BLE001 - the log says failed (run_and_persist); the job says why
        logger.exception("chain feedback %s on %s failed", run_id, job.project_id)
        ended["final"] = "failed"
        ended["reason"] = f"{type(exc).__name__}: {exc}"
    finally:
        beat_stop.set()
        if snap:
            shutil.rmtree(snap, ignore_errors=True)
        final = ended.get("final", "failed")
        if marked and final != "converged":
            _fail_attempt(
                sd,
                f"chain feedback {final}"
                + (f": {ended['reason']}" if ended.get("reason") else ""),
                run_id,
            )
    final = ended.get("final")
    if final == "converged":
        return "completed"
    if final == F.ABORTED:
        return "aborted"
    return "failed" if final == "failed" else "completed"


def _wrote_planning(sd, run_id: str) -> bool:
    """Whether the log ended converged for ``run_id`` with its plan written as the planning record."""
    log = FS.read(sd) or {}
    return (
        log.get("run_id") == run_id
        and log.get("status") == "converged"
        and bool(log.get("record"))
    )


def _heartbeat(
    sd, run_id, lease, done: threading.Event, stop_event: threading.Event, clock
) -> None:
    """Renew the lease every ``RENEW_S`` until ``done``; a run that has lost it is stopped."""
    while not done.wait(RENEW_S):
        try:
            FS.renew(sd, run_id, lease, clock() + LEASE_S)
        except FS.FeedbackSuperseded:
            stop_event.set()
            return
        except Exception:  # noqa: BLE001 - a busy meta lock: try again on the next beat
            logger.warning(
                "chain feedback %s: lease not renewed this beat", run_id, exc_info=True
            )
