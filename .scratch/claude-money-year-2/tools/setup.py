# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import json
import pathlib
import sys
import time

import httpx

W = "/tmp/claude-0/s/103869748011/scratchpad"
B = "http://127.0.0.1:8000"
s = httpx.Client(trust_env=False, timeout=120)
pw = open(W + "/home/data/PyPSA Studio/dev-admin-password").read().strip()


def ok(r):
    assert r.status_code < 300, (str(r.request.url), r.status_code, r.text[:500])
    return r.json() if r.content else None


ok(s.post(B + "/api/auth/login", json={"email": "admin@example.com", "password": pw}))
for k, v in list(s.cookies.items()):
    if "csrf" in k.lower():
        s.headers["X-CSRF-Token"] = v


def wait(u, f=lambda b: b.get("status")):
    while True:
        b = ok(s.get(B + u))
        if f(b) not in ("running", "queued"):
            return b
        time.sleep(0.5)


def create(name):
    if any(p["name"] == name for p in ok(s.get(B + "/api/projects/"))):
        ok(s.delete(B + f"/api/projects/{name}"))
    ok(s.post(B + "/api/projects/from_template/eh_ipp_hybrid", params={"name": name}))
    buses = [b["name"] for b in ok(s.get(B + "/api/network/buses"))]
    ok(
        s.patch(
            B + "/api/network/_bulk",
            json={
                "component_class": "Bus",
                "names": buses,
                "updates": {"x": 9.5, "y": 53.5},
            },
        )
    )
    save(name)


def save(name):
    ok(s.post(B + f"/api/projects/{name}", params={"force": True, "rebind": True}))


def solve(name):
    ok(s.post(B + "/api/simulation/run"))
    st = wait("/api/simulation/status")
    assert st["status"] == "completed", st
    save(name)


def case():
    r = s.post(B + "/api/results/investment_case", json={})
    b = wait("/api/results/investment_case") if r.status_code < 300 else r.text
    print(str(b)[:300])
    return b


def gbp(name):
    import netCDF4

    (p,) = [
        p
        for p in pathlib.Path(W + "/home/Documents").rglob("network.nc")
        if p.parent.name == name
    ]
    with netCDF4.Dataset(p, "a") as d:
        a = [x for x in d.ncattrs() if "meta" in x]
        print(a)
        m = json.loads(d.getncattr(a[0]))
        (f,) = [c["wind_farm"] for c in m["asset_params"].values() if "wind_farm" in c]
        print(json.dumps(f)[:600])
        for x in ("overnight_cost", "fom_cost"):
            if x in f:
                f[x]["currency"] = "GBP"
        d.setncattr(a[0], json.dumps(m))


G = "Plant with a GBP price"
A = "Wind and solar plant"
C = "/api/campus-electrical/" + A
step = sys.argv[1]
if step == "1":
    create(A)
    solve(A)
    case()
    save(A)
    create(G)
    gbp(G)
elif step == "1b":
    gbp(G)
elif step == "2":
    ok(s.get(B + "/api/projects/" + G))
    solve(G)
    case()
    save(G)
    ok(s.get(B + "/api/projects/" + A))
    ok(s.post(B + C + "/draft", json={"overwrite": True}))
    ok(s.post(B + C + "/run", json={}))
    wait(C, lambda b: (b.get("run_job") or {}).get("status"))
    case()
    save(A)
    r = ok(s.get(B + "/api/results/investment_case/report"))
    print(json.dumps(r["sections"]["project"]["payload"].get("money_conversion"))[:300])
