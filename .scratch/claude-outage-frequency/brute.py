# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""argv: seed. The counter of the simulation against an independent formula."""
import sys, time
import numpy as np
sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
from services.adequacy import mc, outage_frequency as of
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, StorageSpec
seed, W = int(sys.argv[1]), 8760 / 168
ROWS = [(1/65, 1178.5, 0, 400_000), (1/65, 1178.5, 4, 400_000), (0.5, 48, 0, 100_000), (0.5, 48, 4, 100_000),
        (6, 24, 0, 20_000), (6, 24, 4, 20_000), (0.5, 48, 24, 100_000), (0.5, 48, 120, 200_000)]
for lam, mttr, bat, draws in ROWS:
    t0 = time.time(); q = mttr / (mttr + 8760 / lam)
    inp = MCInputs(units=(CoptUnit("gen", 12.5, q=q, mttr_hours=mttr),), residual=np.full(168, 10.0), weights=np.full(168, W),
        periods=(("ALL", 0, 168),), storage=(StorageSpec("b", 10.0, 10.0 * bat, 1.0, 1.0),) if bat else ())
    seq, count, left = np.random.SeedSequence(seed), of.Count(), draws
    while left:
        n = min(left, 5000); mc._simulate_blocks(inp, draws=n, seed=seq.spawn(1)[0], count=count); left -= n
    f = lambda x: f"{x.mean():.4f} +- {1.96 * x.std(ddof=1) / x.size ** .5:.4f}"
    e, h = (count.draws("ALL", k)["all_load"] for k in ("events", "hours"))
    print(f"{lam:.4f}/yr {mttr:g} h bat {bat} h | formula {(1-q)*lam*(1-1/mttr)**bat:.4f} | seed {seed} {f(e)} | h/yr {f(h)} | {draws} draws {time.time()-t0:.0f}s", flush=True)
