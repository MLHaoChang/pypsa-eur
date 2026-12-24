# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""(a) RAW R/X rounding on short cables, (b) ZX vs x''d, (c) .con label map through the app's own format check,
(d) stale-project check PSS/E v PowerFactory, (e) PSS/E import -> LOPF / PF / re-export needs."""

from common import *
from t1_roundtrip import base
from gridspine.handoff.raw_writer import write_raw
from gridspine.ingest.psse_import import read_psse

print(
    "(a) drafter's 10 m bus tie (x 0.11 ohm/km, r 0.0754) and other short cables, RAW -> reader"
)
for kv in (33.0, 66.0, 132.0, 220.0):
    for km in (0.01, 0.05, 0.1, 0.5):
        n = pp.create_empty_network()
        a = pp.create_bus(n, kv, name="A")
        b = pp.create_bus(n, kv, name="B")
        pp.create_ext_grid(
            n, a, name="G", s_sc_max_mva=1e3, rx_max=0.1, s_sc_min_mva=1e3, rx_min=0.1
        )
        pp.create_line_from_parameters(n, a, b, km, 0.0754, 0.11, 0, 1, name="T")
        pp.create_load(n, b, 1, name="L")
        p = OUT / "a.raw"
        write_raw(n, p)
        txt = [l for l in open(p) if l.startswith("1,2,")][0][:34].strip()
        r = read_psse([p], {})
        l = r.network.lines.iloc[0]
        print(
            f"  {kv:5.0f} kV {km * 1000:4.0f} m  RAW {txt}  x in {0.11 * km:.5f} out {l.x:.5f} ohm ({(l.x / (0.11 * km) - 1) * 100:+.0f} %)",
            [str(z.why)[:60] for z in r.report.assumed if "reactance" in z.parameter],
        )
