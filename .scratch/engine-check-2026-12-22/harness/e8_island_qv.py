# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, islanded load flow: does the outer loop settle when solar plants on
their voltage-reactive curve are large beside the grid-forming battery?

  python e8_island_qv.py          (repo root on PYTHONPATH)

The second column is the same island solved by hand: the solar plant's
reactive power is searched with bisection until it lies on its curve.
"""
import math, warnings
warnings.filterwarnings("ignore")
from gridspine.ingest.campus import build_campus
from gridspine.static import island_flow as IF
from gridspine.schema.island import _QU_PRESET
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_flow import rows, spec


def campus(s_pv, pf, control):
    s = spec()
    u = s["campus"]["units"]
    u["PV1"]["p_mw"], u["PV1"]["s_mva"] = t(s_pv / 1.1), t(s_pv)
    u["DC_LOAD"]["pf"] = t(pf)
    for c in s["campus"]["cables"].values():
        c["max_i_ka"] = t(3.0)
    u["PV1"]["island"] = control
    return build_campus(s)


CURVES = {"app default": _QU_PRESET, "no dead band": [[0.95, 0.5], [1.05, -0.5]]}


pf = 0.9
for name, curve in CURVES.items():
    def law(v):
        return IF._interp(curve, v)

    for s_pv in (16.5, 40.0, 60.0, 80.0, 100.0, 150.0):
        r = IF.island_flow(campus(s_pv, pf, {"control": "gfl_qu", "pf_rated": t(0.95), "qu_points": t(curve)}), rows())

        def at(q):
            """The island with the plant's Q fixed at q (a power factor that gives it at 10 MW)."""
            c = math.cos(math.atan(q / 10.0))
            x = IF.island_flow(campus(s_pv, pf, {"control": "gfl_pf", "pf_rated": t(0.95), "cos_phi": t(max(c, 0.01))}), rows())
            return x, float(x.bus.set_index("bus").at["MV1", "vm_pu"]) if len(x.bus) else math.nan
        lo, hi = 0.0, 0.5 * s_pv
        for _ in range(24):
            q = (lo + hi) / 2
            x, v = at(q)
            lo, hi = (q, hi) if s_pv * law(v) > q else (lo, q)
        got = r.bus.set_index("bus")["vm_pu"].get("MV1", math.nan) if len(r.bus) else math.nan
        print(f"RESULT {name}, solar {s_pv:g} MVA, battery 22 MVA: engine viable={r.viable} ({r.reason}) V={got:.4f} | "
              f"by hand viable={x.viable} ({x.reason}) V={v:.4f} Q={q:.2f} law={s_pv*law(v):.2f}")
