# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-60: how often one outage interrupts the load, against the most it may (`unseen_outage`).

Run from pypsa-gui/backend with PYTHONPATH=$PWD:

    python ../../.scratch/battery-turns/search.py example
    python ../../.scratch/battery-turns/search.py <seed> <seconds> none|held|one|mixed [plants] [run-up]

`example`: 13 MW, a 5 MW connection, a 3 MW unit out, two batteries of 5 MW and 2,000 h, one with a control.
The others draw small sites and force every outage of each: no battery, none with a control, one battery with
one, several of which some have one. `plants`: units can be plants of several units, which are partly
out too. `run-up`: with the hours before the week, as the count has them. "above" must be 0 for a rule that keeps the batteries from taking
turns. The refusal (`refuse_unknown_order`) is switched off here, so that the rule itself is seen.
"""

import sys
import time
from itertools import combinations, product
import numpy as np
from dataclasses import replace
from tests.test_adequacy_outage_frequency import _unit, _inputs, _battery
from services.adequacy import mc, outage_frequency as of
from services.adequacy.unseen_outage import most_by_one_outage, too_many_sets
from services.adequacy.battery_relief import ReliefControl
from services.adequacy.mc import StorageSpec

real = mc._sample_capacity
OUT = [{}]  # position of a unit: the part of it that is left


def forced(units, *a, **k):
    return real(
        [
            replace(
                u,
                capacity_mw=u.capacity_mw * OUT[0][i],
                capacity_series=None
                if u.capacity_series is None
                else u.capacity_series * OUT[0][i],
                shares=(),
                q=0.0,
            )
            if i in OUT[0]
            else u
            for i, u in enumerate(units)
        ],
        *a,
        **k,
    )


mc._sample_capacity = forced


def count(x, out, run_up=False):
    OUT[0] = dict(out) if isinstance(out, dict) else dict.fromkeys(out, 0.0)
    old = mc.run_up_plan
    if not run_up:
        mc.run_up_plan = lambda *a, **k: None
    try:
        return of.interruptions(x, draws=1)["by_period"]["ALL"][of.ALL_LOAD]["per_year"]
    finally:
        OUT[0] = {}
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
plants = (
    "plants" in sys.argv[4:]
)  # some units are plants of several units, partly out too
RUN_UP = (
    "run-up" in sys.argv[4:]
)  # with the hours before the week, as the count has them
H = 72


def left_over(u):
    """The parts of ``u`` that can be left when something of it is out."""
    left = {0.0}
    for x in u.shares:
        left |= {round(y + x, 9) for y in left}
    return sorted(y for y in left if y < 1.0 - 1e-6)


def site(r):
    step = float(r.choice([1.0, 2.0]))
    h, of_six = int(H / step), int(6 / step)
    load = np.repeat(r.integers(2, 16, h // of_six), of_six).astype(float)
    us = [_unit("grid", float(r.integers(2, 9)))]
    for k in range(r.integers(1, 4)):
        kw = {}
        if r.random() < 0.4:
            profile = np.repeat(r.integers(0, 3, 6) / 2.0, of_six)
            kw["profile"] = np.resize(profile, h)
        if plants and r.random() < 0.7:
            sizes = np.ones(r.integers(2, 5))
            sizes[-1] = r.choice([1.0, 0.5])
            kw["shares"] = tuple(sizes / sizes.sum())
        us.append(_unit(f"u{k}", float(r.integers(2, 9)), **kw))
    ctl = ReliefControl(("grid",), 1.0, float(r.choice([0.0, 0.5])))
    st = []
    for j in range({"one": 1, "none": 0}.get(kind, int(r.integers(1, 4)))):
        has = kind == "one" or (kind == "mixed" and r.random() < 0.5)
        mw, mwh = float(r.integers(1, 6)), float(r.integers(4, 60))
        st.append(StorageSpec(f"b{j}", mw, mwh, 1.0, 1.0, control=ctl if has else None))
    kw = {"import_idx": (0,)}
    if r.random() < 0.3:
        there = np.repeat(r.integers(0, 2, 6) * 1.0, of_six)
        kw["import_firm"] = (("l2", np.resize(there, h)),)
    if step != 1:
        kw["step_h"] = np.full(h, step)
    return step, _inputs(us, st, load=load, hours=h, weight=step * 8760 / H, **kw)


r = np.random.default_rng(seed)
t = time.time()
n = partly = said = 0
best, above = 0.0, []
while time.time() - t < secs:
    step, x = site(r)
    one, told = bound(x), too_many_sets(x)
    for q in range(1, len(x.units) + 1):
        for g in combinations(range(len(x.units)), q):
            for left in product(*(left_over(x.units[i]) for i in g)):
                got = count(x, dict(zip(g, left)), RUN_UP)
                n += 1
                partly += any(left)
                best = max(best, got / one)
                if got > one * (1 + 1e-9) and told:
                    said += 1
                elif got > one * (1 + 1e-9):
                    units = [
                        (u.name, u.capacity_mw, u.profile is not None, len(u.shares))
                        for u in x.units
                    ]
                    stores = [(s.p_nom_mw, s.control is not None) for s in x.storage]
                    above.append((got / one, step, dict(zip(g, left)), units, stores))
print(
    kind,
    *sys.argv[4:],
    n,
    "outages,",
    partly,
    "partly, above but the result says it can be:", said, "else above:",
    len(above),
    "closest",
    round(best, 3),
)
for w in sorted(above, key=lambda w: -w[0])[:6]:
    print("  ", w)
