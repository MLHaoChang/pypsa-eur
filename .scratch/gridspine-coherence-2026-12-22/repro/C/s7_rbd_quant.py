# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
from services.adequacy import rbd
from services.study_chain.availability import system_metric


def a(n):
    t = system_metric(rbd.template_rbd(n))
    return round(t["availability"], 6), round(t["lole_hours_per_year"], 1)


n = pypsa.Network("staged.nc")
print("staged as solved", a(n))
G = [f"genset_{k}" for k in range(1, 5)]
for g in G:
    n.generators.loc[g, ["build_year", "lifetime"]] = [2010, 20]
print("active in 2035:", n.c.generators.get_active_assets(2035)[G].to_dict())
print("gensets retired by 2030, still in table", a(n))
n.remove("Generator", G)
try:
    print("gensets really removed", a(n))
except Exception as e:
    print("removed ->", type(e).__name__, e)
n = T.build_eh_datacenter()
n.generators.loc[G[:3], "active"] = False
print("single, 3 inactive", a(n))
n.remove("Generator", G[:3])
print("single, 3 removed", a(n))
# later-built vintage credited from day one
n = pypsa.Network("staged.nc")
n.remove("Generator", G)
v = [g for g in n.generators.index if g.startswith("genset_new_2035")]
n.generators.loc[v, "p_nom_opt"] = 40.0
try:
    print(
        "only a 40 MW 2035 vintage; active 2027:",
        n.c.generators.get_active_assets(2027)[v].to_dict(),
        a(n),
    )
except Exception as e:
    print(type(e).__name__, e)
