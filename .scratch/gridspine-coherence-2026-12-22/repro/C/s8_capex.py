# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
import contextlib, io
from services.solver_service import SolverConfig
from services.cost_totals import horizon_system_cost
from services.study_chain.lifecycle_cost import from_network
from services.adequacy.eh_report import served_energy_mwh_from_network as served

n = T.build_eh_datacenter_staged()
# weak grid from 2030 on so the plan must build stages
n.links.loc["grid_import", "p_nom"] = n.links.at["grid_import", "p_nom"] * 0.6
for k in range(1, 5):
    n.generators.loc[f"genset_{k}", ["build_year", "lifetime"]] = [2010, 18]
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
print(r, "obj", n.objective)
print(
    "built",
    {
        g: round(v, 2)
        for d in (n.generators, n.storage_units)
        for g, v in d.p_nom_opt[d.p_nom_extendable].items()
    },
)
w = P.snapshot_weights(n, "generators", sns=n.snapshots)
print(
    "ens",
    float(n.generators_t.p[["voll_it_bus", "voll_dc_mv"]].mul(w, axis=0).sum().sum()),
)
cfg = SolverConfig()
print("horizon", horizon_system_cost(n, cfg))
lc = from_network(n, cfg)
print("lifecycle", lc.total, lc.by_term)
n.export_to_netcdf("staged_capex.nc")
from services.adequacy import rbd
from services.adequacy.mc import snapshot_inputs, mc_adequacy
from services.study_chain.availability import system_metric

t = system_metric(rbd.template_rbd(n))
print(
    "RBD availability",
    round(t["availability"], 6),
    "h/yr",
    round(t["lole_hours_per_year"], 1),
)
i = snapshot_inputs(n)
m = mc_adequacy(i, draws=250, max_draws=500, seed=1)
print(
    "MC h by period", {k: round(v["lole_hours"], 1) for k, v in m["by_period"].items()}
)
y = n.investment_periods
for p in y:
    q = n.copy()
    for c in ("Generator", "StorageUnit"):
        df = getattr(q, {"Generator": "generators", "StorageUnit": "storage_units"}[c])
        act = q.c[c].get_active_assets(p)
        q.remove(c, list(act.index[~act]))
    try:
        t = system_metric(rbd.template_rbd(q))
        print(
            p,
            "RBD on active assets only",
            round(t["availability"], 6),
            round(t["lole_hours_per_year"], 1),
        )
    except Exception as e:
        print(p, type(e).__name__, e)
