# ruff: noqa
"""E7 (b, d): the grid run buys equipment; does the investment case hold the same money?
    E7_DATA=$D python e7_grid_money.py <project>"""
import sys, io, openpyxl
from e7_lib import *
import e7_chain
a, n = App(), sys.argv[1]
a.post(f"/api/projects/{a.pid(n)}/activate")
def ic(l):
    a.study("investment_case", {})
    code, b = a.get("/api/results/investment_case/export.xlsx", ok=False); (DATA / f"ic-{n}-{l}.xlsx").write_bytes(b)
    wb = openpyxl.load_workbook(io.BytesIO(b), data_only=True); t = {}
    for r in list(wb["CashflowLines"].iter_rows(values_only=True))[1:]:
        if r[3] in ("capex", "terminal_value", "fom", "vom"): t.setdefault((r[3], r[5]), []).append((r[0], round(r[6])))
    rep = a.get("/api/results/investment_case/report")
    print(l, {k: rep.get(k) for k in ("project_irr_pre_tax", "npv_at_wacc", "lcoe_finance_consistent_eur_per_mwh")}, {k: v[:3] + ["…", v[-1]] for k, v in t.items() if k[0] in ("capex", "terminal_value")})
    print("   about campus", [r for r in wb["About"].iter_rows(values_only=True) if any("campus" in str(x).lower() or "owner_asset" in str(x).lower() for x in r)][:8])
ic("without")
print(e7_chain.campus(a, n, {"k": 1, "invest": True}))
c = a.get(f"/api/campus-electrical/{n}"); r = c["results"]
print("owner assets", c["owner_assets_count"], c["owner_assets_unresolved"], c["owner_assets_method"])
print("investment", json.dumps(r["investment"], default=str)[:2500]); print("cost", json.dumps(r["cost"], default=str)[:1800]); print("basis", str(r["cost_basis"])[:700]); print("unresolved", str(r["unresolved"])[:500]); print("invested", [(x["check"], x["status_with_measures"]) for x in (r["compliance_invested"] or [])][:12])
print("investment report after the run", str(a.get("/api/results/investment_case").get("report"))[:500])
ic("with")
