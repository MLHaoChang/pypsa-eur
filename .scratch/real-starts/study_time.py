"""The solves of one whole study and their time. Copy into tests/ as test_zz_study_time.py. Env: TID, UC, OUT, [BUDGET]."""

import inspect
import json
import os
import sys
import time

from services import solver_service as SS


def test_study_time(client, monkeypatch):
    rows, plain = [], SS.run_simulation

    def timed(config, *a, **k):
        t = time.time()
        out = plain(config, *a, **k)
        n = a[0] if a else k["network"]
        caller = next(
            f.function for f in inspect.stack()[1:] if f.function not in ("timed",)
        )
        rows.append(
            {
                "caller": caller,
                "s": round(time.time() - t, 1),
                "status": out,
                "cost": getattr(n, "objective", None),
                "check": k.get("uc_check", True),
            }
        )
        json.dump(rows, open(os.environ["OUT"], "w"), indent=1, default=str)
        return out

    monkeypatch.setattr(SS, "run_simulation", timed)
    for m in list(sys.modules.values()):
        if getattr(m, "run_simulation", None) is plain:
            monkeypatch.setattr(m, "run_simulation", timed)
    r = made = client.post(
        f"/api/projects/from_template/{os.environ['TID']}", params={"name": "t"}
    )
    assert r.status_code in (200, 201), r.text
    cfg = client.get("/api/simulation/solver_config").json()
    cfg["process_uc"] = os.environ["UC"]
    assert client.put("/api/simulation/solver_config", json=cfg).status_code == 200
    t = time.time()
    meta = client.get(
        f"/api/projects/{made.json().get('name', 't')}/eh_template"
    ).json()
    body = {"archetype": meta["recommended_archetype"]}
    body.update(
        {k: meta[k] for k in ("pack_overrides", "dtc_attribution") if meta.get(k)}
    )
    if os.environ.get("BUDGET"):
        body["budget_solves"] = int(os.environ["BUDGET"])
    r = client.post("/api/results/eh_study", json=body)
    assert r.status_code in (200, 202), r.text
    while True:
        s = client.get("/api/results/eh_study").json()
        if s.get("status") not in ("running", "queued", "pending"):
            break
        time.sleep(1)
    rows.append(
        {
            "caller": "WHOLE STUDY",
            "s": round(time.time() - t),
            "status": s.get("status"),
            "error": str(s.get("error"))[:200],
        }
    )
    json.dump(rows, open(os.environ["OUT"], "w"), indent=1, default=str)
