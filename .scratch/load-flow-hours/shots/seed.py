# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
import sys
import time

import httpx
import pandas as pd
import pypsa

D = sys.argv[1]
c = httpx.Client(base_url="http://127.0.0.1:8000", timeout=300, trust_env=False)
c.post(
    "/api/auth/login",
    json={
        "email": "admin@example.com",
        "password": open(D + "/app/app/dev-admin-password").read().strip(),
    },
).raise_for_status()
c.headers["X-CSRF-Token"] = c.cookies.get("pypsa_gui_csrf") or ""


def net(p, ward=True, cap=112):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(p), freq="h"))
    n.add("Carrier", ["AC", "gas"], co2_emissions=[0, 0.2])
    n.add(
        "Bus",
        ["Town", "Plant"],
        v_nom=110.0,
        carrier="AC",
        x=[10.0, 10.4],
        y=[50.0, 50.2],
    )
    n.add(
        "Generator",
        "Gas plant",
        bus="Plant",
        carrier="gas",
        p_nom=cap,
        marginal_cost=40,
        control="Slack",
    )
    n.add("Line", "Overhead line", bus0="Plant", bus1="Town", r=6.0, x=40.0, s_nom=500)
    n.add("Load", "Town load", bus="Town", p_set=p, q_set=20.0)
    if ward:
        n.add("Bus", "Hospital", v_nom=20.0, carrier="AC", x=10.1, y=50.1)
        n.add("Link", "Converter", bus0="Plant", bus1="Hospital", p_nom=5)
        n.add("Load", "Ward", bus="Hospital", p_set=2.0)
    return n


def wait():
    while c.get("/api/simulation/status").json().get("running"):
        time.sleep(0.5)
    s = c.get("/api/simulation/status").json()
    return s["status"], s["condition"]


for name, p, cap in (
    ("Partly solved", [60, 60, 60, 120] * 6, 300),
    ("Not solved", [150] * 4, 300),
    ("Above limit", [60, 60, 97, 60], 100),
    ("Failed flow", [60] * 4, 300),
):
    f = f"{D}/{name}.nc"
    net(p, cap=cap).export_to_netcdf(f)
    r = c.post("/api/io/import/netcdf", files={"file": open(f, "rb")})
    print(r.status_code, r.text[:200])
    r = c.post(f"/api/projects/{name}")
    print("save", r.status_code, r.text[:150])
    r = c.post("/api/simulation/run")
    print(r.status_code, r.text[:200])
    print(wait())
    open(D + "/fail", "w").close() if name == "Failed flow" else None
    r = c.post("/api/simulation/run_ac_pf")
    print(r.status_code, r.text[:200])
    print(wait())
    print(c.get("/api/results/ac_pf/status").text[:300])
    r = c.post(f"/api/projects/{name}")
    print(r.status_code, r.text[:200])
