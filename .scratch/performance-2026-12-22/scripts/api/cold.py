# ruff: noqa
"""Event-loop stall on cold hydrate. usage: cold.py PORT DATA PROJECT (server freshly booted, session pointer already set)."""

import sys, threading, time
from lib import *

port, data, p = sys.argv[1:]
c = login(port, data)
h = []
stop = [0]


def hb():
    k = httpx.Client(base_url=c.base_url, timeout=300, trust_env=False)
    while not stop[0]:
        a = time.perf_counter()
        k.get("/api/health")
        h.append((a, (time.perf_counter() - a) * 1000))
        time.sleep(0.01)


def phase(lbl, f):
    n = len(h)
    a = time.perf_counter()
    r = f()
    el = (time.perf_counter() - a) * 1000
    time.sleep(0.3)
    w = [x[1] for x in h[n:]]
    print(
        lbl,
        r.status_code,
        "took",
        round(el),
        "ms; /api/health max",
        round(max(w)),
        "ms",
        flush=True,
    )


t = threading.Thread(target=hb)
t.start()
time.sleep(1)
if "session" in sys.argv:
    pass
phase("activate cold (threadpool)", lambda: c.post(f"/api/projects/{p}/activate"))
phase("GET meta warm", lambda: c.get("/api/network/meta"))
stop[0] = 1
t.join()
import json

(S / "out/cookie.json").write_text(
    json.dumps({"c": dict(c.cookies.items()), "h": c.headers.get("X-CSRF-Token", "")})
)
