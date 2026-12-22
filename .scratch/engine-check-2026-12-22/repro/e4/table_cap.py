# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-01: time, memory and error of the outage table below, at and above its cap.

Every unit has a size of its own, the worst case: n units reach 2^n sums. One
year of hourly loads. ``periods`` gives each unit three sizes over three years.
Usage: table_cap.py N CAP [periods]   (PYTHONPATH = the backend)
"""

import resource
import sys
import time

import numpy as np
import pandas as pd
from services.adequacy import copt as C

n, cap = int(sys.argv[1]), int(sys.argv[2])
periods = len(sys.argv) > 3
rng = np.random.default_rng(1)
sizes = rng.uniform(5.0, 60.0, n)
load = sizes.sum() * rng.uniform(0.5, 0.95, 8760)
index = pd.RangeIndex(8760)
extra = {}
if periods:
    index = pd.MultiIndex.from_product([[2030, 2040, 2050], range(8760)])
    load = np.tile(load, 3)
units = [
    C.CoptUnit(
        f"u{i}", float(c), 0.05, mttr_hours=50.0,
        **({"capacity_series": np.repeat(c * np.array([1.0, 1.07, 1.13]), 8760)}
           if periods else {}),
    )
    for i, c in enumerate(sizes)
]  # fmt: skip


def peak_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


before, start = peak_mb(), time.process_time()
a = C.screening_analysis(
    units, pd.Series(load, index=index), weights=pd.Series(1.0, index=index),
    voll=1.0, max_sums=cap,
)  # fmt: skip
cpu = time.process_time() - start
m = a["metrics"]
lo, hi = m.get("range", {"lole_hours": [m["lole_hours"]] * 2})["lole_hours"]
print(
    f"{n:4d} units{', 3 periods' if periods else '':11s} cap {cap:>9,}  "
    f"step {a['step_mw'] or 0:.4f} MW  {cpu:5.1f} s  {peak_mb() - before:4.0f} MB  "
    f"LOLE {lo:.2f} to {hi:.2f} h"
)
