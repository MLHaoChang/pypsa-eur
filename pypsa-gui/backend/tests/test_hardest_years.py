# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT

from random import Random

import pandas as pd
import pytest

from services.hardest_years import HardestYearsError, judged, units_by_year


def test_tradeoff_between_load_and_connection_keeps_both_years():
    loads = {"load": {2027: 100, 2028: 105, 2029: 110.25}}
    diesel = {2027: 20, 2028: 0, 2029: 0}
    connection = {2027: 80, 2028: 80, 2029: 100}
    result = judged(
        [2027], 2030, loads, {"diesel": diesel, "connection": connection}, {}
    )[2027]

    assert result.years == (2028, 2029)
    assert result.covered_by == {2027: 2028}
    assert result.harder_in[2028][2027] == ("load", "diesel")
    assert result.harder_in[2028][2029] == ("connection",)
    assert result.harder_in[2029][2028] == ("load",)

    connection[2029] = 80
    result = judged(
        [2027], 2030, loads, {"diesel": diesel, "connection": connection}, {}
    )[2027]
    assert result.years == (2029,)
    assert result.covered_by == {2027: 2029, 2028: 2029}


def test_stages_stop_before_the_next_stage_and_end_year():
    loads = {"load": {2027: 100, 2028: 110, 2029: 120, 2030: 130, 2031: 999}}
    result = judged([2027, 2029], 2031, loads, {}, {})

    assert list(result) == [2027, 2029]
    assert result[2027].years == (2028,)
    assert result[2027].covered_by == {2027: 2028}
    assert result[2029].years == (2030,)
    assert result[2029].covered_by == {2029: 2030}


def test_either_way_values_must_match_and_equal_years_keep_the_earliest():
    loads = {"load": {2027: 100, 2028: 200, 2029: 100, 2030: 109}}
    prices = {"price": {2027: 10, 2028: 20, 2029: 10, 2030: 20}}
    result = judged([2027], 2031, loads, {}, prices)[2027]

    assert result.years == (2027, 2028)
    assert result.covered_by == {2029: 2027, 2030: 2028}
    assert result.harder_in[2027][2028] == ()
    assert result.harder_in[2028][2027] == ("load",)


def test_without_quantities_all_years_of_a_stage_are_equal():
    result = judged([2027], 2030, {}, {}, {})[2027]

    assert result.years == (2027,)
    assert result.covered_by == {2028: 2027, 2029: 2027}


@pytest.mark.parametrize("group", [0, 1, 2])
def test_every_quantity_has_a_value_for_every_stage_year(group):
    groups = [{}, {}, {}]
    groups[group]["quantity"] = {2027: 100, 2029: 110}

    with pytest.raises(HardestYearsError, match=r"quantity.*2028"):
        judged([2027], 2030, *groups)


@pytest.mark.parametrize("value", [None, float("nan"), float("inf")])
def test_incomparable_values_are_refused(value):
    with pytest.raises(HardestYearsError, match=r"load.*2028"):
        judged([2027], 2029, {"load": {2027: 1, 2028: value}}, {}, {})


@pytest.mark.parametrize(
    ("stages", "end"), [([2027], 2027), ([2027, 2027], 2030), ([2027.5], 2030)]
)
def test_invalid_stage_boundaries_are_refused(stages, end):
    with pytest.raises(HardestYearsError):
        judged(stages, end, {}, {}, {})


def test_units_count_in_the_build_year_and_drop_out_in_the_retirement_year():
    assets = pd.DataFrame(
        {
            "build_year": [2005, 2029, 0],
            "lifetime": [25, 2, float("inf")],
            "overnight_cost": [0, 0, 50],
            "p_nom": [20, 30, 8],
        },
        index=["old diesel", "new diesel", "assumed build and life"],
    )
    years = range(2026, 2032)

    # The assumed unit starts in 2027 and has three years of service.
    assert units_by_year(assets, "p_nom", years, 2027, 3) == {
        2026: 20,
        2027: 28,
        2028: 28,
        2029: 58,
        2030: 30,
        2031: 0,
    }
    assert units_by_year(assets.iloc[:0], "p_nom", years, 2027, 3) == dict.fromkeys(
        years, 0
    )


def test_judged_years_preserve_supply_shortfalls_in_200_seeded_cases():
    random = Random(523421)

    for _ in range(200):
        start = 2027
        end = start + random.randint(2, 9)
        years = range(start, end)

        def series(low, high):
            return {year: random.randint(low, high) for year in years}

        loads = {"electricity": series(1, 30), "heating": series(1, 30)}
        supply = {"diesel": series(0, 30), "grid": series(0, 30)}
        unknown = {"price": series(1, 2)} if random.choice([True, False]) else {}
        result = judged([start], end, loads, supply, unknown)[start]

        def fails(year):
            return sum(values[year] for values in supply.values()) < sum(
                values[year] for values in loads.values()
            )

        assert any(map(fails, years)) == any(map(fails, result.years))
        assert set(result.years) | set(result.covered_by) == set(years)
        assert set(result.years).isdisjoint(result.covered_by)
        for year, witness in result.covered_by.items():
            assert witness in result.years
            assert all(values[witness] >= values[year] for values in loads.values())
            assert all(values[witness] <= values[year] for values in supply.values())
            assert all(values[witness] == values[year] for values in unknown.values())
