# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT

import pytest

from services.growth_between_years import GrowthPathError, factors, path
from services.solver.load_growth import LoadGrowthError, derive_load_scalers


def test_owner_step_jumps_in_the_next_point_year():
    result = path({2030: 150, 2027: 100}, {(2027, 2030): "stays"}, 2027, 2031, "hold")

    assert list(result) == [2027, 2028, 2029, 2030, 2031]
    assert [row.value for row in result.values()] == [100, 100, 100, 150, 150]
    assert [row.way for row in result.values()] == [
        "typed",
        "stays",
        "stays",
        "typed",
        "held",
    ]


def test_even_uses_equal_mw_increases():
    result = path({2027: 100, 2030: 160}, {(2027, 2030): "even"}, 2027, 2030, "hold")

    # An increase of 60 MW over three years is 20 MW per year.
    assert [row.value for row in result.values()] == [100, 120, 140, 160]
    assert [row.way for row in result.values()] == ["typed", "even", "even", "typed"]
    assert factors(result, 2028) == {
        2027: 100 / 120,
        2028: 1,
        2029: 140 / 120,
        2030: 160 / 120,
    }


def test_rate_compounds_to_reach_the_next_point():
    result = path({2027: 100, 2030: 160}, {(2027, 2030): "rate"}, 2027, 2030, "hold")

    # The cube root of 1.6 is 1.169607095285..., an annual increase of 16.96%.
    assert [round(row.value, 2) for row in result.values()] == [
        100,
        116.96,
        136.80,
        160,
    ]
    assert [row.way for row in result.values()] == ["typed", "rate", "rate", "typed"]


def test_equal_rate_points_keep_exactly_the_same_load():
    result = path({2027: 100, 2029: 100}, {(2027, 2029): "rate"}, 2027, 2029, "hold")

    assert result[2028].value == result[2027].value == result[2029].value


def test_rate_between_extreme_positive_values_stays_finite():
    result = path(
        {2027: 1e300, 2029: 1e-300}, {(2027, 2029): "rate"}, 2027, 2029, "hold"
    )

    assert result[2028].value == pytest.approx(1.0)


def test_own_uses_each_typed_value_and_allows_mixed_ways():
    result = path(
        {2027: 5, 2028: 0, 2029: 38, 2031: 40},
        {(2027, 2028): "own", (2028, 2029): "own", (2029, 2031): "even"},
        2027,
        2031,
        "hold",
    )

    assert [row.value for row in result.values()] == [5, 0, 38, 39, 40]
    assert [row.way for row in result.values()] == [
        "typed",
        "typed",
        "typed",
        "even",
        "typed",
    ]


@pytest.mark.parametrize("rate", [-9.75, 0, 8.125, 125])
def test_factors_after_one_point_agree_with_existing_load_growth(rate):
    years = list(range(2027, 2033))
    result = path({2027: 100}, {}, years[0], years[-1], rate)
    legacy, _ = derive_load_scalers(years, 2027, {"electrical": rate}, {}, {}, {})
    expected = legacy.get("electrical", {})

    assert {
        year: round(factor, 6) for year, factor in factors(result, 2027).items()
    } == {year: expected.get(str(year), 1.0) for year in years}
    assert [row.way for row in result.values()] == ["typed"] + ["rate"] * 5


def test_one_point_rate_matches_legacy_rounding_for_a_fractional_base():
    result = path({2027: 1.1}, {}, 2027, 2028, -5.00005)
    legacy, _ = derive_load_scalers([2028], 2027, {"electrical": -5.00005}, {}, {}, {})

    assert legacy["electrical"]["2028"] == 0.949999
    assert round(factors(result, 2027)[2028], 6) == legacy["electrical"]["2028"]
    assert factors(result, 2028)[2027] == 1.1 / result[2028].value


def test_one_point_rate_refuses_a_factor_that_legacy_rounds_to_zero():
    result = path({2027: 100}, {}, 2027, 2031, -99)

    assert result[2031].value == pytest.approx(1e-6)
    with pytest.raises(LoadGrowthError, match="above 0"):
        derive_load_scalers([2031], 2027, {"electrical": -99}, {}, {}, {})
    with pytest.raises(GrowthPathError, match=r"2031.*above 0"):
        factors(result, 2027)


def test_after_rate_starts_at_the_last_typed_point():
    result = path({2027: 0, 2029: 100}, {(2027, 2029): "even"}, 2027, 2031, -20)

    assert [row.value for row in result.values()] == pytest.approx([0, 50, 100, 80, 64])
    assert factors(result, 2029)[2027] == 0
    with pytest.raises(GrowthPathError, match="base year"):
        factors(result, 2027)
    with pytest.raises(GrowthPathError, match="base year"):
        factors(result, 2026)


@pytest.mark.parametrize(
    ("points", "ways", "first", "last", "after", "message"),
    [
        ({}, {}, 2027, 2029, "hold", "point"),
        ({2028: 100}, {}, 2027, 2029, "hold", "first point"),
        ({2026: 100}, {}, 2027, 2029, "hold", "outside"),
        ({2027: 100, 2030: 110}, {}, 2027, 2029, "hold", "outside"),
        ({2027: 100, 2029: 110}, {}, 2027, 2029, "hold", "way"),
        ({2027: 100}, {(2027, 2029): "even"}, 2027, 2029, "hold", "way"),
        ({2027: 100, 2029: 110}, {(2027, 2029): "own"}, 2027, 2029, "hold", "own"),
        ({2027: 100, 2029: 110}, {(2027, 2029): "linear"}, 2027, 2029, "hold", "way"),
        ({2027: 0, 2029: 100}, {(2027, 2029): "rate"}, 2027, 2029, "hold", "positive"),
        ({2027: 100, 2028: 0}, {(2027, 2028): "rate"}, 2027, 2029, "hold", "positive"),
        ({2027: -1}, {}, 2027, 2029, "hold", "non-negative"),
        ({2027: float("inf")}, {}, 2027, 2029, "hold", "finite"),
        ({2027: float("nan")}, {}, 2027, 2029, "hold", "finite"),
        ({2027: 1}, {}, 2027, 2029, -100, "above -100"),
        ({2027: 1}, {}, 2027, 2029, float("inf"), "finite"),
        ({2027: 1}, {}, 2027, 2029, True, "number"),
        ({2027: 1}, {}, 2027, 2029, None, "number"),
        ({2027: 1e308}, {}, 2027, 2029, 100, "finite"),
        ({2027.5: 1}, {}, 2027, 2029, "hold", "whole year"),
        ({2027: 1}, {}, 2027, 2026, "hold", "last year"),
    ],
)
def test_path_refuses_invalid_input(points, ways, first, last, after, message):
    with pytest.raises(GrowthPathError, match=message):
        path(points, ways, first, last, after)
