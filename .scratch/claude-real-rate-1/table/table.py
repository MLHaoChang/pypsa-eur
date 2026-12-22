"""Prints before / after / keep side by side: python table.py <template> ..."""

import json
import os
import sys

S = os.path.dirname(os.path.abspath(__file__))


def L(side, t):
    p = f"{S}/{side}/{t}.json"
    return json.load(open(p)) if os.path.exists(p) else None


def inv(d):
    out = {}
    for a, s in d["sizes"].items():
        o = d["overnight"].get(a)
        if o:
            y = int(d["build_year"].get(a) or 0)
            out[y] = out.get(y, 0) + s * o / 1e6
    return out


for t in sys.argv[1:]:
    b, a, k = (L(x, t) for x in ("before", "after", "keep"))
    print("\n##", t)
    for n, d in (("before", b), ("after", a), ("keep", k)):
        if not d:
            print(n, "none")
            continue
        i = inv(d)
        print(
            n,
            d["status"],
            round(d["solve_s"], 1),
            "cfg",
            d["cfg"],
            "inv",
            {y: round(v, 2) for y, v in sorted(i.items())},
            "sum",
            round(sum(i.values()), 2),
            "obj+const?",
            round(((d["objective"] or 0) + d["constant"]) / 1e6, 3),
            "const",
            round(d["constant"] / 1e6, 3),
        )
        print(
            "   uns",
            d.get("unserved_by_period"),
            "h",
            d.get("shortfall_h_by_period"),
            "ic",
            d.get("ic_status"),
            {x: y for x, y in (d.get("kpis") or {}).items()},
        )
    if a and b:
        for s in b["sizes"]:
            x, y = b["sizes"][s], a["sizes"].get(s)
            if max(abs(x), abs(y)) > 1e-6:
                print(
                    "   ",
                    s,
                    int(b["build_year"][s] or 0),
                    round(x, 3),
                    "->",
                    round(y, 3),
                )
