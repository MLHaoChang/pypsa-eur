"""
Issue 02: one example solved and its investment case run by the app itself; the NPVs with and without the end value.

Copy to `pypsa-gui/backend/tests/test_zz_end_value.py` to run. Env: TID, OUT.
"""

import json
import os
import time

import tests.conftest as _c

globals().update({k: v for k, v in vars(_c).items() if not k.startswith("__")})


def wait(c, url):
    while True:
        r = c.get(url).json()
        if r.get("status") not in ("running", "queued"):
            return r
        time.sleep(0.5)


def test_measure(client):
    r = client.post(
        f"/api/projects/from_template/{os.environ['TID']}", params={"name": "t"}
    )
    assert r.status_code in (200, 201), r.text
    assert client.post("/api/simulation/run").status_code == 200
    assert wait(client, "/api/simulation/status")["status"] == "completed"
    assert client.post("/api/results/investment_case", json={}).status_code == 200
    wait(client, "/api/results/investment_case")
    got = client.get("/api/results/investment_case/report?detail=full").json()
    p = got["sections"]["project"]["payload"]
    keys = [
        f"project_{t}_tax_npv{w}"
        for t in ("pre", "post")
        for w in ("", "_without_end_value")
    ]
    with open(os.environ["OUT"], "w") as f:
        json.dump(
            {
                "tid": os.environ["TID"],
                **{k: p.get(k) for k in keys},
                "end_value": p["terminal_value"],
            },
            f,
            indent=1,
        )
