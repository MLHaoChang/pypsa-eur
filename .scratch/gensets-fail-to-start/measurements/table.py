import json
import os

S = "./"
for t in (
    "eh_microgrid",
    "eh_microgrid_staged",
    "eh_datacenter",
    "eh_datacenter_staged",
    "eh_site",
):
    for r in ("base", "low", "new"):
        p = f"{S}{r}_{t}.json"
        if not os.path.exists(p):
            print(t, r, "-")
            continue
        d = json.load(open(p))
        a = d["assumed_ranges"]
        sec = ("", "see pr-body.md")

        def f(c):
            return (
                round(c["lole_h_per_year"], 2),
                [x and round(x, 2) for x in c["lole_ci_h_per_year"]],
            )

        print(
            t,
            r,
            d["verdict"],
            "good",
            f(a["good_case"]),
            "bad",
            f(a["bad_case"]),
            "worst",
            round((d.get("worst_starts") or {}).get("lole_h_per_year", 0), 2),
            "n",
            d["n_samples"],
            "s",
            sec[1],
            a["cause"],
            a["deciding"],
        )
        if r == "new":
            print(
                "   starts",
                {k: round(v) for k, v in d["starts_made"]["per_year"].items()},
            )
