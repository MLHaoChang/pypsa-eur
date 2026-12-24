import pypsa
import json
import warnings

warnings.filterwarnings("ignore")
n = pypsa.Network("/tmp/claude-0/s/235147101268/scratchpad/rev-b/ipp.nc")
w = n.snapshot_weightings.objective
print(
    {
        k: list(v.columns)
        for c in ("generators_t", "links_t", "storage_units_t")
        for k, v in getattr(n, c).items()
        if len(v.columns)
    }
)
ref = None
for k in ("marginal_cost",):
    for c in ():
        d = getattr(n, c)[k]
        print(c, d.describe().T if len(d.columns) else None)
import sys

sys.path.insert(0, ".")
exp = n.links_t.p0["grid_export"]
imp = n.links_t.p0["grid_import"]
mc = n.links_t["ic_export_price"]
print("bundle", n.links_t["ic_energy_price"].describe().T, mc.describe().T)
ref = mc["grid_export"] * (1 if mc["grid_export"].mean() > 0 else -1)
print("export rev", (w * exp * ref).sum(), "neg hours exp", (ref < 0).sum())
print(
    "wholesale",
    (w * imp * ref).sum(),
    "import tariff",
    (w * imp * 20).sum(),
    "import MWh",
    (w * imp).sum(),
)
t = 0
for g, p in (("wind_farm", 65), ("pv_plant", 50)):
    q = n.generators_t.p[g] * 0.7
    a = (w * q * (p - ref) * (ref >= 0)).sum()
    t += a
    print(g, (w * n.generators_t.p[g]).sum(), a)
print("ppa", t)
b = json.load(open("/tmp/claude-0/s/235147101268/scratchpad/rev-b/bc_report.json"))[
    "report"
]["pnl"]
for k in ("replacement", "ppa_settlement", "energy_export", "terminal"):
    print(k, [round(x) for x in {**b["rows"], **b["streams"]}[k]])
su = n.storage_units.loc["bess"]
print(
    "dis",
    (w * n.storage_units_t.p["bess"].clip(lower=0)).sum(),
    "vom",
    (w * n.storage_units_t.p["bess"].clip(lower=0)).sum() * 2,
    "fom",
    60 * 16830.68 + 41.6667 * 11944.72 + 32.24 * 722,
)
