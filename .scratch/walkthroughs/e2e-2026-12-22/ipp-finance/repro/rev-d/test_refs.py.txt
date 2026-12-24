"""Library reference apply: GBP case, parts-priced electrolyser, hand typed."""

import pandas as pd
import pypsa
from services.library import reference_catalogue as C


def test_list():
    for r in C.list_references():
        print(
            r.technology,
            r.projection_year,
            r.capacity_basis_code,
            r.currency,
            r.currency_year,
        )


def net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "ac")
    n.add("Bus", "h2", carrier="hydrogen")
    n.add(
        "Generator",
        "wind",
        bus="ac",
        carrier="wind",
        p_nom=10,
        overnight_cost=1.1e6,
        lifetime=25,
    )
    n.add("Link", "ely", bus0="ac", bus1="h2", p_nom=5, efficiency=0.7)
    return n


def err(r):
    return r.status_code, r.text[:600]


def test_gbp(client, install_network, session_ctx):
    install_network(net())
    ctx = session_ctx(client)
    base = client.get("/api/simulation/finance").json()
    fin = {"currency": "GBP", "currency_year": 2030, "financial_close": "2028-01-01"}
    r = client.put(
        "/api/simulation/finance",
        json={"finance": fin},
        headers={"If-Match": base["digest"]},
    )
    print("fin", err(r))
    print(
        ctx.solver_state["solver_config"].finance
        and ctx.solver_state["solver_config"].finance["currency"]
    )
    a = {
        "component_class": "Generator",
        "name": "wind",
        "technology": "wind-onshore",
        "projection_year": 2030,
        "confirm": ["money_year"],
    }
    ts = [x for x in C.list_references() if "wind" in x.technology]
    a["technology"] = ts[0].technology
    a["projection_year"] = ts[0].projection_year
    p = client.post("/api/library_reference/preview", json=a)
    print("prev", p.status_code, str(p.json())[:200])
    d = p.json()
    if d.get("card"):
        for row in d["card"]["rows"]:
            print(
                row["field"], row["old"], row["new"], row.get("unit"), row.get("note")
            )
        r = client.post(
            "/api/network/library_reference/apply",
            json={**a, "digest": d["card"]["digest"]},
        )
        print("apply", err(r))
        print(ctx.network.generators.loc["wind", ["overnight_cost", "fom_cost"]])
    # control: an EUR tariff on the same GBP project


def test_parts(client, install_network, session_ctx):
    install_network(net())
    ctx = session_ctx(client)
    r = client.put(
        "/api/network/links/ely",
        json={
            "name": "ely",
            "bus0": "ac",
            "bus1": "h2",
            "inv_stack_overnight": 300000,
            "inv_stack_lifetime": 9,
            "inv_stack_fom_share": 0.03,
            "inv_bop_overnight": 500000,
            "inv_bop_lifetime": 25,
            "inv_bop_fom_share": 0.03,
        },
    )
    print(err(r))
    print(ctx.network.links.loc["ely"].to_dict())
    ts = [x for x in C.list_references() if "electrolysis" in x.technology][0]
    a = {
        "component_class": "Link",
        "name": "ely",
        "technology": ts.technology,
        "projection_year": ts.projection_year,
        "confirm": ["money_year"],
    }
    p = client.post("/api/library_reference/preview", json=a)
    print("prev", p.status_code, p.text[:300])
    d = p.json()
    if d.get("card"):
        for row in d["card"]["rows"]:
            print(
                row["field"],
                row["old"],
                row["new"],
                row.get("unit"),
                (row.get("note") or "")[:200],
            )
        r = client.post(
            "/api/network/library_reference/apply",
            json={**a, "digest": d["card"]["digest"]},
        )
        print("apply", err(r))
        print(
            {
                k: v
                for k, v in ctx.network.links.loc["ely"].to_dict().items()
                if "cost" in k or "inv" in k or k in ("lifetime", "efficiency")
            }
        )
