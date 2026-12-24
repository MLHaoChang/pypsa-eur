# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Rare outages drawn as groups of draws with exact weights (integrated design, issue 34).

An outage that one draw in a hundred holds decides a result on a handful of draws. So
the draws are shared out over groups that exclude each other and together hold
everything that can happen:

* group 0: none of the rare chains 1..m has an outage;
* group j: those before j have none, j has one for certain, those after j run as usual.

A chain's chance p of an outage in a draw is exact (``mc.first_outage_chances``), over
the run-up and the counted hours, so the weight of group j is p_j times the product of
(1 - p_i) over the i before j. A figure is the sum over the groups of weight x the mean
of the group's draws. Periods are independent and their hours add up, so each has weights
of its own.

* A chain is rare when its chance is below ``RARE`` in some period. Up to ``MOST`` of
  them, those with the most expected hours out: units, common-cause and common-mode
  events, and the feeder of a pocket that has only one. Any other keeps its line on the
  upper end (``rare_outages``): also parallel feeders and parks, of which only all
  together matter.
* A group's draws go by a fixed rule (``Groups.sizes``), never by what was drawn.
* The range is Fay and Feuer's (1997) for weighted sums (``outage_range``).
* Without a rare chain there are no groups and nothing changes.

``grouped`` picks the chains and ``Groups.marked`` marks the inputs of a batch. Of any
figure of single draws ``Drawn.sums`` keeps what ``combine`` needs for its mean and
``ends`` for its range; sums of several looks add up.
"""

from __future__ import annotations

import dataclasses

from dataclasses import dataclass

import numpy as np

#: A chain is rare when a draw holds an outage of it with a chance below this.
RARE = 0.1

#: So many chains have a group at most.
MOST = 12

#: The rare groups' draws together: at least this share of all, at most half.
SHARE = 0.2

#: Draws of a group, once half of all draws are enough for it.
LEAST = 30

#: Below so many draws per group in the first batch there are no groups.
FIRST = 4

#: What may lie below and above a range of 95 %.
TAILS = (0.025, 0.025)

#: How a chain runs in a draw (``modes`` of a chain, per period and draw).
USUAL, NEVER_OUT, CERTAIN = 0, 1, 2


@dataclass(frozen=True)
class Rare:
    """A chain with a group. ``place``: as ``rare_outages.RareOutage``'s."""

    name: str
    kind: str
    chain: object
    place: tuple
    #: per period, whether an outage of it can matter
    periods: tuple


def _candidates(inputs, areas):
    from types import SimpleNamespace

    from services.adequacy.rare_outages import _chains, _serves

    for name, kind, chain, place, members in _chains(inputs, areas):
        if kind != "feeder":
            yield Rare(
                str(name),
                kind,
                chain,
                place,
                tuple(
                    not members or any(_serves(u, a, b) for u in members)
                    for _label, a, b in inputs.periods
                ),
            )
    for k, p in enumerate(inputs.pockets):
        if len(p.feeders) == 1:
            [(name, q, mttr)] = p.feeders
            chain = SimpleNamespace(name=str(name), q=float(q), mttr_hours=float(mttr))
            place = ("pockets", k, ((name,), chain.q, chain.mttr_hours))
            yield Rare(str(name), "feeder", chain, place, (True,) * len(inputs.periods))


def _chances(inputs, x: Rare) -> list[float]:
    """Per period the chance that a draw of ``inputs``, a run-up among their steps
    included, holds an outage of ``x``."""
    from services.adequacy.rare_outages import touch_probability

    return [
        touch_probability(
            x.chain.q,
            x.chain.mttr_hours,
            end - start,
            None if inputs.step_h is None else np.asarray(inputs.step_h)[start:end],
        )
        if matters
        else 0.0
        for (_label, start, end), matters in zip(inputs.periods, x.periods)
    ]


def rare_chains(inputs, areas=(), *, exclude=frozenset()) -> tuple[Rare, ...]:
    """The chains that get a group, by the data alone and on the counted hours, so that
    every look and every replay of a run has the same. ``exclude``: indices of units
    that are not there; an ELCC does not give them, as its runs with and without a unit
    must have the same groups."""
    found = []
    for x in _candidates(inputs, areas):
        # One that is out in every draw already (``rare_outages.sharpened``) is not rare.
        if float(x.chain.q) <= 0.0 or getattr(x.chain, "certain_outage", False):
            continue
        if x.place[0] == "units" and x.place[1] in exclude:
            continue
        if x.kind == "feeder" and inputs.pockets[x.place[1]].certain:
            continue
        chances = _chances(inputs, x)
        if any(0.0 < p < RARE for p in chances):
            found.append((sum(chances) * float(x.chain.mttr_hours), x))
    most = sorted(range(len(found)), key=lambda i: -found[i][0])[:MOST]
    return tuple(found[i][1] for i in sorted(most))


def _weights(chances: np.ndarray) -> np.ndarray:
    """``(m + 1, periods)`` from ``(m, periods)`` chances."""
    none = np.cumprod(1.0 - chances, axis=0)
    before = np.vstack([np.ones(chances.shape[1]), none[:-1]])
    return np.vstack([none[-1], chances * before])


@dataclass(frozen=True)
class Groups:
    """The groups of a run. ``weights``: ``(m + 1, periods)``."""

    chains: tuple[Rare, ...]
    weights: np.ndarray
    repeats: int = 0

    def sizes(self, n: int) -> np.ndarray:
        """The draws of each group among the first ``n``. None ever falls as ``n`` rises.

        Several rare groups can be due a draw at the same total. Group 0 would have to give some back then, so it takes
        only what no later total asks of it, and the rare draws that are due next come early."""
        m = len(self.chains)
        share = np.maximum(self.weights[1:].max(axis=1), SHARE / m)
        share *= min(1.0, 0.5 / share.sum())
        # Once every group has its LEAST, they take half of the draws and one each by rounding: 2 m totals ahead are enough.
        totals = np.arange(n, max(n, 2 * m * LEAST) + 2 * m + 1)
        due = np.maximum(
            np.floor(np.outer(totals, share) + 1e-9).astype(int),
            np.minimum(LEAST, totals // (2 * m))[:, None],
        )
        left = totals - due.sum(axis=1)
        early = int(left[0] - left.min())
        rare = due[0]
        for step in np.diff(due, axis=0):
            if not early:
                break
            taken = np.clip(early - (np.cumsum(step) - step), 0, step)
            rare = rare + taken
            early -= int(taken.sum())
        return np.concatenate([[n - int(rare.sum())], rare])

    def of_batch(self, before: int, size: int) -> np.ndarray:
        """The group of each draw of a batch of ``size`` after ``before`` draws."""
        return np.repeat(
            np.arange(len(self.chains) + 1),
            self.sizes(before + size) - self.sizes(before),
        )

    def marked(self, inputs, areas, group: np.ndarray) -> tuple:
        """``(inputs, areas)`` for a batch whose draws are of ``group``."""
        for j, x in enumerate(self.chains, start=1):
            modes = np.where(
                group == j,
                CERTAIN,
                np.where((group == 0) | (group > j), NEVER_OUT, USUAL),
            )
            modes = np.where(np.array(x.periods)[:, None], modes, USUAL).astype(np.int8)
            inputs, areas = _marked(inputs, areas, x.place, modes)
        return inputs, areas

    def of_count(self, inputs, *, stores: bool) -> np.ndarray:
        """The weights of a count of interruptions, which has at least one repeat
        before the hours (``mc._counted_blocks``)."""
        from services.adequacy.run_up import before_alone

        return _with_run_up(
            self.chains,
            inputs,
            max(self.repeats, 1),
            before_alone(inputs, stores=stores),
        )


def grouped(
    inputs, areas=(), *, draws: int, plan=None, exclude=frozenset()
) -> Groups | None:
    """The groups of a run whose first batch has ``draws``; None without a rare
    chain, or with too few draws to share out. ``plan()``: the run-up
    (``run_up.Plan`` or None), worked out only when there are groups."""
    chains = rare_chains(inputs, areas, exclude=exclude)
    if not chains or int(draws) < FIRST * 2 * len(chains):
        return None
    found = None if plan is None else plan()
    repeats = 0 if found is None else found.repeats
    return Groups(chains, _with_run_up(chains, inputs, repeats), repeats)


def _with_run_up(chains, inputs, repeats: int, alone: float = 0.0) -> np.ndarray:
    """The weights of a run with these hours before the counted ones."""
    from services.adequacy.run_up import extend

    longer = extend(inputs, repeats, alone=alone) if repeats else inputs
    return _weights(np.array([_chances(longer, x) for x in chains]))


def _marked(inputs, areas, place: tuple, modes) -> tuple:
    """``(inputs, areas)`` with ``modes`` on the chain at ``place``."""

    def on(chains, i):
        return tuple(
            dataclasses.replace(c, modes=modes) if j == i else c
            for j, c in enumerate(chains)
        )

    where, i, *rest = place
    if where in ("units", "common_cause", "pockets"):
        return dataclasses.replace(
            inputs, **{where: on(getattr(inputs, where), i)}
        ), areas
    area = areas[i]
    if where == "grid":
        grid = dataclasses.replace(area.grid, units=on(area.grid.units, rest[0]))
        area = dataclasses.replace(area, grid=grid)
    else:
        area = dataclasses.replace(area, common_mode=on(area.common_mode, rest[0]))
    return inputs, tuple(area if j == i else a for j, a in enumerate(areas))


@dataclass(frozen=True)
class Drawn:
    """Draws of ``groups``: ``group`` of each, ``weights`` ``(m + 1, periods)``."""

    group: np.ndarray
    weights: np.ndarray

    @property
    def sizes(self) -> np.ndarray:
        return np.bincount(self.group, minlength=len(self.weights))

    def first(self, n: int) -> Drawn:
        return Drawn(self.group[:n], self.weights)

    def of_period(self, k: int) -> Drawn:
        return Drawn(self.group, self.weights[:, [k]])

    def usual(self, values) -> np.ndarray:
        """Those of the draws without a rare outage."""
        return np.asarray(values)[self.group == 0]

    def per_draw(self, k: int) -> np.ndarray:
        """What each draw counts for in period ``k``: a plain mean of values times this
        is the figure. 1 on average."""
        return (self.weights[:, k] * len(self.group) / self.sizes)[self.group]

    def sums(self, values) -> Sums:
        """What ``combine`` needs of a figure: ``values`` per period, one per draw."""
        x = np.asarray(values, dtype=float)
        cells = [
            [y.sum(), (y**2).sum(), y.max(initial=0.0), np.count_nonzero(y)]
            for y in (
                row[self.group == g] for g in range(len(self.weights)) for row in x
            )
        ]
        shape = (len(self.weights), len(x), 4)
        return Sums(self.sizes, *np.moveaxis(np.array(cells).reshape(shape), 2, 0))

    def seen(self, values, most, one=0.0) -> tuple[float, float, float]:
        """``combine`` of ``values``. What the usual chains may do together without
        having been drawn is worked out and on the upper end by itself
        (``rare_outages.joint_line``), as in a run without groups."""
        return combine(self.weights, self.sums(values), most, one, usual_by_line=True)


@dataclass(frozen=True)
class Sums:
    """A figure of single draws, per group and period: ``draws`` per group, and of the
    values their sum, the sum of their squares, the largest and how many are above 0.
    Two of them add up, so that looks at the same groups need not keep the draws."""

    draws: np.ndarray
    total: np.ndarray
    squares: np.ndarray
    largest: np.ndarray
    above: np.ndarray

    def __add__(self, other: Sums) -> Sums:
        return Sums(
            self.draws + other.draws,
            self.total + other.total,
            self.squares + other.squares,
            np.maximum(self.largest, other.largest),
            self.above + other.above,
        )


def combine(
    weights, sums: Sums, most, one=0.0, *, usual_by_line=False
) -> tuple[float, float, float]:
    """``(mean, variance of the mean, heaviest draw)`` of a figure for ``ends``: each
    group and period for itself, then added up; the periods are independent.

    ``weights``: ``Groups.weights``, or ones for draws without groups. ``most``: per
    period what a draw can hold at most, which counts as the heaviest where fewer than
    ``MIN_DRAWS_WITH_ONE`` draws of a group are above 0; ``one``: what one outage gives
    at least, for the others, also per period. ``usual_by_line``: also for group 0, whose unseen part the
    caller has on the upper end already."""
    from services.adequacy.outage_range import MIN_DRAWS_WITH_ONE

    # A group without a draw has no weight in any period.
    n = np.maximum(np.asarray(sums.draws, dtype=float), 1.0)[:, None]
    mean, squares = sums.total / n, sums.squares / n
    few = sums.above < MIN_DRAWS_WITH_ONE
    spread = np.where(few, squares, np.maximum(squares - mean**2, 0.0))
    unseen = few & (np.arange(len(n))[:, None] > 0 if usual_by_line else True)
    at_most = np.where(unseen, weights * np.asarray(most, dtype=float), 0.0).sum(axis=1)
    seen = (weights * np.maximum(sums.largest, one)).max(axis=1)
    return (
        float((weights * mean).sum()),
        float((weights**2 * spread / n).sum()),
        float((np.maximum(at_most, seen) / n[:, 0]).max()),
    )


def ends(seen: tuple[float, float, float], tails) -> tuple[float, float]:
    """The range of a figure from ``Drawn.seen``, ``tails`` below and above it."""
    from services.adequacy.outage_range import _ends

    mean, var, heaviest = seen
    if mean + heaviest <= 0.0:
        return 0.0, 0.0
    return _ends(mean, var, heaviest, 1, tails)


def described(groups: Groups, drawn: Drawn, inputs) -> list[dict]:
    """The result's ``rare_groups``."""
    return [
        {
            "name": x.name.removeprefix("link:"),
            "kind": x.kind,
            "chance": [float(p) for p in chance],
            "draws": int(size),
            **(
                {"pocket": inputs.pockets[x.place[1]].name}
                if x.kind == "feeder"
                else {}
            ),
        }
        for x, chance, size in zip(
            groups.chains, _chances_of(groups.weights), drawn.sizes[1:]
        )
    ]


def _chances_of(weights: np.ndarray) -> np.ndarray:
    """The chances behind ``_weights``."""
    before = 1.0 - np.vstack(
        [np.zeros(weights.shape[1]), np.cumsum(weights[1:-1], axis=0)]
    )
    return weights[1:] / before
