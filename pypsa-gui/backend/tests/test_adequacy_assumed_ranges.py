# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""ASSUMED-RANGE-1: units without published failure data run at a good and a bad end (``assumed_ranges``)."""

from __future__ import annotations

import itertools
import math

import pytest

from services.adequacy import assumed_ranges as A

LOW, HIGH = A.End(1.0, 10.0), A.End(4.0, 100.0)


def _rng(good=LOW, bad=HIGH):
    return A.Range(good=good, bad=bad)


def _hours(ends):
    """Hours a year with every unit out, for units that stand in for each other."""
    return 8760.0 * math.prod(0.0 if e is None else e.out for e in ends.values())


def _series(ends):
    """Hours a year with any unit out, for units that all have to run."""
    return 8760.0 * (
        1.0 - math.prod(1.0 if e is None else 1.0 - e.out for e in ends.values())
    )


def _run(model, spread=0.0):
    def run(ends):
        h = model(ends)
        return {"lole_ci": [h - spread, h + spread], "eue_ci": [2 * h, 3 * h], "h": h}

    return run


def _judge(goal):
    def judge(r):
        lo, hi = r["lole_ci"]
        return "pass" if hi <= goal else "fail" if lo > goal else "inconclusive"

    return judge


def _bracket(model, units, goal, *, spread=0.0, harms=None, **kw):
    seen = []

    def run(ends):
        seen.append(dict(ends))
        return _run(model, spread)(ends)

    out = A.bracket(
        run,
        units,
        judge=_judge(goal),
        failing_helps=dict.fromkeys(units, False) if harms is None else harms,
        **kw,
    )
    return out, seen


def test_an_end_is_the_share_of_the_year_out():
    assert HIGH.out == pytest.approx(400.0 / 8760.0)
    assert A.End(0.0, 0.0).out == 0.0


def test_a_rate_per_running_hour_leaves_room_for_the_repairs():
    # 6.2 failures in 8,760 h of running with 1,687 h each would be more than a year out.
    end = A.End.per_running_hours(1417.0, 1687.0)
    assert end.out == pytest.approx(1687.0 / (1417.0 + 1687.0))
    assert end.hours_to_repair == 1687.0
    for wrong in (0.0, -1.0, math.inf):
        with pytest.raises(A.AssumedRangeError):
            A.End.per_running_hours(wrong, 10.0)


@pytest.mark.parametrize(
    "rate, hours",
    [(-1.0, 5.0), (1.0, -5.0), (math.nan, 5.0), (100.0, 100.0), (1.0, 0.0)],
)
def test_an_end_that_cannot_be_is_refused(rate, hours):
    with pytest.raises(A.AssumedRangeError):
        A.End(rate, hours)


@pytest.mark.parametrize("bad", [A.End(0.5, 100.0), A.End(4.0, 5.0)])
def test_a_bad_end_better_than_the_good_end_is_refused_with_the_reason(bad):
    with pytest.raises(A.AssumedRangeError, match="better than the good end"):
        _rng(bad=bad)


def test_the_range_runs_from_all_good_to_all_bad():
    units = {"a": _rng(), "b": _rng(good=A.End(2.0, 20.0))}
    out, seen = _bracket(_series, units, 1e4, spread=1.0)
    assert seen == [{"a": HIGH, "b": HIGH}, {"a": LOW, "b": A.End(2.0, 20.0)}]
    good, bad = _series(seen[1]), _series(seen[0])
    assert out.verdict == "pass" and out.cause is None and out.deciding == ()
    assert out.result["h"] == bad  # the bad end is the result shown
    assert out.result["lole_ci"] == pytest.approx([good - 1.0, bad + 1.0])
    assert out.result["eue_ci"] == pytest.approx([2 * good, 3 * bad])
    assert _bracket(_series, units, 1.0)[0].verdict == "fail"


def test_a_goal_between_the_ends_names_the_unit_that_decides():
    units = {"mill": _rng(), "pump": _rng(bad=A.End(1.0, 11.0))}
    out, seen = _bracket(_series, units, 100.0)
    assert (out.verdict, out.cause) == ("inconclusive", "units")
    assert out.deciding == (("mill",),)
    assert len(seen) == 6  # two ends, and each unit turned both ways


def test_two_units_that_only_change_it_together_are_several():
    # Short as soon as two of the three are at their bad end.
    units = {x: _rng() for x in "abc"}

    def model(ends):
        return 100.0 if sum(e == HIGH for e in ends.values()) >= 2 else 0.0

    out, _ = _bracket(model, units, 50.0, alike=lambda name: name)
    assert (out.verdict, out.cause, out.deciding) == ("inconclusive", "several", ())


def test_alike_units_are_turned_once_and_named_together():
    units = {"mill 1": _rng(), "mill 2": _rng(), "pump": _rng(bad=A.End(1.0, 11.0))}
    out, seen = _bracket(_series, units, 500.0, alike=lambda name: name.split()[0])
    assert len(seen) == 2 + 2 * 2
    assert out.deciding == (("mill 1", "mill 2"),)


def test_too_few_draws_is_the_cause_and_no_unit_is_named():
    # The bad end is not decided by itself: its range holds the goal.
    units = {"mill": _rng()}
    out, seen = _bracket(_series, units, 399.0, spread=5.0)
    assert (out.verdict, out.cause, out.deciding) == ("inconclusive", "draws", ())
    assert len(seen) == 2


def test_a_turn_that_is_not_decided_by_itself_blames_nobody():
    units = {"a": _rng(), "b": _rng(bad=A.End(1.0, 11.0))}

    def judge(r):
        return {4: "fail", 3: "inconclusive", 2: "inconclusive", 1: "pass"}[r["rank"]]

    def run(ends):
        a, b = ends["a"] == HIGH, ends["b"] != LOW
        rank = 4 if a and b else 1 if not (a or b) else 3
        return {"lole_ci": [rank, rank], "rank": rank}

    out = A.bracket(run, units, judge=judge, failing_helps={"a": False, "b": False})
    assert (out.verdict, out.cause, out.deciding) == ("inconclusive", "not_looked", ())


def test_turns_that_do_not_fit_the_time_name_nobody():
    units = {"mill": _rng(), "pump": _rng(bad=A.End(1.0, 11.0))}
    left = itertools.chain([True, True], itertools.repeat(False))
    out, seen = _bracket(_series, units, 100.0, time_left=lambda: next(left))
    assert len(seen) == 4
    assert (out.verdict, out.cause, out.deciding) == ("inconclusive", "not_looked", ())


def test_a_unit_without_a_bad_end_is_not_decided_however_good_the_rest():
    units = {"mill": _rng(), "tank": _rng(bad=None)}
    out, seen = _bracket(_series, units, 1e9)
    assert (out.verdict, out.cause, out.deciding) == (
        "inconclusive",
        "no_bad_end",
        (("tank",),),
    )
    # The figure at the good end is still shown, and says it is no upper end.
    assert seen == [{"mill": HIGH, "tank": LOW}, {"mill": LOW, "tank": LOW}]
    # A goal missed even so is missed.
    assert _bracket(_series, units, 1.0)[0].verdict == "fail"


def test_failing_that_helps_the_goal_has_never_failing_as_its_bad_end():
    # A mill that fails uses less power: more failures, fewer hours short.
    units = {"mill": _rng(), "genset": _rng()}

    def model(ends):
        mill = 0.0 if ends["mill"] is None else ends["mill"].out
        return 8760.0 * ends["genset"].out * (1.0 - mill)

    out, seen = _bracket(model, units, 1e4, harms={"mill": True, "genset": False})
    assert seen == [{"mill": None, "genset": HIGH}, {"mill": HIGH, "genset": LOW}]
    assert out.result["lole_ci"] == pytest.approx([10.0 * (1 - HIGH.out), 400.0])


def test_the_direction_has_no_default():
    with pytest.raises(A.AssumedRangeError, match="mill"):
        A.bracket(_run(_series), {"mill": _rng()}, judge=_judge(1.0), failing_helps={})


def test_unlike_stores_turn_every_unit_and_the_range_takes_all_runs():
    # A made-up fleet that is worst with a good and b bad: no order between the ends.
    units = {"a": _rng(), "b": _rng(good=A.End(2.0, 20.0))}

    def model(ends):
        return 300.0 if ends["a"] == LOW and ends["b"] == HIGH else 100.0

    out, seen = _bracket(model, units, 200.0, turn_all=True)
    assert len(seen) == 6
    assert out.result["lole_ci"] == [100.0, 300.0]
    assert (out.verdict, out.cause) == ("inconclusive", "units")
    out, _ = _bracket(model, units, 500.0, turn_all=True)
    assert out.verdict == "pass" and out.proven is False
    assert _bracket(model, units, 500.0)[0].proven is True
    # Without all the turns there is no answer at all.
    out, _ = _bracket(model, units, 500.0, turn_all=True, time_left=lambda: False)
    assert (out.verdict, out.cause) == ("inconclusive", "not_looked")
