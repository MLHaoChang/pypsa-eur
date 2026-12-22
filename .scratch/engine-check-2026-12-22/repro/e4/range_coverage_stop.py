# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-04: ``range_coverage.py`` for whole ``mc_adequacy`` runs, which stop at the accuracy target (5 %) or at 2,000 draws.

Only fleets with a table; frequent outages among them, since those are the ones that stop early. At most 13 of 300
wrong a side. Run from pypsa-gui/backend.
"""

import contextlib
import io
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, ".")
from services.adequacy import mc as M
from services.adequacy import mc_range as RG

HERE = Path(__file__).parent
with contextlib.redirect_stdout(io.StringIO()):
    src = (HERE / "upper_end_coverage.py").read_text().split("def draws(")[0]
    old: dict = {}
    exec(src, old)
inputs, B = old["inputs"], M.StorageSpec
FLEETS = {
    "1 of 2, q 5 %, battery 8 h": old["FLEETS"]["1 of 2, q 5 %, battery 8 h"],
    "2 of 3 by day, battery 12 h": old["FLEETS"]["2 of 3 by day, battery 12 h"],
    "3 of 4, q 20 %, no battery": inputs(4, 0.20, 3.0),
    "3 of 4, q 20 %, battery 6 h": inputs(4, 0.20, 3.0, [B("b", 1.0, 6.0, 0.95, 0.95)]),
    "3 of 4, q 30 %, battery 24 h": inputs(4, 0.30, 3.0, [B("b", 1.0, 24.0, 0.95, 0.95)]),
}
print(f"{'fleet':30s} {'true h':>8s} upper too low  lower too high   median range         median draws")
for name, inp in FLEETS.items():
    table = RG.storeless_table(inp)
    truth = (np.mean([M.simulate(inp, draws=25_000, seed=(99, k))[0].mean() for k in range(40)])
             if inp.storage else table.ends["ALL"][0][1])  # fmt: skip
    runs = [M.mc_adequacy(inp, draws=500, seed=(3, k)) for k in range(300)]
    lo, hi = np.array([r["lole_ci"] for r in runs]).T
    print(f"{name:30s} {truth:8.2f} {(hi < truth * (1 - 1e-9)).sum():8d} {(lo > truth).sum():14d}      "
          f"{np.median(lo):8.2f} to {np.median(hi):8.2f} {np.median([r['n_samples'] for r in runs]):10.0f}", flush=True)  # fmt: skip
