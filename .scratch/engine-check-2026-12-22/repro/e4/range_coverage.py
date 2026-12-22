# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-04: how often each end of the new range (``mc_range``) lies on the wrong side of the true value.

300 runs of 500 draws of the engine itself, hours and energy, table form and split form (the split also where a
table is valid, to test both). At most 13 of 300 wrong a side (2.5 % allowed, one-sided 95 % test). A and B: the
rare-outages builder's cases. Run from pypsa-gui/backend: ``python range_coverage.py [part of a fleet's name]``.
"""

import dataclasses
import sys

import numpy as np

sys.path.insert(0, ".")
import contextlib
import io
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from services.adequacy import mc as M
from services.adequacy import mc_range as RG
from services.adequacy.copt import CoptUnit

sys.argv, part = sys.argv[:1], (sys.argv[1:] or [""])[0]
with contextlib.redirect_stdout(io.StringIO()):
    src = (HERE / "upper_end_coverage.py").read_text().split("def draws(")[0]
    old: dict = {}
    exec(src, old)  # the six fleets
RUNS, N, MANY, PICK = 300, 500, 100_000, 20_000


def year(units, load):
    return M.MCInputs(
        units=tuple(CoptUnit(n, c, q, mttr_hours=500.0) for n, c, q in units),
        residual=load, weights=np.ones(8760), periods=(("ALL", 0, 8760),), nyears=1.0,
    )  # fmt: skip


partly = np.full(8760, 50.0)
partly[1000:1400] = 100.0
FLEETS = dict(old["FLEETS"])
FLEETS["never drawn, 40 h battery"] = dataclasses.replace(
    old["inputs"](2, 0.0002, 1.0, [M.StorageSpec("b", 1.0, 40.0, 0.95, 0.95)]))  # fmt: skip
FLEETS["A: matters in 400 h"] = year([("sure", 60.0, 0.0), ("feeder", 60.0, 0.0012)], partly)
FLEETS["B: only both together"] = year([("a", 100.0, 0.0057), ("b", 100.0, 0.0057)], np.full(8760, 100.0))


def draws(inp, count, seed, bare=False):
    step = 25_000 if len(inp.residual) < 1000 else 2_000
    parts = [
        M.simulate(inp, draws=min(step, count - k), seed=(seed, k), storage_enabled=not bare)
        for k in range(0, count, step)
    ]
    return [np.concatenate(p) for p in zip(*parts)]


print(f"{'fleet':30s} {'':4s} {'true':>8s} {'form':5s} upper too low  lower too high  median range")
for name, inp in FLEETS.items():
    if part not in name:
        continue
    big = len(inp.residual) > 1000
    X, ZX = draws(inp, RUNS * N, 7), draws(inp, RUNS * N, 7, bare=True)
    table = RG.storeless_table(inp)
    truth = draws(inp, 100_000 if big else 1_000_000, 99) if inp.storage or table is None else None
    pool = draws(inp, 200_000 if big else 2_000_000, 11, bare=True)
    tops = (float(inp.weights.sum()), float((inp.weights * np.maximum(inp.residual, 0)).sum()))
    r = np.random.default_rng(5)
    for m, unit in ((0, "h"), (1, "MWh")):
        t = truth[m].mean() if truth is not None else table.ends["ALL"][m][1]
        x, z = X[m].reshape(RUNS, N), ZX[m].reshape(RUNS, N)
        assert (x <= z + 1e-9 * max(z.max(), 1)).all(), name
        lower = np.array([RG.gamma_lower(v) for v in x])
        forms = {}
        if table is not None:
            forms["table"] = [RG.table_upper(table.ends["ALL"][m][1], a, b) for a, b in zip(x, z)]
            odd = sum(RG.table_mismatch(table.ends["ALL"][m], table.sd["ALL"][m], b) for b in z)
            if odd:
                print(f"  {odd} runs said to disagree with the table")
        forms["split"] = [
            RG.split_upper(a, b, r.choice(pool[m], MANY), r.choice(pool[m], PICK), tops[m])
            for a, b in zip(x, z)
        ]
        for form, u in forms.items():
            u = np.array(u)
            print(f"{name:30s} {unit:4s} {t:8.3f} {form:5s} {(u < t * (1 - 1e-9)).sum():8d}  {(lower > t).sum():13d}   "
                  f"{np.median(lower):8.3f} to {np.median(u):8.3f}", flush=True)  # fmt: skip
