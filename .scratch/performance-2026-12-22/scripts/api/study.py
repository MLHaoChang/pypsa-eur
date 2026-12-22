# ruff: noqa
"""Run the EH study on projects. usage: study.py PORT DATA tpl..."""

import sys, time
from lib import *

port, data, *tpls = sys.argv[1:]
c = login(port, data)
for t in tpls:
    r = c.post(f"/api/projects/p_{t}/activate")
    r.raise_for_status()
    t0 = time.time()
    r = c.post("/api/results/eh_study", json={})
    print(t, r.status_code, r.text[:300])
    if r.status_code >= 300:
        continue
    while True:
        r = c.get("/api/results/eh_study")
        j = r.json() if r.status_code == 200 else {}
        if j.get("status") != "running" or time.time() - t0 > 400:
            break
        time.sleep(1)
    print(
        "  study",
        j.get("status"),
        str(j.get("error"))[:200],
        round(time.time() - t0, 1),
        "s",
    )
    r = c.post(f"/api/projects/p_{t}")
    print("  save", r.status_code, r.text[:200])
