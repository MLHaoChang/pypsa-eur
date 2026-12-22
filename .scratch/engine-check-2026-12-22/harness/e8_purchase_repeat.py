# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, loops after each other: the campus purchase twice, then hub solve and purchase again. Same purchase each time?

Copy to pypsa-gui/backend/tests/test_zz_buy.py and run pytest -s. Hub of tests/test_campus_island_cuts_e2e.py.
"""
import json
import pandas as pd
import pypsa
from services import campus_electrical_service as ce
from services import project_registry
from tests import test_campus_island_cuts_e2e as e2e

user_and_db = e2e.user_and_db


def test_it(user_and_db):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "E8 buy")
    d = project_registry.ensure_project_dir(row)
    e2e._network().export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(e2e._sidecar()))
    ce.draft(row)
    for step in ("run", "run again", "solve, run"):
        if step.startswith("solve"):
            e2e._solve(row)
        ce.run(row, {"k": 1, "invest": True})
        t = pd.read_csv(ce.campus_dir(row) / "run" / ce.cs.INVESTMENT_CSV)
        n = pypsa.Network(str(d / "network.nc"))
        s = ce.get_state(row)
        cols = [c for c in ("asset", "library_id", "n_units", "units", "action", "annualised_eur_per_a") if c in t]
        print(f"RESULT {step}: battery {float(n.storage_units.p_nom_opt['bess']):.1f}, hub {n.objective:.0f}, bought {t['annualised_eur_per_a'].sum():.2f}, stale {s['stale']},", t[cols].to_dict("records")[:6])
