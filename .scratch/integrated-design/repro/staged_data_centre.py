# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): the staged data centre, per stage, one or two transformers at the grid connection, both boards in two sections.
# h/yr, every line at its bad end: engines 12.31 % x 478 h, joint failures at the 95 % ends; grid values of GK A2 as in grid_transformer.py with 5 km of overhead line. Grid by the template's energization schedule.
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'engine_sections.py')).read().split("for kinds in ([6]")[0])
s = e.T.BUILDERS['eh_datacenter_staged'](); load = s.loads_t.p_set.sum(axis=1); sun = 4 * s.generators_t.p_max_pu['rooftop_pv']
CAP = {y: float(s.links_t['eh_energization_mw']['grid_import'].loc[y].min()) for y in s.investment_periods}
print('grid MW by stage', CAP); G, JOINT, SPARE = 97.7 + .85, 1.65, .0283 * 192 + 4.0 + .85; u = G / 8760; rest = .20 + .09 + 2 * C
def stage(y, kinds, tab):
    n = 400000; cols = []
    for i, m in enumerate(kinds): U = ups(m, .1231, 478, tab, hist=12000 if y == 2027 else 4000, seed=SEED + i); cols.append(U[r.integers(0, len(U), n)])
    D = load.loc[y].to_numpy(float); S = sun.loc[y].to_numpy(float); hr = r.integers(0, len(D), n); dark = D[hr]; l = dark - S[hr]
    A = np.stack([cols[i][:, j] for j in range(max(kinds)) for i in range(len(kinds) - 1, -1, -1) if j < kinds[i]], 1); m = A.shape[1]
    short = lambda X, grid, need: (grid + 10.0 * X.sum(1) < need - 1e-6).mean()
    off, on = short(A, 0, l), short(A, CAP[y], l); out = []
    for two in (0, 1):
        miss = 8760 * u * u + JOINT if two else G; best = 9e9
        for k in range(m):
            for q in (1, 2):
                s1 = short(A[:, k:], CAP[y] if two else 0, dark if q == 1 else l); s2 = short(A[:, :k], CAP[y], dark if q == 2 else l)
                best = min(best, s1 * ((4 + k + (q == 1)) * C + 4 / 15) + s2 * ((3 + two + m - k + (q == 2)) * C + 4 / 15))
        out.append(miss * off + (8760 - miss) * on + best + rest)
        if not two: out.append(SPARE * off + (8760 - SPARE) * on + best + rest)
    print(f'  {y} engines {kinds}: load {l.min():.1f} to {l.max():.1f}, short without grid {off:.4f}, one transformer {out[0]:.2f}, with spare {out[1]:.2f}, two {out[2]:.2f}', flush=True)
for name, tab, SEED in (('95 %', e.HIGH, 3), ('95 %, other draw', e.HIGH, 11), ('mean', e.MEAN, 3)):
    print(name)
    for y, sets in ((2027, ([4], [4, 1], [5], [6], [4, 2])), (2030, ([4], [5], [6], [4, 1], [4, 2])), (2035, ([4], [6], [7], [8], [4, 1], [4, 2], [4, 3], [4, 4]))):
        for k in sets: stage(y, k, tab)
