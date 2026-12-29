# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Run from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> 0..4 (one case each, about 1 minute)
# throwaway: rule on master's step. hold = need above planned part, only with an import up
import numpy as np, sys
from services.adequacy import mc
from services.adequacy.copt import CoptUnit


def run(units, imp, load, stores, D, rule, seed=1, H=8736, p_fail=None):
    st = mc.sample_unit_states(units, H, D, seed)
    cap = np.array([u.capacity_mw for u in units])
    full = cap.sum()
    n, p, e, es, ed = mc.block_store_arrays(stores, 0, H, any_series=False)
    soc = np.repeat(e[:, None], D, axis=1)
    L = np.zeros(D)
    bound = 0
    rng = np.random.default_rng(99)
    on = np.zeros(D, bool)
    failed = np.zeros(D, bool)
    for h in range(H):
        s = np.array([x[:, h] for x in st])
        d = load[h] - (cap[:, None] * s).sum(0)
        need = np.maximum(d, 0)
        hold = np.zeros(D)
        if rule != "today":
            up = s[imp].any(0) if imp else np.zeros(D, bool)
            hold = np.where(up, np.maximum(need - max(load[h] - full, 0), 0), 0)
            if rule == "control":
                now = hold > 0
                start = now & ~on
                u = rng.random(D)
                failed = np.where(start, u < p_fail, failed) & now
                on = now
                hold = np.where(failed, hold, 0)
        bound += (hold > 0).sum()
        d = (
            mc._dispatch(
                d - hold, soc, p, e, es, ed, np.argsort(soc, axis=0, kind="stable")
            )
            + hold
        )
        L += d > mc.SHORTFALL_TOL
    return L.mean() * 8760 / H, 1.96 * L.std() * 8760 / H / D**0.5


U = lambda n, c, q=0.01: CoptUnit(name=n, capacity_mw=c, q=q, mttr_hours=6.0)
B = [mc.StorageSpec("b", 20.0, 2000.0, 1.0, 1.0)]
flat = np.full(8736, 80.0)
peak = np.where(np.arange(8736) % 24 < 4, 130.0, 80.0)
cases = {
    "two links 60": ([U("a", 60.0), U("b", 60.0)], [0, 1], flat),
    "link 60 never fails + genset 20": ([U("a", 60.0, 0.0), U("g", 20.0)], [0], flat),
    "genset and link both fail (60+20)": ([U("a", 60.0), U("g", 20.0)], [0], flat),
    "two links 60, planned shaving 130 for 4 h/day": (
        [U("a", 60.0), U("b", 60.0)],
        [0, 1],
        peak,
    ),
    "off grid, two gensets 60": ([U("a", 60.0), U("b", 60.0)], [], flat),
}
k = sys.argv[1]
u, i, l = list(cases.values())[int(k)]
print(
    list(cases)[int(k)],
    {
        r: "%.2f±%.2f" % run(u, i, l, s, 400, rr, p_fail=pf)
        for r, s, rr, pf in (
            ("today", B, "today", 0),
            ("held", B, "held", 0),
            ("control 0", B, "control", 0),
            ("control .1", B, "control", 0.1),
            ("none", [mc.StorageSpec("b", 0.0, 0.0, 1.0, 1.0)], "today", 0),
        )
    },
)
