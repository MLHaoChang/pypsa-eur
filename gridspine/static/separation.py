# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
What the loss of one branch leaves on the grid, and which buses it unearths.

The island study opens the campus at its connection point and keeps every
element. When the campus separates because a branch is lost, that branch is
gone, and so is all that stays on its grid side (E8-41). The study covers
such a loss only when nothing of the site stays there and the island does not
lose its earthing with it.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import NamedTuple

from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import refuse_built
from gridspine.static.branch_years import at_period
from gridspine.static.contingency_set import branch_contingencies, take_out
from gridspine.static.island_sc_seq import earth_zone, sequence_net
from gridspine.static.switches import dead_buses


class Separation(NamedTuple):
    #: The units, compensation and earthing transformers that stay on the grid.
    grid_side: tuple
    #: The separated buses that lose their path to earth with the branch and all on its grid side,
    #: the grid's own neutral included. Gensets are left out: they may not run yet.
    unearthed: tuple


def _earthed(campus, island) -> set:
    sn = sequence_net(campus, {}, island=island)
    return {b for b in sn.buses if earth_zone(sn, sn.node[b])[0]}


def separation(campus, outage: str) -> Separation:
    """The ``Separation`` by the loss of branch ``outage`` (its N-1 name). ``campus`` is not changed."""
    refuse_built(campus)
    n1 = branch_contingencies(campus.net).set_index("contingency_id")
    if outage not in n1.index:
        raise ContractError(
            f"outage {outage!r} is not a branch in service of the campus"
        )
    net = copy.deepcopy(campus.net)
    take_out(net, n1.at[outage, "element_type"], int(n1.at[outage, "element_index"]))
    dead = dead_buses(net)
    off = {str(net.bus.at[b, "name"]) for b in dead}
    held = [
        str(name)
        for table in (campus.units, campus.compensation, campus.earthing_transformers)
        for name, bus in zip(table.index, table["bus"].astype(str))
        if bus not in off
    ]
    for table, ends in (
        ("line", ("from_bus", "to_bus")),
        ("trafo", ("hv_bus", "lv_bus")),
    ):
        rows = net[table]
        rows.loc[~rows[list(ends)].isin(dead).any(axis=1), "in_service"] = False
    ets = campus.earthing_transformers
    left = dataclasses.replace(
        campus, net=net, earthing_transformers=ets[ets["bus"].astype(str).isin(off)]
    )
    return Separation(
        tuple(sorted(held)),
        tuple(
            sorted((_earthed(campus, island=False) - _earthed(left, island=True)) & off)
        ),
    )


def separations(campus, outage: str, periods) -> list[Separation]:
    """
    The ``Separation`` by the loss of ``outage`` in each of ``periods`` in
    which it cuts buses off; one, whatever the period, where no branch has
    build years.
    """
    refuse_built(campus, all_periods=True)
    if not campus.branch_years:
        return [separation(campus, outage)]
    out = []
    for period in periods:
        here = at_period(campus, period)
        n1 = branch_contingencies(here.net).set_index("contingency_id")
        if outage not in n1.index:
            continue
        net = copy.deepcopy(here.net)
        take_out(
            net, n1.at[outage, "element_type"], int(n1.at[outage, "element_index"])
        )
        if dead_buses(net) - dead_buses(here.net):
            out.append(separation(here, outage))
    if not out:
        raise ContractError(
            f"outage {outage!r} cuts no bus off in the periods {list(periods)}"
        )
    return out
