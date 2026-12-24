"""E4-40, E4-56: the shares of failures that take several units at once."""

from __future__ import annotations

import pytest

from services.adequacy import joint_unit_failures as juf

ENDS = [(mode, high) for mode in ("start", "run") for high in (False, True)]


@pytest.mark.parametrize("mode, high", ENDS)
@pytest.mark.parametrize("m", [1, 2, 5, 8, 12])
def test_a_units_own_total_stays(m, mode, high):
    got = juf.joint_shares(m, mode, high=high)
    assert sum(k * x for k, x in got.by_size.items()) == pytest.approx(m)
    assert got.group == min(m, 8) and max(got.by_size) == m
    assert min(got.by_size.values()) > 0.0


def test_two_sets_by_hand():
    """0.0138 of the events take both: of 1.0138 failed units 0.0276 fail together."""
    got = juf.joint_shares(2, "run")
    assert got.by_size[1] == pytest.approx(2 * 0.9862 / 1.0138)
    assert got.by_size[2] == pytest.approx(2 * 0.0138 / 1.0138)
    assert got.of_one() == ((2, pytest.approx(0.0276 / 1.0138)),)


def test_one_unit_shares_nothing():
    got = juf.joint_shares(1, "start")
    assert got.by_size == {1: 1.0} and got.of_one() == ()


@pytest.mark.parametrize("mode", ["start", "run"])
@pytest.mark.parametrize("m", range(2, 9))
def test_the_upper_end_has_more_of_every_size(m, mode):
    mean, high = (
        dict(juf.joint_shares(m, mode, high=h).of_one()) for h in (False, True)
    )
    assert all(high[k] > mean[k] for k in mean)
    # Even with every figure at its upper end most failures stay alone.
    assert sum(high.values()) < 0.2


def test_what_is_no_plant_is_refused():
    for m in (0, 2.5):
        with pytest.raises(ValueError):
            juf.joint_shares(m, "run")
    with pytest.raises(KeyError):
        juf.joint_shares(2, "stop")


def test_what_takes_all_of_the_largest_group_takes_the_whole_plant():
    """A unit of a larger plant meets each kind of failure as often as one of eight."""
    eight, twelve = (dict(juf.joint_shares(m, "run").of_one()) for m in (8, 12))
    assert twelve.pop(12) == pytest.approx(eight.pop(8))
    assert twelve == pytest.approx(eight)


@pytest.mark.parametrize("mode", ["start", "run"])
@pytest.mark.parametrize("m", [2, 4, 8, 12])
def test_the_lower_end_has_less_of_every_size(m, mode):
    low, mean = (dict(juf.joint_shares(m, mode, low=x).of_one()) for x in (True, False))
    assert all(low[k] < mean[k] for k in mean)
    with pytest.raises(ValueError):
        juf.joint_shares(m, mode, low=True, high=True)
