# ruff: noqa
"""After a restart: first request of an existing session hydrates inside the async middleware."""

import sys, json, time, threading
from lib import *

port = sys.argv[1]
k = json.loads((S / "out/cookie.json").read_text())
c = httpx.Client(
    base_url=f"http://127.0.0.1:{port}", timeout=300, trust_env=False, cookies=k["c"]
)
h = []
stop = [0]


def hb():
    q = httpx.Client(base_url=c.base_url, timeout=300, trust_env=False)
    while not stop[0]:
        a = time.perf_counter()
        q.get("/api/health")
        h.append((time.perf_counter() - a) * 1000)
        time.sleep(0.01)


t = threading.Thread(target=hb)
t.start()
time.sleep(1)
n = len(h)
a = time.perf_counter()
r = c.get("/api/network/meta")
el = (time.perf_counter() - a) * 1000
time.sleep(0.3)
stop[0] = 1
t.join()
print(
    "first GET after restart",
    r.status_code,
    r.json().get("snapshot_count"),
    round(el),
    "ms; /api/health max",
    round(max(h[n:])),
    "ms, warm max before",
    round(max(h[:n])),
)
