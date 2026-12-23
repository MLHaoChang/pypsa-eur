# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
"""Three unfavourable ends: the split at W/50, and Clopper-Pearson on the sum of the values capped at W."""

import sys
import numpy as np
from scipy import stats


def cp(k, n, a):
    return np.where(k >= n, 1.0, stats.beta.ppf(1 - a, k + 1, np.maximum(n - k, 1e-9)))


def usual(S, a):
    N = S.shape[1]
    return S.mean(1) + stats.t.ppf(1 - a, N - 1) * S.std(1, ddof=1) / N**0.5


def split(S, W, a=0.01875):
    N = S.shape[1]
    x = W / 50
    k = (S > 1e-9).sum(1)
    f = np.where(k >= 30, usual(np.minimum(S, x), 0.0125), x * cp(k, N, 0.0125))
    return np.minimum(1, f + W * cp((S > x).sum(1), N, 0.00625))


def total(S, W):
    N = S.shape[1]
    return np.minimum(
        1,
        W * cp(np.minimum(S, W).sum(1) / W, N, 0.0125)
        + W * cp((S > W).sum(1), N, 0.00625),
    )


def proven(S, W):
    N = S.shape[1]
    k = np.ceil(np.minimum(S, W).sum(1) / W - 1e-9)
    return np.minimum(
        1,
        W * np.where(k > 0, cp(k, N, 0.00625), cp(0, N, 0.0125))
        + W * cp((S > W).sum(1), N, 0.00625),
    )


rng = np.random.default_rng(5)
W = 0.025
e = rng.exponential


def cut(x):
    return x


C = [
    (
        "GK 1/2 small, 1/1000 large",
        400,
        lambda s: (
            (rng.random(s) < 0.5) * e(0.0002, s) + (rng.random(s) < 1e-3) * e(0.015, s)
        ),
        0.0001 + 0.000015,
    ),
    (
        "GK 1/300 large",
        100,
        lambda s: (
            (rng.random(s) < 0.5) * e(0.0002, s)
            + (rng.random(s) < 1 / 300) * e(0.015, s)
        ),
        0.0001 + 0.00005,
    ),
    (
        "GK every year, 1/2000",
        2000,
        lambda s: e(0.0002, s) + (rng.random(s) < 5e-4) * e(0.015, s),
        0.0002 + 0.0000075,
    ),
    (
        "two machines, 1/28",
        100,
        lambda s: (rng.random(s) < 1 / 28) * e(0.003, s),
        0.003 / 28,
    ),
    (
        "two machines, 1/28",
        400,
        lambda s: (rng.random(s) < 1 / 28) * e(0.003, s),
        0.003 / 28,
    ),
    ("1/110, long", 400, lambda s: (rng.random(s) < 1 / 110) * e(0.01, s), 0.01 / 110),
    (
        "two values, all or nothing at W, 1/50",
        400,
        lambda s: (rng.random(s) < 0.02) * W,
        0.02 * W,
    ),
    ("same, 1/3", 100, lambda s: (rng.random(s) < 1 / 3) * W, W / 3),
    ("same, 1/2000", 400, lambda s: (rng.random(s) < 5e-4) * W, 5e-4 * W),
    (
        "1/200 of 2 x W, E rest = W",
        400,
        lambda s: (rng.random(s) < 0.005) * e(W, s),
        0.005 * W,
    ),
    (
        "hydrogen-like, 0.7 % every year",
        400,
        lambda s: rng.gamma(1.2, 0.007 / 1.2, s),
        0.007,
    ),
    ("same, 60 years", 60, lambda s: rng.gamma(1.2, 0.007 / 1.2, s), 0.007),
    ("same, 2,000 years", 2000, lambda s: rng.gamma(1.2, 0.007 / 1.2, s), 0.007),
    (
        "small every year + 1/30 near W",
        60,
        lambda s: e(0.001, s) + (rng.random(s) < 1 / 30) * W,
        0.001 + W / 30,
    ),
]
print(
    "held, and median end / truth: usual | split W/50 | capped sum at W | with the proof"
)
for name, N, f, t in C:
    S = f((4000, N))
    R = [usual(S, 0.025), split(S, W), total(S, W), proven(S, W)]
    print(
        f"{name:40s}{N:5d}",
        *(
            "| %.4f %5.1f" % ((r >= t * (1 - 1e-12)).mean(), np.median(r) / t)
            for r in R
        ),
    )
