# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Split a core budget and apply each run's helper allocation in its context."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_limit: ContextVar[int | None] = ContextVar("helper_limit", default=None)


def _positive_int(number: int, name: str) -> None:
    if type(number) is not int or number < 1:
        raise ValueError(f"{name} must be a positive integer")


def split(cores: int | None, runs: int, most: int) -> tuple[int, ...]:
    """Share cores less one evenly across runs, with larger shares first."""
    _positive_int(runs, "runs")
    _positive_int(most, "most")
    if cores is not None:
        _positive_int(cores, "cores")
    budget = 1 if cores is None else max(1, cores - 1)
    if runs > budget:
        raise ValueError(f"too many runs ({runs}) for the helper budget ({budget})")
    share, remainder = divmod(min(budget, runs * most), runs)
    return (share + 1,) * remainder + (share,) * (runs - remainder)


def allowed(today: int) -> int:
    """Bound the usual helper count by the allocation for this run."""
    limit = _limit.get()
    return today if limit is None else min(today, limit)


@contextmanager
def given(number: int) -> Iterator[None]:
    """Limit helpers in this context. Nested limits can only lower the count.

    The scheduler must pass the allocation explicitly to a new thread or
    process and enter this context there.
    """
    _positive_int(number, "number")
    token = _limit.set(allowed(number))
    try:
        yield
    finally:
        _limit.reset(token)
