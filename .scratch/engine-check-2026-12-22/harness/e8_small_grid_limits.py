# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8: the voltage-collapse search and the connection-capacity search on one site at four sizes.

Run with PYTHONPATH=<repo>. Everything in MW scales, so every share must stay the same. Second route for the nose:
the closed form of a source behind an impedance.
"""
import math
import warnings
import numpy as np
import pandapower as pp
from gridspine.drivers.campus_study import _vs_net
from gridspine.static.capacity import capacity_ac
from gridspine.static.contingency_set import branch_contingencies
from gridspine.static.voltage_stability import voltage_stability

warnings.filterwarnings("ignore")


def closed_nose(sk, rx, pf, c=1.0):
    z = 1 / (sk / c)                                      # pu on 1 MVA, source 1 pu
    x = z / math.sqrt(1 + rx**2); r = rx * x; t = math.tan(math.acos(pf))
    a = r + x * t; b = x - r * t                          # V^4 + V^2(2aP - 1) + P^2 (r^2+x^2)(1+t^2) = 0
    del b
    k = math.sqrt((r * r + x * x) * (1 + t * t))
    return 1 / (2 * (a + k))


for s in (1., .1, .01, .001):
    net = _vs_net(20.0, 1.0, 1000. * s, 0.1, 1.0, 50.0)
    rows, summary = voltage_stability(net, "PCC", 100. * s)
    r = rows.iloc[0] if hasattr(rows, "iloc") else rows[0]
    print(f"RESULT collapse, planned load {100*s:g} MW: app {r['nose_mw']/s:.2f}, closed form {closed_nose(1000.*s, .1, .98)/s:.2f} (per 100 MW planned)")

for s in (1., .1, .01, .005):
    n = pp.create_empty_network()
    a, b = (pp.create_bus(n, 20., name=k) for k in ("A", "B"))
    pp.create_ext_grid(n, a, name="G"); pp.create_gen(n, a, p_mw=0., vm_pu=1., min_p_mw=0., max_p_mw=1e4 * s, name="gen")
    for i in range(2):
        pp.create_line_from_parameters(n, a, b, 1., .02 / s, .1 / s, 0., 3. * s, name=f"L{i}")
    pp.create_load(n, b, 40. * s, name="D")
    try:
        out = capacity_ac(n, "B", "load", branch_contingencies(n))
        print(f"RESULT connection capacity, scale {s:g}: {out['capacity_mw']/s:.1f} MW per unit scale (real {out['capacity_mw']:.3f} MW), {out['binding_kind']}, limit of one line about {math.sqrt(3)*20*3:.0f} MVA less 40 MW")
    except Exception as e:
        print("RESULT capacity", s, type(e).__name__, str(e)[:200])
