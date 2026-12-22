# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The solve's objective and the investment case's lines, NPV and IRR: `show_case.py <pickle>...` (from dump_case.py).
Run with PYTHONPATH=pypsa-gui/backend:. from the repository root."""
import pickle
import sys

import numpy as np

for path in sys.argv[1:]:
    o = pickle.load(open(path, "rb"))
    print("##", path, "objective", round(o["post"]["objective"], 2), "|", o["ic"].get("status"), o["ic"].get("error"))
    if o["cases"]:
        case = o["cases"][-1][0]
        for side, book in (("project", case.templates[0]), ("comparison", case.counterfactual[0])):
            print("  ", side, {ln.key: ln.amount and round(ln.amount, 2) for ln in book.lines if ln.amount})
        print("   flags", [f for f in case.flags if "co2" in f or "counterfactual" in f or "baseline" in f])
        print("  ", {k: o["report"][k] for k in ("npv_at_wacc", "project_irr_post_tax")})
    s = o["post"]["storage_units_t"]
    if "ic_reserve_mw" in s:
        w = o["post"]["w"]["objective"].to_numpy()
        both = np.minimum(s["p_dispatch"], s["p_store"])
        price = 5.0 + np.arange(len(w)) % 24  # as typed in variants.py
        print("   reserve income by hand", (w * price * s["ic_reserve_mw"].sum(axis=1).to_numpy()).sum(),
              "| hours with both directions", int((both > 1e-6).any(axis=1).sum()), "MWh a year", (both.mul(w, axis=0)).sum().sum())
