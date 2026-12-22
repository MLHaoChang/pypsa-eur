# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-09: a battery's outages in the Monte Carlo. The engine shrinks power and
energy by the outage rate; here the same battery also fails and is repaired."""

import logging

import numpy as np

logging.disable(logging.WARNING)
from services.adequacy import mc

H = 8760
DAY = np.tile(np.r_[np.full(6, 1.0), np.zeros(18)], 365)  # 1 = night, load not covered


def run(p, e, q, mttr=24.0, load=10.0, draws=200):
    res = np.where(DAY > 0, load, -20.0)
    s = mc.StorageSpec(
        name="b",
        p_nom_mw=p,
        e_nom_mwh=e,
        eff_store=1.0,
        eff_dispatch=1.0,
        capacity_series=None,
        q=q,
    )
    inp = mc.MCInputs(
        units=(),
        residual=res,
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=(s,),
        nyears=1.0,
    )
    r = mc.mc_adequacy(inp, draws=draws, seed=1)
    # independent: an on/off battery, one path at a time
    rng = np.random.default_rng(7)
    fail = q / (1 - q) / mttr if q else 0.0
    lole = []
    for _ in range(draws):
        up, soc, short = rng.random() >= q, e, 0
        u = rng.random(H)
        for h in range(H):
            if h:
                up = (u[h] >= fail) if up else (u[h] < 1 / mttr)
            if res[h] > 0:
                g = min(p, soc, res[h]) if up else 0.0
                soc -= g
                short += res[h] - g > 1e-6
            elif up:
                soc = min(e, soc + min(p, -res[h]))
        lole.append(short)
    print(
        f"{p} MW / {e} MWh, q {q}: engine {r['lole_hours']:.1f} h, EUE {r['eue_mwh']:.0f}; failing battery {np.mean(lole):.1f} +- {1.96 * np.std(lole) / draws**0.5:.1f} h; q x night hours {q * DAY.sum():.1f}",
        flush=True,
    )


if __name__ == "__main__":
    run(10.0, 60.0, 0.0)
    run(10.0, 60.0, 0.02)
    run(10.3, 62.0, 0.02)
    run(20.0, 120.0, 0.02)
