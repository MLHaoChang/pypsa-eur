# ruff: noqa  (audit repro script, run by hand)
import json
import sys

sys.path[:0] = ["/home/user/pypsa-eur/pypsa-gui/backend", "/home/user/pypsa-eur"]
from services.reports import evidence as E

r = json.load(open("/tmp/claude-0/s/544671803912/scratchpad/rev-reliab/site.json"))[
    "report"
]
p = r["sections"]["certification"]["payload"]
for row in E._t_certification(p).rows:
    print(">> report:", row)
