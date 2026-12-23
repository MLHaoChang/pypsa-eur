# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
"""From how many loss years on the usual range is enough. Run beside unseen_losses.py."""

import pathlib
import sys
import numpy as np
from scipy import stats

src = pathlib.Path(__file__).with_name("unseen_losses.py").read_text()
src = src.split('if sys.argv[1] == "cover"')[0]
exec(src)
rng = np.random.default_rng(7)
for q, m in ((0.01, 50.0), (0.01, 200.0), (0.03, 50.0)):
    pool = np.concatenate(
        [
            (chain(rng, q, m, H, 2000) & chain(rng, q, m, H, 2000)).mean(1)
            for _ in range(10)
        ]
    )
    worst = (chain(rng, q, m, H, 1000, True) & chain(rng, q, m, H, 1000, True)).mean(1)
    w = worst.mean() + 1.96 * worst.std() / 1000**0.5
    truth = pool.mean()
    print(
        f"q {q} repair {m:g} h: exact {q * q:.2e}, pool {truth:.2e}, years with a loss {(pool > 0).mean():.3f}"
    )
    for N in (100, 400, 1000, 2000):
        S = pool[rng.integers(0, pool.size, (3000, N))]
        mu = S.mean(1)
        st = mu + stats.t.ppf(0.975, N - 1) * S.std(1, ddof=1) / N**0.5
        k = (S > 0).sum(1)
        b = np.maximum(st, cp(k, N) * w)
        c = lambda x: f"{(x >= truth).mean():.3f}"
        print(
            "  N",
            N,
            "loss years ~",
            int(np.median(k)),
            "Student",
            c(st),
            *(f"| bound below {K}: {c(np.where(k < K, b, st))}" for K in (10, 30, 100)),
            "| always",
            c(b),
            "| median end/truth: Student %.1f, both %.1f"
            % (np.median(st) / truth, np.median(b) / truth),
        )
