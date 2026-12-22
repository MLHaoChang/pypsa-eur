# ruff: noqa: E402, E731, F403, F405, F811, F841
from api import *

g = open("rb/bus.csv").read()
br = open("rb/branch.csv", "rb").read()


def up(t, label, branch=None):
    f = [("bus", "bus.csv", t if isinstance(t, bytes) else t.encode())] + (
        [("branches", "br.csv", branch)] if branch else []
    )
    s, r = call("POST", "/gridspine/audit39/readback/19", files=f)
    print(label, s, str(r)[:420])
    s, r = call("GET", "/gridspine/audit39/figures/19/vm")
    print("   figure", s, str(r)[:160])


up(g, "39-1 rows")
up(g, "with branch", br)
full = (
    "bus_name,vm_pu,va_degree\n"
    + open("b19/bundle_h19/lf_bus.csv").read().split("\n", 1)[1]
)
up(full, "exact copy")
L = full.split("\n")
x = L[:]
a = x[5].split(",")
a[1] = ""
x[5] = ",".join(a)
up("\n".join(x), "blank vm")
x = L[:]
a = x[5].split(",")
a[1] = "----"
x[5] = ",".join(a)
up("\n".join(x), "dashes")
up("\n".join(L[:5] + [L[4]] + L[5:]), "dup")
up(full.encode("utf-16"), "utf16")
up(b"", "empty")
up(full, "restore exact")
