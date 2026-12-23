# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-35: storage where a few modelled hours stand for the year.

There the hours are repeated: week follows week. A simulation that starts
every draw with full stores forgets that an outage of the week before has
emptied them. So each draw first runs through the same hours again, a run-up
that is not counted, and its stores enter the counted hours as the outages
before left them.

* The counted hours keep their outages bit for bit: the run-up is drawn
  backwards from the state each chain has in the first counted hour
  (``mc._run_up_chain``), on a stream of its own. Only the energy in the
  stores changes.
* The run-up is as many repeats as cover ``REPAIRS`` times the longest repair
  time, and as many more as the stores take from empty to the level at which
  the hours without any outage repeat themselves.
* The run-up starts at that level, reached from full.

Nothing changes, bit for bit, without a store, or where a period's hours are a
year or stand for themselves alone.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from services.adequacy.metrics import HOURS_PER_YEAR

#: The run-up in longest repair times: 0.7 % of outages last longer.
REPAIRS = 5.0
#: Of a store's size: two levels that count as the same.
LEVEL_TOL = 1e-6


NOT_REFILLED = (
    "Storage does not refill within the modelled hours: whether it starts full or "
    "empty still makes a difference after a year of them. The simulation starts "
    "it at the level it reaches from full."
)


@dataclass(frozen=True)
class Plan:
    """``repeats`` before the counted hours; ``start``: per period label the
    MWh in each store of the hub, then of each grid area, at their start."""

    repeats: int
    start: dict
    refills: bool
    longest_repair_h: float


def _hours(inputs, start: int, end: int) -> float:
    return float(
        end - start if inputs.step_h is None else inputs.step_h[start:end].sum()
    )


def repeated(inputs) -> tuple[bool, ...]:
    """Per period, whether its hours stand for more than themselves in a year."""
    w = np.asarray(inputs.weights, dtype=float)
    return tuple(
        (h := _hours(inputs, a, b)) < HOURS_PER_YEAR - 1e-6
        and float(w[a:b].sum()) > h * (1 + 1e-6)
        for _, a, b in inputs.periods
    )


def _longest_repair(inputs, areas) -> float:
    chains = [(u.q, u.mttr_hours) for u in (*inputs.units, *inputs.common_cause)]
    chains += [(q, m) for p in inputs.pockets for _, q, m in (*p.feeders, *p.outlets)]
    for a in areas:
        chains += [(c.q, c.mttr_hours) for c in getattr(a, "common_mode", ()) or ()]
        if a.grid is not None:
            chains += [(u.q, u.mttr_hours) for u in a.grid.units]
    return max((float(m) for q, m in chains if float(q) > 0.0), default=0.0)


def _never_out(x):
    return replace(x, q=0.0)


def _quiet(inputs):
    """``inputs`` without any outage."""
    pockets = tuple(
        replace(
            p,
            feeders=tuple((x, 0.0, m) for x, _, m in p.feeders),
            outlets=tuple((x, 0.0, m) for x, _, m in p.outlets),
        )
        for p in inputs.pockets
    )
    return replace(
        inputs,
        units=tuple(_never_out(u) for u in inputs.units),
        common_cause=(),
        planned_out=(),
        planned_states=(),
        pockets=pockets,
    )


def _quiet_areas(areas) -> tuple:
    return tuple(
        replace(a, common_mode=(), grid=None if a.grid is None else _quiet(a.grid))
        for a in areas
    )


def make_plan(inputs, run, *, areas=(), from_level: float | None = None) -> Plan | None:
    """The run-up of ``inputs``, or None where there is none. ``run(inputs,
    areas, start, end)`` simulates one draw from the levels in ``start`` (None:
    full) and puts those it ends with in ``end``. ``from_level``: start at this
    share of the stores' size instead (tests)."""
    which = repeated(inputs)
    if not any(which):
        return None
    shortest = min(
        _hours(inputs, a, b) for (_, a, b), x in zip(inputs.periods, which) if x
    )
    # A store that has not found its level after a year of them is given up.
    most = math.ceil(HOURS_PER_YEAR / shortest)
    quiet, calm = _quiet(inputs), _quiet_areas(areas)
    full: dict = {}
    end: dict = {}
    run(quiet, calm, None, end, full)
    if not any(x.size for levels in full.values() for x in levels):
        return None

    def same(a: dict, b: dict) -> bool:
        return all(
            np.all(np.abs(x - y) <= LEVEL_TOL * np.maximum(size, 1e-9))
            for lab in full
            for x, y, size in zip(a[lab], b[lab], full[lab])
        )

    def settle(level: dict, until: dict | None) -> tuple:
        for k in range(1, most + 1):
            after: dict = {}
            run(quiet, calm, level, after, None)
            if same(after, level if until is None else until):
                return after, k
            level = after
        return level, None

    level, found = settle(end, None)
    nothing = {lab: [np.zeros_like(x) for x in v] for lab, v in full.items()}
    _, refill = settle(nothing, level)
    refills = found is not None and refill is not None
    repair = _longest_repair(inputs, areas)
    repeats = max(math.ceil(REPAIRS * repair / shortest), 1) + (refill or most)
    if from_level is not None:
        level = {lab: [x * float(from_level) for x in v] for lab, v in full.items()}
    else:
        # A period that stands for itself starts full, as it always did.
        level = {
            lab: (level if x else full)[lab]
            for (lab, _, _), x in zip(inputs.periods, which)
        }
    return Plan(repeats, level, refills, repair)


def plan_of(inputs, areas=()) -> Plan | None:
    """The run-up a simulation of ``inputs`` (and its grid ``areas``) has."""
    from services.adequacy import mc, mc_zonal

    if areas:
        return mc_zonal.run_up_plan(mc_zonal.ZonalInputs(hub=inputs, areas=areas))
    return mc.run_up_plan(inputs)


def _steps(inputs, repeats: int) -> tuple:
    """``(the step of ``inputs`` behind each step with the run-up, the new
    periods, the run-up's steps per period)``."""
    index, periods, before, at = [], [], [], 0
    for (label, a, b), x in zip(inputs.periods, repeated(inputs)):
        n = (b - a) * repeats if x else 0
        index += [np.arange(a, b)] * (repeats if x else 0) + [np.arange(a, b)]
        periods.append((label, at, at + n + b - a))
        before.append(n)
        at += n + b - a
    return np.concatenate(index), tuple(periods), tuple(before)


def _series(x, index):
    return None if x is None else np.ascontiguousarray(np.asarray(x)[index])


def extend(inputs, repeats: int, *, earlier=None):
    """``inputs`` with ``repeats`` repeats before each period that is repeated;
    their weight is 0. ``earlier``: ``planned_out`` of each repeat, the first
    first; without it nothing is out for maintenance there."""
    index, periods, before = _steps(inputs, repeats)
    counted = _counted(periods, before)

    def units(us):
        return tuple(
            replace(
                u,
                profile=_series(u.profile, index),
                capacity_series=_series(u.capacity_series, index),
            )
            if u.profile is not None or u.capacity_series is not None
            else u
            for u in us
        )

    masks: dict[int, np.ndarray] = {}

    def out(planned, where):
        for i, m in planned:
            mine = masks.setdefault(int(i), np.zeros(index.size, dtype=bool))
            mine[where] |= np.asarray(m, dtype=bool)[index[where]]

    out(inputs.planned_out, counted)
    if earlier:
        for (_, start, _), n in zip(periods, before):
            size = n // repeats
            for k, planned in enumerate(earlier):
                out(planned, slice(start + k * size, start + (k + 1) * size))
    return replace(
        inputs,
        units=units(inputs.units),
        residual=_series(inputs.residual, index),
        weights=np.where(counted, np.asarray(inputs.weights, dtype=float)[index], 0.0),
        periods=periods,
        step_h=_series(inputs.step_h, index),
        storage=tuple(
            s
            if s.capacity_series is None
            else replace(s, capacity_series=_series(s.capacity_series, index))
            for s in inputs.storage
        ),
        pockets=tuple(
            replace(
                p,
                load=_series(p.load, index),
                extra=_series(p.extra, index),
                **{
                    x: tuple(_series(mw, index) for mw in getattr(p, x))
                    for x in ("feeder_mw", "back_mw", "back_eff", "in_eff")
                },
            )
            for p in inputs.pockets
        ),
        planned_out=tuple(sorted(masks.items())),
        planned_states=(),
        run_up=before,
    )


def extend_area(area, inputs, repeats: int):
    """A ``GridArea`` of the hub ``inputs`` on the steps of ``extend``."""
    index, _, _ = _steps(inputs, repeats)
    return replace(
        area,
        grid=None if area.grid is None else extend(area.grid, repeats),
        firm_import_mw=_series(area.firm_import_mw, index),
        delivery_ratio=_series(area.delivery_ratio, index),
    )


def _counted(periods, run_up) -> np.ndarray:
    out = np.ones(max((b for _, _, b in periods), default=0), dtype=bool)
    for (_, a, _), n in zip(periods, run_up):
        out[a : a + n] = False
    return out


def counted(inputs) -> np.ndarray:
    """Per step whether it is counted: not part of the run-up."""
    return _counted(inputs.periods, inputs.run_up or (0,) * len(inputs.periods))


def histories(planned_states, planned_year, repeats: int) -> list:
    """``[(share, planned_out, planned_out of each repeat before it)]``: the
    copies of the hours in the year (``planned_year``: each one's place in
    ``planned_states``), those with the same past as one."""
    order = [int(k) for k in planned_year]
    kinds: dict[tuple, int] = {}
    for c, k in enumerate(order):
        past = tuple(order[(c - j) % len(order)] for j in range(repeats, 0, -1))
        kinds[past, k] = kinds.get((past, k), 0) + 1
    out = []
    for k, (share, planned) in enumerate(planned_states):
        mine = {past: x for (past, own), x in kinds.items() if own == k}
        total = sum(mine.values())
        for past, x in mine.items():
            out.append(
                (share * x / total, planned, [planned_states[j][1] for j in past])
            )
        if not mine:  # only takes hours back that were counted twice
            out.append((share, planned, []))
    return out


def disclosure(plan: Plan | None, fields: dict) -> dict:
    """``fields`` (``mc.clock_field``) with the run-up of the result, and where
    the storage does not refill a line in the notes on its clock, which every
    reader of a result shows."""
    if plan is None:
        return fields
    out = {
        **fields,
        "run_up": {
            "repeats": plan.repeats,
            "longest_repair_h": plan.longest_repair_h,
            "refills": plan.refills,
        },
    }
    if not plan.refills:
        clock = fields.get("clock") or {}
        out["clock"] = {**clock, "notes": [*clock.get("notes", ()), NOT_REFILLED]}
    return out
