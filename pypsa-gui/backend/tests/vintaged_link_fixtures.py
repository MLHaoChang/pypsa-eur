# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Networks whose Links are built in steps (adequacy-loops 05), for
`test_vintaged_links.py` and the master records in
`fixtures/vintaged_links_master.json`."""

from __future__ import annotations

import pandas as pd
import pypsa

from services.solver.split_storage import migrate_storage_unit

PERIODS = (2030, 2040)
#: 10 MW built in 2030 and 20 MW in 2040, both in service to the end.
STEPS = ((2030, 10.0, 30.0), (2040, 20.0, 30.0))
HOURS = 6


def outage(df, name, rate, mttr):
    for col in ("outage_rate_value", "mttr_hours"):
        if col not in df.columns:
            df[col] = float("nan")
    df.at[name, "outage_rate_value"] = rate
    df.at[name, "mttr_hours"] = mttr


def build_in_steps(n, cls, name, steps=STEPS, *, scale=1.0, initial=0.0, **entry):
    """Store ``name``'s solved size as the solve does: the parent row holds the
    sum, `n.meta["vintage_results"]` the steps ``(build year, MW, lifetime)``."""
    df = {
        "Link": n.links,
        "StorageUnit": n.storage_units,
        "Generator": n.generators,
    }[cls]
    df.at[name, "p_nom_extendable"] = True
    df.at[name, "p_nom_opt"] = (initial + sum(mw for _y, mw, _l in steps)) * scale
    n.meta.setdefault("vintage_results", {}).setdefault(cls, {})[name] = {
        "initial_capacity": initial * scale,
        "capacity_field": "p_nom",
        "periods": [
            {"build_year": y, "p_nom_opt": mw * scale, "lifetime": life}
            for y, mw, life in steps
        ],
        **entry,
    }
    return n


def site(*, multi=True, load=60.0):
    """A 60 MW load on one 50 MW diesel unit: 10 MW short in every hour."""
    n = pypsa.Network()
    if multi:
        n.set_snapshots(pd.MultiIndex.from_product([list(PERIODS), range(HOURS)]))
        n.investment_periods = list(PERIODS)
    else:
        n.set_snapshots(range(2 * HOURS))
    n.add("Carrier", "battery")
    n.add("Bus", "hub", carrier="AC")
    n.add("Load", "site", bus="hub", p_set=load)
    n.add("Generator", "diesel", bus="hub", p_nom=50.0, marginal_cost=10.0)
    outage(n.generators, "diesel", 0.0, 24.0)
    return n


def battery_site(*, split, multi=True, steps=STEPS, **entry):
    """`site` with a 2 h battery of 30 MW, built in ``steps`` (None: at once)."""
    n = site(multi=multi)
    n.add(
        "StorageUnit",
        "bess",
        bus="hub",
        carrier="battery",
        p_nom=30.0,
        max_hours=2.0,
        efficiency_store=0.95,
        efficiency_dispatch=0.8,
    )
    if split:
        migrate_storage_unit(n, "bess")
        # The discharger is sized on its Store side: 30 / 0.8 MW.
        rows = [("Link", "bess charger", 1.0), ("Link", "bess discharger", 1 / 0.8)]
    else:
        rows = [("StorageUnit", "bess", 1.0)]
    outage(n.stores if split else n.storage_units, "bess", 0.0, 24.0)
    if steps is not None:
        for cls, name, scale in rows:
            build_in_steps(n, cls, name, steps, scale=scale, **entry)
    return n


def import_site(*, multi=True, steps=STEPS, efficiency=0.9, **entry):
    """`site` with a grid import Link delivering 0.9 of its capacity."""
    n = site(multi=multi)
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "grid_supply", bus="grid", p_nom=1000.0)
    n.add(
        "Link",
        "grid_import",
        bus0="grid",
        bus1="hub",
        p_nom=30.0,
        efficiency=efficiency,
    )
    n.links["eh_role"] = ["grid_import"]
    outage(n.links, "grid_import", 0.0, 12.0)
    if steps is not None:
        build_in_steps(n, "Link", "grid_import", steps, **entry)
    return n


def conversion_site(*, multi=True, steps=STEPS):
    """`site` with a gas-fed fuel cell Link delivering half its input."""
    n = site(multi=multi)
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "gas_supply", bus="gas", p_nom=1000.0)
    n.add("Link", "fuel_cell", bus0="gas", bus1="hub", p_nom=30.0, efficiency=0.5)
    outage(n.links, "fuel_cell", 0.0, 24.0)
    if steps is not None:
        build_in_steps(n, "Link", "fuel_cell", steps)
    return n


def solved_import_site(steps=STEPS):
    """`import_site` after a real solve, its Link then reading as built in ``steps``."""
    n = import_site(steps=None)
    n.investment_period_weightings["years"] = [10.0, 30.0]
    n.optimize(solver_name="highs", multi_investment_periods=True)
    if steps is not None:
        build_in_steps(n, "Link", "grid_import", steps)
    return n
