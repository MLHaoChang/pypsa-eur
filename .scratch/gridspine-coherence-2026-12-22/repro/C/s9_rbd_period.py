# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
from services.adequacy import rbd
from services.study_chain.availability import system_metric
from services.adequacy.mc import snapshot_inputs, mc_adequacy
from services.solver_service import SolverConfig
from services.asset_schema.access import upfront_parts

n0 = pypsa.Network("staged_capex.nc")
n0.remove("Generator", ["voll_it_bus", "voll_dc_mv"])


def f(n):
    m = rbd.template_rbd(n)
    t = system_metric(m)
    return (
        round(t["availability"], 6),
        round(t["lole_hours_per_year"], 1),
        t["metric"],
        t["note"],
    )


print("RBD whole table", f(n0))
i = snapshot_inputs(n0)
m = mc_adequacy(i, draws=250, max_draws=500, seed=1)
print(
    "MC h/period-year",
    {k: round(v["lole_hours"], 1) for k, v in m["by_period"].items()},
)
for p in n0.investment_periods:
    q = pypsa.Network("staged_capex.nc")
    q.remove("Generator", ["voll_it_bus", "voll_dc_mv"])
    for c in ("Generator", "StorageUnit"):
        a = q.c[c].get_active_assets(p)
        q.remove(c, list(a.index[~a]))
    try:
        print(p, "RBD active only", f(q)[:2])
    except Exception as e:
        print(p, type(e).__name__, e)
g = n0.generators.loc["genset_new_2035"]
r = T.solver_config("eh_datacenter_staged")["discount_rate"]
crf = r / (1 - (1 + r) ** -g.lifetime)
print(
    "overnight",
    g.overnight_cost,
    "xCRF",
    g.overnight_cost * crf,
    "fom",
    g.get("fom_cost"),
    "capital_cost",
    g.capital_cost,
    "dr",
    g.discount_rate,
    "finance parts",
    upfront_parts(n0, "Generator", "genset_new_2035") if True else 0,
)
