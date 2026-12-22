# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
usage: lost_production.py <tid> [cache.pkl]

The lost production per year behind the grid connection (``process_loss.expected_outage_loss``) on the study's
own plan, with the assumed data (0.2 %, 12 h) and with the published data. Also keeps the simulation's inputs in
``cache.pkl``, for ``series.py`` and ``o2area.py``.
"""

import json
import logging
import os
import pickle
import sys
import warnings
from pathlib import Path

R = str(Path(__file__).resolve().parents[2])
B = R + "/pypsa-gui/backend"
sys.path[:0] = [B, B + "/project_templates", B + "/tests", R]
os.chdir(B)
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
import project_templates.eh_templates as T  # noqa: E402
import test_energy_hub_critical_feeder as H  # noqa: E402
from models import energy_hub as M  # noqa: E402
from services.adequacy import (
    mc,  # noqa: E402
    sweep,  # noqa: E402
)
from services.adequacy.process_loss import expected_outage_loss  # noqa: E402

tid = sys.argv[1] if len(sys.argv) > 1 else ""
orig_mc, orig_sweep = mc.mc_adequacy, sweep.run_class_b_sweep


def keep_inputs(inputs, **k):
    if len(sys.argv) > 2:
        pickle.dump(inputs, open(sys.argv[2], "wb"))
    return orig_mc(inputs, **{**k, "draws": 20, "max_draws": 20})


def loss_first(network, *a, **k):
    rows = orig_sweep(network, *a, **k)
    for q, repair in (T.UNSOURCED_CONNECTION, T.grid_connection_outage(True)):
        out = expected_outage_loss(network, "grid_import", repair, q)
        print("LOSS", q, repair, json.dumps(out["by_period"], default=str), flush=True)
    print(
        "SWEEP",
        json.dumps([r.get("process_loss") for r in rows[0]], default=str)[:3000],
    )
    return rows


def main():
    mc.mc_adequacy, sweep.run_class_b_sweep = keep_inputs, loss_first
    for mod in list(sys.modules.values()):
        for name, old, new in (
            ("mc_adequacy", orig_mc, keep_inputs),
            ("run_class_b_sweep", orig_sweep, loss_first),
        ):
            if getattr(mod, name, None) is old:
                setattr(mod, name, new)
    pack = getattr(M, f"default_{T.TEMPLATE_META[tid]['recommended_archetype']}_pack")()
    stages = ("apply_pack", "ens_solve", "mc_certify", "fmea_top", "assemble")
    H._run_stages(T.BUILDERS[tid](), pack, stages)


# The simulation starts worker processes that import this file.
if __name__ == "__main__":
    main()
