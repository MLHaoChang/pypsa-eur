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
    physical = lasts(
        [fuel_burn] * (365 * 24),
        tank,
        1.0,
        [
            m
            for m, days in zip(
                (
                    "Jan",
                    "Feb",
                    "Mar",
                    "Apr",
                    "May",
                    "Jun",
                    "Jul",
                    "Aug",
                    "Sep",
                    "Oct",
                    "Nov",
                    "Dec",
                ),
                (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31),
            )
            for _ in range(days * 24)
        ],
        True,
    )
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
    return None


def test_small_random_nonwrapping_results_match_plain_step_loop():
    rng = np.random.default_rng(153)
    for _ in range(30):
        burn = rng.uniform(0, 18, 40)
        tank = rng.uniform(1, 600)
        months = np.repeat(np.arange(4), 10)
        result = lasts(burn, tank, 1.0, months, False)
        expected = [_reference(burn, tank, 1.0, i, False) for i in range(len(burn))]
        finite = [value for value in expected if value is not None]
        assert result.shortest_h == pytest.approx(min(finite) if finite else 40.0)
        assert result.shortest_at_least == (not finite)
        for m in range(4):
            starts = [i for i in range(40) if months[i] == m]
            observed = [expected[i] for i in starts if expected[i] is not None]
            limit = min(observed) if observed else 40.0 - min(starts)
            assert result.by_month[m] == pytest.approx(limit)
            assert result.by_month_at_least[m] == (not observed)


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
    assert result.shortest_h == 2.0
    assert result.shortest_at_least is True
    assert result.by_month_at_least == {"Jan": True}


def test_no_burn_is_not_reported_as_infinite_endurance():
    months = [
        m
        for m, days in zip(
            (
                "Jan",
                "Feb",
                "Mar",
                "Apr",
                "May",
                "Jun",
                "Jul",
                "Aug",
                "Sep",
                "Oct",
                "Nov",
                "Dec",
            ),
            (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31),
        )
        for _ in range(days * 24)
    ]
    result = lasts([0.0] * 8760, 10.0, 1.0, months, True)
    assert result.shortest_h is None
    assert result.days is None


def test_wrap_rejects_sampled_week_as_full_year():
    with pytest.raises(ValueError, match="complete hourly calendar"):
        lasts([1.0] * 168, 10.0, 1.0, ["Jan"] * 168, True)
    with pytest.raises(ValueError, match="complete hourly calendar"):
        outage([1.0] * 168, 10.0, 72.0, 1.0, 0, 200.0, wraps=True)


def test_wrapping_requires_ordered_complete_year_month_counts():
    months = [
        m
        for m, days in zip(
            (
                "Jan",
                "Feb",
                "Mar",
                "Apr",
                "May",
                "Jun",
                "Jul",
                "Aug",
                "Sep",
                "Oct",
                "Nov",
                "Dec",
            ),
            (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31),
        )
        for _ in range(days * 24)
    ]
    months[0], months[-1] = months[-1], months[0]
    with pytest.raises(ValueError, match="ordered complete hourly calendar"):
        lasts([1.0] * 8760, 10.0, 1.0, months, True)


def test_nonwrapping_accepts_conforming_per_step_durations():
    burn = [2.0, 0.0, 1.0]
    durations = [0.5, 1.5, 2.0]
    result = lasts(burn, 2.0, durations, ["Jan"] * 3, False)
    assert result.shortest_h == pytest.approx(2.0)
    assert result.shortest_at_least is False


def test_fractional_depletion_is_exact_inside_an_interval():
    result = lasts([1.0, 2.0], 1.25, 3.0, ["Jan", "Feb"], False)
    assert result.by_month["Jan"] == pytest.approx(1.25)
    assert result.by_month_at_least["Jan"] is False


def test_actual_full_year_wrap_matches_step_oracle():
    rng = np.random.default_rng(1530)
    burn = rng.uniform(0.2, 1.8, 8760)
    names = (
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    )
    day_counts = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    months = [name for name, days in zip(names, day_counts) for _ in range(days * 24)]
    tank = 5.0
    result = lasts(burn, tank, 1.0, months, True)
    expected = [_reference(burn, tank, 1.0, i, True) for i in range(len(burn))]
    assert result.shortest_h == pytest.approx(min(expected))
    for name in names:
        indices = [i for i, month in enumerate(months) if month == name]
        assert result.by_month[name] == pytest.approx(min(expected[i] for i in indices))


def test_outage_accepts_per_step_durations():
    result = outage([2.0, 0.0, 2.0], 1.0, 3.0, [0.5, 1.5, 0.5], 0, 2.5)
    assert result.hours_served == pytest.approx(0.5)
    assert result.hours_without_fuel == pytest.approx(0.5)
    assert [(s.start_h, s.hours) for s in result.shortages] == [(2.0, 0.5)]


def test_refill_timer_starts_at_first_burn_after_zero_burn_after_refill():
    result = outage([1.0, 0.0, 0.0, 1.0, 1.0, 1.0], 1.0, 2.0, 1.0, 0, 6.0)
    assert [(d.at_h, d.fuel_mwh) for d in result.deliveries] == [(2.0, 1.0), (5.0, 1.0)]
    assert result.hours_without_fuel == 1
    assert [(s.start_h, s.hours) for s in result.shortages] == [(4.0, 1.0)]


def test_refill_at_start_of_idle_interval_reorders_only_when_burn_resumes():
    result = outage([1.0, 0.0, 2.0], 3.0, 2.0, [2.0, 1.0, 2.25], 0, 5.25)
    assert [item.at_h for item in result.deliveries] == [2.0, 5.0]
    assert result.hours_served == 3.75
    assert result.hours_without_fuel == 0.5
    assert [(item.start_h, item.hours) for item in result.shortages] == [(4.5, 0.5)]


@pytest.mark.parametrize(("tank", "served"), [(1.0, 0.5), (5.0, 2.0)])
def test_delivery_at_outage_endpoint_is_recorded_with_or_without_shortage(tank, served):
    result = outage([2.0, 2.0], tank, 2.0, 1.0, 0, 2.0)
    assert [item.at_h for item in result.deliveries] == [2.0]
    assert result.hours_served == served
    assert result.hours_without_fuel == 2.0 - served


def test_calendar_rejects_reused_month_labels_with_correct_hour_counts():
    hours = (744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744)
    labels = (1, 2, 1, 4, 5, 6, 7, 8, 9, 10, 11, 12)
    months = [label for label, count in zip(labels, hours) for _ in range(count)]
    with pytest.raises(ValueError, match="ordered complete hourly calendar"):
        lasts([1.0] * 8760, 10.0, 1.0, months, True)


def test_tank_and_delivery_monotonicity_at_constant_burn():
    burn = [4.0] * 30
    year = [4.0] * 8760
    hours = (744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744)
    months = [month for month, count in enumerate(hours, 1) for _ in range(count)]
    small = lasts(year, 8.0, 1.0, months, True)
    large = lasts(year, 16.0, 1.0, months, True)
    assert small.shortest_h == 2.0
    assert large.shortest_h == 4.0
    quick = outage(burn, 8.0, 3.0, 1.0, 0, 30.0)
    slow = outage(burn, 8.0, 5.0, 1.0, 0, 30.0)
    assert quick.hours_without_fuel <= slow.hours_without_fuel
    for result in (quick, slow):
        assert result.hours_served + result.hours_without_fuel == 30.0


def test_delivery_at_decimal_outage_endpoint():
    result = outage([0.0, 2.0], 5.0, 1.1, [0.1, 2.0], 0, 1.2)
    assert [item.at_h for item in result.deliveries] == [1.2]
    assert result.hours_without_fuel == 0.0

    later = outage([0.0, 2.0], 5.0, 1.100001, [0.1, 2.0], 0, 1.2)
    assert later.deliveries == ()


def test_sample_prefers_observed_depletion_and_longest_unobserved_month():
    months = ["Jan"] * 160 + ["Feb"] * 8
    result = lasts([10.0] * 168, 240.0, 1.0, months, False)
    assert (result.shortest_h, result.days, result.start) == (24.0, 1.0, 0)
    assert result.shortest_at_least is False
    assert result.by_month == {"Jan": 24.0, "Feb": 8.0}
    assert result.by_month_at_least == {"Jan": False, "Feb": True}
