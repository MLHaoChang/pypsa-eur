# ruff: noqa
import json, sys, re, gzip, collections

js = open(sys.argv[1], encoding="utf-8").read()
m = json.load(open(sys.argv[1] + ".map"))
B = {
    c: i
    for i, c in enumerate(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    )
}
lines = js.split("\n")
size = collections.Counter()
si = 0
for ln, seg in enumerate(m["mappings"].split(";")):
    col = 0
    segs = []
    for s in seg.split(","):
        if not s:
            continue
        v = []
        sh = 0
        x = 0
        for ch in s:
            d = B[ch]
            x |= (d & 31) << sh
            if d & 32:
                sh += 5
            else:
                v.append(-(x >> 1) if x & 1 else x >> 1)
                x = 0
                sh = 0
        col += v[0]
        if len(v) > 1:
            si += v[1]
            segs.append((col, si))
        else:
            segs.append((col, None))
    L = lines[ln] if ln < len(lines) else ""
    for i, (c, src) in enumerate(segs):
        e = segs[i + 1][0] if i + 1 < len(segs) else len(L)
        size[m["sources"][src] if src is not None else "?"] += len(L[c:e].encode())
tot = sum(size.values())


def grp(p):
    if "node_modules/" in p:
        t = p.split("node_modules/")[-1].split("/")
        return "npm:" + ("/".join(t[:2]) if t[0][0] == "@" else t[0])
    q = re.sub(r"^(\.\./)+", "", p)
    t = q.split("/")
    return "app:" + "/".join(t[:3] if len(t) > 3 else t[:2])


g = collections.Counter()
for k, v in size.items():
    g[grp(k)] += v
print(sys.argv[1].split("/")[-1], "mapped bytes", tot)
for k, v in g.most_common(30):
    print(f"{v / 1024:8.0f}k {100 * v / tot:5.1f}% {k}")
a = collections.Counter()
for k, v in g.items():
    a[k.split(":")[0]] += v
print(a)
print("TOP FILES")
for k, v in size.most_common(20):
    print(f"{v / 1024:7.0f}k {re.sub(r'^(../)+', '', k)}")
