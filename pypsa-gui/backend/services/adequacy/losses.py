"""
What cables and transformers lose on the way inside a site (E4-41).

The outage studies add demand and supply up without a network, so what a feeder
loses belonged to nobody. Here every bus gets the share of a MW that arrives on
the way to it and on the way back, measured from one part of the network, the
reference. A MW that a bus lacks then costs the reference ``1 / into`` MW, and a
MW it has left brings it ``back`` MW (GK A2 (14)).

**Net first, from the ends inwards.** A bus uses its own supply before anything
crosses its feeder. What it still lacks or has left goes to the bus it hangs on
(``Part.parent``), where it is netted again, and so on to the reference. So two
buses behind the same transformer help each other without paying its loss.

**What loses.** A Link with electricity at both ends, by its efficiency; a
converter between AC and DC is one. A Line or Transformer by its resistance,
with the share it loses at the largest flow it can have to carry: the smaller of
its rating and the larger of what the site behind it draws and what it sends out
(``behind`` in ``site_losses``). Losses grow with the square of the flow, so that is right at the
peak and too much in the other hours, whether or not the plan counts them. Links
that turn electricity into something else (a heat pump, a chiller, an
electrolyser) are demand, not losses.

**The reference** is the part joined without any loss that holds the most
supply, the same for the whole study.

A way without a loss joins its ends, but not where a poorer way stands beside it
and it can fail or is too small to carry all: then it is one of several ways.

**Several ways.** Which of them carries the power changes with the outages. The
share is that of the way that loses least; ``Part.worst`` has that of the open
way that loses most, for the upper end of a result. In a loop of more than
``MOST_IN_A_LOOP`` parts the ways can't all be gone through. The share is then 1,
as if nothing were lost in it, and ``worst`` that of the best way left with any
one of its branches out; ``Losses.meshes`` says so. Where that would take too long,
``worst`` is a share that no way falls below (``Losses.wide``).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping

import numpy as np

from services.adequacy.supply_reach import BRANCHES, _number, _per_hour, way_mw

#: Parts in a loop up to which every way through it is gone through.
MOST_IN_A_LOOP = 8
#: Up to which effort (about a microsecond each, over all larger loops of a site)
#: the poorest way with one branch out is looked for; past it every way counts as
#: that poor.
MOST_EFFORT = 5e6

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
    from the part it hangs on (``into``) and at it (``back``; 0 without a way)."""

    buses: frozenset
    into: np.ndarray
    back: np.ndarray
    #: The same two over the open way that loses most; None where it is no other.
    worst: tuple[np.ndarray, np.ndarray] | None = None
    #: Position in ``Losses.parts`` of the part it hangs on; None: the reference.
    parent: int | None = None


@dataclasses.dataclass(frozen=True, eq=False)
class Losses:
    reference: frozenset
    #: Every part before the one it hangs on.
    parts: tuple[Part, ...]
    #: Lines and transformers whose resistance the parts hold.
    resistive: tuple[str, ...] = ()
    #: Buses of each mesh whose losses only ``worst`` counts.
    meshes: tuple[int, ...] = ()
    #: Buses of each mesh too large for that (``MOST_EFFORT``): ``worst`` is a
    #: share that no way through it falls below.
    wide: tuple[int, ...] = ()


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
    is shut. ``behind(comp, name, way)``: the most MW such a branch can have to
    carry."""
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
                    most = min(float(mw.max()), behind(comp, name, way))
                    share[way] = max(1.0 - per_mw * most, 0.01)
            out[comp, str(name)] = {
                way: np.where(
                    mw > 0, share if comp == "links" else share.get(way, 1.0), 0.0
                )
                for way, mw in ways.items()
            }
    return out


def _best(nodes, edges: Mapping, start, steps: int) -> dict:
    """The largest share that arrives at each of ``nodes`` from ``start``, per
    step, over ``edges`` ``{(from, to): shares of the branches between them}``."""
    share = np.array([np.max(x, axis=0) for x in edges.values()])
    return _walk(nodes, list(edges), share.reshape(len(edges), steps), start)


def _walk(nodes, ways, share, start) -> dict:
    """``_best`` over ``ways`` with ``share`` (way x step), all steps at once."""
    best = {b: np.zeros(share.shape[1]) for b in nodes}
    out: dict = {}
    for (a, b), x in zip(ways, share):
        out.setdefault(a, []).append((b, x))
    best[start] = np.ones(share.shape[1])
    queue = [start]
    while queue:
        a = queue.pop(0)  # the newest would go the same ways again and again
        for b, x in out.get(a, ()):
            more = np.maximum(best[b], best[a] * x)
            if (more > best[b] + 1e-15).any():
                best[b] = more
                queue.append(b)
    return best


def _walk_by_step(nodes, ways, share, start) -> dict:
    """What ``_walk`` gives, one step after the other: quicker in a wide grid."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    at = {b: k for k, b in enumerate(nodes)}
    ends = [at[a] for a, _ in ways], [at[b] for _, b in ways]
    with np.errstate(divide="ignore"):  # a way that is shut is endless
        far = -np.log(share)
    size = len(at), len(at)
    found = [
        dijkstra(csr_matrix((x, ends), shape=size), indices=at[start]) for x in far.T
    ]
    arrives = np.exp(-np.array(found))
    return {b: arrives[:, k] for b, k in at.items()}


def _longest(nodes, edges: Mapping, start, steps: int) -> dict:
    """The smallest share of any open way from ``start`` that passes no part
    twice; 0 where there is none."""
    import networkx as nx

    graph = nx.DiGraph(list(edges))
    graph.add_nodes_from(nodes)
    least = {
        way: np.min([np.where(s > 0.0, s, np.inf) for s in shares], axis=0)
        for way, shares in edges.items()
    }
    out = {start: np.ones(steps)}
    for b in set(nodes) - {start}:
        found = [
            np.prod([least[way] for way in zip(path, path[1:])], axis=0)
            for path in nx.all_simple_paths(graph, start, b)
        ]
        here = np.min(found, axis=0) if found else np.full(steps, np.inf)
        out[b] = np.where(np.isfinite(here), here, 0.0)
    return out


def _one_out(nodes, edges: Mapping, start, steps: int, effort: float) -> tuple:
    """``(shares, effort left)``: the largest share that arrives with any one
    branch out, the smallest of those over all branches; one that leaves no way
    says nothing. None where that takes more than ``effort``."""
    rows = [(k, x) for k, shares in enumerate(edges.values()) for x in shares]
    every = np.array([x for shares in edges.values() for x in shares.values()])
    # Most steps are alike: each kind is gone through once.
    kinds, kind = every[:, :1], np.zeros(steps, dtype=int)
    if (every != kinds).any():
        kinds, kind = np.unique(every, axis=1, return_inverse=True)
    beside: dict = {}  # the rows of each way, and those of each branch
    of: dict = {None: []}
    for row, (k, name) in enumerate(rows):
        beside.setdefault(k, []).append(row)
        of.setdefault(name, []).append((k, row))

    many, runs = kinds.shape[1], len(of)
    at_once = runs * len(edges) * len(nodes) ** 0.5 * (4 + 0.003 * many)
    by_step = runs * (0.6 * len(edges) + many * (250 + 0.2 * len(edges)))
    effort -= min(at_once, by_step)
    if effort < 0:
        return None, effort
    walk = _walk if at_once <= by_step else _walk_by_step
    whole = np.array([kinds[beside[k]].max(axis=0) for k in range(len(edges))])
    out = {b: np.full(many, np.inf) for b in nodes}
    for gone in of.values():
        share = whole.copy()
        for k, row in gone:
            share[k] = kinds[[r for r in beside[k] if r != row]].max(axis=0, initial=0)
        for b, x in walk(nodes, list(edges), share, start).items():
            out[b] = np.minimum(out[b], np.where(x > 0.0, x, np.inf))
    return {b: np.where(np.isfinite(s), s, 0.0)[kind] for b, s in out.items()}, effort


def _least_of_any_way(nodes, edges: Mapping, start, steps: int) -> dict:
    """No way from ``start`` loses more: none enters a part twice, so its share
    is at least the product of the poorest open way into each part."""
    into = {b: np.ones(steps) for b in nodes}
    for (_, b), shares in edges.items():
        open_ = [np.where(s > 0.0, s, 1.0) for s in shares.values()]
        into[b] = np.minimum(into[b], np.min(open_, axis=0))
    least = np.prod([s for b, s in into.items() if b != start], axis=0)
    return dict.fromkeys(nodes, least)


def _turned(edges: Mapping) -> dict:
    return {(b, a): shares for (a, b), shares in edges.items()}


@dataclasses.dataclass(frozen=True, eq=False)
class _Loop:
    """Parts joined in a loop, or two by one way, entered at ``start``."""

    start: str
    nodes: frozenset
    below: frozenset  # its parts and all that hang on them, without ``start``


def _loops(nodes, ways, first) -> tuple[list, set]:
    """``(loops, roots)`` from ``first`` outwards; ``first``: in which order the
    parts are taken as the root of what they are joined to."""
    import networkx as nx

    graph = nx.Graph([way for way in ways if way[0] != way[1]])
    graph.add_nodes_from(nodes)
    of: dict = {}
    for block in nx.biconnected_components(graph):
        for b in block:
            of.setdefault(b, []).append(frozenset(block))
    out, roots, seen = [], set(), set()

    def below(start, block) -> frozenset:
        rest = graph.copy()
        rest.remove_node(start)
        inner = next(iter(block - {start}))
        return frozenset(nx.node_connected_component(rest, inner))

    for root in sorted(nodes, key=first):
        if root in seen:
            continue
        roots.add(root)
        seen.add(root)
        queue, done = [root], set()
        while queue:
            start = queue.pop(0)
            for block in of.get(start, ()):
                if block in done:
                    continue
                done.add(block)
                out.append(_Loop(start, block, below(start, block)))
                queue += sorted(block - {start})
                seen |= block
    return out, roots


def site_losses(
    n, electric, supply: Mapping, demand: Mapping, stores: Mapping = {}
) -> Losses | None:
    """``Losses`` of the ``electric`` buses of ``n``, or None where nothing on
    the way loses any power. ``supply``: MW per bus, that of
    ``stores`` apart; ``demand``: peak MW per bus."""
    buses = [str(b) for b in n.buses.index if str(b) in set(electric)]

    def loses(share) -> bool:
        return bool(((share > 0.0) & (share < 1.0)).any())

    # What loses at all, before the flows are known.
    plain = branch_shares(n, set(buses), lambda *_: float("inf"))
    if not any(loses(s) for w in plain.values() for s in w.values()):
        return None
    free = {x for x, ways in plain.items() if not any(map(loses, ways.values()))}
    unsure = {x for x in free if x[0] == "links" and x[1] in _may_fail(n)}
    if free - unsure:
        # How much each may have to carry, with all of them one of several ways.
        _first, behind = _found(n, buses, supply, demand, stores, plain, free)
        unsure |= {
            (comp, name)
            for comp, name in free - unsure
            for way, mw in way_mw(n, comp, name).items()
            if way in plain[comp, name]
            and float(mw.min()) < behind(way, lost=True) - 1e-9
        }
    apart = _beside_a_loss(buses, plain, unsure, loses)
    return _found(n, buses, supply, demand, stores, plain, apart)[0]


def _found(n, buses, supply, demand, stores, plain, apart) -> tuple:
    """``(Losses or None, behind)`` where the branches in ``apart`` join nothing;
    ``behind(way, lost)``: the most MW a branch may have to carry, with what is
    lost on the poorest way after it where ``lost``."""
    steps = len(n.snapshots)

    def loses(share) -> bool:
        return bool(((share > 0.0) & (share < 1.0)).any())

    node = _joined(buses, plain, apart)
    groups: dict = {}
    for b in buses:
        groups.setdefault(node[b], []).append(b)

    def total(of, parts):
        return sum(of.get(b, 0.0) for p in parts for b in groups[p])

    loops, roots = _loops(
        groups,
        {(node[a], node[b]) for w in plain.values() for a, b in w},
        lambda p: (-total(supply, [p]), p),
    )
    reference = min(groups, key=lambda p: (-total(supply, [p]), p))

    def poorest(p, loop=None, sent=False) -> float:
        """The share of a MW that arrives from the reference, or past ``loop``,
        at part ``p`` on the poorest way; ``sent``: from ``p`` to the reference."""
        out = 1.0
        while p in parent:
            if loop and p in loop.nodes and len(loop.nodes) == 2:
                break
            share = (worst.get(p) or (into[p], back[p]))[sent]
            out *= float(np.min(np.where(share > 0.0, share, 1.0)))
            if loop and p in loop.nodes:
                break
            p = parent[p]
        return out

    def behind(way, lost=False):
        """The larger of what the parts behind a branch draw and send out
        (GK A2); in a loop, all of it and what hangs on it."""
        pair = {node[b] for b in way}
        loop = next((x for x in loops if pair <= x.nodes), None)
        if loop is None:
            return 0.0  # beside a way without loss
        rest = set(groups) - loop.below
        draws, takes = total(demand, loop.below), total(demand, rest)
        if lost:
            draws = sum(total(demand, [p]) / poorest(p, loop) for p in loop.below)
            takes = sum(total(demand, [p]) / poorest(p) for p in rest)
            takes /= poorest(loop.start, sent=True)
        held = total(stores, loop.below)
        return max(draws + held, min(total(supply, loop.below) + held, takes))

    shares = branch_shares(n, set(buses), lambda _comp, _name, way: behind(way))
    into, back, worst, parent, meshes = {}, {}, {}, {}, []
    effort, wide = MOST_EFFORT, []
    for loop in loops:
        edges: dict = {}
        for branch, ways in shares.items():
            for (a, b), share in ways.items():
                way = node[a], node[b]
                if way[0] != way[1] and set(way) <= loop.nodes:
                    edges.setdefault(way, {})[branch] = share
        kinds = [(edges, into), (_turned(edges), back)]
        large = len(loop.nodes) > MOST_IN_A_LOOP
        ends, bound = [], False
        for found, out in kinds:
            lists = {way: list(x.values()) for way, x in found.items()}
            best = _best(loop.nodes, lists, loop.start, steps)
            if large:
                least, effort = _one_out(loop.nodes, found, loop.start, steps, effort)
                if least is None:
                    bound = True
                    least = _least_of_any_way(loop.nodes, found, loop.start, steps)
                    least = {b: s * (best[b] > 0.0) for b, s in least.items()}
                ends.append(least)
                best = {b: (s > 0.0) * 1.0 for b, s in best.items()}
            else:
                ends.append(_longest(loop.nodes, lists, loop.start, steps))
            out.update({b: s for b, s in best.items() if b != loop.start})
        if large and any(loses(s) for x in edges.values() for s in x.values()):
            size = sum(len(groups[p]) for p in loop.nodes)
            (wide if bound else meshes).append(size)
        for b in loop.nodes - {loop.start}:
            parent[b] = loop.start
            two = ends[0][b], ends[1][b]
            if not (np.allclose(two[0], into[b]) and np.allclose(two[1], back[b])):
                worst[b] = two
    # What nothing joins to the reference gets nothing from it and gives nothing.
    for p in roots - {reference}:
        into[p] = back[p] = np.zeros(steps)
        parent[p] = reference
    children: dict = {}
    for p, up in parent.items():
        children.setdefault(up, []).append(p)
    order: list = []

    def ends_first(p) -> bool:
        """Lists the parts on ``p`` that hold something, ends first."""
        held = [
            ends_first(c)
            for c in sorted(children.get(p, ()), key=lambda c: min(groups[c]))
        ]
        if not (any(held) or set(groups[p]) & {*supply, *stores, *demand}):
            return False
        if p != reference:
            order.append(p)
        return True

    ends_first(reference)
    at = {p: k for k, p in enumerate(order)}
    parts = tuple(
        Part(frozenset(groups[p]), into[p], back[p], worst.get(p), at.get(parent[p]))
        for p in order
    )
    if not any(loses(x) for p in parts for x in (p.into, p.back, *(p.worst or ()))):
        return None, behind
    resistive = tuple(
        name
        for (comp, name), ways in shares.items()
        if comp != "links" and any(loses(s) for s in ways.values())
    )
    found = Losses(
        frozenset(groups[reference]),
        parts,
        resistive,
        tuple(sorted(meshes)),
        tuple(sorted(wide)),
    )
    return found, behind


def _may_fail(n) -> set:
    """The Links that can be out in a study: by their outage data, and without
    any as well where a bus must stay on, since a feeder counts as out then."""
    from services.adequacy.eh_stages import _truthy
    from services.adequacy.occurrence import resolve_outage_params

    if n.links.empty:
        return set()
    found = resolve_outage_params(n, "links")
    known = found["source"] != "missing"
    out = known & ~(found["rate"] == 0.0)
    marks = n.buses.get("eh_critical")
    if marks is not None and any(map(_truthy, marks)):
        out |= ~known
    return {str(x) for x in found.index[out]}


def _beside_a_loss(buses, shares, unsure, loses) -> set:
    """Those of ``unsure``, branches without a loss that can fail or are too
    small, that have a poorer way beside them: they join nothing."""
    import networkx as nx

    if not unsure:
        return set()
    node = _joined(buses, shares, unsure)
    graph = nx.Graph()
    here: dict = {}
    for branch, ways in shares.items():
        for (a, b), share in ways.items():
            if node[a] != node[b]:
                pair = frozenset((node[a], node[b]))
                graph.add_edge(node[a], node[b])
                here.setdefault(pair, set()).add((branch, loses(share)))
    out = set()
    for block in nx.biconnected_components(graph):
        inside = set().union(*(x for pair, x in here.items() if pair <= block))
        if any(lossy for _branch, lossy in inside):
            out |= {branch for branch, _lossy in inside} & unsure
    return out


def _joined(buses, shares, apart=frozenset()) -> dict:
    """``{bus: the first of the buses it is joined to}`` without a loss in every
    step, both ways, by a branch that is not in ``apart``."""
    free = {
        way
        for branch, ways in shares.items()
        if branch not in apart
        for way, share in ways.items()
        if (share == 1.0).all()
    }
    near: dict = {}
    for a, b in free:
        if (b, a) in free:
            near.setdefault(a, []).append(b)
    out: dict = {}
    for b in sorted(buses):
        queue = [] if b in out else [b]
        while queue:
            x = queue.pop()
            if x not in out:
                out[x] = b
                queue += near.get(x, [])
    return out
