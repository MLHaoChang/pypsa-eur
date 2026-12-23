# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""eh_datacenter's solved week as a year of 8,760 different hours; one check, timed. year.py {n1|invest} workers"""

import hashlib, json, resource, shutil, sys, time, threading
from pathlib import Path
import numpy as np, pandas as pd, pypsa
from gridspine.drivers import campus_study as cs


def tree_mb():
    import os, re

    kb, parent = {}, {}
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                t = (d / "status").read_text()
                parent[int(d.name)] = int(re.search(r"PPid:\s+(\d+)", t)[1])
                kb[int(d.name)] = int((re.search(r"VmRSS:\s+(\d+)", t) or [0, 0])[1])
            except OSError:
                pass
    mine = {os.getpid()}
    for _ in range(4):
        mine |= {p for p, q in parent.items() if q in mine}
    return sum(kb.get(p, 0) for p in mine) / 1024


if __name__ == "__main__":
    S = Path(__file__).parent
    what, w = sys.argv[1], int(sys.argv[2])
    N = int(sys.argv[3]) if len(sys.argv) > 3 else 8760
    run = S / f"runs/year_{what}_{w}"
    shutil.rmtree(run, ignore_errors=True)
    shutil.copytree(S / "runs/eh_datacenter/chosen", run)
    rng = np.random.default_rng(1)
    h = pd.read_csv(run / cs.HOURLY_CSV)
    p = pd.read_csv(run / cs.PCC_CSV)
    f = rng.uniform(0.9, 1.0, N)

    def tile(t):
        t = pd.concat(
            [t[t["hour"] == i % 168].assign(hour=i) for i in range(N)],
            ignore_index=True,
        )
        return t

    h, p = tile(h), tile(p)
    h["p_mw"] *= f[h["hour"]]
    for c in p.columns:
        if c.endswith("_mw"):
            p[c] *= f[p["hour"]]
    h.to_csv(run / cs.HOURLY_CSV, index=False)
    p.to_csv(run / cs.PCC_CSV, index=False)
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=N, freq="h"))
    nc = run / "year.nc"
    n.export_to_netcdf(str(nc))
    m = json.loads((run / cs.CAMPUS_MANIFEST).read_text())
    m["network_path"] = str(nc)
    m["network_sha256"] = hashlib.sha256(nc.read_bytes()).hexdigest()
    (run / cs.CAMPUS_MANIFEST).write_text(json.dumps(m))
    cs.size_campus(run)
    peak = [0.0]
    stop = threading.Event()

    def watch():
        while not stop.wait(2):
            peak[0] = max(peak[0], tree_mb())

    threading.Thread(target=watch, daemon=True).start()
    t = time.perf_counter()
    out = (
        cs.planning_campus(run, workers=w)
        if what == "n1"
        else cs.invest_campus(run, workers=w)
    )
    d = time.perf_counter() - t
    stop.set()
    print(
        "RESULT",
        what,
        N,
        "hours",
        w,
        "processes",
        round(d),
        "s",
        round(peak[0]),
        "MB in all",
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "MB parent",
        {k: v for k, v in out.items() if k in ("verdict", "cases", "failures")},
        len(out.get("history", [])),
        [
            f.stat().st_size
            for f in (run / cs.PLANNING_CSV, run / cs.INVEST_DISPATCH_CSV)
            if f.is_file()
        ],
    )
