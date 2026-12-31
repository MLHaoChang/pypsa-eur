import collections
import sys

import openpyxl

f = sys.argv[1]
w = openpyxl.load_workbook(f, read_only=True)["CashflowLines"]
rows = list(w.iter_rows(values_only=True))
h = rows[0]
L = [dict(zip(h, r)) for r in rows[1:] if r[0] not in (None, "")]


def flow(L):
    d = collections.defaultdict(float)
    for l in L:
        d[int(l["year"])] += float(l["amount"])
    return [d.get(y, 0.0) for y in range(min(d), max(d) + 1)], min(d)


def npv(r, c):
    return sum(x / (1 + r) ** i for i, x in enumerate(c))


def irr(c):
    # every root on a grid, by bisection
    g = [-0.5 + i * 0.005 for i in range(300)]
    out = []
    for a, b in zip(g, g[1:]):
        if npv(a, c) * npv(b, c) < 0:
            for _ in range(80):
                m = (a + b) / 2
                if npv(a, c) * npv(m, c) <= 0:
                    b = m
                else:
                    a = m
            out.append(a)
    return out


print({k: len({l[k] for l in L}) for k in h})
print(
    collections.Counter((l["participant"], l["value_stream"], l["source"]) for l in L)
)
c, y0 = flow([l for l in L if l["participant"] == "ipp"])
pre = flow(
    [l for l in L if l["participant"] == "ipp" and "tax" not in str(l["value_stream"])]
)[0]
print("first", y0, "n", len(c))
print("NPV7", npv(0.07, c), "NPV7 end-yr", npv(0.07, c) / 1.07, "NPV9", npv(0.09, c))
print("IRR post", irr(c), "pre", irr(pre))
print([round(x) for x in c])
cum = 0
for i, x in enumerate(c):
    if cum < 0 <= cum + x:
        print("payback calendar year", y0 + i, "yrs from close", i - 0 + -cum / x)
    cum += x
