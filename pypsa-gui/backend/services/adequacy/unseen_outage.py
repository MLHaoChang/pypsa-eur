# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How often one outage the simulation never drew could interrupt the load (integrated
design, issue 04, part 3).

A unit that stays out leaves a constant level of supply. The load then crosses that
level upwards a countable number of times, and the largest number over all levels is
the most one outage gives: 1 for a flat load, 365 for one peak a day.

A battery raises the level by its power, so that only the peaks are short, until it
runs empty and the rest is short as well: once in each time the load is above the level
without it. So the crossings of the level with and without it add up, for each battery;
of several, any can be the first to run empty. Behind a Link or a feeder a battery may give less than
its power, so there every level up to it counts.

What else changes by the hour is no constant level, so every way it can stand is looked
at: wind, sun and units of changing size with any of them gone, a plant of several
units with any number of them (where that is more than ``MAX_WAYS`` ways: all there, all
gone, and each state of each one or each shared event's gone alone, which the result
says); each with its planned maintenance or without; each grid area
at its limit, short of supply or gone; and each pocket cut off or not.
"""

from __future__ import annotations

from functools import partial
from hashlib import blake2b
from itertools import chain, combinations, product
from math import prod

import numpy as np

from services.adequacy.mc import SHORTFALL_TOL
from services.adequacy.outage_frequency import ALL_LOAD, CUT_FIRST, CUT_LAST
from services.adequacy.plant_chain import shares_at
from services.adequacy.run_up import stretches_in

__all__ = [
    "battery_cut_off",
    "grid_link_changes",
    "most_by_one_outage",
    "too_many_sets",
]

#: With more batteries than this each may run empty at any level they reach together.
MAX_BATTERIES = 3

#: With more ways than this for the changing units at one place to stand, not every one
#: is looked at: seven units that are there or gone, or three plants of four units.
MAX_WAYS = 128


def _most(x, w, starts, batteries=(), limited=False) -> float:
    """The largest weighted number of times ``x`` goes above a constant level, over all
    levels. ``starts``: the first step of each stretch. The time before a stretch is
    its own end (``run_up``), so an outage that runs on begins nothing new there; the
    one stretch it begins in counts its first hour if that is above the level.
    ``batteries``: the MW of each. ``limited``: they may give less than that."""
    # Rounding is no crossing, and supply is never below nothing.
    x = np.maximum(np.round(np.asarray(x, dtype=float) / SHORTFALL_TOL), 0.0)
    ends = [*starts[1:], x.size]
    before = np.roll(x, 1)
    before[list(starts)] = x[np.array(ends) - 1]
    up = x > before
    first = np.array([min(x[a], x[b - 1]) for a, b in zip(starts, ends)])
    each = np.array([w[a:b].max() for a, b in zip(starts, ends)])
    # From each of these levels to the next one the number stays the same.
    levels = np.unique(np.concatenate(([0.0], before[up], x[up], first)))
    change = np.zeros(levels.size)
    np.add.at(change, np.searchsorted(levels, before[up]), w[up])
    np.add.at(change, np.searchsorted(levels, x[up]), -w[up])
    begins = (each[:, None] * (first[:, None] > levels)).max(axis=0)
    times = np.cumsum(change) + begins
    if not len(batteries):
        return float(times.max())
    # The peaks of ``x`` above each level: no level above it is crossed more often in
    # any of the times that ``x`` is above it, whichever battery is empty by then.
    at, after = [], []
    for a, b in zip(starts, ends):
        turns = a + np.flatnonzero(x[a:b] != before[a:b])
        at.append(turns)
        after.append(np.roll(turns, -1))
    at, after = np.concatenate(at), np.concatenate(after)
    tops = at[up[at] & ~up[after]]
    lost = np.zeros(levels.size)
    np.add.at(lost, np.searchsorted(levels, x[tops]), w[tops])
    peaks = lost.sum() - np.cumsum(lost) + begins
    n = len(batteries)
    if limited or n > MAX_BATTERIES:
        return float((n * (times + peaks)).max())
    # Per number of batteries that still give, what each such set of them gives.
    mw = [round(float(b) / SHORTFALL_TOL) for b in batteries]
    sets = [sorted({sum(c) for c in combinations(mw, k)}) for k in range(1, n + 1)]
    at = np.unique(np.concatenate([levels, *(levels - y for s in sets for y in s)]))
    at = at[at >= 0.0]

    def on(values, level):
        return values[np.searchsorted(levels, level, side="right") - 1]

    # Each one that runs empty can begin an interruption in each time above the level.
    total = n * on(times, at)
    for s in sets:
        # Which set it is can differ from one of those times to the next.
        total = total + np.minimum(sum(on(times, at + y) for y in s), on(peaks, at))
    return float(total.max())


def _changing(inputs, names=None) -> list[dict[int, np.ndarray]]:
    """MW of the units whose size changes by the hour, planned maintenance included, by
    position: without any maintenance, and in each state of it. ``names``: only these."""
    hours = inputs.residual.size
    out = []
    for state in ((), inputs.planned_out, *(p for _, p in inputs.planned_states)):
        masks = {int(i): np.asarray(m, dtype=bool) for i, m in state}
        each = {}
        for i, u in enumerate(inputs.units):
            if names is not None and u.name not in names:
                continue
            if u.profile is None and u.capacity_series is None and i not in masks:
                continue
            size = u.capacity_mw if u.capacity_series is None else u.capacity_series
            size = np.asarray(size) * (1.0 if u.profile is None else u.profile)
            each[i] = np.where(masks.get(i, np.zeros(hours, dtype=bool)), 0.0, size)
        out.append(each)
    return out


def _parts_out(u, periods, hours: int) -> list[np.ndarray]:
    """The part of ``u`` that can be out, by the hour, for every state but all in
    service: the whole of it, and for a plant of several units each number of them."""
    if not u.shares:
        return [np.ones(1)]
    each = []
    for _label, a, b in periods:
        out = {0.0}
        for x in shares_at(u, a):
            out |= {round(y + x, 9) for y in out}
        each.append((a, b, sorted(y for y in out if y > 0.0) or [1.0]))
    states = []
    for k in range(max(len(out) for *_, out in each)):
        part = np.zeros(hours)
        for a, b, out in each:  # each period is looked at on its own
            part[a:b] = out[min(k, len(out) - 1)]
        states.append(part)
    return states


def _gone(each: dict[int, np.ndarray], inputs) -> dict[int, list[np.ndarray]]:
    """MW that each changing unit can lack, by position."""
    hours = inputs.residual.size
    return {
        i: [mw * x for x in _parts_out(inputs.units[i], inputs.periods, hours)]
        for i, mw in each.items()
    }


def _ways(gone: dict[int, list]) -> int:
    return prod(len(x) + 1 for x in gone.values())


def _there(each: dict[int, np.ndarray], inputs) -> list[np.ndarray]:
    """MW of the changing units together, in every way they can stand."""
    nothing = np.zeros(inputs.residual.size)
    mw = sum(each.values(), nothing)
    gone = _gone(each, inputs)
    if _ways(gone) <= MAX_WAYS:
        out = [nothing]
        for lacks in gone.values():
            out += [x + y for x, y in product(out, lacks)]
    else:
        out = [nothing, mw, *(x for lacks in gone.values() for x in lacks)]
        for e in inputs.common_cause:
            out.append(
                sum((each[int(i)] for i in e.members if int(i) in each), nothing)
            )
    return [mw - x for x in out]


def too_many_sets(inputs, areas=()) -> bool:
    """Whether the changing units of a place can stand in so many ways that not every
    one was looked at."""
    grids = [a.grid for a in areas if a.grid is not None]
    return any(
        len(x) > 1 and _ways(_gone(x, g)) > MAX_WAYS
        for g in (inputs, *grids)
        for x in _changing(g)
    )


def battery_cut_off(inputs, areas=()) -> bool:
    """Whether a battery gives less in some hours than its power, since no open path
    leads from it to a load or the loads it reaches need less (E4-38). It then stops
    without running empty, which ``_most`` does not look for."""
    sides = (inputs, *(a.grid for a in areas if a.grid is not None))
    return any(s.connected is not None or s.limits for x in sides for s in x.storage)


def grid_link_changes(inputs, areas=()) -> bool:
    """Whether a Link to a simulated grid changes by the hour or has planned
    maintenance. ``most_by_one_outage`` takes it at its full size or gone, but it
    brings what the grid has left, and that can be any part of it."""
    links = {int(i) for a in areas if a.grid is not None for i in a.import_idx}
    return any(not links.isdisjoint(each) for each in _changing(inputs))


def _loads(inputs) -> list[np.ndarray]:
    """The load the units of constant size have to carry, in every way the others can
    stand."""
    residual = np.asarray(inputs.residual, dtype=float)
    return [residual - x for each in _changing(inputs) for x in _there(each, inputs)]


def _areas(areas, hours: int) -> list[np.ndarray]:
    """What each grid area adds to the load of the hub: nothing at its limit, its firm
    import when it is gone, its own load as well when it is short of supply."""
    ways = [np.zeros(hours)]
    for a in areas:
        firm = np.asarray(a.firm_import_mw, dtype=float)
        mine = [np.zeros(hours), *([firm] if firm.any() else [])]
        if a.grid is not None:
            ratio = np.asarray(a.delivery_ratio, dtype=float)
            mine += [firm + ratio * x for x in _loads(a.grid)]
        ways = [x + y for x, y in product(ways, mine)]
    return ways


def _pocket_loads(p, inputs) -> tuple[list, list]:
    """What the units of constant size have to carry in the pocket ``p``, and what the
    hub's load changes by with it: all there, cut off, or given only what its feeders
    carry."""
    load = np.asarray(p.load, dtype=float)
    states = _changing(inputs, p.units)
    hours = load.size
    inside = [load - x for each in states for x in _there(each, inputs)]
    hub = [np.zeros(hours)]
    hub += [sum(each.values(), np.zeros(hours)) - load for each in states]
    if p.feeder_mw:
        room = np.sum([np.asarray(x, dtype=float) for x in p.feeder_mw], axis=0)
        if np.isfinite(room).all():
            short = [x - room for x in inside]
            inside += short
            hub += [-np.maximum(x, 0.0) for x in short]
    return inside, hub


def most_by_one_outage(inputs, areas=(), critical=None) -> dict:
    """``{period label: {subject: interruptions}}`` in the period's weights: the most
    one outage can give, at least one interruption. The hub and each pocket can be
    short at other times of one outage, so theirs add up."""
    hours = inputs.residual.size
    w = np.asarray(inputs.weights, dtype=float)
    if inputs.step_h is not None:
        w = w / np.asarray(inputs.step_h, dtype=float)
    nothing = np.zeros(hours)
    ways = [_loads(inputs), _areas(areas, hours)]
    inside = {}
    for p in inputs.pockets:
        inside[p.name], changes = _pocket_loads(p, inputs)
        ways.append(changes)

    def hub(cut=nothing):
        # One at a time: there can be thousands.
        return (sum(way, -cut) for way in product(*ways))

    #: Per subject and part of the site the lists of loads a level of supply is held
    #: against, each made when it is read, and when the subject has any load there.
    always = np.ones(hours, dtype=bool)
    parts = {ALL_LOAD: [([hub], always)]}
    parts[ALL_LOAD] += [([partial(iter, x)], always) for x in inside.values()]
    if critical is not None:
        c = critical
        mine = c.hub + sum(c.pockets.values(), nothing)
        others = [nothing, c.hub_other]
        others.append(c.hub_other + sum(c.pockets_other.values(), nothing))
        parts[CUT_FIRST] = [([hub], mine > 0.0)]
        # Between those where a feeder limits what cutting other load frees.
        parts[CUT_LAST] = [([partial(hub, y) for y in others], mine > 0.0)]
        for k, loads in inside.items():
            on = c.pockets[k] > 0.0
            parts[CUT_FIRST].append(([partial(iter, loads)], on))
            own = [x - c.pockets_other[k] for x in loads]
            parts[CUT_LAST].append(([partial(iter, own)], on))
    behind = [s.p_nom_mw for a in areas if a.grid is not None for s in a.grid.storage]
    stores = [*(s.p_nom_mw for s in inputs.storage), *behind]
    limited = bool(behind) or any(p.stores for p in inputs.pockets)
    out = {}
    for label, a, b in inputs.periods:
        starts = [h - a for h in stretches_in(inputs, label, a, b)]
        out[label] = {}
        for s, of_subject in parts.items():
            most = 0.0
            for lists, on in of_subject:
                # Many ways to stand give the same load.
                seen, here = set(), 0.0
                for x in chain.from_iterable(each() for each in lists):
                    y = np.where(on, x, 0.0)[a:b]
                    key = blake2b(y.tobytes(), digest_size=16).digest()
                    if key not in seen:
                        seen.add(key)
                        here = max(here, _most(y, w[a:b], starts, stores, limited))
                most += here
            out[label][s] = max(most, float(w[a:b].max()))
    return out
