# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Engine check E3 (2026-12-22): figures recomputed outside the engine.

* frequency: one genset and one droop battery, integrated by scipy from the
  swing equation written here, with and without the battery at its limit;
* voltage control: the plant behind the grid's impedance and one transformer,
  solved here as a two-bus fixed point with the control law written here.
"""

import math

import numpy as np
import pytest
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from gridspine.static import frequency as F
from gridspine.static import voltage_control as VC
from tests.gridspine import test_voltage_control as V

F0 = 50.0


def _swing(p_batt, p0_batt, dp):
    """10 MW / 12.5 MVA genset at 3 MW (H 1.5 s, 4 %, lag 0.5 s, step 5 MW + 2 MW/s), battery 4 %, 0.1 s."""
    m_g, k_g = 2 * 1.5 * 12.5 / F0, 10 / (0.04 * F0)
    k_b = p_batt / (0.04 * F0)
    m_b = k_b * 0.1

    def rhs(t, x):
        df, pm = x
        room = min(5 + 2 * t, 7.0)
        p_g = min(max(pm, -3.0), room)
        rate = (p_g - k_b * df - dp) / (m_g + m_b)
        if p0_batt - k_b * df - m_b * rate > p_batt:
            rate = (p_g + p_batt - p0_batt - dp) / m_g
        return [rate, (-k_g * df - pm) / 0.5]

    return solve_ivp(rhs, (0, 10), [0, 0], max_step=2e-3, rtol=1e-8, atol=1e-9)


@pytest.mark.parametrize(("p_batt", "p0", "dp", "at_limit"), [(10.0, 0.0, 4.0, False), (2.0, 1.5, 4.0, True)])
def test_the_lowest_and_settled_frequency_match_a_separate_integration(p_batt, p0, dp, at_limit):
    units = [
        F.Unit("G", "genset", 3.0, 10.0, 12.5, p_max=10.0, r=0.04, h=1.5, t_g=0.5, step_mw=5.0, ramp_mw_per_s=2.0),
        F.Unit("B", "gfm_droop", p0, p_batt, p_batt, p_min=-p_batt, p_max=p_batt, r=0.04, tau_f=0.1),
    ]
    trace = F.simulate(units, F.step(dp), t_end=10.0)
    m, own = F.metrics(trace), _swing(p_batt, p0, dp).y[0]
    assert bool(trace.saturated) is at_limit
    assert m.nadir_hz == pytest.approx(own.min(), abs=1e-3)
    assert m.df_qss_hz == pytest.approx(own[-1], abs=1e-3)


def _two_bus(e, q, z_grid):
    """(V, P, Q) at the connection point for 20 MW + jq behind the 40 MVA, 10 % transformer; 100 MVA base."""
    z_t = complex(0.0075, math.sqrt(0.25**2 - 0.0075**2))
    v1 = v2 = complex(e)
    for _ in range(300):
        i = (complex(20.0, q) / 100 / v2).conjugate()
        v1 = e + z_grid * i
        v2 = v1 + z_t * i
    s = v1 * i.conjugate() * 100
    return abs(v1), s.real, s.imag


@pytest.mark.parametrize("e", [0.95, 1.06])
@pytest.mark.parametrize(("grid", "sk", "c"), [("min", V.SK_MIN, 1.1), ("max", V.SK_MAX, 1.0)])
def test_the_voltage_droop_matches_a_separate_two_bus_solution(e, grid, sk, c):
    x = c * 100 / sk / math.hypot(1, V.RX)
    z = complex(V.RX * x, x)

    def law(v):                                  # 1 % deadband, 4 % slope, 10 Mvar
        d = v - 1.0
        return 0.0 if abs(d) <= 0.01 else float(np.clip(-math.copysign(abs(d) - 0.01, d) / 0.04 * 10, -10, 10))

    q = brentq(lambda q: _two_bus(e, q, z)[2] - law(_two_bus(e, q, z)[0]), -14, 14, xtol=1e-9)
    v, p, q_poc = _two_bus(e, q, z)
    got = V.intact(V.one_unit(e), VC.PlantControl("q_of_v", deadband_pct=1.0, slope_pct=4.0, q_max_mvar=10.0,
                                                  grid=grid)).control
    assert (got.v_poc_pu, got.p_poc_mw, got.q_poc_mvar) == pytest.approx((v, p, q_poc), abs=1e-3)
