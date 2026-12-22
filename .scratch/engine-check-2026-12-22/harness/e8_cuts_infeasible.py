# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, frequency-cuts loop whose hub solve cannot be met: what stays on disk, and does a plain solve still work?

Copy to pypsa-gui/backend/tests/test_zz_cutinf.py and run pytest -s. Hub of tests/test_campus_island_cuts_e2e.py,
with the battery limited to E8_PMAX MW.
"""
import json, os
import pypsa
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import project_registry
from services.adequacy.island_config import load_island_config
from services.solver.island import island_extra_functionality, load_applied_cuts
from tests import test_campus_island_cuts_e2e as e2e

user_and_db = e2e.user_and_db


def _solve(row, keep=True):
    d = project_registry.project_dir(row)
    n = pypsa.Network(str(d / "network.nc"))
    island = load_island_config(d / "island_config.json")
    island["cuts"] = load_applied_cuts(d)
    r = n.optimize(solver_name="highs", extra_functionality=island_extra_functionality(island))
    if r != ("ok", "optimal"):
        raise RuntimeError(f"the hub solve ended failed: {r}")
    if keep:
        n.export_to_netcdf(str(d / "network.nc"))
    return float(n.objective)


def _plain(row, tag):
    try:
        print(f"RESULT plain solve {tag}: ok, cost {_solve(row, keep=False):.0f}")
    except Exception as exc:
        print(f"RESULT plain solve {tag}: {exc}")


def test_it(user_and_db):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "E8 infeasible cuts")
    d = project_registry.ensure_project_dir(row)
    n = e2e._network()
    n.storage_units.loc["bess", "p_nom_max"] = float(os.environ.get("E8_PMAX", 60))
    n.export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(e2e._sidecar()))
    ce.draft(row); ce.run(row, e2e.SETTINGS)
    _plain(row, "before the loop")
    c = cic.get_cuts(row)
    print("RESULT proposed", [(r["hour"], r["kind"], round(float(r["required"]), 1), r["applicable"], r["added_mw"], r["estimate"]) for r in c["proposed"]])
    try:
        out = e2e.cic.apply_loop(row, solve=_solve, rerun=lambda p: cic._rerun(p, e2e.SETTINGS), stop_event=e2e.threading.Event())
        print("RESULT loop", out["stopped"], [t["verdict"] for t in out["trials"]])
    except Exception as exc:
        print("RESULT loop raised", str(exc)[:200])
    c = cic.get_cuts(row)
    print("RESULT on disk: applied", len(c["applied"]), "trials", [(t["trial"], t["verdict"], t["objective"]) for t in c["trials"]])
    _plain(row, "after the loop")
    cic.clear_cuts(row)
    _plain(row, "after taking every cut back")
