# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import os, sys, logging, warnings, tempfile

warnings.filterwarnings("ignore")
sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "x")
import pandas as pd, pypsa
from project_templates import eh_templates as T
from services import period_utils as P
from services.adequacy.eh_report import (
    served_energy_mwh_from_network as served,
    compute_tea,
)
from services.adequacy.metrics import electrical_columns

print([k for k in dir(T) if k.startswith("build")])
names = sys.argv[1:] or ["build_eh_datacenter", "build_eh_datacenter_staged"]
for nm in names:
    n = getattr(T, nm)()
    ms = isinstance(n.snapshots, pd.MultiIndex)
    p = n.get_switchable_as_dense("Load", "p_set")
    wh = P.snapshot_weights(n, "generators", sns=n.snapshots)
    el = electrical_columns(n, list(n.loads.index))
    print("\n==", nm, "multi", ms, "years", dict(P.period_years_map(n)))
    print(
        " loads",
        n.loads[["bus", "carrier"]]
        .assign(buscar=n.loads.bus.map(n.buses.carrier))
        .to_dict("index"),
    )
    s = served(n)
    per_load = p.mul(wh, axis=0).sum()
    print(" served_energy_mwh_from_network", round(s))
    print(
        " electric demand, horizon-weighted",
        round(per_load[el].sum()),
        " all loads",
        round(per_load.sum()),
        "el loads",
        el,
    )
    print(
        " static-only loads",
        [l for l in n.loads.index if l not in n.loads_t.p_set.columns],
    )
