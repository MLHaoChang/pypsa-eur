# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""Full study from a solved project with an 800 MW battery and demand edited after the solve; does anything say so?"""

import env, time, pathlib, json, pypsa, types, pandas as pd
from project_templates._build import build_ieee39
from gridspine.drivers.study import StudyConfig, run_study
from gridspine.drivers.status import stage_status, ledger_entries
from services import gridspine_service as gs
from gridspine.producers.pypsa_nodal import to_dispatch_table

n = build_ieee39()
n.set_snapshots(n.snapshots[16:20])
n.generators["committable"] = False
n.generators["p_min_pu"] = 0.0
n.add(
    "StorageUnit",
    "BESS",
    bus="BUS_16",
    p_nom=800,
    max_hours=4,
    state_of_charge_initial=3200,
    marginal_cost=1,
)
n.lines["s_nom"] *= 1.2
n.optimize(solver_name="highs")
n.loads_t.p_set *= 1.1
d = pathlib.Path(__import__("tempfile").mkdtemp())
nc = d / "network.nc"
n.export_to_netcdf(str(nc))
print(
    "[service check] edited-after-solve network:",
    gs._require_solved_network(nc, types.SimpleNamespace(name="P")) or "ACCEPTED",
)
run_study(StudyConfig(outdir=d / "run", k=1, screen=False, from_network=nc))
man = (d / "run/manifest.json").read_text()
st = stage_status(d / "run")
m = json.loads(man)
print(
    "[study] status",
    m["status"],
    "converged",
    m["converged_hours"],
    "not",
    m["non_converged_hours"],
    "| network:",
    m["network"],
    "| dispatch_source:",
    {k: v for k, v in m["dispatch_source"].items() if k != "network"},
)
print(
    "[study] any mention of dropped elements:",
    {
        w: (w.lower() in man.lower())
        for w in ("BESS", "StorageUnit", "battery", "storage")
    },
)
dt = pd.read_csv(d / "run/dispatch.csv")
lt = pd.read_csv(d / "run/loads.csv")
print(
    "[study] demand-generation gap MW by hour",
    (lt.groupby("hour").p_mw.sum() - dt.groupby("hour").p_mw.sum()).round().tolist(),
)
for l in m["ledger"]:
    if "slack" in l.lower():
        print("   ledger:", l[:200])
b = pypsa.Network()
b.set_snapshots(range(500))
b.add("Bus", "b")
b.add("Generator", [f"g{i}" for i in range(100)], bus="b")
b.generators_t.p = pd.DataFrame(1.0, b.snapshots, b.generators.index)
t = time.time()
to_dispatch_table(b)
t = time.time() - t
print(
    f"[scale] to_dispatch_table {t / 50000 * 1e6:.1f} us per unit-hour -> 500 units x 8760 h = {t / 50000 * 500 * 8760:.0f} s"
)
