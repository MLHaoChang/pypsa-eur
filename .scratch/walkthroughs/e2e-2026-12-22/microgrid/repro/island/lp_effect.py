# ruff: noqa  (audit repro script, run by hand)
"""The same edits change the LP result: re-solve with them."""

import sys

sys.path[:0] = [".", "project_templates"]
import pathlib
import copy
import logging

logging.disable(50)
S = pathlib.Path(__file__).parent
import eh_templates as T
from services.adequacy.island_config import validate
from services.solver.island import island_extra_functionality
from services.solver.link_ports import ensure_link_port_frames

base = T.island_config("eh_microgrid_staged")


def go(label, edit=None, cuts=()):
    n = T.BUILDERS["eh_microgrid_staged"]()
    raw = copy.deepcopy(base)
    if edit:
        edit(raw)
    isl = validate(raw)
    isl["cuts"] = list(cuts)
    ensure_link_port_frames(n)
    st = n.optimize(
        solver_name="highs",
        multi_investment_periods=True,
        extra_functionality=island_extra_functionality(isl),
        log_to_console=False,
    )
    su = n.storage_units.p_nom_opt
    print(
        "OUT",
        label,
        st,
        round(n.objective, 0) if st[0] == "ok" else None,
        su.round(2).to_dict(),
    )


go("as shipped")


def e(r):
    r["requirements"]["sustained_h"]["value"] = float(sys.argv[1])
    r["requirements"]["genset_redundancy_n"]["value"] = int(sys.argv[2])


go("sidecar edit", e)
go(
    "cut",
    None,
    [
        {
            "period": 2027,
            "hour": 5,
            "scenario": "seamless",
            "kind": "headroom_up",
            "required": 14.0,
        }
    ],
)
