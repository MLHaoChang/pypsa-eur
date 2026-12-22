# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
import json
from services.adequacy.mc import snapshot_inputs, mc_adequacy
from services.adequacy import rbd, ram
from services.study_chain.availability import system_metric
from services.adequacy.maintenance import *


def caps(n):
    i = snapshot_inputs(n)
    out = {}
    for u in i.units:
        s = getattr(u, "capacity_series", None)
        out[u.name] = (
            u.capacity_mw
            if s is None
            else {str(l): float(s[a]) for l, a, b in i.periods}
        )
    st = {
        s.name: (s.p_nom_mw, s.e_nom_mwh)
        if s.capacity_series is None
        else {str(l): float(s.capacity_series[a]) for l, a, b in i.periods}
        for s in i.storage
    }
    return out, st, i


def rb(n):
    m = rbd.template_rbd(n)
    t = system_metric(m)
    return (
        {
            c.name: round(c.capacity_mw, 2)
            for c in rbd.components(m.root)
            if "gen" in c.name
        },
        m.assumptions["critical_peak_mw"],
        round(m.assumptions["source_demand_mw"], 2),
        round(t["availability"], 6),
        round(t["lole_hours_per_year"], 2),
    )


n = pypsa.Network("staged.nc")
print("p_nom_opt", n.generators.p_nom_opt.round(2).to_dict())
g, s, i = caps(n)
print("MC", json.dumps(g))
print("MC st", json.dumps(s))
print("RBD", rb(n))
print("-- retire the four existing gensets before 2035 (build 2010, life 20)")
for k in range(1, 5):
    n.generators.loc[f"genset_{k}", ["build_year", "lifetime"]] = [2010, 20]
g, s, i = caps(n)
print("MC", json.dumps(g))
print("RBD", rb(n))
r = mc_adequacy(i, draws=250, max_draws=500, seed=1)
print("MC by period", {k: round(v["lole_hours"], 2) for k, v in r["by_period"].items()})
print("-- single-year template: gensets 1-3 out of service (active=False)")
n = T.build_eh_datacenter()
print("RBD all", rb(n))
n.generators.loc[["genset_1", "genset_2", "genset_3"], "active"] = False
g, s, i = caps(n)
print("MC", g)
print("RBD", rb(n))
n = T.build_eh_datacenter()
n.links.loc["grid_import", "active"] = False
print("RBD import link inactive", rb(n))
