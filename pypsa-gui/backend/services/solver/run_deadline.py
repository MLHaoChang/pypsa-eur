"""One time limit for all solves of a run.

A run can solve many times: a search for the sizes in rings, the stages of a chain, the rounds of the sizing loop. The
outermost ``one_run`` sets the end, and every one inside it, a study's call of the app's run for example, shares it. It
belongs to the thread, not to the network: a study solves copies. A new thread starts its own with
``one_run(left())``.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

LONGEST_S = 24 * 3600.0

_until: ContextVar[float | None] = ContextVar("run_deadline", default=None)


def _now() -> float:
    return time.monotonic()


@contextmanager
def one_run(seconds: float = LONGEST_S) -> Iterator[None]:
    """A context manager, and a decorator for a function that is a run."""
    if _until.get() is not None:
        yield
        return
    token = _until.set(_now() + seconds)
    try:
        yield
    finally:
        _until.reset(token)


def left() -> float:
    """The seconds left: 0 after the end, infinite outside a run. It never raises: a plan that already holds stays."""
    until = _until.get()
    return float("inf") if until is None else max(until - _now(), 0.0)
