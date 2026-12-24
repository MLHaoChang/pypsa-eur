# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Which Loads a grid connection supplies (E6-19). The grid checks of the sizing loop and the reactive rows of the
solve both read it, so the two never judge a different site."""

from __future__ import annotations

import pandas as pd
import pypsa


def loads_behind(n: pypsa.Network, link: str, period=None) -> pd.Index:
    """The Loads that `link` (bus0 grid, bus1 site) supplies, in the network's order: those on its bus1 and on every
    electric bus behind it.

    Lines and Transformers are followed both ways; a Link from bus0 to its outputs, and back only where its
    `p_min_pu` is below 0. Never through `link` itself, nor onto the grid side of another connection
    (`eh_role` "grid_import"). A bus of another energy (hydrogen, heat) ends the way, so what an electrolyser's
    customer takes is not counted. A Load that two connections can supply is counted for both.

    `period`: only what stands in that investment period; without it, only what is switched on. The Loads' own
    `p_set` and `q_set` are the caller's to add up: no loss on the way is in them."""
    from services.adequacy.activity import active_mask
    from services.adequacy.site_peak import electric_bus

    label = "ALL" if period is None else period

    def standing(component: str) -> pd.DataFrame:
        df = getattr(n, component)
        return (
            df
            if df.empty
            else df[active_mask(n, component, label).reindex(df.index).to_numpy(bool)]
        )

    steps: dict[str, set[str]] = {}

    def step(a, b) -> None:
        if b in n.buses.index:
            steps.setdefault(a, set()).add(b)

    for component in ("lines", "transformers"):
        for a, b in standing(component)[["bus0", "bus1"]].itertuples(index=False):
            step(a, b)
            step(b, a)
    links = standing("links").drop(index=link, errors="ignore")
    outputs = [
        c
        for c in links.columns
        if c.startswith("bus") and c[3:].isdigit() and c != "bus0"
    ]
    lowest = n.get_switchable_as_dense("Link", "p_min_pu").min()
    for name, row in links.iterrows():
        for col in outputs:
            step(row["bus0"], row[col])
        if lowest[name] < 0:
            step(row["bus1"], row["bus0"])

    grid = {n.links.at[link, "bus0"]}
    if "eh_role" in n.links.columns:
        grid |= set(
            n.links.loc[n.links["eh_role"].astype(str) == "grid_import", "bus0"]
        )
    start = n.links.at[link, "bus1"]
    seen, ahead = {start}, [start]
    while ahead:
        for bus in steps.get(ahead.pop(), ()):
            if bus not in seen and bus not in grid and electric_bus(n, bus):
                seen.add(bus)
                ahead.append(bus)
    loads = standing("loads")
    return loads.index[loads["bus"].isin(seen)]
