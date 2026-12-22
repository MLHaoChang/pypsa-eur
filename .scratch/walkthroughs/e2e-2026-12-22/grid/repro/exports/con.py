# ruff: noqa: E402, E731, F403, F405, F811, F841
# .con/.dyr/.seq identities vs RAW on a campus with a 110 kV loop; trafo and lines; 150-degree; year-bundle dyr/con
import logging
import re
import sys
import warnings

warnings.filterwarnings("ignore")
logging.disable(50)
sys.path.insert(0, "/home/user/pypsa-eur")
import numpy as np
import pandapower as pp
import pandas as pd
import rawlf

from gridspine.handoff.bundle import export_bundle
from tests.gridspine import test_bundle as T

snap = (
    T.snapshot.__wrapped__()
    if hasattr(T.snapshot, "__wrapped__")
    else T.snapshot._get_wrapped_function()()
)
b = export_bundle("out/yr", T._inputs(snap))
raw = list(b.glob("*.raw"))[0]
sec = rawlf.sections(raw)[3]
ids = {(g[0], g[1]) for g in sec["GENERATOR"]}
txt = list(b.glob("*.dyr"))[0].read_text()
d = set(re.findall(r"^\s*(\d+) '\w+' '(\S+)\s*'", txt, re.M))
print("dyr heads", len(d), "not in raw", d - ids, "raw without dyr", ids - d)
br = {(r[0], r[1], r[2]) for r in sec["BRANCH"]}
tr = {(r[0], r[1], r[3]) for r in sec["TRANSFORMER"][::4]}
c = pd.read_csv(b / "contingencies.csv", dtype=str)
bb = c[c.kind == "branch"]
miss = [
    tuple(x)
    for x in bb[["from_bus_number", "to_bus_number", "ckt", "element_type"]].values
    if (str(int(float(x[0]))), str(int(float(x[1]))), x[2])
    not in (br if x[3] == "line" else tr)
]
print("con branches", len(bb), "missing", miss)
print(
    "ledger mentions PT/PMAX:",
    [
        l
        for l in (b / "ledger.md").read_text().splitlines()
        if "PMAX" in l or "max_p" in l or "ZSORCE" in l or "Q limit" in l
    ],
)
from pathlib import Path

# campus .con vs v35 raw
for p in (Path("out/nofilter/TEST_HUB_h1/psse_v35"),):
    s = rawlf.sections(next(p.glob("*.raw")))[3]
    con = next(p.glob("*.con")).read_text()
    br = {(r[0], r[1], r[2]) for r in s["BRANCH"]} | {
        (r[0], r[1], r[3]) for r in s["TRANSFORMER"][::4]
    }
    m = {(g[0], g[1]) for g in s["GENERATOR"]}
    print(
        "campus con bad",
        [
            x
            for x in re.findall(r"BUS (\d+) TO BUS (\d+) CIRCUIT '(\S+)", con)
            if x not in br
        ],
        [
            x
            for x in re.findall(r"MACHINE '(\S+)\s*' FROM BUS (\d+)", con)
            if x[::-1] not in m
        ],
    )
# 150 deg shift, own solver warm start; const-z
import rt

n = rt.base(trafo=dict(shift_degree=150.0))
pp.runpp(n, calculate_voltage_angles=True, init="dc")
rt.write_raw(n, "out/s150.raw")
t = open("out/s150.raw").read().splitlines()
ang = n.res_bus.va_degree.tolist()
k = 0
o = []
for ln in t:
    if re.match(r"^\d,'B\d", ln):
        q = ln.split(",")
        q[8] = f"{ang[k]:.4f}"
        k += 1
        ln = ",".join(q)
    o.append(ln)
open("out/s150w.raw", "w").write("\n".join(o) + "\n")
v, _ = rawlf.solve("out/s150w.raw")
print(
    "150deg",
    {k: np.round(x, 4) for k, x in v.items()},
    n.res_bus.round(4)[["vm_pu", "va_degree"]].values.tolist(),
)
n = rt.base(trafo=dict(vn_lv_kv=22.0))
n.load["const_z_p_percent"] = 100.0
n.load["const_z_q_percent"] = 100.0
pp.runpp(n)
print("constz pp P", n.res_load.values.tolist())
rt.write_raw(n, "out/z.raw")
print(rawlf.sections("out/z.raw")[3]["LOAD"])
