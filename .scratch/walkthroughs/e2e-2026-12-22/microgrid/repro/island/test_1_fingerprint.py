# ruff: noqa  (audit repro script, run by hand)
"""LP input fingerprint of eh_microgrid_staged (island_constraints on) against edits its LP reads."""

import json

from rev_common import *


def test_fp(user_and_db):
    from services import workflow_tools as W

    row, d, T = make(user_and_db, "eh_microgrid_staged")
    fp = lambda: W._network_input_fingerprint(W._load_context(row), exact=True)
    a = fp()
    print(
        "\nOUT island_constraints",
        W._load_context(row).solver_state["solver_config"].island_constraints,
    )
    ce.patch_island(row, {"requirements": {"genset_redundancy_n": 3}})
    b = fp()
    (d / "island_cuts.json").write_text(
        json.dumps(
            {
                "cuts": [
                    {
                        "period": 2027,
                        "hour": 5,
                        "scenario": "seamless",
                        "kind": "headroom_up",
                        "required": 40.0,
                    }
                ],
                "trials": [],
            }
        )
    )
    c = fp()
    print(
        "OUT fingerprint unchanged after sidecar N+1->N+3:",
        a == b,
        "| after an applied 40 MW cut:",
        b == c,
    )
