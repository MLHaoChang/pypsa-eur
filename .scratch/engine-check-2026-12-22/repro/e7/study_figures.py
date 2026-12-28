# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E7-02: the hub study's own certified shortfall of each template, to stand beside the COPT screening's.

Usage, from pypsa-gui/backend: ``study_figures.py <template> ...`` (the template's recommended archetype, default goals).
"""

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
from services.adequacy import eh_stages  # noqa: E402
from services.adequacy.eh_study import run_eh_study  # noqa: E402
from services.adequacy.island_config import SIDECAR_NAME  # noqa: E402
from services.pypsa_service import PyPSAService  # noqa: E402

logging.disable(50)
warnings.filterwarnings("ignore")
PACKS = {"strong_grid": H.default_strong_grid_pack, "weak_flexible": H.default_weak_flexible_pack,
         "off_grid": H.default_off_grid_pack}  # fmt: skip
screened: dict = {}
freeze = eh_stages.freeze_fixed_plan


def keep(*args, **kw):
    snap = freeze(*args, **kw)
    screened.update(snap.copt_metrics or {})
    return snap


eh_stages.freeze_fixed_plan = keep
for tid in sys.argv[1:]:
    screened.clear()
    archetype = T.TEMPLATE_META[tid]["recommended_archetype"]
    PyPSAService.set_network(T.BUILDERS[tid]())
    live = PyPSAService.get_active_context()
    live.storage_dir = tempfile.mkdtemp()
    if tid in T.ISLAND_CONFIG:
        Path(live.storage_dir, SIDECAR_NAME).write_text(
            json.dumps(T.ISLAND_CONFIG[tid])
        )
    try:
        report = run_eh_study(
            PyPSAService.get_network(), PACKS[archetype](), _solver_config_from_dict(T.solver_config(tid)),
            source_ctx=live, lock=PyPSAService.get_lock(), stop_event=threading.Event(), stages=["apply_pack", "ens_solve", "mc_certify"],
        ).model_dump()  # fmt: skip
    except Exception as exc:  # noqa: BLE001  the reason is the row
        print(tid, archetype, "refused:", exc, flush=True)
        continue
    cert = report["sections"]["certification"]
    p = cert["payload"] or {}
    print(tid, archetype, cert["status"], {k: p.get(k) for k in (
        "lole_h", "lole_h_per_horizon", "lole_ci", "lole_h_per_year", "eue_mwh", "horizon_years", "n_samples", "verdict")},
        "the screening of the same plan:", screened.get("lole_hours"), "h", screened.get("eue_mwh"), "MWh",
        cert.get("note") or "", flush=True)  # fmt: skip
