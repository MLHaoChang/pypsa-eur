# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""F6: how far a HiGHS size falls short of the peak it was sized for. python highs_sizes.py <seed>, cwd=backend, about 50 s."""

import logging
import sys
import warnings

sys.path.insert(0, ".")
warnings.filterwarnings("ignore")
logging.disable(50)
import time  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pypsa  # noqa: E402
from services.adequacy import mc as M  # noqa: E402
from services.adequacy.link_supply import sampled_fleet  # noqa: E402

rng = np.random.default_rng(int(sys.argv[1]))
t0 = time.time()
rows = []
for solver in ("simplex", "ipm"):
    for k in range(100):
        if time.time() - t0 > 25 * (1 + (solver == "ipm")):
            break
        H = 168
        n = pypsa.Network()
        n.set_snapshots(pd.date_range("2030-01-01", periods=H, freq="h"))
        n.add("Bus", "b", carrier="AC")
        peak = float(rng.uniform(5, 3000))
        sh = np.clip(
            0.6 + 0.3 * np.sin(np.arange(H) / 24 * 6.283) + rng.uniform(-0.1, 0.1, H),
            0.1,
            None,
        )
        n.add(
            "Load",
            "l",
            bus="b",
            p_set=pd.Series(peak * sh / sh.max(), index=n.snapshots),
        )
        n.add(
            "Generator",
            "sun",
            bus="b",
            p_nom_extendable=True,
            capital_cost=float(rng.uniform(5, 40)),
            carrier="solar",
            p_max_pu=pd.Series(
                np.clip(np.sin((np.arange(H) % 24 - 6) / 12 * 3.1416), 0, 1)
                * rng.uniform(0.5, 1, H),
                index=n.snapshots,
            ),
        )
        for i in range(4):
            n.add(
                "Generator",
                f"g{i}",
                bus="b",
                p_nom_extendable=True,
                capital_cost=float(rng.uniform(20, 200)),
                marginal_cost=float(rng.uniform(1, 5)),
                carrier="genset",
                outage_rate_value=0.0,
                outage_rate_basis="FOR",
                mttr_hours=50.0,
            )
        n.optimize(
            solver_name="highs", solver_options={"solver": solver}, log_to_console=False
        )
        inp = sampled_fleet(n)
        r = M.mc_adequacy(inp, draws=1, max_draws=1)
        cap = M.sample_capacity(inp.units, H, 1, 0)[0]
        rows.append(
            (solver, peak, (np.asarray(inp.residual) - cap).max(), r["lole_hours"])
        )
d = pd.DataFrame(rows, columns=["solver", "peak", "worst_short_mw", "lole"])
print(
    d.groupby("solver").agg(
        n=("lole", "size"),
        worst=("worst_short_mw", "max"),
        runs_with_lole=("lole", lambda x: (x > 0).sum()),
        lole_max=("lole", "max"),
    )
)
print(d.sort_values("worst_short_mw").tail(4))
