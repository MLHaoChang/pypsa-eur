"""
Keep switched-off parts out of PyPSA's topology and solve.

PyPSA 1.1.2 counts some parts with ``active=False`` (e2e-2026-12-22 grid audit):

- without an investment period, ``determine_network_topology`` leaves a
  switched-off line or transformer in its sub-network, so a loop through it
  gets a Kirchhoff constraint over a flow that has no variable: the solve is
  infeasible, or "optimal" with wrong flows. It also takes a switched-off
  generator as the slack and turns the user's own Slack into PV (issue 01).
- ``optimize`` builds the energy balance of the stores when there is a store,
  switched on or not, and raises ``IndexError`` when none is on (issue 30).

``install`` corrects both for every network in the process, copies included, once.

The app has the same code in ``services/solver/inactive_parts.py``: its desktop
build ships without gridspine, and gridspine runs without the app. The app's
``tests/test_inactive_parts_copies.py`` keeps the two the same.
"""

from __future__ import annotations

import functools
from collections.abc import Iterator
from contextlib import contextmanager

import pandas as pd
import pypsa
from pypsa.network.power_flow import find_cycles
from pypsa.optimization import optimize as pypsa_optimize
from scipy.sparse import csgraph


def install() -> None:
    """
    Wrap ``pypsa.Network.determine_network_topology`` and the stores' energy
    balance of ``optimize``, once per process.

    Call it at import from every module that solves or reads the topology and
    does not import one that does. Not from ``services/__init__``: the
    live-parse sandbox child must never load PyPSA.
    """
    original = pypsa.Network.determine_network_topology
    if getattr(original, "hides_inactive_parts", False):
        return

    @functools.wraps(original)
    def determine_network_topology(
        self, investment_period=None, skip_isolated_buses=False
    ):
        controls = _active_controls(self, investment_period, skip_isolated_buses)
        with controls as (_, promoted):
            result = original(self, investment_period, skip_isolated_buses)
            # With a period PyPSA drops the inactive branches itself.
            if investment_period is None and _drop_inactive_branches(self):
                for sub_network in self.c.sub_networks.static.obj:
                    find_cycles(sub_network)
        # As PyPSA leaves it when it picks a slack itself.
        self.c.generators.static.loc[promoted, "control"] = "Slack"
        return result

    determine_network_topology.hides_inactive_parts = True
    determine_network_topology.pypsa_original = original
    pypsa.Network.determine_network_topology = determine_network_topology
    pypsa_optimize.define_store_constraints = _store_constraints(
        pypsa_optimize.define_store_constraints
    )


def _store_constraints(original):
    if getattr(original, "leaves_out_stores_that_are_off", False):
        return original

    @functools.wraps(original)
    def define_store_constraints(n, sns):
        if not n.c.stores.active_assets.empty:
            original(n, sns)

    define_store_constraints.leaves_out_stores_that_are_off = True
    return define_store_constraints


def pypsa_topology(n) -> None:
    """PyPSA's own topology step, for reading what was recorded before ``install``."""
    pypsa.Network.determine_network_topology.pypsa_original(n)


def _drop_inactive_branches(n) -> bool:
    """Take the inactive passive branches out of their sub-networks."""
    dropped = False
    for name in n.passive_branch_components:
        c = n.c[name]
        inactive = c.static.index.get_level_values("name").isin(c.inactive_assets)
        if inactive.any():
            # The column's default. PyPSA writes NaN with a period, which
            # would leave a mixed text and number column to save.
            c.static.loc[inactive, "sub_network"] = ""
            dropped = True
    return dropped


def _inactive(n, name: str) -> pd.Index:
    static = n.c[name].static
    return static.index[~static["active"].astype(bool)]


def _islands(n, investment_period=None) -> pd.Series:
    """Island number per bus over the active lines and transformers."""
    adjacency = n.adjacency_matrix(
        branch_components=n.passive_branch_components,
        investment_period=investment_period,
        return_dataframe=True,
    )
    _, labels = csgraph.connected_components(adjacency.values, directed=False)
    return pd.Series(labels, adjacency.index)


@contextmanager
def _overridden(n, changes) -> Iterator[None]:
    """Set each ``(component, rows, columns, value)`` and put the old values back."""
    undo = []
    try:
        for name, rows, columns, value in changes:
            if len(rows):
                static = n.c[name].static
                undo.append((name, rows, columns, static.loc[rows, columns].copy()))
                static.loc[rows, columns] = value
        yield
    finally:
        for name, rows, columns, before in reversed(undo):
            n.c[name].static.loc[rows, columns] = before


@contextmanager
def _active_controls(
    n, investment_period=None, skip_isolated_buses=False
) -> Iterator[tuple[list, list]]:
    """
    Let PyPSA read ``control`` from the active generators only.

    It takes the first generator of an island without a Slack, active or not.
    So the inactive ones become PQ, and an island without an active Slack gets
    its first active generator as Slack, for the call. Like PyPSA, it marks that
    generator in every scenario, and passes over a bus on its own when asked to.

    Yields the buses of each island whose generators are all inactive (PyPSA
    still needs one there as the slack), and the generators it made Slack.

    A storage unit's ``control`` needs nothing: PyPSA never reads it.
    """
    inactive = _inactive(n, "Generator")
    promoted, sourceless = [], []
    if len(inactive):
        generators = n.c.generators.static
        island = _islands(n, investment_period)
        names = generators.index.get_level_values("name")
        for number, group in generators.groupby(generators["bus"].map(island)):
            if skip_isolated_buses and (island == number).sum() == 1:
                continue
            active = group[group["active"].astype(bool)]
            if active.empty:
                sourceless.append(island.index[island == number])
            elif not (active["control"] == "Slack").any():
                first = active.index.get_level_values("name")[0]
                promoted += list(generators.index[names == first])
    changes = [
        ("Generator", inactive, ["control"], "PQ"),
        ("Generator", promoted, ["control"], "Slack"),
    ]
    with _overridden(n, changes):
        yield sourceless, promoted
