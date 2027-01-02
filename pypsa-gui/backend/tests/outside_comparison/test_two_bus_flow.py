# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The app's AC power flow against the calculated two-bus cable figures."""

import math

import pypsa
import pytest

from services.solver.pf_seed import run_pf

from . import harness

CASE = harness.figures("published/two_bus_flow.json")
NETWORK = CASE["network"]
POINTS = CASE["points"]
ALLOWED = CASE["allowed_difference"]
SOLVABLE_POINTS = ("nominal", "no_load", "export")


def flow_network(point):
    network = pypsa.Network()
    v_nom = NETWORK["sending_voltage_kv"]
    network.add("Bus", "source", v_nom=v_nom)
    network.add("Bus", "receiving", v_nom=v_nom)
    network.add(
        "Line",
        "cable",
        bus0="source",
        bus1="receiving",
        r=NETWORK["r_ohm"],
        x=NETWORK["x_ohm"],
        b=0.0,
    )
    network.add("Generator", "slack", bus="source", control="Slack")
    network.add(
        "Load", "load", bus="receiving", p_set=point["p_mw"], q_set=point["q_mvar"]
    )
    return network


@pytest.mark.parametrize("name", (*SOLVABLE_POINTS, "beyond_limit"))
def test_published_root_satisfies_the_power_equation(name):
    point = POINTS[name]
    v1_kv = NETWORK["sending_voltage_kv"]
    z_ohm = complex(NETWORK["r_ohm"], NETWORK["x_ohm"])
    load_mva = complex(point["p_mw"], point["q_mvar"])
    b_kv2 = v1_kv**2 - 2 * (z_ohm * load_mva.conjugate()).real
    discriminant_kv4 = b_kv2**2 - 4 * abs(z_ohm) ** 2 * abs(load_mva) ** 2
    assert discriminant_kv4 == pytest.approx(point["discriminant_kv4"], rel=1e-12)
    if name == "beyond_limit":
        assert discriminant_kv4 < 0
        return

    v2_kv = point["receiving_voltage_kv"]
    assert v2_kv**2 > b_kv2 / 2
    assert v2_kv / v1_kv == pytest.approx(point["receiving_voltage_pu"], rel=1e-12)
    # Work per phase with the receiving voltage angle as zero, then restore
    # the line-to-line voltage and total three-phase complex power.
    v2_phase_kv = v2_kv / math.sqrt(3)
    i_ka = (load_mva / (3 * v2_phase_kv)).conjugate()
    v1_phase_kv = v2_phase_kv + z_ohm * i_ka
    assert math.sqrt(3) * abs(v1_phase_kv) == pytest.approx(v1_kv, rel=1e-12)
    assert abs(i_ka) == pytest.approx(point["current_ka"], rel=1e-12)
    losses_mva = 3 * v1_phase_kv * i_ka.conjugate() - load_mva
    assert losses_mva.real == pytest.approx(point["loss_mw"], rel=1e-12)
    assert losses_mva.imag == pytest.approx(point["loss_mvar"], rel=1e-12)


@pytest.mark.parametrize("name", SOLVABLE_POINTS)
def test_app_flow_matches_the_published_cable_figures(name):
    point = POINTS[name]
    network = flow_network(point)
    result, _ = run_pf(network, x_tol=1e-10)
    assert result["converged"].to_numpy().item()
    v_pu = network.buses_t.v_mag_pu.iloc[0]
    harness.assert_within(
        "receiving voltage, pu",
        [v_pu["receiving"]],
        [point["receiving_voltage_pu"]],
        abs_=ALLOWED["voltage_abs_pu"],
    )

    line = network.lines_t
    sending_mva = complex(line.p0["cable"].iloc[0], line.q0["cable"].iloc[0])
    receiving_mva = complex(line.p1["cable"].iloc[0], line.q1["cable"].iloc[0])
    assert receiving_mva == pytest.approx(
        -complex(point["p_mw"], point["q_mvar"]), abs=1e-9
    )
    sending_kv = v_pu["source"] * NETWORK["sending_voltage_kv"]
    current_ka = abs(sending_mva) / (math.sqrt(3) * sending_kv)
    losses_mva = sending_mva + receiving_mva
    relative = ALLOWED["loss_and_current_relative_fraction"]
    for field, value, zero_tolerance in (
        ("current_ka", current_ka, "zero_current_abs_ka"),
        ("loss_mw", losses_mva.real, "zero_active_loss_abs_mw"),
        ("loss_mvar", losses_mva.imag, "zero_reactive_loss_abs_mvar"),
    ):
        harness.assert_within(
            field, [value], [point[field]], rel=relative, abs_=ALLOWED[zero_tolerance]
        )


def test_app_flow_rejects_a_point_beyond_the_voltage_limit():
    network = flow_network(POINTS["beyond_limit"])
    result, _ = run_pf(network, x_tol=1e-10)
    assert not result["converged"].to_numpy().item()
