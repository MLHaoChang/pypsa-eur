# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, island tuning: the search against a grid of all settings, on random small islands (one genset, one grid-forming
battery; islanding and a load step). usage: e8_gfm_tuning.py SEED N. Prints one line per disagreement and a count."""
import collections
import random
import sys

from gridspine.static import frequency as F
from gridspine.static import gfm_tuning as T

GRID_D = (1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0)
GRID_H = (0.5, 1.0, 2.0, 4.0, 7.0, 10.0)
B = T.GFM_BOUNDS


def island(rng):
    g, b = rng.choice((5.0, 10.0, 15.0, 20.0)), rng.choice((3.0, 5.0, 8.0, 12.0, 20.0))
    p0 = round(rng.uniform(0.3, 0.9) * g, 1)
    units = [F.Unit("g", "genset", p0, g, s_n=g / 0.8, p_max=g, r=0.04, h=rng.choice((1.0, 1.5, 3.0)), t_g=0.5,
                    step_mw=0.5 * g, ramp_mw_per_s=0.2 * g),
             F.Unit("b", rng.choice(("gfm_droop", "gfm_vsm")), 0.0, b, s_n=b / 0.95, p_min=-b, p_max=b, r=0.05,
                    h=1.0, tau_f=0.1, i_max_mw=rng.choice((1.0, 1.2, 1.5)) * b / 0.95)]
    return units, round(rng.uniform(0.2, 1.1) * (b + g - p0), 1), round(rng.uniform(0.2, 1.0) * b, 1)


def main(seed, n):
    rng, seen = random.Random(seed), collections.Counter()
    for k in range(n):
        units, imp, stp = island(rng)
        lim = {s: {"rocof_hz_per_s": r, "f_min_hz": 47.5, "f_max_hz": 52.0, "qss_band_hz": q}
               for r, q in [(rng.choice((1.0, 2.0, 3.0)), rng.choice((0.5, 1.0)))] for s in ("transition", "steady_island")}
        cases = [T.Case("E1", units, lambda u, dt, t, m=imp: F.e1_islanding(u, m, dt=dt, t_end=t)),
                 T.Case("E2", units, lambda u, dt, t, m=stp: F.e2_load_step(u, m, dt=dt, t_end=t))]
        rec = T.recommend_gfm_settings(cases, lim)
        seen[rec.status] += 1
        if rec.status not in ("not_achievable", "recommended"):
            continue
        tight, good = T.shrunk(lim, 0.1), []
        for d in GRID_D:
            for h in GRID_H:
                if all(F.judge(F.metrics(c.run(T.apply(units, d, h), 5e-3, 20.0), 500.0), tight).ok for c in cases):
                    good.append((d, h))
        if (rec.status == "not_achievable") == bool(good):
            seen["DISAGREE " + rec.status] += 1
            print(seed, k, rec.status, "grid passes at", good[:6], len(good), "| import", imp, "step", stp, lim["transition"],
                  [(u.model, u.p0, u.p_n, u.h, round(u.i_max_mw, 1)) for u in units], [c["binding_after"] for c in rec.cases], flush=True)
    print(seed, dict(seen))


main(int(sys.argv[1]), int(sys.argv[2]))
