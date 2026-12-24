# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-32: how the hub study decides each template: the range, the draws and the time, with two seeds.

Usage, from pypsa-gui/backend: ``study_draws.py [--goal H] [--most N] <template> ...`` (the template's recommended
archetype and goal unless ``--goal`` is given; ``--most`` lowers the limit of draws).
"""

import argparse
import json
import logging
import sys
import tempfile
import threading
import time
import warnings
from pathlib import Path

sys.path[:0] = [".", "tests"]
import tests.conftest  # noqa: E402, F401
from models import energy_hub as H  # noqa: E402
from project_templates import eh_templates as T  # noqa: E402
from routers.projects import _solver_config_from_dict  # noqa: E402
from services.adequacy import enough_draws  # noqa: E402
from services.adequacy.eh_study import run_eh_study  # noqa: E402
from services.adequacy.island_config import SIDECAR_NAME  # noqa: E402
from services.pypsa_service import PyPSAService  # noqa: E402

logging.disable(50)
warnings.filterwarnings("ignore")
PACKS = {
    "strong_grid": H.default_strong_grid_pack,
    "weak_flexible": H.default_weak_flexible_pack,
    "off_grid": H.default_off_grid_pack,
}
ask = argparse.ArgumentParser()
ask.add_argument("--goal", type=float)
ask.add_argument("--most", type=int)
ask.add_argument("--seeds", type=int, default=2)
ask.add_argument("templates", nargs="+")
args = ask.parse_args()
if args.most:
    enough_draws.MAX_LOOP_DRAWS = args.most

took = [0.0]
draw = enough_draws.draw_plan


def timed(*a, **kw):
    t = time.time()
    try:
        return draw(*a, **kw)
    finally:
        took[0] = time.time() - t


enough_draws.draw_plan = timed
for tid in args.templates:
    archetype = T.TEMPLATE_META[tid]["recommended_archetype"]
    for seed in range(args.seeds):
        PyPSAService.set_network(T.BUILDERS[tid]())
        live = PyPSAService.get_active_context()
        live.storage_dir = tempfile.mkdtemp()
        if tid in T.ISLAND_CONFIG:
            Path(live.storage_dir, SIDECAR_NAME).write_text(
                json.dumps(T.ISLAND_CONFIG[tid])
            )
        pack = PACKS[archetype]()
        if args.goal is not None:
            goal = pack.availability.model_copy(update={"target_lole_h": args.goal})
            pack = pack.model_copy(update={"availability": goal})
        try:
            report = run_eh_study(
                PyPSAService.get_network(),
                pack,
                _solver_config_from_dict(T.solver_config(tid)),
                source_ctx=live,
                lock=PyPSAService.get_lock(),
                stop_event=threading.Event(),
                stages=["apply_pack", "ens_solve", "mc_certify"],
                mc_seed=seed,
            ).model_dump()
        except Exception as exc:  # noqa: BLE001  the reason is the row
            print(tid, archetype, "refused:", exc, flush=True)
            break
        cert = report["sections"]["certification"]
        p = cert["payload"] or {}
        years = p.get("horizon_years") or 1.0
        row = {
            "template": tid,
            "seed": seed,
            "goal": p.get("target_lole_h"),
            "h_per_year": p.get("lole_h_per_year"),
            "range": [
                x if x is None else round(x / years, 3) for x in p.get("lole_ci") or []
            ],
            "verdict": p.get("verdict"),
            "draws": p.get("n_samples"),
            "seconds": round(took[0], 1),
            "years": years,
            "undecided": p.get("undecided"),
            "note": cert.get("note"),
        }
        print("ROW", json.dumps(row), flush=True)
