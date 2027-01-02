"""Pure hourly load shedding, continuity limits, and UPS sizing."""

import math

import numpy as np
import pandas as pd
import pytest
from numpy.testing import assert_allclose, assert_array_equal

from services.load_group_order import (
    HOURLY_SECONDS_NOTE,
    Group,
    LoadGroupError,
    share,
    two_classes,
    ups_need,
)


def test_offices_then_pumps_then_theatre_regardless_of_input_order():
    groups = [
        Group("Theatre", [6, 6], "no_break", None, 3),
        Group("Offices", [3, 3], "hours", 2, 1),
        Group("Pumps", [3, 3], "may_be_off", None, 2),
    ]
    result = share(groups, [2, 7], [0, 1])
    reversed_result = share(groups[::-1], [2, 7], [0, 1])

    assert list(result.groups) == list(reversed_result.groups) == [
        "Offices", "Pumps", "Theatre"
    ]
    for name, expected in zip(result.groups, ([2, 3], [0, 3], [0, 1])):
        assert_array_equal(result.groups[name].cut_mw, expected)
        assert_array_equal(reversed_result.groups[name].cut_mw, expected)
    assert_array_equal(result.cut_but_not_missing, [0, 0])


def test_break_duration_and_start_at_a_clock_gap():
    index = pd.date_range("2027-01-01", periods=6, freq="h").delete(3)
    office = Group("Offices", np.full(5, 3), "hours", 2, 1)
    result = share([office], [2, 2, 2, 1, 1], index).groups["Offices"]
    assert result.missing_mwh == 8
    assert result.hours_missing == 5
    assert result.longest_break_hours == 3
    assert [(b.start, b.length_hours) for b in result.violations] == [(index[0], 3)]


def test_break_stops_at_period_boundary_even_when_times_are_adjacent():
    times = pd.date_range("2027-01-01", periods=4, freq="h")
    axis = pd.MultiIndex.from_arrays([[2030, 2030, 2040, 2040], times])
    group = Group("Offices", [3] * 4, "hours", 2, 1)
    result = share([group], [2] * 4, axis).groups["Offices"]
    assert result.longest_break_hours == 2
    assert result.violations == ()


def test_hours_limit_at_equality_and_after_a_zero_hour():
    time = [0, 1, 2, 3, 4, 5]
    group = Group("Offices", [3] * 6, "hours", 2, 1)
    result = share([group], [2, 2, 0, 2, 2, 2], time).groups["Offices"]
    assert result.longest_break_hours == 3
    assert [(b.start, b.length_hours) for b in result.violations] == [(3, 3)]


def test_seconds_and_no_break_violate_any_cut_with_draw_coordinates():
    groups = [
        Group("Pumps", [1] * 4, "seconds", 9000, 1),
        Group("Theatre", [1] * 4, "no_break", None, 2),
    ]
    result = share(groups, [[[0, 1, 2, 0]], [[2, 0, 0, 2]]], [7, 8, 9, 10])
    assert HOURLY_SECONDS_NOTE in result.notes
    assert "seconds" in HOURLY_SECONDS_NOTE and "hour" in HOURLY_SECONDS_NOTE
    pumps = result.groups["Pumps"]
    assert_array_equal(pumps.hours_missing, [[2], [2]])
    assert_array_equal(pumps.longest_break_hours, [[2], [1]])
    assert [(b.draw, b.start, b.length_hours) for b in pumps.violations] == [
        ((0, 0), 8, 2), ((1, 0), 7, 1), ((1, 0), 10, 1)
    ]
    assert [(b.draw, b.start) for b in result.groups["Theatre"].violations] == [
        ((0, 0), 9), ((1, 0), 7), ((1, 0), 10)
    ]


def test_incomplete_block_rounds_up_and_reports_excess_separately():
    groups = [
        Group("Offices", [3, 3, 3, 3], "may_be_off", None, 1, (1.5, 1.5)),
        Group("Pumps", [2, 2, 2, 2], "may_be_off", None, 2),
    ]
    result = share(groups, [2, 1.5, 0, 4], np.arange(4))
    assert_array_equal(result.groups["Offices"].cut_mw, [3, 1.5, 0, 3])
    assert_array_equal(result.groups["Pumps"].cut_mw, [0, 0, 0, 1])
    assert_array_equal(result.cut_but_not_missing, [1, 0, 0, 0])
    assert result.groups["Offices"].missing_mwh == 7.5
    assert result.groups["Offices"].violations == ()


def test_blocks_keep_sequence_and_clip_at_available_hourly_load():
    group = Group("Plant", [4, 2, 4, 6], "may_be_off", None, 1, (3, 1))
    result = share([group], [0.5, 0.5, 3.5, 4.5], range(4))
    assert_array_equal(result.groups["Plant"].cut_mw, [3, 2, 4, 6])
    assert_array_equal(result.cut_but_not_missing, [2.5, 1.5, 0.5, 1.5])


def test_ups_uses_simultaneous_peak_and_lists_seconds_groups_in_order():
    groups = [
        Group("Later", [4, 4], "seconds", 12, 5),
        Group("Prompt", [3, 3], "seconds", 3, 2),
        Group("Theatre", [1, 0], "no_break", None, 4),
        Group("Equal", [3, 3], "seconds", 20, 3),
        Group("Controls", [0, 1], "no_break", None, 1),
    ]
    result = ups_need(groups, 20)
    assert result.mw == pytest.approx(1.1)
    assert result.seconds_not_kept == ("Prompt", "Later")
    assert ups_need(groups, 20, margin=0).mw == 1
    assert ups_need([groups[0]], 0).mw == 0


def test_two_classes_matches_the_ordinary_noncritical_first_split():
    critical = np.array([2, 4, 0, 0])
    other = np.array([3, 0, 3, 0])
    missing = np.array([[1, 1, 1, 0], [4, 4, 3, 0]])
    groups = two_classes(critical, other)
    result = share(groups, missing, np.arange(4))
    assert_array_equal(result.groups["Other"].cut_mw, np.minimum(missing, other))
    assert_array_equal(result.groups["Critical"].cut_mw, np.maximum(0, missing - other))
    assert ups_need(groups, 15).mw == pytest.approx(4.4)


def test_vectorized_year_conserves_load_and_preserves_order():
    rng = np.random.default_rng(145)
    loads = rng.integers(0, 8, size=(10, 8760)).astype(float)
    missing = rng.random((20, 8760)) * loads.sum(axis=0)
    groups = [
        Group(f"G{i}", load, "may_be_off", None, i + 1, (1, 2, 4) if i % 2 else ())
        for i, load in enumerate(loads)
    ]
    result = share(groups, missing, np.arange(8760))
    cuts = np.stack([group.cut_mw for group in result.groups.values()])
    assert cuts.shape == (10, 20, 8760)
    assert_allclose(cuts.sum(axis=0), missing + result.cut_but_not_missing, atol=1e-12)
    assert np.all((cuts >= 0) & (cuts <= loads[:, None, :]))
    for i, cut in enumerate(cuts[1:], 1):
        assert np.all((cut == 0) | np.all(cuts[:i] == loads[:i, None, :], axis=0))
    assert np.all(result.cut_but_not_missing >= 0)
    assert np.all(result.cut_but_not_missing <= 4)


def test_decimal_prefix_does_not_create_a_break_in_the_next_group():
    groups = [
        Group("A", [0.1], "may_be_off", None, 1),
        Group("B", [0.2], "may_be_off", None, 2),
        Group("C", [0.3], "no_break", None, 3),
    ]
    result = share(groups, [0.1 + 0.2], [0])
    assert_allclose([g.cut_mw[0] for g in result.groups.values()], [0.1, 0.2, 0])
    assert result.groups["C"].violations == ()


def test_decimal_prefix_rounded_down_does_not_interrupt_the_next_group():
    groups = [
        Group("Office", [0.1], "may_be_off", None, 1),
        Group("Pump", [0.7], "may_be_off", None, 2),
        Group("Critical", [1.0], "no_break", None, 3),
    ]
    result = share(groups, [0.8], [0])
    assert_array_equal(result.groups["Pump"].cut_mw, [0.7])
    assert_array_equal(result.groups["Critical"].cut_mw, [0.0])
    assert not result.groups["Critical"].violations


def test_decimal_shortage_equal_to_the_total_is_accepted():
    groups = [
        Group("Office", [0.1], "may_be_off", None, 1),
        Group("Pump", [0.7], "may_be_off", None, 2),
    ]
    result = share(groups, [0.8], [0])
    assert_array_equal(result.groups["Office"].cut_mw, [0.1])
    assert_array_equal(result.groups["Pump"].cut_mw, [0.7])
    assert_array_equal(result.cut_but_not_missing, [0.0])


def test_small_shortfalls_at_zero_and_at_unequal_scales_still_interrupt():
    large = 1e8
    tiny = 1e-9
    next_mw = np.nextafter(large, np.inf)
    groups = [
        Group("Office", [large, 0, 0.1], "may_be_off", None, 1),
        Group("Pump", [tiny, 0, 0.7], "may_be_off", None, 2),
        Group("Critical", [1, 1, 1], "no_break", None, 3),
    ]
    result = share(groups, [next_mw, tiny, np.nextafter(0.8, np.inf)], range(3))
    critical = result.groups["Critical"]
    assert np.all(critical.cut_mw > 0)
    assert critical.cut_mw[1] == tiny
    assert [(b.start, b.length_hours) for b in critical.violations] == [(0, 3)]


def test_exact_fractional_block_after_an_earlier_group():
    groups = [
        Group("A", [0.1], "may_be_off", None, 1),
        Group("B", [0.4], "may_be_off", None, 2, (0.2, 0.2)),
    ]
    result = share(groups, [0.1 + 0.2], [0])
    assert_array_equal(result.groups["B"].cut_mw, [0.2])
    assert_array_equal(result.cut_but_not_missing, [0])


def test_fractional_block_rounded_down_does_not_take_the_next_block():
    groups = [
        Group("Office", [0.1, 0.1], "may_be_off", None, 1),
        Group("Pump", [1, 1], "may_be_off", None, 2, (0.7, 0.3)),
    ]
    result = share(groups, [0.8, np.nextafter(0.8, np.inf)], [0, 1])
    assert_array_equal(result.groups["Pump"].cut_mw, [0.7, 1.0])
    assert result.cut_but_not_missing[0] == 0
    assert result.cut_but_not_missing[1] == pytest.approx(0.3)


@pytest.mark.parametrize(
    "steps,load,expected",
    [((0.1, 0.2, 0.3), 1.6, 0.6), ((0.1, 0.2, 0.9, 0.1, 0.6), 3.0, 1.9)],
)
def test_rolling_fractional_block_boundary_does_not_take_the_next_block(steps, load, expected):
    group = Group("Block", [load], "may_be_off", None, 1, (*steps, 1.0))
    rolling_total = np.cumsum(steps)[-1]
    result = share([group], [rolling_total], [0])
    assert_array_equal(result.groups["Block"].cut_mw, [expected])
    assert_array_equal(result.cut_but_not_missing, [0])


def test_rolling_fractional_total_does_not_exceed_load():
    groups = [
        Group("A", [0.1], "may_be_off", None, 1),
        Group("B", [0.2], "may_be_off", None, 2),
        Group("C", [0.3], "may_be_off", None, 3),
    ]
    result = share(groups, [(0.1 + 0.2) + 0.3], [0])
    assert_array_equal([group.cut_mw[0] for group in result.groups.values()], [0.1, 0.2, 0.3])
    assert_array_equal(result.cut_but_not_missing, [0])


def test_rolling_alias_does_not_hide_real_shortfall_after_large_fractional_prefix():
    groups = [
        Group("Large", [1e16], "may_be_off", None, 1),
        Group("A", [1.1], "may_be_off", None, 2),
        Group("B", [1.1], "may_be_off", None, 3),
        Group("Critical", [3], "no_break", None, 4),
    ]
    result = share(groups, [(1e16 + 1.1) + 1.1], [0])
    assert_array_equal(result.groups["Critical"].cut_mw, [1.8])


def test_large_prefix_does_not_erase_small_groups_or_overcut_continuous_load():
    large = 1e16
    loads = [large, 1, 1, 1, 1, 10]
    groups = [
        Group(f"G{i}", [load], "may_be_off", None, i + 1)
        for i, load in enumerate(loads)
    ]
    result = share(groups, [large + 10], [0])
    cuts = [group.cut_mw[0] for group in result.groups.values()]
    assert_array_equal(cuts, [large, 1, 1, 1, 1, 6])
    assert math.fsum(cuts) == large + 10
    assert_array_equal(result.cut_but_not_missing, [0])


def test_large_prefix_does_not_erase_indivisible_cut_excess():
    large = 1e16
    loads = [large, 1, 1, 1, 1]
    groups = [
        Group(f"G{i}", [load], "may_be_off", None, i + 1)
        for i, load in enumerate(loads)
    ]
    groups.append(Group("Block", [10], "may_be_off", None, 6, (8, 2)))
    result = share(groups, [large + 10], [0])
    cuts = [group.cut_mw[0] for group in result.groups.values()]
    assert_array_equal(cuts, [large, 1, 1, 1, 1, 8])
    assert_array_equal(result.cut_but_not_missing, [2])
    assert math.fsum(cuts) == (large + 10) + result.cut_but_not_missing[0]


def test_representable_shortfall_above_an_unrepresentable_prefix():
    large = 1e16
    groups = [
        Group("Large", [large], "may_be_off", None, 1),
        Group("Small", [3], "may_be_off", None, 2),
        Group("Critical", [1], "no_break", None, 3),
    ]
    result = share(groups, [large + 4], [0])
    assert_array_equal(result.groups["Small"].cut_mw, [3])
    assert_array_equal(result.groups["Critical"].cut_mw, [1])
    assert [(part.start, part.length_hours) for part in result.groups["Critical"].violations] == [
        (0, 1)
    ]


@pytest.mark.parametrize(
    "groups,missing,hours,message",
    [
        ([Group("A", [-1], "no_break", None, 1)], [0], [0], "nonnegative"),
        ([Group("A", [np.nan], "no_break", None, 1)], [0], [0], "finite"),
        ([Group("A", [np.inf], "no_break", None, 1)], [0], [0], "finite"),
        ([Group("A", [1], "no_break", None, 1)], [-1], [0], "nonnegative"),
        ([Group("A", [1], "no_break", None, 1)], [np.inf], [0], "finite"),
        ([Group("A", [1], "no_break", None, 1)], [1.1], [0], "total"),
        ([Group("A", [1, 2], "no_break", None, 1)], [0], [0], "length"),
        ([Group("A", [1], "no_break", None, 1)], [0, 0], [0], "length"),
        ([Group("A", [1], "hours", None, 1)], [0], [0], "limit"),
        ([Group("A", [1], "seconds", -1, 1)], [0], [0], "limit"),
        ([Group("A", [1], "may_be_off", 1, 1)], [0], [0], "limit"),
        ([Group("A", [1], "no_break", 0, 1)], [0], [0], "limit"),
        ([Group("A", [1], "other", None, 1)], [0], [0], "rule"),
        ([Group("A", [1], "no_break", None, 0)], [0], [0], "place"),
        ([Group("A", [1], "no_break", None, 1, (-1,))], [0], [0], "blocks"),
        (
            [Group("A", [1], "no_break", None, 1), Group("B", [1], "no_break", None, 1)],
            [0], [0], "place",
        ),
        (
            [Group("A", [1], "no_break", None, 1), Group("A", [1], "no_break", None, 2)],
            [0], [0], "name",
        ),
        ([Group("A", [1, 1], "no_break", None, 1)], [0, 0], [4, 4], "ordered"),
    ],
)
def test_refusals(groups, missing, hours, message):
    with pytest.raises(LoadGroupError, match=message):
        share(groups, missing, hours)


def test_empty_hours_and_empty_groups_are_well_defined():
    empty = share([Group("A", [], "no_break", None, 1)], np.zeros((2, 0)), [])
    assert empty.groups["A"].cut_mw.shape == (2, 0)
    assert_array_equal(empty.groups["A"].hours_missing, [0, 0])
    assert_array_equal(empty.groups["A"].longest_break_hours, [0, 0])
    assert empty.groups["A"].violations == ()
    assert_array_equal(share([], [0, 0], [0, 1]).cut_but_not_missing, [0, 0])
    assert ups_need([], 20).mw == 0


def test_ups_and_two_class_refusals():
    with pytest.raises(LoadGroupError, match="length"):
        two_classes([1, 2], [1])
    with pytest.raises(LoadGroupError, match="nonnegative"):
        two_classes([1], [-1])
    with pytest.raises(LoadGroupError, match="supply_ready_s"):
        ups_need([], -1)
    with pytest.raises(LoadGroupError, match="margin"):
        ups_need([], 1, np.nan)
