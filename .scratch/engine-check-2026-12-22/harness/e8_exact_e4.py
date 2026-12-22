# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-18, second route: the genset start (E4), integrated without gridspine (scipy). One genset of argv[1] MW, cos phi
0.8, H 1.5 s, droop 4 %, governor lag 0.5 s; two blocks of 10 MW; output between 0 and its rating. argv[2] = f_min, Hz."""
import sys

import numpy as np
from scipy.integrate import solve_ivp

PN, FMIN = float(sys.argv[1]), float(sys.argv[2])
F0, S, H, DROOP, TG, STEP, RAMP = 50.0, PN / 0.8, 1.5, 0.04, 0.5, 0.5 * PN, 0.2 * PN
M, K = 2 * H * S / F0, PN / (DROOP * F0)          # MW s/Hz, MW/Hz


def block(p0, dp, clamp=True, t_end=40.0):
    def rhs(t, x):
        df, p = x
        hi = min(STEP + RAMP * t, PN - p0) if clamp else 1e9
        lo = max(-STEP - RAMP * t, -p0) if clamp else -1e9
        q = min(max(p, lo), hi)
        dq = (-K * df - q) / TG
        if (q >= hi and dq > 0) or (q <= lo and dq < 0):
            dq = 0.0
        return [(q - dp) / M, dq]
    s = solve_ivp(rhs, (0, t_end), [0.0, 0.0], max_step=1e-3, rtol=1e-8, atol=1e-9)
    return s.t, s.y[0]


for name, p0 in (("block 1, from 0 MW", 0.0), ("block 2, from 10 MW", 10.0)):
    t, df = block(p0, 10.0)
    i = int(np.argmin(df))
    below = np.flatnonzero(df < FMIN - F0)
    print(f"{name}: lowest frequency {F0 + df[i]:.2f} Hz at {t[i]:.2f} s; below {FMIN:g} Hz from",
          f"{t[below[0]]:.2f} s" if len(below) else "never", f"; end {F0 + df[-1]:.2f} Hz")
