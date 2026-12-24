# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
"""Draft every template with an AC PCC; write {template: spec+skipped} JSON. argv[1]=out"""

import sys, json, warnings, logging, inspect

warnings.filterwarnings("ignore")
logging.disable(50)
from project_templates import eh_templates as T, eh_staged_hubs
from gridspine.schema.island import validate_island_config
from gridspine.producers.campus import draft_campus

ids = set(T.ISLAND_CONFIG)
out = {}
fns = {
    k: v
    for k, v in inspect.getmembers(T, inspect.isfunction)
    if k.startswith("build_eh_")
}
for m in ("eh_ammonia", "eh_concentrator", "eh_ipp", "eh_site", "eh_staged_hubs"):
    mod = __import__("project_templates." + m, fromlist=["x"])
    fns.update(
        {
            k: v
            for k, v in inspect.getmembers(mod, inspect.isfunction)
            if k.startswith("build")
        }
    )
for k, f in sorted(fns.items()):
    try:
        n = f(T) if list(inspect.signature(f).parameters)[:1] == ["T"] else f()
        n = n[0] if isinstance(n, tuple) else n
        for c in ("generators", "storage_units", "links"):
            d = getattr(n, c)
            if len(d):
                d.loc[d.p_nom_extendable, "p_nom_opt"] = 20.0
        for isl in (None, T.ISLAND_CONFIG.get(k.replace("build_", ""))):
            r = draft_campus(n, island=validate_island_config(isl) if isl else None)
            out[k + ("+isl" if isl else "")] = {"spec": r.spec, "skipped": r.skipped}
    except Exception as e:
        out[k] = f"{type(e).__name__}: {str(e)[:160]}"
json.dump(out, open(sys.argv[1], "w"), sort_keys=False, indent=1, default=str)
for k, v in out.items():
    print(
        k,
        v if isinstance(v, str) else (len(v["spec"]["campus"]["units"]), v["skipped"]),
    )
