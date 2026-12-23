# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
How a system keeps delivering its products and its electricity while machines are out (issue 16, part 1).

``Dispatch.run`` follows one period of a system (``product_system.read_system``) hour by hour through given outages. It draws
no random number: ``product_reliability`` does.

* **No foresight of outages.** A linear plan over ``WINDOW`` hours is made again every ``STEP`` hours and at every
  outage change. It takes the present outages as lasting; weather and demand inside the window are taken as known.
* **Order of value.** Loads by priority; then the oldest missed product; then the stores. An hour goes before
  every later one, whatever the rank (``_hour_by_hour``), so no loss is placed while a store could still serve. The
  step per hour of a make-up is larger than the reward for a full store: otherwise the store fills first and the
  figure depends on the window.
* **Late delivery.** A missed amount can come in up to ``make_up_hours`` later, from production only: drawing on a
  product store costs more than a make-up earns. The deadlines inside the window are rows of the plan.
* **A reserve is kept for the whole window.** A store that leaks therefore stops a little above its lowest level.
* **Prices play no part.** Stores fill whenever they can, as in ``mc.py``. A plant run for cost can hold less.
* **One plan for one state.** Every solve starts cold, so its answer depends on its inputs alone, never on the draws
  before it. That is what lets a plan be used again.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np

from services.adequacy.product_system import (
    WINDOW,
    ProductTerms,
    ProductSystem,
    SystemRefusal,
    Store,
)

__all__ = [
    "STEP",
    "Account",
    "Dispatch",
]

#: Hours after which a plan is made again at the latest.
STEP = 24

# The plan's prices, per unit of value (``_values``): a load of the lowest rank is worth 100.
_LOSS, _MAKE_UP, _DRAW, _KEEP = 100.0, 1.0, 3.0, 0.2
#: How much more the first hour of the window counts than the one after its last.
_EARLY, _EARLY_MAKE_UP = 0.1, 0.5
#: How much more a make-up of the first product earns than one of the last. Without it, which product the spare
#: production makes up would be left to the solver. With both extras it still earns less than ``_DRAW`` and less than
#: an amount at its deadline.
_FIRST_MAKE_UP = 0.5
#: A higher rank outweighs whatever its supply could give the ranks below, by this factor.
_RANK = 3.0
#: How much an hour outweighs the later ones when it is served first (``_hour_by_hour``).
_NOW = 100.0
#: The solver's error per row and bound, and the slack an hour's result has while later hours are served. The slack is
#: far above the error: the errors of a whole window add up, and with no room for them the plan has no solution.
_EXACT, _HELD = 1e-9, 5e-7
#: Decimals of a level or an open amount that one plan hands to the next, in the plan's own units.
_DECIMALS = 6
_TOL = 1e-6
#: Plans kept for use again; past it the store of plans starts afresh.
MAX_PLANS = 100_000


@dataclass
class Account:
    """What one run delivered, per hour of the run. ``short``: not served in its hour, per load bus. ``made_up``: the
    part of that hour's shortage that came in later and in time. ``late``: the amount delivered late in the hour."""

    short: dict
    made_up: dict
    late: dict
    levels: np.ndarray = field(repr=False)


# ── the plan ──────────────────────────────────────────────────────────────


def _best_yield(system: ProductSystem, worth: np.ndarray) -> np.ndarray:
    """What one unit at each bus is worth at most, given ``worth`` where it is delivered: the best way through the
    links, their other inputs taken as free."""
    out = worth.copy()
    for _ in range(len(system.buses)):
        before = out.copy()
        for f in system.flows:
            gives = [(b, float(k.max())) for b, k in f.ports if k.max() > 0.0]
            for b, k in f.ports:
                takes = float((-k).max())
                if takes > 0.0:
                    got = sum(before[g] * x for g, x in gives if g != b)
                    out[b] = max(out[b], got / takes)
        if np.allclose(out, before, rtol=1e-12):
            break
    return out


def _burden(
    system: ProductSystem, worth: np.ndarray, bus: int, seen: frozenset = frozenset()
) -> float:
    """What one unit delivered at ``bus`` takes from the others at most, by any way that supplies it."""
    most = float(worth[bus])
    for f in system.flows:
        gives = max((float(np.max(k)) for b, k in f.ports if b == bus), default=0.0)
        takes = [
            (b, float(np.max(-np.asarray(k))))
            for b, k in f.ports
            if b != bus and np.min(k) < 0.0
        ]
        if gives > 0.0 and not any(b in seen for b, _ in takes):
            more = seen | {bus}
            total = sum(x * _burden(system, worth, b, more) for b, x in takes)
            most = max(most, total / gives)
    return most


def _values(system: ProductSystem) -> tuple[np.ndarray, dict]:
    """``(value, loss)``: the unit every bus is counted in, and what a missed unit costs at each load."""
    loss: dict[int, float] = {}
    worth = np.zeros(len(system.buses))
    value = None
    for group in reversed(system.ranks):
        price = 1.0 / max(float(system.demand[b].max()) for b in group)
        if value is not None:
            below = _best_yield(system, worth)
            price = max(price, *(_RANK * _burden(system, below, b) for b in group))
        for b in group:
            loss[b] = worth[b] = price
        value = _best_yield(system, worth) if value is None else value
    # A bus that cannot reach the lowest rank is counted by what it can reach.
    reach = _best_yield(system, worth)
    return np.where(value > 0.0, value, np.where(reach > 0.0, reach, 1.0)), loss


class _Model:
    """The plan over ``hours`` hours: one linear program whose bounds change from use to use."""

    def __init__(self, d: Dispatch, hours: int):
        import highspy
        import scipy.sparse as sp

        self.hours, nc = hours, d.columns
        rows, cols, vals, low, high = [], [], [], [], []

        def row(lo, hi, entries):
            for t, c, v in entries:
                rows.append(len(low))
                cols.append(t * nc + c)
                vals.append(v)
            low.append(lo)
            high.append(hi)
            return len(low) - 1

        self.balance = np.empty((hours, len(d.system.buses)), dtype=np.int32)
        self.level = np.empty(len(d.stores), dtype=np.int32)
        self.open = np.empty(len(d.products), dtype=np.int32)
        self.due = np.empty((len(d.products), hours), dtype=np.int32)
        self.limit = np.empty((len(d.products), hours), dtype=np.int32)
        for t in range(hours):
            for b in range(len(d.system.buses)):
                self.balance[t, b] = row(0.0, 0.0, [(t, c, k) for c, k in d.at_bus[b]])
            for i, s in enumerate(d.stores):
                gained = [
                    (t, s.level, 1.0),
                    (t, s.charge, -s.of.eff_in),
                    (t, s.draw, 1.0 / s.of.eff_out),
                ]
                if t:
                    row(0.0, 0.0, [*gained, (t - 1, s.level, -s.of.keeps)])
                else:
                    self.level[i] = row(0.0, 0.0, gained)
            for i, p in enumerate(d.products):
                left = [
                    (t, p.open, 1.0),
                    (t, p.short, -1.0),
                    (t, p.late, 1.0),
                    (t, p.gone, 1.0),
                ]
                if t:
                    row(0.0, 0.0, [*left, (t - 1, p.open, -1.0)])
                else:
                    self.open[i] = row(0.0, 0.0, left)
                self.due[i, t] = row(
                    0.0,
                    math.inf,
                    [(q, c, 1.0) for q in range(t + 1) for c in (p.late, p.gone)],
                )
                self.limit[i, t] = row(
                    -math.inf, math.inf, [(t, p.late, 1.0), (t, p.short, -1.0)]
                )
        shape = (len(low), hours * nc)
        matrix = sp.csc_matrix((vals, (rows, cols)), shape=shape)
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = shape[1], shape[0]
        self.costs = d.cost(hours)
        lp.col_cost_ = self.costs.ravel()
        lp.col_lower_, lp.col_upper_ = np.zeros(shape[1]), np.zeros(shape[1])
        lp.row_lower_, lp.row_upper_ = np.array(low), np.array(high)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
        lp.a_matrix_.start_, lp.a_matrix_.index_ = matrix.indptr, matrix.indices
        lp.a_matrix_.value_ = matrix.data
        self.solver = highspy.Highs()
        for key, value in (
            ("output_flag", False),
            ("threads", 1),
            ("random_seed", 0),
            ("primal_feasibility_tolerance", _EXACT),
            ("dual_feasibility_tolerance", _EXACT),
        ):
            self.solver.setOptionValue(key, value)
        self.solver.passModel(lp)
        self.optimal = highspy.HighsModelStatus.kOptimal
        self.all_columns = np.arange(shape[1], dtype=np.int32)
        self.all_rows = np.arange(shape[0], dtype=np.int32)
        self.low, self.high = np.array(low), np.array(high)

    def solve(self) -> np.ndarray:
        self.solver.run()
        if self.solver.getModelStatus() != self.optimal:
            # Going on from the last solution, HiGHS can end in an error of its own; a fresh start has none of it.
            self.solver.clearSolver()
            self.solver.run()
        if (status := self.solver.getModelStatus()) != self.optimal:
            raise RuntimeError(
                f"The product simulation found no plan for the next {self.hours} h ({status}). This is a fault in "
                "the program, not in the project."
            )
        return np.asarray(self.solver.getSolution().col_value).reshape(self.hours, -1)


@dataclass(frozen=True)
class _StoreColumns:
    of: Store
    charge: int
    draw: int
    level: int


@dataclass(frozen=True)
class _ProductColumns:
    name: str
    bus: int
    terms: ProductTerms
    short: int
    late: int
    open: int
    gone: int


class Dispatch:
    """``system`` planned over ``window`` hours, again every ``step`` hours and at every outage change."""

    def __init__(
        self,
        system: ProductSystem,
        *,
        window: int = WINDOW,
        step: int = STEP,
        early: float = _EARLY,
    ):
        if not 0 < step <= window:
            raise ValueError("a plan has to be made again within its own window")
        self.system, self.window, self.step, self.early = (
            system,
            int(window),
            int(step),
            float(early),
        )
        self.value, self.loss = _values(system)
        hours = system.year.max() + 1
        self.highs: list[np.ndarray] = []
        self.lows: list[np.ndarray] = []
        self.unit: list[float] = []  # value of one unit of the column
        self.at_bus: list[list] = [[] for _ in system.buses]
        self.cut: dict[str, list[int]] = {}  # columns a machine's outage holds at 0

        def column(bus, high, ports=(), low=0.0, machine=None) -> int:
            c, unit = len(self.highs), float(self.value[bus])
            self.highs.append(
                np.broadcast_to(np.asarray(high, dtype=float), hours) * unit
            )
            self.lows.append(
                np.broadcast_to(np.asarray(low, dtype=float), hours) * unit
            )
            self.unit.append(unit)
            for b, k in ports:
                k = (
                    np.broadcast_to(np.asarray(k, dtype=float), hours)
                    * float(self.value[b])
                    / unit
                )
                if np.ptp(k) > 0.0:
                    raise SystemRefusal(
                        f"The efficiency of “{machine.removeprefix('link:')}” changes over time, which the "
                        "product simulation cannot follow yet."
                    )
                self.at_bus[b].append((c, float(k[0])))
            if machine is not None:
                self.cut.setdefault(machine, []).append(c)
            return c

        for f in system.flows:
            column(f.ports[0][0], f.high, f.ports, f.low, f.machine)
        self.stores = [
            _StoreColumns(
                s,
                column(s.bus, s.power_in, [(s.bus, -1.0)], machine=s.machine),
                column(s.bus, s.power_out, [(s.bus, 1.0)], machine=s.machine),
                column(s.bus, s.size, low=s.floor),
            )
            for s in system.stores
        ]
        self.short = {
            b: column(b, system.demand[b], [(b, 1.0)])
            for group in system.ranks
            for b in group
        }
        self.products = [
            _ProductColumns(
                name,
                b,
                t,
                self.short[b],
                column(b, math.inf if t.make_up_hours else 0.0, [(b, -1.0)]),
                column(b, math.inf),
                column(b, math.inf),
            )
            for name, (b, t) in system.products.items()
        ]
        for b in range(len(system.buses)):
            column(b, math.inf, [(b, -1.0)])  # surplus goes unused
        self.columns = len(self.highs)
        self.upper, self.lower = np.array(self.highs), np.array(self.lows)
        self.demand = np.zeros((len(system.buses), hours))
        for b, mw in system.demand.items():
            self.demand[b] = mw * self.value[b]
        self.models: dict[int, _Model] = {}
        self.plans: dict = {}
        self.solves = 0

    def cost(self, hours: int) -> np.ndarray:
        """What each column costs per unit of value, hour by hour of the window."""
        cost = np.zeros((hours, self.columns))
        sooner = 1.0 - np.arange(hours) / hours
        for b, c in self.short.items():
            cost[:, c] = (
                _LOSS * self.loss[b] / self.value[b] * (1.0 + self.early * sooner)
            )
        for k, p in enumerate(self.products):  # in the order in which they are served
            order = 1.0 + _FIRST_MAKE_UP * (1.0 - k / len(self.products))
            cost[:, p.late] = -_MAKE_UP * order * (1.0 + _EARLY_MAKE_UP * sooner)
            cost[:, p.gone] = 2.0 * _MAKE_UP
        for s in self.stores:
            cost[:, s.level] = -_KEEP / hours
            if not s.of.battery:
                cost[:, s.draw] = _DRAW
        return cost

    def _plan(
        self, idx, down: tuple, levels: tuple, still: tuple, due: tuple
    ) -> np.ndarray:
        """The next hours (up to ``step``) from this state, in units of value."""
        key = (idx.tobytes(), down, levels, still, due)
        if (known := self.plans.get(key)) is not None:
            return known
        if idx.size not in self.models:
            self.models[idx.size] = _Model(self, idx.size)
        m = self.models[idx.size]
        m.solver.clearSolver()
        high, low = self.upper[:, idx].T.copy(), self.lower[:, idx].T.copy()
        for name in down:
            high[:, self.cut[name]] = low[:, self.cut[name]] = 0.0
        # A failed store keeps its content; one below its floor after a refill rule changed may climb back.
        for s, level in zip(self.stores, levels):
            low[:, s.level] = np.minimum(
                low[:, s.level], level * s.of.keeps ** np.arange(1, idx.size + 1)
            )
            high[:, s.level] = np.maximum(high[:, s.level], low[:, s.level])
        m.solver.changeColsBounds(
            m.all_columns.size, m.all_columns, low.ravel(), high.ravel()
        )
        at, to = m.low.copy(), m.high.copy()
        at[m.balance] = to[m.balance] = self.demand[:, idx].T
        for i, s in enumerate(self.stores):
            at[m.level[i]] = to[m.level[i]] = levels[i] * s.of.keeps
        for i, p in enumerate(self.products):
            at[m.open[i]] = to[m.open[i]] = still[i]
            if due[i]:
                at[m.due[i]] = due[i]
            if p.terms.delivery_limit is not None:
                to[m.limit[i]] = (
                    p.terms.delivery_limit * self.value[p.bus] - self.demand[p.bus, idx]
                )
        m.solver.changeRowsBounds(m.all_rows.size, m.all_rows, at, to)
        plan = self._hour_by_hour(m, m.solve())[: self.step].copy()
        self.solves += 1
        if len(self.plans) >= MAX_PLANS:
            self.plans.clear()
        self.plans[key] = plan
        return plan

    def _hour_by_hour(self, m: _Model, plan: np.ndarray) -> np.ndarray:
        """``plan``, or the one that serves each hour before any later one.

        One set of prices can hold product back from its contract now, to turn it into electricity for a later hour.
        How much then depends on the window. So where an hour has a loss while a store still holds something, that hour
        is served as far as it can be, with the losses of the hours before it held, and so on up to the next plan."""
        shorts = np.array(list(self.short.values()), dtype=np.int32)
        levels = [s.level for s in self.stores]
        if not levels or shorts.size < 2:
            return plan
        for t in range(min(self.step, m.hours)):
            if plan[t, shorts].max() <= _TOL or plan[t, levels].max() <= _TOL:
                continue
            before = (np.arange(t)[:, None] * self.columns + shorts).ravel()
            held = np.maximum(plan[:t, shorts], 0.0) + _HELD
            m.solver.changeColsBounds(
                t * shorts.size, before, np.zeros(before.size), held.ravel()
            )
            now = t * self.columns + shorts
            m.solver.changeColsCost(now.size, now, m.costs[t, shorts] * _NOW)
            plan = m.solve()
            m.solver.changeColsCost(now.size, now, m.costs[t, shorts])
        return plan

    def run(
        self, down: Mapping[str, np.ndarray], hours: np.ndarray, *, full: float = 1.0
    ) -> Account:
        """Follow ``hours`` (indices of modelled hours, in order). ``down``: ``{machine: (len(hours),) bool}``, True
        while it is out. ``full``: how full the stores start."""
        n_h, w = hours.size, self.window
        out = {m: np.asarray(x, dtype=bool) for m, x in down.items()}
        for name, x in out.items():
            if x.shape != (n_h,):
                raise ValueError(
                    f"the outages of {name} have {x.size} hours, expected {n_h}"
                )
        # Past the end the last hours are followed by the year's own next ones, so the last plan is a whole one.
        ahead = np.concatenate([hours, np.resize(self.system.year, w)])
        changes = {0, n_h, *range(0, n_h, self.step)}
        for x in out.values():
            changes |= set((np.flatnonzero(x[1:] != x[:-1]) + 1).tolist())
        cuts = sorted(changes)

        short = {b: np.zeros(n_h) for b in self.short}
        late = [np.zeros(n_h) for _ in self.products]
        made_up = [np.zeros(n_h) for _ in self.products]
        queues: list[deque] = [
            deque() for _ in self.products
        ]  # [hour missed, amount still open]
        track = np.zeros((n_h, len(self.stores)))
        levels = tuple(
            _down(float(self.upper[s.level, hours[0]]) * full) for s in self.stores
        )
        for t, z in zip(cuts, cuts[1:]):
            still = tuple(round(sum(a for _, a in q), _DECIMALS) for q in queues)
            due = tuple(
                self._due(p, q, t, s) for p, q, s in zip(self.products, queues, still)
            )
            failed = tuple(m for m, x in out.items() if x[t])
            plan = self._plan(ahead[t : t + w], failed, levels, still, due)[: z - t]
            for b, c in self.short.items():
                short[b][t:z] = plan[:, c]
            for p, q, came, made in zip(self.products, queues, late, made_up):
                came[t:z] = self._settle(p, q, plan, t, made)
            track[t:z] = plan[:, [s.level for s in self.stores]]
            levels = tuple(
                _down(
                    min(
                        max(float(plan[-1, s.level]), 0.0),
                        float(self.upper[s.level].max()),
                    )
                )
                for s in self.stores
            )
        names = {b: self.system.buses[b] for b in self.short}
        unit = {p.name: self.value[p.bus] for p in self.products}
        kept = {
            names[b]: np.where(x > _TOL, x, 0.0) / self.value[b]
            for b, x in short.items()
        }
        return Account(
            kept,
            {p.name: x / unit[p.name] for p, x in zip(self.products, made_up)},
            {p.name: x / unit[p.name] for p, x in zip(self.products, late)},
            track / np.array([self.unit[s.level] for s in self.stores])
            if self.stores
            else track,
        )

    def _due(self, p, queue: deque, t: int, still: float) -> tuple:
        """Per hour of the window, how much of the open amount has met its deadline by its end; () when none does."""
        last = t + self.window
        if not queue or queue[0][0] + p.terms.make_up_hours >= last:
            return ()
        by = np.zeros(self.window)
        for missed, amount in queue:
            if (end := missed + p.terms.make_up_hours) >= last:
                break
            by[max(0, end - t) :] += amount
        return tuple(
            np.minimum(np.floor(by * 10**_DECIMALS) / 10**_DECIMALS, still).tolist()
        )

    def _settle(
        self, p, queue: deque, plan: np.ndarray, t: int, made_up: np.ndarray
    ) -> np.ndarray:
        """Book the plan's late deliveries on the oldest open amounts, hour by hour; what each hour really took."""
        came = np.zeros(len(plan))
        for k, (missed, late) in enumerate(plan[:, [p.short, p.late]]):
            if missed > _TOL:
                queue.append([t + k, float(missed)])
            left = float(late)
            while left > 0.0 and queue:
                hour, amount = queue[0]
                part = min(amount, left)
                made_up[hour] += part
                came[k] += part
                left -= part
                if amount - part <= _TOL:
                    queue.popleft()
                else:
                    queue[0][1] = amount - part
            while queue and queue[0][0] + p.terms.make_up_hours <= t + k:
                queue.popleft()
        return came


def _down(x: float) -> float:
    """Never up: a level above its store's size leaves the next plan without a solution."""
    return math.floor(x * 10**_DECIMALS) / 10**_DECIMALS
