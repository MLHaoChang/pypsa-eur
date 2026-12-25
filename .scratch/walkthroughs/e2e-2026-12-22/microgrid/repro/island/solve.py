# ruff: noqa  (audit repro script, run by hand)
"""solve a template once, save <tid>.nc"""

import pathlib
import sys
import time

sys.path[:0] = [".", "project_templates"]
S = pathlib.Path(__file__).parent
import eh_templates as T
import pandas as pd
from services.adequacy.island_config import validate
from services.solver.island import island_extra_functionality
from services.solver.link_ports import ensure_link_port_frames

tid = sys.argv[1]
t = time.time()
n = T.BUILDERS[tid]()
isl = validate(T.island_config(tid))
isl["cuts"] = []
print(
    T.solver_config(tid).get("island_constraints"),
    T.solver_config(tid).get("multi_investment_periods"),
)
kw = (
    {"multi_investment_periods": True} if isinstance(n.snapshots, pd.MultiIndex) else {}
)
ensure_link_port_frames(n)
print(
    n.optimize(
        solver_name="highs", extra_functionality=island_extra_functionality(isl), **kw
    ),
    time.time() - t,
)
print(n.generators[["p_nom", "p_nom_opt", "p_nom_extendable", "build_year"]])
print(
    n.storage_units[
        [
            "p_nom",
            "p_nom_opt",
            "max_hours",
            "p_nom_extendable",
            "p_nom_max",
            "capital_cost",
            "build_year",
        ]
    ]
)
print(
    n.links[["bus0", "bus1", "p_nom", "p_max_pu"]],
    n.loads_t.p_set.max(),
    len(n.snapshots),
)
n.export_to_netcdf(str(S / f"{tid}.nc"))
