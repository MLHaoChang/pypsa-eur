# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Fuel autonomy and island survival on a one-bus island with a tank-fed genset.

Critical load 10 MW, two 12 MW gensets of 40 % efficiency, autonomy asked for 24 h.
By hand 10 x 24 / 0.4 = 600 MWh of fuel. The second route is a dispatch of the 24 h with
the tank as the only fuel.
"""

import logging

logging.disable(logging.CRITICAL)
import pandas as pd
import pypsa
from services.adequacy import island_config as IC, island_survival as S

import eh_templates as T


def net(tank, *, active=True, e_min=0.0, bess=60.0, refill=50.0):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=72, freq="h"))
    for b in ("grid", "hub", "fuel"):
        n.add("Bus", b, carrier="AC" if b != "fuel" else "diesel")
    n.add("Generator", "mainland", bus="grid", p_nom=100.0, marginal_cost=10.0)
    n.add("Link", "tie", bus0="grid", bus1="hub", p_nom=30.0)
    n.links["eh_role"] = "grid_import"
    n.add("Generator", "delivery", bus="fuel", p_nom=refill, marginal_cost=50.0)
    n.add(
        "Store",
        "tank",
        bus="fuel",
        e_nom=tank,
        e_cyclic=True,
        e_min_pu=e_min,
        active=active,
    )
    n.add(
        "Bus", "heat", carrier="heat"
    )  # an unrelated store: PyPSA cannot solve when every store is off
    n.add("Store", "warm_water", bus="heat", e_nom=1.0)
    for g in ("g1", "g2"):
        n.add("Link", g, bus0="fuel", bus1="hub", p_nom=30.0, efficiency=0.4)
    n.links["eh_role"] = n.links["eh_role"].fillna("")
    n.add(
        "StorageUnit",
        "bess",
        bus="hub",
        p_nom=bess,
        max_hours=6.0,
        cyclic_state_of_charge=True,
        p_nom_extendable=False,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
        state_of_charge_initial=0,
    )
    n.add("Load", "crit", bus="hub", p_set=10.0)
    return n


def island():
    """The shipped microgrid's sidecar, its units renamed to this island."""
    import copy

    raw = copy.deepcopy(T.ISLAND_CONFIG["eh_microgrid"])
    by = {}
    for u, d in raw["units"].items():
        by.setdefault(d["kind"], d)
    g = by["genset"]
    if "unit_mw" in g:
        g = {k: v for k, v in g.items() if k != "unit_mw"}
    load = next(
        d for d in raw["units"].values() if d["kind"] == "load" and d.get("critical")
    )
    raw["units"] = {"g1": g, "g2": copy.deepcopy(g), "bess": by["bess"], "crit": load}
    raw["requirements"]["ride_through_storage"] = ["bess"]
    return IC.validate(raw)


def hours_by_dispatch(tank, usable=1.0, load=10.0, eta=0.4, hours=24):
    """Hours the tank alone carries the load, by a dispatch with shedding."""
    n = pypsa.Network()
    n.set_snapshots(range(hours))
    n.add("Bus", "hub")
    n.add("Bus", "fuel")
    n.add(
        "StorageUnit",
        "tank",
        bus="fuel",
        p_nom=1e4,
        max_hours=tank * usable / 1e4,
        state_of_charge_initial=tank * usable,
    )
    n.add("Link", "g", bus0="fuel", bus1="hub", p_nom=30.0, efficiency=eta)
    n.add("Load", "crit", bus="hub", p_set=load)
    n.add("Generator", "shed", bus="hub", p_nom=1e3, marginal_cost=1e4)
    n.optimize(solver_name="highs", log_to_console=False)
    return hours - float(n.generators_t.p["shed"].sum()) / load


if __name__ == "__main__":
    isl = island()
    print(
        "> requirements:",
        {
            k: v
            for k, v in isl["requirements"]["values"].items()
            if "h" in k or "redund" in k
        },
    )
    need = float(isl["requirements"]["values"]["fuel_autonomy_h"])
    for label, kw, usable in (
        ("tank 600 MWh", dict(tank=600.0), 1),
        ("tank 60 MWh", dict(tank=60.0), 1),
        ("tank 600 MWh, 50 % must stay in", dict(tank=600.0, e_min=0.5), 0.5),
        ("tank 600 MWh, switched off", dict(tank=600.0, active=False), 0),
    ):
        n = net(**kw)
        s = n.optimize(solver_name="highs", log_to_console=False)
        out = S.survival(n, isl)
        print(
            f"> {label}: survival {out['state']} | reason {out['reason']} | fuel {out['fuel']} | "
            f"by hand {kw['tank'] * usable * 0.4 / 10:.3g} h, by dispatch {hours_by_dispatch(kw['tank'], usable):.3g} h, asked {need:g} h",
            flush=True,
        )
    # the plan's own solve with the island rows on: a tank of a fixed size that is too small
    from services.solver import island as I

    n = net(60.0)
    n.storage_units.loc["bess", ["p_nom_extendable", "p_nom_max", "capital_cost"]] = [
        True,
        100.0,
        1000.0,
    ]
    st = n.optimize(
        solver_name="highs",
        log_to_console=False,
        extra_functionality=I.island_extra_functionality(isl),
    )
    print(
        "> own solve, tank 60 MWh fixed:",
        st,
        n._island_facts["fuel"],
        "shortfalls named:",
        I.island_shortfalls(n._island_facts),
    )
