"""Plan FIFO enqueue order and elapsed times from a snapshot of pending runs."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from heapq import heapify, heappop, heappush, heapreplace
from math import inf
from statistics import median
from sys import float_info

Seconds = int | float
Slot = tuple[int, Seconds, Seconds] | tuple[None, None, None]


class ScenarioOrderError(ValueError):
    """The proposed order, duration estimates or lane count are invalid."""


@dataclass(frozen=True)
class Run:
    """A pending run with optional seconds in the finite binary64 range."""

    id: str
    name: str
    parent_id: str | None
    estimate_s: Seconds | None


@dataclass(frozen=True)
class Schedule:
    sequence: tuple[str, ...]
    slots: dict[str, Slot]
    total_s: Seconds | None
    notes: tuple[str, ...]


def schedule(
    runs: Iterable[Run], *, priority: Iterable[str] = (), at_once: int = 1
) -> Schedule:
    """Plan the caller's priority first, then ready runs in input order.

    Lanes are zero-indexed and chosen by earliest availability. Timing is an
    estimate from the supplied run times. This function starts no runs.
    """
    if type(at_once) is not int or at_once < 1:
        raise ScenarioOrderError("at_once must be a positive integer")

    by_id: dict[str, Run] = {}
    estimates = []
    for run in runs:
        if run.id in by_id:
            raise ScenarioOrderError(f"Duplicate run id: {run.id}")
        if run.estimate_s is not None:
            if not 0 <= run.estimate_s <= float_info.max:
                raise ScenarioOrderError(f"Invalid estimate for run {run.id}")
            estimates.append(run.estimate_s)
        by_id[run.id] = run

    sequence = list(priority)
    prioritized = set()
    for run_id in sequence:
        if run_id not in by_id:
            raise ScenarioOrderError(f"Unknown priority id: {run_id}")
        if run_id in prioritized:
            raise ScenarioOrderError(f"Duplicate priority id: {run_id}")
        prioritized.add(run_id)

    parents = {
        run.id: run.parent_id for run in by_id.values() if run.parent_id in by_id
    }
    # Validate the full graph because explicit priority bypasses these edges
    # when choosing the enqueue order.
    try:
        TopologicalSorter(
            {child: (parent,) for child, parent in parents.items()}
        ).prepare()
    except CycleError as error:
        loop = " -> ".join(error.args[1])
        raise ScenarioOrderError(f"Run parent loop: {loop}") from error

    # Rank ready runs by their original position. Priority runs are already
    # queued, so their children are eligible from the start.
    ready = []
    children = defaultdict(list)
    for position, run_id in enumerate(by_id):
        if run_id in prioritized:
            continue
        parent = parents.get(run_id)
        if parent is None or parent in prioritized:
            ready.append((position, run_id))
        else:
            children[parent].append((position, run_id))
    heapify(ready)
    while ready:
        _, run_id = heappop(ready)
        sequence.append(run_id)
        for child in children[run_id]:
            heappush(ready, child)

    positions = {run_id: index for index, run_id in enumerate(sequence)}
    notes = []
    slots: dict[str, Slot] = {}
    assumption = median(estimates) if estimates else None
    if assumption == inf:
        # Halve before summing only on overflow. Halving subnormal values
        # on the normal path could otherwise round a positive estimate to zero.
        assumption = median(duration / 2 for duration in estimates) * 2
    lanes = [(0, lane) for lane in range(min(at_once, len(sequence)))]
    for run_id in sequence:
        run = by_id[run_id]
        parent = parents.get(run_id)
        if parent is not None and positions[run_id] < positions[parent]:
            notes.append(
                f"{run.name} starts before {by_id[parent].name}: "
                "it can't take over finished steps"
            )

        if assumption is None:
            slots[run_id] = (None, None, None)
            continue

        duration = run.estimate_s
        if duration is None:
            duration = assumption
            notes.append(f"{run.name} uses an assumed estimate of {duration} s")
        start, lane = lanes[0]
        finish = start + duration
        heapreplace(lanes, (finish, lane))
        slots[run_id] = (lane, start, finish)

    total = max(finish for finish, _ in lanes) if estimates else None
    return Schedule(tuple(sequence), slots, total, tuple(notes))


def move(sequence: Iterable[str], id: str, to: int) -> tuple[str, ...]:
    """Return the order with one run moved to a zero-based final index."""
    reordered = list(sequence)
    if type(to) is not int or not 0 <= to < len(reordered):
        raise ScenarioOrderError(f"Move index is outside the sequence: {to}")
    try:
        reordered.remove(id)
    except ValueError as error:
        raise ScenarioOrderError(f"Unknown run id: {id}") from error
    reordered.insert(to, id)
    return tuple(reordered)
