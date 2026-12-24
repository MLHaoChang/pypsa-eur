# ruff: noqa: UP031, F811, E402
import glob
import json
import os
import sys

S = sys.argv[1]


def pv(a):
    return sum((x or 0) / 1.07**i for i, x in enumerate(a)) if a else 0.0


for f in sorted(glob.glob(S + "/var/*.after.var")):
    t = os.path.basename(f)[:-10]
    try:
        A, B = json.load(open(f)), json.load(open(f.replace(".after.", ".before.")))
    except OSError:
        continue
    print(
        "\n##",
        t,
        A["as_is"]["axis"],
        "cells",
        {k: v for k, v in A["parts"].items() if any(p[3] for p in v)}
        and [
            (k, p[2], p[3], round(p[1] or 0))
            for k, v in A["parts"].items()
            for p in v
            if p[3]
        ],
    )
    print("  op keys", list(A["as_is"]["op"]))
    for v in ("as_is", "cells", "tv", "cells_tv", "cells_tv_noage"):
        a, b = A[v], B[v]
        if isinstance(a, str) or isinstance(b, str):
            print("  ", v, a if isinstance(a, str) else b)
            continue
        print(
            "  %-15s post %8.2f -> %8.2f (%+.2f)   pre %8.2f -> %8.2f (%+.2f)"
            % (
                v,
                *(
                    x / 1e6
                    for x in (
                        b["project_post_tax_npv"],
                        a["project_post_tax_npv"],
                        a["project_post_tax_npv"] - b["project_post_tax_npv"],
                        b["project_pre_tax_npv"],
                        a["project_pre_tax_npv"],
                        a["project_pre_tax_npv"] - b["project_pre_tax_npv"],
                    )
                ),
            )
        )
    for k in A["as_is"]["op"]:
        x, y = pv(B["as_is"]["op"][k]) / 1e6, pv(A["as_is"]["op"][k]) / 1e6
        if abs(x - y) > 0.005:
            print("      pv %-22s %8.2f -> %8.2f (%+.2f)" % (k, x, y, y - x))
    for q in ("terminal",):
        print(
            "      pv",
            q,
            round(pv(B["as_is"][q]) / 1e6, 2),
            "->",
            round(pv(A["as_is"][q]) / 1e6, 2),
            "real",
            round(pv(B["tv"][q]) / 1e6, 2),
            "->",
            round(pv(A["tv"][q]) / 1e6, 2),
        )
