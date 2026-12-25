# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-60: how often one outage interrupts the load, against the most it may (`unseen_outage`).

Run from pypsa-gui/backend with PYTHONPATH=$PWD:

    python ../../.scratch/battery-turns/search.py example
    python ../../.scratch/battery-turns/search.py <seed> <seconds> held|one|mixed

`example`: 13 MW, a 5 MW connection, a 3 MW unit out, two batteries of 5 MW and 2,000 h, one with a control.
The others draw small sites and force every outage of each: no battery with a control, one battery with
one, several of which some have one. "above" must be 0 for a rule that keeps the batteries from taking
turns. The refusal (`refuse_unknown_order`) is switched off here, so that the rule itself is seen.
"""

import sys
import time
from itertools import combinations
import numpy as np
from dataclasses import replace
from tests.test_adequacy_outage_frequency import _unit, _inputs, _battery
from services.adequacy import mc, outage_frequency as of
from services.adequacy.unseen_outage import most_by_one_outage
from services.adequacy.battery_relief import ReliefControl
from services.adequacy.mc import StorageSpec

real = mc._sample_capacity
OUT = [()]


def forced(units, *a, **k):
    return real(
        [
            replace(u, capacity_mw=0.0, capacity_series=None) if i in OUT[0] else u
            for i, u in enumerate(units)
        ],
        *a,
        **k,
    )


mc._sample_capacity = forced


def count(x, out):
    OUT[0] = tuple(out)
    old = mc.run_up_plan
    mc.run_up_plan = lambda *a, **k: None
    try:
        return of.interruptions(x, draws=1)["by_period"]["ALL"][of.ALL_LOAD]["per_year"]
    finally:
        OUT[0] = ()
        mc.run_up_plan = old


def bound(x):
    return most_by_one_outage(x)["ALL"][of.ALL_LOAD]


mc.refuse_unknown_order = lambda inputs: None
if sys.argv[1] == "example":
    ctl = ReliefControl(("grid",), 1.0, 0.0)
    for step in (1.0, 2.0):
        h = int(168 / step)
        kw = {} if step == 1 else {"step_h": np.full(h, step)}
        st = [
            StorageSpec("b0", 5.0, 2000.0, 1.0, 1.0, control=ctl),
            StorageSpec("b1", 5.0, 2000.0, 1.0, 1.0),
        ]
        x = _inputs(
            [_unit("grid", 5.0), _unit("u", 3.0)],
            st,
            load=13.0,
            hours=h,
            weight=step * 8760 / 168,
            import_idx=(0,),
            **kw,
        )
        print(
            f"{step:g} h steps:",
            round(count(x, (1,)) * 7 / 365, 2),
            "interruptions in the week; the most one outage may give:",
            round(bound(x) * 7 / 365, 2),
        )
    sys.exit()
seed, secs, kind = int(sys.argv[1]), float(sys.argv[2]), sys.argv[3]
r = np.random.default_rng(seed)
t = time.time()
n = bad = 0
best = 0
H = 72
worst = []
while time.time() - t < secs:
    step = float(r.choice([1.0, 2.0]))
    h = int(H / step)
    g = int(12 / step)
    load = np.repeat(r.integers(2, 16, h // int(6 / step)), int(6 / step)).astype(float)
    us = [_unit("grid", float(r.integers(2, 9)))]
    for k in range(r.integers(1, 4)):
        kw = {}
        if r.random() < 0.4:
            kw["profile"] = np.resize(
                np.repeat(r.integers(0, 3, 6) / 2.0, int(6 / step)), h
            )
        us.append(_unit(f"u{k}", float(r.integers(2, 9)), **kw))
    nb = int(r.integers(1, 4)) if kind != "one" else 1
    ctl = ReliefControl(("grid",), 1.0, float(r.choice([0.0, 0.5])))
    st = [
        StorageSpec(
            f"b{j}",
            float(r.integers(1, 6)),
            float(r.integers(4, 60)),
            1.0,
            1.0,
            control=None
            if kind == "held"
            else ctl
            if kind == "one"
            else (ctl if r.random() < 0.5 else None),
        )
        for j in range(nb)
    ]
    kw = dict(import_idx=(0,))
    if r.random() < 0.3:
        kw["import_firm"] = (
            ("l2", np.resize(np.repeat(r.integers(0, 2, 6) * 1.0, int(6 / step)), h)),
        )
    if step != 1:
        kw["step_h"] = np.full(h, step)
    x = _inputs(us, st, load=load, hours=h, weight=step * 8760 / H, **kw)
    one = bound(x)
    for q in range(1, len(us) + 1):
        for g in combinations(range(len(us)), q):
            got = count(x, g)
            n += 1
            best = max(best, got / one)
            if got > one + 1e-6:
                bad += 1
                worst.append(
                    (
                        round(got / one, 2),
                        step,
                        g,
                        [(u.name, u.capacity_mw, u.profile is not None) for u in us],
                        [(s.p_nom_mw, s.control is not None) for s in st],
                        "import_firm" in kw,
                    )
                )
print(kind, n, "outages, above:", bad, "closest", round(best, 3))
for w in sorted(worst, reverse=True, key=lambda w: w[0])[:6]:
    print("  ", w)
