# ruff: noqa: E402
"""Ride-through rows and costs of one shipped template. argv: backend dir, template, out json, [mode]"""

import json
import logging
import pathlib
import sys
import tempfile

backend, tid, out = sys.argv[1:4]
mode = sys.argv[4] if len(sys.argv) > 4 else "shipped"
sys.path.insert(0, backend)
logging.disable(logging.CRITICAL)
from project_templates import eh_templates as T
from services.adequacy import grid_readiness as G
from services.adequacy.island_config import validate
from services.solver import island as I

d = pathlib.Path(tempfile.mkdtemp())
n = T.BUILDERS[tid]()
T.write_sidecars(d, tid)
if mode == "fixed":
    for t, c in (
        ("generators", "p_nom"),
        ("storage_units", "p_nom"),
        ("links", "p_nom"),
        ("stores", "e_nom"),
    ):
        getattr(n, t)[c + "_extendable"] = False
isl = validate(json.loads((d / "island_config.json").read_text()))
isl["f_hz"] = 50.0
res = {"template": tid, "mode": mode}
try:
    st = I.island_study(n, isl)
    st = json.loads(json.dumps(st, default=str))
    (d / "campus_electrical").mkdir()
    (d / "campus_electrical" / "island_study.json").write_text(json.dumps(st))
    res["cost"] = st["cost_of_island_capability"]
    res["variants"] = {
        k: {x: v.get(x) for x in ("status", "condition", "objective", "reason")}
        | {
            "fuel": ((v.get("facts") or {}).get("fuel")),
            "missing": (v.get("facts") or {}).get("missing"),
            "skipped": (v.get("facts") or {}).get("skipped"),
        }
        for k, v in st["variants"].items()
    }
except I.IslandRefusal as e:
    res["refused"] = str(e)
rows = G.grid_readiness(d, n, "eu_rfg_dcc_ce")["rows"]
res["rows"] = [
    {k: r[k] for k in ("id", "verdict", "project_value", "limit", "note")}
    for r in rows
    if r["id"].startswith(("ride_through", "fuel"))
]
pathlib.Path(out).write_text(json.dumps(res, indent=1, default=str))
