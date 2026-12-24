# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
import time, contextlib, io
from services.adequacy.eh_report import (
    served_energy_mwh_from_network as served,
    compute_tea,
)

n = T.build_eh_datacenter_staged()
print(
    n.generators[
        [
            c
            for c in (
                "bus",
                "carrier",
                "p_nom",
                "p_nom_extendable",
                "p_nom_max",
                "build_year",
                "lifetime",
                "capital_cost",
                "overnight_cost",
                "fom_cost",
            )
            if c in n.generators
        ]
    ].to_string()
)
print(
    n.storage_units[
        ["bus", "p_nom", "p_nom_extendable", "max_hours", "build_year", "lifetime"]
    ].to_string()
)
print(
    n.links[
        [
            "bus0",
            "bus1",
            "p_nom",
            "p_nom_extendable",
            "efficiency",
            "build_year",
            "lifetime",
        ]
    ].to_string()
)
print(
    n.stores[["bus", "e_nom", "e_nom_extendable", "build_year", "lifetime"]].to_string()
)
print(n.investment_period_weightings)
t = time.time()
for b in ("it_bus", "dc_mv"):
    n.add(
        "Generator",
        "voll_" + b,
        bus=b,
        carrier="load_shedding",
        p_nom=1e4,
        marginal_cost=1e4,
    )
with contextlib.redirect_stdout(io.StringIO()):
    r = n.optimize(
        solver_name="highs",
        multi_investment_periods=True,
        include_objective_constant=False,
    )
print(r, time.time() - t, "obj", n.objective)
w = P.snapshot_weights(n, "generators", sns=n.snapshots)
ens = float(n.generators_t.p[["voll_it_bus", "voll_dc_mv"]].mul(w, axis=0).sum().sum())
s = served(n)
dem = float(n.loads_t.p_set.mul(w, axis=0).sum().sum())
ow = n.investment_period_weightings.objective
print("ENS", ens, "served fn", s, "horizon demand", dem)
print(
    "study LCOE",
    compute_tea(cost_eur=n.objective, served_energy_mwh=s).lcoe_eur_per_mwh,
    "  cost/horizon served",
    n.objective / (dem - ens),
)
disc = float(
    (n.loads_t.p_set.mul(n.snapshot_weightings.generators, axis=0))
    .sum(axis=1)
    .groupby(level=0)
    .sum()
    .mul(ow)
    .sum()
)
print("  cost / discounted (objective-weighted) served", n.objective / disc)
n.remove("Generator", ["voll_it_bus", "voll_dc_mv"])
n.export_to_netcdf("staged.nc")
