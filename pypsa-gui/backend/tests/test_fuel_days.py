import numpy as np
import pytest

from services.fuel_days import delivery, lasts, outage
from services.solver.island_fuel import lasts_h


def test_full_tank_delivery_timing_and_exact_step_depletion():
    burn = [10.0 / 0.41] * 80
    tank = 240.0 / 0.41
    result = outage(burn, tank, 72.0, 1.0, 0, 80.0)
    assert result.hours_served == pytest.approx(32.0)
    assert result.hours_without_fuel == pytest.approx(48.0)
    assert [(s.start_h, s.hours) for s in result.shortages] == [(24.0, 48.0)]
    assert [(d.at_h, d.fuel_mwh) for d in result.deliveries] == [(72.0, tank)]

    timely = outage(burn, tank, 24.0, 1.0, 0, 80.0)
    assert timely.hours_without_fuel == 0
    assert timely.hours_served == 80

    late = outage(burn, tank, 25.0, 1.0, 0, 80.0)
    assert late.hours_without_fuel == pytest.approx(3.0)
    assert [(s.start_h, s.hours) for s in late.shortages] == [
        (24.0, 1.0),
        (49.0, 1.0),
        (74.0, 1.0),
    ]
    assert lasts_h(
        np.full(80, 10.0),
        1.0,
        80.0,
        [{"genset": 10.0}],
        {"genset": tank * 0.41},
    ) == pytest.approx(24.0, abs=1e-6)


def test_three_hour_steps_keep_inside_step_precision():
    result = outage([10.0] * 30, 240.0, 72.0, 3.0, 0, 80.0)
    assert result.hours_served == pytest.approx(32.0)
    assert result.hours_without_fuel == pytest.approx(48.0)
    assert [(s.start_h, s.hours) for s in result.shortages] == [(24.0, 48.0)]


def test_yearly_shortest_month_wrap_and_fuel_energy_units():
    fuel = [10.0] * 31 * 24 + [5.0] * (365 * 24 - 31 * 24)
    month = ["Jan"] * (31 * 24) + ["Feb"] * (28 * 24)
    month += ["Mar"] * (31 * 24) + ["Apr"] * (30 * 24) + ["May"] * (31 * 24)
    month += ["Jun"] * (30 * 24) + ["Jul"] * (31 * 24) + ["Aug"] * (31 * 24)
    month += ["Sep"] * (30 * 24) + ["Oct"] * (31 * 24) + ["Nov"] * (30 * 24)
    month += ["Dec"] * (31 * 24)
    result = lasts(fuel, 240.0, 1.0, month, True)
    assert result.shortest_h == pytest.approx(24.0)
    assert result.shortest_month == "Jan"
    assert result.by_month["Feb"] == pytest.approx(48.0)
    assert result.by_month["Dec"] == pytest.approx(24.5)
    dec_start = outage(fuel, 240.0, 72.0, 1.0, 365 * 24 - 24, 80.0, wraps=True)
    assert dec_start.hours_served == pytest.approx(44.0)
    assert dec_start.hours_without_fuel == pytest.approx(36.0)
    assert dec_start.hours_served + dec_start.hours_without_fuel == pytest.approx(80.0)

    tank = 240.0 / 0.41
    fuel_burn = 10.0 / 0.41
    assert tank / fuel_burn == pytest.approx(24.0)
    physical = lasts([fuel_burn] * 100, tank, 1.0, ["Jan"] * 100, True)
    assert physical.shortest_h == pytest.approx(24.0)


def test_delivery_default_is_explicit_and_missing_input_named():
    assert delivery(48.0, True) == (48.0, "entered")
    assert delivery(None, True) == (72.0, "assumed")
    assert delivery(48.0, False) == (48.0, "entered")
    assert delivery(None, False) == (None, "not checked: fuel_delivery_h")


def _reference(burn, tank, step_h, start, wraps):
    remaining = tank
    elapsed = 0.0
    n = len(burn)
    limit = 1000 * n if wraps else n - start
    for j in range(limit):
        rate = burn[(start + j) % n]
        if rate and remaining <= rate * step_h:
            return elapsed + remaining / rate
        remaining -= rate * step_h
        elapsed += step_h
    return elapsed if not wraps else None


@pytest.mark.parametrize("wraps", [False, True])
def test_random_results_match_plain_step_loop(wraps):
    rng = np.random.default_rng(153)
    for _ in range(30):
        burn = rng.uniform(0, 18, 40)
        tank = rng.uniform(1, 600)
        months = np.repeat(np.arange(4), 10)
        result = lasts(burn, tank, 1.0, months, wraps)
        expected = [_reference(burn, tank, 1.0, i, wraps) for i in range(len(burn))]
        finite = [value for value in expected if value is not None]
        if finite:
            assert result.shortest_h == pytest.approx(min(finite))
        else:
            assert result.shortest_h is None
        for m in range(4):
            m_expected = [
                expected[i]
                for i in range(40)
                if months[i] == m and expected[i] is not None
            ]
            if m_expected:
                assert result.by_month[m] == pytest.approx(min(m_expected))
            else:
                assert result.by_month[m] is None


@pytest.mark.parametrize(
    "args",
    [
        ([], 10, 1, ["Jan"], False),
        ([1], 0, 1, ["Jan"], False),
        ([1], 10, 0, ["Jan"], False),
        ([float("nan")], 10, 1, ["Jan"], False),
    ],
)
def test_invalid_inputs_are_named(args):
    with pytest.raises(ValueError):
        lasts(*args)


def test_outage_rejects_bad_delivery_and_duration():
    with pytest.raises(ValueError, match="delivery_h"):
        outage([1], 10, 0, 1, 0, 5)
    with pytest.raises(ValueError, match="hours"):
        outage([1], 10, 2, 1, 0, -1)
    with pytest.raises(ValueError, match="at least 1 h"):
        outage([1], 10, 0.5, 1, 0, 1)


def test_non_wrapping_series_marks_unobserved_depletion_as_at_least():
    result = lasts([1.0, 1.0], 10.0, 1.0, ["Jan", "Jan"], False)
    assert result.shortest_h == 1.0
    assert result.shortest_at_least is True
    assert result.by_month_at_least == {"Jan": True}


def test_no_burn_is_not_reported_as_infinite_endurance():
    result = lasts([0.0, 0.0], 10.0, 1.0, ["Jan", "Jan"], True)
    assert result.shortest_h is None
    assert result.days is None
