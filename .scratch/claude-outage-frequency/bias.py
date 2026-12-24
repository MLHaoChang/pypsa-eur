# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""argv: seed battery_h draws. 0.5 failures a year, 48 h."""
import sys
import numpy as np
sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
from services.adequacy import mc, outage_frequency as of
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, StorageSpec
seed, bat, draws = map(int, sys.argv[1:]); q = 48 / (48 + 17520)
inp = MCInputs(units=(CoptUnit("gen", 12.5, q=q, mttr_hours=48.0),), residual=np.full(168, 10.0), weights=np.full(168, 8760 / 168),
    periods=(("ALL", 0, 168),), storage=(StorageSpec("b", 10.0, 10.0 * bat, 1.0, 1.0),) if bat else ())
seq, c = np.random.SeedSequence(seed), of.Count()
for _ in range(draws // 5000): mc._simulate_blocks(inp, draws=5000, seed=seq.spawn(1)[0], count=c)
f = lambda x: f"{x.mean():.4f} +- {1.96 * x.std(ddof=1) / x.size ** .5:.4f}"
e, h = (c.draws("ALL", k)["all_load"] for k in ("events", "hours"))
print(f"bat {bat} seed {seed} {draws}: {f(e)} formula {(1-q)*0.5*(1-1/48)**bat:.4f} | h {f(h)} exact {8760*q*(1-1/48)**bat:.2f}")
