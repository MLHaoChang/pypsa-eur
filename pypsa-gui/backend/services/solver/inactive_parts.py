"""Keep switched-off parts out of PyPSA's topology and power flow.

PyPSA 1.1.2 counts some parts with ``active=False`` (e2e-2026-12-22 grid audit,
issues 01 and 02):

- without an investment period, ``determine_network_topology`` leaves a
  switched-off line or transformer in its sub-network, so a loop through it
  gets a Kirchhoff constraint over a flow that has no variable: the solve is
  infeasible, or "optimal" with wrong flows. It also takes a switched-off
  generator as the slack and turns the user's own Slack into PV. ``install``
  corrects both for every network in the process, copies included. It is
  gridspine's, so that a driver run without the app has it too.
- ``pf`` and ``lpf`` read the admittance of every shunt, the ``control`` of
  every generator and the ``p_set`` of every link. ``without_inactive`` hides
  the switched-off ones for one call.
- ``optimize`` builds the energy balance of the stores when there is a store,
  switched on or not, and raises ``IndexError`` when none is on (issue 30).
  ``install`` leaves that step out then.

The canaries in ``tests/test_inactive_parts.py`` and ``tests/test_all_stores_off.py``
fail once PyPSA fixes the loops and the stores.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager

import numpy as np
import pandas as pd
from pypsa.common import as_index

from gridspine.producers.inactive_parts import (
    _active_controls,
    _inactive,
    _overridden,
    install,
    pypsa_topology,
)

__all__ = [
    "install",
    "pypsa_topology",
    "refuse_unserved",
    "without_inactive",
    "zero_inactive_output",
]

#: Least output (MW, Mvar) of a switched-off slack unit that counts as serving
#: something: a balanced island leaves it the solver's and the flow's rounding.
SOURCELESS_TOL = 1e-3


def _to_serve(n, buses: pd.Index) -> list[str]:
    """Active loads, storage units, stores and links on ``buses``."""
    found = []
    for name in ("Load", "StorageUnit", "Store", "Link"):
        static = n.c[name].static
        ports = [col for col in static.columns if re.fullmatch(r"bus\d*", col)]
        on = static[ports].isin(buses).any(axis=1) & static["active"].astype(bool)
        found += [f"{name} '{part}'" for part in static.index[on]]
    return found


def zero_inactive_output(n, snapshots=None) -> None:
    """Set the flow results (p, q, p0, q1, ...) of every inactive part to 0.

    PyPSA resets only the active parts, so an old value would read as a result
    of this flow. On a generator it would count: PyPSA adds the slack's share to
    what is there, an old value or that of a seeding ``lpf()``.
    """
    sns = as_index(n, snapshots, "snapshots")
    for c in n.components:
        if c.static.empty or "active" not in c.static:
            continue
        inactive = _inactive(n, c.name)
        if inactive.empty:
            continue
        for attr, out in c.dynamic.items():
            if re.fullmatch(r"[pq]\d*", attr):
                out.loc[sns, out.columns.intersection(inactive)] = 0.0


def _converged(n, buses: pd.Index, pf_result) -> pd.Series | None:
    """Whether the island converged, per snapshot; None when that is unreadable."""
    try:
        flags = pf_result["converged"][n.buses.at[buses[0], "sub_network"]]
    except (KeyError, TypeError):
        return None
    if not all(isinstance(ok, bool | np.bool_) for ok in flags):
        return None
    return flags.astype(bool)


def refuse_unserved(n, sourceless: list[pd.Index], pf_result, x_tol=0.0) -> None:
    """Raise a ``ValueError`` when an island needed its switched-off slack unit.

    ``sourceless`` comes from ``without_inactive`` and ``pf_result`` from the
    ``n.pf`` made inside it. An island with nothing to serve passes: its line
    charging or shunt is not energised. So does one a link or a storage unit
    balances. Only converged snapshots count. A convergence flag or an output
    that cannot be read is refused, never taken as balanced.
    """
    generators = n.c.generators
    for buses in sourceless:
        to_serve = _to_serve(n, buses)
        if not to_serve:
            continue
        units = generators.static.index[generators.static["bus"].isin(buses)]
        needs = {"MW": np.nan, "Mvar": np.nan}
        flags = _converged(n, buses, pf_result)
        if flags is not None:
            for attr, unit in (("p", "MW"), ("q", "Mvar")):
                out = generators.dynamic[attr].reindex(columns=units)
                out = out.loc[flags.index[flags]].abs().to_numpy()
                needs[unit] = out.max(initial=0.0)
        limit = max(SOURCELESS_TOL, x_tol)
        if all(need <= limit for need in needs.values()):
            continue
        figures = " and ".join(
            f"{need:.3g} {unit}" if np.isfinite(need) else f"an unknown {unit}"
            for unit, need in needs.items()
        )
        raise ValueError(
            f"Generator '{units[0]}' and every other generator on the island of bus "
            f"'{buses[0]}' are switched off, but {', '.join(to_serve[:3])}"
            f"{'...' if len(to_serve) > 3 else ''} would need up to {figures} from "
            "them. Switch a generator on there, or switch those parts off."
        )


@contextmanager
def without_inactive(n, snapshots=None) -> Iterator[list[pd.Index]]:
    """Run ``n.lpf`` or ``n.pf`` as if the switched-off parts were removed.

    Inactive shunts get g = b = 0, inactive links p_set = 0, and
    ``_active_controls`` keeps inactive generators from holding a voltage. The
    changed inputs are restored on exit, also when the call raises.

    Yields the buses of each island whose generators are all switched off, for
    ``refuse_unserved``. The flow results of every inactive part are 0 afterwards.
    """
    links = n.c.links.dynamic
    p_set = links["p_set"]
    hidden = p_set.copy()
    hidden[hidden.columns.intersection(_inactive(n, "Link"))] = 0.0
    changes = [
        ("ShuntImpedance", _inactive(n, "ShuntImpedance"), ["g", "b"], 0.0),
        ("Link", _inactive(n, "Link"), ["p_set"], 0.0),
    ]
    with _active_controls(n) as (sourceless, _), _overridden(n, changes):
        zero_inactive_output(n, snapshots)
        links["p_set"] = hidden
        try:
            yield sourceless
        finally:
            links["p_set"] = p_set
        zero_inactive_output(n, snapshots)
