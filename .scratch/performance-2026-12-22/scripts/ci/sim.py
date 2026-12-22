# ruff: noqa
# simulate: current count packing vs duration packing (trained on other runs), 2 workers per shard, xdist loadfile order
import glob, re, json, statistics as st, xml.etree.ElementTree as E, sys
from collections import defaultdict

sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend/tests")
F = defaultdict(lambda: defaultdict(float))
N = defaultdict(lambda: defaultdict(int))
O = defaultdict(list)
for p in sorted(glob.glob("art/*/junit.xml")):
    run, sh = p.split("/")[1].split("-")
    for c in E.parse(p).getroot().iter("testcase"):
        cn = c.get("classname")
        m = re.match(r"tests\.((?:[a-z_0-9]+\.)*?test_\w+)", cn)
        f = m.group(1) if m else cn
        F[run][f] += float(c.get("time"))
        N[run][f] += 1


def pack(w, k):
    L = [0] * k
    S = [[] for _ in L]
    for f, x in sorted(w.items(), key=lambda x: (-x[1], x[0])):
        i = min(range(k), key=lambda i: (L[i], i))
        L[i] += x
        S[i].append(f)
    return S


def wall(fs, t, w, key):
    L = [0] * w
    for f in sorted(fs, key=key):
        i = L.index(min(L))
        L[i] += t[f]
    return max(L) / 60


for r in F:
    t = F[r]
    n = N[r]
    tr = {f: st.median([F[q][f] for q in F if q != r and f in F[q]] or [1]) for f in t}
    a = [wall(s, t, 2, lambda f: f) for s in pack(n, 8)]
    b = [wall(s, t, 2, lambda f: -tr[f]) for s in pack(tr, 8)]
    print(
        r,
        "count: max %.0f mean %.0f" % (max(a), st.mean(a)),
        "| duration: max %.0f mean %.0f" % (max(b), st.mean(b)),
        "| ideal %.0f" % (sum(t.values()) / 16 / 60),
    )
