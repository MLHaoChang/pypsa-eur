# ruff: noqa  (audit repro script, run by hand)
from h import *


def test_m(client):
    p = make(client, "eh_microgrid")["name"]
    print(">>", loc(client, p))
    s = study(client)
    r = s["report"]
    print(">> cost", r["cost_at_target_eur"])
    print(">> sizing", json.dumps(r["sections"]["sizing"]["payload"])[:1500])
    print(">>", client.get(f"/api/projects/{p}/flow").text[:300])
