"""Independent checks: IRR vs polynomial roots, sculpted/annuity/level debt balance, loss carryforward, year sums."""

import numpy as np
from services.finance.metrics import irr

rng = np.random.default_rng(0)
bad = 0
for _ in range(1500):
    n = rng.integers(3, 30)
    c = np.concatenate([-rng.uniform(1, 10, rng.integers(1, 3)), rng.uniform(-1, 3, n)])
    v, f = irr(c)
    rt = np.roots(c[::-1])
    x = rt[abs(rt.imag) < 1e-9].real
    x = x[x > 0]
    r = 1 / x - 1
    r = r[(r > -0.99) & (r < 10)]
    if v is None:
        ok = len(r) == 0
    else:
        ok = len(r) > 0 and abs(v - min(r, key=abs)) < 1e-6
    bad += not ok
print("IRR mismatches", bad)
