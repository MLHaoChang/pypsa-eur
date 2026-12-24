# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): the data centres without drawing, after GK A2's method. Engines down of one type: a chain 0..m with own failures, own repairs and events on k of m,
# solved exactly; the split over the board sections by counting. Two transformers on a 5 km double line, or one without a spare. h/yr, every line at its bad end.
import sys, os, itertools; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.argv = ['x', 'none']
import contextlib, io, math, numpy as np
with contextlib.redirect_stdout(io.StringIO()): import engine_measures as e
C = e.C; Q, REP = .1231, 478.0
def down(m, tab=e.HIGH):
    own, ks = e.rates(m, Q / (1 - Q) / REP, tab); A = np.zeros((m + 1, m + 1))
    for j in range(m + 1):
        if j < m: A[j, j + 1] += (m - j) * own
        if j: A[j, j - 1] += j / REP
        for k, x in ks:
            for h in range(1, min(k, m - j) + 1):
                if k - h <= j: A[j, j + h] += x * math.comb(m - j, h) * math.comb(j, k - h) / math.comb(m, k)
    A -= np.diag(A.sum(1)); return np.linalg.lstsq(np.vstack([A.T, np.ones(m + 1)]), np.r_[np.zeros(m + 1), 1.0], rcond=None)[0]
def up_left(kinds, taken, tab):
    """Chance of n engines up among those left when taken[i] of type i are gone; which ones are down is random within a type."""
    out = np.array([1.0])
    for m, t in zip(kinds, taken):
        p = down(m, tab); left = m - t; v = np.zeros(left + 1)
        for j, pj in enumerate(p):
            for x in range(max(0, j - t), min(j, left) + 1): v[left - x] += pj * math.comb(left, x) * math.comb(t, j - x) / math.comb(m, j)
        out = np.convolve(out, v)
    return out
BAD = dict(G=97.7, both=1.65, both_add=.85, trip=4 / 15, rest=.29, C=C); GOOD = dict(G=18.4, both=.08, both_add=.85, trip=.10, rest=.21, C=.103)      # GOOD: the library's normal values; both circuits at once: 5 km x 0.017 or less
def case(net, cap, y, kinds, two, tab=e.HIGH, v=BAD):
    C = v['C']
    D = net.loads_t.p_set.sum(axis=1); S = 4 * net.generators_t.p_max_pu['rooftop_pv']
    if y: D, S = D.loc[y], S.loc[y]
    dark = D.to_numpy(float); l = dark - S.to_numpy(float); m = sum(kinds)
    short = lambda taken, grid, need: sum(p * (grid + 10.0 * n < need - 1e-6).mean() for n, p in enumerate(up_left(kinds, taken, tab)))
    none = [0] * len(kinds); G = v['G'] + (v['both_add'] if two else 0); miss = 8760 * (G / 8760) ** 2 + v['both'] if two else G
    base = miss * short(none, 0, l) + (8760 - miss) * short(none, cap, l) + v['rest'] + 2 * C; best = 9e9
    for one in itertools.product(*[range(k + 1) for k in kinds]):        # engines per type on section 1, beside the first grid circuit
        k = sum(one); rest = [a - b for a, b in zip(kinds, one)]
        for sun in (1, 2):
            s1 = short(one, cap if two else 0, dark if sun == 1 else l); s2 = short(rest, cap, dark if sun == 2 else l)
            best = min(best, s1 * ((4 + k + (sun == 1)) * C + v['trip']) + s2 * ((3 + two + m - k + (sun == 2)) * C + v['trip']))
    return base + best
if __name__ == '__main__':
    d, s = e.T.BUILDERS['eh_datacenter'](), e.T.BUILDERS['eh_datacenter_staged'](); E = s.links_t['eh_energization_mw']['grid_import']
    print('check: mean share down', [round(sum(j * x for j, x in enumerate(down(m))) / m, 4) for m in (2, 4, 6, 8)], 'wanted', Q)
    for name, net, cap, y in [('data centre', d, 39.8, None)] + [(f'staged {y}', s, float(E.loc[y].min()), y) for y in (2027, 2030, 2035)]:
        for two in (1, 0):
            for kinds in ([4, 1], [4, 2], [3, 3], [4, 3], [4, 4]):
                a, b = case(net, cap, y, kinds, two), case(net, cap, y, [sum(kinds)], two)
                print(f'{name}, {"two transformers" if two else "one, no spare"}, {kinds}: A {a:.2f}, B (one type of {sum(kinds)}) {b:.2f}, half way {(a + b) / 2:.2f}')
    # The gas supply takes every gas engine at once (GK A2: 0.78 h/yr Germany, 9.3 country unknown, bad ends). kinds[0] is on the gas line, kinds[1] has its own store.
    print('gas supply: share of its outages that is short, grid there; and the hours it adds')
    for name, net, cap, y in [('data centre', d, 39.8, None)] + [(f'staged {y}', s, float(E.loc[y].min()), y) for y in (2027, 2030, 2035)]:
        D = net.loads_t.p_set.sum(axis=1); S = 4 * net.generators_t.p_max_pu['rooftop_pv']; D, S = (D.loc[y], S.loc[y]) if y else (D, S); l = (D - S).to_numpy(float)
        for kinds in ([4, 0], [4, 1], [4, 2], [4, 3]):
            p = down(kinds[1]) if kinds[1] > 1 else np.array([1 - Q, Q]) if kinds[1] else np.array([1.0])
            sh = sum(pj * (cap + 10.0 * (kinds[1] - j) < l - 1e-6).mean() for j, pj in enumerate(p)); print(f'  {name} {kinds}: short {sh:.4f}, adds {.78 * sh:.2f} (Germany), {9.3 * sh:.2f} (unknown)')
