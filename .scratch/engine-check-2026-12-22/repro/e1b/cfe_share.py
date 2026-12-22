# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Hourly clean energy share of the hydrogen hub by hand, beside the app's: `cfe_share.py <pickle>...` (from dump_case.py)."""
import pickle
import sys

import numpy as np

for path in sys.argv[1:]:
    o = pickle.load(open(path, "rb"))
    p = o["post"]
    w, g, load = p["w"]["objective"].to_numpy(), p["generators_t"]["p"], p["loads_t"]["p"]
    export = p["links_t"]["p0"].get("grid_export", 0 * g.iloc[:, 0]).to_numpy()
    clean = g[[c for c in g if c != "grid_supply"]].sum(axis=1).to_numpy() - export
    grid = p["links_t"]["p0"]["grid_import"].to_numpy()

    def share(x):
        return (w * np.minimum(x, clean)).sum() / (w * x).sum(), (w * x).sum()

    print(path, "\n  app             ", {k: o["cfe_score"]["per_period"]["_"][k] for k in ("score", "load_mwh")}, o["cfe_score"]["notes"])
    print("  power + hydrogen", share(load["process_load"].to_numpy() + load["h2_offtake"].to_numpy()))
    print("  power + electrolyser power", share(load["process_load"].to_numpy() + p["links_t"]["p0"]["electrolyser"].to_numpy()))
    print("  bought from the grid MWh", (w * grid).sum(), " exported MWh", (w * export).sum())
