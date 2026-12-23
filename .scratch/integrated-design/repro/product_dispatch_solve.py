# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# fmt: off
import os,sys,warnings,logging,time
warnings.filterwarnings("ignore"); logging.disable(50)
import pandas as pd, project_templates.eh_templates as T, tests._year_base as Y
for tid in sys.argv[1:]:
    t=time.time(); n=Y.build_for_solve(T,tid)
    r=n.optimize(solver_name="highs",multi_investment_periods=isinstance(n.snapshots,pd.MultiIndex),solver_options={"output_flag":False,"mip_rel_gap":0.01,"threads":1,"time_limit":1500})
    print(tid,r,round(time.time()-t,1),flush=True); n.export_to_netcdf(os.path.join(os.environ.get("KEEP","."),f"{tid}.nc"))
