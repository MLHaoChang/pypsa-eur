# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Issue 28 prototype, not product code. Run from pypsa-gui/backend with PYTHONPATH=.:<this folder>.
import logging
import random
import signal
import time
import tracemalloc
import warnings

from exact import old_orders, orders
from project_templates import eh_templates as T
from services.adequacy import fmeca, rbd
from services.adequacy.rbd import Component, KofN, Parallel, Series

warnings.filterwarnings("ignore")
logging.disable(50)


class TO(Exception):
    pass


def alarm(*_):
    raise TO()


signal.signal(signal.SIGALRM, alarm)


def run(f, limit=120):
    t = time.perf_counter()
    signal.alarm(limit)
    try:
        r = f()
    except TO:
        r = None
    signal.alarm(0)
    dt = time.perf_counter() - t
    return r, dt


def mem(f, limit=300):
    tracemalloc.start()
    signal.alarm(limit)
    try:
        f()
    except TO:
        pass
    signal.alarm(0)
    p = tracemalloc.get_traced_memory()[1] / 1e6
    tracemalloc.stop()
    return p


def line(label, root, sh=None, table=False, old=True):
    N = len(rbd.components(root))
    new, tn = run(lambda: orders(root, sh))
    mn = mem(lambda: orders(root, sh))
    s = f"{label:44} units {N:4} exact {'>limit' if new is None else f'{tn:7.3f}'} s {mn:7.1f} MB"
    if old:
        o, to = run(lambda: old_orders(root, sh), 60)
        s += f" | now {to:7.3f} s" + ("" if o else " (stopped)")
        if o:
            s += f" capped {bool(o[1].capped)} same {o[0] == new}"
    if table:
        _, tt = run(
            lambda: fmeca.fmeca_table(root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
        )
        s += f" | whole table {tt:.2f} s"
    print(s, flush=True)


for tid, build in sorted(T.BUILDERS.items()):
    try:
        n = build()
    except Exception as e:
        print(tid, "build", repr(e)[:80])
        continue
    ps = list(n.investment_periods) if len(n.investment_periods) else [None]
    for p in ps:
        try:
            m = rbd.template_rbd(n, period=p)
        except Exception as e:
            print(f"{tid} {p}: no diagram: {str(e)[:90]}")
            continue
        line(f"{tid} {p or ''}", m.root, table=True)
        free = [c.name for c in rbd.components(m.root) if c.name in n.generators.index][
            :4
        ]
        if len(free) > 1:
            line(
                f"  with {len(free)} generators in one group",
                m.root,
                {x: ("S",) for x in free},
            )


def c(i, cap=1.0):
    return Component(f"u{i}", 0.01, 24.0, capacity_mw=cap)


R = random.Random(1)
line("58-of-60", KofN("b", tuple(c(i) for i in range(60)), k=58))
line("298-of-300", KofN("b", tuple(c(i) for i in range(300)), k=298))
line(
    "3 parallel strings of 40",
    Parallel(
        "p",
        tuple(
            Series(f"s{j}", tuple(c(f"{j}_{i}") for i in range(40))) for j in range(3)
        ),
    ),
)
line("47-of-49", KofN("b", tuple(c(i) for i in range(49)), k=47))
for nn in (60, 120, 300):
    u = tuple(c(i, round(R.uniform(1, 20), 3)) for i in range(nn))
    tot = sum(x.capacity_mw for x in u)
    line(
        f"{nn} units, all of different size",
        KofN("b", u, threshold_mw=tot - 35),
        old=False,
    )
u = tuple(c(i, float(R.choice([2, 5, 10, 20]))) for i in range(300))
line(
    "300 units, 4 sizes",
    KofN("b", u, threshold_mw=sum(x.capacity_mw for x in u) - 35),
    old=False,
)
line(
    "300 units, 4 sizes, 8 groups",
    KofN("b", u, threshold_mw=sum(x.capacity_mw for x in u) - 35),
    {f"u{i}": (f"S{i % 8}",) for i in range(40)},
    old=False,
)
