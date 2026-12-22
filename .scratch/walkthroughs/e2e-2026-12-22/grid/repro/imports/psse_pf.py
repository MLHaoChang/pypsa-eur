# ruff: noqa: E402, E731, F403, F405, F811, F841
"""random PSS/E v33 cases -> imported n.pf() vs independent Ybus Newton from raw records"""

import logging
import math
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
logging.disable(50)
from gridspine.ingest.psse_import import build_network
from gridspine.ingest.psse_raw_parse import read_raw_text


def solve(Y, S, V0, slack, pv, pq):
    n = len(V0)
    Va = np.angle(V0)
    Vm = abs(V0)
    pvpq = pv + pq
    for it in range(40):
        V = Vm * np.exp(1j * Va)
        I = Y @ V
        mis = V * I.conj() - S
        F = np.r_[mis.real[pvpq], mis.imag[pq]]
        if abs(F).max() < 1e-11:
            return V
        dVa = 1j * np.diag(V) @ (np.diag(I) - Y @ np.diag(V)).conj()
        dVm = np.diag(V) @ (Y @ np.diag(V / Vm)).conj() + np.diag(I.conj()) @ np.diag(
            V / Vm
        )
        J = np.block(
            [
                [dVa.real[np.ix_(pvpq, pvpq)], dVm.real[np.ix_(pvpq, pq)]],
                [dVa.imag[np.ix_(pq, pvpq)], dVm.imag[np.ix_(pq, pq)]],
            ]
        )
        d = np.linalg.solve(J, -F)
        Va[pvpq] += d[: len(pvpq)]
        Vm[pq] += d[len(pvpq) :]
    raise RuntimeError


rng = np.random.default_rng(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
worst = 0
for trial in range(20):
    sb = [100.0, 250.0, 10.0][trial % 3]
    kv = {1: 230.0, 2: 230.0, 3: 115.0, 4: 34.5, 5: 13.8, 6: 115.0}
    CW, CZ, CM = rng.integers(1, 4), rng.integers(1, 4), rng.integers(1, 3)
    stat3 = [1, 1, 2, 3][trial % 4]
    f = lambda x: repr(float(x))
    buses = [f"{b},'B{b}',{k},{3 if b == 1 else 1},1,1,1,1.0,0" for b, k in kv.items()]
    ld = [
        (3, 0.3 * sb, 0.1 * sb),
        (4, 0.05 * sb, 0.02 * sb),
        (5, 0.05 * sb, 0.01 * sb),
        (6, 0.1 * sb, 0.03 * sb),
        (2, 0.1 * sb, 0),
    ]
    loads = [f"{b},'1',1,1,1,{p},{q}" for b, p, q in ld]
    fs = [(6, 0.01 * sb, 0.05 * sb), (3, 0, -0.03 * sb)]
    fsh = [f"{b},'1',1,{g},{q}" for b, g, q in fs]
    ss = (4, 0.02 * sb)
    br = [
        (1, 2, 0.01, 0.08, 0.05, 0.001, 0.002, 0.003, 0.004),
        (-1, 2, 0.0, 0.1, 0.0, 0, 0, 0, 0),
        (3, -6, 0.02, -0.05, 0.0, 0, 0, 0, 0),
    ]
    brs = [
        f"{i},{j},'{c}',{r},{x},{b},0,0,0,{gi},{bi},{gj},{bj},1,1,0"
        for c, (i, j, r, x, b, gi, bi, gj, bj) in enumerate(br, 1)
    ]
    n6 = len(kv)
    ix = {b: i for i, b in enumerate(kv)}
    Y = np.zeros((n6 + 1, n6 + 1), complex)
    for i, j, r, x, b, gi, bi, gj, bj in br:
        i, j = ix[abs(i)], ix[abs(j)]
        y = 1 / (r + 1j * x)
        Y[i, i] += y + 1j * b / 2 + gi + 1j * bi
        Y[j, j] += y + 1j * b / 2 + gj + 1j * bj
        Y[i, j] -= y
        Y[j, i] -= y
    for b, g, q in fs:
        Y[ix[b], ix[b]] += (g + 1j * q) / sb
    Y[ix[4], ix[4]] += 1j * ss[1] / sb

    def wind(bus, t):  # returns windv, nomv, actual pu ratio
        nom = [0, kv[bus] * rng.uniform(0.95, 1.05)][rng.integers(2)]
        N = nom or kv[bus]
        w = {1: t, 2: t * kv[bus], 3: t * kv[bus] / N}[CW]
        return w, nom, N

    def pair(r, x, sw, N, bus):  # give z on sys base -> file units
        if CZ == 1:
            return r, x
        s = sw / sb * (kv[bus] / N) ** 2
        r, x = r * s, x * s
        return (r, x) if CZ == 2 else (r * sw * 1e6, math.hypot(r, x))

    # 2w 2-3
    t1, t2 = rng.uniform(0.92, 1.08, 2)
    ang = rng.uniform(-30, 30)
    r, x = 0.005, 0.1
    sw = 0.7 * sb
    w1, n1, N1 = wind(2, t1)
    w2, n2, N2 = wind(3, t2)
    R, X = pair(r, x, sw, N1, 2)
    g, bm = 0.001, -0.01
    if CM == 1:
        M1, M2 = g, bm
    else:
        v = (N1 / kv[2]) ** 2
        M1 = g * sb * 1e6 * v
        M2 = math.hypot(g, bm) * sb / sw * v
    tr = [
        f"2,3,0,'1',{CW},{CZ},{CM},{f(M1)},{f(M2)},2,'T2',1",
        f"{f(R)},{f(X)},{sw}",
        f"{f(w1)},{f(n1)},{f(ang)}",
        f"{f(w2)},{f(n2)}",
    ]
    a, b = ix[2], ix[3]
    y = 1 / (r + 1j * x) / t2**2 if 0 else 1 / (r + 1j * x)
    # winding1 ratio t1 e^{j ang}, winding2 ratio t2: V1/(t1 e^ja) - V2/t2 = z I
    T1 = t1 * np.exp(1j * math.radians(ang))
    Y[a, a] += y / t1**2 + g + 1j * bm
    Y[b, b] += y / t2**2
    Y[a, b] -= y / (np.conj(T1) * t2)
    Y[b, a] -= y / (T1 * t2)
    # 3w 1-3-... (2,6,5)
    z = [0.002 + 0.05j, 0.003 + 0.04j, 0.004 + 0.09j]
    bs = [2, 6, 5]
    ts = rng.uniform(0.95, 1.05, 3)
    an = rng.uniform(-20, 20, 3)
    W = [wind(bb, t) for bb, t in zip(bs, ts)]
    sws = [0.5 * sb, 0.8 * sb, 0.6 * sb]
    out = []
    for k, (p, q) in enumerate([(0, 1), (1, 2), (2, 0)]):
        zz = z[p] + z[q]
        out += [*pair(zz.real, zz.imag, sws[k], W[p][2], bs[p]), sws[k]]
    v = (W[0][2] / kv[2]) ** 2
    M = (g, bm) if CM == 1 else (g * sb * 1e6 * v, math.hypot(g, bm) * sb / sws[0] * v)
    tr += [
        f"2,6,5,'1',{CW},{CZ},{CM},{f(M[0])},{f(M[1])},2,'T3',{stat3}",
        ",".join(map(f, out)) + ",1.0,0",
    ]
    tr += [f"{f(W[k][0])},{f(W[k][1])},{f(an[k])}" for k in range(3)]
    for k in range(3):
        if stat3 == k + 1 and k > 0:
            continue
        i = ix[bs[k]]
        y = 1 / z[k]
        T = ts[k] * np.exp(1j * math.radians(an[k]))
        Y[i, i] += y / ts[k] ** 2 + (g + 1j * bm if k == 0 else 0)
        Y[6, 6] += y
        Y[i, 6] -= y / np.conj(T)
        Y[6, i] -= y / T
    # keep 5 connected: line 4-? : 4 and 5 fed by unequal-kV branches
    br2 = [(3, 4, 0.01, 0.1, 0.02), (4, 5, 0.01, 0.1, 0.0)]
    for c, (i, j, r, x, b) in enumerate(br2):
        brs.append(f"{i},{j},'1',{r},{x},{b},0,0,0,.001,.002,.003,.004,1,1,0")
        i, j = ix[i], ix[j]
        y = 1 / (r + 1j * x)
        Y[i, i] += y + 1j * b / 2 + 0.001 + 0.002j
        Y[j, j] += y + 1j * b / 2 + 0.003 + 0.004j
        Y[i, j] -= y
        Y[j, i] -= y
    txt = "\n".join(
        [
            f"0,{sb},33,0,1,60.0",
            "t",
            "t",
            *buses,
            "0",
            *loads,
            "0",
            *fsh,
            "0",
            f"1,'1',0,0,9999,-9999,1.02,0,{sb}",
            "0",
            *brs,
            "0",
            *tr,
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            f"4,1,0,1,1.1,.9,0,100,'',{ss[1]},1,{ss[1]}",
            "0",
            "Q",
        ]
    )
    n, _, _, _ = build_network(read_raw_text(txt))
    res = n.pf(use_seed=False)
    S = np.zeros(7, complex)
    for b, p, q in ld:
        S[ix[b]] -= (p + 1j * q) / sb
    V = solve(
        Y, S, np.r_[1.02, np.ones(6)].astype(complex) * 1, [0], [], [1, 2, 3, 4, 5, 6]
    )
    vm = n.buses_t.v_mag_pu.iloc[0]
    va = n.buses_t.v_ang.iloc[0]
    mine = np.array([vm[f"B{b}"] * np.exp(1j * va[f"B{b}"]) for b in kv])
    e = abs(mine - V[:6]).max()
    worst = max(worst, e)
    print(CW, CZ, CM, stat3, bool(res.converged.all().all()), f"{e:.2e}")
print("worst", worst)
