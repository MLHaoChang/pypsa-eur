"""
The ammonia example's comparison site with an ammonia tank that is already there. Args: tonnes, process_uc, out file.

Run in pypsa-gui/backend. The ramp rows are the corrected ones of E1-32, written here until that lands.
"""

import json
import queue
import sys
import threading
import time

from project_templates import eh_templates as T
from routers.projects import _solver_config_from_dict
from services import solver_service as SS
from services.results import baseline as B
from services.results.finance_case import baseline_plan

tonnes, mode, out = float(sys.argv[1]), sys.argv[2], sys.argv[3]
tid = "eh_ammonia_staged"
n = T.BUILDERS[tid]()
cfg = _solver_config_from_dict(T.solver_config(tid))
cfg.process_uc, cfg.mip_gap, cfg.mip_time_limit_s = mode, 1e-4, 1500
if tonnes:
    n.add(
        "Store",
        "nh3_tank_existing",
        bus="nh3",
        carrier="NH3",
        e_nom=tonnes * 5.166,
        e_cyclic=True,
    )
    n.stores.loc[
        "nh3_tank_existing", ["overnight_cost", "discount_rate", "lifetime"]
    ] = [0.0, 0.07, float("inf")]
    n.stores["e_cyclic_per_period"] = True
ru, rd = (
    n.links.at["haber_bosch", "ramp_limit_up"],
    n.links.at["haber_bosch", "ramp_limit_down"],
)
n.links.loc["haber_bosch", ["ramp_limit_up", "ramp_limit_down"]] = float("nan")
chain = SS.build_lp_chain


def with_ramps(network, config, log_queue):
    first = chain(network, config, log_queue)

    def rows(net, sns):
        first(net, sns)
        m, P = net.model, net.links.at["haber_bosch", "p_nom"]
        p = m["Link-p"].sel(name="haber_bosch")
        s = m["Link-status"].sel(name="haber_bosch")
        for y in sorted(set(sns.get_level_values(0))):
            a, b = p.sel(period=y), s.sel(period=y)
            pp, ss = a.shift(timestep=1), b.shift(timestep=1)
            keep = a.labels.notnull() & (pp.labels != -1)
            m.add_constraints(
                (a - pp - ru * P * ss + P * ss).where(keep) <= P, name=f"up{y}"
            )
            m.add_constraints(
                (pp - a - rd * P * b + P * b).where(keep) <= P, name=f"down{y}"
            )

    return rows


SS.build_lp_chain = with_ramps
base = B.baseline_network(n, baseline_plan(n, cfg), B.reference_supplies(n, cfg))
q, t0 = queue.SimpleQueue(), time.time()
status, cond = SS.run_simulation(
    cfg, base, threading.Lock(), threading.Event(), q, state_update=lambda **k: None
)
r = {
    "tonnes": tonnes,
    "mode": mode,
    "status": [status, cond],
    "seconds": round(time.time() - t0, 1),
}
if status in ("ok", "optimal"):
    w = base.snapshot_weightings.objective
    r["cost_meur"] = base.objective / 1e6
    p0 = base.links_t.p0["haber_bosch"]
    P = base.links.at["haber_bosch", "p_nom"]
    for y in base.investment_periods:
        g = base.generators_t.p.loc[y]
        r[str(y)] = {
            "hours_on": int((p0.loc[y] > 1e-3).sum()),
            "hours_below_minimum": int(
                ((p0.loc[y] > 1e-3) & (p0.loc[y] < 0.4 * P - 1e-3)).sum()
            ),
            "made_t_a_week": round(float(p0.loc[y].sum() / 0.2473 / 5.166), 1),
            "bought_t_a_week": round(
                float(
                    sum(g[c].sum() for c in g if "nh3" in c and "lost" not in c) / 5.166
                ),
                1,
            ),
            "lost_t_a_week": round(float(g["__lost_nh3"].sum() / 5.166), 1),
        }
else:
    r["log"] = [str(q.get()) for _ in range(q.qsize())][-6:]
json.dump(r, open(out, "w"), indent=1)
print(json.dumps(r))
