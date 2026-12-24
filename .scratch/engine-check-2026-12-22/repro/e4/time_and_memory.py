# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A year of 3 h steps, three stores, ten units: CPU time and peak memory of one simulation.
Run from pypsa-gui/backend: python <this> <draws> followed|hourly   ("hourly": the same 2,920 steps taken as 1 h)
"""

import resource
import sys
import time

sys.path.insert(0, ".")
import numpy as np
from services.adequacy import mc as M
from services.adequacy.copt import CoptUnit

draws, how = int(sys.argv[1]), sys.argv[2]
rng = np.random.default_rng(3)
H = 2920
inp = M.MCInputs(
    units=tuple(CoptUnit(f"u{i}", 10.0, 0.05, mttr_hours=50.0) for i in range(10)),
    residual=rng.uniform(40, 190, H),
    weights=np.full(H, 3.0),
    periods=(("ALL", 0, H),),
    storage=tuple(
        M.StorageSpec(f"s{i}", 20.0, e, 0.95, 0.95)
        for i, e in enumerate((40.0, 80.0, 160.0))
    ),
    nyears=1.0,
    step_h=np.full(H, 3.0) if how == "followed" else None,
)


def mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


before = mb()
t = time.process_time()
lole, eue = M.simulate(inp, draws=draws, seed=0)
print(
    f"{draws} draws, {how}: {time.process_time() - t:.1f} s CPU, peak {mb():.0f} MB ({mb() - before:.0f} MB above start), LOLE {lole.mean():.1f} h"
)
