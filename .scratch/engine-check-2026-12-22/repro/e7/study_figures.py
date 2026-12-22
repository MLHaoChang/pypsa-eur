# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E7-02: the hub study's own certified shortfall of each template, to stand beside the COPT screening's.

Usage, from pypsa-gui/backend: ``study_figures.py <template> ...`` (the template's recommended archetype, default goals).
"""

import logging
import sys
import threading
import warnings

sys.path[:0] = [".", "tests"]
import tests.conftest  # noqa: E402, F401
from models import energy_hub as H  # noqa: E402
from project_templates import eh_templates as T  # noqa: E402
from routers.projects import _solver_config_from_dict  # noqa: E402
from services.adequacy.eh_study import run_eh_study  # noqa: E402

logging.disable(50)
warnings.filterwarnings("ignore")
PACKS = {"strong_grid": H.default_strong_grid_pack, "weak_flexible": H.default_weak_flexible_pack,
         "off_grid": H.default_off_grid_pack}  # fmt: skip
for tid in sys.argv[1:]:
    archetype = T.TEMPLATE_META[tid]["recommended_archetype"]
    try:
        report = run_eh_study(
            T.BUILDERS[tid](), PACKS[archetype](), _solver_config_from_dict(T.solver_config(tid)),
            lock=threading.RLock(), stop_event=threading.Event(), stages=["apply_pack", "ens_solve", "mc_certify"],
        ).model_dump()  # fmt: skip
    except Exception as exc:  # noqa: BLE001  the reason is the row
        print(tid, archetype, "refused:", exc, flush=True)
        continue
    cert = report["sections"]["certification"]
    p = cert["payload"] or {}
    print(tid, archetype, cert["status"], {k: p.get(k) for k in (
        "lole_h", "lole_h_per_horizon", "lole_ci", "lole_h_per_year", "eue_mwh", "horizon_years", "n_samples", "verdict")},
        cert.get("reason") or "", flush=True)  # fmt: skip
