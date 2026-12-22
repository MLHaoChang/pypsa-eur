# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The search of the integrated design finds what trying every set finds, and says when it cannot know."""

import itertools
import random
from dataclasses import dataclass

import pytest

from services.integrated_design import contracts as C
from services.integrated_design.search import Offer, offers, search

ASSUMED = C.Source(C.ASSUMED, "test")


@dataclass(frozen=True)
class Est:
    """A mean known exactly, with a range that shrinks with the draws."""

    mean: float
    half: float
    batches: int
    path: tuple = ()

    low = property(lambda s: max(0.0, s.mean - s.half / s.batches**0.5))
    high = property(lambda s: s.mean + s.half / s.batches**0.5)

    def mean_of(self, k):
        return self.path[k - 1] if self.path else self.mean


def cand(cid, capex, top):
    return C.Candidate(
        cid,
        cid,
        "Generator",
        "generator",
        1.0,
        "MW",
        top,
        capex,
        capex / 10,
        0.03,
        24.0,
        {"capex_eur": ASSUMED},
    )


class Judge:
    def __init__(self, value, half=0.0):
        self.value, self.half, self.calls = value, half, []

    def __call__(self, units, batches):
        self.calls.append((units, batches))
        return Est(self.value(units), self.half, batches)

    @property
    def seen(self):
        return {u for u, _ in self.calls}


def brute(sets, value, limit):
    return next((o for o in sets if value(o.units) <= limit), None)


@pytest.mark.parametrize("seed", range(40))
def test_the_search_finds_the_brute_force_optimum(seed):
    """Random costs and random shortfalls, half of them with a set that more units make worse."""
    rnd = random.Random(seed)
    sets = offers(
        [cand(c, rnd.uniform(1, 9), rnd.randint(1, 3)) for c in ("a", "b", "c")]
    )
    gain = {c: rnd.uniform(0.2, 0.9) for c in "abc"}

    def value(u):
        out = 60.0
        for c, k in u.counts.items():
            out *= gain[c] ** k
        return out

    judge = Judge(value)
    for limit in (55.0, 20.0, 5.0, 1.0):
        want = brute(sets, value, limit)
        got = search(sets, judge, limit, 4)
        if want is None:
            assert got.outcome == C.UNREACHABLE
            assert got.chosen.units == max(sets, key=lambda o: o.capex_eur).units
        else:
            assert got.chosen == want
            assert got.outcome == C.PROVEN
        assert not got.full_search


def test_a_miss_rules_out_every_smaller_set():
    sets = offers([cand("a", 1.0, 5), cand("b", 100.0, 1)])
    judge = Judge(lambda u: 1.0 if u.counts.get("b") else 50.0)
    got = search(sets, judge, 3.0, 4)
    assert (got.chosen.units, got.outcome) == (C.UnitSet({"b": 1}), C.PROVEN)
    assert C.UnitSet({"a": 5}) in judge.seen
    assert not any(C.UnitSet({"a": k}) in judge.seen for k in range(1, 5))


@pytest.mark.parametrize("seed", range(20))
def test_when_more_units_make_it_worse_every_set_is_tried(seed):
    """The shortfall is random, so the shortcut is wrong; what the search sees decides, and brute force agrees."""
    rnd = random.Random(seed)
    sets = offers([cand("a", 2.0, 3), cand("b", 3.0, 2)])
    table = {o.units: rnd.uniform(0, 10) for o in sets}
    table[C.UnitSet()] = 6.0
    table[max(sets, key=lambda o: sum(o.units.counts.values())).units] = 9.0
    judge = Judge(table.__getitem__)
    got = search(sets, judge, 4.0, 4)
    want = brute(sets, table.__getitem__, 4.0)
    assert got.full_search
    assert judge.seen == set(table)
    if want is None:
        assert got.outcome == C.UNREACHABLE
    else:
        assert (got.chosen, got.outcome) == (want, C.PROVEN)


def test_one_fewer_of_a_unit_can_show_that_the_shortcut_was_wrong():
    """A and b together miss, which rules out a alone; but a alone reaches the goal."""
    sets = offers([cand("a", 1.0, 1), cand("b", 5.0, 1), cand("c", 9.0, 1)])
    good = ("abc", "ac", "a")
    judge = Judge(lambda u: 1.0 if "".join(u.counts) in good else 9.0)
    got = search(sets, judge, 3.0, 1)
    assert got.full_search
    assert (got.chosen.units, got.outcome) == (C.UnitSet({"a": 1}), C.PROVEN)


def test_a_site_that_reaches_the_goal_needs_no_upgrade():
    sets = offers([cand("a", 1.0, 3)])
    judge = Judge(lambda u: 1.0)
    got = search(sets, judge, 3.0, 4)
    assert (got.chosen.units, got.outcome) == (C.UnitSet(), C.NOT_NEEDED)
    assert judge.seen == {C.UnitSet()}


def test_draws_are_added_until_the_range_settles_the_goal():
    sets = offers([cand("a", 1.0, 1)])
    judge = Judge(lambda u: 2.0 if u.counts else 9.0, half=2.0)
    got = search(sets, judge, 3.0, 64)
    assert got.outcome == C.PROVEN
    assert [b for u, b in judge.calls if u.counts] == [1, 2, 4]


@pytest.mark.parametrize("cheap,dear", [(3.1, 1.0), (2.9, 1.0)])
def test_a_cheaper_set_the_draws_cannot_settle_leaves_the_choice_undecided(cheap, dear):
    sets = offers([cand("a", 1.0, 2)])
    value = {0: 50.0, 1: cheap, 2: dear}
    judge = Judge(lambda u: value[u.counts.get("a", 0)], half=2.0)
    got = search(sets, judge, 3.0, 8)
    assert got.outcome == C.UNDECIDED
    assert got.chosen.units.counts["a"] == (2 if cheap > 3.0 else 1)
    assert max(b for _, b in judge.calls) == 8


def test_an_unsettled_miss_of_the_largest_set_is_undecided_not_unreachable():
    sets = offers([cand("a", 1.0, 1)])
    judge = Judge(lambda u: 3.1 if u.counts else 9.0, half=2.0)
    assert search(sets, judge, 3.0, 8).outcome == C.UNDECIDED
    assert search(sets, judge, 3.0, 8).chosen.units == C.UnitSet({"a": 1})


def test_an_open_miss_that_a_larger_settled_miss_covers_does_not_matter():
    sets = offers([cand("a", 1.0, 1), cand("b", 5.0, 1)])
    value = {(): 9.0, ("a",): 4.0, ("b",): 1.0, ("a", "b"): 0.5}
    judge = Judge(lambda u: value[tuple(u.counts)], half=0.5)
    assert search(sets, judge, 3.0, 8).outcome == C.PROVEN


def test_sets_are_compared_over_the_same_draws():
    """The large set got four batches, the others one. Over the first batch it is not worse."""
    big = C.UnitSet({"a": 1, "b": 1})

    def judge(units, batches):
        if units == big:
            means = (5.9, 4.5, 3.4, 2.0)
            return Est(means[batches - 1], 1.0, batches, means[:batches])
        return Est(6.0, 0.0, 1, (6.0,))

    sets = offers([cand("a", 1.0, 1), cand("b", 5.0, 1)])
    got = search(sets, judge, 3.0, 4)
    assert (got.chosen.units, got.full_search) == (big, False)


def test_one_fewer_of_every_chosen_unit_is_simulated():
    sets = offers([cand("a", 1.0, 3), cand("b", 5.0, 2)])
    judge = Judge(lambda u: 30.0 - 9 * u.counts.get("a", 0) - 5 * u.counts.get("b", 0))
    got = search(sets, judge, 3.0, 4)
    tried = {o.units for o, _ in got.tried}
    for cid, k in got.chosen.units.counts.items():
        assert C.UnitSet({**got.chosen.units.counts, cid: k - 1}) in tried


def test_the_sets_start_from_what_first_dimensioning_adds():
    cands = [cand("a", 1.0, 2), cand("b", 5.0, 1)]
    sets = offers(cands, {"a": 1})
    assert [o.units.counts for o in sets] == [
        {"a": 1},
        {"a": 2},
        {"a": 1, "b": 1},
        {"a": 2, "b": 1},
    ]
    assert sets[-1] == Offer(C.UnitSet({"a": 2, "b": 1}), 7.0, 0.7)
    assert len(offers(cands)) == len(list(itertools.product(range(3), range(2))))


def test_the_tried_sets_come_cheapest_first():
    sets = offers([cand("a", 1.0, 3), cand("b", 5.0, 2)])
    judge = Judge(lambda u: 30.0 - 9 * u.counts.get("a", 0) - 5 * u.counts.get("b", 0))
    got = search(list(reversed(sets)), judge, 3.0, 4)
    costs = [o.capex_eur for o, _ in got.tried]
    assert costs == sorted(costs)
