# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import env, queue, pandas as pd, pypsa, numpy as np, glob, importlib.util
from services.ac_pf_service import run_ac_pf_stage
from services.solver_service import SolverConfig
from services.validation_service import _check_stage2_ac_pf

# (1) later-period line in the PF of the earlier period
n = pypsa.Network()
n.add("Carrier", "AC")
n.set_snapshots(pd.date_range("2030", periods=1, freq="h"))
n.set_investment_periods([2030, 2040])
n.add("Bus", "A", v_nom=110, carrier="AC")
n.add("Bus", "B", v_nom=110, carrier="AC")
n.add(
    "Generator",
    "g",
    bus="A",
    p_nom=500,
    marginal_cost=1,
    control="Slack",
    build_year=2020,
    lifetime=99,
)
n.add("Load", "l", bus="B", p_set=100)
n.add(
    "Line",
    "old",
    bus0="A",
    bus1="B",
    x=5,
    r=0.5,
    s_nom=200,
    build_year=2020,
    lifetime=99,
)
n.add(
    "Line",
    "new2040",
    bus0="A",
    bus1="B",
    x=5,
    r=0.5,
    s_nom=200,
    build_year=2040,
    lifetime=99,
)
print("solve", n.optimize(solver_name="highs", multi_investment_periods=True))
for flag in (True, False):
    print(
        "[stage2 check] multi flag",
        flag,
        [
            i.code if hasattr(i, "code") else i
            for i in _check_stage2_ac_pf(n, SolverConfig(multi_investment_periods=flag))
        ],
    )
r = run_ac_pf_stage(n, SolverConfig(), queue.Queue())
print(
    "[PF by period]",
    r["ac_pf_results"]["lines_t.p0"].round(1).to_dict("list"),
    "LP",
    r["lopf_results"]["lines_t.p0"].round(1).to_dict("list"),
)
# (2) templates: which hold elements the campus draft ignores
import pathlib

for p in sorted(
    pathlib.Path("/home/user/pypsa-eur/pypsa-gui/backend/project_templates").glob(
        "*/network.nc"
    )
):
    m = pypsa.Network(str(p))
    print(
        "[template]",
        p.parent.name,
        "transformers",
        len(m.transformers),
        "stores",
        len(m.stores),
        "su",
        len(m.storage_units),
        "multi-port",
        sum((m.links.get("bus2", pd.Series(dtype=str)).fillna("") != "")),
    )
# (3) fault level with a parallel transformer / inactive genset dropped or kept
from gridspine.producers.campus import draft_campus
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_sc import campus_fault_levels
import a3_campus as A


def sc(lab, f):
    n = A.net()
    f(n)
    n.optimize(solver_name="highs")
    c = build_campus(draft_campus(n).spec)
    u = list(c.units.index if hasattr(c.units, "index") else c.units)
    t = campus_fault_levels(c, u)
    print("[fault]", lab, t.set_index("bus").ikss_max_ka.round(2).to_dict())


sc("30 MW Link only", lambda n: n.links.__setitem__("p_nom", [70.0]))
sc(
    "70 MW Link + 80 MVA parallel Transformer",
    lambda n: (
        n.links.__setitem__("p_nom", [70.0]),
        n.add("Transformer", "T2", bus0="POC", bus1="MV", x=0.1, r=0.01, s_nom=80),
    ),
)
sc("baseline", lambda n: None)
sc("inactive 50 MW genset present", A.ina)
