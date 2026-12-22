# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8: the frequency-cuts loop on the suite's hub at 20 MW and at a hundredth of it. Every MW must be a hundredth.

Copy to pypsa-gui/backend/tests/test_zz_smallcuts.py and run pytest -s.
"""
import json
import pypsa
import pytest
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import project_registry
from tests import test_campus_island_cuts_e2e as e2e

user_and_db = e2e.user_and_db


@pytest.mark.parametrize("s", [1., .01], ids=["full", "small"])
def test_it(user_and_db, s):
    db, user = user_and_db
    row = project_registry.create_root(db, user, f"E8 cuts {s}")
    d = project_registry.ensure_project_dir(row)
    n = e2e._network()
    n.generators["p_nom"] *= s; n.links["p_nom"] *= s; n.loads["p_set"] *= s; n.storage_units["p_nom_min"] *= s; n.buses["eh_sk_mva"] *= s
    n.optimize(solver_name="highs")
    n.export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(e2e._sidecar()))
    ce.draft(row); ce.run(row, e2e.SETTINGS)
    c = cic.get_cuts(row)
    print(f"RESULT {s}: proposed", [(r["hour"], r["kind"], round(float(r["required"]) / s, 1), r["applicable"]) for r in c["proposed"]])
    try:
        out = e2e._loop(row, rerun=lambda p: cic._rerun(p, e2e.SETTINGS))
        n = pypsa.Network(str(d / "network.nc"))
        print(f"RESULT {s}: {out['stopped']}, battery {float(n.storage_units.p_nom_opt['bess']) / s:.2f}, cost {n.objective / s:.0f}, trials {[t['verdict'] for t in out['trials']]}")
    except Exception as exc:
        print(f"RESULT {s}: raised", str(getattr(exc, "detail", exc))[:300])
