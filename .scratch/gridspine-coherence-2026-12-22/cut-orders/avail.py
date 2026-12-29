# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Issue 28 prototype, not product code. Run from pypsa-gui/backend with PYTHONPATH=.:<this folder>.
"""Time of the whole table with the cut search taken out: what the availability figures cost."""

import random
import signal
import time

from services.adequacy import fmeca
from services.adequacy.rbd import Component, KofN, Parallel, Series

R = random.Random(1)


def stop(*_):
    raise TimeoutError


def no_walk(*_):
    return [], fmeca._Truncation()


signal.signal(signal.SIGALRM, stop)
fmeca._walk = no_walk


def c(i, cap=1.0):
    return Component(f"u{i}", 0.01, 24.0, capacity_mw=cap)


def go(label, block):
    start, note = time.perf_counter(), ""
    signal.alarm(60)
    try:
        fmeca.fmeca_table(block, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    except TimeoutError:
        note = "stopped"
    signal.alarm(0)
    print(label, f"{time.perf_counter() - start:.2f} s", note, flush=True)


def pool(sizes):
    return KofN(
        "b", tuple(c(i, s) for i, s in enumerate(sizes)), threshold_mw=sum(sizes) - 35
    )


go("58-of-60", KofN("b", tuple(c(i) for i in range(60)), k=58))
go("298-of-300", KofN("b", tuple(c(i) for i in range(300)), k=298))
strings = (Series(f"s{j}", tuple(c(f"{j}_{i}") for i in range(40))) for j in range(3))
go("3 parallel strings of 40", Parallel("p", tuple(strings)))
for n in (12, 16, 20, 60):
    go(f"{n} different sizes", pool([round(R.uniform(1, 20), 3) for _ in range(n)]))
go("300 units, 4 sizes", pool([float(R.choice([2, 5, 10, 20])) for _ in range(300)]))
