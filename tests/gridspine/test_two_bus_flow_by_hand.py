# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The study AC load flow against a balanced three-phase cable calculation."""

import math

import pandapower as pp
import pytest

from gridspine.static.loadflow import run_lf

SOURCE_KV = 20.0  # RMS line-to-line. P and Q are three-phase totals.
R_OHM = 2.0  # Impedance per phase.
X_OHM = 3.0
RELATIVE_LOSS_AND_CURRENT_TOLERANCE = 1e-5  # 0.001 %


def direct_net(p_mw, q_mvar):
    net = pp.create_empty_network(sn_mva=1.0, f_hz=50)
    sending = pp.create_bus(net, vn_kv=SOURCE_KV, name="source")
    receiving = pp.create_bus(net, vn_kv=SOURCE_KV, name="receiving")
    pp.create_ext_grid(net, sending, vm_pu=1.0)
    # A 1 km line represents the given total impedance. The rating is used
    # for reporting loading and does not constrain this power flow.
    pp.create_line_from_parameters(
        net,
        sending,
        receiving,
        length_km=1.0,
        r_ohm_per_km=R_OHM,
        x_ohm_per_km=X_OHM,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
    )
    pp.create_load(net, receiving, p_mw=p_mw, q_mvar=q_mvar)
    return net


def voltage_quadratic(p_mw, q_mvar):
    b_kv2 = SOURCE_KV**2 - 2 * (p_mw * R_OHM + q_mvar * X_OHM)
    c_kv4 = (R_OHM**2 + X_OHM**2) * (p_mw**2 + q_mvar**2)
    return b_kv2, b_kv2**2 - 4 * c_kv4


@pytest.mark.parametrize(
    ("p_mw", "q_mvar"),
    [
        pytest.param(5, 2, id="nominal"),
        pytest.param(0, 0, id="no_load"),
        pytest.param(-5, 2, id="export"),
    ],
)
def test_study_flow_matches_the_closed_form(p_mw, q_mvar):
    b_kv2, discriminant_kv4 = voltage_quadratic(p_mw, q_mvar)
    receiving_kv = math.sqrt((b_kv2 + math.sqrt(discriminant_kv4)) / 2)
    current_ka = math.hypot(p_mw, q_mvar) / (math.sqrt(3) * receiving_kv)
    losses_mw = 3 * current_ka**2 * R_OHM
    losses_mvar = 3 * current_ka**2 * X_OHM

    # Put the calculated receiving voltage back into per-phase Ohm's law.
    receiving_phase_kv = receiving_kv / math.sqrt(3)
    line_current_ka = complex(p_mw, -q_mvar) / (3 * receiving_phase_kv)
    sending_phase_kv = receiving_phase_kv + complex(R_OHM, X_OHM) * line_current_ka
    assert math.sqrt(3) * abs(sending_phase_kv) == pytest.approx(SOURCE_KV, rel=1e-12)

    net = direct_net(p_mw, q_mvar)
    result = run_lf(net)
    assert result.converged is True
    assert result.bus.at["receiving", "vm_pu"] == pytest.approx(
        receiving_kv / SOURCE_KV, abs=1e-6
    )
    line = net.res_line.iloc[0]
    relative = RELATIVE_LOSS_AND_CURRENT_TOLERANCE
    assert line.i_ka == pytest.approx(current_ka, rel=relative, abs=1e-9)
    assert line.pl_mw == pytest.approx(losses_mw, rel=relative, abs=1e-9)
    assert line.ql_mvar == pytest.approx(losses_mvar, rel=relative, abs=1e-9)

    sending = result.branch_flow.iloc[0]
    assert line.p_to_mw == pytest.approx(-p_mw, abs=1e-8)
    assert line.q_to_mvar == pytest.approx(-q_mvar, abs=1e-8)
    assert sending.p_from_mw + line.p_to_mw == pytest.approx(
        losses_mw, rel=relative, abs=1e-9
    )
    assert sending.q_from_mvar + line.q_to_mvar == pytest.approx(
        losses_mvar, rel=relative, abs=1e-9
    )


def test_study_flow_rejects_a_point_beyond_the_voltage_limit():
    p_mw, q_mvar = 40, 2
    _, discriminant_kv4 = voltage_quadratic(p_mw, q_mvar)
    assert discriminant_kv4 < 0

    result = run_lf(direct_net(p_mw, q_mvar))
    assert result.converged is False
