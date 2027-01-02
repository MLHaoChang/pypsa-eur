"""Pure arithmetic and boundary checks for the electrolyser operating curve."""

import math

import pytest

from services.electrolyser_curve import (
    Curve,
    ElectrolyserCurveError,
    OperatingHours,
    follow,
    hydrogen_mw,
    kwh_per_kg,
    segments,
    stack_changes,
    to_basis,
    worn,
)


@pytest.fixture
def curve():
    return Curve(
        10,
        [(0.2, 0.60), (0.4, 0.66), (0.6, 0.65), (1, 0.62)],
        "LHV",
        "stack_and_auxiliaries",
    )


def test_interpolates_hydrogen_output(curve):
    assert [hydrogen_mw(curve, power) for power in (2, 4, 6, 10)] == pytest.approx(
        [1.2, 2.64, 3.9, 6.2]
    )
    output = hydrogen_mw(curve, 5)
    assert output == pytest.approx(3.27)
    assert output / 5 == pytest.approx(0.654)
    assert output * 1000 / (kwh_per_kg(1, curve.basis).value) == pytest.approx(
        98.11, abs=0.005
    )


@pytest.mark.parametrize(("share", "minimum_mw"), [(0.14, 14.0), (0.29, 29.0)])
def test_minimum_load_rounds_decimal_nameplate_once(share, minimum_mw):
    curve = Curve(100, [(share, 0.65), (1, 0.6)], "LHV", "stack")
    below = math.nextafter(minimum_mw, -math.inf)
    run = follow(curve, [below, minimum_mw], standby_mw=1, start_hours=0, hours=2)
    assert tuple(step.mode for step in run.steps) == ("invalid", "running")
    assert run.invalid_hours == (0,)
    assert curve.minimum_mw == minimum_mw
    assert hydrogen_mw(curve, below) == 0
    assert hydrogen_mw(curve, minimum_mw) == pytest.approx(minimum_mw * 0.65)


def test_lower_envelope_at_1000_inputs(curve):
    bounds = segments(curve)
    for segment, expected in zip(
        bounds, ((0.72, -0.24), (0.63, 0.12), (0.575, 0.45)), strict=True
    ):
        assert (segment.slope, segment.intercept) == pytest.approx(expected)
        assert segment.slope * 0 + segment.intercept * 0 == 0
    for sample in range(1000):
        power = 2 + 8 * sample / 999
        assert min(s.slope * power + s.intercept for s in bounds) == pytest.approx(
            hydrogen_mw(curve, power), rel=1e-12, abs=1e-12
        )


def test_constant_efficiency_reproduces_current_conversion():
    curve = Curve(10, [(0.2, 0.68), (0.49, 0.68), (1, 0.68)], "LHV", "stack")
    for segment in segments(curve):
        assert (segment.slope, segment.intercept) == pytest.approx((0.68, 0))
    for power in (2, 3.75, 4.5, 7.123, 10):
        assert hydrogen_mw(curve, power) == pytest.approx(power * 0.68)


def test_rising_slope_reports_its_two_point_pairs():
    curve = Curve(10, [(0.2, 0.5), (0.4, 0.5), (1, 0.6)], "LHV", "stack")
    assert hydrogen_mw(curve, 7) == pytest.approx(4)
    with pytest.raises(ElectrolyserCurveError, match=r"points 1–2 .*points 2–3"):
        segments(curve)


def test_conversion_keeps_basis_and_electricity_per_kg():
    hhv = to_basis(0.6217, "LHV", "HHV")
    assert hhv.basis == "HHV"
    assert hhv.value == pytest.approx(0.7351, abs=0.00005)
    assert to_basis(hhv.value, "HHV", "LHV").value == pytest.approx(0.6217)
    assert to_basis(0.68, "LHV", "LHV") == (0.68, "LHV")
    assert kwh_per_kg(0.6217, "LHV").value == pytest.approx(53.61, abs=0.005)
    assert kwh_per_kg(hhv.value, hhv.basis).value == pytest.approx(33.33 / 0.6217)
    assert kwh_per_kg(hhv.value, hhv.basis).basis == "HHV"
    assert kwh_per_kg(0.68, "LHV").value == pytest.approx(49.01, abs=0.005)


def test_exact_minimum_does_not_round_a_lower_input_up():
    curve = Curve(150, [(0.2, 0.6), (1, 0.6)], "LHV", "stack")
    assert hydrogen_mw(curve, math.nextafter(30, 0)) == 0
    assert hydrogen_mw(curve, 30) == pytest.approx(18)
    result = follow(curve, [0, 30, 15], standby_mw=0, start_hours=0, hours=3)
    assert result.invalid_hours == (2,)
    assert [step.mode for step in result.steps] == ["off", "running", "invalid"]
    assert result.steps[2].input_mw == 15


def test_waiting_draw_off_draw_and_start_restarts(curve):
    run = follow(
        curve, [0, 0.25, 5, 5, 0.25, 5, 5, 0], standby_mw=0.25, start_hours=1, hours=8
    )
    assert run.basis == curve.basis
    assert run.includes == curve.includes
    assert run.starts == 2
    assert [step.mode for step in run.steps] == [
        "off",
        "waiting",
        "starting",
        "running",
        "waiting",
        "starting",
        "running",
        "off",
    ]
    assert [step.input_mw for step in run.steps] == [0, 0.25, 5, 5, 0.25, 5, 5, 0]
    assert [step.hydrogen_mw for step in run.steps] == pytest.approx(
        [0, 0, 0, 3.27, 0, 0, 3.27, 0]
    )
    assert run.operating_hours == OperatingHours(2, 1)


def test_start_lead_time_must_be_consecutive(curve):
    run = follow(curve, [2, 0, 2, 2, 2], standby_mw=0.25, start_hours=2, hours=5)
    assert run.starts == 2
    assert [step.hydrogen_mw for step in run.steps] == pytest.approx([0, 0, 0, 0, 1.2])


def test_invalid_setpoints_are_listed_with_measured_power(curve):
    run = follow(curve, [0.1, 1, 10.1], standby_mw=0.25, start_hours=0, hours=3)
    assert run.invalid_hours == (0, 1, 2)
    assert [step.input_mw for step in run.steps] == [0.1, 1, 10.1]
    assert run.operating_hours == OperatingHours(0, 0)


def test_stack_change_counts_run_hours_even_at_part_load():
    history = [OperatingHours(4500, 2250)] * 20
    result = stack_changes(history, stack_life_h=40000, cost=125_000, stop_h=12)
    assert [change.year for change in result.changes] == [9, 18]
    assert [(c.cost, c.stop_h) for c in result.changes] == [(125_000, 12)] * 2
    assert result.operating_hours == OperatingHours(90_000, 45_000)
    assert result.hours_since_change == 10_000


def test_carryover_exact_boundary_and_multiple_changes():
    result = stack_changes(
        {2030: 40, 2031: 0, 2032: 121}, stack_life_h=40, cost=50, stop_h=2
    )
    assert [c.year for c in result.changes] == [2030, 2032, 2032, 2032]
    assert result.operating_hours == OperatingHours(161, None)
    assert result.hours_since_change == 1


def test_wear_reduces_efficiency_with_percent_not_fraction():
    assert worn(0.62, 0, 0.1) == 0.62
    assert worn(0.62, 40_000, 0.1) == pytest.approx(0.59615, abs=0.000005)


@pytest.mark.parametrize(
    ("rated", "points", "basis", "includes"),
    [
        (0, [(0.2, 0.6), (1, 0.6)], "LHV", "stack"),
        (10, [(0, 0.6), (1, 0.6)], "LHV", "stack"),
        (10, [(0.2, 0.6), (0.2, 0.6), (1, 0.6)], "LHV", "stack"),
        (10, [(0.2, 0.6), (0.1, 0.6), (1, 0.6)], "LHV", "stack"),
        (10, [(0.2, 0.6), (0.9, 0.6)], "LHV", "stack"),
        (10, [(0.2, math.nan), (1, 0.6)], "LHV", "stack"),
        (10, [(0.2, 0.6), (1, 0.6)], "unknown", "stack"),
        (10, [(0.2, 0.6), (1, 0.6)], "LHV", ""),
    ],
)
def test_curve_refuses_invalid_definition(rated, points, basis, includes):
    with pytest.raises(ElectrolyserCurveError):
        Curve(rated, points, basis, includes)


def test_inputs_are_defensively_validated(curve):
    with pytest.raises(ElectrolyserCurveError, match="above rated"):
        hydrogen_mw(curve, 10.01)
    with pytest.raises(ElectrolyserCurveError, match="nonnegative"):
        hydrogen_mw(curve, -0.001)
    with pytest.raises(ElectrolyserCurveError, match="below the smallest"):
        follow(curve, [0], standby_mw=2, start_hours=0, hours=1)
    with pytest.raises(ElectrolyserCurveError, match="hours"):
        follow(curve, [0], standby_mw=0, start_hours=0, hours=2)
    with pytest.raises(ElectrolyserCurveError, match="full-load hours"):
        stack_changes([OperatingHours(1, 2)], stack_life_h=40, cost=50, stop_h=2)
    with pytest.raises(ElectrolyserCurveError, match="positive"):
        kwh_per_kg(0, "LHV")


def test_curve_owns_immutable_points():
    points = [(0.2, 0.6), (1, 0.6)]
    curve = Curve(10, points, "LHV", "stack")
    points.clear()
    assert curve.points == ((0.2, 0.6), (1, 0.6))
