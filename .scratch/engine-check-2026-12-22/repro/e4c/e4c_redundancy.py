# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Redundancy options: can the invented spare deliver, and what does headroom cost?"""

import logging

logging.disable(logging.CRITICAL)
import queue, threading
import pandas as pd
import pypsa
from services.adequacy import redundancy as R
from services.solver_service import SolverConfig


def net(conv=False, capex=100000.0):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.snapshot_weightings.loc[:, :] = 365.0
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=100.0)
    n.add("Generator", "cheap", bus="b", carrier="gas", p_nom=90.0, marginal_cost=10.0)
    if conv:
        n.add("Bus", "h2", carrier="H2")
        n.add(
            "Generator",
            "h2_supply",
            bus="h2",
            carrier="H2",
            p_nom=100.0,
            marginal_cost=60.0,
        )
        n.add(
            "Link",
            "fc",
            bus0="h2",
            bus1="b",
            p_nom=4.0,
            efficiency=0.5,
            carrier="H2",
            capital_cost=capex,
        )
        n.links["eh_role"] = "eh_conversion"
    return n


def table(n):
    t = R.compare_redundancy_scenarios(
        n,
        SolverConfig(voll=3000.0, ens_cap_permyriad=1.0),
        lock=threading.Lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
    )
    for o in t["options"]:
        print(
            ">   ",
            {
                k: o.get(k)
                for k in (
                    "scenario_id",
                    "status",
                    "condition",
                    "cost_at_target_eur",
                    "achieved_ens_mwh",
                    "cap_mwh",
                    "meets_target",
                    "excludes_shed_cost",
                )
            },
        )
    print(
        ">    selected",
        (t.get("selection") or {}).get("selected_id"),
        t.get("selection_error"),
    )
    return t


def direct(sid, conv=False, cap=None):
    """The option's own network, solved by plain PyPSA with a free shed at VoLL."""
    n = net(conv)
    R.apply_redundancy_scenario(n, sid)
    n.add("Generator", "shed", bus="b", p_nom=1e3, marginal_cost=3000.0)
    n.optimize(solver_name="highs", log_to_console=False)
    link = n.links_t.p0.abs().max().to_dict() if len(n.links) else {}
    built = {
        **n.generators.p_nom_opt.to_dict(),
        **n.links.p_nom_opt.to_dict(),
        **n.storage_units.p_nom_opt.to_dict(),
    }
    print(
        f">    direct {sid}: shed {float(n.generators_t.p['shed'].sum()):.3g} MWh/day, link flow {link}, built {built}"
    )


if __name__ == "__main__":
    print("> 100 MW load, 90 MW plant")
    t = table(net())
    a = next(o for o in t["options"] if o["scenario_id"] == "n1_generation")["applied"][
        0
    ]["annualised_cost_eur_per_mw_yr"]
    print(
        "> n1_generation by hand: 90 x 8760 x 10 + 10 x 8760 x 180 + 10 x",
        a,
        "=",
        90 * 87600 + 10 * 8760 * 180 + 10 * a,
    )
    for s in ("base", "n1_generation", "n1_conversion"):
        direct(s)
    print("> the same with a 4 MW fuel cell already on site")
    table(net(True))
    direct("n1_conversion", True)
    # shipped templates: what the option changes, and whether its spare can carry power to the site
    import eh_templates as T

    for tid in ("eh_datacenter", "eh_microgrid", "eh_h2_hub"):
        n = T.BUILDERS[tid]()
        _, rec = R.apply_redundancy_scenario(n, "n1_conversion")
        links = [a["name"] for a in rec["applied"] if a["component"] == "Link"]
        load_bus = R._primary_load_bus(n)
        print(
            f"> {tid}: load bus {load_bus}; option changes",
            [
                (
                    l,
                    n.links.at[l, "bus0"] + " -> " + n.links.at[l, "bus1"],
                    n.links.at[l, "p_min_pu"],
                )
                for l in links
            ],
            rec.get("not_applicable_reason") or "",
        )
    n = net()
    n.generators.at["cheap", "p_nom"] = 120.0
    print("> 120 MW plant, nothing missing")
    table(n)
