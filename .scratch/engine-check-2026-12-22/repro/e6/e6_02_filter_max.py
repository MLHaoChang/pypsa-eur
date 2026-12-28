# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""
E6-02: the chosen harmonic filter, judged by hand at both ends of the fault-level range.

One 110/20 kV site, no cables, so the grid is only j h U^2/S. Hand divider and the tables, not the engine's.
"""

import warnings

import numpy as np
import pandapower as pp
import pandas as pd

from gridspine.static import harmonic_filter as hf

warnings.filterwarnings("ignore")


def site(smin, smax, il, units, vn=20.0):
    net = pp.create_empty_network(f_hz=50, sn_mva=100)
    b = pp.create_bus(net, vn, name="PoC")
    pp.create_ext_grid(
        net, b, s_sc_max_mva=smax, s_sc_min_mva=smin, rx_max=0.1, rx_min=0.1
    )
    return hf.Site(
        units=units,
        poc="PoC",
        sk_mva=smin,
        i_l_mva=il,
        vn_kv=vn,
        standard="ieee519-2014",
        net=net,
        poc_bus=b,
        cases={"max": (smax, 0.1), "min": (smin, 0.1)},
        buses=[("PoC", b, vn, None)],
    )


def by_hand(branches, spec, mva, il, vn, s):
    """TDD and each order in % of I_L: Kirchhoff, nodal solve of source, filter, grid."""
    out = {}
    for h, pct in spec.items():
        y = 1 / (1j * h * vn**2 / s)
        yf = sum(
            1 / (b.r + 1j * (h * b.x_l - b.x_c / h))
            if b.x_c2 is None
            else 1
            / (-1j * b.x_c / h + 1 / (1 / b.r + 1 / (1j * (h * b.x_l - b.x_c2 / h))))
            for b in branches
        )
        out[h] = pct * mva / il * abs(y / (y + yf))
    return out, float(np.sqrt(sum(v * v for v in out.values())))


if __name__ == "__main__":
    spec = {5: 20.0, 7: 9.0, 11: 4.5, 13: 3.0}
    for smin, smax, il, mva in (
        (400, 700, 38, 15),
        (400, 600, 32, 14),
        (500, 900, 47, 20),
        (600, 1500, 50, 25),
        (400, 700, 30, 12),
    ):
        units = pd.DataFrame(
            [
                dict(
                    unit="drive",
                    poc="PoC",
                    rated_mva=mva,
                    harmonic_source="",
                    harmonic_spectrum=spec,
                    post_filter=False,
                )
            ]
        )
        st = site(smin, smax, il, units)
        d = hf.design(st)
        r = d.rows
        print(
            smin,
            smax,
            il,
            "before",
            r.tdd_before_pct.iloc[0],
            r.verdict.value_counts().to_dict(),
        )
        if d.chosen:
            c = r[r.verdict == "chosen"].iloc[0]
            print(
                "  engine",
                c.q_mvar,
                c.kind,
                f"TDD {c.tdd_pct:.3f} limit {c.tdd_limit_pct:.1f}",
            )
            for s in (smin, smax):
                o, t = by_hand(d.chosen, spec, mva, il, 20.0, s)
                print(
                    f"  hand S={s:.0f} Isc/IL={s / il:.1f} TDD {t:.3f}",
                    {h: round(v, 2) for h, v in o.items()},
                )
