"""
What cables and transformers lose on the way inside a site (E4-41).

The outage studies add demand and supply up without a network, so what a feeder
loses belonged to nobody. Here every bus gets the share of a MW that arrives on
the way to it and on the way back, measured from one part of the network, the
reference. A MW that a bus lacks then costs the reference ``1 / into`` MW, and a
MW it has left brings it ``back`` MW (GK A2 (14)).

**Net first.** A bus uses its own supply before anything crosses its feeder, so
the share holds for what is missing or left over only.

**What loses.** A Link with electricity at both ends, by its efficiency; a
converter between AC and DC is one. A Line or Transformer by its resistance,
with the share it loses at the most it ever has to carry that way: the smallest
of its rating, the peak demand behind it and what can be given before it. Losses grow with the square of the flow,
so that is right at the peak and too much in the other hours, whether or not
the plan counts them. Links that turn electricity into something else (a heat
pump, a chiller, an electrolyser) are demand, not losses.

**The reference** is the part joined without any loss that holds the most
supply. Power from one side bus to another is counted over it, which is the way
it takes or a longer one.

**Several ways.** Which of them carries the power changes with the outages. The
share is that of the way that loses least; ``Part.worst`` has that of the open
way that loses most, for the upper end of a result. In a loop of more than
``MOST_IN_A_LOOP`` buses the ways can't all be gone through and the one that
loses most passes nearly every bus, so such a mesh counts as one part without a
loss, and ``Losses.meshes`` says so.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping

import numpy as np

from services.adequacy.supply_reach import BRANCHES, _number, _per_hour, way_mw

#: Buses in a loop up to which every way through it is gone through.
MOST_IN_A_LOOP = 8

__all__ = [
    "MOST_IN_A_LOOP",
    "Losses",
    "Part",
    "branch_shares",
    "resistance",
    "site_losses",
]


@dataclasses.dataclass(frozen=True, eq=False)
class Part:
    """Buses joined without loss, and per step the share of a MW that arrives
    from the reference (``into``) and at it (``back``; 0 without a way)."""

    buses: frozenset
    into: np.ndarray
    back: np.ndarray
    #: The same two over the open way that loses most; None where it is no other.
    worst: tuple[np.ndarray, np.ndarray] | None = None


@dataclasses.dataclass(frozen=True, eq=False)
class Losses:
    reference: frozenset
    parts: tuple[Part, ...]
    #: Lines and transformers whose resistance the parts hold.
    resistive: tuple[str, ...] = ()
    #: Buses of each mesh whose own losses are not counted.
    meshes: tuple[int, ...] = ()


def resistance(n, comp: str, name) -> float:
    """The share of its flow that a Line or Transformer loses per MW: loss MW =
    this x MW² (``assumptions``'s ``r_pu_eff``)."""
    df = getattr(n, comp)
    row = df.loc[name]
    kind, r = str(row.get("type", "") or ""), _number(row, "r")
    parallel = _number(row, "num_parallel") or 1.0
    if comp == "lines":
        if not r and kind in n.line_types.index:
            r = _number(n.line_types.loc[kind], "r_per_length")
            r *= _number(row, "length") / parallel
        volts = _number(n.buses.loc[row["bus0"]], "v_nom")
        return max(r, 0.0) / volts**2 if volts > 0 else 0.0
    if not r and kind in n.transformer_types.index:
        r = _number(n.transformer_types.loc[kind], "vscr") / 100.0 / parallel
    size = _number(row, "s_nom") or _number(row, "s_nom_opt")
    return max(r, 0.0) / size * (_number(row, "tap_ratio") or 1.0) if size > 0 else 0.0


def branch_shares(n, electric, behind) -> dict:
    """``{(component, name): {(from bus, to bus): share that arrives, per step}}``
    for the open ways between ``electric`` buses; 0 in a step in which the way
    is shut. ``behind(comp, name, bus)``: the most MW such a branch can have to
    carry towards ``bus``."""
    out = {}
    for comp in BRANCHES:
        for name in getattr(n, comp).index:
            ways = {
                way: mw
                for way, mw in way_mw(n, comp, name).items()
                if way[0] in electric and way[1] in electric and way[0] != way[1]
            }
            if not ways:
                continue
            if comp == "links":
                b0, b1 = (str(n.links.at[name, x]) for x in ("bus0", "bus1"))
                ways = {w: mw for w, mw in ways.items() if set(w) == {b0, b1}}
                eff = _per_hour(n, "links", name, "efficiency", 1.0)
                share = np.where(eff > 0, np.minimum(eff, 1.0), 1.0)
            else:
                per_mw, share = resistance(n, comp, name), {}
                for way, mw in ways.items() if per_mw > 0 else ():
                    most = min(float(mw.max()), behind(comp, name, way[1]))
                    share[way] = max(1.0 - per_mw * most, 0.01)
            out[comp, str(name)] = {
                way: np.where(
                    mw > 0, share if comp == "links" else share.get(way, 1.0), 0.0
                )
                for way, mw in ways.items()
            }
    return out


def _best(buses, edges: Mapping, start, steps: int) -> dict:
    """The largest share that arrives at each bus from ``start``, per step."""
    best = {b: np.zeros(steps) for b in buses}
    out: dict = {}
    for (a, b), share in edges.items():
        out.setdefault(a, []).append((b, share))
    queue = list(start)
    for b in start:
        best[b] = np.ones(steps)
    while queue:
        a = queue.pop()
        for b, share in out.get(a, ()):
            more = np.maximum(best[b], best[a] * share)
            if (more > best[b] + 1e-15).any():
                best[b] = more
                queue.append(b)
    return best


def _blocks(shares) -> tuple[list, dict]:
    """``(blocks, edges)``: the sets of buses joined in a loop, or by one way,
    and per ``(from, to)`` the shares of the branches between them."""
    import networkx as nx

    graph, edges = nx.Graph(), {}
    for ways in shares.values():
        for way, share in ways.items():
            graph.add_edge(*way)
            edges.setdefault(way, []).append(share)
    return [frozenset(b) for b in nx.biconnected_components(graph)], edges


def _worst(blocks, edges, reference, best: Mapping, turned: bool) -> dict:
    """The smallest share of any open way from the reference to each bus (or
    from it to the reference: ``turned``), over ways that pass no bus twice.
    ``best``: the largest, which a mesh too large to go through keeps."""
    import networkx as nx

    steps = len(next(iter(best.values())))

    def least(a, b):
        found = [s for s in edges.get((b, a) if turned else (a, b), ())]
        open_ = [np.where(s > 0.0, s, np.inf) for s in found]
        return np.min(open_, axis=0) if open_ else np.full(steps, np.inf)

    out = {b: np.ones(steps) for b in reference}
    queue, done = list(reference), set()
    while queue:
        start = queue.pop()
        for block in blocks:
            if start not in block or block in done:
                continue
            done.add(block)
            if len(block) > MOST_IN_A_LOOP:
                for bus in block - set(out):
                    out[bus] = out[start] * (best[bus] > 0.0)
                    queue.append(bus)
                continue
            inner = nx.DiGraph()
            inner.add_nodes_from(block)
            inner.add_edges_from(
                (a, b)
                for a in block
                for b in block
                if (a, b) in edges or (b, a) in edges
            )
            for bus in block - set(out):
                shares = [
                    np.prod([least(a, b) for a, b in zip(path, path[1:])], axis=0)
                    for path in nx.all_simple_paths(inner, start, bus)
                ]
                here = np.min(shares, axis=0)
                here = np.where(np.isfinite(here), here, 0.0)
                out[bus] = out[start] * here
                queue.append(bus)
    return out


def site_losses(
    n, electric, supply: Mapping, demand: Mapping, stores: Mapping = {}
) -> Losses | None:
    """``Losses`` of the ``electric`` buses of ``n``, or None where nothing on
    the way loses any power. ``supply``: MW per bus, that of
    ``stores`` apart; ``demand``: peak MW per bus."""
    buses = [str(b) for b in n.buses.index if str(b) in set(electric)]
    steps = len(n.snapshots)
    gives = {b: supply.get(b, 0.0) + stores.get(b, 0.0) for b in {*supply, *stores}}

    def behind(comp, name, bus):
        side = _side(n, comp, name, bus)
        if side is None:  # another way round leads past it
            return sum(demand.values())
        return min(
            sum(mw for b, mw in demand.items() if b in side),
            sum(mw for b, mw in gives.items() if b not in side),
        )

    shares = branch_shares(n, set(buses), behind)

    def loses(share) -> bool:
        return bool(((share > 0.0) & (share < 1.0)).any())

    if not any(loses(s) for w in shares.values() for s in w.values()):
        return None
    blocks, _all = _blocks(shares)
    meshes = [b for b in blocks if len(b) > MOST_IN_A_LOOP]
    unread = [b for b in meshes if any(loses(s) for w in shares.values() for x, s in w.items() if set(x) <= b)]  # fmt: skip
    shares = {
        branch: {
            way: (share > 0.0) * 1.0 if any(set(way) <= b for b in meshes) else share
            for way, share in ways.items()
        }
        for branch, ways in shares.items()
    }
    blocks, every = _blocks(shares)
    edges = {way: np.max(found, axis=0) for way, found in every.items()}
    # Joined without loss in every step, both ways.
    root = {b: b for b in buses}

    def find(b):
        while root[b] != b:
            b = root[b]
        return b

    for (a, b), share in edges.items():
        if (share == 1.0).all() and (np.asarray(edges.get((b, a), 0.0)) == 1.0).all():
            root[find(a)] = find(b)
    groups: dict = {}
    for b in buses:
        groups.setdefault(find(b), []).append(b)
    reference = min(
        groups.values(), key=lambda g: (-sum(supply.get(b, 0.0) for b in g), min(g))
    )
    into = _best(buses, edges, reference, steps)
    back = _best(buses, {(b, a): s for (a, b), s in edges.items()}, reference, steps)
    # Where a part has one way in, or several that lose the same, no second end.
    ends = [
        _worst(blocks, every, reference, best, turned)
        for turned, best in ((False, into), (True, back))
    ]

    def worst(bus):
        if bus not in ends[0]:
            return None
        two = ends[0][bus], ends[1][bus]
        same = np.allclose(two[0], into[bus]) and np.allclose(two[1], back[bus])
        return None if same else two

    parts = tuple(
        Part(frozenset(g), into[g[0]], back[g[0]], worst(g[0]))
        for g in sorted(groups.values(), key=min)
        if g is not reference
        and set(g) & {*gives, *demand}
        and not ((into[g[0]] == 1.0).all() and (back[g[0]] == 1.0).all())
    )
    resistive = tuple(
        name
        for (comp, name), ways in shares.items()
        if comp != "links" and any((s < 1.0).any() for s in ways.values())
    )
    if not parts and not unread:
        return None
    return Losses(
        frozenset(reference), parts, resistive, tuple(sorted(len(b) for b in unread))
    )


def _side(n, comp, name, bus: str) -> set | None:
    """The buses joined to ``bus``, one end of a branch, without it; None when
    its other end is among them."""
    row = getattr(n, comp).loc[name]
    near: dict = {}
    for other in BRANCHES:
        df = getattr(n, other)
        for x in df.index:
            if (other, x) != (comp, name):
                a, b = str(df.at[x, "bus0"]), str(df.at[x, "bus1"])
                near.setdefault(a, []).append(b)
                near.setdefault(b, []).append(a)
    seen, queue = {bus}, [bus]
    while queue:
        for b in near.get(queue.pop(), ()):
            if b not in seen:
                seen.add(b)
                queue.append(b)
    return None if {str(row["bus0"]), str(row["bus1"])} <= seen else seen
