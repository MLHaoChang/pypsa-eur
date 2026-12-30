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
A line of size 0 today says nothing about the impedance of another size: it keeps the one typed in, unless it has a
line type, which says what one circuit carries.
"""

from __future__ import annotations

import gc
import itertools
import logging
import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import pypsa
from pypsa.network.power_flow import apply_transformer_types

from services.solver import open_branches, run_deadline, whole_numbers
from services.solver.open_branches import LINES, Branch

logger = logging.getLogger(__name__)

open_branches.install()

#: A plan that is dearer by less than this share is no worse: the solver's own rounding.
SAME = 1e-7
#: Below this share a step or another set of candidates isn't worth a further solve.
WORTH = 1e-4
#: Above this share between the best plan and the bound the search also starts from other sizes.
WIDE = 1e-2
#: The most a flow may miss what the built impedances give, as a share of the branch's size.
FLOW_TOL = 1e-3


#: How much closer the search looks after a step that didn't pay, and where it stops, as a share of the largest size.
CLOSER, CLOSEST = 4.0, 1e-3
#: The log says after this many solves where the search is.
SAY_EVERY = 10
#: How often the search corrects sizes with which no plan serves the loads before it tries larger ones.
STEPS_TO_WORK = 6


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
    #: False: the solver stopped at a limit with this plan in hand, and a cheaper one may exist.
    proven: bool = True


@dataclass
class Report:
    """What the results say about the search."""

    candidates: list[Branch]
    solves: int = 0
    seconds: float = 0.0
    cost: float = np.nan
    bound: float = np.nan
    #: Today's kind of plan: what it says it costs and, with the built impedances, does cost. Infinite where its flows
    #: can't serve the loads, nan where a solve stopped at a limit and so nobody knows.
    plain_says: float = np.nan
    plain_costs: float = np.nan
    not_tried: int = 0
    #: The prices are those of a solve with the sizes held, also of a candidate that isn't built.
    prices_held: bool = False
    #: The solver's own gap where decisions are whole numbers: the bound may lie that much lower.
    rounding: float = 0.0
    keeps_ohms: list[Branch] = field(default_factory=list)

    @property
    def gap(self) -> float:
        """``bound`` is -inf where its solve stopped at a limit: then the gap isn't known."""
        return (self.cost - self.bound) / max(abs(self.cost), 1e-9) + self.rounding

    def facts(self) -> dict:
        """As JSON. ``more_as_entered``: how much dearer the plan is that is sized with the impedances as they are
        entered, once it is built; None where that isn't known or has no meaning, at a cost of 0 or less."""
        real = self.plain_costs
        return {
            "sized": [[cls, str(name)] for cls, name in self.candidates],
            "solves": self.solves,
            "seconds": round(self.seconds, 1),
            "gap": max(self.gap, 0.0) if np.isfinite(self.gap) else None,
            "more_as_entered": float(real / self.cost - 1.0)
            if np.isfinite(real) and self.cost > 0
            else None,
            "entered_fails": bool(np.isposinf(real)),
            "not_tried": self.not_tried,
            "prices_held": self.prices_held,
            "keeps_impedance": [str(name) for _cls, name in self.keeps_ohms],
        }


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


def _circuit(n, name: str) -> float:
    """The MVA of one circuit of the line's type, or 0."""
    line = n.lines.loc[name]
    if line.type not in n.line_types.index:
        return 0.0
    return float(
        3**0.5 * n.line_types.at[line.type, "i_nom"] * n.buses.at[line.bus0, "v_nom"]
    )


def keeps_its_ohms(n, branch: Branch) -> bool:
    """A line of size 0 today without a type: nothing says to which size its impedance belongs."""
    cls, name = branch
    return cls == "Line" and not (
        n.lines.at[name, "s_nom"] > 0 or _circuit(n, name) > 0
    )


#: A transformer's impedance is per unit of its own size. One without a size gets this one, in MVA, for a solve.
_TINY = 1e-6
_COLUMNS = ["s_nom", "x", "r", "b", "g", "num_parallel"]


def type_rating(n, name: str) -> float:
    """The MVA of a transformer's type, or 0. PyPSA works the impedance out for it, whatever size was entered."""
    kind = n.transformers.at[name, "type"]
    if not kind or kind not in n.transformer_types.index:
        return 0.0
    rating = float(n.transformer_types.at[kind, "s_nom"])
    return rating if 0 < rating < np.inf else 0.0


def typed_transformer_changes_a_plan(n, cfg) -> bool:
    """Whether a plan from before E1-64 can differ from today's (``solve_rules``): a transformer with a type that the
    solve sizes, whose entered size isn't the one of its impedance, or that a run or its checks hold at its size."""
    from services.solver.process_uc import process_committable

    df = n.transformers
    sized = {
        name: rating
        for name in df.index[df["s_nom_extendable"].astype(bool) & (df["type"] != "")]
        if (rating := type_rating(n, name))
    }
    if not sized:
        return False
    if (
        getattr(cfg, "solve_strategy", None) == "myopic"
        or getattr(cfg, "island_constraints", False)
        or len(process_committable(n))
    ):
        return True
    entered = df.loc[list(sized), "s_nom"].astype(float)
    of_type = pd.Series(sized) * df.loc[list(sized), "num_parallel"].astype(float)
    return not np.allclose(entered, of_type, rtol=SAME)


def _give(n, sizes: dict[Branch, float]) -> None:
    """The impedances of ``sizes``, with ``s_nom`` as it is: twice the size is a second branch beside the first."""
    for (cls, name), size in sizes.items():
        df = n.c[cls].static
        if not size > 0 or keeps_its_ohms(n, (cls, name)):
            continue
        if cls == "Transformer" and (rating := type_rating(n, name)):
            df.at[name, "num_parallel"] = size / rating
            continue
        if not df.at[name, "s_nom"] > 0:
            if cls == "Line":
                df.at[name, "num_parallel"] = size / _circuit(n, name)
                continue
            df.at[name, "s_nom"] = _TINY
        times = size / df.at[name, "s_nom"]
        if df.at[name, "type"]:
            df.at[name, "num_parallel"] *= times
            continue
        df.loc[name, ["x", "r"]] /= times
        df.loc[name, ["b", "g"]] *= times


def impedance_sizes(n, cls: str) -> dict[str, float]:
    """The sized branches whose impedance follows their size, with the size that the one they have now belongs to."""
    given = getattr(n, "_impedance_sizes", {})
    df = n.c[cls].static
    out = {}
    for name in df.index[df["s_nom_extendable"].astype(bool)]:
        if keeps_its_ohms(n, (cls, name)):
            continue
        today = float(df.at[name, "s_nom"])
        if cls == "Line" and not today > 0:
            today = _circuit(n, name) * float(df.at[name, "num_parallel"])
        elif cls == "Transformer" and (rating := type_rating(n, name)):
            today = rating * float(df.at[name, "num_parallel"])
        out[name] = given.get((cls, name), today)
    return out


def give(n, sizes: dict[Branch, float]) -> Callable[[], None]:
    """``_give``, and how to take it back."""
    before = getattr(n, "_impedance_sizes", {})
    columns = {cls: [c for c in _COLUMNS if c in n.c[cls].static] for cls in LINES}
    kept = {cls: n.c[cls].static[columns[cls]].copy() for cls in LINES}

    def back() -> None:
        for cls, was in kept.items():
            df = n.c[cls].static
            rows = was.index.intersection(df.index)
            df.loc[rows, columns[cls]] = was.loc[rows]
        n._impedance_sizes = before

    try:
        _give(n, sizes)
        n._impedance_sizes = before | {b: s for b, s in sizes.items() if s > 0}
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


def fix(n, sizes: dict[Branch, float]) -> Callable[[], None]:
    """For branches whose ``s_nom`` becomes ``sizes``: the impedances of the lines, and how to take them back.
    PyPSA works out a transformer's from its ``s_nom``. Call it before ``s_nom`` changes.

    A transformer with a type gets the type's values as its own and no type: with one, PyPSA would write the type's
    rating over the size: one built at twice the rating could carry half of it, and one not built all of it."""
    typed = [
        name for cls, name in sizes if cls == "Transformer" and type_rating(n, name)
    ]
    was = n.transformers.loc[typed].copy()
    values = _type_values(n, typed)
    back = give(
        n, {b: s for b, s in sizes.items() if b[0] == "Line" or _odd_type(n, b[1])}
    )
    n.transformers.loc[typed, values.columns] = values
    n.transformers.loc[typed, "type"] = ""

    def undo() -> None:
        back()
        rows = was.index.intersection(n.transformers.index)
        columns = [*values.columns, "type"]
        n.transformers.loc[rows, columns] = was.loc[rows, columns]

    return undo


def _odd_type(n, name: str) -> bool:
    """A transformer's type that gives no rating: its impedance is scaled from the size it has."""
    return bool(n.transformers.at[name, "type"]) and not type_rating(n, name)


def _type_values(n, names: list[str]) -> pd.DataFrame:
    """What PyPSA works out of the types of ``names``, for one unit: per unit of its own size, so of any size."""
    columns = ["r", "x", "g", "b", "phase_shift", "tap_side", "tap_ratio"]
    if not names:
        return n.transformers.loc[names, columns]
    m = pypsa.Network()
    m.remove("TransformerType", m.transformer_types.index)
    types = n.transformer_types
    m.add("TransformerType", types.index, **{c: types[c] for c in types.columns})
    m.add("Bus", ["0", "1"])
    m.add(
        "Transformer",
        names,
        bus0="0",
        bus1="1",
        type=n.transformers.loc[names, "type"],
        tap_position=n.transformers.loc[names, "tap_position"],
    )
    apply_transformer_types(m)
    return m.transformers.loc[names, columns]


@contextmanager
def _as(
    n, law: Law | None, limits: dict[Branch, tuple[float, float]], sizes
) -> Iterator[None]:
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


STOPPED = "The solver stopped at its limit before it found a plan whose flows the built lines can carry. Allow it more time and run again."
#: What the solver says when no plan exists. Any other condition but "optimal" means that it stopped at a limit.
IMPOSSIBLE = ("infeasible", "infeasible_or_unbounded", "unbounded")


def _units(low: float, high: float, unit: float) -> tuple[int, float]:
    """The fewest and the most whole units within the limits, at least one. None fits where fewest > most."""
    least = max(math.ceil(low / unit - 1e-9), 1)
    return least, math.floor(high / unit + 1e-9) if np.isfinite(high) else np.inf


class Search:
    """One search on ``n``. ``solve`` runs the app's own solve on ``n`` and returns its status and condition."""

    def __init__(
        self,
        n,
        sns: pd.Index,
        solve: Callable[[], tuple[str, str]],
        say: Callable[[str], None] = lambda _text: None,
        seconds: float = np.inf,
        clock: Callable[[], float] = lambda: run_deadline._now(),
        rounding: float = 0.0,
    ):
        # A plan of whole numbers is only exact up to the solver's gap: what is cheaper by less is no gain.
        self.same, self.worth = max(SAME, rounding), max(WORTH, rounding)
        self.n, self.sns, self.solve, self.say = n, sns, solve, say
        self.names = candidates(n, sns)
        self.clock, self.start, self.seconds = clock, clock(), seconds
        self.report = Report(
            self.names,
            keeps_ohms=[b for b in self.names if keeps_its_ohms(n, b)],
            rounding=rounding,
        )
        rows = {b: n.c[b[0]].static.loc[b[1]] for b in self.names}
        self.limits = {
            b: (float(r.s_nom_min), float(r.s_nom_max)) for b, r in rows.items()
        }
        self.unit = {b: float(r.get("s_nom_mod", 0.0) or 0.0) for b, r in rows.items()}
        self.best: Plan | None = None
        self.last: tuple[str, str] = ("", "")
        #: The limit of the solver that a solve of this search stopped at, if any.
        self.limit: str | None = None

    # ── one solve ────────────────────────────────────────────────

    @property
    def late(self) -> bool:
        return self.clock() - self.start > self.seconds

    def _run(self, law: Law | None, limits, sizes=None) -> Plan | None:
        n = self.n
        n._margin_nets = {}
        # The solves of a long search would pile up otherwise: a solved model is freed only by the collector.
        if (model := getattr(n, "_model", None)) is not None:
            model.solver_model = None
        gc.collect()
        with _as(
            n, law, limits, (law.sizes if law else {}) if sizes is None else sizes
        ):
            self.last = self.solve()
        self.report.solves += 1
        if self.report.solves % SAY_EVERY == 0:
            so_far = (
                f"best plan so far {self.best.cost:.6g}"
                if self.best
                else "no plan so far"
            )
            self.say(
                f"Sizes in rings: solve {self.report.solves}, {so_far}, "
                f"{(self.clock() - self.start) / 60:.0f} min."
            )
        proven = self.last[1] == "optimal"
        self.stopped = not proven and self.last[1] not in IMPOSSIBLE
        if self.stopped:
            self.limit = self.last[1]
        if self.last[0] not in ("ok", "optimal") or self.last[1] in IMPOSSIBLE:
            return None
        sizes = {b: float(n.c[b[0]].static.at[b[1], "s_nom_opt"]) for b in self.names}
        flows = {(cls, name): _flow(n, cls, name, self.sns) for cls, name in self.names}
        margin = {}
        for name, (nets, columns) in n._margin_nets.items():
            x = n.model.variables[name].solution.to_numpy()[:columns]
            for (group, branch), terms in nets.items():
                margin[name, group, branch] = sum(
                    sign * x[c] for c, sign in terms.items()
                )
        return Plan(float(n.objective), sizes, flows, margin, proven)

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
        return self._run(
            Law(plan.sizes, plan.flows, margin=plan.margin),
            {**self._off(plan.sizes), **limits},
        )

    # ── one set of candidates ────────────────────────────────────

    def _fit(self, b: Branch, size: float) -> float:
        """Within the limits, never 0, and at a whole number of units that lies within them (`_can_build`)."""
        low, high = self.limits[b]
        if (unit := self.unit[b]) > 0:
            least, most = _units(low, high, unit)
            return min(max(round(size / unit), least), most) * unit
        return min(max(size, low, min(self.floor, high)), high)

    def _can_build(self, b: Branch) -> bool:
        if not (unit := self.unit[b]) > 0:
            return self.limits[b][1] > 0
        least, most = _units(*self.limits[b], unit)
        return least <= most

    def _workable(self, sizes: dict[Branch, float]) -> Plan | None:
        """A plan with these candidates whose flows can serve the loads, where ``sizes`` can't: the tangent at the
        last sizes and flows shows where to go, and where that ends too, larger sizes are the next start."""
        for times in (1.0, 3.0, 10.0):
            start = {b: self._fit(b, s * times) for b, s in sizes.items()}
            here = Plan(np.inf, start, self.relaxed.flows, self.relaxed.margin)
            for _ in range(STEPS_TO_WORK):
                # Without a plan yet the run would fail, so this goes on after the limit too.
                out_of_time = self.late and self.best is not None
                if out_of_time or (ahead := self.step(here, np.inf)) is None:
                    break
                ahead.sizes = {b: self._fit(b, ahead.sizes[b]) for b in sizes}
                if (plan := self.built(ahead.sizes)) is not None:
                    return plan
                here = ahead
        return None

    def settle(self, sizes: dict[Branch, float]) -> Plan | None:
        """The cheapest plan near these sizes with these candidates built."""
        sizes = {b: self._fit(b, s) for b, s in sizes.items()}
        here = self.built(sizes) or self._workable(sizes)
        if here is None:
            return None
        sizes = here.sizes
        box = self.scale / 2
        while box > CLOSEST * self.scale and sizes and not self.late:
            ahead = self.step(here, box)
            if ahead is None:
                box /= CLOSER
                continue
            if ahead.cost >= here.cost - self.worth * abs(here.cost) / 10:
                break
            there = self.built({b: self._fit(b, ahead.sizes[b]) for b in here.sizes})
            if there is not None and there.cost < here.cost - self.same * abs(
                here.cost
            ):
                here, box = there, box * 1.5
            else:
                box /= CLOSER
        return here

    # ── all sets ─────────────────────────────────────────────────

    def _try(self, on: frozenset[Branch], start: dict[Branch, float]) -> bool:
        """Settle this set unless its bound already says no. True when it is the best so far."""
        if on in self.seen:
            return False
        self.seen.add(on)
        if not all(map(self._can_build, on)):
            return False
        if self.best is not None and len(on) < len(self.names):
            low = self.bound(on)
            if low is None and not self.stopped:
                return False
            enough = self.best.cost - self.worth * abs(self.best.cost)
            if low is not None and low.proven and low.cost >= enough:
                return False
        return self._keep(
            self.settle({b: start.get(b) or self.scale / 5 for b in sorted(on)})
        )

    def _keep(self, plan: Plan | None) -> bool:
        if plan is None:
            return False
        if self.best is not None and plan.cost >= self.best.cost - self.same * abs(
            self.best.cost
        ):
            return False
        self.best = plan
        above = (
            f", {self._gap():.1%} above the lower bound" if self.relaxed.proven else ""
        )
        self.say(
            f"Impedance of built lines: plan of {plan.cost:.6g} after {self.report.solves} solves{above}."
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
        for b in self.names:
            if self.limits[b][0] > 0 and not self._can_build(b):
                low, high = self.limits[b]
                raise NoPlan(
                    f"No whole number of units of {self.unit[b]:g} MVA fits {open_branches.named([b])}: its smallest "
                    f"size is {low:g} and its largest {high:g} MVA. Change the limits or the unit size."
                )
        everything = {b: 1.0 for b in self.names}
        self.relaxed = self.bound(everything)
        if self.relaxed is None:
            return None
        report.bound = self.relaxed.cost if self.relaxed.proven else -np.inf
        sizes = self.relaxed.sizes
        peak = max(
            (float(np.abs(f).max(initial=0.0)) for f in self.relaxed.flows.values()),
            default=0.0,
        )
        self.scale = max([*sizes.values(), peak, 1e-3])
        self.floor = 1e-3 * self.scale
        self.seen: set[frozenset[Branch]] = set()
        must = {b for b in self.names if self.limits[b][0] > 0}
        self._plain()
        self._try(
            frozenset(b for b, s in sizes.items() if s > 1e-2 * self.scale) | must,
            sizes,
        )
        self._try(frozenset(self.names), sizes)
        starts = [2.0, 0.5]
        while not self.late:
            if self.best is not None and self._gap() <= self.worth:
                break
            if self._one_flip():
                continue
            if self.best is None or self._gap() <= WIDE or not starts:
                break
            by = starts.pop(0)
            self._keep(self.settle({b: s * by for b, s in self.best.sizes.items()}))
        if self.late:  # otherwise what is left can't be cheaper
            report.not_tried = sum(on not in self.seen for on in set(self._flips()))
        if self.best is None and self.limit:
            raise NoPlan(STOPPED)
        if self.best is None:
            raise NoPlan(
                "No plan was found whose flows the built lines can carry, with "
                f"{open_branches.named(self.names)} sized. Give them a size, or allow more supply near the loads."
            )
        final = self._final(self.best)
        report.cost, report.seconds = final.cost, self.clock() - self.start
        if self.margin is not None:
            self.n._reserve_margin_targets = self.margin
        return report

    def _plain(self) -> None:
        """Today's kind of plan, sized with the impedances as they are entered: what it says and really costs."""
        plain = self._run(None, {})
        # What the margin reads after the solve: the user's own limits and impedances, not those of a step.
        self.margin = getattr(self.n, "_reserve_margin_targets", None)
        if plain is None:
            return
        self.report.plain_says = plain.cost
        sizes = {b: s for b, s in plain.sizes.items() if s > self.floor / 10}
        real = self.built(sizes)
        if plain.proven and not self.stopped:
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
        for _ in range(
            3 if here is not None and sizes and not any(self.unit.values()) else 0
        ):
            ahead = self.step(here, box)
            if ahead is not None:
                now = {b: size for b, size in ahead.sizes.items() if b in sizes}
                if abs(ahead.cost - here.cost) <= self.worth * abs(
                    here.cost
                ) and not misses(n, self.sns, now):
                    return ahead
            box /= 10
        final = self.built(sizes)
        self.report.prices_held = True
        if final is None and self.stopped:
            raise NoPlan(STOPPED)
        if final is None or (wrong := misses(n, self.sns, sizes)):
            what = open_branches.named(self.names if final is None else wrong)
            raise NoPlan(
                f"The plan's flows don't fit the impedances of its built lines ({what}). Give them a size and run again."
            )
        return final

    def _gap(self) -> float:
        if not self.relaxed.proven:
            return np.inf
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


#: Where the last solve keeps its ``Report`` for the results: per period, or under "ALL".
META_KEY = "built_rings"
#: The searches stop this long before the end of the run (``run_deadline``), so that its last solves still fit.
FOR_THE_LAST_SOLVES_S = 4 * 3600.0


def forget(n) -> None:
    n._built_rings = {}
    n._built_rings_before = n.meta.pop(META_KEY, None), getattr(n, "_objective", None)


def notes_stay(n) -> None:
    """After a run without a plan: where the earlier results are still there, so are their notes."""
    before, objective = getattr(n, "_built_rings_before", (None, None))
    if before is None or getattr(n, "_built_rings", None):
        return
    if getattr(n, "_objective", None) == objective:
        n.meta[META_KEY] = before


@contextmanager
def _results_stay(n) -> Iterator[None]:
    """A search that is stopped or finds no plan leaves the results as they were, as a single solve does: a trial
    plan is no result."""
    static, dynamic = {}, {}
    for c in n.components:
        if c.name == "SubNetwork" or c.static.empty:
            continue
        found = c.defaults.index[c.defaults["status"].str.contains("Output")]
        columns = c.static.columns.intersection(found)
        static[c.name] = c.static[columns].copy()
        inputs = c.defaults.index.difference(found)
        dynamic[c.name] = {
            attr: frame.copy()
            for attr, frame in c.dynamic.items()
            if attr not in inputs
        }
    own = ("_model", "_objective", "_objective_constant")
    kept = {name: getattr(n, name) for name in own if hasattr(n, name)}
    try:
        yield
    except BaseException:
        for name, was in static.items():
            n.c[name].static[was.columns] = was
            now = n.c[name].dynamic
            inputs = n.c[name].defaults.index[
                ~n.c[name].defaults["status"].str.contains("Output")
            ]
            for attr in [a for a in now if a not in inputs and a not in dynamic[name]]:
                del now[attr]
            for attr, frame in dynamic[name].items():
                now[attr] = frame
        for name, value in kept.items():
            setattr(n, name, value)
        notes_stay(n)
        raise


def _names(value) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TypeError("not a list of names")
    return [v if len(v) <= 80 else f"{v[:79]}…" for v in value]


def _share(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not np.isfinite(share := float(value)) or share > 1e6:
        raise ValueError("not a share")
    return share


def notes(n) -> list[str]:
    """What the results say about the sizes in rings, one text each; none for a plan without them. A project file can hold anything here: an entry that doesn't read as ours says nothing."""
    kept = (getattr(n, "meta", None) or {}).get(META_KEY)
    if not isinstance(kept, dict):
        return []
    out = []
    for period, facts in itertools.islice(kept.items(), 100):
        start = "" if period == "ALL" else f"{str(period)[:40]}: "
        try:
            out += _texts(start, facts)
        except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
            logger.warning("the notes on sizes in rings could not be read")
    return out


def _texts(start: str, facts: dict) -> list[str]:
    from services.solver.margin_flow import quoted

    out = []
    if "sized" in facts:
        names = _names([name for _cls, name in facts["sized"]])
        gap, more = _share(facts["gap"]), _share(facts["more_as_entered"])
        one = len(names) == 1
        text = f"{start}{quoted(names)} {'is' if one else 'are'} in a ring, where power splits by impedance."
        held = _names(facts["keeps_impedance"])
        if set(names) - set(held):
            text += f" The plan counts the impedance of the {'size' if one else 'sizes'} it builds"
            text += f", except for {quoted(held)}." if held else "."
        if gap is None:
            text += (
                " A solve stopped at the solver's limit, so there may be a cheaper plan. A higher limit in the solver "
                "settings may find it."
            )
        elif gap >= 1e-3:
            text += f" No other sizes can make it more than {gap:.1%} cheaper."
        if facts["entered_fails"]:
            text += " A plan that uses the entered impedances, as before, could not serve all loads once it is built."
        elif more is not None and more >= 1e-3:
            text += f" A plan that uses the entered impedances, as before, would cost {more:.1%} more once it is built."
        if facts["not_tried"]:
            text += " The search stopped at the time limit of the run, so there may be a cheaper plan."
        if facts["prices_held"]:
            text += " The prices take the sizes as fixed, so where a line is full they can be as high as lost load."
        out.append(text)
        if held:
            one = len(held) == 1
            out.append(
                f"{start}{quoted(held)} {'has' if one else 'have'} no size today, so {'it keeps its' if one else 'they keep their'} "
                f"entered impedance at every size. Enter the size that the impedance belongs to, or choose a line type, "
                "and the plan counts the impedance of the size it builds."
            )
    return out


def rounding(n, cfg, options: dict) -> float:
    """The solver's gap where decisions are whole numbers, else 0."""
    whole = whole_numbers.touches(n, cfg) or any(
        (n.c[cls].static.s_nom_extendable & (n.c[cls].static.s_nom_mod > 0)).any()
        for cls in LINES
    )
    if not whole:
        return 0.0
    return float(options.get("mip_rel_gap", options.get("MIPGap", 1e-4)))


def size(
    n,
    sns: pd.Index,
    solve: Callable[[], tuple[str, str]],
    say: Callable[[str], None],
    rounding: float = 0.0,
    label: str = "ALL",
) -> tuple[str, str]:
    """``solve()``, repeated until the lines of rings that it sizes have the impedances of their sizes."""
    left = run_deadline.left() - FOR_THE_LAST_SOLVES_S
    search = Search(n, sns, solve, say, left, rounding=rounding)
    if not search.names:
        return solve()
    say(
        f"{open_branches.named(search.names)} {'is' if len(search.names) == 1 else 'are'} sized in a ring. The "
        "impedance depends on the size, so the plan is solved several times."
    )
    with _results_stay(n):
        report = search.run()
    if report is None:
        return search.last
    n._built_rings = {**getattr(n, "_built_rings", {}), label: report.facts()}
    n.meta[META_KEY] = n._built_rings  # a solve can empty ``n.meta``
    say(
        f"Impedance of built lines: plan of {report.cost:.6g} after {report.solves} solves"
        + (
            f", at most {max(report.gap, 0.0):.1%} above the cheapest possible."
            if np.isfinite(report.gap)
            else "."
        )
    )
    # Without a proven bound the plan isn't proven either, whatever the last solve says.
    return search.last[0], (search.last[1] if np.isfinite(report.gap) else search.limit)


REFUSED = {
    "sclopf": (
        "N-1 security can't run while the solve chooses the size of {names} in a ring: after an outage power splits "
        "by the impedance, and that depends on the size. Run once without N-1 security, then run on fixed sizes "
        "with it."
    ),
    "rolling": (
        "The rolling-horizon strategy can't choose the size of {names} in a ring: each window would choose its own, "
        "and power splits by the impedance, which depends on the size. Use the full solve, or fixed sizes."
    ),
}


def refusal(n, cfg) -> str | None:
    """Why these settings can't size the lines of rings, or None."""
    if getattr(cfg, "fixed_sizes", "off") != "off":
        return None
    way = (
        "sclopf"
        if getattr(cfg, "sclopf", False)
        else "rolling"
        if getattr(cfg, "solve_strategy", "full") == "rolling"
        and not getattr(cfg, "multi_investment_periods", False)
        else None
    )
    names = candidates(n, n.snapshots) if way else []
    return REFUSED[way].format(names=open_branches.named(names)) if names else None


def many_solves(n, cfg) -> str | None:
    """Said before the run: sizing in a ring takes many solves."""
    if getattr(cfg, "fixed_sizes", "off") != "off" or refusal(n, cfg):
        return None
    if not (names := candidates(n, n.snapshots)):
        return None
    return (
        f"{open_branches.named(names)} ({len(names)} in all) {'is' if len(names) == 1 else 'are'} sized in a ring, so "
        "the plan is solved many times. The number grows fast with each line or transformer to size: a few dozen "
        "solves for one or two, hundreds for four or more. This can take hours on a large network. If you stop the run, the best plan so far is not kept. Fixed sizes need one solve."
    )


def changes_a_plan(n, cfg) -> bool:
    """Whether a plan from before E1-42 can differ from today's (``solve_rules``)."""
    if n.has_scenarios:
        return False
    if getattr(cfg, "run_ac_pf_after_lopf", False) and any(
        n.c[cls].static.s_nom_extendable.astype(bool).any() for cls in LINES
    ):
        return True
    if candidates(n, n.snapshots):
        return True
    held = held_sizes(n)
    return any(
        b in held
        for period, _at in open_branches._periods(
            n.snapshots, isinstance(n.snapshots, pd.MultiIndex)
        )
        for ring in open_branches.rings(
            open_branches._ends(n, open_branches._there(n, period))
        )
        for b in ring
    )


def _flow(n, cls: str, name: str, sns: pd.Index) -> np.ndarray:
    """The solved flow. With line losses on, PyPSA adds half the loss to ``p0`` and to ``p1``."""
    ends = n.c[cls].dynamic
    return (ends["p0"].loc[sns, name] - ends["p1"].loc[sns, name]).to_numpy(float) / 2


def misses(n, sns: pd.Index, sizes: dict[Branch, float]) -> list[Branch]:
    """The branches whose solved flow isn't the one that the impedances at ``sizes`` give, checked without the
    rings: each part of the network needs one voltage angle per bus that explains all its flows."""
    with as_built(n, sizes):
        return _misses(n, sns, sizes)


def _misses(n, sns: pd.Index, sizes: dict[Branch, float]) -> list[Branch]:
    nothing = open_branches.carries_nothing(n, sns)
    n.calculate_dependent_values()
    reactance = open_branches.by_reactance(n)
    out: set[Branch] = set()
    for period, at in open_branches._periods(sns, isinstance(sns, pd.MultiIndex)):
        rows = []
        for cls, names in open_branches._there(n, period).items():
            df = n.c[cls].static
            for name in names:
                b, r = (cls, name), df.loc[name]
                if r.s_nom_extendable and (b in sizes or r.s_nom_opt <= HELD):
                    if not sizes.get(b, 0.0) > HELD:
                        continue
                z = r.x_pu_eff if reactance[r.bus0] else r.r_pu_eff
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
        flow = np.column_stack([_flow(n, c, name, sns)[at] for (c, name), *_ in rows])
        dead = np.column_stack(
            [nothing[c][name].to_numpy()[at] for (c, name), *_ in rows]
        )
        sets, which = np.unique(dead, axis=0, return_inverse=True)
        for i, shut in enumerate(sets):
            on, hours = ~shut, np.ravel(which) == i
            # Weighted by the admittance, so what is left over is in MW.
            a, b = k[on] / z[on, None], flow[hours][:, on].T
            left = np.abs(b - a @ np.linalg.lstsq(a, b, rcond=None)[0]).max(axis=1)
            bad = left > np.maximum(FLOW_TOL * size[on], 1e-3)
            out |= {rows[j][0] for j in np.flatnonzero(on)[bad]}
    return sorted(out)
