# ruff: noqa  (audit repro script, run by hand)
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
import json
import zipfile

from common import *


def test_x(client, session_ctx):
    n = make(client, "eh_microgrid")
    solve(client)
    print(client.post(f"/api/projects/{n}", params={"force": True}).status_code)
    r = client.get("/api/grid-compliance/" + n)
    if r.status_code != 200:
        import main

        print(
            [x.path for x in main.app.routes if "complian" in getattr(x, "path", "")][
                :9
            ]
        )
        return
    j = r.json()
    print(json.dumps({k: v for k, v in j.items() if k != "deliverables"})[:1500])
    for d in j.get("deliverables", []):
        print("DELIV", json.dumps(d)[:420])
    for d in j.get("deliverables", []):
        c = d.get("code") or d.get("id")
        p = client.post(f"/api/grid-compliance/{n}/deliverables/{c}/pack", json={})
        print(
            "PACK",
            c,
            p.status_code,
            p.headers.get("content-type"),
            p.text[:250]
            if p.status_code != 200 or "json" in p.headers.get("content-type", "")
            else len(p.content),
        )
        if p.status_code == 200 and "zip" in p.headers.get("content-type", ""):
            z = zipfile.ZipFile(io.BytesIO(p.content))
            print(z.namelist())
