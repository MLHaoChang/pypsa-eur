# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E7-02: the app's own answers behind the pictures (``shoot.mjs``). Usage: ``shot_payloads.py <folder>``."""

import json
import logging
import pickle
import sys
import threading

sys.path[:0] = [".", "tests"]
logging.disable(50)
import pypsa  # noqa: E402
import tests.conftest  # noqa: E402, F401  (sets the app's folders)
from services.adequacy import copt_endpoint as C  # noqa: E402

S = (
    sys.argv[1] + "/"
)  # solved templates as <template>.nc and .cfg; payloads.json is written beside them


def load(t):
    return pypsa.Network(S + t + ".nc"), pickle.load(open(S + t + ".cfg", "rb"))


def both(n, cfg):
    L = threading.RLock
    return {
        "copt": C.build_copt_payload(n, cfg, get_lock=L),
        "fmea": C.build_fmea_modes_payload(n, cfg, sweep_record=None, get_lock=L),
    }


out = {}
n, c = load("eh_h2_hub")
lk = C.screened_scope(n, c)[0].import_links
print(lk, n.links.loc[lk, ["eh_role", "carrier"]].values)
out["counted"] = both(n, c)
n, c = load("eh_h2_hub")
n.links.loc[lk, "p_max_pu"] = 0.0
n.links_t.p_max_pu = n.links_t.p_max_pu.drop(columns=lk, errors="ignore")
n.add(
    "Generator",
    "gas_engine",
    bus=n.links.at[lk[0], "bus1"],
    p_nom=60,
    carrier="gas",
    outage_rate_value=0.05,
    outage_rate_basis="FOR",
    mttr_hours=30.0,
)
out["open"] = both(n, c)
n, c = load("eh_h2_hub")
r = n.links.loc[lk[0]].dropna().to_dict()
r["eh_role"] = ""
n.buses["eh_poc"] = False
n.buses["eh_critical"] = (
    False  # as a feeder of such loads the link is named for that instead
)
n.remove("Link", lk[0])
n.add("Link", "poc_cable", **r)
n.add(
    "Generator",
    "gas_engine",
    bus=r["bus1"],
    p_nom=60,
    carrier="gas",
    outage_rate_value=0.05,
    outage_rate_basis="FOR",
    mttr_hours=30.0,
)
out["unmarked"] = both(n, c)
n, c = load("eh_datacenter_staged")
out["years"] = both(n, c)
# The most sentences a real case shows: a data centre behind a grid whose units
# can fail, and a second grid cable that nobody marked.
n, c = load("eh_datacenter")
tie = C.screened_scope(n, c)[0].import_links[0]
n.add("Bus", "second_grid", carrier="AC")
n.add("Generator", "second_grid_supply", bus="second_grid", p_nom=500, carrier="grid")
n.add(
    "Link",
    "second_cable",
    bus0="second_grid",
    bus1=n.links.at[tie, "bus1"],
    p_nom=40.5,
    carrier="AC",
)
out["longest"] = both(n, c)
for k, v in out.items():
    m = v["copt"]
    print(
        k,
        m
        and (
            m["metrics"]["lole_hours"],
            m["metrics"]["eue_mwh"],
            m["metrics"]["horizon_years"],
            m["fleet"]["units"],
            [s["text"] for s in m["scope"]["statements"]],
        ),
    )
json.dump(
    out,
    open(S + "payloads.json", "w"),
    default=lambda o: o.item() if hasattr(o, "item") else str(o),
)
