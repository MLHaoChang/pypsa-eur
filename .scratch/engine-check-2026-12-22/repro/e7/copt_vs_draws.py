# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E7-02: the COPT figure of every solved template against the Monte Carlo's own draws with storage switched off.

Usage, from pypsa-gui/backend: ``copt_vs_draws.py <folder with <template>.nc and .cfg>``.
"""

import logging
import pickle
import sys
import warnings
from pathlib import Path

sys.path.insert(0, ".")
import numpy as np  # noqa: E402
import pypsa  # noqa: E402
from services.adequacy import copt_endpoint, mc, mc_zonal  # noqa: E402
from services.pypsa_service import PyPSAService  # noqa: E402

logging.disable(50)
warnings.filterwarnings("ignore")
DRAWS, BATCH = 20_000, 1_000
print(
    "| Template | LOLE, h | Draws | SE | off by | EUE, MWh | Draws | SE | off by |\n|"
    + "---|" * 9
)
for path in sorted(Path(sys.argv[1]).glob("*.nc")):
    n, cfg = pypsa.Network(path), pickle.loads(path.with_suffix(".cfg").read_bytes())
    m = copt_endpoint.build_copt_payload(n, cfg, get_lock=PyPSAService.get_lock)[
        "metrics"
    ]
    _scope, inputs, zonal = copt_endpoint.screened_scope(n, cfg)
    engine, what = (
        (mc._simulate_blocks, inputs)
        if zonal is None
        else (mc_zonal.simulate_zonal_blocks, zonal)
    )
    lole, eue = [], []
    for k in range(DRAWS // BATCH):
        blocks = engine(
            what, draws=BATCH, seed=(702, k), storage_enabled=False
        ).values()
        lole.append(sum(b[0] for b in blocks))
        eue.append(sum(b[1] for b in blocks))
    cells = []
    for key, x in (("lole_hours", lole), ("eue_mwh", eue)):
        x = np.concatenate(x)
        se = x.std(ddof=1) / len(x) ** 0.5
        cells += [
            f"{m[key]:.3f}",
            f"{x.mean():.3f}",
            f"{se:.3f}",
            f"{(m[key] - x.mean()) / se:+.1f} SE",
        ]
    print(f"| {path.stem} | " + " | ".join(cells) + " |", flush=True)
