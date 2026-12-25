"""
How much of the supplies' firm capacity the branches let through to the loads (issue 07).

**The figure.** The factor of a peak hour is the largest one by which all its loads could grow together and still
be covered. The hour with the lowest factor decides (``margin_flow.PeriodFlow``). A supply sends at most its size. A
branch passes at most its limit. What arrives at a load counts times the availability of the supply and of every
grid import on its way.

**The equations.** Flows are kept apart by their weight, the availability so far: a supply feeds in at its own
weight, and a grid import turns weight ``w`` into ``w`` times its availability. For every peak hour:

* at each bus and weight, what goes out is what comes in,
* the ways of one branch share its size,
* what arrives at a load is the factor times that load,
* around every ring of lines and transformers, the net flows times their impedances add up to 0 (the voltage law,
  issue 09), as in PyPSA's own solve.

With the sizes known, every hour stands alone. The equations are linear in the sizes too, so the solve uses the
same ones for all hours at once, with the sizes as variables and one factor for them all (``program``).

**What it leaves out.** Reactive power. The angle of a phase-shifting transformer, which PyPSA's solve ignores too.
The outage rates of ordinary branches. The power that hydrogen or heat demand takes from the plants on the way.
A second pass over the same grid import: with an outage rate it would make the power count for less, a load could take
more MW of it and relieve a ring. That is a gain of the counting only, up to 2 % in random networks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

__all__ = ["Arc", "Group", "Program", "Supply", "firm_capacity", "program"]


@dataclass(frozen=True)
class Supply:
    name: str
    bus: str
    mw: float | None  # None: a size the solve chooses
    weight: float  # its availability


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
    forward: bool = True  # from the branch's bus0 to its bus1, or a link


@dataclass(frozen=True)
class Group:
    """One peak hour, for all hours with the same supplies and branches in which every load is no larger."""

    supplies: tuple[Supply, ...]
    arcs: tuple[Arc, ...]
    loads: dict[str, float]  # MW per bus
    sizes: dict[str, float | None]  # MW per branch; None: the solve chooses
    # The lines and transformers in rings: (branch, bus0, bus1, impedance, or None where it has none and the
    # voltage law leaves it out). Where two buses of ``arcs`` count as one, these still name the network's own.
    ringed: tuple[tuple[str, str, str, float | None], ...] = ()


@dataclass
class Program:
    """The equations by column number: ``balance`` and ``rings`` rows are 0, a ``limits`` row is at most its MW or its size,
    and so is a ``loads`` row (what arrives, less the factor times the load). ``factor`` is the column of the
    factor, one for all hours. ``limited``: per ``limits`` row, the branch or supply it belongs to."""

    columns: list[tuple] = field(default_factory=list)
    upper: list[float] = field(default_factory=list)
    balance: list[dict[int, float]] = field(default_factory=list)
    limits: list[tuple[dict[int, float], str | None, float]] = field(
        default_factory=list
    )  # (terms, whose size bounds them or None, MW)
    loads: list[dict[int, float]] = field(default_factory=list)
    rings: list[dict[int, float]] = field(default_factory=list)
    # Per ``rings`` row: its hour group and each branch's impedance. ``nets``: the columns of a branch's net flow.
    ring_of: list[tuple[int, dict[str, float]]] = field(default_factory=list)
    nets: dict[tuple[int, str], dict[int, float]] = field(default_factory=dict)
    limited: list = field(default_factory=list)
    factor: int = 0


_ON_A_FLOW = 1e-6
_LARGE = 5_000  # columns from which the interior-point method is the faster one


def _weight(w: float) -> float:
    return round(w, 9)


def program(groups: list[Group], until: float | None = None) -> Program:
    """``until``: the ``time.monotonic()`` at which it gives up with ``TimeoutError``."""
    out = Program(columns=[(0, "factor")], upper=[np.inf])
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


@lru_cache(maxsize=512)
def rings(
    lines: tuple[tuple[str, str, str, float | None], ...],
) -> tuple[dict[str, float], ...]:
    """The independent rings of ``lines`` (``Group.ringed``): per ring, each branch's impedance, negative where the
    ring runs from its bus1 to its bus0."""
    lines = [one for one in lines if one[3] is not None]
    at: dict[str, list] = {}
    for branch, a, b, x in lines:
        at.setdefault(a, []).append((branch, b, x))
        at.setdefault(b, []).append((branch, a, -x))
    # One tree over the buses; every line outside it closes one ring.
    up: dict[str, tuple] = {}
    depth: dict[str, int] = {}
    tree: set[str] = set()
    for root in at:
        if root in depth:
            continue
        depth[root], todo = 0, [root]
        for bus in todo:
            for branch, there, x in at[bus]:
                if there not in depth:
                    depth[there], up[there] = depth[bus] + 1, (branch, bus, x)
                    tree.add(branch)
                    todo.append(there)
    out = []
    for branch, a, b, x in lines:
        if branch in tree:
            continue
        ring = {branch: x}  # a → b over the line, then back b → a over the tree
        while a != b:
            if depth[b] >= depth[a]:
                one, b, z = up[b]
                ring[one] = -z
            else:
                one, a, z = up[a]
                ring[one] = z
        most = max(map(abs, ring.values()))
        if most > 0:
            out.append({k: z / most for k, z in ring.items() if z})
    return tuple(out)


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
                out.limited.append(s.name)
    used: dict[str, dict[int, float]] = {}
    arrive: dict[str, dict[int, float]] = {}
    net: dict[str, dict[int, float]] = {}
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
            net.setdefault(arc.branch, {})[c] = 1.0 if arc.forward else -1.0
    out.balance.extend(balance.values())
    for branch, terms in used.items():
        size = group.sizes[branch]
        if size is None:
            out.limits.append((terms, branch, 0.0))
        elif np.isfinite(size):
            out.limits.append((terms, None, size))
        else:
            continue
        out.limited.append(branch)
    out.loads.extend(
        {**arrive.get(bus, {}), out.factor: -mw}
        for bus, mw in group.loads.items()
        if mw > 0
    )
    for ring in rings(group.ringed):
        row = {
            c: z * sign
            for branch, z in ring.items()
            for c, sign in net.get(branch, {}).items()
        }
        if row:
            out.rings.append(row)
            out.ring_of.append((g, ring))
            out.nets.update(((g, b), net[b]) for b in ring if b in net)


def _reached(group: Group, leaving: dict[str, list[Arc]]) -> set[tuple[str, float]]:
    """The buses and weights that power reaches while it takes each grid import once at most. A second time
    brings no power that isn't there, and in a loop the weights would have no end."""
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


def firm_capacity(
    groups: list[Group], until: float | None = None
) -> tuple[list[dict], int]:
    """Every hour with its sizes known, and how many flows the solve would need for all of them. Per hour:
    ``factor``, ``by_supply`` (what arrives of each supply, together the factor times the loads), ``limiting`` (the
    loads that hold it down), ``dark`` (the loads that nothing reaches), ``at_limit`` (the branches that do) and
    ``carries`` (the branches that power takes; None when nothing limits the figure)."""
    each = [_of_one_group(group, until) for group in groups]
    return each, sum(one.pop("flows") for one in each)


def _of_one_group(whole: Group, until: float | None) -> dict:
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix

    group = _merged(whole)
    p = program([group], until)
    f = p.factor
    buses = [b for b, mw in group.loads.items() if mw > 0]
    peak = sum(group.loads.values())
    out = {
        "factor": 0.0,
        "by_supply": {},
        "limiting": [],
        "dark": [],
        "at_limit": [],
        "carries": set(),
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
        "A_eq": matrix(p.loads + p.balance + p.rings),
        "b_eq": np.zeros(len(p.loads) + len(p.balance) + len(p.rings)),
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
        return {**out, "factor": np.inf, "carries": None}
    if res.status != 0:
        raise RuntimeError(f"the firm capacity could not be worked out: {res.message}")
    factor = float(res.x[f])
    # What one MW more at a load costs. In a ring it can be negative: a load that draws power another way helps.
    price = res.eqlin.marginals[: len(buses)]
    # Supplies with different outage rates may pass each other on a branch. That fills its limit, but not the branch.
    ways: dict[object, set] = {}
    for c, col in enumerate(p.columns):
        if col[1] == "flow" and res.x[c] > 1e-6:
            ways.setdefault(col[2], set()).add(col[3:5])
    full = {
        b: len(ways.get(b, ())) > 1
        for b, y in zip(p.limited, res.ineqlin.marginals)
        if isinstance(b, tuple) and -y > 1e-3
    }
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
        "carries": {
            col[2]
            for c, col in enumerate(p.columns)
            if col[1] == "flow" and x[c] > 1e-6
        },
        "at_limit": sorted(
            b for b, passing in full.items() if not passing or all(full.values())
        ),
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
            value[i] = value.get(i, 0.0) + mw * col[3]
        else:
            _g, _k, branch, a, b, w = col
            if a == b:  # a line of a ring between buses that count as one
                continue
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
