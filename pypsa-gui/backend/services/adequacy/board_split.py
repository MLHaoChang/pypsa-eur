# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Which units go on which section of a switchboard in two sections (integrated design, issue 37, step 2).

Every split by number per kind is tried, since equal units are interchangeable, and the one with the fewest hours a
year wins (``board_faults``). No draws are needed: without a battery, the share of a section fault in which the rest is
short follows from the outage table of the units that are left (``copt``) and the load, hour by hour. Leaving out
batteries is on the safe side. A protection trip lasts hours, not days; it gets the same long-run share.

The table takes the units as independent and knows no network limits, so the chosen split is confirmed by a run of the
engine (step 3 of the plan).
"""

from __future__ import annotations

import itertools
import math
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass

import numpy as np

from services.adequacy import board_faults as bf
from services.adequacy.copt import CoptUnit, build_copt, mixture_hourly, unit_levels

#: Above this many splits of one board the search stops and says so.
MOST_SPLITS = 5000
STEP_MW = 0.1


@dataclass(frozen=True)
class SharedLimit:
    """Units behind one limit, such as two circuits of one grid connection: together they give at most ``limit_mw``.
    ``q``: the share of the time in which one cause has all of them out, on top of each one's own outages."""

    units: frozenset[str]
    limit_mw: float
    q: float = 0.0

    def __post_init__(self):
        if not (math.isfinite(self.limit_mw) and self.limit_mw >= 0):
            raise bf.LayoutError("a shared limit is a number of MW, not below 0")
        if not 0 <= self.q < 1:
            raise bf.LayoutError("a shared outage is a share from 0 to below 1")

    def outputs(self, units: Mapping[str, CoptUnit], lost: Collection[str]):
        """What they give together, in MW, with the probability of each. A plant of several units gives every level
        the outage table gives it (``unit_levels``), so a limit that never binds changes nothing."""
        left = [units[x] for x in sorted(self.units - set(lost))]
        found: dict[float, float] = {0.0: self.q}
        for state in itertools.product(*(unit_levels(u) for u in left)):
            p = (1 - self.q) * math.prod(chance for _, chance in state)
            mw = min(
                sum(u.capacity_mw * part for u, (part, _) in zip(left, state)),
                self.limit_mw,
            )
            found[mw] = found.get(mw, 0.0) + p
        return [(mw, p) for mw, p in found.items() if p > 0]


@dataclass(frozen=True, eq=False)
class Supply:
    """The site as the reliability engine counts it. ``units``: each element that can fail, by its name in the layout.
    ``residual``: the load less ``must_take``, the output of each element that has no outage data, in MW an hour."""

    units: Mapping[str, CoptUnit]
    residual: np.ndarray
    must_take: Mapping[str, np.ndarray]
    weights: np.ndarray
    limits: tuple[SharedLimit, ...] = ()

    def __post_init__(self):
        hours = len(self.residual)
        if any(len(x) != hours for x in (self.weights, *self.must_take.values())):
            raise bf.LayoutError(
                "the load, the outputs and the weights cover the same hours"
            )
        if not np.sum(self.weights) > 0:
            raise bf.LayoutError("the hours stand for no time")
        seen: set[str] = set()
        for limit in self.limits:
            if unknown := limit.units - set(self.units):
                raise bf.LayoutError(f"{', '.join(sorted(unknown))} is no unit")
            if seen & limit.units:
                raise bf.LayoutError("a unit has one shared limit at most")
            if any(not _plain(self.units[x]) for x in limit.units):
                raise bf.LayoutError("a unit behind a shared limit has one capacity")
            if joint := sorted(x for x in limit.units if self.units[x].joint):
                raise bf.LayoutError(
                    f"{', '.join(joint)} fails together with other units, which is not worked out behind a shared limit"
                )
            seen |= limit.units

    def short_share(self, lost: Collection[str]) -> float:
        """The share of the hours in which the site is short while the elements ``lost`` are out."""
        load = np.asarray(self.residual, dtype=float)
        for name in sorted(set(lost) & set(self.must_take)):
            load = load + self.must_take[name]
        behind = frozenset().union(*(x.units for x in self.limits))
        left = [u for x, u in self.units.items() if x not in lost and x not in behind]
        table = build_copt([u for u in left if _plain(u)], STEP_MW)
        mixed = [u for u in left if not _plain(u)]
        short = np.zeros(len(load))
        groups = [x.outputs(self.units, lost) for x in self.limits]
        for state in itertools.product(*groups):
            given = sum(mw for mw, _ in state)
            chance = math.prod(p for _, p in state)
            short += chance * mixture_hourly(table, load - given, mixed)[0]
        w = np.asarray(self.weights, dtype=float)
        return float(np.clip(short @ w / w.sum(), 0.0, 1.0))


def _plain(unit: CoptUnit) -> bool:
    return unit.profile is None and unit.capacity_series is None


@dataclass(frozen=True)
class SectionResult:
    """One section of a split board, as the result records it. ``share``: of the hours of its faults, those in which
    the rest is short. ``units``: how many of each kind stand on it. ``loss``: what its fault takes from the other
    section, which the island check needs."""

    section: str
    elements: tuple[str, ...]
    units: Mapping[str, int]
    share: float
    loss: bf.SectionLoss


def section_results(
    layout: bf.Layout,
    board: str,
    shares: Mapping[str, float],
    kinds: Mapping[str, str] | None = None,
) -> tuple[SectionResult, ...]:
    """Both sections of ``board``. ``kinds``: the type of each unit on offer or in place, such as its group of joint
    failures. A source without one is a kind of its own, never silently left out."""
    kinds = dict(kinds or {})
    out = []
    for section in layout.boards[board]:
        on = layout.on(section)
        counted = [kinds.get(x, x) for x in on if x in kinds or x in layout.sources]
        out.append(
            SectionResult(
                section=section,
                elements=tuple(on),
                units=dict(sorted(Counter(counted).items())),
                share=shares[section],
                loss=bf.section_loss(layout, section),
            )
        )
    return tuple(out)


@dataclass(frozen=True)
class Split:
    """The best split found. ``shares``: of each section's faults. ``all_tried``: no split was left out."""

    layout: bf.Layout
    shares: Mapping[str, float]
    hours: float
    all_tried: bool


def best_split(
    layout: bf.Layout,
    board: str,
    supply: Supply,
    *,
    rates: bf.Rates,
    second_feeds: Collection[str] = (),
    fixed: Mapping[str, int] | None = None,
    most: int = MOST_SPLITS,
) -> Split:
    """The split of ``board`` with the fewest hours; at a tie the more balanced one. ``fixed``: the section, 0 or 1, of
    elements that may not move, as on a site built in stages. ``rates``: the values the caller judges with."""
    if not bf.can_split(layout, board):
        raise bf.LayoutError(f"{board} has fewer than two infeeds")
    fixed = dict(fixed or {})
    if any(s not in (0, 1) for s in fixed.values()):
        raise bf.LayoutError("an element is held on section 0 or 1")
    (section,) = layout.boards[board]
    if unknown := set(fixed) - set(layout.on(section)):
        raise bf.LayoutError(f"{', '.join(sorted(unknown))} is not on {board}")
    groups = _groups(layout, section, supply, set(second_feeds), fixed)
    choices = [range(len(g) + 1) for g in groups]
    count = math.prod(len(c) for c in choices)
    known: dict[frozenset[str], float] = {}
    best = None
    held = {x for x, s in fixed.items() if s}
    # From the middle outwards, so that a search that stops early has seen the balanced splits.
    middle = [sorted(c, key=lambda k, n=len(c) - 1: abs(2 * k - n)) for c in choices]
    for picked in itertools.islice(itertools.product(*middle), most):
        second = held.union(*(g[:k] for g, k in zip(groups, picked)))
        if not second or len(second) == len(layout.on(section)):
            continue
        two = bf.in_two(layout, board, second, second_feeds)
        shares = {s: _share(two, s, supply, known) for s in two.boards[board]}
        hours = bf.hours_of(bf.board_faults(two, rates, shares))
        a, b = (len(two.on(s)) for s in two.boards[board])
        rank = (round(hours, 9), abs(a - b))
        if best is None or rank < best[0]:
            best = rank, Split(two, shares, hours, count <= most)
    if best is None:
        if count > most:
            raise bf.LayoutError(f"no split of {board} among the first {most} tried")
        raise bf.LayoutError(f"{board} cannot be split with these elements held")
    return best[1]


def _share(layout, section, supply, known) -> float:
    """The share of a fault of ``section``, without what it cuts off from the board's other section: the sources, and
    every other element the supply counts (a battery, a feeder with outage data)."""
    lost = bf.section_loss(layout, section).lost & (
        layout.sources | set(supply.units) | set(supply.must_take)
    )
    if lost not in known:
        if unknown := lost - set(supply.units) - set(supply.must_take):
            raise bf.LayoutError(
                f"{', '.join(sorted(unknown))} has no unit and no output"
            )
        known[lost] = supply.short_share(lost)
    return known[lost]


def _groups(layout, section, supply, second_feeds, fixed) -> list[list[str]]:
    """The elements that can be dealt out, equal ones together. A load with two feeders is on both sections anyway."""
    out: dict[tuple, list[str]] = {}
    for element in layout.on(section):
        if element in fixed or element in second_feeds:
            continue
        out.setdefault(_kind(layout, element, section, supply), []).append(element)
    return list(out.values())


def _kind(layout, element, section, supply) -> tuple:
    if element in layout.loads:
        return ("load", element)
    wired = (
        layout.power.get(element),
        layout.back.get(element),
        element in layout.off,
        element in layout.both_ways,
    )
    # Every end in the order listed, which is the direction of the supply.
    ends = tuple(
        "" if c.section == section else c.section
        for c in layout.connections
        if c.element == element
    )
    if element in supply.units:
        u = supply.units[element]
        if _plain(u):
            limits = [k for k, x in enumerate(supply.limits) if element in x.units]
            return (
                "unit",
                u.capacity_mw,
                u.q,
                u.shares,
                u.joint,
                u.builds_up,
                ends,
                *wired,
                *limits,
            )
        return ("unit", element)
    if element in layout.sources:
        return ("source", element)
    return (
        ("feeder", ends, *wired)
        if len(ends) > 1
        else ("other", element.split("/")[0], *wired)
    )
