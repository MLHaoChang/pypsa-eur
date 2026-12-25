# ruff: noqa  (audit repro script, run by hand)
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
import json
import time
import zipfile

from common import *


def test_x(client, session_ctx):
    tid = os.environ.get("TID", "eh_microgrid")
    name = make(client, tid)
    solve(client)
    r = client.post(f"/api/projects/{name}", params={"force": True})
    print("save", r.status_code, r.text[:200])
    r = client.post("/api/results/investment_case", json={})
    print("ic", r.status_code, r.text[:500])
    for _ in range(90):
        s = client.get("/api/results/investment_case")
        if s.status_code != 200 or s.json().get("status") != "running":
            break
        time.sleep(1)
    print("ic state", s.status_code, s.text[:800])
    r = client.post(
        f"/api/projects/{name}/reports", json={"mode": "evidence_only", "title": "T"}
    )
    print("report", r.status_code, r.text[:200])
    rid = r.json().get("report_id")
    doc = r.json().get("document")
    (OUT / f"{tid}_report.json").write_text(json.dumps(doc, indent=1))
    e = client.post(
        f"/api/projects/{name}/reports/{rid}/export", json={"format": "docx"}
    )
    print("export fresh", e.status_code, e.text[:200])
    x = client.get("/api/results/investment_case/export.xlsx")
    (OUT / f"{tid}_ic.xlsx").write_bytes(x.content)
    r = client.get("/api/results/workbook.xlsx", params={"all": "true"})
    print("wb", r.status_code)
    (OUT / f"{tid}_wbic.xlsx").write_bytes(r.content)
    # edit
    g = client.get("/api/network/generators").json()
    rows = g if isinstance(g, list) else g.get("items") or g.get("data")
    d = rows[0]
    r = client.put(
        "/api/network/generators/" + d["name"], json={**d, "marginal_cost": 901.0}
    )
    print("edit", r.status_code, r.text[:200])
    s = client.get("/api/results/investment_case")
    print("ic after edit", s.text[-500:])
    x2 = client.get("/api/results/investment_case/export.xlsx")
    (OUT / f"{tid}_ic_stale.xlsx").write_bytes(x2.content)
    from openpyxl import load_workbook

    def cells(b):
        return {
            (w.title, c.coordinate): c.value
            for w in load_workbook(io.BytesIO(b))
            for row in w
            for c in row
            if c.value is not None
        }

    a, b = cells(x.content), cells(x2.content)
    print(
        "IC EXPORT DIFF fresh vs after edit:",
        {k: (a.get(k), b.get(k)) for k in set(a) | set(b) if a.get(k) != b.get(k)},
    )
    print(
        "STALE WORD IN FILE:",
        [
            v
            for v in b.values()
            if isinstance(v, str)
            and any(w in v.lower() for w in ("stale", "out of date", "earlier run"))
        ],
    )
    e = client.post(
        f"/api/projects/{name}/reports/{rid}/export", json={"format": "docx"}
    )
    print("report export after edit", e.status_code, e.text[:300])
    for st in ("false", "true"):
        r = client.get(
            "/api/results/workbook.xlsx", params={"all": "true", "stored": st}
        )
        print(
            "wb after edit stored=",
            st,
            r.status_code,
            r.text[:300] if r.status_code != 200 else len(r.content),
        )
    r = client.get("/api/io/export/csv")
    z = zipfile.ZipFile(io.BytesIO(r.content))
    print("csv", r.status_code, z.namelist())
    print(z.read("generators.csv").decode()[:900])
    m = client.get("/api/io/export/matpower")
    print(m.text)
    s = client.post(f"/api/projects/{name}", params={"force": True})
    print("save", s.status_code)
    e = client.post(
        f"/api/projects/{name}/reports/{rid}/export", json={"format": "docx"}
    )
    print("report export after edit+save", e.status_code, e.text[:300])
