# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6 part 2: one campus study (size, rate, invest) per template, kept in <out>/<template>/run.
Usage: e6_p2_runs.py <out> [template ...]   PYTHONPATH = pypsa-gui/backend and the repo root."""
import json, pathlib, shutil, sys, time, traceback, warnings; warnings.filterwarnings("ignore")
import logging; logging.disable(logging.WARNING)
ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "pypsa-gui/backend/project_templates"))
import yaml, eh_templates as T
from gridspine.drivers import campus_study as cs
from gridspine.static.campus_flow import SizingCriteria
out = pathlib.Path(sys.argv[1]); names = sys.argv[2:] or list(T.BUILDERS)
for name in names:
    t = time.time(); d = out / name; shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
    try:
        n = T.BUILDERS[name]()
        if name == "eh_ipp_hybrid": n.generators.loc["grid", "marginal_cost"] = 50.0        # a flat market price; the market series are not shipped with the network
        if not getattr(n, "objective", None): n.optimize(solver_name="highs", log_to_console=False, mip_rel_gap=0.02, time_limit=150)
        nc = d / "network.nc"; n.export_to_netcdf(str(nc)); t1 = time.time() - t
        dr = cs.draft_from_project(nc); run = d / "run"; (d / "skipped.json").write_text(json.dumps(dr.skipped, indent=1))
        cs.prepare_campus(run, dr.spec, nc); cs.rank_campus(run); crit = SizingCriteria()
        cs.size_campus(run, crit); cs.rate_campus(run, None, criteria=crit); t2 = time.time() - t
        cs.invest_campus(run, criteria=crit)
        print(name, "ok", len(n.snapshots), f"solve {t1:.0f}s sized {t2:.0f}s invested {time.time()-t:.0f}s", flush=True)
    except Exception as e:
        (d / "error.txt").write_text(traceback.format_exc()); print(name, "FAIL", type(e).__name__, str(e)[:300], f"{time.time()-t:.0f}s", flush=True)
