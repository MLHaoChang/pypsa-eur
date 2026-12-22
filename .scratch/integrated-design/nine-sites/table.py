# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Print the before and after of nine_sites.py: table.py <folder that holds base/ and the second folder> <second folder>."""

import json
import pathlib
import sys
from collections import Counter

S = pathlib.Path(sys.argv[1])


def cell(p):
    if not p.is_file():
        return None
    o = json.loads(p.read_text())
    pl = o.get("planning") or {}
    c = Counter(x[3] for x in o.get("cases", []))
    comp = {r["check"]: r["status_as_is"] for r in o.get("compliance", [])}
    cs = o.get("cs") or {}
    st = o.get("strength") or {}
    return {
        "outage": f"{pl.get('verdict')} {dict(c)}"
        if pl
        else str(o.get("planning_error") or o.get("run_error")),
        "strength": str(
            st.get("verdict")
            or st.get("state")
            or st.get("status")
            or o.get("strength_error")
            or "-"
        )[:140],
        "cs": f"{cs.get('state')} missing={cs.get('missing')} reason={str(cs.get('reason'))[:110]} escr={cs.get('escr_eff')}",
        "q": comp.get("pcc_reactive"),
        "trafo": comp.get("transformer_loading"),
        "comp": comp,
    }


for f in sorted((S / "base").glob("eh_*.json")):
    a = cell(f)
    b = cell(S / sys.argv[2] / f.name)
    print("##", f.stem)
    if b is None:
        print(a)
        continue
    for k in a:
        print("  ", k, ":", a[k] if a[k] == b[k] else f"{a[k]}  ==>  {b[k]}")
