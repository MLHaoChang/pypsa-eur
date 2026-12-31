"""A run that is stopped ends its solve at once (`needed` says which solves run in a process of their own for it).

HiGHS looks for a stop request between the steps of some of its methods. A solve with another one runs in a child
process (`services.highs_worker`), which ``cancelSolve`` ends. Every other solve stays in the app.

linopy runs every HiGHS model of the backend, PyPSA's too, through one function, so it is set there: ``install`` wraps
``linopy.solvers._run_highs_with_keyboard_interrupt`` once per process. That function calls ``run`` on a thread of its
own and ``cancelSolve`` when the run is stopped: here on ``_Child``, which puts the answer on the HiGHS object, where
linopy and the backend read it. A thread that solves waits for its one child, so there are never more of them than
solves that would run in the app. The child leaves out the starting basis; the starting plan goes with the model.
The child loads the main module again, so a script that solves such a model needs ``if __name__ == "__main__":``.
"""

from __future__ import annotations

import contextlib
import functools
import logging
import math
import multiprocessing
import threading

import highspy
import numpy as np
from linopy import solvers

from services import highs_worker
from services.solver import run_deadline

logger = logging.getLogger(__name__)

_IN_THE_APP = ("choose", "simplex")
#: HiGHS keeps to its time limit. One that is over by this much is ended like a stopped one.
GRACE_S = 60.0
_JOIN_S = 10.0
#: The system can't wait on a pipe for longer than some 24 days: past this, without an end.
_LONGEST_WAIT_S = 1e6
NO_ANSWER = (
    "The solver ended without an answer. The computer may be short of memory: try a smaller model, or close other "
    "programs."
)


class NoAnswer(RuntimeError):
    """The solve's process ended, or answered with something that is no result of its model."""


def needed(h: highspy.Highs) -> bool:
    """Whether the model and options of ``h`` ask for a method without a place to stop at."""
    method = str(h.getOptionValue("solver")[1]).lower()
    return bool(h.getHessianNumNz()) or method not in _IN_THE_APP


def _vectors(h: highspy.Highs):
    """The model of ``h``, one vector at a time."""
    model = h.getModel()
    lp, matrix, q = model.lp_, model.lp_.a_matrix_, model.hessian_
    begin = h.getSolution()
    parts = {
        "col_cost": lambda: lp.col_cost_,
        "col_lower": lambda: lp.col_lower_,
        "col_upper": lambda: lp.col_upper_,
        "row_lower": lambda: lp.row_lower_,
        "row_upper": lambda: lp.row_upper_,
        "start": lambda: matrix.start_,
        "index": lambda: matrix.index_,
        "value": lambda: matrix.value_,
        "integrality": lambda: [int(k) for k in lp.integrality_],
        "q_start": lambda: q.start_,
        "q_index": lambda: q.index_,
        "q_value": lambda: q.value_,
        "begin": lambda: begin.col_value if begin.value_valid else [],
    }
    for name, kind in highs_worker.MODEL.items():
        yield name, np.asarray(parts[name](), dtype=kind)


def _head(h: highspy.Highs, limit: float) -> dict:
    now, plain = h.getOptions(), highspy.Highs().getOptions()
    names = [k for k in dir(now) if not k.startswith("_")]
    options = {
        k: getattr(now, k)
        for k in names
        if isinstance(getattr(now, k), (bool, int, float, str))
        and getattr(now, k) != getattr(plain, k)
    }
    options["time_limit"] = limit
    lp, q = h.getLp(), h.getModel().hessian_
    return {
        "options": options,
        "cols": h.getNumCol(),
        "rows": h.getNumRow(),
        "sense": int(lp.sense_),
        "offset": float(lp.offset_),
        "format": int(lp.a_matrix_.format_),
        "q_dim": int(q.dim_),
        "q_format": int(q.format_),
    }


class _Child:
    """What linopy's runner needs of a HiGHS object, for the model of ``h`` in a process of its own."""

    def __init__(self, h: highspy.Highs) -> None:
        self.h = h
        # Read here, on the thread of the run: the end of a run belongs to it.
        self.limit = min(
            float(h.getOptionValue("time_limit")[1]), max(run_deadline.left(), 1.0)
        )
        self._stopped = threading.Event()
        self._lock = threading.Lock()
        self._process = None

    def cancelSolve(self) -> None:  # noqa: N802 - HiGHS's name
        self._stopped.set()
        self._end()

    def _end(self) -> None:
        with self._lock:
            if self._process is not None and self._process.is_alive():
                self._process.kill()

    def run(self) -> None:
        spawn = multiprocessing.get_context("spawn")
        ours, theirs = spawn.Pipe()
        process = spawn.Process(
            target=highs_worker.solve_on, args=(theirs,), daemon=True, name="solve"
        )
        try:
            process.start()
            theirs.close()
            with self._lock:
                self._process = process
            answer = None
            # A stop that came before there was a process to end: it is seen here.
            if not self._stopped.is_set():
                with contextlib.suppress(EOFError, OSError):
                    highs_worker.send(ours, _head(self.h, self.limit), _vectors(self.h))
                    answer = self._answer(ours)
            if self._stopped.is_set():
                self._ended(highspy.HighsModelStatus.kInterrupt)
            elif answer is None:
                raise NoAnswer(NO_ANSWER)
        finally:
            theirs.close()
            ours.close()
            self._end()
            with self._lock:
                self._process = None  # reaped below: its number is not ours any more
            if process.pid is not None:
                process.join(_JOIN_S)
                if process.is_alive():
                    logger.error(
                        "The process of a solve did not end within %g s", _JOIN_S
                    )

    def _answer(self, conn) -> bool | None:
        most = self.limit + GRACE_S
        if not conn.poll(most if most < _LONGEST_WAIT_S else None):
            logger.warning("The solver passed its time limit and was ended.")
            self._ended(highspy.HighsModelStatus.kTimeLimit)
            return True
        kinds = dict.fromkeys(highs_worker.ANSWER, np.float64)
        try:
            head, vectors = highs_worker.receive(conn, kinds)
            self._take(head, vectors)
        except (AttributeError, KeyError, TypeError, ValueError):
            logger.error("The answer of a solve does not fit its model.")
            return None
        return True

    def _take(self, head: dict, vectors: dict) -> None:
        """Check the answer against the model, then put it on ``h``. ValueError, and nothing taken, if it is none."""
        cols, rows = self.h.getNumCol(), self.h.getNumRow()
        status = highspy.HighsModelStatus(_of(int, head["status"]))
        if status not in highspy.HighsModelStatus.__members__.values():
            raise ValueError(status)
        solution, info = highspy.HighsSolution(), highspy.HighsInfo()
        solution.value_valid = head["value_valid"] is True
        solution.dual_valid = head["dual_valid"] is True
        for name in highs_worker.ANSWER:
            size = cols if name.startswith("col_") else rows
            has = solution.value_valid if "value" in name else solution.dual_valid
            if len(vectors[name]) != size and (has or len(vectors[name])):
                raise ValueError(name)
            setattr(solution, name, vectors[name])
        for name, value in head["info"].items():
            now = getattr(info, name)  # AttributeError: a figure that HiGHS has not
            setattr(info, name, _of(type(now), value))
        self._put(
            status,
            solution,
            info,
            _of(float, head["objective"]),
            _of(float, head["runtime"]),
        )

    def _ended(self, status) -> None:
        """No plan: values that are no numbers, at the length of the model."""
        solution = highspy.HighsSolution()
        solution.col_value = np.full(self.h.getNumCol(), np.nan)
        solution.row_dual = np.full(self.h.getNumRow(), np.nan)
        self._put(status, solution, highspy.HighsInfo(), math.nan, self.limit)

    def _put(self, status, solution, info, objective, runtime) -> None:
        h = self.h
        h.getModelStatus = lambda: status
        h.getSolution = lambda: solution
        h.getInfo = lambda: info
        h.getObjectiveValue = lambda: objective
        h.getRunTime = lambda: runtime


def _of(kind: type, value):
    """``value``, which must be of ``kind``; a whole number passes for a float."""
    if type(value) is int and kind is float:
        return float(value)
    if type(value) is not kind:
        raise ValueError(value)
    return value


def install() -> None:
    plain = solvers._run_highs_with_keyboard_interrupt
    if getattr(plain, "own_process", False):
        return

    @functools.wraps(plain)
    def run(h):
        return plain(_Child(h) if needed(h) else h)

    run.own_process = True
    solvers._run_highs_with_keyboard_interrupt = run
