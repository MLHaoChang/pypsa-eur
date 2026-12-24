# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import json, glob, os
D = "/tmp/claude-0/s/357814186252/scratchpad/rec/"
def strip(x):
    return {k: v for k, v in x.items() if k not in ("generated_at", "created_at")} if isinstance(x, dict) else x
for t in "eh_datacenter eh_datacenter_staged eh_microgrid eh_microgrid_staged eh_h2_hub eh_h2_hub_staged eh_ammonia_staged eh_concentrator_staged eh_ipp_hybrid".split():
    try: a, b = (json.load(open(f"{D}{t}.{c}.json")) for c in (0, 1))
    except FileNotFoundError: print(t, "-- not finished"); continue
    p, q = ((x["report"]["sections"].get("certification") or {}).get("payload") or {} for x in (a, b))
    print(t, a["s"], b["s"], "s | h/yr", p.get("lole_h_per_year"), "| same:", p == q, "|", p.get("lole_ci"), p.get("horizon_years"))
    for r in b["runs"]:
        if r["kind"] == "zonal" or r["draws"] < 10: print("   ", r["kind"], r["draws"]); continue
        print("   ", r["kind"], r["draws"], "certain" if r["certain"] else "", {k: {x: round(y, 5) for x, y in v.items()} for k, v in r["rows"].items()})
