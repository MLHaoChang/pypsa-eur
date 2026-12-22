# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, joint electrical asset choice: the engine's MILP loop against a brute
force over every choice, on random single-transformer campuses.

  python e8_campus_joint.py SEED N OUT.json     (repo root on PYTHONPATH)

Every combination of transformer type, count (1..3) and bank count (0..3) is
built and solved directly in pandapower, cheapest first; the first that passes
is the true optimum. The engine's own cost is set beside it.
"""
import json, math, pathlib, random, sys, tempfile, warnings
warnings.filterwarnings("ignore")
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.campus_reactive import ReactiveRequirement
from tests.gridspine.test_campus_invest import PROFILE, comp, dark_hours, library, single_spec, tr
from tests.gridspine.test_campus_milp import annual, mixed_joint

CACHE = {}


def flows(units, load, banks_steps):
    key = (tuple(units), load, banks_steps)
    if key not in CACHE:
        rows = []
        for out in [None] + (list(range(len(units))) if len(units) > 1 else []):
            n = mixed_joint(units, load, 1 if banks_steps else 0, banks_steps, out=out)
            on = n.trafo["in_service"].to_numpy()
            s = ((n.res_trafo.p_hv_mw ** 2 + n.res_trafo.q_hv_mvar ** 2) ** 0.5).to_numpy()[on]
            rows.append((float(n.res_ext_grid.q_mvar.sum()), float((s / n.trafo.sn_mva.to_numpy()[on]).max()),
                         float(n.res_trafo.loading_percent.to_numpy()[on].max()),
                         float(n.res_bus.vm_pu.min()), float(n.res_bus.vm_pu.max())))
        CACHE[key] = rows
    return CACHE[key]


def feasible(units, load, banks, q_limit, margin=0.2):
    """The 100 % loading and the voltages at any step count inside the band;
    the design margin only at the fewest steps that reach it (owner's rule:
    compensation switched in beyond the band does not count for the margin)."""
    fewest, rest = None, False
    for steps in range(2 * banks + 1):
        rows = flows(units, load, steps)
        if abs(rows[0][0]) > q_limit + 0.01:
            continue
        if fewest is None:
            fewest = all(u * (1 + margin) <= 1 + 1e-9 for _, u, *_ in rows)
        rest |= all(l <= 100 and lo >= .9 and hi <= 1.1 for _, _, l, lo, hi in rows)
    return bool(fewest and rest)


def one(rng, i):
    CACHE.clear()
    types = [(f"T{k}", float(s), round(rng.uniform(8, 16), 1), round((0.25 + 0.018 * s) * rng.uniform(.8, 1.2), 3) * 1e6)
             for k, s in enumerate(rng.sample([25, 31.5, 40, 50, 63], 3))]
    load = round(rng.uniform(12, 45), 1)
    cap = round(rng.uniform(0.05, 0.6), 3) * 1e6
    q0 = float(mixed_joint([(types[0][1], types[0][2])] * 2, load).res_ext_grid.q_mvar.sum())
    band = round(max(1.0, q0 * rng.uniform(0.3, 1.1)), 2)
    combos = sorted((n * annual(c, 40, .01) + b * annual(cap, 25, .02), t, n, b, s, vk)
                    for t, s, vk, c in types for n in (1, 2, 3) for b in range(4))
    best = next((c for c in combos if feasible([(c[4], c[5])] * c[2], load, c[3], band)), None)
    spec = single_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"] = {"value": 0.85, "source": "assumed"}
    with tempfile.TemporaryDirectory() as d:
        lib = library(pathlib.Path(d), transformers=[tr(t, s, c, vk=vk) for t, s, vk, c in types],
                      capacitor_banks=[comp("capacitor_banks", "CAP4", 4.0, cap, steps=2)])
    table, sel = dark_hours((2030, load))
    req = ReactiveRequirement(band, "test band", "code")
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE)
    s, cmp_ = out["summary"], out["comparison"].set_index("need")
    fail = out["compliance"]
    fail = sorted(set(fail.loc[fail["status_as_is"].eq("fail"), "check"])) if "status_as_is" in fail else []
    h = out["milp_history"]
    return dict(i=i, types=types, load=load, cap=cap, band=band, best=best and list(best[:4]),
                milp=s["milp_cost"], c8=s["c8_cost"], c8_ok=s["c8_feasible"], stop=s["stop"], fallback=s["fallback"],
                reason=s["reason"], iters=s["iterations"], choice=list(cmp_["milp_choice"]), fail=fail,
                unresolved=[str(u) for u in out["unresolved"]][:3],
                hist=h[["cost", "feasible", "accepted", "choice", "note"]].astype(str).values.tolist())


if __name__ == "__main__":
    rng, rows = random.Random(int(sys.argv[1])), []
    for i in range(int(sys.argv[2])):
        try:
            rows.append(one(rng, i))
        except Exception as e:
            rows.append(dict(i=i, error=repr(e)))
        json.dump(rows, open(sys.argv[3], "w"), default=float)
