# ruff: noqa: UP031, F811, E402
"""Hydrogen hub: the finance step's pre-tax NPV rebuilt by hand, and bridged from the sizing's view of the same change."""

import json
import sys

S = sys.argv[1]
i, g = 0.07, 0.02
r = (1 + i) / (1 + g) - 1
N = 15


def ann(r, L):
    return r / (1 - (1 + r) ** -L)


def pva(r, y):
    return (1 - (1 + r) ** -y) / r if y > 0 else 0.0


P = {
    "wind": ("generators:wind_new", 1383305.9, 30),
    "solar": ("generators:solar_new", 482478.5, 40),
    "fc": ("links:fuel_cell", 734691.7, 10),
    "inv": ("storage_units:bess_new", 213927.9, 10),
    "cells": ("storage_units:bess_new", 6 * 189861.0, 25),
}
R = {}
for x in ("before", "after"):
    d = json.load(open(f"{S}/hub/{x}.json"))
    q = json.load(open(f"{S}/hub/{x}.json.report"))
    p = q["sections"]["project"]["payload"]
    eb = p["cash"]["ebitda"]
    sz = d["sizes"]
    tvrep = p["terminal_value"]["value"]
    ops = [v for v in eb]
    ops[-1] -= tvrep
    C = {k: max(sz[a], 0) * c for k, (a, c, L) in P.items()}
    life_fin = {k: L for k, (a, c, L) in P.items()}
    life_fin["cells"] = 10

    def world(real_tv, cells, degr, shift):
        L = {k: P[k][2] for k in P}
        L["cells"] = cells
        o1 = ops[1]
        opv = sum(
            (ops[k] if degr else o1 * (1 + g) ** (k - 1)) / (1 + i) ** k
            for k in range(1, N + 1)
        ) * ((1 + g) if not shift else 1)
        cap = -sum(C.values())
        rep = tv = 0
        for k in C:
            again = L[k] <= 10
            infl = (1 + g) ** (
                9 if shift else 10
            )  # paid 2039; price base 2030 (finance) or the purchase year 2029
            if again:
                rep -= C[k] * infl / (1 + i) ** 10
            rem = (10 + L[k] - N) if again else L[k] - N
            if real_tv:
                t = C[k] * ann(r, L[k]) * pva(r, rem) * (1 + g) ** N
            else:
                t = C[k] * (infl if again else 1) * ann(i, L[k]) * pva(i, rem)
            tv += t / (1 + i) ** N
        return dict(ops=opv, cap=cap, rep=rep, tv=tv, npv=opv + cap + rep + tv)

    lp_annual = ops[1] - sum(C[k] * ann(r, P[k][2]) for k in C)
    R[x] = dict(
        lp_annual=lp_annual,
        lp_pv=lp_annual * pva(r, N),
        consistent=world(1, 25, 0, 0),
        shift=world(1, 25, 0, 1),
        degr=world(1, 25, 1, 1),
        tv=world(0, 25, 1, 1),
        cells=world(0, 10, 1, 1),
        rep_pre=p["project_pre_tax_npv"],
        rep_post=p["project_post_tax_npv"],
        obj=d["objective"] + d["constant"],
    )
    print(
        x,
        "sizing's yearly gain (EUR m, real)",
        round(lp_annual / 1e6, 4),
        "r",
        round(r, 5),
    )
    for k in ("consistent", "shift", "degr", "tv", "cells"):
        print("  ", k, {a: round(v / 1e6, 3) for a, v in R[x][k].items()})
    print(
        "   reported pre-tax",
        round(R[x]["rep_pre"] / 1e6, 3),
        "post",
        round(R[x]["rep_post"] / 1e6, 3),
        "lp_pv",
        round(R[x]["lp_pv"] / 1e6, 3),
    )
b, a = R["before"], R["after"]


def f(k):
    return (a[k]["npv"] - b[k]["npv"]) / 1e6


print("\nBRIDGE of the change (EUR m)")
print(
    "sizing view, 15 years of its own gain   %+.3f" % ((a["lp_pv"] - b["lp_pv"]) / 1e6)
)
prev = f("consistent")
print(f"same as cash + end value, all real        {prev:+.3f}")
for k, n in (
    ("shift", "investment one year before price base"),
    ("degr", "solar ageing 0.5 %/yr"),
    ("tv", "end value: nominal rate, no price rise"),
    ("cells", "cells 10 not 25 years"),
):
    print("%-42s%+.3f -> %+.3f" % (n, f(k) - prev, f(k)))
    prev = f(k)
print(
    "reported pre-tax {:+.3f}, tax {:+.3f}, post-tax {:+.3f}".format(
        (a["rep_pre"] - b["rep_pre"]) / 1e6,
        ((a["rep_post"] - a["rep_pre"]) - (b["rep_post"] - b["rep_pre"])) / 1e6,
        (a["rep_post"] - b["rep_post"]) / 1e6,
    )
)
