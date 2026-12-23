# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import sys,logging,warnings; warnings.filterwarnings("ignore"); logging.disable(50)
import numpy as np, pandapower as pp, pandapower.networks as nw, pandas as pd
from project_templates import _build as B
cases={"ieee14":nw.case14(),"ieee39":nw.case39()}
for t,f in(("ieee14",B.build_ieee14),("ieee39",B.build_ieee39)):
    n=f(); n.optimize(solver_name="highs",log_to_console=False)
    g=n.generators; print("=====",t,len(n.snapshots),"h"); print(g[["bus","control","p_nom"]].to_string())
    n.generators_t.p_set=n.generators_t.p.copy(); n.optimize.fix_optimal_dispatch() if hasattr(n.optimize,"fix_optimal_dispatch") else None
    r=n.pf(); print("converged",int(r["converged"].values.sum()))
    q=n.generators_t.q; print(pd.DataFrame({"qmin":q.min(),"qmax":q.max()}).round(1).to_string())
    net=cases[t]; lim=net.gen[["bus","vm_pu","min_q_mvar","max_q_mvar"]]; print(lim.to_string()); print(net.ext_grid[["bus","vm_pu"]+[c for c in("min_q_mvar","max_q_mvar") if c in net.ext_grid]].to_string())
    n.export_to_netcdf(f"{sys.argv[1]}/{t}.nc")
