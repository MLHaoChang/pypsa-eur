# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
usage: o2area.py <tid> <A|A220|B|spare|two|now> <draws> [cache.pkl]

The single-area sampler (``mc._simulate_blocks``): LOLE with every store full at a week's start, and with every
store empty in a week that begins with the grid connection out. Same draws in both. Empty is the worst case, so
the difference is the most the full start can hide. ``o2grid.py`` does the same for the zonal sampler.
The study's inputs are kept in ``cache.pkl`` when given, so another option needs no new solve.
"""

import logging
import os
import pickle
import sys
import warnings
from dataclasses import replace
from pathlib import Path

import numpy as np

R = str(Path(__file__).resolve().parents[2])
B = R + "/pypsa-gui/backend"
sys.path[:0] = [B, B + "/project_templates", B + "/tests", R]
os.chdir(B)
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
from services.adequacy import mc  # noqa: E402
from services.adequacy.bop import series_rate_and_repair, unavailability  # noqa: E402

tid, opt, draws = sys.argv[1], sys.argv[2], int(sys.argv[3])
cache = sys.argv[4] if len(sys.argv) > 4 else None
parts = {
    "A": [(1 / 30, 120.0), (1 / 48, 15.0)],
    "B": [(1 / 65, 1178.5), (1 / 48, 15.0)],
    "A220": [(1 / 20, 180.0), (1 / 48, 15.0)],
    "spare": [(1 / 65, 192.0), (1 / 48, 15.0)],
    # Two transformers, either enough: both out at once is 0.04 h/yr, left out here.
    "two": [(1 / 48, 15.0)],
}
if cache and os.path.exists(cache):
    inputs = pickle.load(open(cache, "rb"))
else:
    import project_templates.eh_templates as T
    import test_energy_hub_critical_feeder as H
    from models import energy_hub as M

    got = []
    orig = mc.mc_adequacy

    def cap(inputs, **k):
        got.append((inputs, {a: b for a, b in k.items() if a != "seed"}))
        return orig(inputs, **{**k, "draws": 20, "max_draws": 20})

    mc.mc_adequacy = cap
    for mod in list(sys.modules.values()):
        if getattr(mod, "mc_adequacy", None) is orig:
            mod.mc_adequacy = cap
    pack = getattr(M, f"default_{T.TEMPLATE_META[tid]['recommended_archetype']}_pack")()
    H._run(T.BUILDERS[tid](), pack)
    print("calls", [(type(i).__name__, k) for i, k in got])
    inputs = got[0][0]
    if cache:
        pickle.dump(inputs, open(cache, "wb"))
print(
    tid,
    "units",
    [(u.name, round(u.capacity_mw, 1), u.q, u.mttr_hours) for u in inputs.units],
    "stores",
    [(s.name, round(s.p_nom_mw, 1), round(s.e_nom_mwh, 1)) for s in inputs.storage],
    "pockets",
    [p.name for p in inputs.pockets],
    "periods",
    len(inputs.periods),
    "hours",
    inputs.residual.size,
    "nyears",
    inputs.nyears,
)
conn = [u.name for u in inputs.units if "grid_import" in u.name]
if not conn:
    print("RESULT", tid, "the connection is no unit of this sampler")
    sys.exit()
if opt != "now":
    lam, r = series_rate_and_repair(parts[opt])
    inputs = replace(
        inputs,
        units=tuple(
            replace(u, q=unavailability(lam, r), mttr_hours=r) if u.name in conn else u
            for u in inputs.units
        ),
    )
starts = [a for _, a, _ in inputs.periods]
st = {"empty": False, "down": {}, "block": -1, "new": False, "weeks": 0}
chain, arrays, disp = mc._unit_chain, mc.block_store_arrays, mc._dispatch


def unit_chain(stream, u, H, draws, blocks, out):
    chain(stream, u, H, draws, blocks, out)
    if u.name in conn:
        for k, s in enumerate(starts):
            st["down"][k] = st["down"].get(k, True) & ~out[s]


def block_arrays(*a, **k):
    st["block"] += 1
    st["new"] = True
    return arrays(*a, **k)


def dispatch(deficit, soc, *a):
    if st["new"]:
        st["new"] = False
        m = st["down"][st["block"]]
        st["weeks"] += int(m.sum())
        if st["empty"]:
            soc[:, m] = 0.0
    return disp(deficit, soc, *a)


mc._unit_chain, mc.block_store_arrays, mc._dispatch = unit_chain, block_arrays, dispatch


def run(empty):
    lole, eue = [], []
    st["empty"], st["weeks"] = empty, 0
    for k in range(0, draws, 500):
        st["down"], st["block"] = {}, -1
        out = mc._simulate_blocks(inputs, draws=min(500, draws - k), seed=1000 + k)
        lole.append(sum(v[0] for v in out.values()) / inputs.nyears)
        eue.append(sum(v[1] for v in out.values()) / inputs.nyears)
    return np.concatenate(lole), np.concatenate(eue)


(a, ea), (b, eb) = run(False), run(True)
d = b - a
e = lambda x: x.std(ddof=1) / len(x) ** 0.5  # noqa: E731
print(
    f"RESULT {tid} {opt} full {a.mean():.3f} +- {e(a):.3f} empty {b.mean():.3f} diff {d.mean():.4f} +- {e(d):.4f} EUE {ea.mean():.3f} -> {eb.mean():.3f} MWh/yr weeks-out {st['weeks']}",
    flush=True,
)
