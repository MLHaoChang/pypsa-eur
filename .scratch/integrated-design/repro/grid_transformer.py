# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): the data centre with a second transformer at the grid connection, one on each main section, each able to carry the whole 40 MW.
# h/yr, every line at its bad end, both boards in two sections. Grid connection: 18.4 (average) or 34.6 h/yr (bad end proposed on 23 December).
import sys, os; sys.path.insert(0, os.path.dirname(__file__))
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'engine_sections.py')).read().split("for kinds in ([6]")[0]; exec(src)
def run(name, kinds, tab, q=.1231, rep=478):
    n = 400000; cols = []
    for i, m in enumerate(kinds): U = ups(m, q, rep, tab, seed=3 + i); cols.append(U[r.integers(0, len(U), n)])
    hr = r.integers(0, 168, n); l = L[hr]; dark = DARK[hr]; A = np.stack([cols[i][:, j] for j in range(max(kinds)) for i in range(len(kinds) - 1, -1, -1) if j < kinds[i]], 1); m = A.shape[1]
    short = lambda X, grid, need: (grid + 10.0 * X.sum(1) < need - 1e-6).mean()
    off, on, rest = short(A, 0, l), short(A, GRID, l), .20 + .09 + 2 * C
    for G in (18.4, 34.6):
        out = {}
        for two in (0, 1):
            u = G / 8760; miss = 8760 * u * u if two else G; best = None
            for k in range(m):                       # k engines on section 1 (grid transformer 1), the others on section 2 (transformer 2, if there is one)
                for sun in (1, 2):
                    s1 = short(A[:, k:], GRID if two else 0, dark if sun == 1 else l); s2 = short(A[:, :k], GRID, dark if sun == 2 else l)
                    b = s1 * ((4 + k + (sun == 1)) * C + 4 / 15) + s2 * ((3 + two + m - k + (sun == 2)) * C + 4 / 15)
                    if best is None or b < best[0]: best = (b, k, sun)
            out[two] = f'grid out {miss * off:.2f}, grid there {(8760 - miss) * on:.2f}, sections {best[0]:.2f} (k {best[1]}, sun {best[2]}), rest {rest:.2f}, SUM {miss * off + (8760 - miss) * on + best[0] + rest:.2f}'
        print(f'{name} {kinds} grid {G}: one transformer: {out[0]} | two: {out[1]}', flush=True)
for kinds in ([4], [5], [6], [7], [8], [4, 1], [4, 2], [4, 3], [4, 4]): run('95 %', kinds, e.HIGH)
for kinds in ([4], [5], [6], [7], [8], [4, 1], [4, 2], [4, 3]): run('mean', kinds, e.MEAN)
