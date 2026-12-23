"""
How much of the supplies' firm capacity the branches let through to the loads (issue 07).

**The figure.** Each peak hour has a firm capacity of its own: the peak times the largest factor by which that
hour's loads, scaled to the peak, could grow together and still be covered. The margin's figure is the average
over the peak hours. A supply sends at most its size. A branch passes at most its limit. What arrives at a load
counts times the availability of the supply and of every grid import on its way.

**The equations.** Flows are kept apart by their weight, the availability so far: a supply feeds in at its own
weight, and a grid import turns weight ``w`` into ``w`` times its availability. For every group of peak hours:

* at each bus and weight, what goes out is what comes in,
* the ways of one branch share its size,
* what arrives at a load is the group's factor times that load.

With the sizes known, every group stands alone. The equations are linear in the sizes too, so the solve uses the
same ones for all groups at once, with the sizes as variables (``program``).

**What it leaves out.** Reactive power and the voltage law: in a ring the flow may split as it likes. The outage
rates of ordinary branches. The power that hydrogen or heat demand takes from the plants on the way.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

import numpy as np

__all__ = ["Arc", "Group", "Program", "Supply", "firm_capacity", "program"]


@dataclass(frozen=True)
class Supply:
    name: str
    bus: str
    mw: float | None  # None: a size the solve chooses
    weight: float  # its availability in these hours


@dataclass(frozen=True)
class Arc:
    """One way of a branch: ``share`` MW can leave ``a`` per MW of the branch's size, and ``eff`` MW arrive at
    ``b`` per MW that left."""

    branch: str
    a: str
    b: str
    share: float
    eff: float = 1.0
    availability: float = 1.0  # below 1 only for a grid import


@dataclass(frozen=True)
class Group:
    """Peak hours in which everything is the same. ``hours`` is their part of all peak hours."""

    hours: float
    supplies: tuple[Supply, ...]
    arcs: tuple[Arc, ...]
    loads: dict[str, float]  # MW per bus, together the period's peak
    sizes: dict[str, float | None]  # MW per branch; None: the solve chooses


@dataclass
class Program:
    """The equations by column number: ``balance`` rows are 0, a ``limits`` row is at most its MW or its size,
    a ``loads`` row (what arrives, less the group's factor times the load) is 0 or more, and ``factors`` holds each
    group's factor with its part of the hours."""

    columns: list[tuple] = field(default_factory=list)
    upper: list[float] = field(default_factory=list)
    balance: list[dict[int, float]] = field(default_factory=list)
    limits: list[tuple[dict[int, float], str | None, float]] = field(
        default_factory=list
    )  # (terms, whose size bounds them or None, MW)
    loads: list[dict[int, float]] = field(default_factory=list)
    factors: list[tuple[int, float]] = field(default_factory=list)


_ON_A_FLOW = 1e-6
_LARGE = 5_000  # columns from which the interior-point method is the faster one


def _weight(w: float) -> float:
    return round(w, 9)


def program(groups: list[Group], until: float | None = None) -> Program:
    """``until``: the ``time.monotonic()`` at which it gives up with ``TimeoutError``."""
    out = Program()
    for g, group in enumerate(groups):
        _left(until)
        _add_group(out, g, group)
    return out


def _left(until: float | None) -> float | None:
    if until is None:
        return None
    left = until - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def _add_group(out: Program, g: int, group: Group) -> None:
    def column(key: tuple, upper: float = np.inf) -> int:
        out.columns.append((g, *key))
        out.upper.append(upper)
        return len(out.columns) - 1

    leaving: dict[str, list[Arc]] = {}
    for arc in group.arcs:
        leaving.setdefault(arc.a, []).append(arc)
    reached = _reached(group, leaving)
    balance: dict[tuple[str, float], dict[int, float]] = {}
    todo: list[tuple[str, float]] = []

    def node(bus: str, w: float) -> dict[int, float]:
        if (bus, w) not in balance:
            balance[bus, w] = {}
            todo.append((bus, w))
        return balance[bus, w]

    for s in group.supplies:
        if s.weight > 0 and (s.mw is None or s.mw > 0):
            c = column(("supply", s.name), np.inf if s.mw is None else s.mw)
            node(s.bus, _weight(s.weight))[c] = -1.0
            if s.mw is None:
                out.limits.append(({c: 1.0}, s.name, 0.0))
    used: dict[str, dict[int, float]] = {}
    arrive: dict[str, dict[int, float]] = {}
    while todo:
        bus, w = todo.pop()
        if group.loads.get(bus, 0.0) > 0:
            c = column(("arrive", bus, w))
            balance[bus, w][c] = 1.0
            arrive.setdefault(bus, {})[c] = w
        for arc in leaving.get(bus, ()):
            if arc.share <= 0 or arc.eff <= 0 or group.sizes.get(arc.branch) == 0:
                continue
            then = _weight(w * arc.availability)
            if (arc.b, then) not in reached:
                continue
            c = column(("flow", arc.branch, arc.a, arc.b, w))
            balance[bus, w][c] = 1.0
            there = node(arc.b, then)
            there[c] = there.get(c, 0.0) - arc.eff
            used.setdefault(arc.branch, {})[c] = 1.0 / arc.share
    out.balance.extend(balance.values())
    for branch, terms in used.items():
        size = group.sizes[branch]
        if size is None:
            out.limits.append((terms, branch, 0.0))
        elif np.isfinite(size):
            out.limits.append((terms, None, size))
    factor = column(("factor",))
    out.factors.append((factor, group.hours))
    out.loads.extend(
        {**arrive.get(bus, {}), factor: -mw}
        for bus, mw in group.loads.items()
        if mw > 0
    )


def _reached(group: Group, leaving: dict[str, list[Arc]]) -> set[tuple[str, float]]:
    """The buses and weights that power reaches while it takes each grid import once at most. A second time
    never delivers more, and in a loop the weights would have no end."""
    taken: dict[tuple[str, float], list[frozenset]] = {}
    todo = [
        (s.bus, _weight(s.weight), frozenset())
        for s in group.supplies
        if s.weight > 0 and (s.mw is None or s.mw > 0)
    ]
    while todo:
        bus, w, imports = todo.pop()
        before = taken.setdefault((bus, w), [])
        if any(b <= imports for b in before):
            continue
        before.append(imports)
        for arc in leaving.get(bus, ()):
            if arc.share <= 0 or arc.eff <= 0 or group.sizes.get(arc.branch) == 0:
                continue
            if arc.availability >= 1.0:
                todo.append((arc.b, w, imports))
            elif arc.branch not in imports:
                then = _weight(w * arc.availability)
                todo.append((arc.b, then, imports | {arc.branch}))
    return set(taken)


def firm_capacity(groups: list[Group], until: float | None = None) -> dict:
    """``{"firm_mw", "by_supply": {name: MW}, "groups": [...], "flows"}`` with every size known. The parts of the
    supplies add up to ``firm_mw``. Each entry of ``groups`` is that group's ``{"factor", "limiting", "dark"}``:
    the loads that hold it down, and those that nothing reaches. ``flows``: how many the solve would need."""
    firm, by_supply, each, flows = 0.0, {}, [], 0
    for group in groups:
        one = _of_one_group(replace(group, hours=1.0), until)
        flows += one.pop("flows")
        firm += group.hours * one["factor"] * sum(group.loads.values())
        for name, mw in one.pop("by_supply").items():
            by_supply[name] = by_supply.get(name, 0.0) + group.hours * mw
        each.append(one)
    return {"firm_mw": firm, "by_supply": by_supply, "groups": each, "flows": flows}


def _of_one_group(whole: Group, until: float | None) -> dict:
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix

    group = _merged(whole)
    p = program([group], until)
    f = p.factors[0][0]
    buses = [b for b, mw in group.loads.items() if mw > 0]
    peak = sum(group.loads.values())
    out = {
        "factor": 0.0,
        "by_supply": {},
        "limiting": [],
        "dark": [],
        "flows": len(p.columns),
    }
    out["dark"] = sorted(b for b, row in zip(buses, p.loads) if len(row) == 1)
    if out["dark"]:
        return out
    # A small cost on every flow keeps power from running in circles. It is far below what a MW is worth.
    cost = np.array([_ON_A_FLOW if col[1] == "flow" else 0.0 for col in p.columns])
    cost[f] = -peak

    def matrix(rows: list[dict[int, float]]):
        i = [k for k, row in enumerate(rows) for _ in row]
        j = [c for row in rows for c in row]
        v = [x for row in rows for x in row.values()]
        return csr_matrix((v, (i, j)), shape=(len(rows), len(p.columns)))

    if any(size is not None for _t, size, _mw in p.limits):
        raise ValueError("a size is still open")
    rows = {
        "A_ub": matrix([terms for terms, _s, _mw in p.limits]),
        "b_ub": [mw for _t, _s, mw in p.limits],
        "A_eq": matrix(p.loads + p.balance),
        "b_eq": np.zeros(len(p.loads) + len(p.balance)),
        "method": "highs-ipm" if len(cost) > _LARGE else "highs-ds",
    }
    bounds = [(0, u) for u in p.upper]

    def solve(c, factor_bounds):
        left = _left(until)
        res = linprog(
            c,
            bounds=[*bounds[:f], factor_bounds, *bounds[f + 1 :]],
            options=None if left is None else {"time_limit": left},
            **rows,
        )
        if res.status == 1 and left is not None:
            raise TimeoutError
        return res

    res = solve(cost, (0, None))
    if (
        res.status in (3, 4) and "nbounded" in res.message
    ):  # a supply or branch without a size limit
        return {**out, "factor": np.inf}
    if res.status != 0:
        raise RuntimeError(f"the firm capacity could not be worked out: {res.message}")
    factor = float(res.x[f])
    price = np.abs(res.eqlin.marginals[: len(buses)])
    x = res.x
    if len(group.supplies) > 1 and factor > 0 and len(cost) <= _LARGE:
        # Several splits between the supplies can give this figure. The one that takes them in their order
        # keeps a supply's part from falling when the way of another one shuts.
        at = {s.name: k / len(group.supplies) for k, s in enumerate(group.supplies)}
        first = cost.copy()
        for c, col in enumerate(p.columns):
            if col[1] == "supply":
                first[c] = at[col[2]] - 1.0
        ordered = solve(first, (factor * (1 - 1e-9), factor))
        if ordered.status == 0:
            x = ordered.x
    return {
        **out,
        "factor": factor,
        "by_supply": _shared_out([whole], _by_supply([group], p, x)),
        "limiting": [b for b, y in zip(buses, price) if y > 1e-3],
    }


def _merged(group: Group) -> Group:
    """Supplies at one bus with the same availability as one: the solver could favour any of them."""
    together: dict[tuple[str, float], float] = {}
    for s in group.supplies:
        at = (s.bus, _weight(s.weight))
        together[at] = together.get(at, 0.0) + s.mw
    supplies = tuple(
        Supply(f"{bus} {w}", bus, mw, w) for (bus, w), mw in together.items()
    )
    return replace(group, supplies=supplies)


def _shared_out(
    groups: list[Group], got: dict[tuple[int, str], float]
) -> dict[str, float]:
    """What the merged supplies deliver, split by size."""
    out: dict[str, float] = {}
    for g, group in enumerate(groups):
        size: dict[str, float] = {}
        for s in group.supplies:
            at = f"{s.bus} {_weight(s.weight)}"
            size[at] = size.get(at, 0.0) + s.mw
        for s in group.supplies:
            at = f"{s.bus} {_weight(s.weight)}"
            part = s.mw / size[at] if 0 < size[at] < np.inf else 0.0
            out[s.name] = out.get(s.name, 0.0) + part * got.get((g, at), 0.0)
    return out


def _by_supply(
    groups: list[Group], p: Program, x: np.ndarray
) -> dict[tuple[int, str], float]:
    """Each group's supplies' part of what arrives: flows mix evenly at every bus and weight."""
    from scipy.sparse import coo_matrix, identity
    from scipy.sparse.linalg import spsolve

    arcs = [{(a.branch, a.a, a.b): a for a in g.arcs} for g in groups]
    bus_of = [{s.name: (s.bus, _weight(s.weight)) for s in g.supplies} for g in groups]
    nodes: dict[tuple, int] = {}
    out_mw: dict[int, float] = {}
    moves, value = [], {}
    for c, col in enumerate(p.columns):
        mw = max(float(x[c]), 0.0)
        g, kind = col[0], col[1]
        if mw <= 1e-12 or kind in ("supply", "factor"):
            continue
        if kind == "arrive":
            i = nodes.setdefault((g, col[2], col[3]), len(nodes))
            value[i] = value.get(i, 0.0) + mw * col[3] * groups[g].hours
        else:
            _g, _k, branch, a, b, w = col
            arc = arcs[g][branch, a, b]
            i = nodes.setdefault((g, a, w), len(nodes))
            j = nodes.setdefault((g, b, _weight(w * arc.availability)), len(nodes))
            moves.append((i, j, mw * arc.eff))
        out_mw[i] = out_mw.get(i, 0.0) + mw
    size = len(nodes)
    if not size:
        return {}
    total = np.array([out_mw.get(i, 0.0) for i in range(size)])
    safe = np.where(total > 0, total, 1.0)
    r = np.array([value.get(i, 0.0) for i in range(size)]) / safe
    i, j, v = (np.array(k) for k in zip(*moves)) if moves else (np.zeros(0, int),) * 3
    pass_on = coo_matrix((v / safe[i], (i, j)), shape=(size, size))
    worth = np.atleast_1d(spsolve((identity(size) - pass_on).tocsc(), r))
    out: dict[tuple[int, str], float] = {}
    for c, col in enumerate(p.columns):
        if col[1] == "supply":
            g, _kind, name = col
            at = nodes.get((g, *bus_of[g][name]))
            out[g, name] = float(x[c]) * float(worth[at]) if at is not None else 0.0
    return out
