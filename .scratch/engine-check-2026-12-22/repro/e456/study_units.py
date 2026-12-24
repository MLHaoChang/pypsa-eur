# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-56: what the hub study says of each template when a plant counts as its units.

Usage, from pypsa-gui/backend of the tree to look at: ``study_units.py [--one-unit] <template> ...`` (the template's
recommended archetype and goal). ``--one-unit`` takes the unit sizes out of the island settings first.
"""

import argparse
import copy
import json
import logging
import sys
import tempfile
import threading
import warnings
from pathlib import Path

sys.path[:0] = [".", "tests"]
import tests.conftest  # noqa: E402, F401
from models import energy_hub as H  # noqa: E402
from project_templates import eh_templates as T  # noqa: E402
from routers.projects import _solver_config_from_dict  # noqa: E402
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
ask.add_argument("--one-unit", action="store_true")
ask.add_argument("templates", nargs="*", default=list(T.BUILDERS))
args = ask.parse_args()

for tid in args.templates:
    PyPSAService.set_network(T.BUILDERS[tid]())
    live = PyPSAService.get_active_context()
    live.storage_dir = tempfile.mkdtemp()
    if tid in T.ISLAND_CONFIG:
        island = copy.deepcopy(T.ISLAND_CONFIG[tid])
        if args.one_unit:
            for unit in island["units"].values():
                unit.pop("unit_mw", None)
        Path(live.storage_dir, SIDECAR_NAME).write_text(json.dumps(island))
    archetype = T.TEMPLATE_META[tid]["recommended_archetype"]
    try:
        report = run_eh_study(
            PyPSAService.get_network(),
            PACKS[archetype](),
            _solver_config_from_dict(T.solver_config(tid)),
            source_ctx=live,
            lock=PyPSAService.get_lock(),
            stop_event=threading.Event(),
            stages=["apply_pack", "ens_solve", "mc_certify"],
            mc_seed=1,
        ).model_dump()
    except Exception as exc:  # noqa: BLE001  the reason is the row
        print(tid, "refused:", exc, flush=True)
        continue
    cert = report["sections"]["certification"]
    p = cert["payload"] or {}
    years = p.get("horizon_years") or 1.0
    said = p.get("assumed_ranges") or {}
    row = {
        "verdict": p.get("verdict"),
        "goal": p.get("target_lole_h"),
        "h_per_year": p and round(p["lole_h_per_horizon"] / years, 4),
        "range": p and [round(x / years, 4) for x in p["lole_ci"]],
        "ends": [
            round(said[k]["lole_h_per_year"], 4)
            for k in ("good_case", "bad_case")
            if k in said
        ],
        "plants": [(x["name"], x["units"]) for x in said.get("plants") or ()],
        "text": said.get("text"),
        "assumed": (p.get("one_unit") or {}).get("text"),
        "note": None if p else cert.get("note"),
    }
    print(tid, json.dumps(row, ensure_ascii=False), flush=True)
