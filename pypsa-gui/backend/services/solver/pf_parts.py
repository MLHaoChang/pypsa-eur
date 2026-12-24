# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Run PyPSA's power flow on a network whose parts it cannot solve as they are (engine check E2-03).

PyPSA 1.1.2 books the power that balances a part of the network on that part's slack generator, and stops with
``KeyError: None`` on a part without one: a hydrogen or heat bus, or a site fed only by a link. It also stops with
``KeyError: 'Transformer'`` (or ``'Line'``) when one part has only the one branch type and another has the other.

``solve`` then runs the flow on a copy that has a neutral stand-in for what is missing, and copies the results back.
The stand-in generator has no power of its own, so what it delivers is what the part needs and nothing in it supplies.
The stand-in branch ends at an empty bus and carries nothing.

A switched-off generator counts as none where a link or a storage delivers power to its part. Where nothing does,
the part keeps it: ``pf_seed.run_pf`` then refuses the flow by name when something there needs power.
"""

from __future__ import annotations

import pandas as pd

from services.solve_snapshot import _copy as copy_solved
from services.solver import inactive_parts

inactive_parts.install()

_NAME = "pf stand-in "


def _parts(n) -> list:
    n.determine_network_topology()
    return list(n.c.sub_networks.static["obj"])


def _delivered(n) -> pd.Series:
    """The power that the links deliver to each bus, summed over the snapshots: what the flow gives their ports."""
    links = n.links[n.links["active"].astype(bool)]
    total = pd.Series(0.0, index=n.buses.index)
    if links.empty:
        return total
    p0 = n.get_switchable_as_dense("Link", "p_set")[links.index]
    # A link that runs in reverse delivers to its bus0.
    reverse = (-p0).clip(lower=0.0).sum().groupby(links["bus0"].astype(str)).sum()
    total = total.add(reverse.reindex(total.index, fill_value=0.0))
    for port in [c[3:] for c in links.columns if c.startswith("bus") and c != "bus0"]:
        attr = "efficiency" if port == "1" else f"efficiency{port}"
        arrives = (p0 * n.get_switchable_as_dense("Link", attr)[links.index]).clip(
            lower=0.0
        )
        by_bus = arrives.sum().groupby(links[f"bus{port}"].astype(str)).sum()
        total = total.add(by_bus.reindex(total.index, fill_value=0.0))
    return total


def _balancing_bus(delivered: pd.Series, buses) -> str:
    """The bus that balances a part without a generator: the one that the links deliver most to, first by name."""
    at = delivered[sorted(buses)]
    return str(at.index[(at >= at.max() - 1e-6)][0])


def _lacks_a_generator(network, part, delivered: pd.Series) -> bool:
    """No generator in the part; or only switched-off ones, and something else delivers power to it."""
    generators = part.c.generators.static
    if generators.empty or generators["active"].astype(bool).any():
        return generators.empty
    buses = part.buses_i()
    if (delivered[buses] > 0).any():
        return True
    return any(
        (df["bus"].isin(buses) & df["active"].astype(bool)).any()
        for df in (network.storage_units, network.stores)
    )


def solve(network, pf) -> tuple[object, list[dict]]:
    """``pf(network)``, on a repaired copy where PyPSA needs one; and the parts that no generator balances: the
    balancing bus, the number of buses, and the power (MW) that it had to make up in each snapshot."""
    parts = _parts(network)
    # A part's own class lists a branch type once the network has a row of it.
    types = [c for c in ("Line", "Transformer") if not network.c[c].static.empty]
    missing = []
    for part in parts:
        own = set(part.branches_i(active_only=True).get_level_values(0))
        missing.append([c for c in types if own and c not in own])
    delivered = _delivered(network)
    unbalanced = [_lacks_a_generator(network, part, delivered) for part in parts]
    if not any(unbalanced) and not any(missing):
        return pf(network), []

    copy = copy_solved(network)
    names: dict[str, str] = {}
    for i, part in enumerate(parts):
        buses = list(part.buses_i())
        if unbalanced[i]:
            names[f"{_NAME}{i}"] = bus = _balancing_bus(delivered, buses)
            copy.add(
                "Generator",
                f"{_NAME}{i}",
                bus=bus,
                p_nom=0.0,
                p_set=0.0,
                control="Slack",
            )
        for c in missing[i]:
            end, v_nom = f"{_NAME}{c} {i}", float(network.buses.at[buses[0], "v_nom"])
            copy.add(
                "Bus", end, v_nom=v_nom, carrier=network.buses.at[buses[0], "carrier"]
            )
            copy.add(c, end, bus0=buses[0], bus1=end, x=0.1, r=0.0, s_nom=1.0)
    result = pf(copy)
    _copy_outputs(copy, network)
    _copy_slack_buses(copy, network, parts)
    fed = [
        {
            "bus": bus,
            "buses": len(part.buses_i()),
            "power": copy.generators_t.p[f"{_NAME}{i}"],
        }
        for i, part in enumerate(parts)
        if (bus := names.get(f"{_NAME}{i}")) is not None
    ]
    return result, fed


def _copy_slack_buses(source, target, parts) -> None:
    """The bus that balanced each part. The names of the parts may differ between the two, their buses don't."""
    for part in parts:
        bus = part.buses_i()[0]
        used = source.sub_networks.at[source.buses.at[bus, "sub_network"], "slack_bus"]
        target.sub_networks.at[target.buses.at[bus, "sub_network"], "slack_bus"] = used


def _copy_outputs(source, target) -> None:
    for c in target.components:
        d = c.defaults
        for attr in d.index[
            d["status"].astype(str).str.startswith("Output") & d["varying"].astype(bool)
        ]:
            values = source.c[c.name].dynamic.get(attr)
            if isinstance(values, pd.DataFrame):
                keep = values.columns.intersection(c.static.index)
                c.dynamic[attr] = values[keep].copy()
