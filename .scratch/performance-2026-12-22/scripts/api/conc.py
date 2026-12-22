# ruff: noqa
"""Closed-loop concurrency. usage: conc.py PORT DATA CLIENTS SECONDS MODE LABEL TARGET [SOLVEPROJ]
Each client is its own signed-in session with TARGET active (or a,b,c round robin). MODE polls|mix"""

import sys, time, threading, statistics as st, json
from lib import *

port, data, n, secs, mode, label, target = sys.argv[1:8]
solve = sys.argv[8] if len(sys.argv) > 8 else None
n = int(n)
secs = float(secs)
T = target.split(",")
POLL = [
    "/api/simulation/status",
    "/api/network/meta",
    "/api/network/undo/info",
    "/api/simulation/queue",
    "/api/changelog/",
]
RES = [
    "/api/results/headline_kpis",
    "/api/results/generators",
    "/api/results/cost_breakdown",
    "/api/results/displayed/overview",
]
base = login(port, data)


def mk(i):
    c = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=300, trust_env=False)
    c.cookies = httpx.Cookies(base.cookies) if len(T) == 1 else None
    return c


cl = []
sess = {}
for t in T:
    c = login(port, data)
    r = c.post(f"/api/projects/{t}/activate")
    r.raise_for_status()
    sess[t] = c
for i in range(n):
    s = sess[T[i % len(T)]]
    c = httpx.Client(
        base_url=s.base_url,
        timeout=300,
        trust_env=False,
        cookies=dict(s.cookies.items()),
        headers={"X-CSRF-Token": s.headers.get("X-CSRF-Token", "")},
    )
    cl.append(c)
stop = threading.Event()
lat = []
health = []
err = []
events = []


def run(c, i):
    seq = POLL if mode == "polls" else POLL + RES
    k = i
    while not stop.is_set():
        p = seq[k % len(seq)]
        k += 1
        a = time.perf_counter()
        try:
            r = c.get(p)
        except Exception as e:
            err.append(repr(e)[:80])
            continue
        if r.status_code >= 400:
            err.append((p, r.status_code))
        lat.append(((time.perf_counter() - a) * 1000, p, a))


def hb():  # /api/health needs no DB or project: its latency is event-loop + threadpool delay
    c = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=300, trust_env=False)
    while not stop.is_set():
        a = time.perf_counter()
        c.get("/api/health")
        health.append((time.perf_counter() - a) * 1000)
        time.sleep(0.05)


th = [threading.Thread(target=run, args=(c, i)) for i, c in enumerate(cl)] + [
    threading.Thread(target=hb)
]
if solve:
    sc = login(port, data)
    j = sc.post("/api/simulation/queue", json={"project_id": solve})
    j.raise_for_status()
    jid = j.json()["id"]
    time.sleep(1)
t0 = time.perf_counter()
[t.start() for t in th]
if solve:
    J = wait_job(sc, jid)
    events = [J["status"], round(J["finished_at"] - J["started_at"], 1)]
else:
    time.sleep(secs)
stop.set()
el = time.perf_counter() - t0
[t.join() for t in th]


def pq(x, q):
    x = sorted(x)
    return round(x[min(len(x) - 1, int(q * len(x)))], 1) if x else None


L = [x[0] for x in lat]
by = {}
for ms, p, _ in lat:
    by.setdefault(p.rsplit("/api/", 1)[1], []).append(ms)
print(
    json.dumps(
        dict(
            label=label,
            clients=n,
            rps=round(len(L) / el, 1),
            n=len(L),
            p50=pq(L, 0.5),
            p95=pq(L, 0.95),
            max=pq(L, 1),
            health_p50=pq(health, 0.5),
            health_p95=pq(health, 0.95),
            health_max=pq(health, 1),
            errors=len(err),
            err=err[:2],
            solve=events,
            p95_by={k: pq(v, 0.95) for k, v in by.items()},
        )
    ),
    flush=True,
)
