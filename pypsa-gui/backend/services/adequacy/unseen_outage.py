# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How often one outage the simulation never drew could interrupt the load (integrated
design, issue 04, part 3).

A unit that stays out leaves a constant level of supply. The load then crosses that
level upwards a countable number of times, and the largest number over all levels is
the most one outage gives: 1 for a flat load, 365 for one peak a day. A battery only
shortens such a time or moves the level by its power.

What else changes by the hour is no constant level, so every way it can stand is looked
at: wind, sun and units of changing size all there or all gone, maintenance as planned
or without its units, each grid area at its limit, short of supply or gone, and each
pocket cut off or not.
"""

from __future__ import annotations

from itertools import product

import numpy as np

from services.adequacy.mc import SHORTFALL_TOL
from services.adequacy.outage_frequency import ALL_LOAD, CUT_FIRST, CUT_LAST
from services.adequacy.run_up import stretches_in

__all__ = ["most_by_one_outage"]


def _most(x, w, starts) -> float:
    """The largest weighted number of times ``x`` goes above a constant level, over all
    levels. ``starts``: the first step of each stretch. The time before a stretch is
    its own end (``run_up``), so an outage that runs on begins nothing new there; the
    one stretch it begins in counts its first hour if that is above the level."""
    # Rounding is no crossing, and supply is never below nothing.
    x = np.maximum(np.round(np.asarray(x, dtype=float) / SHORTFALL_TOL), 0.0)
    ends = [*starts[1:], x.size]
    before = np.roll(x, 1)
    before[list(starts)] = x[np.array(ends) - 1]
    up = x > before
    low, high, rise = before[up], x[up], w[up]
    by_low, by_high = np.argsort(low), np.argsort(high)
    low, high = low[by_low], high[by_high]
    below = np.concatenate(([0.0], np.cumsum(rise[by_low])))
    above = np.concatenate(([0.0], np.cumsum(rise[by_high])))
    first = np.array([min(x[a], x[b - 1]) for a, b in zip(starts, ends)])
    each = np.array([w[a:b].max() for a, b in zip(starts, ends)])

    def at(levels, side):
        """``right``: the levels themselves. ``left``: just below them."""
        crossed = (
            below[np.searchsorted(low, levels, side)]
            - above[np.searchsorted(high, levels, side)]
        )
        over = np.greater if side == "right" else np.greater_equal
        begins = (each[:, None] * over(first[:, None], levels)).max(axis=0)
        return float((crossed + begins).max(initial=0.0))

    return max(at(low, "right"), at(first, "left"))


def _changing(units, hours: int) -> tuple[np.ndarray, set]:
    """MW of the units whose size changes by the hour, and their positions."""
    mw, which = np.zeros(hours), set()
    for i, u in enumerate(units):
        if u.profile is None and u.capacity_series is None:
            continue
        size = u.capacity_mw if u.capacity_series is None else u.capacity_series
        mw = mw + np.asarray(size) * (1.0 if u.profile is None else u.profile)
        which.add(i)
    return mw, which


def _loads(inputs) -> list[np.ndarray]:
    """The load the units of constant size have to carry, in every way the others can
    stand."""
    hours = inputs.residual.size
    residual = np.asarray(inputs.residual, dtype=float)
    mw, which = _changing(inputs.units, hours)
    planned = [np.zeros(hours)]
    for state in (inputs.planned_out, *(p for _, p in inputs.planned_states)):
        out = np.zeros(hours)
        for i, mask in state:
            if int(i) not in which:
                out = out + inputs.units[int(i)].capacity_mw * np.asarray(mask)
        if out.any():
            planned.append(out)
    there = [mw, np.zeros(hours)] if which else [mw]
    return [residual - a + b for a, b in product(there, planned)]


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


def most_by_one_outage(inputs, areas=(), critical=None) -> dict:
    """``{period label: {subject: interruptions}}`` in the period's weights: the most
    one outage can give, at least one interruption."""
    hours = inputs.residual.size
    w = np.asarray(inputs.weights, dtype=float)
    if inputs.step_h is not None:
        w = w / np.asarray(inputs.step_h, dtype=float)
    hub = [x + y for x, y in product(_loads(inputs), _areas(areas, hours))]
    #: Per subject the loads a level of supply is held against.
    series = {ALL_LOAD: list(hub)}
    where = {ALL_LOAD: None}
    for p in inputs.pockets:
        load = np.asarray(p.load, dtype=float)
        own, _ = _changing([u for u in inputs.units if u.name in p.units], hours)
        cut_off = [load, load - own]
        if p.feeder_mw:
            room = np.sum([np.asarray(x, dtype=float) for x in p.feeder_mw], axis=0)
            if np.isfinite(room).all():
                cut_off += [load - room, load - own - room]
        series[ALL_LOAD] += cut_off + [x - load for x in hub]
    if critical is not None:
        mine = critical.hub + sum(critical.pockets.values(), np.zeros(hours))
        other = critical.hub_other + sum(
            critical.pockets_other.values(), np.zeros(hours)
        )
        where |= {CUT_LAST: mine > 0.0, CUT_FIRST: mine > 0.0}
        series[CUT_FIRST] = series[ALL_LOAD]
        # Between the two where a feeder limits what cutting other load frees.
        series[CUT_LAST] = [x - y for x in series[ALL_LOAD] for y in (0.0, other)]
    out = {}
    for label, a, b in inputs.periods:
        starts = [h - a for h in stretches_in(inputs, label, a, b)]
        out[label] = {}
        for s, loads in series.items():
            on = np.ones(hours, dtype=bool) if where[s] is None else where[s]
            # Many ways to stand give the same load.
            each = {
                (y := np.where(on, x, 0.0)[a:b]).tobytes(): y for x in loads
            }.values()
            most = max(_most(y, w[a:b], starts) for y in each)
            out[label][s] = max(most, float(w[a:b].max()))
    return out
