"""The search for the cheapest set of units: against brute force, and its draws."""

from __future__ import annotations

import dataclasses
import itertools
import random

import pytest

from services.integrated_design import contracts as C
from services.integrated_design import search as S
from tests.test_integrated_design_contracts import (
    GOAL,
    ISLAND,
    NOTHING,
    OFFER,
    candidate,
    index,
    result,
    row,
)

R = dataclasses.replace
HELD = C.LimitCheck("island", C.HELD)
BREAKS = C.LimitCheck("island", C.BROKEN, "It runs 6 h.")


class Judge:
    """A set's true hours short a year; its range is ``spread`` wide after one look and shrinks with every look. The
    confirmation gives ``again`` where it has a value for the set."""

    def __init__(self, hours, spread=0.0, goal=GOAL, again=None, more=None):
        self.hours, self.spread, self.goal = hours, spread, goal
        self.again, self.more = again or {}, more or (lambda _u: {})
        self.looks, self.confirmed = {}, []

    def _row(self, units, hours, half, draws):
        half = max(half, 1e-6)
        figure = index(hours, max(hours - half, 0.0), hours + half, draws=draws)
        return row(units, figure, goal=self.goal, **self.more(units))

    def look(self, units, looks):
        assert looks == self.looks.get(units, 0) + 1
        self.looks[units] = looks
        draws = C.Draws(looks * S.DRAWS_A_LOOK, 1, 0.95, S.LOOKS)
        return self._row(units, self.hours[units], self.spread / looks, draws)

    def confirm(self, units):
        self.confirmed.append(units)
        hours = self.again.get(units, self.hours[units])
        draws = C.Draws(S.CONFIRMING_DRAWS, 2, 0.95, 1)
        return self._row(units, hours, 0.0, draws)


def offered(candidates):
    counts = itertools.product(*(range(c.max_units + 1) for c in candidates))
    return [
        C.UnitSet({c.id: k for c, k in zip(candidates, n, strict=True)}) for n in counts
    ]


def test_the_search_finds_what_brute_force_finds():
    """Hours at random, so more units are often worse, which a shortcut would get wrong. Each result is a valid one."""
    seen = set()
    for seed in range(120):
        rng = random.Random(seed)
        price = {"g": rng.randint(1, 9), "b": rng.randint(1, 9), "t": rng.randint(1, 9)}
        offer = tuple(
            candidate(c, capex_eur=float(p), max_units=rng.randint(1, 3))
            for c, p in price.items()
        )
        scale = rng.choice([4.0, 12.0])
        hours = {u: rng.uniform(0.1, scale) for u in offered(offer)}

        def cost(units, price=price):
            return sum(price[c] * k for c, k in units.counts.items())

        judge = Judge(hours, more=lambda u, cost=cost: {"capex": float(cost(u))})
        up = S.search(GOAL, offer, judge)
        assert up.of == up.count == len(hours)
        good = [cost(u) for u, h in hours.items() if h <= 3.0]
        if good:
            assert hours[up.row.units] <= 3.0 and cost(up.row.units) == min(good)
            assert up.outcome == (C.PROVEN if up.row.units.counts else C.NOT_NEEDED)
            assert judge.confirmed == [up.row.units]
        else:
            assert up.outcome == C.UNREACHABLE and not judge.confirmed
            assert hours[up.row.units] == min(hours.values())
        seen.add(up.outcome)
        assert result(up=up, candidates=offer).upgrade is up
    assert seen == {C.PROVEN, C.NOT_NEEDED, C.UNREACHABLE}


HOURS = dict(zip(offered(OFFER), itertools.repeat(9.0)))
G, B = C.UnitSet({"g": 1}), C.UnitSet({"b": 1})


def test_only_the_undecided_sets_get_more_draws_and_never_more_than_planned():
    judge = Judge({**HOURS, G: 2.0, B: 3.0}, spread=2.5)
    up = S.search(GOAL, OFFER, judge)
    # 9 h is decided at once, 2 h when the range has shrunk to 1 h, and 3 h never.
    assert judge.looks == {**dict.fromkeys(HOURS, 1), G: 3, B: S.LOOKS}
    # The battery is cheaper and may do.
    assert up.row.units == G and up.outcome == C.UNDECIDED


def test_a_figure_that_no_draw_can_decide_gets_no_more_draws():
    def more(units):
        return {"dispatch": C.NOT_SERVED, "dispatch_reason": "no plan"}

    judge = Judge(dict.fromkeys(HOURS, 3.0), spread=1.0, more=more)
    up = S.search(GOAL, OFFER, judge)
    assert set(judge.looks.values()) == {1} and up.outcome == C.UNREACHABLE
    # It reaches the goal, and whether it holds the project's limit nobody judged.
    unknown = (C.LimitCheck("island", C.NOT_JUDGED, "no study"),)
    judge = Judge(dict.fromkeys(HOURS, 1.0), more=lambda _u: {"limits": unknown})
    assert S.search(GOAL, OFFER, judge).outcome == C.UNDECIDED
    assert set(judge.looks.values()) == {1} and not judge.confirmed


def test_fresh_draws_that_disagree_leave_it_undecided_and_the_search_stays():
    dearer = C.UnitSet({"g": 1, "b": 1})
    judge = Judge({**HOURS, G: 2.9, dearer: 0.1}, again={G: 3.2})
    up = S.search(GOAL, OFFER, judge)
    assert up.row.units == G and judge.confirmed == [G]
    assert up.outcome == C.UNDECIDED
    assert up.answer.goal_state == C.NOT_REACHED
    assert result(up=up).upgrade is up


def test_the_projects_limits_bind_and_the_cheapest_without_them_is_shown():
    both = C.UnitSet({"g": 1, "b": 1})
    judge = Judge(
        {**HOURS, B: 1.0, both: 1.0},
        more=lambda u: {"limits": (HELD if u.counts.get("g") else BREAKS,)},
    )
    up = S.search(GOAL, OFFER, judge)
    assert up.row.units == both and up.outcome == C.PROVEN
    assert up.simulated[up.without_limits].units == B
    assert result(up=up, limits=(ISLAND,)).upgrade is up
    # A set that breaks the limit gets its draws too, or it would not be known that it is the cheapest one.
    judge.spread, judge.looks = 2.5, {}
    up = S.search(GOAL, OFFER, judge)
    assert judge.looks[B] == 2 and up.simulated[up.without_limits].units == B


def test_the_nearest_set_holds_the_limits_when_one_does():
    hours = {**HOURS, B: 4.0, G: 5.0, NOTHING: 6.0}

    def found(holding):
        def more(u):
            return {"limits": (HELD if u in holding else BREAKS,)}

        up = S.search(GOAL, OFFER, Judge(hours, more=more))
        assert up.outcome == C.UNREACHABLE and up.confirmed is None
        assert result(up=up, limits=(ISLAND,)).upgrade is up
        return up.row.units

    assert found({G, NOTHING}) == G
    assert found(set()) == B


def test_a_search_with_a_measured_limit_leaves_out_the_dearest():
    judge = Judge({**HOURS, C.UnitSet({"g": 2, "b": 1}): 1.0})
    limit = C.SearchLimit(4, "90 s a set")
    up = S.search(GOAL, OFFER[::-1], judge, limit)
    assert (up.count, up.of, up.limit) == (4, 6, limit)
    assert up.outcome == C.UNDECIDED
    assert max(r.capex_eur for r in up.simulated) == 14.0
    # What is left out costs more than the answer, so the answer stands.
    up = S.search(GOAL, OFFER, Judge({**HOURS, G: 1.0}), limit)
    assert up.outcome == C.PROVEN and up.count == 4
    # A limit that nothing reaches is not named.
    assert S.search(GOAL, OFFER, Judge(HOURS), C.SearchLimit(6, "x")).limit is None


def test_the_sets_come_cheapest_first_and_are_not_listed_in_advance():
    for seed in range(20):
        rng = random.Random(seed)
        prices = {c: rng.choice([None, 0.001, 0.0, 1.0, 2.0, 2.5]) for c in "abcd"}
        offer = tuple(
            candidate(
                c, capex_eur=p, annual_cost_eur=None if p is None else 1.0, max_units=3
            )
            for c, p in prices.items()
        )
        want = sorted(offered(offer), key=lambda u, p=prices: C.capex_key(u, p))
        assert list(S.cheapest_first(offer)) == want
    many = tuple(candidate(f"c{k}", capex_eur=1.0 + k, max_units=30) for k in range(9))
    assert S.on_offer(many) == 31**9
    judge = Judge({C.UnitSet(): 9.0, C.UnitSet({"c0": 1}): 1.0})
    up = S.search(GOAL, many, judge, C.SearchLimit(2, "x"))
    assert up.of == 31**9 and up.row.units.counts == {"c0": 1}


def test_without_a_goal_nothing_is_added():
    goal = C.Goal(C.CAPEX, ())
    up = S.search(goal, OFFER, Judge(dict.fromkeys(HOURS, 1.0), goal=goal))
    assert up.outcome == C.NO_GOAL and up.row.units == NOTHING


def test_a_cancelled_search_has_no_result_and_progress_is_told():
    told = []
    S.search(GOAL, OFFER, Judge(HOURS), on_progress=lambda *x: told.append(x))
    assert told == [(k, 6) for k in range(1, 7)]
    judge, asked = Judge({**HOURS, G: 1.0}), []

    def before_the_confirmation():
        asked.append(1)
        return len(asked) == 7

    with pytest.raises(S.Stopped):
        S.search(GOAL, OFFER, judge, stopped=before_the_confirmation)
    assert len(judge.looks) == 6 and not judge.confirmed
