# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The years of the product simulation on several cores (issue 16, part 1).

A year is one task: its outages come from its own number and every plan from its state alone, so a result does not
depend on how many cores share the work or on which of them a year ran. HiGHS keeps one set of threads per process,
so the work goes to processes, as in ``solver/process_uc.py``.
"""

from __future__ import annotations

import hashlib
import multiprocessing
import os
import pickle
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor, wait
from dataclasses import replace

from services.adequacy.product_dispatch import Dispatch
from services.adequacy.product_system import ProductSystem

__all__ = ["Crew", "cores"]

#: ``{key: Dispatch}`` of the system this process works on, with the plans it has made.
_KNOWN: dict[str, Dispatch] = {}


def cores() -> int:
    """How many years to follow at once when nobody says: every core but one, at least 1."""
    return max(1, (os.cpu_count() or 1) - 1)


def _follow(key: str, data: bytes, function: Callable, task):
    if key not in _KNOWN:
        _KNOWN.clear()  # one system at a time: its plans can take hundreds of MB
        _KNOWN[key] = Dispatch(pickle.loads(data))
    return function(_KNOWN[key], task)


class Crew:
    """``workers`` processes for the time of a ``with`` block; with 1 the work stays in this one. ``stop_event``: when
    it is set, the work ends within a second with ``mc.BatchStopped``."""

    def __init__(self, workers: int | None = None, stop_event=None):
        self.workers = cores() if workers is None else int(workers)
        if self.workers < 1:
            raise ValueError("the simulation needs at least one core")
        self.stop_event = stop_event
        self.pool: ProcessPoolExecutor | None = None

    def __enter__(self) -> Crew:
        if self.workers > 1:
            self.pool = ProcessPoolExecutor(
                self.workers, mp_context=multiprocessing.get_context("spawn")
            )
        return self

    def __exit__(self, failed, *_rest) -> None:
        _KNOWN.clear()
        if self.pool is None:
            return
        if failed:
            for process in list(
                (getattr(self.pool, "_processes", None) or {}).values()
            ):
                process.terminate()
        # The pool waits for its processes itself. A second wait here would race with that one.
        self.pool.shutdown(wait=True, cancel_futures=True)

    def on(self, system: ProductSystem) -> Callable[[Callable, Sequence], list]:
        """``spread(function, tasks)``: ``[function(dispatch, task), ...]`` in order, with a ``Dispatch`` of ``system``.
        ``function`` has to be one a process can be sent."""
        from services.adequacy.mc import _check_stop

        # No failure data is in a plan. Without them, a system at both ends of an assumed value is one system.
        plain = replace(
            system,
            machines=(),
            stores=tuple(replace(s, reduced_by=None) for s in system.stores),
        )
        data = pickle.dumps(plain)
        key = hashlib.sha256(data).hexdigest()

        def spread(function: Callable, tasks: Sequence) -> list:
            if self.pool is None:
                out = []
                for task in tasks:
                    _check_stop(self.stop_event)
                    out.append(_follow(key, data, function, task))
                return out
            futures = [self.pool.submit(_follow, key, data, function, t) for t in tasks]
            pending = set(futures)
            while pending:
                _check_stop(self.stop_event)
                done, pending = wait(pending, timeout=1.0)
                for future in done:
                    future.result()  # a fault ends the work at once
            return [future.result() for future in futures]

        return spread
