# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8: a campus run stopped before each stage. Which study and which settings does the page show afterwards?

Copy to pypsa-gui/backend/tests/test_zz_stop.py and run pytest -s. First run: margin 20 %. Second: margin 60 %, stopped.
"""
import hashlib, json
import pandas as pd
from services import campus_electrical_service as ce
from services import project_registry
from tests import test_campus_island_cuts_e2e as e2e

user_and_db = e2e.user_and_db


def _tell(row, tag):
    s = ce.get_state(row)
    run = ce.campus_dir(row) / "run"
    size = {f.name: hashlib.sha256(f.read_bytes()).hexdigest()[:8] for f in sorted(run.glob("*siz*.csv"))}
    r = s["results"] or {}
    big = {f.name: float(pd.read_csv(f).select_dtypes("number").to_numpy()[~pd.isna(pd.read_csv(f).select_dtypes("number").to_numpy())].sum().round(3)) for f in sorted(run.glob("*siz*.csv"))}
    print(f"RESULT {tag}: settings margin {(s['settings'] or {}).get('margin')}, invest {(s['settings'] or {}).get('invest')}, sizing {size} sum {big}, "
          f"purchases {bool((run / ce.cs.INVESTMENT_CSV).is_file())}, stale {s['stale']}, keys with margin {[(k, v) for k, v in r.items() if 'margin' in k or 'criteria' in k][:4]}")


def test_it(user_and_db):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "E8 stopped")
    d = project_registry.ensure_project_dir(row)
    e2e._network().export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(e2e._sidecar()))
    ce.draft(row)
    ce.run(row, {"k": 1, "invest": True, "margin": 0.2}); _tell(row, "first run, 20 %")
    for at in ("size", "invest"):
        seen = []
        try:
            ce.run(row, {"k": 1, "invest": True, "margin": 0.6}, progress=lambda name, *_: seen.append(name),
                   should_stop=lambda: bool(seen) and seen[-1] == ce.RUN_STAGES[ce.RUN_STAGES.index(at) - 1])
        except ce.CampusRunAborted as exc:
            print("RESULT  ", exc)
        _tell(row, f"60 %, stopped before {at}")
    try:
        p = ce.start_milp_job(row, {})
        print("RESULT joint optimisation starts:", {k: p.get(k) for k in ("state", "message", "settings")})
    except Exception as exc:
        print("RESULT joint optimisation refused:", str(getattr(exc, "detail", exc))[:300])
    ce.run(row, {"k": 1, "invest": True, "margin": 0.6}); _tell(row, "60 %, finished")
