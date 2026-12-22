# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
from services.adequacy import rbd
from services.study_chain.availability import system_metric

for p in (2027, 2030, 2035):
    q = pypsa.Network("staged_capex.nc")
    q.remove("Generator", ["voll_it_bus", "voll_dc_mv"])
    for c in ("Generator", "StorageUnit"):
        a = q.c[c].get_active_assets(p)
        q.remove(c, list(a.index[~a]))
    q.loads_t.p_set.loc[q.snapshots.get_level_values(0) != p] = 0.0
    m = rbd.template_rbd(q)
    t = system_metric(m)
    print(
        p,
        "peak",
        round(m.assumptions["critical_peak_mw"], 1),
        "source demand",
        round(m.assumptions["source_demand_mw"], 1),
        "gens",
        q.generators.p_nom_opt.round(1).to_dict(),
        "grid",
        round(q.links.p_nom_opt["grid_import"], 1),
        "avail",
        round(t["availability"], 6),
        "h/yr",
        round(t["lole_hours_per_year"], 1),
    )
n = pypsa.Network("staged_capex.nc")
print(
    "actual site peak by period",
    n.loads_t.p_set.sum(axis=1).groupby(level=0).max().round(1).to_dict(),
)
