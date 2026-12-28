# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""
E6-06: "no filter needed" and "chosen" while the grid code's harmonic voltage limits fail.
Also the scan's resonance against sqrt(S/(c Q)) by hand.
"""

import warnings

import numpy as np
import pandapower as pp
import pandas as pd
from e6_02_filter_max import by_hand, site

from gridspine.static import harmonic_filter as hf
from gridspine.static import harmonic_scan as hs
from gridspine.static import harmonics as hm
from gridspine.templates.grid_codes import load_grid_code

warnings.filterwarnings("ignore")

lim, _ = hm.limits_from_profile(load_grid_code("eu_rfg_dcc_ce"))


def u(spec):
    return pd.DataFrame(
        [
            dict(
                unit="drive",
                poc="PoC",
                rated_mva=40.0,
                harmonic_source="",
                harmonic_spectrum=spec,
                post_filter=False,
            )
        ]
    )


for name, spec in (
    ("passes TDD", {5: 3.9, 7: 2.0}),
    ("needs a filter", {5: 14.0, 7: 7.0, 11: 4.0, 13: 3.0}),
):
    d = hf.design(site(250, 300, 40, u(spec)))
    v = hm.harmonic_table(u(spec), {"PoC": 250}, lim).pocs.iloc[0]
    print(
        name,
        "| filter:",
        d.rows.verdict.unique(),
        str(d.rows.note.iloc[0])[:60],
        "| voltage screen without filter:",
        v.verdict,
        v.failing_orders,
    )
    if d.chosen:
        c = d.rows[d.rows.verdict == "chosen"].iloc[0]
        for s in (250, 300):
            i, t = by_hand(d.chosen, spec, 40, 40, 20.0, s)
            uh = {h: h * x * 40 / s for h, x in i.items()}
            print(
                f"  chosen {c.q_mvar:.1f} Mvar, TDD engine {c.tdd_pct:.2f} hand {t:.2f} at S {s}; U_h by hand",
                {h: (round(x, 2), lim.orders_pct[h]) for h, x in uh.items()},
                f"THD {np.sqrt(sum(x * x for x in uh.values())):.2f} limit {lim.thd_pct:.1f}",
            )
for q in (5.0, 10.0):
    net = pp.create_empty_network(f_hz=50, sn_mva=100)
    b = pp.create_bus(net, 20.0, name="PoC")
    pp.create_ext_grid(
        net, b, s_sc_max_mva=500, s_sc_min_mva=400, rx_max=0.1, rx_min=0.1
    )
    pp.create_shunt(net, b, q_mvar=-q, max_step=1, name="C")
    r = hs.impedance_scan(net, b, {"max": (500, 0.1), "min": (400, 0.1)}).resonance
    print(
        "resonance Q",
        q,
        r[["case", "h_r"]].values.tolist(),
        "hand",
        round((500 / 1.1 / q) ** 0.5, 2),
        round((400 / q) ** 0.5, 2),
    )
