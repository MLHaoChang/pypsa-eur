# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
How a system keeps delivering its products and its electricity while machines are out (issue 16, part 1).

``Dispatch.run`` follows one period of a system (``product_system.read_system``) hour by hour through outages
that its caller gives it.

* **No foresight of outages.** A linear plan over ``WINDOW`` hours is made again every ``STEP`` hours and at every
  outage change. It takes the present outages as lasting; weather and demand inside the window are taken as known.
* **Order of serving**, decided in steps (``_in_steps``): each keeps what the one before has reached, so no price has to
  weigh one against the other. First the losses: an hour before every later one, and in an hour the loads by rank, so
  no loss is placed while a store could still serve. Then as little as possible from the product stores that are
  held back (``Dispatch.reserves``); then the amounts at their deadline; then the other missed amounts, in the order of serving and early; then full stores.
* **Units that are off or above a minimum load** (``product_units``) run in the hours that lose least over the whole
  window, rank by rank, with the fewest trips first (``_choose``). The steps above then serve in these hours.
* **Late delivery.** A missed amount can come in up to ``make_up_hours`` later, from production only: a product store
  with no later one gives no more than the losses ask for. The deadlines inside the window are rows of the plan.
* **The store nearest to the delivery fills first.** Where product stores stand one behind the other, the content of
  an earlier one moves on to the later one (``_steps_to_the_last``), and it may become a late delivery on the way:
  only a store with no later one is held at what the losses ask for. A later store that can fail itself is filled
  first all the same: a simplification, and its own outages stay in the draws.
* **A reserve is kept for the whole window.** A store that leaks therefore stops a little above its lowest level.
* **Prices play no part.** Stores fill whenever they can, as in ``mc.py``. A plant run for cost can hold less.
* **One plan for one state.** Every plan starts cold, so it depends on its inputs alone, never on the draws
  before it. That is what lets a plan be used again.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import partial

import numpy as np

from services.adequacy.product_system import (
    WINDOW,
    ProductTerms,
    ProductSystem,
    SystemRefusal,
    Store,
)
from services.adequacy.product_units import State, Units

# Every module that solves loads it: it sets HiGHS for whole-number decisions (E1-39). It doesn't reach the solver used
# here, and its own switch logs a line for every solve, so ``solve_whole`` sets the same option itself.
from services.solver import whole_numbers  # noqa: F401

__all__ = [
    "STEP",
    "Account",
    "Dispatch",
    "NotDecided",
    "one_thread",
]

#: Hours after which a plan is made again at the latest.
STEP = 24

# The prices of the first and the last step, per unit of value. The first one's plan is final when nothing is missed
# and nothing is open; else the steps decide, and these prices only fill the stores.
_LOSS, _GONE, _MAKE_UP, _DRAW, _KEEP = 100.0, 2.0, 1.0, 3.0, 0.2
#: How much less a full store is worth for every store that its content can still move on to. The last one is worth
#: what a battery is, so no battery pays for a product store. Small against a difference in yield between two machines
#: side by side: at 10 % a plan put ore through the worse of two mills only to have it nearer.
_NEARER = 0.01
#: How much more the first hour of the window counts than the one after its last.
_EARLY, _EARLY_MAKE_UP = 0.1, 0.5
#: The smallest load is one unit of value, unless the largest is more than this many times as large.
_SPREAD = 1e4
#: The solver's error per row and bound, and the slack an hour's result has while later hours are served. The slack is
#: far above the error: the errors of a whole window add up, and with no room for them the plan has no solution.
#: A step can pass the slack of the ones before it on to later hours: seen on random sites up to 0.5 % of a day's loss.
#: The ranks are kept exactly for loads up to 1e5 times apart; a load 1e7 times smaller can take some of the slack.
_EXACT, _HELD = 1e-9, 5e-7
#: The solver's error in whole states where it wrongly finds no plan at ``_EXACT``. Still well below the slack.
_LESS_EXACT = 1e-7
#: Decimals of a level or an open amount that one plan hands to the next, in the plan's own units.
_DECIMALS = 6
#: The most a unit's limits give way to that rounding, as a share of its size.
_MOST_DUST = 1e-4
#: HiGHS' simplex strategies, and what is tried in turn when it finds no plan: option, value, usual value.
_DUAL, _PRIMAL = 1, 4
_OTHER_WAYS = (
    ("presolve", "off", "choose"),
    ("simplex_strategy", _PRIMAL, _DUAL),
    ("solver", "ipm", "choose"),
)
_TOL = 1e-6
#: The first and the last step's price of a start and of a stop within a unit's minimum running time, and the worth of
#: an hour on. The last one settles what is open else: a unit at half load may be on in full or in part.
_START, _TRIP, _ON = 0.01, 2.0 * _LOSS, 1e-4
#: How near the best plan the solver comes with whole on/off states: for the losses, and for all that follows them.
_GAP_LOSS, _GAP = 1e-7, 1e-3
#: Branches the solver may try for one such plan. A number of branches, not a time: the figures don't depend on the
#: computer.
MOST_NODES = 20_000
#: The same for a first try, and for the last step, which only looks for the best use of stores and late deliveries.
FEW_NODES = 500
#: HiGHS' mark of a solution that keeps to every limit.
_FEASIBLE = 2
#: Memory for plans kept for use again, in bytes; past it the store of plans starts afresh. Every core has its own.
PLAN_MEMORY = 100_000_000
#: What a plan's key and its place take, besides the plan itself.
_KEY_BYTES = 2_500


@dataclass
class Account:
    """What one run delivered, per hour of the run. ``short``: not served in its hour, per load bus. ``made_up``: the
    part of that hour's shortage that came in later and in time. ``late``: the amount delivered late in the hour."""

    short: dict
    made_up: dict
    late: dict
    levels: np.ndarray = field(repr=False)
    loads: dict = field(repr=False)  # MW each unit with a minimum load or a ramp took
    held_back: dict = field(repr=False)  # per unit the hours of ``Dispatch._held_back``


# ── the plan ──────────────────────────────────────────────────────────────


def one_thread() -> None:
    """Starts HiGHS with one thread in a process where nothing else solves: more of them would only wait."""
    import highspy

    solver = highspy.Highs()
    solver.setOptionValue("output_flag", False)
    solver.setOptionValue("threads", 1)
    solver.addVar(0.0, 1.0)
    solver.run()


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


def _unit_values(system: ProductSystem) -> np.ndarray:
    """What a unit at each bus can give the load of the lowest rank that it reaches, whose largest hour counts 1."""
    value = np.zeros(len(system.buses))
    for group in reversed(system.ranks):
        worth = np.zeros(value.size)
        for b in group:
            worth[b] = 1.0 / float(system.demand[b].max())
        value = np.where(value > 0.0, value, _best_yield(system, worth))
    value[value <= 0.0] = 1.0
    sizes = [float(mw.max()) * value[b] for b, mw in system.demand.items()]
    return value / min(1.0, max(min(sizes), max(sizes) / _SPREAD))


def _reached(system: ProductSystem, start: int, without: int | None = None) -> set:
    """The buses that content at ``start`` can get to through the links, none of them by way of ``without``. A link
    leads only the ways it can run: back as well if it runs both ways."""
    ways = set()
    for f in system.flows:
        for way, runs in ((1.0, f.high.max() > 0.0), (-1.0, f.low.min() < 0.0)):
            if runs:
                takes = [b for b, k in f.ports if (way * k).max() < 0.0]
                gives = [b for b, k in f.ports if (way * k).max() > 0.0]
                ways |= {(a, b) for a in takes for b in gives}
    found, new = {start}, [start]
    while new:
        here = new.pop()
        for a, b in ways:
            if a == here and b != without and b not in found:
                found.add(b)
                new.append(b)
    return found


def _steps_to_the_last(system: ProductSystem) -> list[int]:
    """Per store, how many product stores its content can still move on to. A later one takes over when it stands on
    every way from the earlier one to a load and keeps its content as well: then nothing speaks for holding the content
    back, as what is further on is delivered with fewer machines running. Batteries are left out: electricity serves
    other things too."""
    loads = system.demand.keys()
    reached = [_reached(system, s.bus) for s in system.stores]
    later = {
        i: [
            j
            for j, t in enumerate(system.stores)
            if not (s.battery or t.battery)
            and t.bus in reached[i]
            and s.bus not in reached[j]
            and t.keeps >= s.keeps
            and reached[j] & loads
            and not _reached(system, s.bus, without=t.bus) & loads
        ]
        for i, s in enumerate(system.stores)
    }

    known: dict = {}

    def steps(i: int) -> int:
        if i not in known:
            known[i] = max((1 + steps(j) for j in later[i]), default=0)
        return known[i]

    return [steps(i) for i in later]


class NotDecided(RuntimeError):
    """No plan was proven to be the best one. What was simulated so far says nothing about the period."""


class _NoPlan(RuntimeError):
    """The solver found none in any way. As every plan has a solution, this is its error or ours."""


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
        self.units = d.units.rows(row, hours)
        self.totals = [
            row(
                -math.inf,
                math.inf,
                [
                    (t, c, k[t - hours, i])
                    for t in range(hours)
                    for i, c in enumerate(cs)
                ],
            )
            for cs, k in d.order
        ]
        # What a step has reached, so that the next ones keep it: free until then.
        draws = d.reserves
        self.drawn = row(
            -math.inf, math.inf, [(t, c, 1.0) for t in range(hours) for c in draws]
        )
        self.gone = [
            row(-math.inf, math.inf, [(t, p.gone, 1.0) for t in range(hours)])
            for p in d.products
        ]
        early = 1.0 + _EARLY_MAKE_UP * (1.0 - np.arange(hours) / hours)
        self.late = [
            row(-math.inf, math.inf, [(t, p.late, early[t]) for t in range(hours)])
            for p in d.products
        ]
        shape = (len(low), hours * nc)
        matrix = sp.csc_matrix((vals, (rows, cols)), shape=shape)
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = shape[1], shape[0]
        self.largest = max([1.0, *(u.size for u in d.units.of)])
        self.costs = d.cost(hours)
        self.steps = []
        for columns, k in d.order:
            self.steps.append(np.zeros_like(self.costs))
            self.steps[-1][:, columns] = k[-hours:]
        lp.col_cost_ = self.costs.ravel().copy()
        lp.col_lower_, lp.col_upper_ = np.zeros(shape[1]), np.zeros(shape[1])
        lp.row_lower_, lp.row_upper_ = np.array(low), np.array(high)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
        lp.a_matrix_.start_, lp.a_matrix_.index_ = matrix.indptr, matrix.indices
        lp.a_matrix_.value_ = matrix.data
        self.solver = highspy.Highs()
        for key, value in (
            ("output_flag", False),
            # Not "threads": HiGHS refuses a number that differs from the one of an earlier solve in the same thread of
            # the app, and gives no answer then. One after the other, the figures don't depend on that number.
            ("parallel", "off"),
            ("random_seed", 0),
            ("primal_feasibility_tolerance", _EXACT),
            ("dual_feasibility_tolerance", _EXACT),
            ("mip_feasibility_tolerance", _EXACT),
            ("mip_rel_gap", 0.0),
        ):
            self.solver.setOptionValue(key, value)
        self.solver.passModel(lp)
        self.optimal = highspy.HighsModelStatus.kOptimal
        # The answers that can be true of a plan with whole states: the best one, or no more branches.
        self.answers = self.optimal, highspy.HighsModelStatus.kSolutionLimit
        self.all_columns = np.arange(shape[1], dtype=np.int32)
        self.all_rows = np.arange(shape[0], dtype=np.int32)
        self.low, self.high = np.array(low), np.array(high)
        self.on = (np.arange(hours)[:, None] * nc + d.units.on).ravel().astype(np.int32)

    def begin(self, low, high, at, to) -> None:
        """Bounds of the columns (``low``, ``high``) and rows (``at``, ``to``) before the first step."""
        self.begins = low, high, at, to
        self.solver.clearSolver()
        self.solver.changeColsBounds(
            self.all_columns.size, self.all_columns, low.ravel(), high.ravel()
        )
        self.solver.changeRowsBounds(self.all_rows.size, self.all_rows, at, to)

    def solve_whole(self, costs: np.ndarray, gap: float, *, settled: bool = False):
        """The best plan for ``costs``, within ``gap``, with every unit either on or off in every hour. ``settled``: the
        losses are held already, so the best plan after ``FEW_NODES`` branches will do; None when there is none."""
        from highspy import HighsVarType

        def states(kind) -> None:
            kinds = np.full(self.on.size, int(kind), dtype=np.uint8)
            self.solver.changeColsIntegrality(self.on.size, self.on, kinds)

        states(HighsVarType.kInteger)
        self.solver.clearSolver()
        self.solver.setOptionValue("mip_abs_gap", gap)
        self.solver.changeColsCost(
            self.all_columns.size, self.all_columns, costs.ravel()
        )
        self.solver.setOptionValue("simplex_strategy", _DUAL)
        # With presolve HiGHS 1.14 can give a wrong optimum (E1-39), or crash.
        self.solver.setOptionValue("presolve", "off")
        nodes = FEW_NODES if settled else MOST_NODES
        self.solver.setOptionValue("mip_max_nodes", nodes)
        # There is always a plan, the one of the step before, and none is without limit. "Infeasible" and "unbounded"
        # are rounding errors of the solver: once more, less exact.
        for exact in (_EXACT, _LESS_EXACT):
            self.solver.clearSolver()
            self.solver.setOptionValue("mip_feasibility_tolerance", exact)
            self.solver.run()
            if self.solver.getModelStatus() in self.answers:
                break
        self.solver.setOptionValue("mip_feasibility_tolerance", _EXACT)
        self.solver.setOptionValue("presolve", "choose")
        status = self.solver.getModelStatus()
        plan = np.array(self.solver.getSolution().col_value)
        found = self.solver.getInfo().primal_solution_status == _FEASIBLE
        states(HighsVarType.kContinuous)
        self.solver.clearSolver()
        if settled and status != self.optimal:
            return plan.reshape(self.hours, -1) if found else None
        if status != self.optimal:
            raise NotDecided(
                f"The product simulation could not settle when its units run in the next {self.hours} h ({status})."
            )
        return plan.reshape(self.hours, -1)

    def fix(self, on: np.ndarray) -> None:
        """The units run in the hours ``on`` from here on."""
        on = on.ravel()
        self.solver.changeColsBounds(on.size, self.on, on, on)

    def solve(self, costs: np.ndarray, *, cold: bool = False) -> np.ndarray:
        """The best plan for ``costs``. After the first one (``cold``) the last plan still keeps to all limits, so the
        solver goes on from it."""
        self.solver.changeColsCost(
            self.all_columns.size, self.all_columns, costs.ravel()
        )
        self.solver.setOptionValue("simplex_strategy", _DUAL if cold else _PRIMAL)
        self.solver.run()
        for key, value, usual in _OTHER_WAYS:
            if self.solver.getModelStatus() == self.optimal:
                break
            # HiGHS can give up on a plan that exists. Then it starts afresh in another way.
            self.solver.clearSolver()
            self.solver.setOptionValue(key, value)
            self.solver.run()
            self.solver.setOptionValue(key, usual)
        if (status := self.solver.getModelStatus()) != self.optimal:
            raise _NoPlan(
                f"The product simulation found no plan for the next {self.hours} h ({status}). This is a fault in "
                "the program, not in the project."
            )
        return np.asarray(self.solver.getSolution().col_value).reshape(self.hours, -1)

    def keep(self, row: int, terms: np.ndarray, plan: np.ndarray, most: bool) -> None:
        """Later steps keep the sum over ``terms`` that ``plan`` has in ``row``, at ``most`` or at least."""
        reached = float((terms * plan).sum())
        # The solver's error in a state counts as often as the largest factor that a state has.
        slack = _HELD * max(self.largest, float(terms.max())) + _EXACT * abs(reached)
        low, high = (
            (-math.inf, reached + slack) if most else (reached - slack, math.inf)
        )
        self.solver.changeRowBounds(row, low, high)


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
    """``system`` planned over ``window`` hours, again every ``step`` hours and at every outage change.
    ``fewest_trips``: False puts the least loss before the fewest trips, to show what that order costs."""

    def __init__(
        self,
        system: ProductSystem,
        *,
        window: int = WINDOW,
        step: int = STEP,
        early: float = _EARLY,
        fewest_trips: bool = True,
    ):
        if not 0 < step <= window:
            raise ValueError("a plan has to be made again within its own window")
        self.system, self.window, self.step, self.early = (
            system,
            int(window),
            int(step),
            float(early),
        )
        self.value = _unit_values(system)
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

        run_on_off = []
        for f in system.flows:
            c = column(f.ports[0][0], f.high, f.ports, f.low, f.machine)
            if f.unit is not None:
                run_on_off.append((f, c, self.unit[c], self._dust(f, self.unit[c])))
        self.stores = [
            _StoreColumns(
                s,
                column(s.bus, s.power_in, [(s.bus, -1.0)], machine=s.machine),
                column(s.bus, s.power_out, [(s.bus, 1.0)], machine=s.machine),
                column(s.bus, s.size, low=s.floor),
            )
            for s in system.stores
        ]
        steps = _steps_to_the_last(system)
        # The draws that only the losses may ask for. A store whose content moves on to a later one is none of them.
        self.reserves = [
            s.draw for s, k in zip(self.stores, steps) if not s.of.battery and not k
        ]
        self.worth = [1.0 - _NEARER * k for k in steps]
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
        self.units = Units(system, run_on_off, len(self.highs))
        self.columns = self.units.columns
        states = np.ones((self.columns - len(self.highs), hours))
        self.highs += list(states)
        self.lows += list(0.0 * states)
        self.unit += [1.0] * len(states)
        self.upper, self.lower = np.array(self.highs), np.array(self.lows)
        self.demand = np.zeros((len(system.buses), hours))
        for b, mw in system.demand.items():
            self.demand[b] = mw * self.value[b]
        self.models: dict[int, _Model] = {}
        self.plans: dict = {}
        self.solves = 0
        self.most_plans = PLAN_MEMORY // (8 * self.step * self.columns + _KEY_BYTES)
        # What decides when units run, in the order of serving: a unit's trips go before the losses of its load. Each
        # step: ``(columns, what one costs, hour by hour of the window)``.
        self.order = []
        for i in range(len(system.ranks) + 1):
            units = [u for u in self.units.of if u.rank == i]
            losses = [self.short[b] for group in system.ranks[i : i + 1] for b in group]
            steps = [
                ([u.trip for u in units], np.ones((self.window, len(units)))),
                (
                    losses + [u.stop for u in units],
                    np.hstack(
                        [np.ones((self.window, len(losses)))]
                        + [self._after(u)[:, None] for u in units]
                    ),
                ),
            ]
            self.order += [x for x in steps[:: 1 if fewest_trips else -1] if x[0]]

    def _dust(self, flow, unit: float) -> float:
        """How far a unit may fall below its minimum load or its ramp, in the plan's units. Levels are rounded down from
        plan to plan: a unit that a store feeds to its last drop would else miss its limit, and trip, by the rounding
        alone. Its scarcest input decides how much power a rounded level takes; never above ``_MOST_DUST`` of its size."""
        takes = [
            float((-k).max()) * float(self.value[b]) / unit
            for b, k in flow.ports
            if k.max() < 0.0
        ]
        rounded = (1 + len(self.system.stores)) * 10.0**-_DECIMALS
        return min(rounded / min(takes), _MOST_DUST * flow.unit.size * unit)

    def _after(self, unit) -> np.ndarray:
        """What a stop in each hour of the window costs past its end: the hours its restart still takes then, at the
        contract, or at what the unit gives at most. Else a trip in the last hour would look almost free (GK A2)."""
        hours = np.arange(self.window) + unit.of.least_off - self.window
        if unit.rank == len(self.system.ranks):
            return np.zeros(self.window)
        loads = list(self.system.ranks[unit.rank])
        worth = np.zeros(len(self.system.buses))
        worth[loads] = self.value[loads]
        gain = _best_yield(self.system, worth)
        (flow,) = (f for f in self.system.flows if f.unit is unit.of)
        gives = sum(gain[b] * float(k.max()) for b, k in flow.ports if k.max() > 0.0)
        need = float(self.demand[loads].sum(axis=0).max())
        return np.maximum(hours, 0.0) * min(gives * unit.of.size, need)

    def cost(self, hours: int) -> np.ndarray:
        """What each column costs per unit of value in the first and the last step, hour by hour of the window."""
        cost = np.zeros((hours, self.columns))
        sooner = 1.0 - np.arange(hours) / hours
        for c in self.short.values():
            cost[:, c] = _LOSS * (1.0 + self.early * sooner)
        for p in self.products:
            cost[:, p.late] = -_MAKE_UP * (1.0 + _EARLY_MAKE_UP * sooner)
            cost[:, p.gone] = _GONE
        for s, worth in zip(self.stores, self.worth):
            cost[:, s.level] = -_KEEP / hours * worth
        cost[:, self.reserves] = _DRAW
        for u in self.units.of:
            cost[:, u.start], cost[:, u.on] = _START, -_ON
            cost[:, u.trip] = _TRIP
        return cost

    def _plan(
        self,
        idx,
        down: tuple,
        levels: tuple,
        still: tuple,
        due: tuple,
        states: tuple = (),
    ) -> tuple:
        """``(plan, runs, held back)`` from this state: the next hours (up to ``step``) in units of value; whether
        each unit runs, for the whole window; and ``_held_back`` for the next hours."""
        states = tuple(replace(s, waits=False, back=None) for s in states)
        key = (idx.tobytes(), down, levels, still, due, states)
        if (known := self.plans.get(key)) is not None:
            return known
        if idx.size not in self.models:
            self.models[idx.size] = _Model(self, idx.size)
        m = self.models[idx.size]
        high, low = self.upper[:, idx].T.copy(), self.lower[:, idx].T.copy()
        for name in down:
            high[:, self.cut[name]] = low[:, self.cut[name]] = 0.0
        for s, level in zip(self.stores, levels):
            low[:, s.level], high[:, s.level] = _reachable(
                level,
                s.of.keeps,
                high[:, s.draw] / s.of.eff_out,
                low[:, s.level],
                high[:, s.level],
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
        self.units.enter(states, m.units, high, at, to)
        m.begin(low, high, at, to)
        try:
            whole = self._in_steps(m, any(still))
        except _NoPlan as fault:
            if not self.units.of:
                raise
            raise NotDecided(
                str(fault)
            ) from fault  # one period without a figure, not a study without a result
        runs = self.units.runs(whole)
        held_back = self._held_back(m, whole, runs, states)
        plan = whole[: self.step].copy(), runs, held_back[: self.step]
        self.solves += 1
        if len(self.plans) >= self.most_plans:
            self.plans.clear()
        self.plans[key] = plan
        return plan

    def _held_back(self, m: _Model, plan, runs: np.ndarray, states) -> np.ndarray:
        """``(hours, units)``: where a unit is not started, though its load goes short, because it would have to stop
        again too early: it could run at its minimum load in a plan in which a trip costs nothing (GK A2)."""
        held = np.zeros_like(runs)
        short = np.zeros_like(runs)
        for k, u in enumerate(self.units.of):
            if u.of.least_on > 1 and u.rank < len(self.system.ranks):
                loads = [self.short[b] for b in self.system.ranks[u.rank]]
                short[:, k] = plan[:, loads].max(axis=1) > _TOL
        if short.any() and (short := short & self.units.could_run(runs, states)).any():
            m.begin(*m.begins)
            costs = m.costs.copy()
            costs[:, self.units.trip] = 0.0
            on = m.solve(costs, cold=True)[:, self.units.on]
            held = short & (on > 1.0 - _TOL)
        return held

    def _in_steps(self, m: _Model, is_open: bool) -> np.ndarray:
        """The plan that serves in the order of the module's text. ``is_open``: a missed amount can still come in."""
        if self.units.of:
            on, plan = self._choose(m)
            m.begin(*m.begins)
            m.fix(on)
            # An hour goes before every later one only as far as the whole window doesn't lose more by it. What these
            # hours lose is found anew: the solver's "on" is whole up to its error only.
            held = np.zeros_like(m.costs)
            exact = np.array_equal(plan[:, self.units.on], on)
            begun = False
            for row, x in zip(m.totals, m.steps):
                if not exact or float((x * plan).sum()) > _TOL:
                    plan, begun = m.solve(x + held, cold=not begun), True
                m.keep(row, x, plan, most=True)
                held += _LOSS * np.minimum(x, 1.0)
        plan = m.solve(m.costs, cold=True)
        shorts = np.array(list(self.short.values()), dtype=np.int32)
        misses = plan[:, shorts].max() > _TOL
        if not misses and not is_open:
            return plan  # nothing to weigh up

        # What the steps so far have reached has a price in the later ones: they are not to use up its slack.
        kept = np.zeros_like(m.costs)

        def terms(columns, hours=slice(None), factor=1.0) -> np.ndarray:
            x = np.zeros_like(m.costs)
            x[hours, columns] = factor
            return x

        def hold(t, columns) -> None:
            """Later steps miss no more than this plan does in the hours ``t``."""
            t = np.atleast_1d(t)
            at = (t[:, None] * self.columns + columns).ravel().astype(np.int32)
            reached = np.maximum(plan[t][:, columns], 0.0).ravel()
            most = reached + _HELD + _EXACT * reached
            m.solver.changeColsBounds(at.size, at, np.zeros(at.size), most)
            kept[t[:, None], columns] = _LOSS

        if misses:
            loss = np.zeros_like(m.costs)
            loss[:, shorts] = m.costs[:, shorts] / _LOSS
            plan = m.solve(loss)
            for t in range(min(self.step, m.hours)):
                for group in self.system.ranks:
                    columns = np.array([self.short[b] for b in group], dtype=np.int32)
                    if plan[t, columns].max() > _TOL:
                        plan = m.solve(terms(columns, t) + kept)
                    hold(t, columns)
            if m.hours > self.step:
                loss[: self.step] = 0.0
                plan = m.solve(loss + kept)
                hold(np.arange(self.step, m.hours), shorts)
        else:
            hold(np.arange(m.hours), shorts)
        late = [p for p in self.products if p.terms.make_up_hours]
        if late:
            draws = self.reserves
            if draws:
                x = terms(draws)
                m.keep(m.drawn, x, m.solve(x + kept), most=True)
                kept += _DRAW * x
            for p in late:
                x = terms(p.gone)
                m.keep(m.gone[self.products.index(p)], x, m.solve(x + kept), most=True)
                kept += _DRAW * x
            sooner = 1.0 - np.arange(m.hours) / m.hours
            for p in late:
                x = terms(p.late, factor=1.0 + _EARLY_MAKE_UP * sooner)
                m.keep(m.late[self.products.index(p)], x, m.solve(kept - x), most=False)
                kept -= _DRAW * x
        return m.solve(m.costs + kept)

    def _choose(self, m: _Model) -> tuple:
        """``(on, plan)``, when each unit runs in the window: rank by rank the fewest trips, then the least loss over
        the whole window. An hour alone can't decide it: to spare a small loss now, it would empty a store that keeps a
        unit at its minimum load, and lose a whole restart after.

        First with units that may also be on in part. If none of them is, that is the best choice. Else what each step
        has reached is a bound for the one with whole states: a step is solved again only where the plan is worse. From
        the first step on that ends worse, the bounds are found anew, as they hold for the same steps before (GK A2)."""
        bounds: list[float] = []
        try:
            plan = self._totals(m, bounds, whole=False)
            on = plan[:, self.units.on]
            if np.abs(on - on.round()).max() <= _TOL:
                return on.round(), plan
        except _NoPlan:
            pass  # the bounds not found here are found below
        m.begin(*m.begins)
        plan = self._totals(m, bounds, whole=True)
        return plan[:, self.units.on].round(), plan

    def _totals(self, m: _Model, bounds: list[float], *, whole: bool) -> np.ndarray:
        """The steps of ``_choose``. ``bounds``: what each has reached with units that may be on in part; filled when
        not ``whole``."""
        plan = None if whole else m.solve(m.costs, cold=True)
        kept, same, changed = np.zeros_like(m.costs), True, False
        for k, (row, x) in enumerate(zip(m.totals, m.steps)):
            now = math.inf if plan is None else float((x * plan).sum())
            if now > _TOL:
                bound = self._bound(m, x + kept, x, bounds[k:] if same else [], whole)
                if now > bound + _TOL:
                    if whole:
                        plan = m.solve_whole(x + kept, _GAP_LOSS)
                    else:
                        plan = m.solve(x + kept)
                    changed, now = True, float((x * plan).sum())
                    same = same and now <= bound + _TOL
            if not whole:
                bounds.append(now)
            m.keep(row, x, plan, most=True)
            kept += _LOSS * np.minimum(x, 1.0)
        if whole:
            last = m.solve_whole(m.costs + kept, _GAP, settled=True)
            return plan if last is None else last
        return m.solve(m.costs + kept) if changed else plan

    @staticmethod
    def _bound(m: _Model, costs, x: np.ndarray, known: list, whole: bool) -> float:
        """What no plan with whole states can be below in the step ``x``: the first of ``known``, or a new one."""
        if known or not whole:
            return known[0] if known else 0.0
        try:
            return float((x * m.solve(costs, cold=True)).sum())
        except _NoPlan:
            return -math.inf  # then the step is solved in any case

    def run(
        self,
        down: Mapping[str, np.ndarray],
        hours: np.ndarray,
        *,
        full: float = 1.0,
        owed: Mapping[str, np.ndarray] | None = None,
        stopped: bool = False,
    ) -> Account:
        """Follow ``hours`` (indices of modelled hours, in order). ``down``: ``{machine: (len(hours),) bool}``, True
        while it is out. ``full``: how full the stores start. ``stopped``: every unit has just stopped and waits for
        its supply; else the first plan chooses how they begin. ``owed``: per product what was missed in each hour
        just before the first one and is still open; what of it comes in counts in ``late``, not in ``made_up``."""
        n_h, w = hours.size, self.window
        out = {m: np.asarray(x, dtype=bool) for m, x in down.items()}
        for name, x in out.items():
            if x.shape != (n_h,):
                raise ValueError(
                    f"the outages of {name} have {x.size} hours, expected {n_h}"
                )
        # Past the end follow the hours of one year before, so the last plan is a whole one.
        ahead = np.concatenate([hours, np.resize(hours[-self.system.year.size :], w)])
        changes = {0, n_h, *range(0, n_h, self.step)}
        for x in out.values():
            changes |= set((np.flatnonzero(x[1:] != x[:-1]) + 1).tolist())
        cuts = sorted(changes)

        short = {b: np.zeros(n_h) for b in self.short}
        late = [np.zeros(n_h) for _ in self.products]
        made_up = [np.zeros(n_h) for _ in self.products]
        states = [
            State(False, u.of.least_off, True) if stopped else State(open=True)
            for u in self.units.of
        ]
        queues: list[deque] = [
            deque() for _ in self.products
        ]  # [hour missed, amount still open]
        for p, q in zip(self.products, queues):
            before = np.asarray((owed or {}).get(p.name, ()), dtype=float)
            before = before[max(0, before.size - int(p.terms.make_up_hours)) :]
            for k, amount in enumerate(before * self.value[p.bus], -before.size):
                if amount > _TOL:
                    q.append([k, float(amount)])
        track = np.zeros((n_h, len(self.stores)))
        loads = np.zeros((n_h, len(self.units.of)))
        held_back = np.zeros(loads.shape, dtype=bool)
        levels = tuple(
            _down(float(self.upper[s.level, hours[0]]) * full) for s in self.stores
        )
        t, failed = 0, ()
        while t < n_h:
            z = cuts[bisect_right(cuts, t)]
            still = tuple(round(sum(a for _, a in q), _DECIMALS) for q in queues)
            due = tuple(
                self._due(p, q, t, s) for p, q, s in zip(self.products, queues, still)
            )
            before, failed = failed, tuple(m for m, x in out.items() if x[t])
            make = partial(self._plan, ahead[t : t + w], failed, levels, still, due)
            states = self.units.failed(states, failed)
            planned, first = self.units.before(
                states,
                bool(set(failed) - set(before)),
                failed,
                lambda states: make(tuple(states))[1],
            )
            plan, runs, held = make(tuple(planned))
            ahead_h, states = self.units.after(
                states, first, runs, plan, z - t, not failed
            )
            z = t + ahead_h
            plan, held_back[t:z] = plan[:ahead_h], held[:ahead_h]
            for b, c in self.short.items():
                short[b][t:z] = plan[:, c]
            for p, q, came, made in zip(self.products, queues, late, made_up):
                came[t:z] = self._settle(p, q, plan, t, made)
            track[t:z] = plan[:, [s.level for s in self.stores]]
            loads[t:z] = plan[:, [u.power for u in self.units.of]]
            levels = tuple(
                _down(
                    min(
                        max(float(plan[-1, s.level]), 0.0),
                        float(self.upper[s.level].max()),
                    )
                )
                for s in self.stores
            )
            t = z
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
            {
                u.machine: loads[:, k] / self.unit[u.power]
                for k, u in enumerate(self.units.of)
            },
            {u.machine: held_back[:, k] for k, u in enumerate(self.units.of)},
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
                if hour >= 0:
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


def _reachable(level: float, keeps: float, out, low, high) -> tuple:
    """``(low, high)``, the hourly limits of a store's content, widened as far as needed for a store at ``level`` that
    gets nothing in and gives at most ``out``. One above its size as that falls, failed or slow, empties as fast as it
    can. One below its floor may climb back. Where not both can be met, the size counts before the floor."""
    stays = level * keeps ** np.arange(1, low.size + 1)
    if np.all(stays <= high):
        return np.minimum(low, stays), high
    high = high.copy()
    at = level
    for t in range(high.size):
        at = max(0.0, at * keeps - out[t])
        high[t] = max(high[t], at)
    # From the last hour back: how much may be in the store if it is to meet every later size.
    most = high.copy()
    for t in range(high.size - 2, -1, -1):
        if keeps > 0.0:
            most[t] = min(most[t], (most[t + 1] + out[t + 1]) / keeps)
    at, floor = level, low.copy()
    for t in range(high.size):
        at = min(at * keeps, most[t])
        floor[t] = min(floor[t], at)
    return floor, high


def _down(x: float) -> float:
    """Never up: a level above its store's size leaves the next plan without a solution."""
    return math.floor(x * 10**_DECIMALS) / 10**_DECIMALS
