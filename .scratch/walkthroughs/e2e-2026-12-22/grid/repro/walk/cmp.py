# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging
import sys
import warnings

import numpy as np
import pypsa

warnings.filterwarnings("ignore")
logging.disable(50)
import rawpf


def pf(n):
    # generator buses: hold RAW setpoints as imported
    m = n.copy()
    sn = m.snapshots[:1]
    r = m.pf(sn)
    return m, r.converged.values.all()


src, raw = sys.argv[1:3]
d = rawpf.read(raw)
ids, V, F = rawpf.solve(d)
print(
    "REF |V|",
    np.round(abs(V), 5)[:14],
    " ang",
    np.round(np.degrees(np.angle(V)), 3)[:14],
    "loss",
    round(sum((x[4] + x[5]).real for x in F), 4),
)
for f in ("orig", "netcdf", "csv", "excel", "matpower"):
    n = pypsa.Network(f"exp_{src}.nc" if f == "orig" else f"re_{src}_{f}.nc")
    a = lambda c: (len(c), int(c.active.sum()) if len(c) else 0)
    print(
        f"{f:9s} buses {len(n.buses)} lines {a(n.lines)} trafos {a(n.transformers)} gens {a(n.generators)} loads {a(n.loads)} shunts {a(n.shunt_impedances)}"
    )
    try:
        m, ok = pf(n)
        v = m.buses_t.v_mag_pu.iloc[0].values
        an = np.degrees(m.buses_t.v_ang.iloc[0].values)
        k = min(len(v), len(V))
        print(
            "   conv",
            ok,
            "max d|V|",
            f"{abs(v[:k] - abs(V)[:k]).max():.2e}",
            "max dAng",
            f"{abs(an[:k] - np.degrees(np.angle(V))[:k]).max():.2e}",
            "loss",
            round(
                float(
                    sum(
                        (m.c[c].dynamic.p0.iloc[0] + m.c[c].dynamic.p1.iloc[0]).sum()
                        for c in ("Line", "Transformer")
                        if len(m.c[c].static)
                    )
                ),
                4,
            ),
        )
    except Exception as e:
        print("   PF failed:", type(e).__name__, str(e)[:150])
