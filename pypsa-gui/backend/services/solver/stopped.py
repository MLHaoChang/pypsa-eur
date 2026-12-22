# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A solve that a limit stopped before its optimum (E8-10).

linopy files a stop on a time or iteration limit under status "ok". What the
network then holds depends on the model:

* an LP holds the solver's last iterate: a finite objective that no plan has,
  0 or a value below the true minimum. That is no result;
* a MIP can hold a feasible plan, dearer than the optimum by an unknown gap.
  A run may keep it with its condition. A study may not compare it.

LP or MIP is read from the model that was solved, never from the settings:
linearised unit commitment is an LP.
"""

from __future__ import annotations

import contextlib
import math

LIMITS = ("time_limit", "iteration_limit", "terminated_by_limit")
_OK = ("ok", "optimal")


def is_stopped(condition) -> bool:
    return str(condition) in LIMITS


_WORDS = {
    "time_limit": "hit the time limit",
    "iteration_limit": "hit the iteration limit",
    "terminated_by_limit": "stopped at a solver limit",
}


def stop_words(condition) -> str | None:
    """What a condition that names a limit says in plain words, or None. The
    condition may also name a window, a period or the gap."""
    return next((w for limit, w in _WORDS.items() if limit in str(condition)), None)


def _is_mip(n) -> bool:
    """Whether the solved model has integer, binary or semi-continuous
    variables. False when the model can't be read: a stop is then no result."""
    try:
        m = n.model
        return bool(len(m.binaries) or len(m.integers) or len(m.semi_continuous))
    except Exception:  # noqa: BLE001
        return False


def _has_plan(n) -> bool:
    try:
        return math.isfinite(float(n.objective)) and _is_mip(n)
    except (TypeError, ValueError, AttributeError):
        return False


def judge(n, status, condition) -> tuple[str, str]:
    """``(status, condition)`` of one solve of ``n``: a stop that left no
    feasible plan reads "warning", every other ending is unchanged."""
    if status in _OK and is_stopped(condition) and not _has_plan(n):
        return "warning", str(condition)
    return status, condition


def optimum_only(status, condition) -> tuple[str, str]:
    """``judge`` for a solve whose figure is compared with another's: any ending
    but an optimum reads "warning", a MIP's feasible plan and a "suboptimal"
    one included."""
    if status in _OK and str(condition) not in _OK:
        return "warning", str(condition)
    return status, condition


def part_condition(condition, stopped: int, total: int, unit: str) -> str:
    """The condition of a run whose solves are one per ``unit`` (window or
    period) when ``stopped`` of them kept a MIP's unfinished plan."""
    return f"{condition}: {stopped} of {total} {unit}s stopped before the optimum"


class WindowJudge:
    """The judge of `judged_windows`: called as ``n.optimize``."""

    def __init__(self, n, accessor) -> None:
        self._n = n
        self._accessor = accessor
        self.windows = 0
        #: ``(window, condition)``, the first window is 1.
        self.failed: list[tuple[int, str]] = []
        self.kept: list[tuple[int, str]] = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._accessor, name)

    def __call__(self, *args, **kwargs):
        status, condition = judge(self._n, *self._accessor(*args, **kwargs))
        self.windows += 1
        if is_stopped(condition):
            kept = status in _OK
            (self.kept if kept else self.failed).append((self.windows, str(condition)))
        return status, condition


@contextlib.contextmanager
def judged_windows(n):
    """A `WindowJudge` in place of ``n.optimize`` for the length of PyPSA's own
    rolling loop, which reads only the status of each window: a stopped LP
    window is handed to it as a failure, and a stopped MIP window is counted.

    PyPSA keeps the accessor as a plain attribute of the network and its loop
    calls ``n.optimize(snapshots, ...)`` once per window."""
    from services.solver.link_ports import ensure_link_port_frames

    ensure_link_port_frames(n)  # study harness #42; run_simulation did it already
    accessor = n.optimize
    judged = WindowJudge(n, accessor)
    n.optimize = judged
    try:
        yield judged
    finally:
        n.optimize = accessor
