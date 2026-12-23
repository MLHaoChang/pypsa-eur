# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Reactive exchange at the connection in every hour and every single outage, on the site with the bought equipment."""

import sys, json, warnings, logging, math

warnings.filterwarnings("ignore")
logging.disable(50)
from pathlib import Path
import pandas as pd, pandapower as pp, yaml
from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
from gridspine.static.contingency_set import (
    branch_contingencies,
    unit_contingencies,
    branch_keys,
    BRANCH_TABLE,
)

run = Path(sys.argv[1])
campus = build_campus(yaml.safe_load((run / cs.INVESTED_YAML).read_text()))
lim = float(
    pd.read_csv(run / "campus_compliance.csv")
    .set_index("check")
    .at["pcc_reactive", "limit"]
)
hourly, _ = cs.campus_tables(run)
best = {}
bad = 0
n = 0
for (per, h), g in hourly.groupby(["period", "hour"]):
    net, _, _, reg = cs._gc03_hour_net(
        campus, g[["unit_id", "p_mw", "status"]].reset_index(drop=True), h
    )
    keys = branch_keys(net)
    outs = [("intact", None, None)]
    for r in keys.itertuples():
        t = BRANCH_TABLE[r.element_type]
        if net[t].at[r.element_index, "in_service"]:
            outs.append(
                (f"{t} {net[t].at[r.element_index, 'name']}", t, [r.element_index])
            )
    for u in unit_contingencies(reg)["contingency_id"]:
        for t in ("gen", "sgen"):
            ix = list(
                net[t].index[
                    (net[t]["name"].astype(str) == str(u)) & net[t]["in_service"]
                ]
            )
            if ix:
                outs.append((f"unit {u}", t, ix))
    if len(net.shunt):
        outs += [
            (f"shunt {net.shunt.at[i, 'name']}", "shunt", [i])
            for i in net.shunt.index[net.shunt.in_service]
        ]
    for name, t, ix in outs:
        n += 1
        if t:
            net[t].loc[ix, "in_service"] = False
        try:
            pp.runpp(net, numba=True, check_connectivity=True)
            q = float(net.res_ext_grid.q_mvar.sum())
            k = "intact" if t is None else "outage"
            d = min(lim - q, lim + q)
            if k not in best or d < best[k][0]:
                best[k] = (round(d, 2), name, int(per), int(h), round(q, 2))
        except Exception:
            bad += 1
        if t:
            net[t].loc[ix, "in_service"] = True
print(
    json.dumps(
        {
            "site": run.name,
            "limit": round(lim, 2),
            **best,
            "solved": n - bad,
            "unsolved": bad,
        }
    )
)
