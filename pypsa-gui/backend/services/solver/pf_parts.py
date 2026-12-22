# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Run PyPSA's power flow on a network whose parts it cannot solve as they are (engine check E2-03).

PyPSA 1.1.2 books the power that balances a part of the network on that part's slack generator, and stops with
``KeyError: None`` on a part without one: a hydrogen or heat bus, or a site fed only by a link. It also stops with
``KeyError: 'Transformer'`` (or ``'Line'``) when one part has only the one branch type and another has the other.

``solve`` then runs the flow on a copy that has a neutral stand-in for what is missing, and copies the results back.
The stand-in generator has no power of its own, so what it delivers is what the part needs and nothing in it supplies.
The stand-in branch ends at an empty bus and carries nothing.
"""

from __future__ import annotations

import pandas as pd

from services.solve_snapshot import _copy as copy_solved

_NAME = "pf stand-in "


def _parts(n) -> list:
    n.determine_network_topology()
    return list(n.c.sub_networks.static["obj"])


def _fed_by_a_link(n, buses) -> str:
    """The bus that balances a part without a generator: the first one that a link delivers to, else the first."""
    active = n.links[n.links["active"].astype(bool)]
    fed = set(active["bus1"].astype(str))
    return next((str(b) for b in buses if str(b) in fed), str(buses[0]))


def solve(network, pf) -> tuple[object, list[dict]]:
    """``pf(network)``, on a repaired copy where PyPSA needs one; and the parts of several buses that no generator
    balances: the balancing bus, the number of buses, and the most power (MW) that it had to make up in an hour."""
    parts = _parts(network)
    # A part's own class lists a branch type once the network has a row of it.
    types = [c for c in ("Line", "Transformer") if not network.c[c].static.empty]
    missing = []
    for part in parts:
        own = set(part.branches_i(active_only=True).get_level_values(0))
        missing.append([c for c in types if own and c not in own])
    unbalanced = [part.c.generators.static.empty for part in parts]
    if not any(unbalanced) and not any(missing):
        return pf(network), []

    copy = copy_solved(network)
    names: dict[str, str] = {}
    for i, part in enumerate(parts):
        buses = list(part.buses_i())
        if unbalanced[i]:
            names[f"{_NAME}{i}"] = bus = _fed_by_a_link(network, buses)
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
    made_up = copy.generators_t.p.abs().max()
    fed = [
        {
            "bus": bus,
            "buses": len(part.buses_i()),
            "max_mw": float(made_up[f"{_NAME}{i}"]),
        }
        for i, part in enumerate(parts)
        if (bus := names.get(f"{_NAME}{i}")) is not None and len(part.buses_i()) > 1
    ]
    return result, fed


def _copy_outputs(source, target) -> None:
    for c in target.components:
        if c.static.empty or c.list_name == "sub_networks":
            continue
        d = c.defaults
        for attr in d.index[
            d["status"].astype(str).str.startswith("Output") & d["varying"].astype(bool)
        ]:
            values = source.c[c.name].dynamic.get(attr)
            if isinstance(values, pd.DataFrame):
                keep = values.columns.intersection(c.static.index)
                c.dynamic[attr] = values[keep].copy()
