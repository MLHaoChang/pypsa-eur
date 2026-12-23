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
r = np.random.default_rng(1)
for name, tab in (('95 % shares', e.HIGH), ('mean shares', e.MEAN)):
    for m in (6, 7, 8):
        if m not in tab: continue
        U = ups(m, .1231, 478, tab); l = L[r.integers(0, 168, len(U))]; short = lambda n: (10.0 * U[:, :n].sum(1) < l - 1e-6).mean()
        engines = G * short(m)
        for k in (0, 1, 2, 3):
            s = short(m - k); board = s * ((4 + k) * C + 4 / 15); rest = .20 + .09 + 2 * C
            print(f'{name}, {m} engines, {k} beside the grid: engines {engines:.2f}, grid section short {s:.2f} -> {board:.2f}, two couplers, cooling, faults not cleared {rest:.2f}, sum {engines + board + rest:.2f}', flush=True)
