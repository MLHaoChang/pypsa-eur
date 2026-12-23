# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): what helps a microgrid whose engines are often out. Site, load, sun and wind of eh_microgrid, every hour of whole years,
# both boards in two sections, two hospital feeders. Shared failures: alpha factors of INL/EXT-21-62940 rev. 1, p. 387 (emergency diesels, fail to run).
# Greedy battery, no foresight, no load flow. argv: name of a set of cases.
import sys, warnings, logging, math; warnings.filterwarnings('ignore'); logging.disable(50); sys.path.insert(0, 'pypsa-gui/backend')
import numpy as np, project_templates.eh_templates as T
n = T.BUILDERS['eh_microgrid'](); H = 168
hosp = n.loads_t.p_set['hospital_load'].to_numpy(float) / .98; load = n.loads_t.p_set['residential'].to_numpy(float) + hosp
sun = n.generators_t.p_max_pu['pv_plant'].to_numpy(float) * 12; wind = n.generators_t.p_max_pu['wind_turbines'].to_numpy(float) * 6
MEAN = {7: [3.59e-3, 2.84e-3, 2.35e-3, 1.48e-3, 5.39e-4, 8.67e-5], 2: [1.38e-2], 3: [1.10e-2, 3.48e-3], 4: [7.06e-3, 4.55e-3, 1.54e-3], 5: [5.52e-3, 4.20e-3, 2.15e-3, 4.30e-4], 6: [4.01e-3, 3.44e-3, 2.43e-3, 1.07e-3, 3.08e-4], 8: [3.00e-3, 2.18e-3, 1.98e-3, 1.60e-3, 8.87e-4, 2.79e-4, 1.32e-4]}
HIGH = {7: [7.73e-3, 6.57e-3, 5.78e-3, 4.25e-3, 2.22e-3, 4.95e-4], 2: [3.32e-2], 3: [2.43e-2, 1.13e-2], 4: [1.62e-2, 1.20e-2, 5.99e-3], 5: [1.21e-2, 9.99e-3, 6.42e-3, 2.21e-3], 6: [9.16e-3, 8.24e-3, 6.53e-3, 3.85e-3, 1.65e-3], 8: [6.63e-3, 5.32e-3, 4.98e-3, 4.33e-3, 2.96e-3, 1.38e-3, 7.61e-4]}
def rates(m, lam, tab):
    """(own rate of one engine, [(k, rate of all events that take k of the m)])"""
    if m == 1 or tab is None: return lam, []
    a = tab[m]; a1 = 1 - sum(a); t = a1 + sum(k * x for k, x in enumerate(a, 2)); return lam * a1 / t, [(k, lam * m * x / t) for k, x in enumerate(a, 2)]
def sim(groups, q, rep, tab, P=6.0, E=24.0, years=1, draws=30000, seed=1, lost=None, dur=None, fuel=None, vre=1.0):
    """groups: engines per kind. lost: 'wind'/'solar' section gone (half of each kind) for dur hours on average; fuel: kinds without fuel for dur hours.
    Returns hours short for all load and for the hospital if homes are cut first: mean and half width, per year or per event."""
    r = np.random.default_rng(seed); N = sum(groups); mu = 1 / rep; lam = mu * q / (1 - q); up = r.random((draws, N)) >= q
    at = np.cumsum([0] + list(groups)); ev = [(i, *rates(g, lam, tab)) for i, g in enumerate(groups)]; own = np.concatenate([np.full(groups[i], a) for i, a, _ in ev])
    PP, EE = P, E; soc = np.full(draws, E); h = r.integers(0, H, draws); a = np.zeros(draws); b = np.zeros(draws)
    kind = np.concatenate([np.arange(g) for g in groups]) % 2
    def step(on=None):
        nonlocal up, soc, h
        ok = up; s, w, p = sun[h] * vre, wind[h] * vre, np.full(draws, PP)
        if on is not None and lost:
            ok = up & ~(on[:, None] & (kind == (0 if lost == 'solar' else 1))[None, :]); s = np.where(on & (lost == 'solar'), 0, s); w = np.where(on & (lost == 'wind'), 0, w); p = np.where(on & (lost == BAT), 0, p)
        if on is not None and fuel is not None:
            ok = up.copy(); 
            for i in fuel: ok[:, at[i]:at[i + 1]] &= ~on[:, None]
        need = load[h] - s - w - 3.0 * ok.sum(1); give = np.minimum(np.minimum(np.maximum(need, 0), p), soc * .94)
        soc = np.where(need > 0, soc - give / .94, np.minimum(EE, soc + np.minimum(-np.minimum(need, 0), p) * .94)); gap = need - give; hh = hosp[h]
        x = r.random(up.shape); up = np.where(up, x >= own, x < mu)
        for i, _, ks in ev:
            for k, rate in ks:
                for d in np.flatnonzero(r.random(draws) < rate): up[d, at[i] + r.permutation(groups[i])[:k]] = False
        h = (h + 1) % H; return gap > 1e-6, gap > load[(h - 1) % H] - hh + 1e-6
    for _ in range(int(2 * rep) + 336 if tab is not None else 336): step()
    if dur is None:
        for _ in range(8760 * years): x, y = step(); a += x; b += y
        a /= years; b /= years
    else:
        D = r.geometric(1 / dur, draws)
        for k in range(D.max()): on = D > k; x, y = step(on); a += x & on; b += y & on
    f = lambda z: (z.mean(), 1.96 * z.std() / draws**.5); return f(a), f(b)
BAT = 'wind'
C = 87 / 650 + 5.2 / 1000                          # h/yr per connection at the bad end
def total(groups, q, rep, tab, P=6.0, E=24.0, stores=((0,),), **kw):
    y = sim(groups, q, rep, tab, P, E, **kw); N = sum(groups); half = N / 2
    out = []
    per = {w: sim(groups, q, rep, tab, P, E, draws=20000, seed=5, lost=w, dur=87.0) for w in ('solar', 'wind')}
    fu = [sim(groups, q, rep, tab, P, E, draws=20000, seed=6, fuel=s, dur=24.0) for s in stores]
    for j in (0, 1):
        engines = y[j][0] + y[j][1]; store = .05 * sum(f[j][0] + f[j][1] for f in fu)
        boards = 2 * C + .036 + sum(((4 + half) * C + 4 / 15) * min(1, (per[w][j][0] + per[w][j][1]) / 87) for w in per)
        out.append((engines, store, boards, engines + store + boards, y[j][1]))
    return out
def show(name, *a, **k):
    A, B = total(*a, **k); print(f'{name:58s} all load: engines {A[0]:.2f} (of it +-{A[4]:.2f}), store {A[1]:.2f}, boards {A[2]:.2f}, sum {A[3]:.2f} | hospital, homes cut first: {B[0]:.2f}, {B[1]:.2f}, {B[2]:.2f}, sum {B[3]:.2f}', flush=True)
if __name__ == '__main__':
    print('load', load.min().round(1), load.mean().round(1), load.max().round(1), 'hospital', hosp.max().round(2)); w = sys.argv[1]
    if w == 'check':
        show('4 diesels, 5 %, 48 h, no shared', [4], .05, 48, None); show('4 diesels, 5 %, 48 h, shared 95 %', [4], .05, 48, HIGH); show('4 diesels, 10 %, 48 h, shared 95 %', [4], .10, 48, HIGH); show('4 diesels, 10 %, 478 h, shared 95 %', [4], .10, 478, HIGH)
    q, rep = .1231, 478
    if w == 'more':
        for m in (4, 5, 6, 8): show(f'{m} diesels, bad end', [m], q, rep, HIGH)
    if w == 'kinds':
        show('4 diesels + 2 of another kind, own fuel', [4, 2], q, rep, HIGH, stores=((0,), (1,))); show('4 diesels + 4 of another kind, own fuel', [4, 4], q, rep, HIGH, stores=((0,), (1,))); show('4 diesels + 1 of another kind, own fuel', [4, 1], q, rep, HIGH, stores=((0,), (1,)))
    if w == 'mixed':                                # what the search could offer: the 3 existing ones plus some of another kind
        for a in (1, 2, 3): show(f'3 existing + {a} of another kind, own fuel', [3, a], q, rep, HIGH, stores=((0,), (1,)))
        show('3 existing + 2 of another kind, same fuel store', [3, 2], q, rep, HIGH, stores=((0, 1),))
        show('7 diesels of one kind', [7], q, rep, HIGH)
    if w == 'mean':                                 # shared failures at their mean instead of the 95 % end; no shared failures at all
        for name, tab in (('mean', MEAN), ('none', None)):
            for g in ([4], [6], [3, 2], [3, 3]): show(f'engines {g}, bad end, shared failures: {name}', g, q, rep, tab, stores=((0,), (1,))[:len(g)])
        for g in ([4], [3, 2]): show(f'engines {g}, 12.31 % with 48 h', g, q, 48, HIGH, stores=((0,), (1,))[:len(g)])
        show('engines [3, 2], other seed', [3, 2], q, rep, HIGH, stores=((0,), (1,)), seed=9)
    if w == 'sun':
        show('4 diesels, sun and wind x 1.5', [4], q, rep, HIGH, vre=1.5); show('4 diesels, sun and wind x 2', [4], q, rep, HIGH, vre=2.0); show('4 diesels, sun and wind x 2, battery 9 MW 36 MWh', [4], q, rep, HIGH, 9, 36, vre=2.0)
    if w == 'site2':                                # a data centre while its grid connection is out: 10 MW gas engines, no battery, load as the template
        d = T.BUILDERS['eh_datacenter'](); L = d.loads_t.p_set.sum(axis=1).to_numpy(float) - 4 * d.generators_t.p_max_pu['rooftop_pv'].to_numpy(float); G = .0362 * 509.2
        print('data centre load less sun', L.min().round(1), L.max().round(1), 'grid out h/yr', round(G, 1))
        for x, y2 in ((.03, 24), (q, rep)):
            for gr in ([6], [7], [8], [4, 2], [4, 3], [4, 4], [4, 5], [4, 6]):
                r = np.random.default_rng(3); D = 200000; cnt = np.zeros(D, int)
                for g in gr:                          # up-times of a kind: long run of the same chain, sampled at its end
                    own, ks = rates(g, x / (1 - x) / y2, HIGH); up = r.random((4000, g)) >= x; got = []
                    for t in range(int(60 * y2)):
                        z = r.random(up.shape); up = np.where(up, z >= own, z < 1 / y2)
                        for k, rate in ks:
                            for j in np.flatnonzero(r.random(4000) < rate): up[j, r.permutation(g)[:k]] = False
                        if t > 5 * y2 and t % int(y2) == 0: got.append(up.sum(1))
                    cnt += r.choice(np.concatenate(got), D)
                sh = (10.0 * cnt < L[r.integers(0, H, D)] - 1e-6).mean(); print(f'  engines {gr}, {x:.1%} {y2} h: short {sh:.3f} of the time without grid = {G * sh:.2f} h/yr', flush=True)
    if w == 'battery':
        for P, E in ((9, 36), (12, 72), (12, 144)): show(f'4 diesels, battery {P} MW {E} MWh', [4], q, rep, HIGH, P, E)
        show('4 diesels, battery 12 MW 144 MWh, sun and wind x 2', [4], q, rep, HIGH, 12, 144, vre=2.0)
    if w == 'records':
        for m in (4, 5, 6):
            for x in (.01, .02, .03, .05, .07): show(f'{m} diesels, {x:.0%}, 48 h', [m], x, 48, HIGH)
    if w == 'records2':
        for m in (4, 5, 6):
            for x in (.03, .05, .07): show(f'{m} diesels, {x:.0%}, 478 h', [m], x, 478, HIGH)
