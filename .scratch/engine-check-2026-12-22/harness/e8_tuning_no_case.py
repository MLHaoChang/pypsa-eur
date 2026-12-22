# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-20: a campus whose only island scenario is the UPS-bridged start, which fails; then the settings search.
Copy with e8_freq_cuts.py to pypsa-gui/backend/tests/ as test_zz_e8_nocase.py and test_zz_e8_cuts.py."""
import json

import pandas as pd
from services import campus_electrical_service as ce
from services import campus_island_tuning as cit
from services import project_registry
from tests import test_zz_e8_cuts as base

user_and_db = base.user_and_db


def test_case(user_and_db):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, "E8 no case")
    d = project_registry.ensure_project_dir(row)
    base._net().export_to_netcdf(str(d / "network.nc"))
    side = base._side()
    side["requirements"]["scenarios"] = ["ups_bridged"]
    (d / "island_config.json").write_text(json.dumps(side))
    ce.draft(row)
    ce.run(row, base.e2e.SETTINGS)
    ev = pd.read_csv(ce.campus_dir(row) / "run" / "campus_freq_events.csv")
    cit.recommend(cit._run_dir(row))
    out = cit.get_settings(row)
    rec = out["recommendation"]
    print("\nEVENTS", ev[["hour", "event", "ok", "binding"]].to_dict("records"))
    print("SEARCH", {k: rec[k] for k in ("status", "achievable", "cases", "simulations", "notes")}, out["state"])
