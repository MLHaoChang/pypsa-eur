"""A line that the solve sizes has the impedance of the size it gets (E1-42).

In a ring power splits by impedance. PyPSA keeps today's impedance for a line or transformer that it sizes, also
where it doesn't build it. Twice the size means half the impedance, so the plan's flows can't exist as planned.

With the size ``S`` a branch's share in its ring's row is ``K · flow / S``, with ``K`` its impedance times its size
today. That is not linear, so ``search`` solves the plan several times. ``Law`` says how the next solve writes the
rows (`open_branches.define_voltage_law`):

- *bound*: the candidates close no ring. No real plan costs less.
- *step*: the row's tangent at a plan's sizes and flows; the sizes may move within a box.
- *built*: the sizes are held and have their own impedance. Only the cost of this solve makes a plan the best one.

Which candidates are built at all decides most, so the search also takes single ones in and out, then pairs.
A line of size 0 today says nothing about the impedance of another size: it keeps the one typed in.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from services.solver import open_branches
from services.solver.open_branches import LINES, Branch

open_branches.install()

#: A plan that is dearer by less than this share is no worse: the solver's own rounding.
SAME = 1e-7
#: Below this share a step or another set of candidates isn't worth a further solve.
WORTH = 1e-4
#: Above this share between the best plan and the bound the search also starts from other sizes.
WIDE = 1e-2
#: The most a flow may miss what the built impedances give, as a share of the branch's size.
FLOW_TOL = 1e-3


@dataclass(frozen=True)
class Law:
    """How the next solve writes the ring rows. ``flows`` None: the sizes are held. ``bound``: no row counts a
    candidate."""

    sizes: dict[Branch, float] = field(default_factory=dict)
    flows: dict[Branch, np.ndarray] | None = None
    bound: bool = False
    #: The same for the reserve margin's own flows: per period and hour group, the net flow of each branch.
    margin: dict[tuple[str, int, tuple[str, str]], float] = field(default_factory=dict)


class NoPlan(ValueError):
    """No plan was found whose flows its built lines can carry."""


@dataclass
class Plan:
    cost: float
    sizes: dict[Branch, float]
    flows: dict[Branch, np.ndarray]
    margin: dict[tuple[str, int, tuple[str, str]], float] = field(default_factory=dict)


@dataclass
class Report:
    """What the results say about the search."""

    candidates: list[Branch]
    solves: int = 0
    seconds: float = 0.0
    cost: float = np.nan
    bound: float = np.nan
    #: Today's kind of plan: what it says it costs and, with the built impedances, does cost.
    plain_says: float = np.nan
    plain_costs: float = np.nan
    not_tried: int = 0
    keeps_ohms: list[Branch] = field(default_factory=list)

    @property
    def gap(self) -> float:
        return (self.cost - self.bound) / max(abs(self.cost), 1e-9)


#: The fixed-size run holds a size between it and 1e-6 MW more (``adequacy.sweep.freeze_capacities``).
HELD = 1e-5


def candidates(n, sns: pd.Index, multi: bool | None = None) -> list[Branch]:
    """The branches of rings whose size the solve still chooses."""
    if n.has_scenarios:
        return []
    if not any(n.c[cls].static.s_nom_extendable.astype(bool).any() for cls in LINES):
        return []
    multi = isinstance(sns, pd.MultiIndex) if multi is None else multi
    out = set()
    for period, _at in open_branches._periods(sns, multi):
        ends = open_branches._ends(n, open_branches._there(n, period))
        for ring in open_branches.rings(ends):
            out.update(ring)
    return sorted(b for b in out if _open(n.c[b[0]].static.loc[b[1]]))


def _open(row) -> bool:
    return bool(row.s_nom_extendable) and row.s_nom_max - row.s_nom_min > HELD


def held_sizes(n) -> dict[Branch, float]:
    """The sizes that the limits leave no choice for."""
    return {
        (cls, name): float(row.s_nom_min)
        for cls in LINES
        for name, row in n.c[cls].static.iterrows()
        if row.s_nom_extendable and not _open(row)
    }


def solved_sizes(n) -> dict[Branch, float]:
    """The sizes that the last solve chose."""
    return {
        (cls, name): float(size)
        for cls in LINES
        for name, size in n.c[cls]
        .static.loc[n.c[cls].static.s_nom_extendable.astype(bool), "s_nom_opt"]
        .items()
        if np.isfinite(size)
    }


def keeps_its_ohms(n, branch: Branch) -> bool:
    """A line of size 0 today: nothing says to which size its impedance belongs."""
    cls, name = branch
    return cls == "Line" and not n.c[cls].static.at[name, "s_nom"] > 0


#: A transformer's impedance is per unit of its own size. One without a size gets this one, in MVA, for a solve.
_TINY = 1e-6
_COLUMNS = ["s_nom", "x", "r", "b", "g", "num_parallel"]


def _give(n, sizes: dict[Branch, float]) -> None:
    """The impedances of ``sizes``, with ``s_nom`` as it is: twice the size is a second branch beside the first."""
    for (cls, name), size in sizes.items():
        df = n.c[cls].static
        if not size > 0 or keeps_its_ohms(n, (cls, name)):
            continue
        if not df.at[name, "s_nom"] > 0:
            df.at[name, "s_nom"] = _TINY
        times = size / df.at[name, "s_nom"]
        if df.at[name, "type"]:
            df.at[name, "num_parallel"] *= times
            continue
        df.loc[name, ["x", "r"]] /= times
        df.loc[name, ["b", "g"]] *= times


def give(n, sizes: dict[Branch, float]) -> Callable[[], None]:
    """``_give``, and how to take it back."""
    columns = {cls: [c for c in _COLUMNS if c in n.c[cls].static] for cls in LINES}
    kept = {cls: n.c[cls].static[columns[cls]].copy() for cls in LINES}

    def back() -> None:
        for cls, was in kept.items():
            df = n.c[cls].static
            rows = was.index.intersection(df.index)
            df.loc[rows, columns[cls]] = was.loc[rows]

    try:
        _give(n, sizes)
    except BaseException:
        back()
        raise
    return back


@contextmanager
def as_built(n, sizes: dict[Branch, float] | None = None) -> Iterator[None]:
    """``n`` with its sized branches as the last solve built them (or at ``sizes``), for a load flow: their
    impedances, and an open switch where none was built."""
    sizes = solved_sizes(n) if sizes is None else sizes
    limits = {b: (s, s) for b, s in sizes.items()}
    with _as(n, None, limits, sizes):
        yield


def fix(n, sizes: dict[Branch, float]) -> None:
    """For a copy whose ``s_nom`` becomes ``sizes``: the impedances of its lines. PyPSA works out a transformer's
    from its ``s_nom``. Call it before ``s_nom`` changes."""
    _give(
        n,
        {
            (cls, name): size
            for (cls, name), size in sizes.items()
            if cls == "Line" or n.c[cls].static.at[name, "type"]
        },
    )


@contextmanager
def _as(n, law: Law | None, limits: dict[Branch, tuple[float, float]], sizes) -> Iterator[None]:
    """``n`` with the law, other size limits and the impedances of ``sizes`` for the block."""
    columns = ["s_nom_min", "s_nom_max"]
    kept = {cls: n.c[cls].static[columns].copy() for cls in LINES}
    back = give(n, sizes)
    before = getattr(n, "_ring_law", None)
    try:
        for (cls, name), (low, high) in limits.items():
            n.c[cls].static.loc[name, columns] = [low, high]
        n._ring_law = law
        yield
    finally:
        n._ring_law = before
        back()
        for cls, was in kept.items():
            df = n.c[cls].static
            rows = was.index.intersection(df.index)
            df.loc[rows, columns] = was.loc[rows]


class Search:
    """One search on ``n``. ``solve`` runs the app's own solve on ``n`` and returns its status and condition."""

    def __init__(
        self,
        n,
        sns: pd.Index,
        solve: Callable[[], tuple[str, str]],
        say: Callable[[str], None] = lambda _text: None,
        seconds: float = np.inf,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.n, self.sns, self.solve, self.say = n, sns, solve, say
        self.names = candidates(n, sns)
        self.clock, self.start, self.seconds = clock, clock(), seconds
        self.report = Report(
            self.names, keeps_ohms=[b for b in self.names if keeps_its_ohms(n, b)]
        )
        rows = {b: n.c[b[0]].static.loc[b[1]] for b in self.names}
        self.limits = {b: (float(r.s_nom_min), float(r.s_nom_max)) for b, r in rows.items()}
        self.unit = {b: float(r.get("s_nom_mod", 0.0) or 0.0) for b, r in rows.items()}
        self.best: Plan | None = None
        self.last: tuple[str, str] = ("", "")

    # ── one solve ────────────────────────────────────────────────

    @property
    def late(self) -> bool:
        return self.clock() - self.start > self.seconds

    def _run(self, law: Law, limits) -> Plan | None:
        n = self.n
        n._margin_nets = {}
        with _as(n, law, limits, law.sizes):
            self.last = self.solve()
        self.report.solves += 1
        if self.last[0] not in ("ok", "optimal") or self.last[1] != "optimal":
            return None
        sizes = {b: float(n.c[b[0]].static.at[b[1], "s_nom_opt"]) for b in self.names}
        flows = {
            (cls, name): n.c[cls].dynamic["p0"].loc[self.sns, name].to_numpy(dtype=float)
            for cls, name in self.names
        }
        margin = {}
        for name, (nets, columns) in n._margin_nets.items():
            x = n.model.variables[name].solution.to_numpy()[: len(columns)]
            for (group, branch), terms in nets.items():
                margin[name, group, branch] = sum(sign * x[c] for c, sign in terms.items())
        return Plan(float(n.objective), sizes, flows, margin)

    def _off(self, on) -> dict[Branch, tuple[float, float]]:
        return {b: (0.0, 0.0) for b in self.names if b not in on}

    def bound(self, on) -> Plan | None:
        return self._run(Law(bound=True), self._off(on))

    def built(self, sizes: dict[Branch, float]) -> Plan | None:
        """The plan with these sizes and their impedances."""
        held = {b: (s, s) for b, s in sizes.items()}
        plan = self._run(Law(sizes=sizes), {**self._off(sizes), **held})
        if plan is not None:
            plan.sizes = dict(sizes)
        return plan

    def step(self, plan: Plan, box: float) -> Plan | None:
        limits = {}
        for b, size in plan.sizes.items():
            low, high = self.limits[b]
            reach = max(box, self.unit[b])
            limits[b] = (max(low, size - reach), min(high, size + reach))
        return self._run(Law(plan.sizes, plan.flows, margin=plan.margin), {**self._off(plan.sizes), **limits})

    # ── one set of candidates ────────────────────────────────────

    def _fit(self, b: Branch, size: float) -> float:
        """Within the limits and at a whole number of units, never 0."""
        low, high = self.limits[b]
        least = min(self.floor, high)
        size = min(max(size, low, least), high)
        if (unit := self.unit[b]) > 0:
            size = max(round(size / unit), 1) * unit
        return size

    def settle(self, sizes: dict[Branch, float]) -> Plan | None:
        """The cheapest plan near these sizes with these candidates built."""
        sizes = {b: self._fit(b, s) for b, s in sizes.items()}
        here = self.built(sizes)
        if here is None:
            # The start can't serve the load: the tangent at it, with the flows of the bound, shows where to go.
            flows = {b: self.relaxed.flows[b] for b in sizes}
            ahead = self.step(Plan(np.inf, sizes, flows, self.relaxed.margin), self.scale)
            if ahead is None:
                return None
            here = self.built({b: self._fit(b, ahead.sizes[b]) for b in sizes})
            if here is None:
                return None
        box = self.scale / 2
        while box > 2e-4 * self.scale and sizes and not self.late:
            ahead = self.step(here, box)
            if ahead is None:
                box /= 3
                continue
            if ahead.cost >= here.cost - WORTH * abs(here.cost) / 10:
                break
            there = self.built({b: self._fit(b, ahead.sizes[b]) for b in here.sizes})
            if there is not None and there.cost < here.cost - SAME * abs(here.cost):
                here, box = there, box * 1.5
            else:
                box /= 3
        return here

    # ── all sets ─────────────────────────────────────────────────

    def _try(self, on: frozenset[Branch], start: dict[Branch, float]) -> bool:
        """Settle this set unless its bound already says no. True when it is the best so far."""
        if on in self.seen:
            return False
        self.seen.add(on)
        if self.best is not None and len(on) < len(self.names):
            low = self.bound(on)
            if low is None or low.cost >= self.best.cost - WORTH * abs(self.best.cost):
                return False
        return self._keep(self.settle({b: start.get(b) or self.scale / 5 for b in sorted(on)}))

    def _keep(self, plan: Plan | None) -> bool:
        if plan is None:
            return False
        if self.best is not None and plan.cost >= self.best.cost - SAME * abs(self.best.cost):
            return False
        self.best = plan
        self.say(
            f"Impedance of built lines: plan of {plan.cost:.6g} after {self.report.solves} solves, "
            f"{(plan.cost - self.relaxed.cost) / max(abs(plan.cost), 1e-9):.1%} above the lower bound."
        )
        return True

    def _flips(self) -> Iterator[frozenset[Branch]]:
        """Single candidates in or out first, then two at a time."""
        now = frozenset(self.best.sizes) if self.best else frozenset(self.names)
        free = [b for b in self.names if self.limits[b][0] <= 0]
        for many in (1, 2):
            for some in itertools.combinations(free, many):
                yield now.symmetric_difference(some)

    def run(self) -> Report | None:
        """Leaves the best plan solved on ``n``. None: the plain problem itself has no solution."""
        report = self.report
        everything = {b: 1.0 for b in self.names}
        self.relaxed = self.bound(everything)
        if self.relaxed is None:
            return None
        report.bound = self.relaxed.cost
        sizes = self.relaxed.sizes
        peak = max((float(np.abs(f).max(initial=0.0)) for f in self.relaxed.flows.values()), default=0.0)
        self.scale = max([*sizes.values(), peak, 1e-3])
        self.floor = 1e-3 * self.scale
        self.seen: set[frozenset[Branch]] = set()
        must = {b for b in self.names if self.limits[b][0] > 0}
        self._try(frozenset(b for b, s in sizes.items() if s > 1e-2 * self.scale) | must, sizes)
        self._try(frozenset(self.names), sizes)
        self._plain()
        starts = [2.0, 0.5]
        while not self.late:
            if self.best is not None and self._gap() <= WORTH:
                break
            if self._one_flip():
                continue
            if self.best is None or self._gap() <= WIDE or not starts:
                break
            by = starts.pop(0)
            self._keep(self.settle({b: s * by for b, s in self.best.sizes.items()}))
        report.not_tried = sum(on not in self.seen for on in set(self._flips()))
        if self.best is None:
            raise NoPlan(
                "No plan was found whose flows the built lines can carry, with "
                f"{open_branches.named(self.names)} sized. Give them a size, or allow more supply near the loads."
            )
        final = self._final(self.best)
        report.cost, report.seconds = final.cost, self.clock() - self.start
        return report

    def _plain(self) -> None:
        """Today's kind of plan, sized with the impedances as they are entered: what it says and really costs."""
        plain = self._run(Law(), {})
        if plain is None:
            return
        self.report.plain_says = plain.cost
        sizes = {b: s for b, s in plain.sizes.items() if s > self.floor / 10}
        real = self.built(sizes)
        self.report.plain_costs = np.inf if real is None else real.cost
        if real is not None:
            self._keep(real)
            if (on := frozenset(sizes)) not in self.seen:
                self._try(on, sizes)

    def _final(self, best: Plan) -> Plan:
        """The best plan solved once more so that its prices count a little more size as well: with the sizes held,
        a line that is just large enough would make the last MW look as dear as lost load."""
        n, sizes = self.n, best.sizes
        here = self.built(sizes)
        box = 1e-2 * self.scale
        for _ in range(3 if here is not None and sizes and not any(self.unit.values()) else 0):
            ahead = self.step(here, box)
            if ahead is not None:
                now = {b: size for b, size in ahead.sizes.items() if b in sizes}
                if abs(ahead.cost - here.cost) <= WORTH * abs(here.cost) and not misses(n, self.sns, now):
                    return ahead
            box /= 10
        final = self.built(sizes)
        if final is None or (wrong := misses(n, self.sns, sizes)):
            what = "the last solve failed" if final is None else open_branches.named(wrong)
            raise NoPlan(f"The plan's flows don't fit the impedances of its built lines ({what}).")
        return final

    def _gap(self) -> float:
        return (self.best.cost - self.relaxed.cost) / max(abs(self.best.cost), 1e-9)

    def _one_flip(self) -> bool:
        start = dict(self.relaxed.sizes)
        if self.best is not None:
            start |= self.best.sizes
        for on in self._flips():
            if self.late:
                return False
            if self._try(on, start):
                return True
        return False


def misses(n, sns: pd.Index, sizes: dict[Branch, float]) -> list[Branch]:
    """The branches whose solved flow isn't the one that the impedances at ``sizes`` give, checked without the
    rings: each part of the network needs one voltage angle per bus that explains all its flows."""
    with as_built(n, sizes):
        return _misses(n, sns, sizes)


def _misses(n, sns: pd.Index, sizes: dict[Branch, float]) -> list[Branch]:
    nothing = open_branches.carries_nothing(n, sns)
    n.calculate_dependent_values()
    carrier = n.c.buses.static.carrier
    out: set[Branch] = set()
    for period, at in open_branches._periods(sns, isinstance(sns, pd.MultiIndex)):
        rows = []
        for cls, names in open_branches._there(n, period).items():
            df = n.c[cls].static
            for name in names:
                b, r = (cls, name), df.loc[name]
                if r.s_nom_extendable and (b in sizes or r.s_nom_opt <= 0):
                    if not sizes.get(b, 0.0) > 0:
                        continue
                z = r.x_pu_eff if carrier[r.bus0] == "AC" else r.r_pu_eff
                if np.isfinite(z) and z > 0:
                    size = sizes.get(b) or r.s_nom_opt or r.s_nom
                    rows.append((b, r.bus0, r.bus1, z, size))
        if not rows:
            continue
        buses = pd.Index(sorted({bus for _b, a, c, _z, _s in rows for bus in (a, c)}))
        k = np.zeros((len(rows), len(buses)))
        k[range(len(rows)), buses.get_indexer([r[1] for r in rows])] = 1.0
        k[range(len(rows)), buses.get_indexer([r[2] for r in rows])] -= 1.0
        z = np.array([r[3] for r in rows])
        size = np.array([r[4] for r in rows])
        flow = np.column_stack(
            [n.c[c].dynamic["p0"].loc[sns, name].to_numpy(dtype=float)[at] for (c, name), *_ in rows]
        )
        dead = np.column_stack([nothing[c][name].to_numpy()[at] for (c, name), *_ in rows])
        sets, which = np.unique(dead, axis=0, return_inverse=True)
        for i, shut in enumerate(sets):
            on, hours = ~shut, np.ravel(which) == i
            # Weighted by the admittance, so what is left over is in MW.
            a, b = k[on] / z[on, None], flow[hours][:, on].T
            left = np.abs(b - a @ np.linalg.lstsq(a, b, rcond=None)[0]).max(axis=1)
            bad = left > np.maximum(FLOW_TOL * size[on], 1e-3)
            out |= {rows[j][0] for j in np.flatnonzero(on)[bad]}
    return sorted(out)
