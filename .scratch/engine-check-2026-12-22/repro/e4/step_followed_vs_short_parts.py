# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Run from pypsa-gui/backend: python <this>
"""The step followed from change to change against the hourly code path run on
short parts (energies in part-units), random cases; and time."""

import sys, time, dataclasses

sys.path.insert(0, ".")
import numpy as np
from services.adequacy import mc as M, mc_zonal as Z
from services.adequacy.copt import CoptUnit

U = lambda n, c: CoptUnit(n, c, 0.0, mttr_hours=5.0)


def make(resid, dt, stores, k, **kw):
    """k None: steps of dt; else k parts per step on the hourly path."""
    r = np.asarray(resid, float)
    f = 1.0 if k is None else k / dt
    r = r if k is None else np.repeat(r, k)
    n = r.size
    return M.MCInputs(
        units=(U("u", 100.0),),
        residual=r + 100.0,
        weights=np.full(n, dt if k is None else 1 / f),
        periods=(("ALL", 0, n),),
        storage=tuple(
            M.StorageSpec(f"s{i}", p, e * f, a, b)
            for i, (p, e, a, b) in enumerate(stores)
        ),
        nyears=1.0,
        step_h=np.full(n, dt) if k is None else None,
        **kw,
    )


def one(a):
    return np.array([a[0][0], a[1][0]])


def case(rng, kind, K):
    dt = 3.0
    H = 6
    st = lambda S: [
        (p, p * rng.uniform(0.5, 6), rng.uniform(0.8, 1), rng.uniform(0.8, 1))
        for p in rng.uniform(5, 40, S)
    ]
    x = rng.uniform(-40, 60, H)
    if kind in ("1", "2", "3", "4"):
        s = st(int(kind))
        s = s if rng.random() < 0.7 else [s[0]] * int(kind)  # equal batteries too
        x = rng.uniform(-40, 1.1 * sum(p for p, *_ in s), H)
        return [one(M.simulate(make(x, dt, s, k), draws=1, seed=0)) for k in (None, K)]
    if kind == "pocket":
        s = st(3)
        load = rng.uniform(5, 30)
        out = []
        for k in (None, K):
            n = H if k is None else H * k
            pk = M.PocketSpec(
                "P", (("f", 1 - 1e-9, 1e12),), np.full(n, load), stores=("s0", "s1")
            )
            out.append(
                one(
                    M.simulate(make(x + load, dt, s, k, pockets=(pk,)), draws=1, seed=0)
                )
            )
        return out
    s, g = st(2), st(2)
    gx = rng.uniform(-60, 40, H)
    link = rng.uniform(10, 50)
    r = rng.uniform(0.8, 1)
    out = []
    for k in (None, K):
        n = H if k is None else H * k
        hub = make(x + link, dt, s, k)
        hub = dataclasses.replace(hub, units=(U("u", 100.0), U("link:i", link)))
        a = Z.GridArea(
            import_idx=(1,),
            firm_import_mw=np.zeros(n),
            delivery_ratio=np.full(n, r),
            grid=make(gx, dt, g, k),
        )
        out.append(
            one(
                Z.simulate_zonal_blocks(Z.ZonalInputs(hub, (a,)), draws=1, seed=0)[
                    "ALL"
                ]
            )
        )
    return out


rng = np.random.default_rng(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
kind = sys.argv[1]
if kind != "time":
    N = 25
    for K in (180, 1080):
        rng = np.random.default_rng(3)
        v = np.array([np.subtract(*case(rng, kind, K)) for _ in range(N)])
        w = np.abs(v).max(0)
        print(
            kind,
            "parts of",
            3 * 3600 / K,
            "s: worst |dLOLE| h %.4f  |dEUE| MWh %.4f, mean %.5f %.5f"
            % (*w, *v.mean(0)),
            flush=True,
        )
else:
    for S in (1, 2, 4):
        inp = make(
            rng.uniform(-60, 30 * S, 2920), 3.0, [(20.0, 80.0, 0.95, 0.95)] * S, None
        )
        inp = dataclasses.replace(
            inp,
            units=tuple(
                CoptUnit(f"u{i}", 10.0, 0.05, mttr_hours=50.0) for i in range(10)
            ),
        )
        t = time.time()
        l, e = M.simulate(inp, draws=500, seed=0)
        a = time.time() - t
        t = time.time()
        M.simulate(dataclasses.replace(inp, step_h=None), draws=500, seed=0)
        print(
            "stores",
            S,
            "year of 3 h steps, 500 draws: %.1f s; same count of 1 h steps %.1f s; LOLE %.1f"
            % (a, time.time() - t, l.mean()),
            flush=True,
        )
