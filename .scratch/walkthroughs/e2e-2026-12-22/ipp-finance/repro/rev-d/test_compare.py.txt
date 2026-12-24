"""Compare: (1) another project's CAPEX uses the ACTIVE project's discount rate; (2) dispatch OPEX ignores an hourly price."""

import json
import time

import pandas as pd
import pypsa
from pypsa.costs import annuity


def solve(c):
    r = c.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    for _ in range(300):
        s = c.get("/api/simulation/status").json()
        if s["status"] not in ("running", "queued"):
            break
        time.sleep(0.1)
    assert s["status"] == "completed", (
        str(__import__("services.chat_tools", fromlist=["x"]).validate_network())[:1500]
        + json.dumps(s)[:1500]
    )
    return s


def net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8760, freq="h"))
    n.add("Bus", "b")
    n.buses["v_nom"] = 20.0
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add(
        "Generator",
        "wind",
        bus="b",
        carrier="wind",
        p_nom_extendable=True,
        p_nom_max=10.0,
        overnight_cost=1e6,
        lifetime=25,
        p_max_pu=pd.Series(0.5, n.snapshots),
    )
    n.add(
        "Generator",
        "grid",
        bus="b",
        carrier="grid",
        p_nom=10,
        marginal_cost=pd.Series(40.0, n.snapshots),
    )
    n.add("Carrier", ["wind", "grid"])
    return n


def test_dr(client, session_ctx, install_network, seeded_identity):
    out = {}
    for nm, dr in (("B", 0.10), ("A", 0.05)):
        install_network(net(), name=nm)
        r = client.post(f"/api/projects/{nm}", params={"force": True, "rebind": True})
        assert r.status_code == 200, r.text
        r = client.put("/api/simulation/solver_config", json={"discount_rate": dr})
        assert r.status_code == 200
        s = solve(client)
        r = client.post(f"/api/projects/{nm}", params={"force": True, "rebind": True})
        assert r.status_code == 200, r.text
        out[nm] = s["objective"]
    print(
        "active cfg",
        client.get("/api/simulation/solver_config").json()["discount_rate"],
    )
    for nm, dr in (("A", 0.05), ("B", 0.10)):
        s = client.get(f"/api/projects/{nm}/results-summary").json()
        w = s["capacity"]["capacity_mw_by_carrier"]["wind"]["total"]
        e = s["economics"]["by_carrier"]
        print(
            "CAP",
            s["capacity"]["capex_meur_by_carrier"],
            s["capacity"]["capacity_mw_by_carrier"],
        )
        print(
            nm,
            "solved objective M",
            out[nm] / 1e6,
            "compare capex wind",
            s["capacity"]["capex_meur_by_carrier"]["wind"]["total"],
            e["wind"]["capex_meur"]["total"],
            "LCOE",
            e["wind"]["lcoe_eur_per_mwh"]["total"],
            "right capex",
            w * 1e6 * annuity(dr, 25) / 1e6,
            "| dispatch opex",
            s["dispatch"]["opex_meur"]["total"],
            "economics grid opex",
            e["grid"]["opex_meur"]["total"],
        )
    from services import chat_tools as T
    from services.pypsa_service import PyPSAService as P

    tok = P._request_ctx.set(session_ctx(client))
    T.set_acting_user(seeded_identity["user_id"])
    r = T.compare_scenarios("A", "B")
    print({k: r[k] for k in ("a", "b", "delta_b_minus_a", "note")})
