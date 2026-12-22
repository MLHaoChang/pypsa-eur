# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Shipped templates against hourly sums, and what the grid-loss stress does with two connections."""

import logging
import queue
import sys
import tempfile
import threading
from types import SimpleNamespace as NS

logging.disable(logging.CRITICAL)
import eh_templates as T
from e4c_backup_proof import split
from e4c_small import solve
from models.energy_hub import DtcConfig
from services.adequacy import (
    dtc,
    grid_limits as G,
    grid_readiness as GR,
    redundancy as R,
)
from services.adequacy.process_loss import outage_loss
from services.adequacy.site_peak import import_links
from services.solver_service import SolverConfig

ARGS = dict(
    lock=threading.Lock(), stop_event=threading.Event(), log_queue=queue.SimpleQueue()
)


def loads(n):
    return n.get_switchable_as_dense("Load", "p_set")


def stress():
    n = solve(T.BUILDERS["eh_datacenter"]())
    w = n.snapshot_weightings.generators.iloc[0]
    L = loads(n)
    # all load at the transformer's input side; the UPS follows its schedule and gives nothing
    pv = n.generators_t.p_max_pu["rooftop_pv"] * 4.0
    fleet = float(n.generators.p_nom_opt.filter(like="genset").sum())
    need = L.it_load / 0.99 + L.cooling + L.offices
    hand = lambda imp: float((need - fleet - pv - imp * 0.995).clip(lower=0).sum() * w)
    print(
        "> data centre, transformer out all year: IT energy",
        float(L.it_load.sum() * w),
        "MWh (sweep 315605)",
    )
    print(
        "> data centre, import out all year: by hour",
        hand(0),
        "MWh at the site bus, at most 1 % more than at the load (sweep 58963)",
    )
    for lab, m in (("one connection", n), ("two connections", split(n.copy()))):
        links = import_links(m)
        t = dtc.run_dtc_stress(
            m,
            SolverConfig(voll=3000.0),
            dtc=DtcConfig(
                critical_bus_ids=["it_bus", "dc_mv"], islanding_contingencies=links
            ),
            **ARGS,
        )
        print(
            f"> grid-loss stress, {lab}:",
            [
                (c["contingency"], round(c["critical_unserved_mwh"], 1))
                for c in t["contingencies"]
            ],
        )
    print("> by hour with 20 MW of import left", hand(20.0))


def ammonia():
    n = solve(T.BUILDERS["eh_ammonia_staged"]())
    p = n.snapshots.unique(0)[-1]
    sns = n.snapshots[n.snapshots.get_level_values(0) == p]
    for start, hours in ((0, 12.0), (50, 24.0), (160, 12.0)):
        r = outage_loss(n, p, start, hours, units=["haber_bosch"])
        pr = r["products"][0]
        down = int(hours) + int(n.links.at["haber_bosch", "min_down_time"])
        idx = [(start + i) % len(sns) for i in range(down)]
        bus = n.links.at["haber_bosch", "bus1"]
        ld = [l for l in n.loads.index if n.loads.at[l, "bus"] == bus]
        deliver = n.loads_t.p[ld].loc[sns].sum(axis=1).to_numpy()[idx].sum()
        st = [s for s in n.stores.index if n.stores.at[s, "bus"] == bus]
        inv = sum(
            n.stores_t.e[s].loc[sns].iloc[start - 1]
            - n.stores.at[s, "e_min_pu"] * n.stores.at[s, "e_nom_opt"]
            for s in st
        )
        f = float(n.buses.at[bus, "mwh_per_t"])
        t = max(0.0, deliver - inv) / f
        print(
            f"> ammonia {p}, {hours:g} h from hour {start}: engine {pr['undelivered_t']:.5g} t, {pr['lost_eur']} EUR at "
            f"{pr['value_eur_per_t']} EUR/t; by hand {t:.5g} t; window {pr['window_h']} h against {down}"
        )


def redundancy():
    n = T.BUILDERS["eh_microgrid"]()
    n.loads["p_set"] *= 1.0
    n.generators.loc[["diesel_2", "diesel_3"], "p_nom"] = (
        0.001  # a site that is short, nothing left to build
    )
    n.generators["p_nom_extendable"] = False
    n.generators.loc["diesel_new", "p_nom"] = 0.001
    n.storage_units["p_nom_extendable"] = False
    n.storage_units.loc[n.storage_units.p_nom <= 0, "p_nom"] = 0.001
    t = R.compare_redundancy_scenarios(
        n, SolverConfig(voll=3000.0, ens_cap_permyriad=1.0), **ARGS
    )
    print(
        "> short microgrid:",
        [
            (o["scenario_id"], o["status"], o["condition"], o["cost_at_target_eur"])
            for o in t["options"]
        ],
        "selected",
        (t.get("selection") or {}).get("selected_id"),
    )
    _, rec = R.apply_redundancy_scenario(n, "n1_conversion")
    row = n.links.loc["eh_spare_conversion"]
    n.links.loc["eh_spare_conversion", ["bus0", "bus1"]] = [
        row.bus1,
        row.bus0,
    ]  # turned round
    n.add("Generator", "shed", bus=row.bus0, p_nom=1e3, marginal_cost=1e5)
    n.optimize(solver_name="highs", log_to_console=False)
    print(
        ">   the spare turned round: shed",
        float(n.generators_t.p["shed"].sum()),
        "MWh, built",
        float(n.links.p_nom_opt["eh_spare_conversion"]),
        "MW",
        n.links_t.p0["eh_spare_conversion"].max(),
    )


def limits():
    GR._envelope_assumed = lambda inp: False
    GR._before_mitigation = lambda inp: ""
    for lim in (5.9, 6.1):
        GR._limit_from = lambda *a, lim=lim, **k: (lim, "typed", False)
        inp = NS(
            envelope={
                "max": {"oscillation_amplitude_mw": 1.2, "oscillation_period_s": 2.0}
            },
            connection_mw=40.0,
            link="grid_import",
        )
        r = GR._oscillation_row(inp)
        print(
            f"> oscillation, limit {lim} %: {r['project_value']} % {r['verdict']}; by hand 2 x 1.2 / 40 = 6 %"
        )
    print("> ramp: 0.25 MW/s =", GR.mw_per_s_to_mw_per_min(0.25), "MW/min; by hand 15")
    with tempfile.TemporaryDirectory() as d:
        T.write_sidecars(__import__("pathlib").Path(d), "eh_datacenter")
        try:
            before = G.current_limits(d)[1]["basis"]["criteria"]["poc_ramp"]["value"]
            G.set_limit(d, "connection_ramp", value=12.5, source="code", note="clause")
            G.set_limit(d, "oscillation", value=3.0, source="measured")
            lim, view = G.current_limits(d)
            led = {
                r["item"]: (r.get("value"), r["source"])
                for r in G.with_user_limits(
                    __import__("json").load(open(d + "/eh_template.json")), d
                )["ledger"]
                if r["item"] in G.ITEMS
            }
            print(
                "> limits: before",
                before,
                "set 12.5 / 3; read",
                lim["connection_ramp"]["value"],
                lim["oscillation"]["value"],
                "basis",
                view["basis"]["criteria"]["poc_ramp"]["value"],
                "flow",
                led,
            )
            G.clear_limit(d, "connection_ramp")
            print(
                "> after reset",
                G.current_limits(d)[1]["basis"]["criteria"]["poc_ramp"]["value"],
            )
        except Exception as e:
            print("> limits store:", repr(e))


if __name__ == "__main__":
    limits()
    if "--limits" in sys.argv:
        raise SystemExit
    redundancy()
    stress()
    ammonia()
