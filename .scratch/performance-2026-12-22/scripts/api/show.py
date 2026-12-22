# ruff: noqa
import json, sys, collections

L = [json.loads(l) for l in open(sys.argv[1])]
last = {}
for x in L:
    last[x["path"]] = x
for p, x in last.items():
    if "login" in p or "activate" in p:
        continue
    k = collections.Counter()
    files = collections.Counter()
    hb = 0
    callers = collections.Counter()
    nc = 0
    for kind, key, n, cl in x["ev"]:
        k[kind] += 1
        if kind in ("open", "write"):
            files[key.split("/")[-1]] += 1
        elif kind == "hash":
            hb += n
            callers[
                (cl or "").split(" < ")[0]
                + "|"
                + (cl.split(" < ")[1] if " < " in (cl or "") else "")
            ] += 1
        else:
            nc += n
            callers[kind + " " + cl[:200]] += 1
    print(p, x["ms"], dict(k), "hashMB", round(hb / 1e6, 2), "nc_ms", round(nc))
    print("   files", files.most_common(6))
    print("   ", callers.most_common(4))
