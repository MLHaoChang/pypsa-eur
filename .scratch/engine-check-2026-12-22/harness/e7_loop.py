# ruff: noqa
"""E7 (d): the planning loop buys margin until the sampled outage hours meet the goal; does its plan reach the network, the money and the marks?
    E7_DATA=$D python e7_loop.py <project> <margin_loop|coupling_loop> <target h>"""
import sys
from e7_lib import *
a, (n, loop, target) = App(), sys.argv[1:4]
a.post(f"/api/projects/{a.pid(n)}/activate")
as_dict = lambda x: x if isinstance(x, dict) else {}
def state(l):
    c = a.get("/api/results/cost_breakdown"); f = next(x for x in a.get(f"/api/projects/{n}/flow")["sections"] if x["section"] == "results")["freshness_by_kind"]
    b = {x["name"]: round(x.get("p_nom_opt") or 0, 3) for t in ("generators", "storage_units") for x in a.get(f"/api/network/{t}") if x.get("p_nom_extendable")}
    camp = a.get(f"/api/campus-electrical/{n}"); ic = as_dict(a.get("/api/results/investment_case")).get("report") or {}
    cfg = {k: v for k, v in a.get("/api/simulation/solver_config").items() if "margin" in k or "ens" in k or "energy_cap" in k}
    print(f"{l}: built {b} cost {c['total']:.0f}\n   flow {f} campus stale {camp['stale']} investment stale {ic.get('stale')} present {ic.get('present')} hub edited {as_dict(a.get("/api/results/eh_study")).get("edited_since_study")}\n   {cfg}", flush=True)
state("before")
d = a.study(loop, {"target_lole_h": float(target), "draws": 500, "seed": 1, "max_solves": 8, "restore": "final"})
r = d.get("result") or d
print("loop", d.get("status"), str(d.get("error"))[:500]); print(json.dumps({k: v for k, v in r.items() if k not in ("iterations", "iterates", "fleet")}, default=str)[:2600])
for it in r.get("iterations") or r.get("iterates") or []: print("  it", json.dumps(it, default=str)[:300])
state("after")
m = a.study("mc", {"draws": 500, "seed": 2})["result"]["metrics"]; print("own MC, other seed", m["lole_hours"], m["lole_ci"])
a.solve(n); state("solved again by the user")
m = a.study("mc", {"draws": 500, "seed": 2})["result"]["metrics"]; print("MC after that solve", m["lole_hours"], m["lole_ci"])
