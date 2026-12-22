# ruff: noqa
"""Create+locate+solve template projects. usage: setup.py PORT DATA tpl..."""

import sys, time, json
from lib import *

port, data, *tpls = sys.argv[1:]
c = login(port, data)
pid = int((S / data / "pid").read_text())


def hwm():
    return {
        l.split(":")[0]: int(l.split()[1]) // 1024
        for l in open(f"/proc/{pid}/status")
        if l.startswith(("VmHWM", "VmRSS"))
    }


names = [
    p["name"]
    for p in (lambda d: d if isinstance(d, list) else d["projects"])(
        c.get("/api/projects/").json()
    )
]
for t in tpls:
    name = "p_" + t
    t0 = time.perf_counter()
    r = (
        c.post(f"/api/projects/from_template/{t}", params={"name": name})
        if name not in names
        else c.post(f"/api/projects/{name}/activate")
    )
    print(t, r.status_code, r.text[:300], round(time.perf_counter() - t0, 2), "s")
    a = c.get(f"/api/projects/{name}/site-anchor").json()
    r = c.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": 52.0, "lng": 5.0, "source": "manual", "confirmed": True},
            "expected_revision": a.get("revision", 0),
        },
    )
    print(" anchor", r.status_code, r.text[:300])
    open(f"/proc/{pid}/clear_refs", "w").write("5")
    t0 = time.perf_counter()
    r = c.post("/api/simulation/queue", json={"project_id": name})
    print(" enqueue", r.status_code, r.text[:200])
    if r.status_code == 200:
        j = wait_job(c, r.json()["id"])
        print(
            " solve",
            j["status"],
            j["condition"],
            j["error"],
            "job s",
            j["finished_at"] - j["started_at"],
            hwm(),
        )
