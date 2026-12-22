# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The search for the cheapest set of units that reaches the reliability goal (P0).

Every set is judged by the same outage draws (``Judge``), so two sets differ by their units only. A set
that misses the goal rules out every smaller one: fewer units cannot do better. That holds only while more units never make the shortfall worse, which is **checked, not assumed**: each new result is
compared with every set simulated before, and at the first larger set that comes out worse the shortcut is dropped
and every set is tried (``Found.full_search``).

A set is chosen on its mean (``<=`` the limit), never on the end of its range. Draws are added to a set until its
95 % range is on one side of the limit, or ``max_batches`` is reached. The answer is ``proven`` only when the chosen
set's whole range reaches the goal and every cheaper set is, or is part of, one whose whole range misses it;
otherwise it is ``undecided``.

Pure: no network, no file.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

from services.integrated_design import contracts as C

#: Two means closer than this (h/yr) count as equal in the check that more units are never worse.
SAME_H = 1e-9


class Stopped(Exception):
    """The run was cancelled: there is no result."""


class Estimate(Protocol):
    """What the search needs of a judged set: the mean and range in h/yr over ``batches`` batches of equal size, and
    the mean over the first ``k`` of them."""

    mean: float
    low: float
    high: float
    batches: int

    def mean_of(self, k: int) -> float: ...


class Judge(Protocol):
    def __call__(self, units: C.UnitSet, batches: int) -> Estimate: ...


@dataclass(frozen=True)
class Offer:
    """One set on offer and its cost."""

    units: C.UnitSet
    capex_eur: float
    annual_cost_eur: float


@dataclass(frozen=True)
class Found:
    """``tried`` holds every simulated set in order of capex."""

    chosen: Offer
    outcome: str
    tried: tuple[tuple[Offer, Estimate], ...]
    full_search: bool


def offers(
    candidates: Iterable[C.Candidate], at_least: Mapping[str, int] | None = None
) -> list[Offer]:
    """Every set of the offered units that holds ``at_least``, cheapest first."""
    cands, floor = list(candidates), dict(at_least or {})
    ranges = [range(floor.get(c.id, 0), c.max_units + 1) for c in cands]
    out = [
        Offer(
            C.UnitSet({c.id: k for c, k in zip(cands, ks)}),
            math.fsum(c.capex_eur * k for c, k in zip(cands, ks)),
            math.fsum(c.annual_cost_eur * k for c, k in zip(cands, ks)),
        )
        for ks in itertools.product(*ranges)
    ]
    return sorted(out, key=_order)


def _order(o: Offer) -> tuple:
    return (o.capex_eur, o.annual_cost_eur, sum(o.units.counts.values()))


def _side(est: Estimate, limit: float) -> str:
    if est.high <= limit:
        return C.REACHED
    return C.NOT_REACHED if est.low > limit else C.NOT_DECIDED


class _Run:
    def __init__(self, sets, judge, limit, max_batches):
        self.sets = {o.units: o for o in sets}
        self.judge, self.limit, self.max_batches = judge, limit, max_batches
        self.done: dict[C.UnitSet, Estimate] = {}
        self.worse_seen = False

    def look(self, units: C.UnitSet, *, settle: bool = True) -> Estimate:
        """The set's estimate, with draws added until the goal is settled for it (``settle``) or none are left."""
        est = self.done.get(units) or self.judge(units, 1)
        while (
            settle
            and est.batches < self.max_batches
            and _side(est, self.limit) == C.NOT_DECIDED
        ):
            est = self.judge(units, min(2 * est.batches, self.max_batches))
        self.done[units] = est
        self._check(units, est)
        return est

    def _check(self, units: C.UnitSet, est: Estimate) -> None:
        for other, oe in self.done.items():
            if other == units:
                continue
            k = min(est.batches, oe.batches)
            here, there = est.mean_of(k), oe.mean_of(k)
            if (units.covers(other) and here > there + SAME_H) or (
                other.covers(units) and there > here + SAME_H
            ):
                self.worse_seen = True


def search(sets: list[Offer], judge: Judge, limit: float, max_batches: int) -> Found:
    """The cheapest of ``sets`` whose mean shortfall is at most ``limit`` (module docstring)."""
    if not sets:
        raise ValueError("no set to search")
    run = _Run(sets, judge, limit, max_batches)
    order = [o.units for o in sorted(sets, key=_order)]
    chosen = _shortcut(run, order)
    if chosen is not None and not run.worse_seen:
        # The page says what each unit is worth, so every "one fewer" is simulated. They are cheaper sets too: one
        # that did reach the goal shows that the shortcut was wrong.
        for cid, k in chosen.counts.items():
            fewer = C.UnitSet({**chosen.counts, cid: k - 1})
            if fewer in run.sets:
                run.look(fewer, settle=False)
    if run.worse_seen:
        for units in order:
            run.look(units)
        chosen = next((u for u in order if run.done[u].mean <= limit), None)

    def side(units: C.UnitSet) -> str:
        return _side(run.done[units], limit)

    settled_misses = [u for u in run.done if side(u) == C.NOT_REACHED]

    def certain_miss(units: C.UnitSet) -> bool:
        if run.worse_seen:
            return units in settled_misses
        return any(m.covers(units) for m in settled_misses)

    tried = tuple((run.sets[u], run.done[u]) for u in order if u in run.done)
    if chosen is None:
        nearest = min(tried, key=lambda t: t[1].mean)[0]
        outcome = C.UNREACHABLE if all(certain_miss(u) for u in order) else C.UNDECIDED
        return Found(nearest, outcome, tried, run.worse_seen)
    cheaper = order[: order.index(chosen)]
    if side(chosen) != C.REACHED or not all(certain_miss(u) for u in cheaper):
        outcome = C.UNDECIDED
    else:
        outcome = C.NOT_NEEDED if chosen == order[0] else C.PROVEN
    return Found(run.sets[chosen], outcome, tried, run.worse_seen)


def _shortcut(run: _Run, order: list[C.UnitSet]) -> C.UnitSet | None:
    """The cheapest set that reaches the goal, trying as few as the rule "fewer units are never better" allows:
    of the sets that could still be the answer, always the one that rules out the most either way. Ends early once a larger set came out worse (``worse_seen``)."""
    limit = run.limit
    if run.look(order[0]).mean <= limit:
        return order[0]
    largest = max(order, key=lambda u: sum(u.counts.values()))
    if run.look(largest).mean > limit:
        return None
    best, left = largest, order[1 : order.index(largest)]
    while left and not run.worse_seen:
        # A miss drops what the set covers, a hit drops every dearer set: the one whose worse case drops the most.
        units = max(
            left,
            key=lambda u: min(
                sum(u.covers(v) for v in left), len(left) - left.index(u)
            ),
        )
        if run.look(units).mean <= limit:
            best, left = units, left[: left.index(units)]
        else:
            left = [u for u in left if not units.covers(u)]
    return best
