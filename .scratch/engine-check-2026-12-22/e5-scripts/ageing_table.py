# SPDX-License-Identifier: MIT
"""The table of E5-21: what 1 % less solar and wind costs, from the pickles of dump.py and ageing_reference.py in out/."""

import glob
import os
import pickle

D = os.path.dirname(__file__) + "/out/"
print(
    "| Template | Year | Charged today | Project side | Site today | Right (project - today), 95 % | same, 90 % |\n|---|---|---|---|---|---|---|"
)
for f in sorted(glob.glob(D + "truth-*.pk")):
    o = pickle.load(open(f, "rb"))
    c = pickle.load(open(D + o["tid"] + ".pkl", "rb"))["case"]
    for T, k in zip(c.templates, o["q"]["project", 1.0]["cost"]):
        now = sum(l.amount or 0 for l in T.lines if l.degrades_with in o["age"]) * 0.01

        def d(s, v):
            if (s, v) not in o["q"]:
                return 0
            return (
                sum(o["q"][s, v]["cost"][k].values())
                - sum(o["q"][s, 1.0]["cost"][k].values())
            ) / (100 * (1 - v))

        p, t = d("project", 0.95), d("today", 0.95)
        print(
            f"| `{o['tid']}` | {T.first_year} | {now:,.0f} | {p:,.0f} | {t:,.0f} | {p - t:,.0f} | {d('project', 0.9) - d('today', 0.9):,.0f} |"
        )
