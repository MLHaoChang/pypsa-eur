# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-43, rough check of the templates. capture_inputs.py <backend> <template id> <out.pkl>; simulate_tank.py <dir with tank/*.pkl>"""

import pickle
import sys

import numpy as np
from services.adequacy import mc

S = sys.argv[1]
DR = 600
H = 8760


def run(h, a, b, tank, D, seed=7):
    n = b - a
    rep = -(-H // n)
    res = np.tile(h.residual[a:b], rep)[:H]
    from dataclasses import replace

    units = []
    for u in h.units:
        cs = u.capacity_series
        units.append(
            replace(
                u,
                capacity_mw=float(cs[a]) if cs is not None else float(u.capacity_mw),
                capacity_series=None,
            )
        )
    names = [u.name for u in units]
    T = [k for k, x in enumerate(names) if x.startswith(("genset", "diesel"))]
    per = (("y", 0, H),)
    full = mc.sample_capacity(units, H, DR, seed, periods=per).astype(float)
    oth = mc.sample_capacity(
        units, H, DR, seed, periods=per, exclude=frozenset(T)
    ).astype(float)
    gen = full - oth
    st = [
        (s.p_nom_mw if s.capacity_series is None else float(s.capacity_series[a]), s)
        for s in h.storage
    ]
    P = sum(p for p, _ in st)
    E = sum(p / s.p_nom_mw * s.e_nom_mwh for p, s in st if s.p_nom_mw > 0)
    eta = 0.95
    soc = np.full(DR, float(E))
    lvl = np.full(DR, float(tank))
    due = np.full(DR, np.inf)
    short = np.zeros(DR)
    eue = np.zeros(DR)
    burn = np.zeros(DR)
    for t in range(H):
        arr = due <= t
        lvl[arr] = tank
        due[arr] = np.inf
        net = res[t] - oth[:, t]
        room = np.minimum(P, (E - soc) / eta)
        want = np.maximum(net + room, 0)  # load first, then what the battery can take
        g = np.minimum(np.minimum(gen[:, t], lvl), want)
        lvl -= g
        burn += g
        new = (g > 1e-9) & np.isinf(due)
        due[new] = t + D
        net = net - g
        dis = np.minimum(np.minimum(P, soc * eta), np.maximum(net, 0))
        soc -= dis / eta
        ch = np.minimum(room, np.maximum(-net, 0))
        soc += ch * eta
        r = net - dis
        short += r > 1e-6
        eue += np.maximum(r, 0)
    return short.mean(), 1.96 * short.std() / DR**0.5, eue.mean(), burn.mean()


peak = {
    "eh_datacenter": None,
    "eh_datacenter_staged": None,
    "eh_microgrid": 1.7,
    "eh_microgrid_staged": 1.7,
}
for t in peak:
    h = pickle.load(open(f"{S}/tank/{t}.pkl", "rb"))["seen"][0][1]
    for lab, a, b in h.periods:
        gmw = sum(
            float(u.capacity_mw)
            for u in h.units
            if u.name.startswith(("genset", "diesel"))
        )
        sizes = {"24 h at full genset output": 24 * gmw}
        if peak[t]:
            sizes["24 h of the hospital's peak"] = 24 * peak[t]
        base = run(h, a, b, 1e12, 24)
        print(
            f"{t} {lab}: endless fuel {base[0]:.1f} +-{base[1]:.1f} h/yr, {base[2]:.0f} MWh/yr; genset output {base[3]:.0f} MWh/yr",
            flush=True,
        )
        for k, E in sizes.items():
            print(
                "   ",
                k,
                round(E),
                "MWh:",
                " | ".join(
                    f"{n} {r[0]:.1f} +-{r[1]:.1f} h, {r[2]:.0f} MWh"
                    for n, D in (("24 h", 24), ("72 h", 72), ("none", 10**9))
                    for r in [run(h, a, b, E, D)]
                ),
                flush=True,
            )
