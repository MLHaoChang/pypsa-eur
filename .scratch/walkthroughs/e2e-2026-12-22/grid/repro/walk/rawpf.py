"""Independent RAW v33 reader (own field split) + Ybus Newton power flow. No repo code, no pandapower."""

import re
import sys

import numpy as np

SEC33 = ["BUS", "LOAD", "FIXED SHUNT", "GENERATOR", "BRANCH", "TRANSFORMER"]


def split(l):
    out = []
    cur = ""
    q = False
    for ch in l:
        if ch == "'":
            q = not q
            continue
        if ch == "/" and not q:
            break
        if ch == "," and not q:
            out.append(cur.strip())
            cur = ""
            continue
        cur += ch
    out.append(cur.strip())
    return out


def read(path):
    L = open(path, encoding="latin1").read().splitlines()
    h = split(L[0])
    sb = float(h[1])
    rev = int(float(h[2]))
    k = 3
    assert rev == 33, rev
    d = {}
    for s in SEC33:
        rows = []
        while not re.match(r"^\s*0\s*(/|$)", L[k]) and not L[k].startswith("Q"):
            if s == "TRANSFORMER":
                a = split(L[k])
                n = 4 if int(a[2] or 0) == 0 else 5
                rows.append([split(x) for x in L[k : k + n]])
                k += n
            else:
                rows.append(split(L[k]))
                k += 1
        k += 1
        d[s] = rows
    d["sb"] = sb
    return d


def solve(d, vset=True, tol=1e-10):
    sb = d["sb"]
    ids = [int(b[0]) for b in d["BUS"] if int(b[3]) != 4]
    ix = {b: i for i, b in enumerate(ids)}
    kv = {int(b[0]): float(b[2]) for b in d["BUS"]}
    n = len(ids)
    ide = {int(b[0]): int(b[3]) for b in d["BUS"]}
    Y = np.zeros((n, n), complex)
    br = []

    def add(i, j, y, bi, bj, t):  # t complex ratio at i
        yff = (y + bi) / abs(t) ** 2
        yft = -y / np.conj(t)
        ytf = -y / t
        ytt = y + bj
        Y[i, i] += yff
        Y[i, j] += yft
        Y[j, i] += ytf
        Y[j, j] += ytt
        return yff, yft, ytf, ytt

    for r in d["BRANCH"]:
        if int(float(r[13])) != 1:
            continue
        i, j = ix[abs(int(r[0]))], ix[abs(int(r[1]))]
        z = complex(float(r[3]), float(r[4]))
        b = 1j * float(r[5]) / 2
        Y[i, i] += complex(float(r[9]), float(r[10]))
        Y[j, j] += complex(float(r[11]), float(r[12]))
        br.append(
            (
                "L",
                abs(int(r[0])),
                abs(int(r[1])),
                r[2],
                i,
                j,
                add(i, j, 1 / z, b, b, 1.0),
            )
        )
    for a, b, c, e in d["TRANSFORMER"]:
        if int(float(a[11])) != 1:
            continue
        cw, cz, cm = int(a[4]), int(a[5]), int(a[6])
        i, j = ix[int(a[0])], ix[int(a[1])]
        z = complex(float(b[0]), float(b[1]))
        sbs = float(b[2] or sb)
        w1, w2 = float(c[0]), float(e[0])
        vb1, vb2 = kv[int(a[0])], kv[int(a[1])]
        n1 = float(c[1]) or vb1
        n2 = float(e[1]) if len(e) > 1 and float(e[1]) else vb2
        if cz == 2:
            z *= sb / sbs
        assert cz in (1, 2) and cm == 1
        if cw == 2:
            w1 /= vb1
            w2 /= vb2
        if cw == 3:
            w1 *= n1 / vb1
            w2 *= n2 / vb2
        Y[i, i] += complex(float(a[7]), float(a[8]))
        # ideal w1:1 at i, ideal 1:w2 at j -> z seen from j scaled by w2^2
        t = (w1 / w2) * np.exp(1j * np.deg2rad(float(c[2])))
        y = 1 / (z * w2**2)
        br.append(("T", int(a[0]), int(a[1]), a[3], i, j, add(i, j, y, 0, 0, t)))
    for r in d["FIXED SHUNT"]:
        if int(r[2]) == 1 and int(r[0]) in ix:
            Y[ix[int(r[0])], ix[int(r[0])]] += complex(float(r[3]), float(r[4])) / sb
    S = np.zeros(n, complex)
    V = np.ones(n, complex)
    pv = set()
    for r in d["LOAD"]:
        if int(r[2]) == 1 and int(r[0]) in ix:
            S[ix[int(r[0])]] -= complex(float(r[5]), float(r[6])) / sb
    for r in d["GENERATOR"]:
        if int(float(r[14])) == 1 and int(r[0]) in ix:
            i = ix[int(r[0])]
            qt, qb = float(r[4]), float(r[5])
            fixed = qt == qb
            S[i] += complex(float(r[2]), float(r[3]) if fixed else 0) / sb
            if not fixed:
                V[i] = float(r[6])
                pv.add(i)
    sl = [ix[b] for b in ids if ide[b] == 3]
    pv = [i for i in pv if i not in sl]
    pq = [i for i in range(n) if i not in pv and i not in sl]
    pvpq = sorted(pv + pq)
    for it in range(40):
        I = Y @ V
        mis = V * np.conj(I) - S
        F = np.r_[mis[pvpq].real, mis[pq].imag]
        if abs(F).max() < tol:
            break
        dVa = 1j * np.diag(V) @ np.conj(np.diag(I) - Y @ np.diag(V))
        E = np.diag(V / abs(V))
        dVm = np.diag(V) @ np.conj(Y @ E) + np.conj(np.diag(I)) @ E
        J = np.block(
            [
                [dVa[np.ix_(pvpq, pvpq)].real, dVm[np.ix_(pvpq, pq)].real],
                [dVa[np.ix_(pq, pvpq)].imag, dVm[np.ix_(pq, pq)].imag],
            ]
        )
        x = np.linalg.solve(J, -F)
        a = np.angle(V)
        m = abs(V)
        a[pvpq] += x[: len(pvpq)]
        m[pq] += x[len(pvpq) :]
        V = m * np.exp(1j * a)
    else:
        raise SystemExit("no convergence")
    flows = [
        (
            k,
            a,
            b,
            c,
            sb * V[i] * np.conj(y[0] * V[i] + y[1] * V[j]),
            sb * V[j] * np.conj(y[2] * V[i] + y[3] * V[j]),
        )
        for k, a, b, c, i, j, y in br
    ]
    return ids, V, flows


if __name__ == "__main__":
    d = read(sys.argv[1])
    ids, V, f = solve(d)
    print({k: len(v) for k, v in d.items() if k != "sb"})
    print(np.round(abs(V), 5)[:14], np.round(np.rad2deg(np.angle(V)), 3)[:14])
    print("losses MW", sum((x[4] + x[5]).real for x in f))
