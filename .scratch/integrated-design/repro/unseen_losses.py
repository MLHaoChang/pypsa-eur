# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
"""Bound for losses not yet seen: P(a year has a loss), upper end x mean missed in a year begun with all machines out, stores empty."""

import sys, time, logging, warnings

warnings.filterwarnings("ignore")
logging.disable(50)
import numpy as np
from scipy import stats

H = 8760


def cp(k, n, a=0.05):
    return np.where(k >= n, 1.0, stats.beta.ppf(1 - a / 2, k + 1, np.maximum(n - k, 1)))


def chain(rng, q, mttr, h, n, down=None):
    r = 1 / mttr
    f = r * q / (1 - q)
    u = rng.random((n, h))
    x = np.empty((n, h), bool)
    s = (rng.random(n) < q) if down is None else np.full(n, down)
    for t in range(h):
        x[:, t] = s
        s = np.where(s, u[:, t] >= r, u[:, t] < f)
    return x


if sys.argv[1] == "cover":
    rng = np.random.default_rng(1)
    q, m = 0.01, 50.0
    pool = np.concatenate(
        [
            (chain(rng, q, m, H, 2000) & chain(rng, q, m, H, 2000)).mean(1)
            for _ in range(10)
        ]
    )
    worst = (chain(rng, q, m, H, 2000, True) & chain(rng, q, m, H, 2000, True)).mean(1)
    truth = q * q
    print(
        "truth %.3e pool %.3e  years with a loss %.4f"
        % (truth, pool.mean(), (pool > 0).mean())
    )
    print(
        "mean missed after a loss %.3e, from the worst state %.3e"
        % (pool[pool > 0].mean(), worst.mean())
    )
    for N in (20, 50, 100, 400):
        S = pool[rng.integers(0, pool.size, (4000, N))]
        mu = S.mean(1)
        se = S.std(1, ddof=1) / N**0.5
        st = mu + stats.t.ppf(0.975, N - 1) * se
        k = (S > 0).sum(1)
        b = cp(k, N) * worst.mean()
        print(
            N,
            "runs without a loss %.2f" % (k == 0).mean(),
            "covered: Student %.3f  bound %.3f  larger of both %.3f"
            % (
                (st >= truth).mean(),
                (b >= truth).mean(),
                (np.maximum(st, b) >= truth).mean(),
            ),
            "width at 0 losses: bound %.4f %%, plain %.3f %%"
            % (100 * cp(0, N) * worst.mean(), 100 * cp(0, N)),
        )
else:
    import pypsa
    from services.adequacy import product_dispatch as P

    n = pypsa.Network(sys.argv[1])
    per = int(sys.argv[2])
    k = int(sys.argv[3])
    s = P.read_site(n, **({} if per == 0 else {"period": per}))
    d = P.Dispatch(s)
    rng = np.random.default_rng(2)
    ms = [m for m in s.machines if m.q]
    print(
        [(m.name, m.q, m.mttr_hours) for m in ms],
        "no data:",
        [m.name for m in s.machines if m.q is None],
    )
    y = s.year
    late = 720
    res = []
    t0 = time.time()
    for month in range(12):
        a = month * 730
        h = np.concatenate([np.roll(y, -a), np.resize(np.roll(y, -a), late)])
        for _ in range(k):
            down = {
                m.name: chain(rng, m.q, m.mttr_hours, h.size, 1, True)[0] for m in ms
            }
            acc = d.run(down, h, full=0.0)
            for p, (b, _t) in s.products.items():
                c = s.demand[b][y].sum()
                res.append(
                    (
                        month,
                        p,
                        acc.short[p][: y.size].sum() / c,
                        (acc.short[p] - acc.made_up[p])[: y.size].sum() / c,
                    )
                )
    for p in s.products:
        r = np.array([(m, a, b) for m, q, a, b in res if q == p])
        mm = np.array([r[r[:, 0] == i, 1].mean() for i in range(12)])
        print(
            p,
            "missed from the worst state: mean %.3f %%, highest month %.3f %%; never made up %.3f %%"
            % (100 * r[:, 1].mean(), 100 * mm.max(), 100 * r[:, 2].mean()),
            "%.0f s" % (time.time() - t0),
        )
