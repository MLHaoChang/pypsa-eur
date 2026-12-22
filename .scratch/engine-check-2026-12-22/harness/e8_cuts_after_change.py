# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, loops after each other: frequency cuts applied, then the load falls from 20 to 16 MW, then the loop runs again.

Copy to pypsa-gui/backend/tests/test_zz_cutchange.py and run pytest -s. Hub of tests/test_campus_island_cuts_e2e.py.
"""
import json
import pypsa
import pytest
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import project_registry
from tests import test_campus_island_cuts_e2e as e2e

user_and_db = e2e.user_and_db


def _hub(user_and_db, load, name):
    db, user = user_and_db
    row = project_registry.create_root(db, user, name)
    d = project_registry.ensure_project_dir(row)
    n = e2e._network()
    n.loads["p_set"] = load
    n.optimize(solver_name="highs")
    n.export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(e2e._sidecar()))
    ce.draft(row); ce.run(row, e2e.SETTINGS)
    return row, d


def _tell(row, d, tag, out=None):
    n = pypsa.Network(str(d / "network.nc"))
    c = cic.get_cuts(row)
    print(f"RESULT {tag}: battery {float(n.storage_units.p_nom_opt['bess']):.1f} MW, cost {n.objective:.0f}, loop {out and out['stopped']}, "
          f"proposed {len([r for r in c['proposed'] if r['applicable']])}, applied "
          f"{sorted((r['hour'], r['kind'], round(float(r['required']), 1)) for r in c['applied'])}")
    print("RESULT   page data beside them:", {k: v for k, v in c.items() if k not in ("proposed", "applied", "trials")})


@pytest.mark.parametrize("way", ["changed", "fresh"])
def test_it(user_and_db, way):
    row, d = _hub(user_and_db, 20. if way == "changed" else 16., "E8 " + way)
    out = e2e._loop(row, rerun=lambda p: cic._rerun(p, e2e.SETTINGS))
    _tell(row, d, f"{way}, after the loop", out)
    if way == "changed":
        n = pypsa.Network(str(d / "network.nc")); n.loads["p_set"] = 16.; n.export_to_netcdf(str(d / "network.nc"))
        e2e._solve(row)
        ce.draft(row, overwrite=True); ce.run(row, e2e.SETTINGS)
        _tell(row, d, "load 16 MW, solved, campus run")
        try:
            out = e2e._loop(row, rerun=lambda p: cic._rerun(p, e2e.SETTINGS))
        except Exception as exc:
            print("RESULT   loop again:", str(getattr(exc, "detail", exc))[:200]); out = None
        _tell(row, d, "loop again", out)
