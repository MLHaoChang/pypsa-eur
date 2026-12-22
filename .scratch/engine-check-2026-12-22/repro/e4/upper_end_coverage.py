# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-04: how often the 95 % range's upper end lies below the true LOLE, 300 runs of 500 draws.

One representative week, weight 52.14, repairs of 50 h. ``normal``: mean + 1.96
standard errors (today). ``gamma``: Fay and Feuer (1997) for weighted sums, one
event more at the heaviest draw seen. ``gamma+``: the same, where one event more
weighs at least h*, the mean hours without the stores over the worst 3.69/n
share of draws that have any: a store can only take shortfall away. Run from pypsa-gui/backend.
"""

import dataclasses
import sys
import types

import numpy as np
from scipy.stats import chi2

sys.path.insert(0, ".")
from services.adequacy import mc as M
from services.adequacy.copt import CoptUnit

RUNS, N, H, W = 300, 500, 168, 52.14


def inputs(n, q, load, stores=(), events=()):
    return M.MCInputs(
        units=tuple(CoptUnit(f"u{i}", 1.0, q, mttr_hours=50.0) for i in range(n)),
        residual=np.broadcast_to(np.asarray(load, float), (H,)).copy(),
        weights=np.full(H, W),
        periods=(("ALL", 0, H),),
        storage=tuple(stores),
        common_cause=tuple(events),
        nyears=1.0,
    )


day = 0.75 + 0.25 * np.sin(np.arange(H) * 2 * np.pi / 24)
event = types.SimpleNamespace(name="ev", q=0.001, mttr_hours=50.0, members=(0, 1))
FLEETS = {
    "1 of 2, q 1.85 %": inputs(2, 0.0185, 1.0),
    "2 of 3, q 1.07 %": inputs(3, 0.0107, 2.0),
    "1 of 2, q 5 %, battery 8 h": inputs(
        2, 0.05, 1.0, [M.StorageSpec("b", 1.0, 8.0, 0.95, 0.95)]
    ),
    "1 of 2, q 5 %, battery 40 h": inputs(
        2, 0.05, 1.0, [M.StorageSpec("b", 1.0, 40.0, 0.95, 0.95)]
    ),
    "2 of 3 by day, battery 12 h": inputs(
        3, 0.03, 2.4 * day, [M.StorageSpec("b", 1.0, 12.0, 0.95, 0.95)]
    ),
    "1 of 2, q 0.5 %, shared event": inputs(2, 0.005, 1.0, events=[event]),
}


def draws(inp, count, seed):
    parts = []
    for k in range(0, count, 25_000):
        parts.append(M.simulate(inp, draws=min(25_000, count - k), seed=(seed, k))[0])
    return np.concatenate(parts)


def gamma_upper(x, least=0.0):
    n = len(x)
    y, v = x.sum() / n, (x**2).sum() / n**2
    w = max(x.max(), least) / n
    if w == 0.0:
        return 0.0
    return (v + w * w) / (2 * (y + w)) * chi2.ppf(0.975, 2 * (y + w) ** 2 / (v + w * w))


print(
    f"{'fleet':32s} {'true':>6s} {'draws':>5s} {'none':>5s}  below the truth: normal  gamma  gamma+   h*   mean upper end: normal gamma+"
)
for name, inp in FLEETS.items():
    truth = draws(inp, 400_000, 99)
    runs = draws(inp, RUNS * N, 7).reshape(RUNS, N)
    bare = draws(dataclasses.replace(inp, storage=()), 20 * N, 11)
    top = max(1, min(round(len(bare) * 3.689 / N), (bare > 0).sum()))
    least = np.sort(bare)[-top:].mean()
    normal = [M._mean_ci(x)[1][1] for x in runs]
    gamma = [gamma_upper(x) for x in runs]
    plus = [gamma_upper(x, least) for x in runs]
    t = truth.mean()
    short = [np.mean(np.array(u) < t) * 100 for u in (normal, gamma, plus)]
    print(
        f"{name:32s} {t:6.2f} {(runs > 0).sum(axis=1).mean():5.1f} "
        f"{np.mean((runs == 0).all(axis=1)) * 100:4.0f}%  "
        f"{'':17s}{short[0]:5.1f}%  {short[1]:4.1f}%  {short[2]:4.1f}% {least:6.0f}"
        f"{'':17s}{np.mean(normal):6.1f} {np.mean(plus):6.1f}",
        flush=True,
    )
