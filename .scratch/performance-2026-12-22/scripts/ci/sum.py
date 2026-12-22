# ruff: noqa
import json, sys, statistics as st, re
from datetime import datetime as D
from collections import defaultdict

p = lambda s: D.fromisoformat(s.replace("Z", "+00:00"))
o = json.load(open(sys.argv[1] + "/jobs.json"))
d = defaultdict(list)
q = defaultdict(list)
steps = defaultdict(list)
bal = []
for r in o:
    sh = []
    for j in r["jobs"]:
        if j["conc"] not in ("success", "failure") or not j["start"]:
            continue
        m = (p(j["end"]) - p(j["start"])).total_seconds() / 60
        n = j["name"]
        d[(r["event"], n)].append(m)
        q[r["event"]].append((p(j["start"]) - p(j["created"])).total_seconds() / 60)
        if "shard" in n:
            sh.append((n[-3], m, j["conc"]))
        for s, a, b in j["steps"]:
            if a and b:
                k = "GUI backend shard" if "shard" in n else n
                steps[(k, s)].append((p(b) - p(a)).total_seconds() / 60)
    if len(sh) == 8:
        bal.append(
            (
                r["created"],
                r["run"],
                r["event"],
                [round(x[1]) for x in sorted(sh)],
                [x[2][0] for x in sorted(sh)],
            )
        )
for k, v in sorted(d.items()):
    print(k, len(v), "med %.1f max %.1f" % (st.median(v), max(v)))
print("queue")
for k, v in q.items():
    v.sort()
    print(
        k,
        len(v),
        "med %.1f p90 %.1f max %.1f" % (st.median(v), v[int(0.9 * len(v))], v[-1]),
    )
print("steps>=0.5min")
for k, v in sorted(steps.items()):
    if st.median(v) >= 0.5:
        print(k, len(v), "med %.1f max %.1f" % (st.median(v), max(v)))
for b in bal[:25]:
    print(b)
A = [b[3] for b in bal]
print(
    len(A),
    "max med",
    st.median(max(a) for a in A),
    "mean med",
    st.median(sum(a) / 8 for a in A),
)
