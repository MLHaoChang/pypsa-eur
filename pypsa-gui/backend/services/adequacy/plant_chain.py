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
from functools import cached_property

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
        step = self._transitions()
        # The balance equations with one of them replaced by "the chances sum to one".
        a = step.T - np.eye(self.m + 1)
        a[-1] = 1.0
        b = np.zeros(self.m + 1)
        b[-1] = 1.0
        pi = np.maximum(np.linalg.solve(a, b), 0.0)
        return pi / pi.sum()

    def _transitions(self) -> np.ndarray:
        m = self.m
        out = np.zeros((m + 1, m + 1))
        none = 1.0 - sum(p for _k, p in self.events)
        for down in range(m + 1):
            up = m - down
            hit = np.zeros(up + 1)  # how many running units a joint event takes out
            hit[0] = none
            for k, p in self.events:
                for h in range(max(0, k - down), min(k, up) + 1):
                    hit[h] += (
                        p * math.comb(up, h) * math.comb(down, k - h) / math.comb(m, k)
                    )
            still = _binomial(down, 1.0 - self.p_repair)
            for h in np.flatnonzero(hit):
                failed = np.convolve(_binomial(up - h, self.p_alone), still)
                out[down, h : h + len(failed)] += hit[h] * failed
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


def unit_law(u, step_h: float | None = None, *, m: int | None = None) -> PlantLaw:
    """The law of a plant ``u`` (``copt.CoptUnit`` with ``shares``), or of its first ``m`` units, for a step of
    ``step_h`` hours, None for one."""
    from services.adequacy.joint_unit_failures import joint_shares
    from services.adequacy.mc import transition_probs

    t = transition_probs(
        float(u.q),
        u.mttr_hours,
        name=u.name,
        **({} if step_h is None else {"step_h": step_h}),
    )
    m = len(u.shares) if m is None else m
    by_size = {1: float(m)}
    if u.joint:
        by_size = joint_shares(
            m, "run", high=u.joint == "high", low=u.joint == "low"
        ).by_size
    return plant_law(m, by_size, t.p_fail, t.p_repair)


def _binomial(n: int, p: float) -> np.ndarray:
    n = int(n)
    return np.array(
        [math.comb(n, k) * p**k * (1.0 - p) ** (n - k) for k in range(n + 1)]
    )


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
