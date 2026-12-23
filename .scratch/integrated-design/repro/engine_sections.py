# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): the data centre with both boards in two sections, by the number of 10 MW engines beside the grid connection. h/yr, every line at its bad end.
# Long-run chance that too few engines are up, from the chains of engine_measures.py; k engines are lost with the grid's section.
import sys, os; sys.argv = ['x', 'none']; sys.path.insert(0, os.path.dirname(__file__))
import numpy as np, engine_measures as e
d = e.T.BUILDERS['eh_datacenter'](); L = d.loads_t.p_set.sum(axis=1).to_numpy(float) - 4 * d.generators_t.p_max_pu['rooftop_pv'].to_numpy(float); G = .0362 * 509.2; C = e.C
def ups(m, q, rep, tab, hist=4000, seed=3):
    r = np.random.default_rng(seed); own, ks = e.rates(m, q / (1 - q) / rep, tab); up = r.random((hist, m)) >= q; got = []
    for t in range(int(100 * rep)):
        z = r.random(up.shape); up = np.where(up, z >= own, z < 1 / rep)
        for k, x in ks:
            for j in np.flatnonzero(r.random(hist) < x): up[j, r.permutation(m)[:k]] = False
        if t > 5 * rep and t % int(rep) == 0: got.append(up.copy())
    return np.concatenate(got)
GRID = float(d.links.at['grid_import', 'p_nom']) * .995; DARK = d.loads_t.p_set.sum(axis=1).to_numpy(float); print('grid connection MW', GRID, 'site transformer', float(d.links.at['site_transformer', 'p_nom']), 'load less sun', L.min().round(1), L.max().round(1))
r = np.random.default_rng(1)
def table(name, kinds, tab, q=.1231, rep=478, beside=(0, 1, 2, 3)):
    """kinds: engines of each kind; the ones beside the grid connection are taken in turn from the kinds, first the last kind."""
    n = 400000; cols = []
    for i, m in enumerate(kinds): U = ups(m, q, rep, tab, seed=3 + i); cols.append(U[r.integers(0, len(U), n)])
    hr = r.integers(0, 168, n); l = L[hr]; dark = DARK[hr]; order = [cols[i][:, j] for j in range(max(kinds)) for i in range(len(kinds) - 1, -1, -1) if j < kinds[i]]; A = np.stack(order, 1); m = A.shape[1]
    short = lambda X, grid, need=None: (grid + 10.0 * X.sum(1) < (l if need is None else need) - 1e-6).mean()
    out, on = G * short(A, 0), (8760 - G) * short(A, GRID)
    for sun in ('grid', 'engines'):                  # the section the solar plant hangs on: it is lost with it, and its breaker counts there
        for k in beside:
            g = sun == 'grid'; s1, s2 = short(A[:, k:], 0, dark if g else None), short(A[:, :k], GRID, None if g else dark)
            b1 = s1 * ((4 + k + g) * C + 4 / 15); b2 = s2 * ((3 + m - k + (not g)) * C + 4 / 15); rest = .20 + .09 + 2 * C
            print(f'{name}, engines {kinds}, sun on the {sun} section, {k} beside the grid: grid out {out:.2f}, grid there {on:.2f}, grid section lost {b1:.2f} (short {s1:.2f}), engine section lost {b2:.2f} (short {s2:.2f}), both main sections with coupler {b1 + b2 + C:.2f}, rest {rest:.2f}, sum {out + on + b1 + b2 + rest:.2f}', flush=True)
for kinds in ([6], [7], [8], [4, 2], [4, 3], [4, 4]): table('95 % shares', kinds, e.HIGH)
for kinds in ([6], [7], [8], [4, 3]): table('mean shares', kinds, e.MEAN, beside=(1, 2))
for kinds in ([6], [7]): table('typed 3 %, 24 h, 95 % shares', kinds, e.HIGH, .03, 24)
