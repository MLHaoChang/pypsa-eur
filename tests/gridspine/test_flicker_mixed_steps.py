# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 46: the flicker screen's changes of a sampled series and their equivalent rate."""

import math

import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import flicker as fl

# --- mixed steps from a sampled series (DC chain 46) --------------------------------------------


def test_a_ramp_is_one_change_and_noise_below_the_band_is_dropped():
    p = [0.0] * 5 + [2.0, 4.0, 6.0, 8.0, 10.0] + [10.0, 9.95, 10.0, 9.95] + [4.0] * 5
    ch = fl.voltage_changes(p, 0.5, 0.1)
    assert [round(dp, 9) for _, dp in ch] == [10.0, -6.0]
    assert [t for t, _ in ch] == pytest.approx(
        [0.5 * 9, 0.5 * 14]
    )  # each ends at its turning point


def test_changes_need_a_positive_interval_and_band():
    with pytest.raises(ContractError):
        fl.voltage_changes([0.0, 1.0], 0.0, 0.1)
    with pytest.raises(ContractError):
        fl.voltage_changes([0.0, 1.0], 1.0, -0.1)
    with pytest.raises(ContractError):
        fl.voltage_changes([0.0, math.nan], 1.0, 0.1)
    assert fl.voltage_changes([1.0, 1.0], 1.0, 0.1) == []


def test_equivalent_rate_gives_the_mixed_step_pst_by_hand():
    # Two 1 % steps and one 2 % step in 10 min: Pst = (sum 2.3 d_i^3.2 / 600)^(1/3.2).
    d = [1.0, -1.0, 2.0]
    by_hand = (sum(2.3 * abs(x) ** 3.2 for x in d) / 600.0) ** (1 / 3.2)
    r = fl.equivalent_rate(d, 2.0, 600.0)
    assert r == pytest.approx(0.1 * (2 * 0.5**3.2 + 1.0))
    assert fl.pst(2.0, r) == pytest.approx(by_hand, rel=1e-12)


def test_equivalent_rate_of_equal_steps_is_their_rate():
    assert fl.equivalent_rate([3.0] * 20, 3.0, 120.0) == pytest.approx(10.0)


def test_equivalent_rate_refuses_a_bad_window_or_reference():
    for args in (
        ([1.0], 1.0, 0.0),
        ([1.0], 1.0, -600.0),
        ([1.0], 0.0, 600.0),
        ([2.0], 1.0, 600.0),
    ):
        with pytest.raises(ContractError):
            fl.equivalent_rate(*args)
    with pytest.raises(ContractError):
        fl.equivalent_rate([], 1.0, 600.0)  # no change is Pst 0, said by the caller


def test_a_reversal_inside_the_band_does_not_turn_a_ramp():
    p = [0.0, 4.0, 8.0, 10.0, 9.95, 11.0, 12.0, 12.0]
    assert fl.voltage_changes(p, 1.0, 0.1) == [(6.0, 12.0)]


def test_a_movement_exactly_at_the_band_is_no_change():
    assert fl.voltage_changes([0.0, 0.1, 0.0, 0.1], 1.0, 0.1) == []
    ch = fl.voltage_changes([0.0, 0.1000001, 0.0], 1.0, 0.1)
    assert [round(dp, 7) for _, dp in ch] == [0.1000001, -0.1000001]


@pytest.mark.parametrize(
    "steps", [[0.3], [0.3] * 2, [1.0, 0.5, 0.2] * 40, [2.5] * 600, [0.05, 4.0]]
)
def test_the_equivalent_unit_is_the_analytic_sum_at_every_rate(steps):
    # t_f,i = 2.3 (F d_i)^3.2 summed over T_p = 600 s, from one change to one a second.
    analytic = (sum(2.3 * (fl.SHAPE_FACTOR * d) ** 3.2 for d in steps) / fl.T_P_S) ** (
        1 / 3.2
    )
    ref = max(steps)
    assert fl.pst(ref, fl.equivalent_rate(steps, ref, 600.0)) == pytest.approx(
        analytic, rel=1e-12
    )


def test_a_longer_window_counts_its_changes_per_minute():
    assert fl.equivalent_rate([1.0] * 4, 1.0, 1200.0) == pytest.approx(0.2)


def test_an_empty_series_has_no_change():
    assert fl.voltage_changes([], 1.0, 0.1) == []


def test_a_zero_band_counts_every_turn():
    assert fl.voltage_changes([0.0, 1.0, 0.0], 1.0, 0.0) == [(1.0, 1.0), (2.0, -1.0)]


@pytest.mark.parametrize(
    "dt, band", [(math.inf, 0.1), (1.0, math.inf), (math.nan, 0.1)]
)
def test_changes_refuse_a_non_finite_interval_or_band(dt, band):
    with pytest.raises(ContractError):
        fl.voltage_changes([0.0, 1.0], dt, band)


def test_a_fall_and_a_rise_follow_their_own_extremes():
    p = [0.0, 10.0, 8.0, 6.0, 2.0, 8.0, 9.0]
    assert fl.voltage_changes(p, 1.0, 0.1) == [(1.0, 10.0), (4.0, -8.0), (6.0, 7.0)]


def test_the_first_turn_takes_the_extreme_reached_first():
    # 0.5 up is at the band (no turn); the dip to -0.25 then turns the series down from 0.5.
    assert fl.voltage_changes([0.0, 0.5, -0.25], 1.0, 0.5) == [(2.0, -0.75)]


def test_a_reversal_at_the_band_does_not_turn_the_series():
    assert fl.voltage_changes([0.0, 1.0, 0.5, 2.0], 1.0, 0.5) == [(3.0, 2.0)]


@pytest.mark.parametrize("ref", [0.0, -1.0, math.inf, math.nan])
def test_equivalent_rate_refuses_a_reference_that_is_not_a_positive_number(ref):
    with pytest.raises(ContractError, match="reference step must be positive"):
        fl.equivalent_rate([0.0], ref, 600.0)


@pytest.mark.parametrize("window", [math.inf, math.nan])
def test_equivalent_rate_refuses_a_non_finite_window(window):
    with pytest.raises(ContractError, match="window"):
        fl.equivalent_rate([1.0], 1.0, window)


def test_a_step_within_tolerance_of_the_reference_is_the_reference():
    assert fl.equivalent_rate([1.0 + 1e-12], 1.0, 60.0) == pytest.approx(1.0)
