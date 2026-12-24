# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
import glob
import json
import os
import sys

d = sys.argv[1]


def g(x, *k):
    for i in k:
        x = (x or {}).get(i) if isinstance(x, dict) else None
    return x


for f in sorted(glob.glob(d + "/*.json")):
    r = json.load(open(f))
    b = os.path.basename(f)[:-5]
    if "report" in r and not r["report"]["sections"]["certification"]["payload"]:
        print(
            b, "no certificate:", r["report"]["sections"]["certification"].get("note")
        )
        continue
    if "report" in r:
        s = r["report"]["sections"]
        c = s["certification"]["payload"]
        ny = c.get("horizon_years") or 1
        ci = c.get("lole_ci")
        print(
            b,
            "LOLE",
            c.get("lole_h_per_year"),
            "CI",
            [round(x / ny, 3) for x in ci] if ci else None,
            c.get("verdict"),
            "goal",
            c.get("target_lole_h"),
            "EUE",
            c.get("eue_mwh"),
            "draws",
            c.get("draws"),
            c.get("engine"),
        )
        print(
            "   feeders",
            [
                (x["name"], x["model"], x.get("lole_h"), x.get("lole_ci_h"))
                for x in c.get("critical_feeders") or []
            ],
        )
        rows = g(s, "fmea_top", "payload", "rows") or []
        print(
            "   fmea",
            s["fmea_top"]["status"],
            [
                (
                    x.get("failure_mode", {}).get("name") or x.get("name"),
                    {k: round(v, 4) for k, v in x.items() if isinstance(v, float)},
                )
                for x in rows
            ][:4],
            (s["fmea_top"].get("note") or "")[:150] if not rows else "",
        )
        fr = g(s, "frontier", "payload") or {}
        print(
            "   frontier",
            [
                (
                    p["target_permyriad"],
                    (p.get("point") or {}).get("total_system_cost_eur"),
                    (p.get("point") or {}).get("achieved_ens_mwh"),
                )
                for p in fr.get("points") or []
            ],
        )
    else:
        print(b, r.get("availability"), r.get("error"))
