# ruff: noqa
"""--workers 2 checks. usage: multi.py PORT DATA. Fresh connection per request so the OS picks a worker."""

import sys, time, collections, json
from lib import *

port, data = sys.argv[1:]
c0 = login(port, data)
P = "p_eh_microgrid_staged"
ck = dict(c0.cookies.items())
H = {"X-CSRF-Token": c0.headers.get("X-CSRF-Token", "")}


def one(m, p, **k):
    with httpx.Client(
        base_url=c0.base_url, timeout=300, trust_env=False, cookies=ck, headers=H
    ) as c:
        r = c.request(m, p, **k)
        return r, next(
            (v for a, v in r.headers.items() if "replica" in a.lower()), None
        )


def spread(p, f, n=40):
    d = collections.defaultdict(collections.Counter)
    for _ in range(n):
        r, rep = one("GET", p)
        d[rep][str(f(r))[:90]] += 1
    return {k: dict(v) for k, v in d.items()}


print("activate", one("POST", f"/api/projects/{P}/activate")[0].status_code)
g = one("GET", "/api/network/generators")[0].json()
g = g if isinstance(g, list) else g.get("generators", g)
G = g[0]["name"]
print("gen", G, g[0]["marginal_cost"])
mc = lambda r: [
    x["marginal_cost"]
    for x in (r.json() if isinstance(r.json(), list) else r.json()["generators"])
    if x["name"] == G
][0]
print("before", spread("/api/network/generators", mc))
body = dict(g[0])
body["marginal_cost"] = 123.0
r, rep = one("PUT", f"/api/network/generators/{G}", json=body)
print("PUT", r.status_code, r.text[:200], "on", rep)
print("after edit", spread("/api/network/generators", mc))
r, rep = one("POST", "/api/simulation/queue", json={"project_id": "p_eh_datacenter"})
jid = r.json().get("id")
print("enqueue", r.status_code, "on", rep)
time.sleep(1)


def js(r):
    x = [j for j in r.json()["jobs"] if j["id"] == jid]
    return x[0]["status"] if x else "absent"


print("queue view during", spread("/api/simulation/queue", js, 20))
r2, rep2 = None, rep
for _ in range(30):
    r2, rep2 = one(
        "POST", "/api/simulation/queue", json={"project_id": "p_eh_datacenter"}
    )
    if rep2 != rep:
        break
print(
    "second enqueue on other worker",
    rep2 != rep,
    r2.status_code,
    {k: r2.json().get(k) for k in ("already_queued", "status")},
    "new job",
    r2.json().get("id") != jid,
)
time.sleep(25)
print(
    "final",
    [
        (j["status"], j["error"])
        for j in one("GET", "/api/simulation/queue")[0].json()["jobs"][-2:]
    ],
)
