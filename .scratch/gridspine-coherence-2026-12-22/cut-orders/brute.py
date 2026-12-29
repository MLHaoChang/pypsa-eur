# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Issue 28 prototype, not product code. Run from pypsa-gui/backend with PYTHONPATH=.:<this folder>.
import itertools
import random
import sys
import time

from exact import names, old_orders, orders, view
from services.adequacy import fmeca, rbd
from services.adequacy.rbd import Component, KofN, Parallel, Series, Standby

R = random.Random(28)
cnt = [0]


def comp():
    cnt[0] += 1
    return Component(
        f"c{cnt[0]}", 0.1, 24.0, capacity_mw=float(R.choice([1, 1, 2, 3, 5]))
    )


def tree(d):
    if d == 0 or R.random() < 0.35:
        return comp()
    cnt[0] += 1
    nm = f"b{cnt[0]}"
    k = R.choice("spkc" + ("t" if R.random() < 0.5 else "k"))
    if k == "t":
        return Standby(nm, comp(), comp(), R.choice([0, 0.1]), capacity_mw=2.0)
    ch = tuple(tree(d - 1) for _ in range(R.randint(2, 4)))
    cap = float(R.choice([1, 2, 4]))
    if k == "s":
        return Series(nm, ch, capacity_mw=cap)
    if k == "p":
        return Parallel(nm, ch, capacity_mw=cap)
    if k == "k":
        return KofN(nm, ch, k=R.randint(1, len(ch)), capacity_mw=cap)
    tot = sum(rbd.capacity_mw(c) for c in ch)
    return KofN(nm, ch, threshold_mw=max(0.5, R.random() * tot), capacity_mw=cap)


def down(b, f, sh):
    if isinstance(b, Component):
        return b.name in f or any(s in f for s in sh.get(b.name, ()))
    if isinstance(b, Standby):
        return down(b.primary, f, sh) and (
            down(b.spare, f, sh)
            or (b.switch_failure_prob > 0 and fmeca.changeover_name(b) in f)
        )
    ds = {i for i, c in enumerate(b.children) if down(c, f, sh)}
    return bool(ds) if isinstance(b, Series) else fmeca._fails(b, ds)


n = skip = 0
walk_bad = 0
sample = None
t0 = time.time()
while time.time() - t0 < float(sys.argv[1]):
    cnt[0] = 0
    b = tree(3)
    if isinstance(b, Component):
        continue
    try:
        rbd.validate(b)
    except ValueError:
        skip += 1
        continue
    sb = {x for s in rbd._standbys(b) for x in (s.primary.name, s.spare.name)}
    free = [c.name for c in rbd.components(b) if c.name not in sb]
    sh = {}
    for g in range(R.randint(0, 3)):
        if len(free) >= 2:
            for m in R.sample(free, R.randint(2, min(4, len(free)))):
                sh[m] = (*sh.get(m, ()), f"S{g}")
    v = view(b, sh)
    el = []
    names(v, el)
    el += sorted({s for x in sh.values() for s in x})
    if len(el) > 22:
        continue
    low = {}
    for size in range(1, 4):
        for f in itertools.combinations(el, size):
            f = set(f)
            if down(b, f, sh) and all(not down(b, f - {x}, sh) for x in f):
                for x in f:
                    low.setdefault(x, size)
    got = orders(b, sh)
    if got != low:
        print("EXACT WRONG", b, sh, got, low)
        sys.exit(1)
    o, t = old_orders(b, sh)
    if not t.capped and o != low:
        walk_bad += 1
        sample = sample or (b, sh, o, low)
    n += 1
print(
    "diagrams",
    n,
    "refused",
    skip,
    "exact all equal to brute force; master's uncapped walk differs on",
    walk_bad,
)
print(sample)
