# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Lost production per year of the failure-mode sweep: which dispatch does it read?

Two process units (each 2.5 t/h) behind a transformer each, delivery 5 t/h, no tank.
By hand one transformer out loses its own unit: 0.01 x 8760 h x 2.5 t/h = 219 t/yr,
at 800 EUR/t 175,200 EUR/yr, the same for both. The app always sweeps with
restore_base=False (fmea_sweep_runner.py, eh_study.py).
"""

import logging

logging.disable(logging.CRITICAL)
import pandas as pd
import pypsa
import queue
import sys
import threading
from services.adequacy import sweep as S
from services.adequacy.process_loss import expected_outage_loss
from services.solver_service import SolverConfig, run_simulation

Q, MTTR = 0.01, 24.0


def net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2035-01-01", periods=168, freq="h"))
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760 / 168
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "nh3", carrier="NH3", unit="MWh")
    n.add("Generator", "supply", bus="grid", p_nom=100.0, marginal_cost=50.0)
    for k in ("1", "2"):
        n.add("Bus", "hub" + k, carrier="AC")
        n.add(
            "Link",
            "xfmr" + k,
            bus0="grid",
            bus1="hub" + k,
            p_nom=20.0,
            outage_rate_value=Q,
            outage_rate_basis="FOR",
            mttr_hours=MTTR,
        )
    for k in ("1", "2"):
        n.add("Link", "unit" + k, bus0="hub" + k, bus1="nh3", p_nom=5.0, efficiency=2.5)
    n.buses["mwh_per_t"] = [5.0 if b == "nh3" else float("nan") for b in n.buses.index]
    n.links["eh_process"] = n.links.index.str.startswith("unit")
    n.links["criticality_tier"] = [
        "process_flexible" if x.startswith("unit") else "" for x in n.links.index
    ]
    n.add("Load", "delivery", bus="nh3", p_set=25.0)
    n.generators["process_role"] = ""
    n.add("Generator", "short", bus="nh3", p_nom=1000.0, marginal_cost=160.0)
    n.generators.loc["short", "process_role"] = "shortfall"
    return n


def figures(rows):
    out = {}
    for r in rows:
        p = r.get("process_loss") or {}
        for per in (p.get("by_period") or {}).values():
            for x in per["products"]:
                out[r["meta"]["name"]] = (
                    round(x["lost_t_per_year"], 1),
                    x["lost_eur_per_year"],
                )
    return out


if __name__ == "__main__":
    cfg = SolverConfig(voll=3000.0)
    print(
        "> by hand, each transformer:",
        Q * 8760 * 2.5,
        "t/yr,",
        Q * 8760 * 2.5 * 800,
        "EUR/yr",
    )
    for restore in (True, False):
        rows, _ = S.run_class_b_sweep(
            net(), threading.Lock(), cfg, restore_base=restore
        )
        print(f"> sweep, restore_base={restore}:", figures(rows))
    n = net()
    run_simulation(
        cfg,
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    for l in ("xfmr1", "xfmr2"):
        r = expected_outage_loss(n, l, MTTR, Q)
        print(
            "> on the solved plan (report, N-1 line)",
            l,
            [p["products"][0]["lost_t_per_year"] for p in r["by_period"].values()],
        )
    # second route: the dispatch with xfmr1 out, tonnes short in an hour
    n.links.at["xfmr1", "p_max_pu"] = 0.0
    n.optimize(solver_name="highs", log_to_console=False)
    print(
        "> dispatch with xfmr1 out: short",
        float(n.generators_t.p["short"].mean()) / 5.0,
        "t/h, times 87.6 h/yr =",
        float(n.generators_t.p["short"].mean()) / 5.0 * 87.6,
    )

    # the shipped ammonia and concentrator templates
    import eh_templates as T

    for tid in sys.argv[1:]:
        n = T.BUILDERS[tid]()
        run_simulation(
            cfg,
            n,
            threading.Lock(),
            threading.Event(),
            queue.SimpleQueue(),
            state_update=lambda **k: None,
        )
        base = {}
        cont, _ = S.class_b_scan(n)
        for c in cont:
            m = c["meta"]
            base[m["name"]] = expected_outage_loss(
                n, m["name"], m["mttr_hours"], m["q"]
            )
        n.model.solver_model = None
        rows, _ = S.run_class_b_sweep(
            n.copy(), threading.Lock(), cfg, restore_base=False
        )
        for r in rows:
            nm = r["meta"]["name"]
            f = lambda pl: [
                (
                    k,
                    v["products"][0]["lost_t_per_year"],
                    v["products"][0]["lost_eur_per_year"],
                )
                for k, v in (pl.get("by_period") or {}).items()
                if v["products"]
            ]
            print(
                f"> {tid} {nm} {r['status']}: sweep {f(r.get('process_loss') or {})} | solved plan {f(base[nm])}"
            )
