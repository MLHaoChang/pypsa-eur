# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""How many units of one plant are down (E4-56).

The units of a plant fail and are repaired on their own, and some failures take out several at once
(``joint_unit_failures``). Each unit alone runs exactly the two-state chain of ``mc.transition_probs``: per step it
fails with ``p_fail`` and is repaired with ``p_repair``, so its time out of service stays the entered one. Only how
often units are down together depends on the joint failures.

In one step at most one joint event happens; the units it takes out are drawn at random, whether they run or not. A
unit that such an event spares fails alone with ``p_alone``, set so that its total stays ``p_fail``.

The units are alike but for their size, so the number of units down is a chain of its own, and given the number each
choice of units is equally likely. That makes the stationary distribution (``PlantLaw.stationary``) a small linear
system, also for a plant with one odd-sized unit. The simulation starts from it and the outage table is built from it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property, lru_cache

import numpy as np


@dataclass(frozen=True)
class PlantLaw:
    """One step of a plant of ``m`` units. ``events``: ``((k, chance), ...)`` of the joint failures of exactly ``k``
    units, k from 2."""

    m: int
    p_alone: float
    p_repair: float
    events: tuple[tuple[int, float], ...] = ()

    @cached_property
    def stationary(self) -> np.ndarray:
        """``(m + 1,)``: the chance that exactly j units are down."""
        step = self.transitions
        # The balance equations with one of them replaced by "the chances sum to one".
        a = step.T - np.eye(self.m + 1)
        a[-1] = 1.0
        b = np.zeros(self.m + 1)
        b[-1] = 1.0
        pi = np.maximum(np.linalg.solve(a, b), 0.0)
        return pi / pi.sum()

    @cached_property
    def transitions(self) -> np.ndarray:
        """``(m + 1, m + 1)``: from how many units down to how many."""
        alone = [_binomial(n, self.p_alone) for n in range(self.m + 1)]
        return np.array(
            [
                np.convolve(self.fresh(d, alone), _binomial(d, 1.0 - self.p_repair))
                for d in range(self.m + 1)
            ]
        )

    def fresh(self, down: int, alone=None) -> np.ndarray:
        """``(m - down + 1,)``: the chance that so many of the running units fail in one step, ``down`` being out.
        ``alone[n]``: ``_binomial(n, p_alone)``, for a caller that asks for many ``down``."""
        m, up = self.m, self.m - down
        hit = np.zeros(up + 1)  # how many running units a joint event takes out
        hit[0] = 1.0 - sum(p for _k, p in self.events)
        for k, p in self.events:
            for h in range(max(0, k - down), min(k, up) + 1):
                hit[h] += (
                    p * math.comb(up, h) * math.comb(down, k - h) / math.comb(m, k)
                )
        out = np.zeros(up + 1)
        for h in np.flatnonzero(hit):
            rest = up - h
            out[h:] += hit[h] * (
                _binomial(rest, self.p_alone) if alone is None else alone[rest]
            )
        return out


def built_shares(shares, built: float) -> tuple[float, ...]:
    """The units that stand when the part ``built`` of a plant is there, first unit first, as parts of what is built.
    ``()`` for one unit or none."""
    left, out = float(built), []
    for x in shares:
        if left <= 1e-9:
            break
        out.append(min(float(x), left))
        left -= x
    whole = math.fsum(out)
    return tuple(x / whole for x in out) if len(out) > 1 else ()


def unit_law(u) -> PlantLaw:
    """``table_law`` of a plant with all its units."""
    return table_law(u, len(u.shares))


def table_law(u, m: int) -> PlantLaw:
    """The law of ``m`` units of ``u`` (``copt.CoptUnit`` with ``shares``) for a figure that draws no outages: each is
    out for the entered share of time. A repair time under one hour, or none, counts as one hour here: it only says
    how the units' outages overlap (E4-12)."""
    from services.adequacy.occurrence import is_repair_time

    hours = float(u.mttr_hours) if is_repair_time(u.mttr_hours) else 1.0
    return _law_of(u.q, max(hours, 1.0), u.joint, m, None)


@lru_cache(maxsize=128)
def _law_of(q, mttr_hours, joint: str, m: int, step_h: float | None) -> PlantLaw:
    from services.adequacy.joint_unit_failures import joint_shares
    from services.adequacy.mc import transition_probs

    t = transition_probs(
        float(q),
        mttr_hours,
        **({} if step_h is None else {"step_h": step_h}),
    )
    by_size = {1: float(m)}
    if joint:
        by_size = joint_shares(
            m, "run", high=joint == "high", low=joint == "low"
        ).by_size
    return plant_law(m, by_size, t.p_fail, t.p_repair)


def plant_key(u) -> bytes:
    """What tells ``u``'s units apart for a key over what a simulation reads; empty for one unit."""
    shares = getattr(u, "shares", ())
    if not shares:
        return b""
    return f"\x1f{shares}\x1f{u.joint}\x1f{u.builds_up}".encode()


def shares_at(u, step: int) -> tuple[float, ...]:
    """The units of ``u`` that stand at ``step``, as parts of what is built then; ``()`` for one unit or none."""
    shares = tuple(getattr(u, "shares", ()))
    if not shares or not u.builds_up or u.capacity_series is None:
        return shares
    return built_shares(shares, float(u.capacity_series[step]) / float(u.capacity_mw))


def states_at(u, step: int) -> tuple[tuple[float, float], ...]:
    """``((part of ``u``'s capacity in service, chance), ...)`` in the long run, with the units that stand at
    ``step``; all in service first. For figures that draw no outages (``table_law``)."""
    shares = shares_at(u, step)
    if not shares:
        return (1.0, 1.0 - float(u.q)), (0.0, float(u.q))
    return tuple(reversed(levels_of(shares, table_law(u, len(shares)))))


def same_units(units, periods) -> list[tuple[int, int]]:
    """``[(first step, end)]``: stretches in which each of ``units`` has the same units standing: the periods, or all
    of them as one where no plant is built up in stages."""
    if any(getattr(u, "shares", ()) and u.builds_up for u in units):
        return [(start, end) for _label, start, end in periods]
    return [(periods[0][1], periods[-1][2])]


def units_built(u, step: int) -> int:
    """How many units of ``u`` stand at ``step``."""
    if not u.builds_up or u.capacity_series is None:
        return len(u.shares)
    built = float(u.capacity_series[step]) / float(u.capacity_mw)
    return len(built_shares(u.shares, built)) or (1 if built > 0.0 else 0)


def reach_chances(laws, level: int, m: int, serves=None) -> np.ndarray:
    """``(len(laws) + 1, m + 1)``: at each step, given how many units are down then, the chance that ``level`` or more
    of the ``m`` are down at once by the end, in a step that ``serves`` marks (None: in any). ``laws``: the plant's
    law for each change of step."""
    g = np.ones((len(laws) + 1, m + 1))
    g[-1, :level] = 0.0
    if serves is not None and not serves[-1]:
        g[-1] = 0.0
    for t in range(len(laws) - 1, -1, -1):
        counts = level if serves is None or serves[t] else m + 1
        g[t, :counts] = laws[t].transitions[:counts] @ g[t + 1]
    return g


def reach_probability(
    u, level: int, start: int, end: int, step_h=None, repeats: int = 0, serves=None
) -> tuple[float, float]:
    """``(chance that ``level`` or more units of the plant ``u`` are down at once in the steps from ``start`` to
    ``end`` or in ``repeats`` repeats before them, share of the time they are)``. ``serves``: only the steps it
    marks count for the chance, one entry per step, the repeats first."""
    m = units_built(u, start)
    if level > m:
        return 0.0, 0.0
    laws = laws_between(u, m, start, end, step_h)
    laws = [*laws, law_at(u, m, end - 1, step_h)] * repeats + laws
    first = law_at(u, m, start, step_h)
    g = reach_chances(laws, level, m, serves)
    return float(first.stationary @ g[0]), max(
        float(x.stationary[level:].sum())
        for x in {id(y): y for y in (first, *laws)}.values()
    )


def law_at(u, m: int, step: int, step_h=None) -> PlantLaw:
    return _law_of(
        u.q, u.mttr_hours, u.joint, m, None if step_h is None else float(step_h[step])
    )


def laws_between(u, m: int, start: int, end: int, step_h=None) -> list[PlantLaw]:
    """The law of each change from one step to the next: the length of the step before it decides."""
    return [law_at(u, m, h, step_h) for h in range(start, end - 1)]


def stays_and_fails(law: PlantLaw, down: int, then: int) -> np.ndarray:
    """``(down + 1,)``: given ``down`` units out and ``then`` out one step later, the chance that a of the first are
    still out (and ``then - a`` new)."""
    fresh = law.fresh(down)
    p = _binomial(down, 1.0 - law.p_repair)
    for a in range(down + 1):
        p[a] *= fresh[then - a] if 0 <= then - a < len(fresh) else 0.0
    return p / p.sum()


def _binomial(n: int, p: float) -> np.ndarray:
    k = np.arange(int(n) + 1)
    return _choices(int(n)) * float(p) ** k * (1.0 - float(p)) ** k[::-1]


@lru_cache(maxsize=1024)
def _choices(n: int) -> np.ndarray:
    """``(n + 1,)``: in how many ways k of n units can be out."""
    out = [1]
    for k in range(n):
        out.append(out[-1] * (n - k) // (k + 1))
    return np.array(out, dtype=float)


def plant_law(
    m: int, by_size: Mapping[int, float], p_fail: float, p_repair: float
) -> PlantLaw:
    """The law of ``m`` units with the per-step chances ``p_fail`` and ``p_repair`` of one unit. ``by_size[k]``: the
    rate of failures that take out exactly k units, as a multiple of one unit's rate
    (``joint_unit_failures.joint_shares``); the multiples weighted by k sum to ``m``."""
    total = sum(k * r for k, r in by_size.items())
    if not math.isclose(total, m, rel_tol=1e-9):
        raise ValueError(
            f"the joint failures of {m} units give a unit {total / m:g} times its own failure rate"
        )
    events = tuple(
        (int(k), r * p_fail) for k, r in sorted(by_size.items()) if k > 1 and r > 0.0
    )
    if any(k > m for k, _p in events):
        raise ValueError(f"a joint failure takes out more than the plant's {m} units")
    if sum(p for _k, p in events) >= 1.0:
        raise ValueError("the joint failures of the plant are more than one a step")
    joint = sum(k * p for k, p in events) / m
    return PlantLaw(m, (p_fail - joint) / (1.0 - joint), p_repair, events)


@lru_cache(maxsize=128)
def levels_of(shares: tuple[float, ...], law: PlantLaw) -> tuple:
    """``levels`` of the plant in the long run, kept: the outage table asks for them once per plant left out."""
    return tuple(levels(shares, law.stationary))


def levels(shares, down: np.ndarray) -> list[tuple[float, float]]:
    """``[(part of the capacity that is up, chance), ...]`` of a plant whose units are the parts ``shares`` of it,
    when ``down[j]`` is the chance that j units are down. Equal parts are counted together."""
    sizes: dict[float, int] = {}
    for x in shares:
        sizes[float(x)] = sizes.get(float(x), 0) + 1
    m = len(shares)
    # {(units down, part down): in how many choices of units}
    ways: dict[tuple[int, float], int] = {(0, 0.0): 1}
    for size, count in sizes.items():
        nxt: dict[tuple[int, float], int] = {}
        for (j, lost), n in ways.items():
            for k in range(count + 1):
                key = (j + k, round(lost + k * size, 15))
                nxt[key] = nxt.get(key, 0) + n * math.comb(count, k)
        ways = nxt
    whole = math.fsum(shares)
    out: dict[float, float] = {}
    for (j, lost), n in ways.items():
        up = max(whole - lost, 0.0) if j < m else 0.0
        out[up] = out.get(up, 0.0) + float(down[j]) * n / math.comb(m, j)
    return sorted((up, p) for up, p in out.items() if p > 0.0)
