# ruff: noqa
# post-pytest idle for every shard job via log timestamps
import json, subprocess, re, sys
from datetime import datetime as D
from concurrent.futures import ThreadPoolExecutor

o = json.load(open("jobs.json"))
J = [
    (r["run"], j)
    for r in o
    for j in r["jobs"]
    if "shard" in j["name"] and j["conc"] in ("success", "failure")
]
import os

os.makedirs("logs", exist_ok=True)


def f(a):
    r, j = a
    p = f"logs/{r}-{j['name'][-3]}.log"
    if not os.path.exists(p):
        b = subprocess.run(
            ["gh", "api", f"repos/MLHaoChang/pypsa-eur/actions/jobs/{j['id']}/logs"],
            capture_output=True,
        ).stdout
        open(p, "wb").write(b)
    L = open(p, errors="ignore").read().splitlines()
    i = [
        k for k, l in enumerate(L) if re.search(r"=+ .*(passed|failed).* in [\d.]+s", l)
    ]
    if not i or i[-1] + 1 >= len(L):
        return None
    t = lambda l: D.fromisoformat(l[:26].rstrip("Z") + "+00:00")
    k = i[-1]
    try:
        return (
            r,
            j["name"][-3],
            (t(L[k + 1]) - t(L[k])).total_seconds(),
            L[k + 1][29:150],
        )
    except Exception as e:
        return (r, j["name"][-3], -1, str(e))


with ThreadPoolExecutor(8) as p:
    R = [x for x in p.map(f, J) if x]
json.dump(R, open("gaps.json", "w"))
from collections import defaultdict

d = defaultdict(list)
for x in R:
    d[x[1]].append(x[2])
print(len(R))
for s, v in sorted(d.items()):
    print(
        s,
        len(v),
        "n>60s:",
        sum(a > 60 for a in v),
        sorted(round(a) for a in v if a > 60),
    )
print([x for x in R if x[2] > 60][:4])
