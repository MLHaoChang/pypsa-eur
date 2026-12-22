# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-10 (a maintenance window on a representative week) and gridspine coherence
issue 21 (a load that
is switched off still counts)."""

import logging

import pandas as pd
import pypsa

logging.disable(logging.WARNING)
from services.adequacy import mc
from services.adequacy import ram_inputs as ri


def net(hours, w):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.snapshot_weightings.loc[:, :] = w
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", "b", carrier="AC")
    for g in "ab":
        n.add(
            "Generator",
            g,
            bus="b",
            carrier="gas",
            p_nom=10.0,
            marginal_cost=1.0,
            outage_rate_value=0.05,
            outage_rate_basis="FOR",
            mttr_hours=20.0,
        )
    n.add("Load", "l", bus="b", p_set=10.0)
    return n


def lole(n, window=None):
    i = mc.snapshot_inputs(n)
    words = ""
    if window:
        i, b = ri.apply_windows_to_fleet(i, (ri.Window("a", *window),), n.snapshots)
        words = b["summary"]
    r = mc.mc_adequacy(i, draws=2000, seed=1)
    return f"{r['lole_hours']:.1f} h/yr, range {r['lole_ci'][0]:.1f} to {r['lole_ci'][1]:.1f}. {words}"


if __name__ == "__main__":
    for win in ((4000, 4336), (0, 168)):
        exact = 8760 * 0.05**2 + (win[1] - win[0]) * (0.05 - 0.05**2)
        print("window", win, "closed form", round(exact, 1))
        print("  week x 52.14:", lole(net(168, 8760 / 168), win))
        print("  full year   :", lole(net(8760, 1.0), win), flush=True)
    from services.adequacy import copt

    def table(n):
        units, residual, w = copt.fleet_and_residual(n)
        return copt.hourly_adequacy(
            copt.build_copt(units, delta_mw=1.0), residual, weights=w
        )["lole_hours"]

    n = net(168, 8760 / 168)
    print("load 10 MW: COPT", table(n), "Monte Carlo", lole(n))
    n.add("Load", "old_hall", bus="b", p_set=5.0, active=False)
    print("plus a switched-off 5 MW load: COPT", table(n), "Monte Carlo", lole(n))
    n.generators.at["a", "p_nom"] = 0.0
    n.add("Generator", "shed", bus="b", p_nom=100.0, marginal_cost=1000.0)
    n.optimize(solver_name="highs", output_flag=False)
    print(
        "LP with 10 MW left sheds",
        n.generators_t.p["shed"].max(),
        "MW (0: the solve leaves the load out)",
    )
