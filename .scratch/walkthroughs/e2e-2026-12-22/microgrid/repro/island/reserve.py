# ruff: noqa  (audit repro script, run by hand)
import sys

sys.path[:0] = [".", "project_templates"]
import logging

logging.disable(50)
import dataclasses

import eh_templates as T
import numpy as np
from services.solver.link_ports import ensure_link_port_frames
from services.solver.operating_reserve import (
    _wrap_with_operating_reserve,
    operating_reserve_result,
    shares_of,
)
from services.solver_service import SolverConfig

flds = [
    f
    for f in getattr(SolverConfig, "model_fields", None)
    or [x.name for x in dataclasses.fields(SolverConfig)]
    if "reserve" in f
]
print("OUT", flds)
for tid, mp in (("eh_microgrid", False), ("eh_microgrid_staged", True)):
    n = T.BUILDERS[tid]()
    ensure_link_port_frames(n)
    cfg = SolverConfig(
        **{
            k: v
            for k, v in dict(
                reserve_share_load=0.1, reserve_share_pv=0.25, reserve_share_wind=0.5
            ).items()
            if k in flds
        }
    )
    st = n.optimize(
        solver_name="highs",
        multi_investment_periods=mp,
        extra_functionality=_wrap_with_operating_reserve(n, None, cfg),
        log_to_console=False,
    )
    r = operating_reserve_result(n, shares_of(cfg), cfg)
    ld = n.loads_t.p_set.sum(axis=1).to_numpy()
    g = n.generators_t.p
    pv = g[[c for c in g if c.startswith("pv")]].sum(axis=1).to_numpy()
    w = g[[c for c in g if c.startswith("wind")]].sum(axis=1).to_numpy()
    need = 0.1 * ld + 0.25 * pv + 0.5 * w
    got = np.array([x["required_mw"] for x in r["per_snapshot"]])
    h = np.array([x["held_mw"] for x in r["per_snapshot"]])
    print(
        "OUT",
        tid,
        st,
        r["reason"],
        "req diff",
        abs(need - got).max() if len(got) else None,
        "min slack",
        (h - got).min(),
        "binding",
        len(r["binding"]),
        r["not_counted"],
        n.snapshot_weightings.iloc[0].to_dict(),
    )
