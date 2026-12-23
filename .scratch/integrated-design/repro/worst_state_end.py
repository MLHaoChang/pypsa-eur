# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
"""How often the upper end of W's mean is too low: t range against the end that is exact for exponential values."""

import numpy as np
from scipy import stats

rng = np.random.default_rng(1)
N = 200000
C = {
    "exponential": lambda s: rng.exponential(1, s),
    "gamma, half as skewed": lambda s: rng.gamma(4, 0.25, s),
    "longest of 3 repairs": lambda s: rng.exponential(1, (*s, 3)).max(-1) / (11 / 6),
    "repair + rest of the year": lambda s: (
        0.6 * rng.exponential(1, s) + rng.gamma(9, 0.4 / 9, s)
    ),
    "10 % five times longer": lambda s: (
        rng.exponential(1, s) * np.where(rng.random(s) < 0.1, 5, 1) / 1.4
    ),
}
for n in (20, 40):
    for a in (0.00625, 0.00625 / 12):
        t = stats.t.ppf(1 - a, n - 1)
        g = 2 * n / stats.chi2.ppf(a, 2 * n)
        print(f"runs {n}, allowed {a:.5f}: exact factor {g:.2f}")
        for k, f in C.items():
            x = f((N, n))
            m = x.mean(1)
            T = m + t * x.std(1, ddof=1) / n**0.5
            print(
                f"   {k:28s} too low: t {np.mean(T < 1):.5f}, exact {np.mean(m * g < 1):.5f}, larger {np.mean(np.maximum(T, m * g) < 1):.5f}; median end t {np.median(T):.2f}, larger {np.median(np.maximum(T, m * g)):.2f}"
            )
