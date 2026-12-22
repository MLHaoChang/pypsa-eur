# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""E7: GET /api/results/scuc after a value edit keeps the day-ahead record: any out-of-date label?"""

from common import *


def test_scuc(client, install_network, tmp_projects_dir):
    import pandas as pd, pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=100.0)
    n.add("Generator", "g", bus="b", carrier="gas", p_nom=200, marginal_cost=10)
    install_network(n)
    save(client, "E7")
    solve(client, "A")
    from services.pypsa_service import PyPSAService

    live = PyPSAService.get_active_context().network
    live.meta["scuc"] = {"_probe": True}
    a = client.get("/api/results/scuc")
    r = client.put(
        "/api/network/loads/l", json={"name": "l", "bus": "b", "p_set": 150.0}
    )
    b = client.get("/api/results/scuc")
    print(
        "[scuc]",
        a.status_code,
        a.text[:200],
        "| edit",
        r.status_code,
        opt_state(client, "E7"),
        "|",
        b.status_code,
        "same body:",
        a.text == b.text,
        "X-Results-State:",
        b.headers.get("X-Results-State"),
        "| generators:",
        client.get("/api/results/generators").headers.get("X-Results-State"),
    )
