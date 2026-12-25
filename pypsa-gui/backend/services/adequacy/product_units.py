# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Units that are either off or above a minimum load, in the plan of ``product_dispatch`` (issue 16, part 1).

* **In the plan** a unit has four more columns per hour: on, start, stop and trip. A trip is a stop within its minimum
  running time, or from more than its limit for stops. The plan keeps trips as few as it can before it serves the load
  the unit works for, so one happens only when stores, batteries and the lower ranks have given what they can and the
  minimum load or the ramp still can't be held. A unit that would trip soon is not started (GK A2).
* **From plan to plan** a unit has a ``State``. The hours to its next start count from the return of its supply: from
  the first hour in which a plan without any waiting would run it. They count from the stop itself only where a plan
  with every machine running saw both the stop and the restart (GK A2): a calm spell inside the window is known in
  advance, an outage is not.
* **Ramps** hold while a unit runs. It starts and stops within limits of its own. A trip breaks the limit for stops.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from services.adequacy.product_system import ProductSystem, Unit

__all__ = ["State", "Units"]


@dataclass(frozen=True)
class State:
    """How a unit enters a plan. ``left``: the hours it still has to run, or to stand still before it can start.
    ``waits``: it is unknown when its supply is back; without ``back``, ``left`` doesn't count until then. ``power``: in
    the plan's units. ``back``: the hours until it was to start again by the last plan with its supply in sight. ``open``: the plan chooses how the unit begins."""

    on: bool = False
    left: int = 0
    waits: bool = False
    power: float = 0.0
    back: int | None = None
    open: bool = False


@dataclass(frozen=True)
class _Columns:
    machine: str
    of: Unit
    power: int
    on: int
    start: int
    stop: int
    trip: int
    size: float  # in the plan's units
    load: float
    rank: int  # of the first load it works for
    dust: float  # what its minimum load and its first ramp give way to rounding


class Units:
    """The units of one system. ``flows``: ``[(flow, its column, value of its unit, dust)]``; ``first``: a free column."""

    def __init__(self, system: ProductSystem, flows: Sequence, first: int):
        self.columns = first
        self.of: list[_Columns] = []
        for flow, power, value, dust in flows:
            u, c = flow.unit, self.columns
            self.of.append(
                _Columns(
                    flow.machine,
                    u,
                    power,
                    *range(c, c + 4),
                    u.size * value,
                    u.load * value,
                    _rank(system, flow),
                    dust,
                )
            )
            self.columns += 4
        self.on = np.array([u.on for u in self.of], dtype=np.int32)
        self.trip = np.array([u.trip for u in self.of], dtype=np.int32)

    # ── rows of the plan ──────────────────────────────────────────────────

    def rows(self, row: Callable, hours: int) -> list[dict]:
        """Adds the rows of every unit; per unit those that its state sets.

        The rows of the ramps are the tight ones (Morales-Espana et al. 2013): for a unit on or off they allow what
        PyPSA's do, but for one on in part less, so far fewer branches are needed. Each stands for the power above the
        minimum load."""
        found = []
        for u in self.of:
            on, off = max(1, u.of.least_on), max(1, u.of.least_off)
            size, least = u.size, u.load
            rise, fall = (least + x * size for x in (u.of.up, u.of.down))
            start, stop = (x * size for x in (u.of.start, u.of.stop))
            mine = {"still": []}
            for t in range(hours):
                full = [(t, u.power, 1.0), (t, u.on, -size), (t, u.start, size - start)]
                row(-math.inf, 0.0, full)
                row(-u.dust, math.inf, [(t, u.power, 1.0), (t, u.on, -least)])
                change = [(t, u.on, 1.0), (t, u.start, -1.0), (t, u.stop, 1.0)]
                up = [(t, u.power, 1.0), (t, u.on, -rise), (t, u.start, rise - start)]
                down = [
                    (t, u.power, 1.0),
                    (t, u.on, -least),
                    (t, u.stop, stop - fall),
                    (t, u.trip, size),
                ]
                row(-math.inf, 0.0, [(t, u.trip, 1.0), (t, u.stop, -1.0)])
                if t:
                    row(0.0, 0.0, [*change, (t - 1, u.on, -1.0)])
                    before = (t - 1, u.power, -1.0)
                    row(-math.inf, 0.0, [*up, before, (t - 1, u.on, least)])
                    row(0.0, math.inf, [*down, before, (t - 1, u.on, fall)])
                else:
                    mine["change"] = row(0.0, 0.0, change)
                    mine["up"] = row(-math.inf, 0.0, up)
                    mine["down"] = row(0.0, math.inf, down)
                since = range(max(0, t - on + 1), t + 1)
                row(
                    -math.inf,
                    0.0,
                    [(t, u.on, -1.0)]
                    + [(q, u.start, 1.0) for q in since]
                    + [(q, u.trip, -1.0) for q in since],
                )
                since = range(max(0, t - off + 1), t + 1)
                row(
                    -math.inf, 1.0, [(t, u.on, 1.0), *((q, u.stop, 1.0) for q in since)]
                )
                tripped = [(q, u.trip, 1.0) for q in range(t + 1)]
                mine["still"].append(
                    row(-math.inf, math.inf, [(t, u.on, 1.0), *tripped])
                )
            found.append(mine)
        return found

    def enter(self, states, rows: list[dict], high, at, to) -> None:
        """Sets the bounds of the columns (``high``) and rows (``at``, ``to``) for units that begin in ``states``."""
        for u, s, mine in zip(self.of, states, rows):
            if s.open:
                to[mine["change"]] = 1.0
                to[mine["up"]] = math.inf
                at[mine["down"]] = -math.inf
                continue
            at[mine["change"]] = to[mine["change"]] = float(s.on)
            to[mine["up"]] = s.power - u.load * s.on
            at[mine["down"]] = s.power - (u.load + u.of.down * u.size) * s.on - u.dust
            if s.on:
                at[mine["still"][: s.left]] = 1.0
            else:
                high[: s.left, u.on] = 0.0

    def could_run(self, runs: np.ndarray, states) -> np.ndarray:
        """``(hours, units)``: where a unit stands still in ``runs`` although its waiting time is over."""
        out = np.zeros_like(runs)
        for k, (u, s) in enumerate(zip(self.of, states)):
            on, left = (bool(runs[0, k]), 0) if s.open else (s.on, s.left)
            for t, now in enumerate(runs[:, k]):
                if on and not now:
                    left = u.of.least_off
                out[t, k] = not now and left <= 0
                on, left = now, left - 1
        return out

    # ── from plan to plan ─────────────────────────────────────────────────

    def runs(self, plan: np.ndarray) -> np.ndarray:
        """``(hours, units)``: whether each unit runs in ``plan``."""
        return plan[:, self.on] > 0.5

    def failed(self, states, down) -> list[State]:
        """``states`` once the machines in ``down`` are out: a unit that fails stops and has to restart."""
        return [
            State(False, u.of.least_off, True) if u.machine in down else s
            for u, s in zip(self.of, states)
        ]

    def before(self, states, new_failure: bool, down, free: Callable) -> tuple:
        """``(states for the plan, first hours)``. A stopped unit whose hours don't count yet, or whose start a new
        failure puts off, starts no earlier than its waiting time after the hour in which it would run in a plan
        without any waiting (``free(states)``). ``first``: that hour and the start, None for a unit that
        neither waits nor is out."""
        asked = [
            u.of.least_off > 0
            and u.machine not in down
            and (s.waits or (new_failure and s.back is not None))
            for u, s in zip(self.of, states)
        ]
        out, first = list(states), [None] * len(states)
        if any(asked):
            runs = free([State() if a else s for a, s in zip(asked, states)])
        for k, u in enumerate(self.of):
            if u.machine in down:
                first[k] = math.inf, math.inf  # not before its repair
            if not asked[k] or (hour := _first(runs[:, k])) <= _back(states[k]):
                continue  # its supply is back no later than the plan saw before it stopped
            first[k] = hour, hour + u.of.least_off
            out[k] = State(left=min(first[k][1], len(runs)))
        return out, first

    def after(self, states, first, runs, plan, hours: int, all_run: bool) -> tuple:
        """``(hours, states)`` once ``plan`` has been followed for ``hours`` hours, or fewer: a plan is made again
        after a stop that it had not foreseen with every machine running. ``states``: as given to ``before``."""
        unforeseen: set = set()
        for k, (u, s) in enumerate(zip(self.of, states)):
            before = np.concatenate([[s.on and not s.open], runs[:-1, k]])
            for t in np.flatnonzero(before & ~runs[:, k]):
                if t >= hours or not u.of.least_off:
                    break
                if not (all_run and runs[t:, k].any()):
                    unforeseen = {k} | (unforeseen if t + 1 == hours else set())
                    hours = int(t) + 1
                    break
        out = []
        for k, (u, s) in enumerate(zip(self.of, states)):
            if k in unforeseen:
                out.append(State(left=u.of.least_off, waits=True))
                continue
            on, left = (bool(runs[0, k]), 0) if s.open else (s.on, s.left)
            if first[k]:
                hour, start = first[k]
                if hour >= hours:  # still without its supply
                    back = None if s.back is None else s.back - hours
                    out.append(State(left=max(0, left - hours), waits=True, back=back))
                    continue
                left = start
            for t in range(hours):
                if runs[t, k] != on:
                    on = bool(runs[t, k])
                    left = u.of.least_on if on else u.of.least_off
                left = max(0, left - 1)
            power = max(0.0, float(plan[hours - 1, u.power])) if on else 0.0
            back = None if on else _first(runs[hours:, k])
            # Rounded down, but a unit that runs is at its minimum load or above it.
            power = max(math.floor(power * 1e6) / 1e6, u.load if on else 0.0)
            out.append(State(on, left, power=power, back=back))
        return hours, out


def _back(state: State) -> float:
    return -math.inf if state.back is None else state.back


def _first(runs: np.ndarray) -> int:
    """The first hour in which a unit runs; past the last one if it never does."""
    return int(np.argmax(runs)) if runs.any() else len(runs)


def _rank(system: ProductSystem, flow) -> int:
    """The place in the order of the first load that ``flow`` can work for; past the last one if it reaches none."""
    reached = {b for b, k in flow.ports if np.max(k) > 0.0}
    while True:
        more = {
            b
            for f in system.flows
            if any(np.min(k) < 0.0 and b in reached for b, k in f.ports)
            for b, k in f.ports
            if np.max(k) > 0.0
        }
        if more <= reached:
            break
        reached |= more
    for i, group in enumerate(system.ranks):
        if reached & set(group):
            return i
    return len(system.ranks)
