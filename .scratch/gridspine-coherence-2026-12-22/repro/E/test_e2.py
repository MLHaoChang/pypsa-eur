# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""E2: sequential MC run after a value edit (kept dispatch) or after a failed solve; then a good re-solve."""

import time, pandas as pd, pypsa
from common import *


def net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=100.0)
    for g in ("g1", "g2", "g3"):
        n.add(
            "Generator",
            g,
            bus="b",
            carrier="gas",
            p_nom=0,
            p_nom_extendable=True,
            p_nom_max=60,
            capital_cost=10 + len(g),
            marginal_cost=50,
            outage_rate_value=0.1,
            outage_rate_basis="EFORd",
            mttr_hours=24.0,
        )
    return n


def mc(client, tag):
    r = client.post("/api/results/mc", json={"draws": 32, "seed": 7, "cov_target": 1.0})
    if r.status_code == 422:
        r = client.post("/api/results/mc", json={})
    print(tag, "POST mc", r.status_code, r.text[:160] if r.status_code >= 300 else "")
    for _ in range(600):
        g = client.get("/api/results/mc")
        j = g.json()
        if j["status"] != "running":
            break
        time.sleep(0.1)
    res = j.get("result") or {}
    print(
        tag,
        "mc status",
        j["status"],
        "| edited_since_study:",
        j["edited_since_study"],
        "| keys",
        {k: res[k] for k in res if "lole" in k.lower()} or str(res)[:300],
        j.get("error"),
    )
    return j


def fleet(client):
    from services.pypsa_service import PyPSAService

    return client.get("/api/network/generators").json()


def pnom(client):
    g = client.get("/api/network/generators").json()
    g = g if isinstance(g, list) else g.get("items", g)
    return {x["name"]: x.get("p_nom_opt") for x in g}


def test_mc(client, install_network, tmp_projects_dir):
    install_network(net())
    save(client, "E2")
    solve(client, "A load 100")
    print("[p_nom_opt]", pnom(client))
    mc(client, "[A]")
    print(
        "[PUT]",
        client.put(
            "/api/network/loads/l", json={"name": "l", "bus": "b", "p_set": 170.0}
        ).status_code,
        opt_state(client, "E2"),
    )
    print(
        "[A] after edit edited_since:",
        client.get("/api/results/mc").json()["edited_since_study"],
    )
    mc(client, "[B kept]")
    print("[p_nom_opt]", pnom(client))
    solve(client, "C load 170")
    print("[p_nom_opt]", pnom(client), opt_state(client, "E2"))
    g = client.get("/api/results/mc")
    print(
        "[B] MC after re-solve with new capacities: HTTP",
        g.status_code,
        "edited_since_study:",
        g.json()["edited_since_study"],
    )
    mc(client, "[C truth]")
    print(
        "[PUT]",
        client.put(
            "/api/network/loads/l", json={"name": "l", "bus": "b", "p_set": 500.0}
        ).status_code,
    )
    solve(client, "D load 500 infeasible")
    print("[p_nom_opt]", pnom(client))
    mc(client, "[D after infeasible]")
