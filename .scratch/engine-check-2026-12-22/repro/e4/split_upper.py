# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# From GK A2 (14), 16:23Z; to be checked, not trusted. Cases A and B in NOTES.md.
import numpy as np
from scipy.stats import chi2
def fay_feuer_upper(s1, s2, n, w, alpha):
    y = s1 / n + w
    v = s2 / n**2 + w * w
    return v / (2 * y) * chi2.ppf(1 - alpha, 2 * y * y / v) if y > 0 else 0.0
def split_upper(x, zx, z, z0, period, alpha=0.0125):
    # x, zx: with/without stores, SAME n draws; z: storeless, N own draws; z0: storeless, only to choose c
    n, N = len(x), len(z)
    def bound(a, b, na, nb, c):
        ka, kb = n / na, N / nb
        return (fay_feuer_upper(a.sum()*ka, (a**2).sum()*ka, n, c/n, alpha)
              + fay_feuer_upper(b.sum()*kb, (b**2).sum()*kb, N, period/N, alpha))
    q = [.9, .95, .97, .98, .99, .995, .998, .999, .9995]
    cs = np.unique(np.r_[0.0, np.quantile(z0, q), z0.max()])
    c = min(cs, key=lambda c: bound(z0*(z0<=c), z0*(z0>c), len(z0), len(z0), c))
    return bound(x*(zx<=c), z*(z>c), n, N, c), c
