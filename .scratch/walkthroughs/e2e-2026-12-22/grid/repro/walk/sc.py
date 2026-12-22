import csv
import math
import sys

import numpy as np
import rawpf

sys.path.insert(0, "/home/user/pypsa-eur")
from gridspine.templates.unit_params import load_unit_templates

B = "b19/bundle_h19"
d = rawpf.read(f"{B}/case39_h19.raw")
T = load_unit_templates()
P = {}
for r in T.params.itertuples():
    P.setdefault(r.unit_id, {})[r.param] = float(r.value)
MB = {u: float(T.units.at[u, "mbase_mva"]) for u in T.units.index}
st = {
    r["unit_id"]: int(float(r["status"]))
    for r in csv.DictReader(open(f"{B}/dispatch_h19.csv"))
}
nm = {int(b[0]): b[1].strip() for b in d["BUS"]}
kv = {int(b[0]): float(b[2]) for b in d["BUS"]}
ids = list(nm)
ix = {b: i for i, b in enumerate(ids)}
n = len(ids)
Y = np.zeros((n, n), complex)
c = 1.1
I = np.zeros(n)


def z(i, j, y, t=1):
    Y[i, i] += y / t**2
    Y[j, j] += y
    Y[i, j] -= y / t
    Y[j, i] -= y / t


for r in d["BRANCH"]:
    z(ix[int(r[0])], ix[int(r[1])], 1 / complex(float(r[3]), float(r[4])))
for a, b, cc, e in d["TRANSFORMER"]:
    sn = float(cc[3])
    zz = complex(float(b[0]), float(b[1]))
    xT = zz.imag * sn / 100
    K = 0.95 * c / (1 + 0.6 * xT)
    z(
        ix[int(a[0])],
        ix[int(a[1])],
        1 / (zz * K),
        1.0 if len(sys.argv) < 2 else float(cc[0]),
    )
bus = {v: k for k, v in nm.items()}
gb = {}
for u in MB:
    b = (
        bus[[x for x in nm.values() if u.endswith(x)][0]]
        if any(u.endswith(x) for x in nm.values())
        else None
    )
    p = P[u]
    i = ix[b]
    if "xd_pp" in p:
        if u in st and not st[u]:
            continue
        x = p["xd_pp"] * 100 / MB[u]
        if u == "G_BUS_31":
            zz = c * 0 + 1
            S = MB[u] / p["xd_pp"]
            m = c * 100 / S
            X = m / math.sqrt(1 + p["rx_sc"] ** 2)
            Y[i, i] += 1 / complex(X * p["rx_sc"], X)
        else:
            K = c / (1 + p["xd_pp"] * math.sin(math.acos(p["cos_phi"])))
            Y[i, i] += 1 / (complex(p["rx_sc"] * x, x) * K)
    else:
        I[i] += p["k_sc"] * MB[u] / 100
Z = np.linalg.inv(Y)
f = [r for r in csv.DictReader(open(f"{B}/fault_levels.csv")) if r["case"] == "max"]
w = []
for r in f:
    b = bus[r["bus"]]
    i = ix[b]
    s = 100 * (c / abs(Z[i, i]) + (abs(Z[i, :]) / abs(Z[i, i]) * I).sum())
    w.append(
        (s / float(r["sk_mva"]) - 1, r["bus"], round(s), round(float(r["sk_mva"])))
    )
w.sort()
print(w[0], w[-1], "median", np.median([x[0] for x in w]))
print([x for x in w if x[1] in ("BUS_01", "BUS_02", "BUS_16", "BUS_31")])
r = f[0]
print(
    "kA/MVA consistent:",
    max(
        abs(
            float(r["ikss_ka"]) * math.sqrt(3) * kv[bus[r["bus"]]] / float(r["sk_mva"])
            - 1
        )
        for r in f
    ),
)
