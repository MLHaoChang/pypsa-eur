# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Portfolio credit against every state; backup strings by hand."""

import logging, numpy as np, itertools, math

logging.disable(logging.WARNING)
from services.adequacy import mc, portfolio as P, dc_backup as B
from services.adequacy.copt import CoptUnit as U

rng = np.random.default_rng(5)
H = 8736
t = np.arange(H)
load = 100 + 25 * np.sin(2 * np.pi * (t % 24 - 9) / 24) + 10 * np.cos(2 * np.pi * t / H)


def exactL(res, units):
    out = 0.0
    for st in itertools.product((0, 1), repeat=len(units)):
        p = math.prod(1 - u.q if s else u.q for u, s in zip(units, st))
        out += p * np.count_nonzero(
            res - sum(u.capacity_mw * s for u, s in zip(units, st)) > 1e-6
        )
    return out


for k in range(4):
    un = tuple(
        U(name=f"u{i}", capacity_mw=float(c), q=0.06, mttr_hours=20.0)
        for i, c in enumerate(rng.choice([20, 25, 30], 6))
    )
    w = np.clip(rng.beta(1.2, 2.5, H // 24).repeat(24), 0, 1) * 40
    s = np.clip(np.sin(2 * np.pi * (t % 24 - 6) / 24), 0, None) * 30
    inp = mc.MCInputs(
        units=un,
        residual=load - w - s,
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=(),
        nyears=1.0,
        vre_profiles={"w": w, "s": s},
    )
    r = P.elcc_of_portfolio(
        inp,
        [P.Member("vre", "w", 40.0, ()), P.Member("vre", "s", 30.0, ())],
        seed=2,
        draws=300,
        tol_mw=0.1,
    )[0]
    base = exactL(load - w - s, un)
    lo, hi = 0.0, 70.0
    while hi - lo > 0.02:
        m = (lo + hi) / 2
        if exactL(load - m, un) <= base:
            hi = m
        else:
            lo = m
    print(
        "portfolio: engine",
        round(r["elcc_mw"], 2),
        "exact",
        round(hi, 2),
        "top",
        round(r["nameplate_mw"], 1),
        "LOLE",
        round(r["baseline_lole_h"], 1),
        "exact",
        round(base, 1),
        flush=True,
    )
from models.flex_archetypes import BackupSpec

b = BackupSpec(mode="bess")
s = B.size_bess([37.5], firm_genset_mw=0, backup=b, redundancy="N+1", years=15)
print(
    {
        k: s[k]
        for k in (
            "strings_n",
            "strings",
            "p_mw",
            "e_mwh_per_string",
            "e_usable_mwh_per_string",
            "e_mwh",
            "retention",
            "eta_dispatch",
            "duration_h",
        )
    },
    b.bess.depth_of_discharge,
    b.bess.round_trip_efficiency,
    b.bess.augmentation_policy,
)
# by hand: does one faded string at DoD deliver string_mw for the duration through eta?
print(
    "deliverable h",
    s["e_mwh_per_string"]
    * b.bess.depth_of_discharge
    * s["retention"]
    * math.sqrt(b.bess.round_trip_efficiency)
    / b.string_mw,
    "wanted",
    4 + 600 / 3600,
)
b2 = b.model_copy(
    update={"bess": b.bess.model_copy(update={"augmentation_policy": "none"})}
)
s = B.size_bess([37.5], firm_genset_mw=0, backup=b2, redundancy="N", years=15)
f = b2.bess
print(
    "none: retention",
    s["retention"],
    "by hand",
    (1 - f.calendar_fade_per_year) ** 15 * (1 - f.cycle_fade_per_full_cycle * 180),
)
