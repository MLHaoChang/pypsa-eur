"""Reference apply on an electrolyser Link priced by stack parts."""

import pandas as pd
import pypsa
from services.asset_schema.derive import apply_parts
from services.asset_schema.schema import composite_parts


def test_parts(client, install_network, session_ctx):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "ac")
    n.add("Bus", "h2", carrier="hydrogen")
    n.add("Link", "ely", bus0="ac", bus1="h2", p_nom=5, efficiency=0.7)
    specs = composite_parts("Link")
    print([(p.column("overnight"), p.fields) for p in specs])
    install_network(n)
    ctx = session_ctx(client)
    n = ctx.network
    vals = {}
    for p, v in zip(specs, (400000, 600000)):
        vals[p.column("overnight")] = v
        for f, x in (("lifetime", 10.0), ("fom_share", 0.02)):
            if f in p.fields:
                vals[p.column(f)] = x
    apply_parts(n, "Link", "ely", vals, discount_rate=0.07)
    show = lambda: {
        k: v
        for k, v in ctx.network.links.loc["ely"].to_dict().items()
        if "cost" in k or "inv" in k or k in ("lifetime", "efficiency")
    }
    print("before", show())
    a = {
        "component_class": "Link",
        "name": "ely",
        "technology": "electrolysis-aec-100mw",
        "projection_year": 2030,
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
                (row.get("note") or "")[:250],
            )
        r = client.post(
            "/api/network/library_reference/apply",
            json={**a, "digest": d["card"]["digest"]},
        )
        print("apply", r.status_code, r.text[:1500])
        print("after", show())
