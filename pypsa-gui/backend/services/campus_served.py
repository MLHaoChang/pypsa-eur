"""Which campus equipment serves only a plant (CAMPUS-DEPR-1, finance review of 2026-12-23).

The German table's lives apply to equipment with a use of its own. A cable that only connects a
plant is written off over that plant's life (BFH 14.04.2011, IV R 46/09), so it takes no default.
A battery counts as plant: the question is whether the item has a use after the plant has gone.
The campus file does not mark a plant's auxiliary load, so any load counts as site load here.
"""

from __future__ import annotations

import networkx as nx


def _groups(transformers: dict) -> dict[str, tuple[str, str]]:
    """``{"A+B": (hv bus, lv bus)}``: units between the same two buses, named as the investment table does."""
    by_pair: dict[frozenset, list[str]] = {}
    for name, t in transformers.items():
        by_pair.setdefault(frozenset((t["hv_bus"], t["lv_bus"])), []).append(name)
    return {
        "+".join(sorted(names)): (
            transformers[names[0]]["hv_bus"],
            transformers[names[0]]["lv_bus"],
        )
        for names in by_pair.values()
    }


def _compensation_bus(campus: dict) -> str:
    """As ``campus_reactive.compensation_bus``: behind the first transformer at the PCC, else the PCC."""
    pcc = campus["pcc"]["bus"]
    behind = (
        t["lv_bus"]
        for t in (campus.get("transformers") or {}).values()
        if t["hv_bus"] == pcc
    )
    return next(behind, pcc)


def _used_by(graph: nx.Graph, pcc: str, buses: set[str]) -> tuple[set, set]:
    """The buses and connections on a route from the PCC to one of ``buses``."""
    nodes, edges = set(), set()
    for bus in buses:
        nodes.add(bus)
        if bus == pcc or not nx.has_path(graph, pcc, bus):
            continue
        # A connection is on a simple route between two buses exactly when it is in one
        # biconnected component with a direct line between them.
        closed = graph.copy()
        closed.add_edge(pcc, bus)
        direct = frozenset((pcc, bus))
        for component in nx.biconnected_component_edges(closed):
            found = {frozenset(e) for e in component}
            if direct in found:
                nodes |= set().union(*found)
                edges |= found if graph.has_edge(pcc, bus) else found - {direct}
    return nodes, edges


def serving_only_plant(spec: dict, needs) -> set[str]:
    """The needs of the investment table (``cable X``, ``transformer A+B``, ``switchgear BUS``,
    ``reactive``) whose equipment is on a route to a plant and on none to a load.
    A need the campus file does not hold is left out: nothing is claimed about it."""
    campus = spec["campus"]
    pcc = campus["pcc"]["bus"]
    cables = {
        name: (c["from_bus"], c["to_bus"])
        for name, c in (campus.get("cables") or {}).items()
    }
    groups = _groups(campus.get("transformers") or {})
    graph = nx.Graph([*cables.values(), *groups.values()])
    graph.add_nodes_from([pcc, *(campus.get("buses") or {})])
    units = (campus.get("units") or {}).values()
    loads = _used_by(graph, pcc, {u["bus"] for u in units if u["kind"] == "load"})
    plants = _used_by(graph, pcc, {u["bus"] for u in units if u["kind"] != "load"})

    def only_plant(need: str) -> bool:
        kind, _, name = need.partition(" ")
        if kind in ("cable", "transformer"):
            ends = (cables if kind == "cable" else groups).get(name)
            where, at = 1, None if ends is None else frozenset(ends)
        else:
            where, at = 0, _compensation_bus(campus) if kind == "reactive" else name
        return at in plants[where] and at not in loads[where]

    return {need for need in needs if only_plant(need)}
