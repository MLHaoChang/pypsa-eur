# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, loops after each other: frequency cuts and grid-forming tuning in both orders, each kept.

Copy to pypsa-gui/backend/tests/test_zz_ct.py and run pytest -s. Hub of tests/test_campus_island_cuts_e2e.py;
E8_PMIN = the smallest battery in MW (10 when not set).
"""
import json, os
import pypsa
import pytest
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import campus_island_tuning as cit
from services import project_registry
from tests import test_campus_island_cuts_e2e as e2e

user_and_db = e2e.user_and_db


def _tell(row, tag, extra=""):
    d = project_registry.project_dir(row)
    n = pypsa.Network(str(d / "network.nc"))
    bess = json.loads((d / "island_config.json").read_text())["units"]["bess"]
    c = cic.get_cuts(row)
    v = lambda k: (bess.get(k) or {}).get("value") if isinstance(bess.get(k), dict) else bess.get(k)
    print(f"RESULT {tag}: battery {float(n.storage_units.p_nom_opt['bess']):.2f} MW, cost {n.objective:.0f}, H {v('H_v_s')}, droop {v('droop_pct')}, "
          f"still proposed {[(r['hour'], r['kind'], round(float(r['required']), 1), r['applicable']) for r in c['proposed']]} {extra}")


def _cuts(row):
    try:
        out = e2e._loop(row, rerun=lambda p: cic._rerun(p, e2e.SETTINGS))
        _tell(row, "  after cuts", out["stopped"])
    except Exception as exc:
        _tell(row, "  after cuts", "refused: " + str(getattr(exc, "detail", exc))[:120])


def _tune(row):
    cit.run_queued(row, {"allow_i_max": False}, progress=lambda *a, **k: None, should_stop=lambda: False)
    s = cit.get_settings(row)
    rec = s["recommendation"] or {}
    print("RESULT   tuning", s["state"], s["reason"], rec.get("status"), json.dumps(rec.get("units"), default=str)[:500])
    try:
        out = cit.apply_settings(row)
        print("RESULT   applied", [(c["field"], c["from"], c["to"]) for c in out["changes"]], "hub to be solved again:", out["hub_resolve_needed"])
    except Exception as exc:
        print("RESULT   not applied", str(getattr(exc, "detail", exc))[:300]); return
    e2e._solve(row)
    cic._rerun(row, e2e.SETTINGS)
    _tell(row, "  after tuning, solve, campus run")


@pytest.mark.parametrize("order", ["cuts,tune", "tune,cuts", "cuts,tune,cuts", "cuts,tune,clear,cuts"])
def test_it(user_and_db, order):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "E8 " + order.replace(",", " "))
    d = project_registry.ensure_project_dir(row)
    n = e2e._network()
    if "E8_PMIN" in os.environ:
        n.storage_units.loc["bess", "p_nom_min"] = float(os.environ["E8_PMIN"]); n.optimize(solver_name="highs")
    n.export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(e2e._sidecar()))
    ce.draft(row); ce.run(row, e2e.SETTINGS)
    print("RESULT ----", order); _tell(row, "start")
    for step in order.split(","):
        if step == "cuts": _cuts(row)
        elif step == "tune": _tune(row)
        else:
            cic.clear_cuts(row); e2e._solve(row); cic._rerun(row, e2e.SETTINGS); _tell(row, "  after taking the cuts back")
