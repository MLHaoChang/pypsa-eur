# ruff: noqa: UP031, F811, E402
"""One template through the app: create, solve, save, then the grid study with the generic code. Env: TID, OUT."""

import json
import os
import time

import tests.conftest as _c

globals().update({k: v for k, v in vars(_c).items() if not k.startswith("__")})
TID, OUT, KEEP = os.environ["TID"], os.environ["OUT"], os.environ.get("KEEP")
FR = (
    ("generators", "p_nom"),
    ("links", "p_nom"),
    ("storage_units", "p_nom"),
    ("stores", "e_nom"),
    ("lines", "s_nom"),
    ("transformers", "s_nom"),
)


def wait(c, url, busy, limit=3000):
    t = time.time()
    while time.time() - t < limit:
        r = c.get(url).json()
        if r.get("status") not in busy:
            return r
        time.sleep(0.5)
    raise TimeoutError(url)


def ctx():
    from services.pypsa_service import PyPSAService

    got = [c for c in PyPSAService._contexts.values() if len(c.network.buses)]
    assert len(got) == 1, len(got)
    return got[0]


def test_grid(client):
    import pandas as pd
    from db import session as _db
    from db.models import Project
    from services import campus_electrical_service as ce
    from services import run_actions
    from tests.test_campus_scan_and_grid_code_since_run import _publish

    r = client.post(f"/api/projects/from_template/{TID}", params={"name": "t"})
    assert r.status_code in (200, 201), r.text
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    out = {
        "tid": TID,
        "status": wait(client, "/api/simulation/status", ("running", "queued")).get(
            "status"
        ),
    }
    r = client.post("/api/projects/t")
    assert r.status_code == 200, r.text
    with _db.SessionLocal() as db:
        row = (
            db.query(Project)
            .filter(Project.name == "t")
            .order_by(Project.created_at.desc())
            .first()
        )
        _publish(row, "sagc_dc")
        t = time.time()
        try:
            ce.draft(row)
            ce.run(row, run_actions.freeze(row)["settings"])
        except Exception as exc:  # noqa: BLE001 - the refusal is the result
            out["refused"] = str(getattr(exc, "detail", exc))[:1500]
        out["grid_s"] = time.time() - t
        run = ce.campus_dir(row) / "run"
        for key, f in (
            ("before_measures", ce.cs.COMPLIANCE_CSV),
            ("with_measures", ce.cs.COMPLIANCE_INVESTED_CSV),
        ):
            p = run / f
            if "refused" not in out and p.is_file():
                out[key] = json.loads(pd.read_csv(p).to_json(orient="records"))
        if "refused" not in out:
            inv = ce.get_state(row)["results"].get("investment")
            out["bought"] = inv
    json.dump(out, open(OUT, "w"), indent=1, default=str)
