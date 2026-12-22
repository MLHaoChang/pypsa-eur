# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-12 (a typed outage rate without a repair time) and the two-area check
against enumeration."""

import itertools
import logging
import math

import numpy as np
import pandas as pd
import pypsa

logging.disable(logging.WARNING)
from services.adequacy import mc, mc_zonal
from services.adequacy.copt import CoptUnit as U
from services.adequacy.run_assumptions import run_assumptions


def net(mttr):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8760, freq="h"))
    n.add("Carrier", ["AC", "fuel cell", "battery"])
    n.add("Bus", "b", carrier="AC")
    for g in "abc":
        n.add(
            "Generator",
            g,
            bus="b",
            carrier="fuel cell",
            p_nom=10.0,
            outage_rate_value=0.05,
            outage_rate_basis="FOR",
            mttr_hours=mttr,
        )
    n.add(
        "StorageUnit",
        "s",
        bus="b",
        carrier="battery",
        p_nom=12.0,
        max_hours=4.0,
        outage_rate_value=0.0,
        outage_rate_basis="FOR",
        mttr_hours=1.0,
    )
    n.add("Load", "l", bus="b", p_set=20.0)
    return n


if __name__ == "__main__":
    for m in (float("nan"), 1.0, 50.0):
        n = net(m)
        i = mc.snapshot_inputs(n)
        r = mc.mc_adequacy(i, draws=100, seed=1)
        rows = [
            (x["label"], x["shown"]) if "shown" in x else x["label"]
            for x in run_assumptions(n, {}, None)
            if "epair" in x["label"]
        ]
        print(
            "repair time",
            m,
            "LOLE",
            round(r["lole_hours"], 1),
            "EUE",
            round(r["eue_mwh"], 0),
            "| assumption rows on repair:",
            rows,
            "| notes",
            {k: r[k] for k in r if "note" in k},
            flush=True,
        )
    # two areas: hub 2 x 10 MW + a 15 MW Link; grid 3 x 20 MW, load 40; hub load 25
    H = 8760
    hub_u = (
        U(name="link:imp", capacity_mw=15.0, q=0.03, mttr_hours=10.0),
        U(name="h1", capacity_mw=10.0, q=0.05, mttr_hours=20.0),
        U(name="h2", capacity_mw=10.0, q=0.05, mttr_hours=20.0),
    )
    grid_u = tuple(
        U(name=f"g{k}", capacity_mw=20.0, q=0.08, mttr_hours=20.0) for k in range(3)
    )
    per = (("ALL", 0, H),)
    hub = mc.MCInputs(
        units=hub_u,
        residual=np.full(H, 25.0),
        weights=np.ones(H),
        periods=per,
        storage=(),
        nyears=1.0,
    )
    grid = mc.MCInputs(
        units=grid_u,
        residual=np.full(H, 48.0),
        weights=np.ones(H),
        periods=per,
        storage=(),
        nyears=1.0,
    )
    z = mc_zonal.ZonalInputs(
        hub=hub,
        areas=(
            mc_zonal.GridArea(
                grid=grid,
                import_idx=(0,),
                firm_import_mw=np.zeros(H),
                delivery_ratio=np.full(H, 0.98),
            ),
        ),
    )
    r = mc_zonal.zonal_mc_adequacy(z, draws=500, seed=1)
    lole = eue = 0.0
    al = hub_u + grid_u
    for st in itertools.product((0, 1), repeat=6):
        p = math.prod(1 - u.q if s else u.q for u, s in zip(al, st))
        surplus = max(0.0, 20.0 * sum(st[3:]) - 48.0)
        short = 25.0 - 10.0 * (st[1] + st[2]) - min(15.0 * st[0], 0.98 * surplus)
        lole += H * p * (short > 1e-6)
        eue += H * p * max(short, 0)
    print(
        "two areas: engine",
        r["lole_hours"],
        r["lole_ci"],
        r["eue_mwh"],
        "enumeration",
        lole,
        eue,
    )
