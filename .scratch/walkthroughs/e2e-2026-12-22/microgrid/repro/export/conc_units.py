# ruff: noqa  (audit repro script, run by hand)
import pypsa
from openpyxl import load_workbook

n = pypsa.Network("out/eh_concentrator_staged.nc")
print(n.buses[["carrier", "unit"]])
print(n.loads[["bus", "carrier"]])
w = n.snapshot_weightings.objective.mul(n.investment_period_weightings.years, level=0)
p = n.loads_t.p if len(n.loads_t.p.columns) else n.loads_t.p_set
print((p.mul(w, axis=0).sum() / 1e3).rename("GWh or kt"))
wb = load_workbook("out/eh_concentrator_staged.xlsx", data_only=False)
o = wb["Overview"]
for r in o.iter_rows(values_only=True):
    if r[0] in ("Energy served", "Total system cost"):
        print(r[:6])
print(
    [
        (r[0], r[1], r[2], r[3])
        for r in wb["Prices"].iter_rows(values_only=True)
        if r[0] and str(r[0]).startswith("Mean price") and r[2] == "horizon"
    ]
)
