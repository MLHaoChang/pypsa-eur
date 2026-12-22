# ruff: noqa
"""E7 (a): start every later step before the first solve, and record what the app answers."""
import sys
from e7_lib import *

STEPS = [
    ("AC power flow", "POST", "/api/simulation/run_ac_pf", {}),
    ("COPT", "GET", "/api/results/copt", None),
    ("adequacy", "GET", "/api/results/adequacy", None),
    ("Monte Carlo", "POST", "/api/results/mc", {}),
    ("EH study", "POST", "/api/results/eh_study", {}),
    ("campus draft", "POST", "/api/campus-electrical/{n}/draft", {}),
    ("campus run", "POST", "/api/campus-electrical/{n}/run", {}),
    ("grid readiness", "GET", "/api/campus-electrical/{n}/grid-readiness", None),
    ("control strategy", "GET", "/api/campus-electrical/{n}/island/control-strategy", None),
    ("island cuts", "GET", "/api/campus-electrical/{n}/island/cuts", None),
    ("planning study", "POST", "/api/gridspine/{n}/run", {}),
    ("cost breakdown", "GET", "/api/results/cost_breakdown", None),
    ("investment case", "POST", "/api/results/investment_case", {}),
    ("business case", "POST", "/api/results/business_case", {}),
    ("billing", "GET", "/api/results/billing", None),
    ("workbook", "GET", "/api/results/workbook.xlsx", None),
    ("report", "POST", "/api/projects/{n}/reports/generate", {}),
    ("flow", "GET", "/api/projects/{n}/flow", None),
]
a = App()
for n in sys.argv[1:]:
    a.post(f"/api/projects/{a.pid(n)}/activate")
    print("=====", n)
    for label, m, path, body in STEPS:
        code, r = a.call(m, path.format(n=n), ok=False, **({"json": body} if body is not None else {}))
        print(f"{label:17} {code} {short(r if not isinstance(r, bytes) else len(r), 330)}")
