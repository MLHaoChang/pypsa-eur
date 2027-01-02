"""Check enqueue order and elapsed seconds without starting a solve."""

from __future__ import annotations

import pytest

from services.scenario_order import Run, ScenarioOrderError, move, schedule


def example_runs():
    return tuple(
        Run(name, name, None, minutes * 60)
        for name, minutes in zip("ABCDE", (10, 8, 6, 4, 2), strict=True)
    )


def test_fifo_two_lanes_and_lowest_lane_tie():
    runs = example_runs()
    plan = schedule(iter(runs), at_once=2)

    # A ends at minute 10 and B at 8, so C starts at 8 and D at 10.
    # C and D both end at 14. E takes lane zero and ends at 16.
    assert plan.sequence == ("A", "B", "C", "D", "E")
    assert list(plan.slots.items()) == [
        ("A", (0, 0, 600)),
        ("B", (1, 0, 480)),
        ("C", (1, 480, 840)),
        ("D", (0, 600, 840)),
        ("E", (0, 840, 960)),
    ]
    assert plan.total_s == 960
    assert plan.notes == ()
    assert schedule(runs, at_once=2) == plan


def test_fifo_keeps_short_run_before_long_run():
    plan = schedule(reversed(example_runs()), at_once=2)

    assert plan.sequence == ("E", "D", "C", "B", "A")
    assert plan.slots["A"] == (0, 480, 1080)
    assert plan.total_s == 1080


def test_user_priority_and_single_lane():
    runs = example_runs()
    # E and D start at zero. C starts when E ends at minute 2.
    # B starts at minute 4 and A starts at 8, finishing at 18.
    priority = schedule(runs, priority=iter("EDCBA"), at_once=2)
    assert priority.sequence == ("E", "D", "C", "B", "A")
    assert priority.total_s == 1080
    assert priority.slots["C"] == (0, 120, 480)
    assert priority.slots["B"] == (1, 240, 720)
    assert priority.slots["A"] == (0, 480, 1080)

    serial = schedule(runs)
    assert serial.sequence == ("A", "B", "C", "D", "E")
    assert list(serial.slots.values()) == [
        (0, 0, 600),
        (0, 600, 1080),
        (0, 1080, 1440),
        (0, 1440, 1680),
        (0, 1680, 1800),
    ]
    assert serial.total_s == 1800


def test_ready_runs_follow_input_order_after_priority():
    runs = (
        Run("child", "Child", "parent", 2),
        Run("other", "Other", "already-finished", 4),
        Run("parent", "Parent", None, 3),
        Run("leaf", "Leaf", "child", 1),
    )
    assert schedule(runs).sequence == ("other", "parent", "child", "leaf")
    assert schedule(runs, priority=("parent",)).sequence == (
        "parent",
        "child",
        "other",
        "leaf",
    )
    assert schedule(runs, priority=("child",)).sequence == (
        "child",
        "other",
        "parent",
        "leaf",
    )
    assert schedule(runs, priority=("child",)).notes == (
        "Child starts before Parent: it can't take over finished steps",
    )
    assert schedule(runs, priority=("parent",)).notes == ()


def test_unknown_duration_uses_median_of_known_estimates():
    runs = (
        Run("unknown", "Pending", None, None),
        Run("a", "A", None, 2),
        Run("b", "B", None, 5),
        Run("c", "C", None, 15),
        Run("d", "D", None, 30),
    )
    plan = schedule(runs)
    assert plan.slots["unknown"] == (0, 0, 10)
    assert plan.total_s == 62
    assert len(plan.notes) == 1
    assert "Pending" in plan.notes[0]
    assert "assumed" in plan.notes[0]
    assert "10" in plan.notes[0]


@pytest.mark.parametrize(
    ("lower", "upper", "midpoint"),
    [
        pytest.param(8e307, 1.2e308, 1e308, id="sum-would-overflow"),
        pytest.param(5e-324, 5e-324, 5e-324, id="halves-would-underflow"),
    ],
)
def test_median_preserves_finite_midpoint_across_float_range(lower, upper, midpoint):
    runs = (
        Run("low", "Low", None, lower),
        Run("high", "High", None, upper),
        Run("unknown", "Pending", None, None),
    )
    plan = schedule(runs, at_once=3)

    assert plan.slots["unknown"] == (2, 0, midpoint)
    assert plan.total_s == upper


def test_no_estimates_keep_enqueue_order_and_no_lane_times():
    runs = (
        Run("child", "Child", "parent", None),
        Run("parent", "Parent", None, None),
    )
    plan = schedule(runs, at_once=2)
    assert plan.sequence == ("parent", "child")
    assert list(plan.slots.items()) == [
        ("parent", (None, None, None)),
        ("child", (None, None, None)),
    ]
    assert plan.total_s is None

    priority_plan = schedule(runs, priority=("child",), at_once=2)
    assert priority_plan.sequence == ("child", "parent")
    assert "Child starts before Parent" in priority_plan.notes[0]


def test_empty_runs_have_no_estimated_duration():
    plan = schedule(())
    assert plan.sequence == ()
    assert plan.slots == {}
    assert plan.total_s is None


def test_zero_estimate_is_known_and_extra_lanes_are_unused():
    plan = schedule((Run("a", "A", None, 0), Run("b", "B", None, None)), at_once=10**6)
    assert plan.slots == {"a": (0, 0, 0), "b": (0, 0, 0)}
    assert plan.total_s == 0
    assert len(plan.notes) == 1 and "B" in plan.notes[0]


@pytest.mark.parametrize("at_once", [0, -1, 1.5])
def test_refuses_invalid_concurrency(at_once):
    with pytest.raises(ScenarioOrderError, match="at_once"):
        schedule(example_runs(), at_once=at_once)


def test_refuses_duplicate_run_id():
    run = Run("again", "Duplicate", None, 1)
    with pytest.raises(ScenarioOrderError, match="again"):
        schedule([run, run])


@pytest.mark.parametrize(
    ("priority", "offending_id"),
    [(["gone"], "gone"), (["A", "A"], "A")],
)
def test_refuses_invalid_priority_by_id(priority, offending_id):
    with pytest.raises(ScenarioOrderError, match=offending_id):
        schedule(example_runs(), priority=priority)


@pytest.mark.parametrize("priority", [(), ("b", "a")])
def test_refuses_parent_loop_even_when_fully_prioritized(priority):
    runs = (Run("a", "A", "b", 4), Run("b", "B", "a", 5))
    with pytest.raises(ScenarioOrderError, match="parent loop"):
        schedule(runs, priority=priority)


def test_refuses_self_parent():
    with pytest.raises(ScenarioOrderError, match="parent loop"):
        schedule((Run("a", "A", "a", None),))


@pytest.mark.parametrize(
    "estimate_s", [-0.01, float("inf"), -float("inf"), float("nan")]
)
def test_refuses_invalid_estimate_by_id(estimate_s):
    with pytest.raises(ScenarioOrderError, match="outlier"):
        schedule((Run("outlier", "Outlier", None, estimate_s),))


@pytest.mark.parametrize(
    "other_estimate",
    [
        pytest.param(10**309 + 2, id="integer-median"),
        pytest.param(1.0, id="mixed-median"),
    ],
)
def test_refuses_integer_estimate_outside_finite_float_range(other_estimate):
    runs = (
        Run("oversized", "Oversized", None, 10**309),
        Run("other", "Other", None, other_estimate),
        Run("missing", "Missing", None, None),
    )
    with pytest.raises(ScenarioOrderError, match="oversized"):
        schedule(runs)


def test_move_uses_final_index_without_mutating_sequence():
    sequence = list("ABCD")
    assert move(sequence, "B", 3) == ("A", "C", "D", "B")
    assert move(sequence, "D", 0) == ("D", "A", "B", "C")
    assert move(sequence, "B", 1) == ("A", "B", "C", "D")
    assert sequence == list("ABCD")


@pytest.mark.parametrize("to", [-1, 4])
def test_move_refuses_out_of_range_index(to):
    with pytest.raises(ScenarioOrderError, match="index"):
        move("ABCD", "B", to)


def test_move_refuses_unknown_id_by_name():
    with pytest.raises(ScenarioOrderError, match="gone"):
        move("ABCD", "gone", 0)
