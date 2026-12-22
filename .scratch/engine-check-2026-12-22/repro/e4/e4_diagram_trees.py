# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Diagram, RAM, cut sets, criticality and common cause against every state."""

import itertools, math, random, numpy as np, logging

logging.disable(logging.WARNING)
from services.adequacy import rbd, ram, fmeca, common_cause as cc
from services.adequacy.rbd import Component as C, Series, Parallel, KofN, Standby

rnd = random.Random(3)
ctr = itertools.count()


def rt(d):
    if d == 0 or rnd.random() < 0.25:
        return C(
            f"c{next(ctr)}",
            rnd.choice([0.01, 0.05, 0.2]),
            rnd.choice([4.0, 20.0, 100.0]),
            rnd.choice([2.5, 4.0, 10.0]),
        )
    k = tuple(rt(d - 1) for _ in range(rnd.randint(2, 3)))
    nm = f"b{next(ctr)}"
    t = rnd.choice("SPKM")
    if t == "S":
        return Series(nm, k, capacity_mw=5.0)
    if t == "P":
        return Parallel(nm, k, capacity_mw=5.0)
    if t == "K":
        return KofN(nm, k, k=rnd.randint(1, len(k)), capacity_mw=5.0)
    tot = sum(rbd.capacity_mw(x) for x in k)
    return KofN(nm, k, threshold_mw=tot * rnd.choice([0.4, 0.7, 0.99]), capacity_mw=5.0)


def up(b, s):
    if isinstance(b, C):
        return s[b.name]
    u = [up(c, s) for c in b.children]
    if isinstance(b, Series):
        return all(u)
    if isinstance(b, Parallel):
        return any(u)
    if b.k:
        return sum(u) >= b.k
    return (
        sum(rbd.capacity_mw(c) for c, x in zip(b.children, u) if x)
        >= b.threshold_mw - 1e-6
    )


def brute(b):
    cs = rbd.components(b)
    A = F = 0
    downsets = []
    for st in itertools.product((0, 1), repeat=len(cs)):
        s = {c.name: x for c, x in zip(cs, st)}
        p = math.prod(1 - c.q if x else c.q for c, x in zip(cs, st))
        if up(b, s):
            A += p
            for c in cs:
                if s[c.name]:
                    t = dict(s)
                    t[c.name] = 0
                    if not up(b, t):
                        F += p * c.q / ((1 - c.q) * c.mttr_hours)
        else:
            downsets.append(frozenset(c.name for c in cs if not s[c.name]))
    m = []
    for d in sorted(downsets, key=len):
        if not any(o <= d for o in m):
            m.append(d)
    return A, F, set(m)


w = [0, 0, 0, 0]
n = 0
while n < 250:
    b = rt(2)
    cs = rbd.components(b)
    if len(cs) > 12 or isinstance(b, C):
        continue
    n += 1
    A, F, M = brute(b)
    r = ram.system_ram(b)
    w[0] = max(w[0], abs(A - rbd.availability(b)))
    if F > 0:
        w[1] = max(
            w[1],
            abs(r.mtbf_h / (A / F) - 1),
            abs(r.mttr_h / ((1 - A) / F) - 1) if A < 1 else 0,
        )
    got, tr = fmeca.cut_sets(b, 3)
    if set(got) != {m for m in M if len(m) <= 3} or (tr != any(len(m) > 3 for m in M)):
        w[2] += 1
        ex = (b, got, tr, M)
    t = fmeca.fmeca_table(b, critical_peak_mw=10, voll_eur_per_mwh=1000)
    for row in t["rows"]:
        c = next(c for c in cs if c.name == row["name"])
        A1 = brute(fmeca._perfect(b, c.name))[0]
        w[3] = max(
            w[3], abs(row["criticality_eur_per_year"] - (A1 - A) * 8760 * 10 * 1000)
        )
print(
    "RBD avail err",
    w[0],
    "MTBF/MTTR rel",
    w[1],
    "cutset mismatches",
    w[2],
    "crit err EUR",
    w[3],
)
if w[2]:
    print(ex)
# common cause: brute sum
tot = 0
for i in range(60):
    cs = tuple(
        C(f"x{j}", rnd.choice([0.01, 0.05, 0.1]), rnd.choice([5.0, 50.0]), 1.0)
        for j in range(4)
    )
    b = KofN("k", cs, k=rnd.randint(1, 4))
    be = rnd.choice([0, 0.05, 0.1, 0.3])
    g = cc.CommonCauseGroup("g", "gas_supply", ("x0", "x1", "x2"), be)
    lam = [c.q / ((1 - c.q) * c.mttr_hours) for c in cs]
    q = [
        (l * (1 - be) * c.mttr_hours) / (1 + l * (1 - be) * c.mttr_hours)
        if j < 3
        else c.q
        for j, (c, l) in enumerate(zip(cs, lam))
    ]
    lc = be * sum(lam[:3]) / 3
    rc = sum(c.mttr_hours for c in cs[:3]) / 3
    qc = lc * rc / (1 + lc * rc)
    A = 0
    for st in itertools.product((0, 1), repeat=5):
        p = math.prod(1 - a if x else a for a, x in zip(q + [qc], st))
        u = [x and (st[4] or j == 3) for j, x in enumerate(st[:4])]
        A += p * (sum(map(bool, u)) >= b.k)
    tot = max(tot, abs(A - cc.availability(b, [g])))
print("common cause err", tot)
# single member total unavailability with beta: kept?
c = C("a", 0.05, 50.0)
d = C("b", 0.05, 50.0)
print(
    "member unavail with beta .5:",
    1 - cc.availability(Series("s", (c, C("z", 0.0, 1.0))), []),
    1 - (1 - 0.05),
)
# RAM support by hand
c = C("a", 0.02, 40.0)
s = ram.Support(10, 20, 100, 2)
r = ram.system_ram(Series("s", (c,)), {"a": s})
lam = 0.02 / (0.98 * 40)
print(
    "Ao",
    r.operational,
    1 / (1 + lam * 70 + 100 / 8760),
    "PM h",
    r.pm_h_per_yr,
    "mdt",
    r.mdt_h,
)
print(
    "MTTR 0.5h typed ->",
    ram.system_ram(Series("s", (C("a", 0.001, 0.5),))).as_dict(),
    "true MTBF",
    0.5 * 0.999 / 0.001,
)
# standby CTMC: gillespie-free check by independent linear solve
p, q = C("p", 0.02, 40.0), C("q", 0.05, 10.0)
print("standby", rbd.availability(Standby("sb", p, q, 0.05)))
