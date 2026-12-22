# ruff: noqa: E402, E731, F403, F405, F811, F841
"""Independent RAW split + NR load flow (no repo parser)."""

import csv

import numpy as np


def sections(path):
    L = open(path).read().splitlines()
    ver = int(L[0].split(",")[2])
    sb = float(L[0].split(",")[1])
    f = float(L[0].split(",")[5])
    sec = {}
    cur = "BUS" if ver == 33 else "SYSTEM-WIDE"
    sec[cur] = []
    for ln in L[3:]:
        if ln.strip() == "Q":
            break
        if ln.startswith("0 / END OF"):
            cur = ln.split("BEGIN ")[1].replace(" DATA", "") if "BEGIN" in ln else None
            sec[cur] = []
            continue
        sec[cur].append(
            [
                x.strip().strip("'").strip()
                for x in next(csv.reader([ln.split(" / ")[0]], quotechar="'"))
            ]
        )
    return ver, sb, f, sec


def solve(path, raw=False):
    ver, sb, f, s = sections(path)
    B = s["BUS"]
    ix = {int(r[0]): k for k, r in enumerate(B)}
    n = len(B)
    Y = np.zeros((n, n), complex)
    S = np.zeros(n, complex)
    ide = np.array([int(r[3]) for r in B])
    V = np.ones(n, complex)
    for r in B:
        V[ix[int(r[0])]] = float(r[7]) * np.exp(1j * np.radians(float(r[8])))
    for r in s["LOAD"]:
        if int(r[2]):
            S[ix[int(r[0])]] -= (float(r[5]) + 1j * float(r[6])) / sb
    for r in s["FIXED SHUNT"]:
        if int(r[2]):
            Y[ix[int(r[0])]][ix[int(r[0])]] += (float(r[3]) + 1j * float(r[4])) / sb
    o = 1 if ver >= 35 else 0
    vs = {}
    pv = set()
    for r in s["GENERATOR"]:
        k = ix[int(r[0])]
        st = int(r[14 + o])
        if not st:
            continue
        S[k] += (float(r[2]) + 1j * float(r[3])) / sb
        if ide[k] == 3:
            vs.setdefault(k, float(r[6]))
        elif float(r[4]) > float(r[5]):
            vs.setdefault(k, float(r[6]))
            pv.add(k)
    for r in s["BRANCH"]:
        rt = 7 + 12 if ver >= 35 else 9
        # GI BI GJ BJ ST
        g = [
            float(x)
            for x in r[(19 + 0 if ver >= 35 else 9) : (23 if ver >= 35 else 13)]
        ]
        st = int(r[23 if ver >= 35 else 13])
        if not st:
            continue
        i, j = ix[int(r[0])], ix[int(r[1])]
        z = complex(float(r[3]), float(r[4]))
        b = float(r[5])
        if z == 0:
            z = 1e-4j
            print("  !! zero-impedance branch", r[:6])
        y = 1 / z
        Y[i, i] += y + 0.5j * b
        Y[j, j] += y + 0.5j * b
        Y[i, j] -= y
        Y[j, i] -= y
    T = s["TRANSFORMER"]
    for q in range(0, len(T), 4):
        a, b, c, d = T[q : q + 4]
        if int(a[11]) == 0:
            continue
        i, j = ix[int(a[0])], ix[int(a[1])]
        y = 1 / complex(float(b[0]), float(b[1]))
        t1 = float(c[0]) * np.exp(1j * np.radians(float(c[2])))
        t2 = float(d[0])
        Y[i, i] += y / abs(t1) ** 2 + complex(float(a[7]), float(a[8]))
        Y[j, j] += y / t2**2
        Y[i, j] -= y / (np.conj(t1) * t2)
        Y[j, i] -= y / (t1 * t2)
    alive = [k for k in range(n) if ide[k] != 4]
    for k, v in vs.items():
        V[k] = v * V[k] / abs(V[k])
    sl = [k for k in alive if ide[k] == 3]
    pq = [k for k in alive if k not in sl and k not in pv]
    pvq = [k for k in alive if k not in sl]
    for it in range(40):
        I = Y @ V
        m = V * np.conj(I) - S
        F = np.r_[m[pvq].real, m[pq].imag]
        if abs(F).max() < 1e-9:
            break
        dVa = 1j * np.diag(V) @ np.conj(np.diag(I) - Y @ np.diag(V))
        dVm = np.diag(V) @ np.conj(Y @ np.diag(V / abs(V))) + np.conj(
            np.diag(I)
        ) @ np.diag(V / abs(V))
        J = np.block(
            [
                [dVa[np.ix_(pvq, pvq)].real, dVm[np.ix_(pvq, pq)].real],
                [dVa[np.ix_(pq, pvq)].imag, dVm[np.ix_(pq, pq)].imag],
            ]
        )
        dx = -np.linalg.solve(J, F)
        va = np.angle(V)
        vm = abs(V)
        va[pvq] += dx[: len(pvq)]
        vm[pq] += dx[len(pvq) :]
        V = vm * np.exp(1j * va)
    else:
        raise RuntimeError("no conv")
    sl0 = sl[0]
    return {
        r[1]: (abs(V[ix[int(r[0])]]), np.degrees(np.angle(V[ix[int(r[0])]])))
        for r in B
        if ide[ix[int(r[0])]] != 4
    }, (V * np.conj(Y @ V) - S)[sl0] * sb
