"""Keep switched-off parts out of PyPSA's topology and power flow.

PyPSA 1.1.2 counts some parts with ``active=False`` (e2e-2026-12-22 grid audit,
issues 01 and 02):

- without an investment period, ``determine_network_topology`` leaves a
  switched-off line or transformer in its sub-network, so a loop through it
  gets a Kirchhoff constraint over a flow that has no variable: the solve is
  infeasible, or "optimal" with wrong flows. It also takes a switched-off
  generator as the slack and turns the user's own Slack into PV. ``install``
  corrects both for every network in the process, copies included.
- ``pf`` and ``lpf`` read the admittance of every shunt, the ``control`` of
  every generator and the ``p_set`` of every link. ``without_inactive`` hides
  the switched-off ones for one call.
- ``optimize`` builds the energy balance of the stores when there is a store,
  switched on or not, and raises ``IndexError`` when none is on (issue 30).
  ``install`` leaves that step out then.
- ``optimize`` writes the on/off limits of every on/off unit, and raises
  ``KeyError`` for one that is not in the model; ``statistics.opex`` reads the
  start-ups of each and then gives no operating cost at all for the class
  (E3-12). ``install`` leaves the units never in service out of ``committables``.
- The limits of units sized in whole modules stop the same way. ``install``
  leaves those never in service out of ``modulars``.
- ``optimize`` writes the ramp limits for every unit too, and raises
  ``ValueError``. ``install`` gives that step the units in service only.
- ``optimize`` reads the quadratic cost of every part, and raises ``KeyError``
  for one that is not in the model. ``install`` gives the objective the parts
  in service only, for the kinds that have such a cost.

The canaries in ``tests/test_inactive_parts.py``, ``tests/test_all_stores_off.py`` and
``tests/test_switched_off_on_off_units.py`` fail once PyPSA fixes these.
"""

from __future__ import annotations

import copy
import functools
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import numpy as np
import pandas as pd
import pypsa
from pypsa.common import as_index
from pypsa.components.components import Components
from pypsa.network.power_flow import find_cycles
from pypsa.optimization import optimize as pypsa_optimize
from scipy.sparse import csgraph

#: Least output (MW, Mvar) of a switched-off slack unit that counts as serving
#: something: a balanced island leaves it the solver's and the flow's rounding.
SOURCELESS_TOL = 1e-3


def install() -> None:
    """Wrap ``pypsa.Network.determine_network_topology``, the stores' energy
    balance, on/off limits and ramp limits of ``optimize`` and the components'
    ``committables`` and ``modulars``, once per process.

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
    pypsa_optimize.define_ramp_limit_constraints = _in_service_only(
        pypsa_optimize.define_ramp_limit_constraints
    )
    pypsa_optimize.define_objective = _objective(pypsa_optimize.define_objective)
    Components.committables = _units_in_service(Components.committables)
    Components.modulars = _units_in_service(Components.modulars)


def _units_in_service(original: property) -> property:
    @functools.wraps(original.fget)
    def in_service(c) -> pd.Index:
        units = original.fget(c)
        # The ramp rows read a component of a few columns, without ``active`` (`committable_ramp`).
        return (
            units.difference(c.inactive_assets, sort=False)
            if "active" in c.static
            else units
        )

    return property(in_service)


class _WithoutIdle:
    """``n`` with some components replaced by copies that lack the units that are never in service. What a step sets
    on it is set on ``n``."""

    def __init__(self, n, *names):
        components = type(n.c)(n.c)
        for name in names:
            c = copy.copy(n.c[name])
            idle = c.static.index.get_level_values("name").isin(c.inactive_assets)
            c.static = c.static[~idle]
            c.da = type(c.da)(c)  # it reads the component it was made for
            components[c.list_name] = c
        self.__dict__.update(_n=n, components=components, c=components)

    def __getattr__(self, name):
        return getattr(self._n, name)

    def __setattr__(self, name, value):
        setattr(self._n, name, value)


def _in_service_only(original):
    @functools.wraps(original)
    def step(n, sns, component, attr):
        if len(n.c[component].inactive_assets):
            n = _WithoutIdle(n, component)
        return original(n, sns, component, attr)

    return step


def _objective(original):
    @functools.wraps(original)
    def define_objective(n, *args, **kwargs):
        priced = [
            c.name
            for c in n.components
            if "marginal_cost_quadratic" in c.static and len(c.inactive_assets)
        ]
        return original(_WithoutIdle(n, *priced) if priced else n, *args, **kwargs)

    return define_objective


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
    """Let PyPSA read ``control`` from the active generators only.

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


def _to_serve(n, buses: pd.Index) -> list[str]:
    """Active loads, storage units, stores and links on ``buses``."""
    found = []
    for name in ("Load", "StorageUnit", "Store", "Link"):
        static = n.c[name].static
        ports = [col for col in static.columns if re.fullmatch(r"bus\d*", col)]
        on = static[ports].isin(buses).any(axis=1) & static["active"].astype(bool)
        found += [f"{name} '{part}'" for part in static.index[on]]
    return found


def _zero_inactive(
    n, snapshots, is_result: Callable[[pd.DataFrame, str], bool]
) -> None:
    """Set the series of every inactive part to 0 where ``is_result(defaults, attribute)``."""
    sns = as_index(n, snapshots, "snapshots")
    for c in n.components:
        if c.static.empty or "active" not in c.static:
            continue
        inactive = _inactive(n, c.name)
        if inactive.empty:
            continue
        for attr, out in c.dynamic.items():
            if is_result(c.defaults, attr):
                out.loc[sns, out.columns.intersection(inactive)] = 0.0


def zero_inactive_output(n, snapshots=None) -> None:
    """Set the flow results (p, q, p0, q1, ...) of every inactive part to 0.

    PyPSA resets only the active parts, so an old value would read as a result
    of this flow. On a generator it would count: PyPSA adds the slack's share to
    what is there, an old value or that of a seeding ``lpf()``.
    """
    _zero_inactive(n, snapshots, lambda _, attr: re.fullmatch(r"[pq]\d*", attr))


def zero_inactive_results(n, snapshots=None) -> None:
    """Set every result series of every inactive part to 0, after a solve that succeeded.

    PyPSA writes the results of the active parts only, so a part switched off
    since the last solve would keep its old ones, prices and storage levels
    included. It also writes the demand of a load that is off. The size of a part
    that is off and may be sized is 0, as after a first solve; a fixed one stays.
    """
    for c in n.components:
        for sizable in c.static.columns[
            c.static.columns.str.endswith("_nom_extendable")
        ]:
            off = _inactive(n, c.name).intersection(c.static.index[c.static[sizable]])
            c.static.loc[off, sizable.replace("_extendable", "_opt")] = 0.0
    _zero_inactive(
        n,
        snapshots,
        lambda defaults, attr: (
            attr in defaults.index
            and str(defaults.at[attr, "status"]).startswith("Output")
        ),
    )


def _converged(n, buses: pd.Index, pf_result) -> pd.Series | None:
    """Whether the island converged, per snapshot; None when that is unreadable."""
    try:
        flags = pf_result["converged"][n.buses.at[buses[0], "sub_network"]]
    except (KeyError, TypeError):
        return None
    if not all(isinstance(ok, bool | np.bool_) for ok in flags):
        return None
    return flags.astype(bool)


class Unserved(ValueError):
    """An island needed a generator that is out. ``generator``, ``bus``, ``parts`` and ``figures`` name it for a
    caller with other words for "out" (`pf_stages`: not in service in that investment period)."""

    def __init__(self, text: str, generator: str, bus: str, parts: str, figures: str):
        super().__init__(text)
        self.generator, self.bus, self.parts, self.figures = (
            generator,
            bus,
            parts,
            figures,
        )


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
        parts = f"{', '.join(to_serve[:3])}{'...' if len(to_serve) > 3 else ''}"
        raise Unserved(
            f"Generator '{units[0]}' and every other generator on the island of bus "
            f"'{buses[0]}' are switched off, but {parts} would need up to {figures} from "
            "them. Switch a generator on there, or switch those parts off.",
            str(units[0]),
            str(buses[0]),
            parts,
            figures,
        )


@contextmanager
def standing(n, period: int) -> Iterator[None]:
    """Switch off, for the block, every part that does not stand in investment ``period``. PyPSA's power flow reads
    ``active`` alone, so it would count a part before its build year and after its life. ``active`` is an input:
    the caller holds the network's lock, and the old values are back afterwards, also after an error."""
    # Imported here: the module is read by PyPSA-only callers.
    from services.adequacy.activity import active_mask

    changes = []
    for c in n.components:
        if c.static.empty or "active" not in c.static:
            continue
        mask = active_mask(n, c.name, period).reindex(c.static.index, fill_value=False)
        off = c.static.index[c.static["active"].astype(bool) & ~mask.astype(bool)]
        changes.append((c.name, off, "active", False))
    with _overridden(n, changes):
        yield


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
