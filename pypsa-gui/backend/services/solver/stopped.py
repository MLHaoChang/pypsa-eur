# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A solve that a limit stopped before its optimum, as a study reads it (E8-10).

The solves themselves follow ``stopped_solves`` (E1-56): a stop with a valid plan
in hand stays "ok" with the solver's condition, a stop without one is "warning".
A run may keep such a plan with its condition. A study may not take it as a
result: it compares the figures of several solves, and a plan dearer than the
optimum by an unknown gap is not comparable.
"""

from __future__ import annotations

import contextlib

from services.solver import inactive_parts

# `counted_windows` stands in the solve call of the rolling loop, so this module is a solve site like the others.
inactive_parts.install()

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


def optimum_only(status, condition) -> tuple[str, str]:
    """For a solve whose figure is compared with another's: any ending
    but an optimum reads "warning", a MIP's feasible plan and a "suboptimal"
    one included."""
    if status in _OK and str(condition) not in _OK:
        return "warning", str(condition)
    return status, condition


def part_condition(condition, stopped: int, total: int, unit: str) -> str:
    """The condition of a run whose solves are one per ``unit`` (window or
    period) when ``stopped`` of them kept a plan a limit stopped."""
    return f"{condition}: {stopped} of {total} {unit}s stopped before the optimum"


class WindowCount:
    """The count of `counted_windows`: called as ``n.optimize``."""

    def __init__(self, accessor) -> None:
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
        status, condition = self._accessor(*args, **kwargs)
        self.windows += 1
        if is_stopped(condition):
            kept = status in _OK
            (self.kept if kept else self.failed).append((self.windows, str(condition)))
        return status, condition


@contextlib.contextmanager
def counted_windows(n):
    """A `WindowCount` in place of ``n.optimize`` for the length of PyPSA's own
    rolling loop, which reads only the status of each window: the run can then
    say which window a limit stopped, and how many kept an unproven plan.

    PyPSA keeps the accessor as a plain attribute of the network and its loop
    calls ``n.optimize(snapshots, ...)`` once per window."""
    accessor = n.optimize
    counted = WindowCount(accessor)
    n.optimize = counted
    try:
        yield counted
    finally:
        n.optimize = accessor
