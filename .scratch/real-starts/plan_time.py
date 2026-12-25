"""
Time and cost of one plan of a template, or of its comparison site.

Args: template, process_uc, gap, time limit (s), plan|site, out file. Run in pypsa-gui/backend.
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

tid, mode, gap, limit, what, out = sys.argv[1:7]
n = T.BUILDERS[tid]()
cfg = _solver_config_from_dict(T.solver_config(tid))
cfg.process_uc, cfg.mip_gap, cfg.mip_time_limit_s = mode, float(gap), float(limit)
if what == "site":
    n = B.baseline_network(n, baseline_plan(n, cfg), B.reference_supplies(n, cfg))
q, t0 = queue.SimpleQueue(), time.time()
status, cond = SS.run_simulation(
    cfg,
    n,
    threading.Lock(),
    threading.Event(),
    q,
    state_update=lambda **k: None,
    uc_check=False,
)
r = {
    "template": tid,
    "mode": mode,
    "gap": gap,
    "what": what,
    "status": [status, cond],
    "seconds": round(time.time() - t0, 1),
    "cost": float(n.objective) if status in ("ok", "optimal") else None,
}
try:
    info = n.model.solver_model.getInfo()
    r.update(
        reached_gap=info.mip_gap, bound=info.mip_dual_bound, nodes=info.mip_node_count
    )
except Exception as exc:  # noqa: BLE001
    r["info"] = str(exc)
json.dump(r, open(out, "w"), indent=1)
print(json.dumps(r))
while not q.empty():
    print(q.get())
