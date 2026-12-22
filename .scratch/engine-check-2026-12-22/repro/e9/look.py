# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""What the ranking sees and what it does not: per run, the island columns that are flat, and how many running sets the chosen hours cover."""
import sys
from pathlib import Path
import pandas as pd
from gridspine.drivers import campus_study as cs
assert "chk-hours" in cs.__file__, cs.__file__   # not the other checkout installed in this Python
from gridspine.static import frequency as F
for tid in sys.argv[1:]:
    run = Path(__file__).resolve().parent / "runs" / tid / "chosen"
    m = pd.read_csv(run / "campus_metrics.csv")
    print(tid, {c: (round(m[c].min(), 3), round(m[c].max(), 3)) for c in m.columns if c not in ("period", "hour")})
    campus = cs.load_run_campus(run)
    print("  tie-open flag", campus.tie_normally_open, "relays", len(campus.relays), "scenarios", (campus.island["requirements"] or {}).get("scenarios"))
    t = cs._island_tables(run)
    if t is None:
        continue
    hourly, pcc = cs.campus_tables(run)
    print("  tie open hours", int(pcc.tie_open.sum()), "of", len(pcc))
    chosen = set(cs.island_hours(run))
    sets = {}
    for (p, h), g in hourly.groupby(["period", "hour"]):
        r = g[["unit_id", "p_mw", "status"]].reset_index(drop=True)
        u = t[0][(t[0].period == p) & (t[0].hour == h)]
        cold = F.cold_gensets(campus, r, u)
        key = (int(p), tuple(sorted((k, round(v, 3)) for k, v in F._running_shares(campus, r, cold).items())), tuple(sorted(cold)))
        a = sets.setdefault(key, [0, 0]); a[0] += 1; a[1] += (p, h) in chosen
    for k, v in sorted(sets.items(), key=str):
        print("  running", k, "hours", v[0], "chosen", v[1])
