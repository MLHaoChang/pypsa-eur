# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
One run of an integrated design: what happens around the engine.

A run takes its inputs once (``inputs.take``), works on private copies in a folder of its own, and writes only two
things into the project: which step is running or failed, and, when everything is done, the three records with the
result. So the last result stays readable while a run is under way, is stopped or fails.

A run has no resume. It is not kept across a restart of the app: ``settle``, asked with whether a job is alive, turns
what is left of it into a failed step that says so.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import logging
import pathlib
import tempfile
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from services import project_meta, study_chain
from services.adequacy.eh_review import _stored_text
from services.integrated_design import contracts as C
from services.integrated_design import grid_checks, inputs, store
from services.integrated_design.search import Stopped
from services.study_chain import record as R

logger = logging.getLogger(__name__)

COMPLETED, FAILED, ABORTED = "completed", "failed", "aborted"

#: A run is ended after this time, wherever it is: one lane serves the designs of all projects. The search alone plans
#: with at most ``engine.BUDGET_S``.
LONGEST_S = 10 * 3600
#: Characters of the reason of a run that leave the server.
MOST_REASON = 500

#: A result that is longer even with the fewest simulated sets is refused: every list of projects reads the file.
NEVER_MORE_BYTES = 1_000_000

AGAIN = "A new run starts from the beginning."
STOPPED = f"The run was stopped. {AGAIN}"
CUT_OFF = f"The run ended early, for example because the app was restarted. {AGAIN}"
CRASHED = f"The run stopped on an internal error. {AGAIN}"
NO_WRITE = "You can no longer change this project. No result was stored."
LIMITS_CHANGED = (
    "The limits of the study were changed during the run, so its result was not stored. "
    f"{AGAIN}"
)
TOO_LONG = "The run was ended after {hours:g} hours, the longest a run may take. Offer fewer units, or lower their limits, and start again."
NO_REASON = f"The run ended without a result. {AGAIN}"
GONE = "The project is no longer there. No result was stored."
DAMAGED = (
    "What the project stores about the integrated design is damaged, so a run could not store its "
    "result. Restore the project from a copy, then start the run."
)


class Refused(Exception):
    """The run cannot go on, for a reason in the user's words. ``input``: what is missing or wrong, in a few words, and
    ``place`` where in the app it is put right (``words.PLACES``), both for the check before a start."""

    def __init__(self, why: str, input: str = "The project", place: str | None = None):
        super().__init__(why)
        self.input, self.place = input, place


@dataclass(frozen=True)
class Progress:
    """Where a run is: its step, and how many sets of units are done out of how many (None: not counted)."""

    step: str
    done: int | None = None
    of: int | None = None
    storing: bool = False  # the result is made and being stored: too late to stop


class Run:
    """What the engine sees of the run it works for."""

    def __init__(
        self,
        project_dir,
        stop: threading.Event,
        told: Callable[[Progress], None],
    ):
        self._dir, self.stop, self._told = project_dir, stop, told
        self.begun: list[str] = []
        self.too_long = False

    def end(self) -> None:
        """The time is up. The same event as a stop, so that it ends a solve under way too."""
        if not self.stopped():
            self.too_long = True
            self.stop.set()

    def begin(self, step: str) -> None:
        """``step`` of ``record.DESIGN`` starts now."""
        self.check()
        store.mark_attempt(self._dir, step, R.RUNNING)
        self.begun.append(step)
        self._told(Progress(step))

    def progress(self, done: int, of: int) -> None:
        self._told(Progress(self.begun[-1], done, of))

    def store(self) -> None:
        """The engine is done. A stop that comes later finds nothing to stop."""
        self._told(Progress(self.begun[-1], storing=True))
        self.check()

    def stopped(self) -> bool:
        return self.stop.is_set()

    def check(self) -> None:
        if self.stopped():
            raise Stopped


@dataclass(frozen=True)
class Finished:
    """What the engine hands over: the result, and the reason of each step it left out."""

    result: C.Result
    left_out: Mapping[str, str] = dataclasses.field(default_factory=dict)


class Engine(Protocol):
    def __call__(
        self, taken: inputs.Taken, folder: pathlib.Path, goal: C.Goal, run: Run
    ) -> Finished:
        """The design. ``folder`` holds the run's own copies of the project's files. The first step has begun; it begins
        the others, asks ``run`` often whether it is stopped, and writes nothing."""


def refuse(goal: C.Goal) -> None:
    """The goals no engine can fill yet, by name, before a run is queued."""
    if goal.minimise == C.LIFETIME_COST:
        raise Refused(
            "The design cannot look for the lowest lifetime cost yet. Choose the lowest upfront cost.",
            "Goal",
            "goal",
        )


def execute(
    open_project: Callable[[], Any],
    project_dir,
    goal_of: Callable[[inputs.Taken, pathlib.Path], C.Goal],
    engine: Engine,
    stop: threading.Event,
    *,
    may_write: Callable[[], bool],
    told: Callable[[Progress], None] = lambda _p: None,
) -> str:
    """Run the design for the project in ``project_dir``, which ``open_project`` gives as a context. ``goal_of`` reads
    the goal from what the run took and the folder of its files. How it ended; every ending but ``COMPLETED`` leaves its
    reason on the steps it had begun. ``may_write``: whether who started it still may change the project; it
    is asked before the start and again before the result is stored."""
    run = Run(project_dir, stop, told)
    limit = threading.Timer(LONGEST_S, run.end)
    limit.daemon = True
    limit.start()
    try:
        if not may_write():
            raise Refused(NO_WRITE)
        _forget(project_dir)
        run.begin(R.DESIGN.stages[0])
        with tempfile.TemporaryDirectory(prefix="pypsa-design-") as into:
            taken = take(open_project(), project_dir, pathlib.Path(into))
            goal = goal_of(taken, pathlib.Path(into))
            refuse(goal)
            limits = _limits(project_dir)
            done = engine(taken, pathlib.Path(into), goal, run)
        run.store()
        if not may_write():
            raise Refused(NO_WRITE)
        _keep(project_dir, done, taken, limits)
        return COMPLETED
    except Stopped:
        if run.too_long:
            why = TOO_LONG.format(hours=LONGEST_S / 3600)
            return _end(run, project_dir, FAILED, why)
        return _end(run, project_dir, ABORTED, STOPPED)
    except Refused as exc:
        return _end(run, project_dir, FAILED, str(exc))
    except inputs.NotReadable as exc:
        return _end(run, project_dir, FAILED, exc.told)
    except Exception:
        logger.exception("integrated design: the run failed")
        return _end(run, project_dir, FAILED, CRASHED)
    finally:
        limit.cancel()


def take(ctx, project_dir, into: pathlib.Path) -> inputs.Taken:
    """What a run reads, with its own copies of the project's files in ``into``."""
    taken = inputs.take(ctx, project_dir, into)
    _campus_file(project_dir, into)
    return taken


def _campus_file(project_dir, into: pathlib.Path) -> None:
    """The project's own campus file beside the others. What the run takes from it stands among the result's inputs, so
    a later change of it shows there."""
    path, own = grid_checks.own_model(project_dir), grid_checks.own_model(into)
    if path.is_file():
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_bytes(path.read_bytes())


def _there(project_dir) -> bool:
    return project_meta.meta_path(project_dir).is_file()


def _limits(project_dir) -> dict[str, dict]:
    """The limits of the study that each step judges."""
    return {s: study_chain.stage_limits(project_dir, s) for s in R.DESIGN.stages}


def _keep(project_dir, done: Finished, taken: inputs.Taken, limits: Mapping) -> None:
    """The records of the steps, each with what the run read, and the result, one after the other: only now does the
    last result make way."""
    if not _there(project_dir):
        raise Refused(GONE)
    long = len(json.dumps(store._shortened(done.result), indent=2))
    if long > NEVER_MORE_BYTES:
        raise Refused(
            f"The result is too large to store: {long / 1000:,.0f} kB, and at most {NEVER_MORE_BYTES / 1000:,.0f} kB "
            "fit in the project. Offer fewer units, or lower their limits, and start again."
        )
    if _limits(project_dir) != limits:
        raise Refused(LIMITS_CHANGED)
    records = {
        step: store.record_step(
            project_dir,
            step,
            status=R.SKIPPED if step in done.left_out else R.DONE,
            reason=done.left_out.get(step),
            network_fingerprint=taken.network_fingerprint,
            files=taken.files,
            pins=taken.pins,
            judged=limits[step],
        )
        for step in R.DESIGN.stages
    }
    store.store_result(project_dir, done.result, records)


def attempts(project_dir) -> dict[str, dict] | None:
    """The steps of the last run that gave no result. None when the file is damaged where a run writes."""
    stored, problem = project_meta.read_key_checked(project_dir, study_chain.META_KEY)
    _, raw, parse_problem = study_chain._parse_part(stored, R.DESIGN)
    if problem or parse_problem:
        return None
    try:
        return {s: _clean(a) for s, a in raw.items()}
    except R.StageRecordError:
        return None


def _clean(raw) -> dict:
    """A stored attempt as it may leave the server: its project can come from elsewhere."""
    found = R.validate_attempt(raw)
    if found["status"] == R.FAILED:
        found["reason"] = _said(found["reason"])
    return {**found, "at": _dt.datetime.fromisoformat(found["at"]).isoformat()}


def _said(reason: str) -> str:
    return _stored_text(reason, MOST_REASON) or NO_REASON


def stopped_while_waiting(project_dir) -> None:
    """A run that was stopped before it began says so, instead of how the one before it ended."""
    if _there(project_dir):
        _forget(project_dir)
        store.mark_attempt(project_dir, R.DESIGN.stages[0], R.FAILED, reason=STOPPED)


def _forget(project_dir) -> None:
    """How the run before this one ended is told no longer."""
    if attempts(project_dir):
        _write_attempts(project_dir, lambda _now: {})


def _end(run: Run, project_dir, status: str, reason: str) -> str:
    """The reason on every step begun. A run that ends before its first step leaves it there."""
    if _there(project_dir):
        if not run.begun:
            _forget(project_dir)
        for step in run.begun or R.DESIGN.stages[:1]:
            store.mark_attempt(project_dir, step, R.FAILED, reason=_said(reason))
    return status


def settle(project_dir, alive: Callable[[], bool]) -> bool:
    """Whether a run is under way. A step that is marked running without a job behind it (``alive``) is marked failed:
    the app was restarted. A job that waits in the queue has no step yet and is alive."""
    now = attempts(project_dir) or {}
    left = {s: a for s, a in now.items() if a["status"] == R.RUNNING}
    # Asked after the read: a run that ended in between has no running step left by the time it is not alive.
    if alive():
        return True
    if left:
        _cut_off(project_dir, left)
    return False


def _cut_off(project_dir, left: Mapping[str, Mapping]) -> None:
    """Mark the steps ``left`` failed, where they are still as they were read: a run that has started or ended since
    keeps its own."""

    failed = R.build_attempt(R.FAILED, reason=CUT_OFF)
    _write_attempts(
        project_dir,
        lambda now: {
            s: failed if s in left and left[s] == _clean(a) else a
            for s, a in now.items()
        },
    )


def _write_attempts(project_dir, change: Callable[[dict], dict]) -> None:
    def write(stored):
        _, now, problem = study_chain._parse_part(stored, R.DESIGN)
        if problem:
            return stored
        now = change(now)
        part = {**study_chain._part(stored, R.DESIGN), "attempts": now}
        return {**stored, study_chain.DESIGN_KEY: part}

    project_meta.update_key(project_dir, study_chain.META_KEY, write)
