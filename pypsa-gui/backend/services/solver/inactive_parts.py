"""Keep switched-off parts out of PyPSA's topology and power flow.

PyPSA 1.1.2 counts some parts with ``active=False`` (e2e-2026-12-22 grid audit,
issues 01 and 02):

- without an investment period, ``determine_network_topology`` leaves a
  switched-off line or transformer in its sub-network, so a loop through it
  gets a Kirchhoff constraint over a flow that has no variable: the solve is
  infeasible, or "optimal" with wrong flows. ``install`` corrects that for every
  network in the process, copies included.
- ``pf`` and ``lpf`` read the admittance of every shunt, the ``control`` of
  every generator and the ``p_set`` of every link. ``without_inactive`` hides
  the switched-off ones for one call.

The canary in ``tests/test_inactive_parts.py`` fails once PyPSA fixes the first.
"""

from __future__ import annotations

import functools
from collections.abc import Iterator
from contextlib import contextmanager

import pandas as pd
import pypsa
from pypsa.network.power_flow import find_cycles
from scipy.sparse import csgraph


def install() -> None:
    """Wrap ``pypsa.Network.determine_network_topology``, once per process.

    Call it at import from every module that solves or reads the topology and
    does not import one that does. Not from ``services/__init__``: the
    live-parse sandbox child must never load PyPSA.
    """
    original = pypsa.Network.determine_network_topology
    if hasattr(original, "__wrapped__"):
        return

    @functools.wraps(original)
    def determine_network_topology(
        self, investment_period=None, skip_isolated_buses=False
    ):
        result = original(self, investment_period, skip_isolated_buses)
        if investment_period is not None:
            return result  # PyPSA drops the inactive branches itself
        dead = False
        for name in self.passive_branch_components:
            c = self.c[name]
            off = c.static.index.get_level_values("name").isin(c.inactive_assets)
            if off.any():
                # The column's default. PyPSA writes NaN with a period, which
                # would leave a mixed text and number column to save.
                c.static.loc[off, "sub_network"] = ""
                dead = True
        if dead:
            for sub_network in self.c.sub_networks.static.obj:
                find_cycles(sub_network)
                sub_network.find_bus_controls()
        return result

    pypsa.Network.determine_network_topology = determine_network_topology


def _islands(n) -> pd.Series:
    """Island number per bus over the active lines and transformers."""
    adjacency = n.adjacency_matrix(
        branch_components=n.passive_branch_components, return_dataframe=True
    )
    _, labels = csgraph.connected_components(adjacency.values, directed=False)
    return pd.Series(labels, adjacency.index)


def _unserved(n, buses: pd.Index) -> list[str]:
    """Active loads, storage units, stores and links on ``buses``."""
    found = []
    for name in ("Load", "StorageUnit", "Store", "Link"):
        static = n.c[name].static
        ports = [col for col in static.columns if col.startswith("bus")]
        on = static[ports].isin(buses).any(axis=1) & static["active"].astype(bool)
        found += [f"{name} '{part}'" for part in static.index[on]]
    return found


@contextmanager
def without_inactive(n) -> Iterator[list[str]]:
    """Run ``n.lpf`` or ``n.pf`` as if the switched-off parts were removed.

    Inactive shunts get g = b = 0, inactive links p_set = 0 and inactive
    generators control PQ. PyPSA takes the first generator of an island without
    a Slack, on or off, so such an island gets its first active one as Slack.
    A storage unit's ``control`` needs nothing: PyPSA never reads it.

    Yields the first bus of each island whose generators are all off and that
    has nothing to serve: PyPSA needs a generator there, so a switched-off one
    stays the slack, and its p and q are set to 0 after the call. An island
    whose generators are all off and that does have something to serve is
    refused with a ``ValueError``.

    The changed inputs are restored on exit, also when the call raises.
    """
    undo: list = []

    def put(name: str, index, columns: list[str], value) -> None:
        if len(index):
            static = n.c[name].static
            undo.append((name, index, columns, static.loc[index, columns].copy()))
            static.loc[index, columns] = value

    def off(name: str) -> pd.Index:
        static = n.c[name].static
        return static.index[~static["active"].astype(bool)]

    # Before any input changes: a refusal leaves the network as it was.
    dead_generators = off("Generator")
    generators = n.c.generators.static
    promoted: list[str] = []
    sourceless: list[str] = []
    if len(dead_generators):
        island = _islands(n)
        for number, group in generators.groupby(generators["bus"].map(island)):
            active = group[group["active"].astype(bool)]
            if active.empty:
                buses = island.index[island == number]
                unserved = _unserved(n, buses)
                if unserved:
                    raise ValueError(
                        f"Generator '{group.index[0]}' and every other generator on "
                        f"the island of bus '{buses[0]}' are switched off, so nothing "
                        f"can supply {unserved[0]}"
                        + (
                            f" and {len(unserved) - 1} more"
                            if len(unserved) > 1
                            else ""
                        )
                        + ". Switch a generator on there, or switch those parts off."
                    )
                sourceless.append(str(buses[0]))
            elif not (active["control"] == "Slack").any():
                promoted.append(active.index[0])

    links_p_set = n.c.links.dynamic["p_set"]
    dead_series = links_p_set.columns.intersection(off("Link"))
    try:
        put("ShuntImpedance", off("ShuntImpedance"), ["g", "b"], 0.0)
        put("Link", off("Link"), ["p_set"], 0.0)
        if len(dead_series):
            n.c.links.dynamic["p_set"] = links_p_set.assign(
                **dict.fromkeys(dead_series, 0.0)
            )
        put("Generator", dead_generators, ["control"], "PQ")
        put("Generator", pd.Index(promoted), ["control"], "Slack")
        yield sourceless
        for attr in ("p", "q"):
            out = n.c.generators.dynamic[attr]
            out[out.columns.intersection(dead_generators)] = 0.0
    finally:
        n.c.links.dynamic["p_set"] = links_p_set
        for name, index, columns, before in reversed(undo):
            n.c[name].static.loc[index, columns] = before
