# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Three small checks: the outage-data ledger, links the solve sized, a tank as long as the repair."""

import logging
import queue
import sys
import threading

logging.disable(logging.CRITICAL)
import numpy as np
import pandas as pd
import pypsa
import eh_templates as T
from services.adequacy import asset_health as A, sweep as S
from services.adequacy.process_loss import expected_outage_loss
from services.solver_service import SolverConfig, run_simulation


def solve(n):
    q = queue.SimpleQueue()
    st = run_simulation(
        SolverConfig(voll=3000.0),
        n,
        threading.Lock(),
        threading.Event(),
        q,
        state_update=lambda **k: None,
    )
    if st[0] != "ok":
        lines = []
        while not q.empty():
            lines.append(str(q.get()))
        raise SystemExit(f"> not solved {st} {lines[-4:]}")
    n.model.solver_model = None
    return n


def ledger():
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add(
        "Generator",
        "g",
        bus="b",
        carrier="gas",
        p_nom=10.0,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=500.0,
    )
    e = dict(
        component="generators",
        name="g",
        outage_rate_value=0.05,
        outage_rate_basis="FOR",
        mttr_hours=50.0,
        method="inspection",
        measured_at="2026-01-01",
    )
    print(
        "> ledger 50 h repair, FOR; network 500 h, EFORd:",
        A.provenance_report(n, A.validate_entries([e]))["counts"],
    )
    e2 = {**e, "outage_rate_value": None}
    print(
        "> repair time only, 50 h against 500 h, rate typed:",
        A.provenance_report(n, A.validate_entries([e2]))["drifted"],
    )
    n.generators["outage_rate_value"] = float("nan")
    print(
        "> repair time only, 50 h against 500 h, no rate typed:",
        A.provenance_report(n, A.validate_entries([e2]))["counts"],
    )
    print(
        ">   events a year at 5 %: 50 h", 8760 * 0.05 / 50, "500 h", 8760 * 0.05 / 500
    )


def sized_link(ext):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.snapshot_weightings.loc[:, :] = 365.0
    for b in ("grid", "site"):
        n.add("Bus", b, carrier="AC")
    n.add("Generator", "g", bus="grid", carrier="gas", p_nom=200.0, marginal_cost=10.0)
    n.add("Load", "l", bus="site", p_set=50.0)
    n.add(
        "Link",
        "cable",
        bus0="grid",
        bus1="site",
        p_nom=0.0 if ext else 50.0,
        p_nom_extendable=ext,
        p_nom_max=500.0,
        capital_cost=100.0,
        outage_rate_value=0.01,
        outage_rate_basis="FOR",
        mttr_hours=24.0,
    )
    solve(n)
    rows, info = S.run_class_b_sweep(
        n, threading.Lock(), SolverConfig(voll=3000.0), restore_base=False
    )
    print(
        f"> cable {'sized by the solve' if ext else 'typed'} at {n.links.p_nom_opt['cable']:.0f} MW: rows",
        [
            (
                r["meta"]["name"],
                r["delta_eue_mwh"],
                r["failure_mode"]["criticality_eur_per_year"],
            )
            for r in rows
        ],
        "named as left out:",
        {
            k: v
            for k, v in info.items()
            if k not in ("base_restored", "base_restore_status")
        },
        "| by hand 0.01 x 8760 x 50 =",
        4380,
    )


def tank():
    """A 24 h tank and a 24 h mean repair: the mean outage loses nothing, outages of random length do."""
    from e4c_process_sweep import net

    n = net()
    n.remove("Link", ["xfmr2", "unit2"])
    n.loads.at["delivery", "p_set"] = 12.5
    n.add("Store", "tank", bus="nh3", e_nom=300.0, e_cyclic=True)
    solve(n)
    n.stores_t.e["tank"] = 300.0  # a full tank
    r = expected_outage_loss(n, "xfmr1", 24.0, 0.01)
    t = [p["products"][0]["lost_t_per_year"] for p in r["by_period"].values()][0]
    rng = np.random.default_rng(1)
    d = rng.exponential(24.0, 400000)
    print(
        "> 24 h tank, mean repair 24 h: engine",
        t,
        "t/yr; random repair times",
        3.65 * np.maximum(0, d - 24).mean() * 2.5,
        "by formula",
        3.65 * 24 * np.exp(-1) * 2.5,
        "t/yr; without a tank",
        3.65 * 24 * 2.5,
    )


def templates():
    for tid in sys.argv[1:]:
        n = solve(T.BUILDERS[tid]())
        rows, info = S.run_class_b_sweep(
            n.copy(), threading.Lock(), SolverConfig(voll=3000.0), restore_base=False
        )
        for r in rows:
            m = r["meta"]
            print(
                f"> {tid}: {m['name']} {r['status']} EUE/yr {r['delta_eue_mwh']:.5g} full {r['full_outage_eue_mwh']:.6g} "
                f"crit {r['failure_mode']['criticality_eur_per_year']:.6g} q {m['q']} scope {m['in_metric_scope']} pl {r.get('process_loss')}"
            )
        ext = n.links.index[n.links.p_nom_extendable.astype(bool)]
        print(
            f"> {tid}: extendable links",
            n.links.loc[ext, ["p_nom", "p_nom_opt"]].to_dict("index"),
        )


if __name__ == "__main__":
    ledger()
    sized_link(False)
    sized_link(True)
    tank()
    templates()
