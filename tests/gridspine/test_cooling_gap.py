"""Cooling outage screen hand cases and monotonic properties."""

import random

import pytest

from gridspine.static.cooling_gap import (
    CoolingPart,
    Range,
    check,
    events,
    gap,
    return_steps,
)


def test_hall_stands_five_minutes_but_cooling_returns_after_eleven():
    chillers = CoolingPart("chillers", 2.0, 0.0, Range(600, 600, 600, "measured"))
    result = check([chillers], 60, Range(300, 300, 300, "measured"))
    assert gap(chillers, 60).seconds == 660
    assert result.status == "missed"
    assert result.too_long_s == 360


def test_ups_bridges_supply_and_only_unbridged_chillers_count():
    pumps = CoolingPart("pumps", 0.2, 120, Range(30, 30, 30, "measured"))
    chillers = CoolingPart("chillers", 2, 30, Range(600, 600, 600, "measured"))
    assert gap(pumps, 60).seconds == 0
    result = check([pumps, chillers], 60, Range(300, 300, 300, "measured"))
    assert result.status == "missed" and result.too_long_s == 330
    assert gap(chillers, 60).seconds == 630


def test_ups_that_ends_at_supply_is_still_a_bridge():
    part = CoolingPart("chiller", 2, 60, Range(600, 600, 600, "measured"))
    bridged = gap(part, 60)
    assert bridged.seconds == 0
    assert bridged.returned_s == 60


def test_unknown_restart_is_not_decided_even_with_known_hall_hold_up():
    part = CoolingPart("chiller", 2, 0, None)
    result = check([part], 60, Range(300, 300, 300, "measured"))
    assert result.status == "not decided"
    assert "restart time" in result.reason


def test_missing_hall_hold_up_is_not_decided_with_known_restart():
    part = CoolingPart("chiller", 2, 0, Range(600, 600, 600, "measured"))
    result = check([part], 60, None)
    assert result.status == "not decided"
    assert "stands time" in result.reason


def test_overlapping_ranges_and_missing_time_are_not_decided():
    part = CoolingPart("chillers", 2, 0, Range(600, 600, 600, "measured"))
    uncertain = check([part], 60, Range(300, 600, 900, "measured"))
    missing = check([CoolingPart("chillers", 2, 0, None)], 60, None)
    assert uncertain.status == "not decided" and "stands" in uncertain.reason
    assert (
        missing.status == "not decided"
        and "restart" in missing.reason
        and "stands" in missing.reason
    )


def test_longer_restart_and_later_supply_never_reduce_gap_seeded():
    rng = random.Random(152)
    for _ in range(300):
        ups, restart, supply = (rng.uniform(0, 600) for _ in range(3))
        part = CoolingPart("unit", 1, ups, Range(restart, restart, restart, "measured"))
        base = gap(part, supply).seconds
        assert (
            gap(
                CoolingPart(
                    "unit",
                    1,
                    ups,
                    Range(restart + 1, restart + 1, restart + 1, "measured"),
                ),
                supply,
            ).seconds
            >= base
        )
        assert gap(part, supply + 1).seconds >= base


def test_parts_order_does_not_change_decision_and_return_steps_follow_it_load():
    a = CoolingPart("a", 1, 0, Range(10, 10, 10, "source"))
    b = CoolingPart("b", 2, 20, Range(100, 100, 100, "source"))
    stands = Range(50, 50, 50, "source")
    assert check([a, b], 30, stands) == check([b, a], 30, stands)
    assert return_steps([a, b], 30) == [(40, 1.0), (130, 2.0)]
    assert return_steps([CoolingPart("on", 1, 40, Range(1, 1, 1, "source"))], 30) == []


def test_events_keep_island_and_grid_transfer_gaps_separate():
    part = CoolingPart("chiller", 1, 0, Range(600, 600, 600, "source"))
    transitions = events(60, 120, [part])
    assert [row["gap_s"] for row in transitions] == [660, 720]
    assert [row["event"] for row in transitions] == ["island", "grid"]


def test_event_without_a_break_is_explicitly_reported():
    part = CoolingPart("chiller", 1, 60, Range(600, 600, 600, "source"))
    transition = events(60, 60, [part])
    assert [row["gap_s"] for row in transition] == [0, 0]
    assert all(row["note"] == "no cooling break" for row in transition)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"low": 2, "value": 1, "high": 3, "source": "ok"},
        {"low": 0, "value": 0, "high": 1, "source": ""},
        {"low": 0, "value": float("nan"), "high": 1, "source": "ok"},
    ],
)
def test_invalid_ranges_are_refused(kwargs):
    from gridspine.static.cooling_gap import CoolingGapError

    with pytest.raises(CoolingGapError):
        Range(**kwargs)


def test_invalid_part_and_supply_values_are_refused():
    from gridspine.static.cooling_gap import CoolingGapError

    with pytest.raises(CoolingGapError, match="MW"):
        CoolingPart("bad", float("inf"), 0, None)
    part = CoolingPart("ok", 1, 0, None)
    with pytest.raises(CoolingGapError, match="supply time"):
        gap(part, -1)
    with pytest.raises(CoolingGapError, match="supply time"):
        gap(part, float("nan"))


def test_missing_restart_explanation_is_independent_of_part_order():
    parts = [CoolingPart("pumps", 1, 0, None), CoolingPart("chillers", 2, 0, None)]
    stands = Range(300, 300, 300, "measured")
    forward = check(parts, 60, stands)
    assert forward == check(list(reversed(parts)), 60, stands)
    assert forward.reason == "missing restart time for chillers, pumps"


def test_overlap_identifies_the_uncertain_input():
    fixed_restart = CoolingPart("chillers", 2, 0, Range(300, 300, 300, "measured"))
    variable_restart = CoolingPart("chillers", 2, 0, Range(200, 300, 400, "measured"))
    fixed_stands = Range(350, 350, 350, "measured")
    variable_stands = Range(250, 350, 450, "measured")
    assert check([fixed_restart], 60, variable_stands).reason == (
        "the range for how long the hall stands overlaps the longest cooling gap"
    )
    assert check([variable_restart], 60, fixed_stands).reason == (
        "restart time range crosses hall hold-up"
    )
    assert check([variable_restart], 60, variable_stands).status == "not decided"


def test_numeric_inputs_use_their_validated_values():
    part = CoolingPart("chillers", "2", "1", Range("2", "10", "12", "measured"))
    assert gap(part, "10").seconds == 19.0
    assert return_steps([part], "10") == [(20.0, 2.0)]


def test_no_entered_cooling_loads_is_not_a_pass():
    result = check([], 60, Range(300, 300, 300, "measured"))
    assert (result.status, result.gap_s, result.reason) == (
        "not decided",
        None,
        "no cooling loads entered",
    )
    for event in events(60, 20, []):
        assert event["gap_s"] is None
        assert event["note"] == "no cooling loads entered"


def test_known_lower_bound_still_misses_when_a_restart_is_missing():
    hall = Range(200, 250, 300, "measured")
    chiller = CoolingPart("chiller", 2, 0, Range(600, 600, 600, "measured"))
    pumps = CoolingPart("pumps", 1, 0, None)
    result = check([chiller, pumps], 60, hall)
    assert result.status == "missed" and result.gap_s == 660
    assert "restart time for pumps" in result.reason

    unknown_only = check([pumps], 400, hall)
    assert unknown_only.status == "missed" and unknown_only.gap_s == 400
    assert "restart time for pumps" in unknown_only.reason


def test_bridged_cooling_needs_no_hold_up_while_unknown_events_stay_unknown():
    bridged = CoolingPart("chiller", 2, 120, None)
    result = check([bridged], 60, None)
    assert (result.status, result.gap_s) == ("met", 0.0)

    unknown = CoolingPart("pumps", 1, 0, None)
    for event in events(60, 20, [unknown]):
        assert event["gap_s"] is None
        assert "cooling gap is not known" in event["note"]
