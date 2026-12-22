# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
import contextlib, io
from services.adequacy.sweep import class_b_scan, class_b_contingencies
from services.adequacy.mc import snapshot_inputs
from services.adequacy import eh_stages, rbd
from models.energy_hub import ImportOverlaySpec


def solve(n):
    for b in ("it_bus", "dc_mv"):
        n.add(
            "Generator",
            "voll_" + b,
            bus=b,
            carrier="load_shedding",
            p_nom=1e4,
            marginal_cost=1e4,
        )
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        r = n.optimize(solver_name="highs", include_objective_constant=False)
    n.remove("Generator", ["voll_it_bus", "voll_dc_mv"])
    return r


n = T.build_eh_datacenter()
print("fixed links -> class B:", [c["id"] for c in class_b_contingencies(n)])
print(
    n.links[
        [
            c
            for c in n.links
            if c.startswith(("outage", "mttr", "p_nom", "eh_role", "active"))
        ]
    ].T
)
for l, c in (("site_transformer", 15000.0), ("grid_import", 15000.0)):
    n.links.loc[l, ["p_nom", "p_nom_extendable", "p_nom_max", "capital_cost"]] = [
        0.0,
        True,
        80.0,
        c,
    ]
print(solve(n))
print(n.links.p_nom_opt)
print(
    "same links LP-sized -> class B:",
    [c["id"] for c in class_b_contingencies(n)],
    "refused/disclosed list",
    class_b_scan(n)[1],
)
sc = eh_stages.hub_fleet_scope(n, ImportOverlaySpec())
print(
    "MC scope import units",
    [(u.name, round(u.capacity_mw, 2), u.q) for u in sc.import_units],
    sc.mode,
)
print(
    "RBD",
    [
        (c.name, round(c.capacity_mw, 1))
        for c in rbd.components(rbd.template_rbd(n).root)
        if c.name in n.links.index
    ],
)
