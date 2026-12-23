# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
"""One machine's extra outages, all else the same: does the missed amount move the way effects() says?"""

import sys

sys.path.insert(0, "tests")
from types import SimpleNamespace as N
import numpy as np
from collections import Counter
from services.adequacy import product_dispatch as P, product_range as G
from tests.test_product_range import _random_site

a, k = int(sys.argv[1]), int(sys.argv[2])
c = N(q=0.05, mttr_hours=15.0, name="x")
more = N(q=0.15, mttr_hours=25.0, name="x")
H = 504
C = Counter()
for seed in range(a, a + k):
    rng = np.random.default_rng(seed)
    s = _random_site(rng)
    d = P.Dispatch(s)
    names = [m.name for m in s.machines]
    h = np.resize(s.year, H)
    acts = {p: G.effects(s, b) for p, (b, _t) in s.products.items()}
    base = {m: G._path(rng, c, H, False) for m in names}

    def lost(down):
        x = d.run(down, h)
        return {
            p: (x.short[p].sum(), (x.short[p] - x.made_up[p]).sum()) for p in s.products
        }

    b0 = lost(base)
    for m in names:
        r = lost({**base, m: base[m] | G._path(rng, more, H, False)})
        for p in s.products:
            for i, w in enumerate(("in time", "for good")):
                D = r[p][i] - b0[p][i]
                act = acts[p][m]
                total = s.demand[s.products[p][0]][s.year][:H].sum()
                kind = {
                    (True, False): "hurts",
                    (False, True): "helps",
                    (True, True): "both",
                    (False, False): "none",
                }[act]
                wrong = (D < -0.02 and not act[1]) or (D > 0.02 and not act[0])
                C[w, kind] += 1
                if wrong:
                    C[w, kind, "WRONG"] += 1
                    print(
                        seed,
                        w,
                        p,
                        m,
                        kind,
                        "changes by %.2f (%.3f %% of contract), base %.1f"
                        % (D, 100 * D / total, b0[p][i]),
                        [[s.buses[x] for x in g] for g in s.ranks],
                        flush=True,
                    )
print(dict(C))
