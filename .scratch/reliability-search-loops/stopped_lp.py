# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
import warnings

import numpy as np
import pypsa

warnings.filterwarnings("ignore")
rng = np.random.default_rng(0)


def net(com):
    n = pypsa.Network()
    n.set_snapshots(range(1500))
    for b in range(12):
        n.add("Bus", f"b{b}")
        n.add("Load", f"l{b}", bus=f"b{b}", p_set=rng.uniform(50, 150, 1500))
        for g in range(3):
            n.add(
                "Generator",
                f"g{b}{g}",
                bus=f"b{b}",
                p_nom=100 if com else 0,
                p_nom_extendable=not com,
                capital_cost=100 * (g + 1),
                marginal_cost=50 / (g + 1),
                p_max_pu=rng.uniform(0.3, 1, 1500),
                committable=com,
                p_min_pu=0.3 if com else 0,
                start_up_cost=500,
            )
        n.add("Generator", f"s{b}", bus=f"b{b}", p_nom=1e4, marginal_cost=3000)
        if b:
            n.add(
                "Link", f"k{b}", bus0=f"b{b - 1}", bus1=f"b{b}", p_nom=50, p_min_pu=-1
            )
    return n


for com, ts in ((False, (0.1, 0.5, 1.5, 60)), (True, (1, 8))):
    for t in ts:
        n = net(com)
        r = n.optimize(
            solver_name="highs",
            solver_options={"time_limit": t, "output_flag": False},
            progress=False,
        )
        print(com, t, r, getattr(n, "_objective", None), n.model.type, flush=True)
