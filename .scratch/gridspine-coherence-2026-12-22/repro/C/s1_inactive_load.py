# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import os, sys, logging

sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "x")
import tempfile

os.environ.setdefault("PYPSA_GUI_DATA_DIR", tempfile.mkdtemp())
logging.disable(logging.WARNING)
import pypsa, pandas as pd, numpy as np
from project_templates.eh_templates import build_eh_datacenter
from services.adequacy.mc import snapshot_inputs, mc_adequacy
from services.adequacy.copt import fleet_and_residual

n = build_eh_datacenter()
n.generators.loc["grid_supply", "p_nom"] = 500


def lp(n):
    m = n.copy()
    m.add(
        "Generator",
        "voll",
        bus="dc_mv",
        p_nom=1e4,
        marginal_cost=9000,
        carrier="load_shedding",
    )
    m.add(
        "Generator",
        "voll2",
        bus="it_bus",
        p_nom=1e4,
        marginal_cost=9000,
        carrier="load_shedding",
    )
    r = m.optimize(solver_name="highs", log_to_console=False)
    w = m.snapshot_weightings.generators
    gen = m.generators_t.p.mul(w, axis=0).sum()
    return (
        r,
        round(gen.sum(), 1),
        round(gen[["voll", "voll2"]].sum(), 3),
        round(float(m.loads_t.p.mul(w, axis=0).sum().sum()), 1),
    )


def ad(n):
    u, res, w = fleet_and_residual(n)
    i = snapshot_inputs(n)
    r = mc_adequacy(i, max_draws=200, seed=1) if True else None
    return round(float((res * w).sum()), 1), {
        k: r[k] for k in r if k in ("lole_hours", "eue_mwh")
    }


print("weights sum", n.snapshot_weightings.generators.sum())
print("loads active cols", n.loads[["bus", "active"]])
print("LP all on", lp(n))
print("ADEQ all on", ad(n))
n.loads.loc["it_load", "active"] = False
print("LP it_load off", lp(n))
print("ADEQ it_load off", ad(n))
