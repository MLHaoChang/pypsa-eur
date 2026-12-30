# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The search for the cheapest set of units that reaches the goal.

Every offered set is simulated: no rule such as "more units are never worse" is used to leave one out. Only when there
are more sets than the caller measured time for (``C.SearchLimit``) are the dearest left out, and the result says so.

The number of looks is fixed before the run. After a look only the sets that are still undecided get more draws. The
answer is then simulated once more on fresh draws (``Judge.confirm``), and its goal state is that one's; when the fresh
draws disagree, the outcome is "not decided" and the search does not move on to the next set.

Pure: no network, no file, no random number. What the rows show is ``contracts.search_outcome``'s to say.
"""

from __future__ import annotations

import dataclasses
import heapq
import itertools
import math
from collections.abc import Callable, Iterable, Iterator
from typing import Protocol

from services.integrated_design import contracts as C

#: How often the range of a set is looked at, at most, and the new draws before each look.
LOOKS, DRAWS_A_LOOK = 5, 20_000
#: The draws of the confirmation: near the goal 100,000 are too few.
CONFIRMING_DRAWS = 320_000


class Stopped(Exception):
    """The run was cancelled: there is no result."""


class Judge(Protocol):
    """Simulates one set."""

    def look(self, units: C.UnitSet, looks: int) -> C.Evaluated:
        """Its figures after ``looks`` looks: the draws of the earlier ones and ``DRAWS_A_LOOK`` new ones."""

    def confirm(self, units: C.UnitSet) -> C.Evaluated:
        """Its figures on ``CONFIRMING_DRAWS`` draws that no look has used."""


def on_offer(candidates: Iterable[C.Candidate]) -> int:
    """How many sets the candidates make, the one without upgrades included."""
    return math.prod(c.max_units + 1 for c in candidates)


def cheapest_first(candidates: tuple[C.Candidate, ...]) -> Iterator[C.UnitSet]:
    """The sets on offer in the order of ``C.capex_key``, one at a time: a staged site offers more than can be listed.
    A set is dearer than the ones with one unit fewer, so only their neighbours can come next."""
    prices = {c.id: c.capex_eur for c in candidates}
    nothing = C.UnitSet()
    queue, seen = [(C.capex_key(nothing, prices), nothing.counts)], {nothing}
    while queue:
        _, counts = heapq.heappop(queue)
        yield C.UnitSet(counts)
        for c in candidates:
            if counts.get(c.id, 0) < c.max_units:
                more = C.UnitSet({**counts, c.id: counts.get(c.id, 0) + 1})
                if more not in seen:
                    seen.add(more)
                    heapq.heappush(queue, (C.capex_key(more, prices), more.counts))


def _nearest(goal: C.Goal, rows: tuple[C.Evaluated, ...]) -> int:
    """The place of a set that no other is closer to the goal than, among those that hold the project's limits when
    there are any."""
    holding = [k for k, r in enumerate(rows) if not r.breaks]
    best, *others = holding or range(len(rows))
    for k in others:
        if C.closer(rows[k], rows[best], goal):
            best = k
    return best


def search(
    goal: C.Goal,
    candidates: tuple[C.Candidate, ...],
    judge: Judge,
    limit: C.SearchLimit | None = None,
    on_progress: Callable[[int, int], None] = lambda done, of: None,
    stopped: Callable[[], bool] = lambda: False,
) -> C.Upgrade:
    """The cheapest set of ``candidates`` that is an answer. ``limit``: simulate only the cheapest ``limit.sets``.
    ``on_progress`` hears how many sets are done with one look; ``stopped`` is asked before each simulation."""
    of = on_offer(candidates)
    limit = limit if limit and of > limit.sets else None
    prices = {c.id: c.capex_eur for c in candidates}
    order = list(itertools.islice(cheapest_first(candidates), limit and limit.sets))

    def ask(simulate, *args) -> C.Evaluated:
        if stopped():
            raise Stopped
        return simulate(*args)

    rows: dict[C.UnitSet, C.Evaluated] = {}
    for look in range(1, LOOKS + 1):
        for units in order:
            if look == 1 or _needs_draws(rows[units]):
                rows[units] = ask(judge.look, units, look)
            if look == 1:
                on_progress(len(rows), len(order))

    found = tuple(sorted(rows.values(), key=lambda r: C.goal_key(goal, prices, r)))
    fits = [r.fits() for r in found]
    free = [r.fits(ignore_limits=True) for r in found]
    has_limits = any(r.limits for r in found)
    if not goal.targets:
        # Without a goal there is nothing to add.
        chosen = next(k for k, r in enumerate(found) if not r.units.counts)
    elif True in fits:
        chosen = fits.index(True)
    else:
        chosen = _nearest(goal, found)
    drawn = any(i.draws for i in found[chosen].indices)
    up = C.Upgrade(
        chosen,
        found,
        tuple(C.curve_of(found, t) for t in goal.targets),
        C.UNDECIDED,
        of,
        confirmed=ask(judge.confirm, found[chosen].units)
        if fits[chosen] is True and drawn
        else None,
        without_limits=free.index(True) if has_limits and True in free else None,
        limit=limit,
    )
    return dataclasses.replace(up, outcome=C.search_outcome(goal, candidates, up))


def _needs_draws(row: C.Evaluated) -> bool:
    """Whether more draws can still decide this set: a drawn figure keeps the goal open. One that breaks a limit of the
    project counts too, for the cheapest set without the limits."""
    return (
        row.goal_state == C.NOT_DECIDED
        and row.fits(ignore_limits=True) is None
        and any(i.draws for i in row.indices)
    )
