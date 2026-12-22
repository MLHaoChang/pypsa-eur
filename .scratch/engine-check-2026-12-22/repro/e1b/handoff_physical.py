# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Sizes, unit counts and hourly power as the campus study and the reliability engine receive them, against the solved
network read with plain pandas. Usage (PYTHONPATH as in dump_case.py): python handoff_physical.py <network.nc>..."""
import logging
import sys
import types
import warnings

import numpy as np
import pandas as pd
import pypsa

from gridspine.producers.campus import campus_hourly, draft_campus
from services.adequacy.mc import snapshot_inputs

logging.disable(logging.WARNING)
warnings.simplefilter("ignore")
SCALERS = {"scaled_loads": {"2027": 1.0, "2030": 1.2, "2035": 1.5}}


def opt(df, k):
    return float(df.at[k, "p_nom_opt"] if df.at[k, "p_nom_extendable"] else df.at[k, "p_nom"])


for path in sys.argv[1:]:
    n = pypsa.Network(path)
    print("##", path)
    multi = isinstance(n.snapshots, pd.MultiIndex)
    per = n.snapshots.get_level_values(0) if multi else np.zeros(len(n.snapshots), int)
    try:
        d = draft_campus(n)
        spec = d.spec if hasattr(d, "spec") else d.campus
        hourly, pcc = campus_hourly(n, {"campus": spec} if "campus" not in spec else spec)
    except Exception as exc:  # noqa: BLE001
        print("  campus:", type(exc).__name__, str(exc)[:200])
    else:
        body = spec.get("campus", spec)
        bad = 0
        for uid, u in body["units"].items():
            k, kind = u["pypsa_name"], u["kind"]
            h = hourly[hourly.unit_id == uid]
            sent = h.p_mw.to_numpy()
            if k in n.loads.index:
                truth, size = -n.get_switchable_as_dense("Load", "p_set")[k].to_numpy(), None
                solved = -n.loads_t.p[k].to_numpy() if k in n.loads_t.p else truth
                rate = u["p_mw"]["value"]
                note = "" if abs(rate + solved.min()) < 1e-6 else f"  RATING {rate:.3f} but peak solved {-solved.min():.3f}"
                gap = abs(sent - solved).max()
            else:
                t, c = (("generators", "Generator") if k in n.generators.index else ("storage_units", "StorageUnit") if k in n.storage_units.index else ("links", "Link"))
                df = getattr(n, t)
                size = opt(df, k)
                if t == "links":
                    fr = n.links_t.p0 if kind == "load" else n.links_t.p1
                    solved = -fr[k].to_numpy() if k in fr else np.zeros(len(n.snapshots))
                    if kind != "load":
                        size *= float(df.at[k, "efficiency"])
                else:
                    fr = getattr(n, t + "_t").p
                    solved = fr[k].to_numpy() if k in fr else np.zeros(len(n.snapshots))
                rate = u["p_mw"]["value"]
                note = "" if abs(rate - size) < 1e-6 else f"  RATING {rate:.4f} but solved size {size:.4f}"
                if "e_mwh" in u and abs(u["e_mwh"]["value"] - size * df.at[k, "max_hours"]) > 1e-6:
                    note += "  ENERGY differs"
                gap = abs(sent - solved).max()
            if gap > 1e-6 or note:
                bad += 1
                print(f"  campus {uid} ({k}, {kind}): largest hourly gap {gap:.6f} MW{note}")
        poc = n.buses.index[n.buses.eh_poc.fillna(False).astype(bool)][0]
        print(f"  campus: {len(body['units'])} units, {bad} differ; weights {pcc.weight.sum():.3f} of {n.snapshot_weightings.objective.sum():.3f} h; PCC {poc}; skipped {len(d.skipped)}")
        for x in d.skipped:
            print("    skipped:", str(x)[:160])
    scale = next((v for k, v in SCALERS.items() if k in path), {})
    s = snapshot_inputs(n, cfg=types.SimpleNamespace(load_scalers=scale, load_scalers_by_carrier={}, multi_investment_periods=multi))
    ac = [k for k in n.loads.index if n.buses.at[n.loads.at[k, "bus"], "carrier"] == "AC"]
    load = n.loads_t.p[ac].sum(axis=1).to_numpy()
    sampled = {u.name for u in s.units}
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")
    for g in n.generators.index:
        on = np.array([not multi or bool(n.get_active_assets("Generator", p)[g]) for p in per]) if multi else np.ones(len(per), bool)
        if g not in sampled and n.buses.at[n.generators.at[g, "bus"], "carrier"] == "AC":
            load = load - pu[g].to_numpy() * opt(n.generators, g) * on
    print(f"  reliability residual load: largest hourly gap to (solved load - available wind, solar and grid) {np.abs(load - s.residual).max():.6f} MW")
    for b in s.storage:
        d = {k: getattr(b, k) for k in b.__dataclass_fields__ if k in ("name", "p_nom_mw", "e_nom_mwh")}
        k = d["name"]
        if k in n.storage_units.index:
            print("  storage", d, "solved", round(opt(n.storage_units, k), 6), "MW", round(opt(n.storage_units, k) * n.storage_units.at[k, "max_hours"], 6), "MWh")
    units = getattr(s, "units", None) or getattr(getattr(s, "fleet", None), "units", ())
    for u in units:
        k = u.name
        if k in n.generators.index:
            alive = [p for p in np.unique(per) if not multi or n.get_active_assets("Generator", p)[k]]
            truth = opt(n.generators, k) if alive else 0.0
            cap = float(getattr(u, "capacity_mw", getattr(u, "cap_mw", np.nan)))
            print(f"  unit {k}: solved {truth:.4f} MW, reliability {cap:.4f} MW{'' if abs(cap - truth) < 1e-6 else '  DIFFERS'}")
