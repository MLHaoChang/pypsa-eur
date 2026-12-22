# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Solve one template once: solve9.py <worktree> <template id> <out folder>. The hybrid plant gets its price shape.
NINE_GAP is the relative gap of the solve (default 0.01 %).
"""

import importlib.util
import os
import pathlib
import sys
import time

W = pathlib.Path(sys.argv[1])
tid = sys.argv[2]
out = pathlib.Path(sys.argv[3])
sys.path[:0] = [str(W / "pypsa-gui/backend"), str(W)]
sp = importlib.util.spec_from_file_location(
    "eh_templates", W / "pypsa-gui/backend/project_templates/eh_templates.py"
)
I_ = importlib.util.spec_from_file_location(
    "eh_ipp_x", W / "pypsa-gui/backend/project_templates/eh_ipp.py"
)
_m = importlib.util.module_from_spec(I_)
sys.modules["eh_ipp_x"] = _m
I_.loader.exec_module(_m)
T = importlib.util.module_from_spec(sp)
sys.modules["eh_templates"] = T
sp.loader.exec_module(T)
n = T.BUILDERS[tid]()
t = time.time()
if tid == "eh_ipp_hybrid":
    import eh_ipp_x as I
    import pandas as pd

    pr = I.price_shape("base")
    n.links_t.marginal_cost = pd.DataFrame(
        {"grid_export": -pr.to_numpy(), "grid_import": pr.to_numpy() + 20.0},
        index=n.snapshots,
    )

kw = {"multi_investment_periods": True} if len(n.investment_periods) else {}
r = n.optimize(
    solver_name="highs",
    solver_options={
        "time_limit": 3000,
        "threads": 1,
        "solver": "ipm",
        "run_crossover": "on",
        "mip_rel_gap": float(os.environ.get("NINE_GAP", "1e-4")),
    },
    **kw,
)
print(tid, r, round(time.time() - t), len(n.snapshots), flush=True)
n.export_to_netcdf(str(out / f"{tid}.nc"))
T.write_sidecars(out / f"{tid}_side", tid)
