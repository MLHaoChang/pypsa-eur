# ruff: noqa: E402, E731, F403, F405, F811, F841
"""One critical hour (argv1 x base load at hour 3) or N-1 case without an AC solution."""

import copy
import logging
import pathlib
import sys
import tempfile

logging.disable(50)
import pandas as pd

from gridspine.drivers import campus_study as cs
from tests.gridspine.test_campus_hourly import solved_hub

pd.set_option("display.width", 220, "display.max_colwidth", 100)
scale = float(sys.argv[1])
two = len(sys.argv) > 2
d = pathlib.Path(tempfile.mkdtemp())
n = solved_hub()
f = n.loads_t.p["dc_load"].copy()
f.iloc[3] = 40 * scale
n.loads_t.p["dc_load"] = f
imp = f - n.generators_t.p["pv"] - n.storage_units_t.p["bess"]
n.links_t.p0["grid_import"] = imp / 0.99
n.links_t.p1["grid_import"] = -imp
n.export_to_netcdf(d / "network.nc")
spec = cs.draft_from_project(d / "network.nc").spec
tr = spec["campus"]["transformers"]
k = next(iter(tr))
if two:
    vk = float(sys.argv[3])
    tr[k]["sn_mva"]["value"] = float(sys.argv[2])
    tr[k]["vk_percent"]["value"] = vk
    tr["TR_B"] = copy.deepcopy(tr[k])
    tr["TR_B"].pop("pypsa_name", None)
run = d / "run"
cs.prepare_campus(run, spec, d / "network.nc")
cs.rank_campus(run)
r = cs.size_campus(run)
lf = pd.read_csv(run / cs.LF_PCC_CSV)
print(lf[["hour", "case", "converged", "p_mw"]].to_string())
print(pd.read_csv(run / cs.REACTIVE_CSV)[["hour", "converged", "q0_mvar"]].to_string())
print(
    r["compliance"][
        ["check", "status_as_is", "status_with_measures", "value", "limit", "detail"]
    ].to_string()
)
print(
    r["transformers"][
        [
            "group",
            "unit_rating_mva",
            "max_s_n1_mva",
            "recommended_unit_mva",
            "adequate",
            "worst_hour",
            "unconverged_hours",
        ]
    ].to_string()
)
if "invest" in sys.argv or True:
    try:
        out = cs.invest_campus(run)
        c = pd.read_csv(run / cs.COMPLIANCE_INVESTED_CSV)
        print("INVESTED")
        print(c[["check", "status_as_is", "status_with_measures"]].to_string())
        inv = pd.read_csv(run / cs.INVESTMENT_CSV)
        print(inv.T.to_string())
    except Exception as e:
        print("invest:", type(e).__name__, str(e)[:400])
