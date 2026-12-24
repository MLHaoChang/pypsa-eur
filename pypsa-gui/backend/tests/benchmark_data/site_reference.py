"""
Exact reference figures for small sites: every combination of outages, each
with its probability. Written from the method, not from the engine: nothing
here imports backend code (issue 22 of the integrated design, condition 1).

Two ways to walk the outages:

* ``still``: long-run probabilities. Hours, energy and outages per year for a
  site whose hours do not depend on each other.
* ``hourly``: the chain hour by hour, for a site with a battery. The state is
  every element up or down, the battery's charge, and whether the hour before
  was short. Nothing is sampled.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linprog

HOURS = 8760.0
TOL = 1e-6  # MW: less is no shortfall


@dataclass(frozen=True)
class Element:
    """A unit, branch or shared cause: up or down, with its rates per hour."""

    name: str
    fail: float
    repair: float

    @classmethod
    def of(cls, name, q, mttr):
        return cls(name, q / (mttr * (1.0 - q)), 1.0 / mttr)

    @property
    def q(self) -> float:
        return self.fail / (self.fail + self.repair)


def share_cause(name, members, beta):
    """Beta factor: each member keeps ``1 - beta`` of its failures; the shared
    cause takes ``beta`` times their mean rate, with their mean repair time."""
    alone = [Element(m.name, (1.0 - beta) * m.fail, m.repair) for m in members]
    rate = beta * sum(m.fail for m in members) / len(members)
    hours = sum(1.0 / m.repair for m in members) / len(members)
    return alone, Element(name, rate, 1.0 / hours)


def _states(elements):
    for up in itertools.product((True, False), repeat=len(elements)):
        p = 1.0
        for u, e in zip(up, elements):
            p *= 1.0 - e.q if u else e.q
        yield up, p


def still(elements, cut_mw):
    """``{"probability", "cut_mw", "per_year"}`` with ``cut_mw(up)`` the load
    lost in a state. ``per_year`` counts the moves from a state that holds to
    one that does not."""
    cut = {up: cut_mw(up) for up, _ in _states(elements)}
    out = {"probability": 0.0, "cut_mw": 0.0, "per_year": 0.0}
    for up, p in _states(elements):
        if cut[up] > TOL:
            out["probability"] += p
            out["cut_mw"] += p * cut[up]
            continue
        for i, e in enumerate(elements):
            other = (*up[:i], not up[i], *up[i + 1 :])
            if cut[other] > TOL:
                out["per_year"] += p * (e.fail if up[i] else e.repair) * HOURS
    return out


def hourly(elements, hours, charge, step):
    """``{"hours", "mwh", "outages"}`` over ``hours`` hours from the long-run
    state. ``step(up, hour, charge)`` gives ``(MW cut, charge after)``.
    ``outages`` counts the shortfalls that begin after the first hour."""
    chance = {}
    for a, _ in _states(elements):
        for b, _ in _states(elements):
            p = 1.0
            for u, v, e in zip(a, b, elements):
                move = e.fail if u else e.repair
                p *= 1.0 - move if u == v else move
            chance[a, b] = p
    now = {(up, charge, None): p for up, p in _states(elements)}
    out = {"hours": 0.0, "mwh": 0.0, "outages": 0.0}
    for h in range(hours):
        after = defaultdict(float)
        for (up, c, short_before), p in now.items():
            cut, left = step(up, h, c)
            short = cut > TOL
            if short:
                out["hours"] += p
                out["mwh"] += p * cut
                out["outages"] += p if short_before is False else 0.0
            after[up, round(left, 9), short] += p
        now = defaultdict(float)
        for (up, c, short), p in after.items():
            for nxt, _ in _states(elements):
                now[nxt, c, short] += p * chance[up, nxt]
    return out


# ── networks with two supply buses, linear load flow ───────────────────────


def _islands(buses, lines):
    island = {b: b for b in buses}
    for _, a, b, _, _ in lines:
        old, new = island[b], island[a]
        island = {k: new if v == old else v for k, v in island.items()}
    return island


class Net:
    """Lines ``(name, from, to, reactance, MW)``; supply at ``sources``, two
    buses. ``holds`` says whether some split of the supply between them serves
    the whole load within every limit: with two sources the flows are linear
    in one number, so the answer is an interval and needs no optimiser."""

    def __init__(self, lines, load, sources):
        self.lines, self.load, (self.a, self.b) = tuple(lines), dict(load), sources
        self.buses = sorted(
            {x for ln in self.lines for x in ln[1:3]} | {*self.load, *sources}
        )
        self._seen: dict = {}

    def _flows(self, lines, injected):
        n = len(self.buses)
        at = {b: i for i, b in enumerate(self.buses)}
        m = np.zeros((n, n))
        for _, f, t, x, _ in lines:
            i, j = at[f], at[t]
            m[[i, j], [i, j]] += 1.0 / x
            m[[i, j], [j, i]] -= 1.0 / x
        angle = np.linalg.pinv(m) @ np.array([injected.get(b, 0.0) for b in self.buses])
        return [(angle[at[f]] - angle[at[t]]) / x for _, f, t, x, _ in lines]

    def _split(self, up, limits):
        """``(low, high)`` for the supply at the first source; None if some
        load has no source or a limit breaks whatever the split."""
        key = (tuple(up), limits)
        if key in self._seen:
            return self._seen[key]
        lines = [ln for ln, u in zip(self.lines, up) if u]
        island = _islands(self.buses, lines)
        ends = (island[self.a], island[self.b])
        need = {
            s: sum(v for b, v in self.load.items() if island[b] == s) for s in set(ends)
        }
        total = sum(self.load.values())
        got = None
        if abs(sum(need.values()) - total) < TOL:
            joined = ends[0] == ends[1]
            low, high = (0.0, total) if joined else (need[ends[0]],) * 2
            at = {b: -v for b, v in self.load.items()}

            def flows(first):
                inj = dict(at)
                inj[self.a] = inj.get(self.a, 0.0) + first
                inj[self.b] = inj.get(self.b, 0.0) + total - first
                return self._flows(lines, inj)

            base = flows(low)
            slope = [
                (y - x) / (high - low) if joined else 0.0
                for x, y in zip(base, flows(high))
            ]
            start = low
            for ln, x, k in zip(lines, base, slope):
                if not limits:
                    break
                if abs(k) < 1e-12:
                    if abs(x) > ln[4] + TOL:
                        low, high = 1.0, 0.0
                else:
                    one, two = sorted(((-ln[4] - x) / k, (ln[4] - x) / k))
                    low, high = max(low, start + one), min(high, start + two)
            got = (low, high) if low <= high + TOL else None
        self._seen[key] = got
        return got

    def holds(self, up, first_mw, second_mw, limits=True) -> bool:
        split = self._split(up, limits)
        return split is not None and (
            max(split[0], sum(self.load.values()) - second_mw)
            <= min(split[1], first_mw) + TOL
        )

    def cut(self, up, first_mw, second_mw, limits=True) -> float:
        """The least load lost, in MW, with the units moved freely."""
        if self.holds(up, first_mw, second_mw, limits):
            return 0.0
        lines = [ln for ln, u in zip(self.lines, up) if u]
        have = {self.a: first_mw, self.b: second_mw}
        if not limits:
            island = _islands(self.buses, lines)
            spare = defaultdict(float)
            for b in self.buses:
                spare[island[b]] += have.get(b, 0.0) - self.load.get(b, 0.0)
            return sum(max(0.0, -mw) for mw in spare.values())
        # Unknowns: supply and lost load per bus, then the angles.
        n = len(self.buses)
        at = {b: i for i, b in enumerate(self.buses)}
        balance = np.hstack([np.eye(n), np.eye(n), np.zeros((n, n))])
        flows = np.zeros((len(lines), 3 * n))
        for row, (_, f, t, x, _) in zip(flows, lines):
            row[2 * n + at[f]], row[2 * n + at[t]] = 1.0 / x, -1.0 / x
            balance[at[f]] -= row
            balance[at[t]] += row
        rating = [ln[4] for ln in lines]
        need = [self.load.get(b, 0.0) for b in self.buses]
        best = linprog(
            [0.0] * n + [1.0] * n + [0.0] * n,
            A_ub=np.vstack([flows, -flows]),
            b_ub=rating * 2,
            A_eq=balance,
            b_eq=need,
            bounds=[(0, have.get(b, 0.0)) for b in self.buses]
            + [(0, mw) for mw in need]
            + [(None, None)] * n,
        )
        assert best.success, best.message
        return best.fun


def supply(units):
    """``{MW available: probability}`` of units ``(MW, q)``."""
    out = {0.0: 1.0}
    for mw, q in units:
        nxt = defaultdict(float)
        for have, p in out.items():
            nxt[have + mw] += p * (1.0 - q)
            nxt[have] += p * q
        out = dict(nxt)
    return out
