# ruff: noqa  (audit repro script, run by hand)
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
import json

from common import *


def test_x(client, session_ctx, bound_ctx, monkeypatch):
    make(client, "eh_microgrid_staged")
    solve(client)
    for u in ("statistics", "dispatch_digest", "prices"):
        r = client.get("/api/results/" + u)
        print(u, r.status_code, r.text[:700])
    with bound_ctx(client) as ctx:
        import pathlib

        from services.reports import network_chapters as nc

        s = nc.read_sources(pathlib.Path(str(ctx.storage_dir)))
        print("CURRENT", s["current"], "FAILED", s["failed"])
        for k, v in s["reads"].items():
            print("READ", k, json.dumps(v, default=str)[:900])
        for k, (p, why) in nc.payloads(s).items():
            print("CHAPTER", k, "ok" if p else why)
    for q in (None,):
        r = client.get("/api/results/displayed/loadshape", params={"period": 2027})
        j = r.json()
        print("LS", r.status_code, json.dumps(j)[:200])

        def f(o, p=""):
            if isinstance(o, dict):
                for k, v in o.items():
                    if k == "annual":
                        print("ANNUAL", json.dumps(v)[:900])
                    else:
                        f(v, p + "/" + k)

        f(j)
    r = client.get("/api/results/displayed/overview")
    print("OV", r.status_code, r.text[:300])
    r = client.get("/api/results/displayed/curtailment")
    print("CU", r.status_code, r.text[:300])
    r = client.get("/api/results/multi_period_overview")
    print(r.status_code)
