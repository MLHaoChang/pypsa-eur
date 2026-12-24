# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""argv: failures/yr repair battery_h draws seed. A full year with a battery: the study's hours (starts full) against the count run's."""
import sys
import numpy as np
sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
from services.adequacy import mc, outage_frequency as of
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, StorageSpec
lam, mttr, bat, draws, seed = float(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
q = mttr / (mttr + 8760 / lam)
inp = MCInputs(units=(CoptUnit("gen", 12.5, q=q, mttr_hours=mttr),), residual=np.full(8760, 10.0), weights=np.ones(8760),
    periods=(("ALL", 0, 8760),), storage=(StorageSpec("b", 10.0, 10.0 * bat, 1.0, 1.0),))
seq, c = np.random.SeedSequence(seed), of.Count()
for _ in range(draws // 250): mc._simulate_blocks(inp, draws=250, seed=seq.spawn(1)[0], count=c)
f = lambda x: f"{x.mean():.3f} +- {1.96 * x.std(ddof=1) / x.size ** .5:.3f}"
e, h, own = (c.draws("ALL", k)["all_load"] for k in ("events", "hours", "carried"))
print(f"{lam}/yr {mttr:g} h bat {bat} h, {draws} years: count {f(e)} (formula {(1-q)*lam*(1-1/mttr)**bat:.3f}) | study h {f(h)} | count run h {f(own)} | difference {f(own-h)}", flush=True)
