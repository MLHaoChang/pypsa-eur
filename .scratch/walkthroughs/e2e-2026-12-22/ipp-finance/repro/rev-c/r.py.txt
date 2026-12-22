import io
import sys

B = "/home/user/pypsa-eur/pypsa-gui/backend"
sys.path[:0] = [B, B + "/tests"]

import openpyxl
from services.finance.export_xlsx import build_workbook
from test_finance_export_xlsx import _report

wb = openpyxl.load_workbook(io.BytesIO(build_workbook(_report(), project="p")))
t = [
    str(c.value) for ws in wb for r in ws.iter_rows() for c in r if c.value is not None
]
print(
    "stale words:",
    [x for x in t if "date" in x.lower() or "stale" in x.lower()],
    [[c.value for c in r] for r in wb["About"].iter_rows()][:6],
)
from services.finance.report import refused_finance_report
from services.reports import chapters as C

rep = refused_finance_report(
    "input_missing", "corporate_tax", assumptions_hash="h" * 16
).model_dump(mode="json")
p = C.investment_payload(rep, stale=False)
print(p)
print(C.investment_table(p, "x").rows)
print(C.investment_disclosures(p))
from types import SimpleNamespace as S

from openpyxl import Workbook
from services.results_workbook.finance import investment_sheets

w = Workbook()
ctx = S(
    ic_report=_report(),
    project="p",
    case_state={"stale": True, "changed": ["finance"]},
    bc_report=None,
    bc_state=None,
    sheets={},
)
investment_sheets(w, ctx)
for ws in w:
    hit = [
        str(c.value)[:80]
        for r in ws.iter_rows()
        for c in r
        if c.value is not None
        and any(k in str(c.value).lower() for k in ("stale", "out of date"))
    ]
    print(ws.title, hit)
