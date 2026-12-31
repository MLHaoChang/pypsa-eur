# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Digest of per-draw arrays at 1 h steps, whole-MW fleets."""

import hashlib

import numpy as np
from services.adequacy import mc as M
from services.adequacy import mc_zonal as Z
from services.adequacy.copt import CoptUnit as U

H = 400


def h(d):
    s = hashlib.sha256()
    for k in d:
        s.update(np.asarray(d[k][0], float).tobytes())
        s.update(np.asarray(d[k][1], float).tobytes())
    return s.hexdigest()[:16]


rng = np.arange(H)
prof = (rng % 4) / 4
units = (
    U("a", 100.0, 0.1, mttr_hours=10.0),
    U("b", 50.0, 0.2, mttr_hours=20.0),
    U("c", 25.0, 0.05, mttr_hours=5.0),
    U("p", 40.0, 0.1, mttr_hours=30.0, profile=prof),
    U("z", 10.0, 0.0, mttr_hours=5.0),
)
res = 150 + 40 * np.sin(rng / 24 * 2 * np.pi) + 0.37
st = (
    M.StorageSpec("s1", 20.0, 80.0, 0.95, 0.9),
    M.StorageSpec("s2", 10.0, 20.0, 0.9, 0.95),
)
per = ((2030, 0, 200), (2040, 200, 400))


class E:
    pass


import types  # noqa: E402

cc = (types.SimpleNamespace(name="ev", q=0.02, mttr_hours=12.0, members=(0, 1)),)


def inp(**k):
    return M.MCInputs(
        units=units,
        residual=res,
        weights=np.full(H, 2.0),
        periods=per,
        storage=st,
        nyears=1.0,
        **k,
    )


print("plain", h(M._simulate_blocks(inp(), draws=64, seed=7)))
print(
    "cc",
    h(
        M._simulate_blocks(
            inp(common_cause=cc, planned_out=((2, (rng > 50) & (rng < 90)),)),
            draws=64,
            seed=7,
        )
    ),
)
pk = (
    M.PocketSpec(
        "P",
        (("f1", 0.1, 8.0), ("f2", 0.1, 8.0)),
        np.full(H, 30.0),
        units=("b",),
        stores=("s2",),
    ),
)
print("pocket", h(M._simulate_blocks(inp(pockets=pk), draws=64, seed=7)))
grid = M.MCInputs(
    units=(U("g1", 80.0, 0.1, mttr_hours=15.0), U("g2", 60.0, 0.1, mttr_hours=15.0)),
    residual=np.full(H, 70.0),
    weights=np.full(H, 2.0),
    periods=per,
    storage=(M.StorageSpec("gs", 15.0, 60.0, 0.9, 0.9),),
    nyears=1.0,
)
area = Z.GridArea(
    import_idx=(1,),
    firm_import_mw=np.zeros(H),
    delivery_ratio=np.ones(H),
    grid=grid,
    stream=0,
    common_mode=(Z.CommonMode(link="b", q=0.03, mttr_hours=9.0, stream=0),),
)
print(
    "zonal",
    h(
        Z.simulate_zonal_blocks(
            Z.ZonalInputs(hub=inp(), areas=(area,)), draws=64, seed=7
        )
    ),
)
