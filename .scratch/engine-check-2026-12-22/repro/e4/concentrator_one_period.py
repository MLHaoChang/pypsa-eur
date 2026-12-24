# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Run from pypsa-gui/backend: python <this>
import sys, warnings, logging

warnings.filterwarnings("ignore")
logging.disable(50)
sys.path[:0] = [".", "../..", "project_templates"]
import numpy as np, eh_templates as T
from tests._year_base import build_for_solve
from services.adequacy import mc
from services.adequacy.link_supply import loop_scope, fleet_side, assemble_fleet
from services.solver_service import SolverConfig
import pandas as pd


def fleet(n):
    n = n.copy()
    for c in ("generators", "storage_units", "links", "stores"):
        d = getattr(n, c)
        k = "e_nom" if c == "stores" else "p_nom"
        if len(d):
            d[k + "_extendable"] = False
            d[k + "_opt"] = d[k]
    sc = loop_scope(n)
    return assemble_fleet(n, sc, side=fleet_side(n, sc), cfg=SolverConfig())


full = T.BUILDERS["eh_concentrator_staged"]()
one = build_for_solve(T, "eh_concentrator_staged")
for nm, n in (("full", full), ("one", one)):
    print("##", nm, len(n.snapshots), n.snapshots[:3].tolist(), n.snapshots[-1])
    print(
        n.snapshot_weightings.describe().loc[["min", "max"]],
        n.snapshot_weightings.sum().to_dict(),
        list(n.investment_periods),
        n.investment_period_weightings if len(n.investment_periods) else "",
    )
    raw = n.snapshots.get_level_values(-1)
    print(
        "gaps h",
        pd.Series(np.diff(raw.to_numpy()) / np.timedelta64(1, "h"))
        .value_counts()
        .to_dict(),
    )
    i = fleet(n)
    print(
        "H",
        i.residual.size,
        "nyears",
        i.nyears,
        "w",
        i.weights.min(),
        i.weights.max(),
        i.weights.sum(),
        "periods",
        i.periods,
        "step_h",
        getattr(i, "step_h", "-") is not None,
        "clock",
        getattr(i, "clock", None),
    )
    print("  units", i.units)
    print(
        "  storage",
        [s for s in i.storage],
        "residual",
        i.residual.min(),
        i.residual.max(),
        "notes",
        i.fleet_notes,
    )
    for seed in (0, 1):
        r = mc.mc_adequacy(i, draws=2000, seed=seed, max_draws=2000)
        print(
            "  MC",
            r["lole_hours"],
            r["lole_ci"],
            r["eue_mwh"],
            r["time_basis"],
            {k: v["lole_hours"] for k, v in r["by_period"].items()},
        )
        l, e = mc.simulate(i, draws=2000, seed=seed)
        print(
            "  simulate() raw, as the walk reads it",
            l.mean(),
            "per year",
            l.mean() / i.nyears,
            "q-expected h/yr if every import outage is short",
            [u.q * 8760 for u in i.units],
        )
