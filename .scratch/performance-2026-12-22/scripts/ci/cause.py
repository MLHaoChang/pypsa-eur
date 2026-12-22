# ruff: noqa
import json, re, statistics as st, collections
from datetime import datetime as D

p = lambda s: D.fromisoformat(s.replace("Z", "+00:00"))
o = json.load(open("jobs.json"))
rows = []
long = collections.Counter()
for r in o:
    for j in r["jobs"]:
        if "shard" not in j["name"] or j["conc"] not in ("success", "failure"):
            continue
        s = j["name"][-3]
        x = [x for x in j["steps"] if x[0] == "Run backend tests"][0]
        step = (p(x[2]) - p(x[1])).total_seconds()
        try:
            t = open(f"logs/{r['run']}-{s}.log", errors="ignore").read()
        except:
            continue
        m = re.findall(r"(?:passed|failed).* in ([\d.]+)s", t)
        if not m:
            continue
        mx = 0
        for l in t.splitlines():
            if len(l) > 5000:
                mx = max(mx, len(l))
                q = re.search(r"tests/\S+?\[", l)
                long[(q and q.group(0), len(l) // 1000)] += 1
        rows.append((r["run"], s, step, float(m[-1]), mx, r["conc"]))
json.dump(rows, open("rows.json", "w"))
A = [x for x in rows if x[4] > 900000]
B = [x for x in rows if x[4] <= 900000]
f = lambda R: (
    "n %d gap med %.0f p90 %.0f max %.0f"
    % (
        len(R),
        st.median(x[2] - x[3] for x in R),
        sorted(x[2] - x[3] for x in R)[int(0.9 * len(R))],
        max(x[2] - x[3] for x in R),
    )
)
print("with 1MB id", f(A))
print("without", f(B))
print("shards with", collections.Counter(x[1] for x in A))
C = [x for x in rows if 100000 < x[4] <= 900000]
print("200k only", f(C) if C else None)
for k, v in long.most_common(12):
    print(k, v)
runs = collections.defaultdict(list)
for x in rows:
    runs[x[0]].append(x)
full = [v for v in runs.values() if len(v) == 8]
before = [max(x[2] for x in v) / 60 for v in full]
after = [max(min(x[2], x[3] + 50) for x in v) / 60 for v in full]
crit = sum(max(v, key=lambda x: x[2])[4] > 900000 for v in full)
print(
    "runs",
    len(full),
    "slowest shard med before %.1f after %.1f" % (st.median(before), st.median(after)),
    "critical shard is the 1MB one in",
    crit,
)
print(
    "runner-min lost per run med %.1f"
    % st.median(sum(max(0, x[2] - x[3] - 50) for x in v) / 60 for v in full)
)
