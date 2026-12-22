# ruff: noqa: E402, E731, F403, F405, F811, F841
from common import *

from gridspine.drivers.capacity import capacity_table, compute_capacity_ac
from gridspine.drivers.connection import assess_facility, connection_table
from gridspine.drivers.readback import ingest_powerfactory_results

run = D / "run1"
shutil.rmtree(run, ignore_errors=True)
t = time.time()
a, b = tables("A", {0: 0.6, 1: 0.8})
run_study(StudyConfig(outdir=run, k=1, from_external=a, from_external_loads=b))
print("run A", time.time() - t, stage_status(run)["selected_hours"])
lf = pd.read_csv(run / "bundle_h1/lf_bus.csv")
pf = lf.rename(columns={"bus": "bus_name"})
pf.to_csv(D / "pf.csv", index=False)
print("readback A h1 pass:", ingest_powerfactory_results(run, 1, D / "pf.csv")["pass"])
r = assess_facility(run, {"bus": "BUS_16", "load_mw": 300})
print("A assess", r[["hour", "check", "status", "value"]].head(4).to_string())
# rerun with new source: hours 1,2
a, b = tables("B", {1: 0.5, 2: 0.7})
run_study(StudyConfig(outdir=run, k=1, from_external=a, from_external_loads=b))
s = stage_status(run)
print(
    "run B hours",
    s["selected_hours"],
    "bundles",
    s["bundles"],
    "readback",
    s["readback"],
    "status",
    s["status"],
)
lf2 = pd.read_csv(run / "bundle_h1/lf_bus.csv")
print(
    "h1 max |dVm| between runs",
    (lf2.vm_pu - lf.vm_pu).abs().max(),
    "dVa",
    (lf2.va_degree - lf.va_degree).abs().max(),
)
print(
    "connection rows after run B:",
    connection_table(run)[["hour", "check", "value"]].groupby("hour").size().to_dict(),
)
new = assess_facility(run, {"bus": "BUS_16", "load_mw": 300})
print("fresh", new[new.hour == 1][["check", "status", "value"]].head(6).to_string())
print("old", r[r.hour == 1][["check", "status", "value"]].head(6).to_string())
# screening off
run_study(
    StudyConfig(outdir=run, k=1, screen=False, from_external=a, from_external_loads=b)
)
a, b = tables("C", {5: 0.9})
run_study(
    StudyConfig(outdir=run, k=1, screen=False, from_external=a, from_external_loads=b)
)
s = stage_status(run)
print(
    "run C no screen",
    s["status"],
    s["selected_hours"],
    s["bundles"],
    "capacity hours",
    capacity_table(run).hour.unique(),
)
L = ledger_entries(run)
print("ledger hour", L["hour"])
try:
    print(compute_capacity_ac(run, "BUS_16", "load"))
except Exception as e:
    print("compute AC:", type(e).__name__, e)
print(time.time() - t)
