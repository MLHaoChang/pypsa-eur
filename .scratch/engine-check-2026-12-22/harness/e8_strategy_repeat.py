# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, loops after each other: control strategy, apply, solve, campus run, again. Does it settle?

Copy to pypsa-gui/backend/tests/test_zz_cs.py and run pytest -s. Real campus runs on the suite's hub,
battery grid-following at the start, grid strength 60 (weak) or 2000 MVA.
"""
import json
import pypsa
import pytest
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import control_strategy as cst
from services import project_registry
from tests import test_campus_island_cuts_e2e as e2e
from tests.test_island_rows import _a

user_and_db = e2e.user_and_db


@pytest.mark.parametrize("start", ["gfl", "gfm"])
@pytest.mark.parametrize("sk", [60., 2000.])
def test_it(user_and_db, sk, start):
    db, user = user_and_db
    row = project_registry.create_root(db, user, f"E8 strategy {sk:g} {start}")
    d = project_registry.ensure_project_dir(row)
    n = e2e._network(); n.buses["eh_sk_mva"] = [sk, float("nan")]
    n.export_to_netcdf(str(d / "network.nc"))
    side = e2e._sidecar()
    if start == "gfl":
        side["units"]["bess"] = {"kind": "bess", "control": "gfl_qu", "pf_rated": _a(0.95),
                                 "qu_points": {"value": [[0.9, 0.33], [0.97, 0.0], [1.03, 0.0], [1.1, -0.33]], "source": "assumed"}}
    (d / "island_config.json").write_text(json.dumps(side))
    ce.draft(row)
    print(f"RESULT ---- grid {sk:g} MVA, battery starts {start}")
    for k in range(4):
        try:
            cic._rerun(row, e2e.SETTINGS)
            p = cst.proposal(row)
        except Exception as exc:
            print(f"RESULT round {k}: raised", str(getattr(exc, "detail", exc))[:300]); return
        n = pypsa.Network(str(d / "network.nc"))
        print(f"RESULT round {k}: {p['state']} {p['reason'][:100]} poc {json.dumps(p['poc'], default=str)[:160]} escr {p['escr_eff']} battery {float(n.storage_units.p_nom_opt['bess']):.1f}",
              [{c: r.get(c) for c in ('unit', 'current', 'proposed', 'mode', 'control', 'rules', 'rule', 'escr', 'escr_eff') if c in r} for r in p["rows"]])
        try:
            out = cst.apply(row)
            print("RESULT   applied", [(c["unit"], c["field"], str(c["from"])[:40], str(c["to"])[:60]) for c in out["changes"]], "solve again:", out["hub_resolve_needed"])
        except Exception as exc:
            print("RESULT   not applied:", str(getattr(exc, "detail", exc))[:200]); return
        try:
            e2e._solve(row)
        except Exception as exc:
            print("RESULT   solve failed", type(exc).__name__, str(exc)[:200]); return
