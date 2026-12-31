# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Starting, watching and stopping the design of a project, as one job of the solve queue.

``start`` checks the project as it is saved and queues the job, ``run_queued`` is the job's body, ``view`` is what the
page asks for while it runs, and ``abort`` stops it. The run itself is ``job.execute``.

A run reads the saved project, opened a second time for it alone, so the user can go on working. It is started only when
the open project is as it was saved.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import logging
import pathlib
import tempfile
import threading
import uuid
from collections.abc import Callable
from typing import Any

from services import flow_service, study_chain
from services.integrated_design import contracts as C
from services.integrated_design import goal as G
from services.integrated_design import engine, inputs, job
from services.study_chain import record as R

logger = logging.getLogger(__name__)

#: What computes a design. None: not built yet, and ``start`` says so.
ENGINE: job.Engine | None = engine.design

QUEUED, RUNNING, STOPPED, FAILED, IDLE = (
    "queued",
    "running",
    "stopped",
    "failed",
    "idle",
)
#: ``view()["state"]``. ``idle``: nothing runs, and the last run, if there was one, stored its result.
STATES = (QUEUED, RUNNING, STOPPED, FAILED, IDLE)

BUSY, UNSAVED, REFUSED, NOT_RUNNING = (
    f"integrated_design_{x}" for x in ("busy", "unsaved", "refused", "not_running")
)

#: One start of a project at a time; it opens the saved network, which can take long.
_locks: dict[str, threading.Lock] = {}
#: Where the job of each project is, as its run told last.
_progress: dict[str, job.Progress] = {}
#: The projects that are being checked before a start, and how many may be at once in the whole process.
_checking: set[str] = set()
_lock_checks = threading.Lock()
MOST_CHECKS = 2
CHECK_BUSY = "The app is checking projects at the moment. Ask again in a few seconds."


SETTINGS_DAMAGED = "The project's saved settings cannot be read. Restore the project from a copy, then start the run."
NETWORK_DAMAGED = "The project's saved network cannot be read. Restore the project from a copy, then start the run."


class StartError(Exception):
    """No run was started, for a reason in the user's words. ``kind`` is one of the names above."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def goal_of(network, config, folder) -> C.Goal:
    """The goal of the project whose files are in ``folder``. ``job.Refused`` when it cannot be read."""
    marker = flow_service.read_template(pathlib.Path(folder))
    if marker and not isinstance(marker.get("pack_overrides") or {}, dict):
        marker = {**marker, "pack_overrides": None}
    settings = _plain(config)
    try:
        # As the goal page reads it, growth factors included.
        return G.read(settings, marker, G.offer_of(marker, network, settings)).goal
    except G.GoalError as exc:
        raise job.Refused(f"The goal cannot be used: {exc}", "Goal", "goal") from exc


def missing(folder, name: str) -> tuple[Any, list[engine.Reason]]:
    """The project saved in ``folder`` as a run opens it, None where it cannot, and everything that stops the run or
    leaves its answer open. The run's own code says it (``job.execute``); nothing is written."""
    if job.attempts(folder) is None:
        return None, [engine.Reason("The stored design", job.DAMAGED, None)]
    try:
        ctx = _open_saved(folder, name)
        with tempfile.TemporaryDirectory(prefix="pypsa-design-") as into:
            files = pathlib.Path(into)
            taken = job.take(ctx, folder, files)
            n, config = taken.network, taken.solver_config
            out, goal = [], C.Goal(C.CAPEX)
            try:
                goal = goal_of(n, config, files)
                job.refuse(goal)
            except job.Refused as exc:
                out.append(engine.reason_of(exc))
            return ctx, out + engine.missing(n, config, files, goal)
    except job.Refused as exc:
        return None, [engine.reason_of(exc)]
    except inputs.NotReadable as exc:
        return None, [engine.Reason("The project", exc.told, None)]
    except Exception as exc:  # noqa: BLE001 - the run would end on it as well
        engine.log_unforeseen(exc)
        return None, [engine.Reason("The project", engine.NOT_CHECKED, None)]


def can_run(name: str, *, project_dir, project_key: str) -> dict:
    """Whether a run of the project ``name``, as it is saved, would start, and everything that stops it or leaves its
    answer open. ``saved``: whether the open project is as it was saved, None when that is not known now.
    ``StartError`` with ``BUSY`` where the project, or as many others as there may be, is being checked: nobody waits
    here, since each check holds a thread of the server."""
    with _lock_checks:
        if project_key in _checking or len(_checking) >= MOST_CHECKS:
            raise StartError(BUSY, CHECK_BUSY)
        _checking.add(project_key)
    try:
        return _checked(name, project_dir, project_key)
    finally:
        with _lock_checks:
            _checking.discard(project_key)


def _checked(name: str, project_dir, project_key: str) -> dict:
    from services.integrated_design.words import MOST_ROWS

    ctx, reasons = missing(project_dir, name)
    saved = None
    if ctx is not None:
        try:
            _as_saved(ctx, name, project_key)
            saved = True
        except StartError as exc:
            saved = False if exc.kind == UNSAVED else None
    return {
        "ready": not any(x.blocks for x in reasons),
        "saved": saved,
        "reasons": [_shown(x) for x in reasons[:MOST_ROWS]],
        "more": max(0, len(reasons) - MOST_ROWS),
    }


def _shown(x: engine.Reason) -> dict:
    from services.integrated_design.words import MOST_TEXT, PLACES, _clean

    where = None if x.place is None else {"id": x.place, "name": PLACES[x.place]}
    return {
        "input": _clean(x.input),
        "why": _clean(x.why, MOST_TEXT),
        "where": where,
        "blocks": x.blocks,
    }


def _plain(config: Any) -> dict:
    return dataclasses.asdict(config)


def _starting(project_key: str) -> threading.Lock:
    return _locks.setdefault(project_key, threading.Lock())


def _open_saved(project_dir, name: str):
    from services import ic_sensitivity

    if study_chain._solver_config(project_dir)[1]:
        raise job.Refused(SETTINGS_DAMAGED)
    try:
        return ic_sensitivity._load_saved(str(project_dir), name)
    except ic_sensitivity.StepStale as exc:
        raise job.Refused("The project was being saved. Start the run again.") from exc
    except FileNotFoundError as exc:
        raise job.Refused("The project has no saved network. Save it first.") from exc
    except Exception as exc:  # noqa: BLE001 - what a damaged file does is not known, nor what its message holds
        logger.warning("integrated design: the saved project: %s", type(exc).__name__)
        raise job.Refused(NETWORK_DAMAGED) from None


def _active(project_key: str) -> dict | None:
    from services import solve_queue as sq

    for found in sq.solve_queue.list_jobs():
        if (
            found.get("kind") == sq.KIND_INTEGRATED_DESIGN
            and found.get("project_key") == project_key
            and found.get("status") in (QUEUED, RUNNING)
        ):
            return found
    return None


def start(row, *, project_dir, project_key: str, user_id=None) -> dict:
    """Queue a run for the project ``row``: the job, as the queue shows it."""
    from services import solve_queue as sq

    if ENGINE is None:
        raise StartError(
            REFUSED, "This version of the app cannot run a design yet. Update the app."
        )
    with _starting(project_key):
        ctx, reasons = missing(project_dir, row.name)
        if stops := [_shown(x)["why"] for x in reasons if x.blocks]:
            from services.integrated_design.words import MOST_ROWS

            more = len(stops) - MOST_ROWS
            rest = [f"And {more} more."] if more > 0 else []
            raise StartError(REFUSED, " ".join(stops[:MOST_ROWS] + rest))
        _as_saved(ctx, row.name, project_key)
        made, created = sq.solve_queue.enqueue_unique(
            row.name,
            project_key=project_key,
            storage_dir=str(project_dir),
            solver_config_json="{}",
            enqueued_by_user_id=user_id,
            kind=sq.KIND_INTEGRATED_DESIGN,
        )
        if not created:
            raise StartError(
                BUSY,
                "A design of this project is already waiting or running.",
            )
    return sq.solve_queue.get_job(made.id) or {"id": str(made.id), "status": QUEUED}


def _as_saved(saved, name: str, project_key: str) -> None:
    """Refused when the open project is not known to be as it was saved."""
    from services.study_chain import feedback_run as FR

    fingerprint, _ = FR._fingerprint(saved)
    if fingerprint is None:
        raise StartError(UNSAVED, "The saved network cannot be read. Save it again.")
    probe = FR._probe(name, project_key)
    if probe.fingerprint is None:
        if probe.note != study_chain.NOT_OPEN:
            raise StartError(BUSY, "The project is being changed. Try again.")
        return
    live = study_chain._resident(name, project_key)
    same = live is not None and inputs._of_context(live) == inputs._of_context(saved)
    if probe.matching(fingerprint) != fingerprint or not same:
        raise StartError(
            UNSAVED, "The project has changes that are not saved. Save it first."
        )


def abort(project_dir, project_key: str) -> bool:
    """Stop the run, waiting or running. False when there is none, or when its result is already being stored."""
    from services import solve_queue as sq

    found = _active(project_key)
    at = _progress.get(project_key)
    if found is None or (at and at.storing):
        return False
    sq.solve_queue.abort(uuid.UUID(found["id"]))
    return True


def stopped_while_waiting(queued) -> None:
    """The queue calls it when a job was stopped before it began, from the page or from the queue's own list. The job
    is stopped whatever happens here, so nothing is raised."""
    key = queued.project_key
    try:
        with _starting(key):
            # A run that was started since tells its own story.
            if queued.storage_dir and _active(key) is None:
                job.stopped_while_waiting(queued.storage_dir)
    except Exception as exc:  # noqa: BLE001 - a damaged or busy file
        logger.warning("integrated design: a stop is not noted: %s", type(exc).__name__)


def view(project_dir, project_key: str) -> dict:
    """Where the run is: its state, the steps, how many sets of units are done, and why the last run gave no result.
    The page asks often, so it writes nothing: ``settle`` does."""
    # The job first: once it is gone, its run has written how it ended.
    found = _active(project_key)
    stored = job.attempts(project_dir)
    attempts = stored or {}
    # A step left running without a job behind it was cut off, and is settled at the next start of the app.
    failed = [a["reason"] or job.CUT_OFF for a in attempts.values()]
    ended = None if found else [s for s in R.DESIGN.stages if s in attempts]
    at = _progress.get(project_key) if found else None
    reason = failed[0] if failed and not found else None
    if found:
        state = found["status"]
    elif stored is None:
        state, reason = FAILED, job.DAMAGED
    elif failed:
        state = STOPPED if reason == job.STOPPED else FAILED
    else:
        state = IDLE
    return {
        "state": state,
        "job_id": found and found["id"],
        "steps": [
            {"id": s, "state": _step(s, at, found is not None, attempts)}
            for s in R.DESIGN.stages
        ],
        "sets_done": at and at.done,
        "sets": at and at.of,
        "reason": reason,
        # The step in which the last run ended without a result, and when.
        "ended_in": ended[-1] if ended else None,
        "ended_at": attempts[ended[-1]]["at"] if ended else None,
        "started_at": _utc(found and found["started_at"]),
    }


def _utc(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    at = _dt.datetime.fromtimestamp(seconds, _dt.UTC)
    return at.isoformat(timespec="seconds")


def settle(project_dir, project_key: str) -> None:
    """A step that is still marked running, with no job behind it, is marked failed."""
    job.settle(project_dir, lambda: _active(project_key) is not None)


def _step(step: str, at: job.Progress | None, under_way: bool, attempts) -> str:
    """``waiting``, ``running``, ``done`` or ``failed``; ``done`` in a run under way is "computed, not stored yet"."""
    if under_way:
        order = R.DESIGN.stages
        here = order.index(at.step) if at else -1
        place = order.index(step)
        return "done" if place < here else "running" if place == here else "waiting"
    return "failed" if step in attempts else "waiting"


def run_queued(
    queued, stop: threading.Event, may_write: Callable[[], bool]
) -> tuple[str, str | None]:
    """The body of the job: how it ended, and why when it gave no result."""
    key, folder = queued.project_key, queued.storage_dir
    try:
        ended = job.execute(
            lambda: _open_saved(folder, queued.project_id),
            folder,
            lambda taken, files: goal_of(taken.network, taken.solver_config, files),
            ENGINE or _none_yet,
            stop,
            may_write=may_write,
            told=lambda at: _progress.__setitem__(key, at),
        )
    finally:
        _progress.pop(key, None)
    # The job still counts as running here, so ``view`` does not say it yet.
    reasons = (a["reason"] for a in (job.attempts(folder) or {}).values())
    return ended, next(reasons, None) if ended == job.FAILED else None


def _none_yet(taken, folder, goal, run):
    raise job.Refused(
        "This version of the app cannot run a design yet. Update the app."
    )
