# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-07 (assets that are off or not built yet count in the reliability diagram)
and E4-08 (the diagram leaves the critical cooling load out), on the data-centre
template as shipped. The right figure enumerates every state of the diagram's own
components, with the load and the assets given here."""

import itertools
import json
import logging
import math
import pathlib

logging.disable(logging.WARNING)
from project_templates import eh_templates as T
from services.adequacy import rbd


def enumerate_supply(
    n, load_mw, *, imp=True, gensets=("genset_1", "genset_2", "genset_3", "genset_4")
):
    """System availability: the import (grid supply and Link) and the gensets
    behind one gas line must reach load_mw; the other blocks are the engine's."""
    m = rbd.template_rbd(n)
    c = {x.name: x for x in rbd.components(m.root)}
    gas = next(x for x in c if x.startswith("Gas supply line"))
    legs = [x for x in c if x in gensets]
    rest = math.prod(rbd.availability(b) for b in m.root.children[1:])
    el = ["grid_supply", "grid_import", gas, *legs]
    a = 0.0
    for st in itertools.product((0, 1), repeat=len(el)):
        s = dict(zip(el, st))
        p = math.prod(1 - c[x].q if s[x] else c[x].q for x in el)
        # a genset's own step-up transformer, where the diagram has one, folded in below
        mw = 39.8 * imp * s["grid_supply"] * s["grid_import"] + sum(
            10.0 * s[g] * s[gas] for g in legs
        )
        a += p * (mw >= load_mw - 1e-6)
    return a * rest


def step_up_free(n):
    n.buses.at["dc_mv", "v_nom"] = (
        0.9  # no library step-up, so the enumeration needs no extra leg
    )
    return n


h = lambda a: round((1 - a) * 8760, 2)  # noqa: E731
if __name__ == "__main__":
    n = step_up_free(T.BUILDERS["eh_datacenter"]())
    m = rbd.template_rbd(n)
    need = m.assumptions["source_demand_mw"]
    print(
        "as shipped: engine",
        h(rbd.availability(m.root)),
        "h/yr; enumeration, IT load only",
        h(enumerate_supply(n, need)),
    )
    off = n.copy()
    off.links.at["grid_import", "active"] = False
    zero = n.copy()
    zero.links.at["grid_import", "p_max_pu"] = 0.0
    gone = n.copy()
    gone.remove("Link", "grid_import")
    for k, x in (
        ("import switched off", off),
        ("import normally open (p_max_pu 0)", zero),
        ("import deleted", gone),
    ):
        print(k, "engine", h(rbd.availability(rbd.template_rbd(x).root)), "h/yr")
    print("  enumeration without the import", h(enumerate_supply(n, need, imp=False)))
    off = n.copy()
    for g in ("genset_1", "genset_2", "genset_3", "genset_4"):
        off.generators.at[g, "active"] = False
    print(
        "gensets switched off: engine",
        h(rbd.availability(rbd.template_rbd(off).root)),
        "enumeration",
        h(enumerate_supply(n, need, gensets=())),
    )
    p = n.get_switchable_as_dense("Load", "p_set")
    side = json.loads(
        (
            pathlib.Path(T.__file__).parent / "eh_datacenter/island_config.json"
        ).read_text()
    )
    print(
        "critical in the island file:",
        [u for u, d in side["units"].items() if d.get("critical")],
        "| in the diagram:",
        n.loads.index[n.loads.bus == m.assumptions["critical_bus"]].tolist(),
    )
    both = (p["it_load"] / 0.99 + p["cooling"]).to_numpy()
    print(
        "IT",
        need,
        "MW; IT and cooling, highest hour",
        both.max(),
        "MW, lowest",
        both.min(),
    )
    print(
        "enumeration with cooling: at the highest hour",
        h(enumerate_supply(n, both.max())),
        "; over all hours",
        round(
            sum(h(enumerate_supply(n, x)) for x in both[:: max(1, len(both) // 200)])
            / len(both[:: max(1, len(both) // 200)]),
            2,
        ),
    )
    # Second route for E4-08: the Monte Carlo's sampled import and gensets facing both loads.
    import numpy as np

    from services.adequacy import mc

    c = {x.name: x for x in rbd.components(m.root)}
    gas = next(x for x in c if x.startswith("Gas supply line"))
    names = [
        "grid_supply",
        "grid_import",
        gas,
        "genset_1",
        "genset_2",
        "genset_3",
        "genset_4",
    ]
    up = mc.sample_unit_states([c[x] for x in names], 8760, 300, 1)
    s = dict(zip(names, up))
    mw = 39.8 * (s["grid_supply"] & s["grid_import"]) + sum(
        10.0 * (s[g] & s[gas]) for g in names[3:]
    )
    load = np.resize(both, 8760)
    rest = math.prod(rbd.availability(b) for b in m.root.children[1:])
    print(
        "sampled: IT only",
        h((mw >= need - 1e-6).mean() * rest),
        "with cooling",
        h((mw >= load - 1e-6).mean() * rest),
    )
