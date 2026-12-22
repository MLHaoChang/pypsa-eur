# ruff: noqa
import sys, time, json, threading, statistics as st
from lib import *

port, data, p = sys.argv[1:]
pid = int((S / data / "pid").read_text())


def rss():
    d = {
        l.split(":")[0]: int(l.split()[1]) // 1024
        for l in open(f"/proc/{pid}/status")
        if l.startswith(("VmHWM", "VmRSS"))
    }
    return d


c = login(port, data)
o = {
    "p": p,
    "nc_kb": round(
        next((S / data / "projects").glob(f"*/{p}/network.nc")).stat().st_size / 1024
    ),
}
t = time.perf_counter()
r = c.post(f"/api/projects/{p}/activate")
r.raise_for_status()
o["cold_open_ms"] = round((time.perf_counter() - t) * 1000)
o["rss_open"] = rss()["VmRSS"]
j = c.post("/api/simulation/queue", json={"project_id": p})
j.raise_for_status()
J = wait_job(c, j.json()["id"], limit=480)
o.update(
    status=J["status"],
    cond=J["condition"],
    err=J["error"],
    job_s=round(J["finished_at"] - J["started_at"], 1),
    solve_s=J["solve_time"],
    peak=rss(),
)
for q in [
    "displayed/summary",
    "displayed/overview",
    "displayed/dispatch",
    "displayed/flows",
    "headline_kpis",
    "generators",
    "cost_breakdown",
]:
    ts = []
    for i in range(3):
        a = time.perf_counter()
        r = c.get("/api/results/" + q)
        ts.append((time.perf_counter() - a) * 1000)
        if ts[-1] > 10000:
            break
    o[q] = [round(st.median(ts)), len(r.content), r.status_code]
o["rss_end"] = rss()["VmRSS"]
print(json.dumps(o), flush=True)
