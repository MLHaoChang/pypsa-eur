# ruff: noqa: E402, E731, F403, F405, F811, F841
import csv
import json
import sys

import numpy as np
import rawpf

h = sys.argv[1]
B = sys.argv[2]
d = rawpf.read(f"{B}/case39_h{h}.raw")
ids, V, F = rawpf.solve(d)
nm = {int(b[0]): b[1].strip() for b in d["BUS"]}
lf = {r["bus"]: r for r in csv.DictReader(open(f"{B}/lf_bus.csv"))}
c = [k for k in next(iter(lf.values()))]
print("cols", c)
dv = [(abs(abs(v) - float(lf[nm[i]]["vm_pu"])), nm[i]) for i, v in zip(ids, V)]
da = np.array(
    [np.degrees(np.angle(v)) - float(lf[nm[i]]["va_degree"]) for i, v in zip(ids, V)]
)
da -= da[0]
print("PF: max d|V|", max(dv), "max dAng", abs(da).max())
br = list(csv.DictReader(open(f"{B}/lf_branch_flow.csv")))
print("branch cols", list(br[0]), len(br), len(F))
# SC
led = json.load(open(f"{B}/ledger.json"))
P = led["params"] if "params" in led else None
sys.path.insert(0, "/home/user/pypsa-eur")
import gridspine.templates.unit_params as U

t = [getattr(U, n) for n in dir(U) if "load" in n.lower() and callable(getattr(U, n))]
print([x.__name__ for x in t])
print(list(led)[:12])
