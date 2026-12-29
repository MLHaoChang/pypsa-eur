# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Issue 28 prototype, not product code. Run from pypsa-gui/backend with PYTHONPATH=.:<this folder>.
"""Prototype: each element's lowest cut order within K, without listing cut sets."""

import functools
import itertools
import operator
from collections import Counter

import numpy as np
from services.adequacy import fmeca, rbd
from services.adequacy.rbd import Component, Parallel, Series, Standby

INF = 99
U, D1, D2 = 0, 1, 2  # up either way / down only with the element / down either way


def view(b, shocks):
    """Plain nested tuples; equal structure gives equal tuples apart from leaf names."""
    if isinstance(b, Component):
        return ("leaf", b.name, tuple(shocks.get(b.name, ())))
    if isinstance(b, Standby):
        spare = ("leaf", b.spare.name, ())
        if b.switch_failure_prob > 0:
            spare = ("n", 1, ((spare, 1), (("leaf", fmeca.changeover_name(b), ()), 1)))
        return ("n", 2, ((view(b.primary, shocks), 1), (spare, 1)))
    kids = [view(c, shocks) for c in b.children]
    n = len(kids)
    if isinstance(b, Series):
        return ("n", 1, tuple((k, 1) for k in kids))
    if isinstance(b, Parallel):
        return ("n", n, tuple((k, 1) for k in kids))
    if b.k is not None:
        return ("n", n - b.k + 1, tuple((k, 1) for k in kids))
    caps = [rbd.capacity_mw(c) for c in b.children]
    # fails when the lost capacity exceeds the spare: total - lost < thr - tol
    return ("cap", sum(caps) - b.threshold_mw + rbd.MW_TOL, tuple(zip(kids, caps)))


def names(v, out):
    if v[0] == "leaf":
        out.append(v[1])
        return
    for k, _ in v[2]:
        names(k, out)


def mark(v, e):
    """The view with leaf names gone and the element marked: the memo key and the input."""
    if v[0] == "leaf":
        return ("leaf", v[1] == e, v[2])
    kids = Counter((mark(k, e), w) for k, w in v[2])
    return (v[0], v[1], frozenset(kids.items()))


def costs(v, e, T, budget, memo):
    """(cost of U, D1, D2): fewest further failures that put the block there."""
    if v in memo:
        return memo[v]
    if v[0] == "leaf":
        _, me, sh = v
        if T.intersection(sh):
            r = (INF, INF, 0)
        elif me:
            r = (INF, 0, INF)
        elif e in sh:
            r = (INF, 0, 1)
        else:
            r = (0, INF, 1)
    else:
        kind, limit, kids = v
        fails = functools.partial(operator.le if kind == "n" else operator.lt, limit)
        lost = own = 0.0  # lost either way / only with the element, nothing added
        ups = []  # (more lost either way, more lost with it, cost, child)
        i = 0
        for (k, w), c in kids:
            cv = costs(k, e, T, budget, memo)
            base = cv.index(0)
            at = {U: (0, 0), D1: (0, w), D2: (w, w)}
            lost += c * at[base][0]
            own += c * at[base][1]
            for s in (D1, D2):
                if s != base and cv[s] <= budget:
                    ups += [
                        (at[s][0] - at[base][0], at[s][1] - at[base][1], cv[s], i + j)
                        for j in range(min(c, budget))
                    ]
            i += c
        r = [INF] * 3

        def put(x, y, q):
            s = np.where(fails(x), D2, np.where(fails(y), D1, U))
            for z in (U, D1, D2):
                hit = q[s == z]
                if hit.size:
                    r[z] = min(r[z], int(hit.min()))

        put(np.array([lost]), np.array([own]), np.array([0]))
        if ups:
            x, y, q, ch = (np.array(z) for z in zip(*ups))
            put(lost + x, own + y, q)
            if budget >= 2:
                assert budget == 2
                ok = (q[:, None] + q <= budget) & (ch[:, None] != ch)
                put(
                    (lost + x[:, None] + x)[ok],
                    (own + y[:, None] + y)[ok],
                    (q[:, None] + q)[ok],
                )
        r = tuple(r)
    memo[v] = r
    return r


def orders(root, shocks=None, K=3):
    shocks = shocks or {}
    v = view(root, shocks)
    elems = []
    names(v, elems)
    all_sh = sorted({s for ss in shocks.values() for s in ss})
    seen, out = {}, {}
    for e in elems + all_sh:
        m = mark(v, e)
        key = (m, e if e in all_sh else None)
        if key not in seen:
            best = INF
            others = [s for s in all_sh if s != e]
            for size in range(0, K):
                for T in itertools.combinations(others, size):
                    if size + 1 >= best:
                        break
                    c = costs(m, e, frozenset(T), K - 1 - size, {})[D1]
                    best = min(best, size + 1 + c)
            seen[key] = best
        if seen[key] <= K:
            out[e] = seen[key]
    return out


def old_orders(root, shocks=None, K=3):
    sets, t = fmeca._walk(root, K, shocks or {})
    low = {}
    for st in sets:
        for x in st:
            low[x] = min(low.get(x, 99), len(st))
    return low, t
