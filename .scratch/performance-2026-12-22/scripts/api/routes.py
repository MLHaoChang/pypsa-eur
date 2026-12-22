# ruff: noqa
"""Time UI GET routes. usage: routes.py PORT DATA REPEATS OUT tpl..."""

import sys, time, json, gzip, statistics as st, re
from lib import *

port, data, rep, out, *tpls = sys.argv[1:]
rep = int(rep)
c = login(port, data)
paths = [p for p, o in c.get("/openapi.json").json()["paths"].items() if "get" in o]
SKIP = re.compile(
    r"log_stream|/admin|/mcp$|/geocode$|/account|osm_suggestions|/unclaimed|/legacy|memory/dream|import-tree"
)
DL = re.compile(
    r"export|xlsx|docx|\.csv|bundle$|/workbook$|template$|results_bundle|\.html"
)
EXTRA = [
    "/api/network/timeseries/generators/p",
    "/api/network/timeseries/loads/p_set",
    "/api/projects/{name}/sites/x/scene",
]
rows = []
for t in tpls:
    name = t if t.startswith("x_") else "p_" + t
    r = c.post(f"/api/projects/{name}/activate")
    r.raise_for_status()
    for p in paths + EXTRA[:2]:
        if SKIP.search(p):
            continue
        if p == "/api/projects/{name}":
            continue  # legacy load; UI open = activate; timed apart
        q = (
            p.replace("{name}", name)
            .replace("{project_id}", name)
            .replace("{component}", "Generator")
            .replace("{component_class}", "generators")
        )
        if "{" in q:
            continue
        ts = []
        for i in range(rep):
            a = time.perf_counter()
            r = c.get(q, headers={"accept-encoding": "gzip"})
            ts.append((time.perf_counter() - a) * 1000)
            if r.status_code >= 500 or ts[-1] > 8000:
                break
        if max(ts) > 1000:
            print(name, q, [round(x) for x in ts], r.status_code, flush=True)
        rows.append(
            dict(
                project=name,
                route=p,
                status=r.status_code,
                ms=round(st.median(ts), 1),
                first=round(ts[0], 1),
                max=round(max(ts), 1),
                bytes=len(r.content),
                gz=len(gzip.compress(r.content, 6)),
                enc=r.headers.get("content-encoding"),
                dl=bool(DL.search(p)),
            )
        )
json.dump(rows, open(out, "w"), indent=0)
rows.sort(key=lambda r: -r["ms"])
for d in (False, True):
    print("== downloads" if d else "== reads")
    for r in [x for x in rows if x["dl"] == d][: 45 if not d else 12]:
        print(
            f"{r['ms']:8.1f} first {r['first']:8.1f} {r['status']} {r['bytes']:9d} gz {r['gz']:8d} {r['enc']} {r['project']} {r['route']}"
        )
from collections import Counter

print(
    len(rows),
    Counter(r["status"] for r in rows),
    "5xx:",
    [r["route"] for r in rows if r["status"] >= 500],
)
