import json
import os
import time


def test_loop(client, session_ctx):
    tid = os.environ["TID"]
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": "loop"})
    assert r.status_code in (200, 201), r.text
    r = client.put("/api/simulation/solver_config", json={"target_lole_h": 2.0})
    assert r.status_code == 200, r.text
    r = client.post("/api/results/coupling_loop", json={"max_solves": 3})
    out = {"tid": tid, "start": r.status_code}
    if r.status_code != 200:
        out["error"] = r.text[:600]
    else:
        t0 = time.time()
        while time.time() - t0 < 2400:
            j = client.get("/api/results/coupling_loop").json()
            if j.get("status") not in ("running", "queued"):
                break
            time.sleep(1)
        out["result"] = {k: v for k, v in j.items() if k not in ("series",)}
    json.dump(out, open(os.environ["OUT"], "w"), default=str, indent=1)
