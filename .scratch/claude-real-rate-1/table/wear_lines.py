"""Issue 05: how well straight lines reproduce the finance step's yearly cell cost."""

r = 0.0490196
eol = 0.2
cal = 0.005
Nref = 6000
dref = 0.8
k = 1.5


def a(x):
    return r / (1 - (1 + r) ** (-1 / x))


def da(x):
    return (a(x * 1.0001) - a(x * 0.9999)) / (x * 0.0002)


xs = [1 / 25, 1 / 15, 1 / 10, 1 / 7, 1 / 5, 1 / 3]


def cut(x):
    return max(a(1 / 25), *(a(x0) + da(x0) * (x - x0) for x0 in xs))


print("life  annuity  lines  error%")
for L in (30, 25, 20, 17, 15, 12, 10, 8, 7, 6, 5, 4, 3):
    x = 1 / L
    t = max(a(1 / 25), a(x))
    print(L, round(t, 4), round(cut(x), 4), round(100 * (cut(x) / t - 1), 2))
print("depth: straight line at full depth against the curve, cycling part only")
for d in (1, 0.956, 0.8, 0.6, 0.5, 0.3, 0.2):
    print(d, "+%.0f%%" % (100 * ((1 / d) ** (k - 1) - 1)))


def dm(d):
    return (d / dref) ** k / Nref


for cyc in (100, 200, 300, 388, 500):
    f = cal + eol * cyc * dm(1.0)
    print("full cycles a year", cyc, "life", round(eol / f, 1))
