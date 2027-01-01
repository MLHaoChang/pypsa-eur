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
from contextvars import ContextVar, Token

LONGEST_S = 24 * 3600.0

_until: ContextVar[float | None] = ContextVar("run_deadline", default=None)
_seconds: ContextVar[float] = ContextVar("run_seconds", default=float("inf"))


def _now() -> float:
    return time.monotonic()


def begin(seconds: float = LONGEST_S) -> Token | None:
    """Set the end, unless a run around this one has. Give the answer to ``finish``, whatever happens in between."""
    if _until.get() is not None:
        return None
    _seconds.set(seconds)
    return _until.set(_now() + seconds)


def finish(token: Token | None) -> None:
    if token is not None:
        _until.reset(token)


@contextmanager
def one_run(seconds: float = LONGEST_S) -> Iterator[None]:
    """A context manager, and a decorator for a function that is a run."""
    token = begin(seconds)
    try:
        yield
    finally:
        finish(token)


def length() -> float:
    """The seconds the run has in all, infinite outside a run."""
    return _seconds.get() if _until.get() is not None else float("inf")


def left() -> float:
    """The seconds left: 0 after the end, infinite outside a run. It never raises: a plan that already holds stays."""
    until = _until.get()
    return float("inf") if until is None else max(until - _now(), 0.0)
