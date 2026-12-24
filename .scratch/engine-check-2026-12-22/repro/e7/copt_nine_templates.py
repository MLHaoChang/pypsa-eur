# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E7-02: the COPT screening of the nine templates before and after.

Usage, from pypsa-gui/backend: ``copt_nine_templates.py <folder with <template>.nc and .cfg of a solve>``. A template
without a file is read as built. "Before" is the old reading: every unit on one bus, the grid link ignored.
"""

import logging
import pickle
import sys
import warnings
from pathlib import Path

sys.path[:0] = [".", "tests"]
import pypsa  # noqa: E402
import tests.conftest  # noqa: E402, F401
from project_templates import eh_templates as T  # noqa: E402
from services.adequacy import copt, copt_endpoint, link_supply  # noqa: E402
from services.pypsa_service import PyPSAService  # noqa: E402
from tests.test_adequacy_mc_sampled_fleet import EH_TEMPLATES  # noqa: E402

logging.disable(50)
warnings.filterwarnings("ignore")


def show(m):
    return f"{m['lole_hours']:.4f} | {m['eue_mwh']:.4f}" if m else "none | none"


print(
    "| Template | Before, h | MWh | After, h | MWh | Grid link |\n|---|---|---|---|---|---|"
)
for tid in EH_TEMPLATES:
    path = Path(sys.argv[1]) / f"{tid}.nc"
    solved = path.exists()
    n = pypsa.Network(path) if solved else T.BUILDERS[tid]()
    cfg = pickle.loads(path.with_suffix(".cfg").read_bytes()) if solved else None
    units, residual, w = copt.fleet_and_residual(n, cfg=cfg)
    old = (
        copt.screening_analysis(units, residual, weights=w, voll=0.0, delta_mw=1.0)[
            "metrics"
        ]
        if units
        else None
    )
    new = copt_endpoint.build_copt_payload(n, cfg, get_lock=PyPSAService.get_lock)
    links = [
        f"{x.name} {x.model} {x.cap_mw_max:g} MW"
        for x in link_supply.loop_scope(n).link_models
    ]
    name = tid if solved else f"{tid} (as built)"
    print(
        f"| {name} | {show(old)} | {show(new and new['metrics'])} | {', '.join(links)} |",
        flush=True,
    )
