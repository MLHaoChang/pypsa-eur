# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): the data centre with a second transformer at the grid connection, one on each main section, each able to carry the whole 40 MW.
# h/yr, every line at its bad end, both boards in two sections. The two circuits share one limit of 40 MW.
import sys, os; sys.path.insert(0, os.path.dirname(__file__))
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'engine_sections.py')).read().split("for kinds in ([6]")[0]; exec(src)
# Values of GK A2, 23 December (claude/assumed-range-templates @4c95e3fc30): transformer 0.0283 a year x 3,311 h, breaker 4.0 h/yr, both transformers from one cause 1.5 h/yr,
# overhead line 0.17 h/yr per km, double line both circuits at once 0.03 per km.
KM = 5
CASES = {'one, no spare': (97.7, None), 'one, no spare, line': (97.7 + .17 * KM, None), 'one, spare in 192 h': (.0283 * 192 + 4.0, None), 'two, double line': (97.7 + .17 * KM, 1.5 + .03 * KM)}
def run(name, kinds, tab, q=.1231, rep=478, seed=3):
    n = 400000; cols = []
    for i, m in enumerate(kinds): U = ups(m, q, rep, tab, seed=seed + i); cols.append(U[r.integers(0, len(U), n)])
    hr = r.integers(0, 168, n); l = L[hr]; dark = DARK[hr]; A = np.stack([cols[i][:, j] for j in range(max(kinds)) for i in range(len(kinds) - 1, -1, -1) if j < kinds[i]], 1); m = A.shape[1]
    short = lambda X, grid, need: (grid + 10.0 * X.sum(1) < need - 1e-6).mean()
    off, on, rest = short(A, 0, l), short(A, GRID, l), .20 + .09 + 2 * C; best = {}
    for two in (0, 1):
        best[two] = min((s1 * ((4 + k + (sun == 1)) * C + 4 / 15) + s2 * ((3 + two + m - k + (sun == 2)) * C + 4 / 15), k, sun) for k in range(m) for sun in (1, 2)
                        for s1, s2 in [(short(A[:, k:], GRID if two else 0, dark if sun == 1 else l), short(A[:, :k], GRID, dark if sun == 2 else l))])
    print(f'{name} {kinds} draw {seed}: short without grid {off:.4f}, grid there {(8760 * on):.2f}, rest {rest:.2f}', flush=True)
    for c, (G, joint) in CASES.items():
        two = joint is not None; miss = 8760 * (G / 8760) ** 2 + joint if two else G; b = best[two]
        print(f'    {c}: without grid {miss:.2f} h, of it short {miss * off:.2f}, sections {b[0]:.2f} ({b[1]} on section 1, sun {b[2]}), SUM {miss * off + (8760 - miss) * on + b[0] + rest:.2f}', flush=True)
for seed in (3, 11):
    for kinds in ([4, 1], [6], [4, 2], [7], [4, 3], [8], [4, 4]): run('95 %', kinds, e.HIGH, seed=seed)
for kinds in ([6], [7], [4, 2], [4, 3]): run('mean', kinds, e.MEAN)
