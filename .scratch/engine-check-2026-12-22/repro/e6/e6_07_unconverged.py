# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-07: the last period's load has no load-flow solution; the grid-code table still reads pass."""
import pathlib, sys, tempfile, warnings; warnings.filterwarnings("ignore")
import pandas as pd
from tests.gridspine.test_campus_hourly import solved_hub
from gridspine.drivers.campus_study import *
from gridspine.drivers.campus_study import HOURLY_CSV, COMPLIANCE_CSV
factor = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
d = pathlib.Path(tempfile.mkdtemp()); nc = d/"network.nc"; solved_hub(periods=[2030, 2040]).export_to_netcdf(str(nc))
run = d/"run"; prepare_campus(run, draft_from_project(nc).spec, nc); rank_campus(run)
h = pd.read_csv(run/HOURLY_CSV)
if factor != 1.0:
    m = (h.period == 2040) & h.unit_id.astype(str).str.contains("load|crit|site", case=False)
    print("scaled units", sorted(h.unit_id[m].unique())); h.loc[m, ["p_mw"]] *= factor; h.to_csv(run/HOURLY_CSV, index=False)
o = size_campus(run)
from gridspine.drivers.campus_study import LF_PCC_CSV; pc = pd.read_csv(run/LF_PCC_CSV)
print(pc.groupby(["period", "case"]).converged.agg(["sum", "count"]))
c = o["compliance"]; print(c[["check", "status_as_is", "status_with_measures", "value", "limit", "worst_period", "detail"]].to_string(max_colwidth=110))
print(o["transformers"][["group", "adequate", "unconverged_hours", "recommended_unit_mva"]])
