# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Drawing until the interruptions a year are decided, on the draws of the hours
(integrated design, issue 04).
"""

from __future__ import annotations

import threading

import numpy as np
import pytest

from services.adequacy import enough_draws as E
from services.adequacy import mc
from services.adequacy import outage_frequency as of
from services.adequacy import outage_range as rng
from services.adequacy.interruption_draws import InterruptionDraws
from tests.test_adequacy_outage_frequency import (
    _critical,
    _formula,
    _inputs,
    _outage,
    _rare,
)


def _simulate(hub, _areas, **kw):
    return mc.mc_adequacy(hub, **kw)


def _check(inputs, goal, *, complete=True, **kw):
    """``complete``: as if the upper end held everything."""
    critical = kw.pop("critical", None) or _critical(10.0, 0.0)
    tally = of.Tally(inputs, feeders=kw.pop("feeders", ()), critical=critical, **kw)
    if complete:
        tally.lacks = []
    return InterruptionDraws(tally, goal)


def _draw(inputs, hours, check, **kw):
    return E.draw_plan(_simulate, inputs, hours, also=check, **kw)


#: 6 failures a year of 24 h: 5.9 interruptions and 142 h short.
OFTEN = _inputs([_rare(20.0, 6.0, 24.0)])
TRUE = _formula(6.0, 24.0)


@pytest.mark.parametrize(
    "goal, state", [(3.0 * TRUE, of.REACHED), (0.4 * TRUE, of.MISSED)]
)
def test_the_run_stops_once_both_are_clear(goal, state):
    got = _draw(OFTEN, 1000.0, _check(OFTEN, goal))
    answer = got["interruptions"]["goal"]
    assert (answer["state"], got["goal"]["verdict"]) == (state, "pass")
    assert answer["draws"] <= got["n_samples"] < 16_000
    row = got["interruptions"]["by_period"]["ALL"][of.CUT_LAST]
    assert row["per_year"] == pytest.approx(TRUE, rel=0.4)  # 3 sigma at 500 draws
    assert "stopped" not in answer and "settle_draws" not in answer


def test_near_the_goal_the_interruptions_ask_for_more_draws():
    alone = E.draw_plan(_simulate, OFTEN, 1000.0)
    got = _draw(OFTEN, 1000.0, _check(OFTEN, 1.15 * TRUE))
    assert got["n_samples"] > alone["n_samples"]
    assert got["interruptions"]["goal"]["state"] == of.REACHED
    # The hours were clear before, and their first answer stands.
    for x in ("verdict", "range_h"):
        assert got["goal"][x] == alone["goal"][x]


def test_near_the_goal_the_hours_ask_for_more_draws():
    got = _draw(OFTEN, 170.0, _check(OFTEN, 0.3 * TRUE))
    answer = got["interruptions"]["goal"]
    assert answer["state"] == of.MISSED
    assert answer["draws"] < got["n_samples"]
    assert got["goal"]["verdict"] == "pass"


def test_without_the_check_nothing_changes():
    bare = E.draw_plan(_simulate, OFTEN, 1000.0)
    got = _draw(OFTEN, 1000.0, _check(OFTEN, 0.3 * TRUE))
    assert "interruptions" not in bare
    assert got.pop("interruptions")["n_samples"] == bare["n_samples"]
    assert got == bare


def test_more_draws_are_not_made_for_what_they_do_not_settle():
    # Something is missing in the upper end, and the goal is far above it.
    lacking = _check(OFTEN, 10.0 * TRUE, complete=False)
    got = _draw(OFTEN, 1000.0, lacking)
    answer = got["interruptions"]["goal"]
    assert answer["state"] == of.NOT_DECIDED and got["n_samples"] < 10_000
    assert answer["periods"]["ALL"]["reasons"] == [of.NOT_IN_IT]
    assert "settle_draws" not in answer
    # Short every night of three days if the other load goes first, else once.
    load = np.where(np.arange(168) % 24 < 12, 10.0, 6.0)
    site = _inputs([_rare(4.0, 1e-6, 1.0), _outage((24, 72))], load=load)
    order = _check(site, 78.0, critical=_critical(load - 5.0, 5.0))
    got = _draw(site, 8000.0, order)
    assert got["interruptions"]["goal"]["periods"]["ALL"]["reasons"] == [
        of.ORDER_DECIDES
    ]
    assert got["n_samples"] < 256_000


def test_no_critical_load_is_clear_at_once():
    tally = of.Tally(OFTEN, feeders=())
    got = _draw(OFTEN, 1000.0, InterruptionDraws(tally, 1.0))
    assert got["interruptions"]["goal"]["does_not_apply"] == of.NO_CRITICAL
    assert got["n_samples"] == E.draw_plan(_simulate, OFTEN, 1000.0)["n_samples"]


def test_undecided_at_the_last_look_says_how_many_draws_it_takes():
    got = _draw(OFTEN, 1000.0, _check(OFTEN, 1.05 * TRUE), limit=1000)
    answer = got["interruptions"]["goal"]
    assert answer["state"] == of.NOT_DECIDED and answer["draws"] == 1000
    assert answer["periods"]["ALL"]["reasons"] == [rng.RANGE_HOLDS_GOAL]
    n = answer["settle_draws"]
    assert n > 4000 and n % 1000 == 0


def test_a_stop_keeps_the_last_look_and_says_so():
    stop = threading.Event()
    check = _check(OFTEN, 1.02 * TRUE)
    first = check.__call__

    class Stops:
        count = check.count
        done = property(lambda _self: check.done)
        result = staticmethod(check.result)

        def __call__(self, n, looks):
            if n >= 1000:
                stop.set()
            return first(n, looks)

    got = _draw(OFTEN, 1000.0, Stops(), stop_event=stop, keep_stopped=True)
    assert got["interruptions"]["goal"]["stopped"] is True
    assert got["n_samples"] == got["interruptions"]["n_samples"] < 256_000
    stop.set()
    with pytest.raises(mc.BatchStopped):
        _draw(OFTEN, 1000.0, _check(OFTEN, 1.02 * TRUE), stop_event=stop)


# -- the ranges of the looks --


def _stopping(check, at=1000):
    """The check, with a stop that comes at the look of ``at`` draws."""
    stop, look = threading.Event(), check.__call__

    class Stops:
        count = check.count
        done = property(lambda _self: check.done)
        result = staticmethod(check.result)

        def __call__(self, n, looks):
            if n >= at:
                stop.set()
            return look(n, looks)

    return {"check": Stops(), "stop_event": stop}


def test_a_stop_after_the_hours_are_clear_is_the_interruptions_alone():
    got = _draw(
        OFTEN, 1000.0, **_stopping(_check(OFTEN, 1.02 * TRUE)), keep_stopped=True
    )
    assert got["interruptions"]["goal"]["stopped"] is True
    assert got["goal"]["verdict"] == "pass" and "stopped" not in got["goal"]
    with pytest.raises(mc.BatchStopped):  # clear hours do not hide the open count
        _draw(OFTEN, 1000.0, **_stopping(_check(OFTEN, 1.02 * TRUE)))


def test_a_stop_after_the_interruptions_are_clear_is_the_hours_alone():
    hours = _draw(OFTEN, 1000.0, _check(OFTEN, 3.0 * TRUE))["lole_hours"]
    got = _draw(OFTEN, hours, **_stopping(_check(OFTEN, 3.0 * TRUE)), keep_stopped=True)
    answer = got["interruptions"]["goal"]
    assert answer["state"] == of.REACHED and "stopped" not in answer
    assert got["goal"]["stopped"] is True


def test_a_stop_nobody_asked_for_is_not_named():
    check = _check(OFTEN, 1.02 * TRUE)
    got = _draw(OFTEN, 1000.0, check, stop_event=threading.Event(), keep_stopped=True)
    assert not check.done
    assert "stopped" not in got["interruptions"]["goal"]
    assert "stopped" not in got["goal"]


def test_a_result_before_the_first_look_has_no_answer():
    check = _check(OFTEN, TRUE)
    run = _simulate(OFTEN, (), draws=500, max_draws=500, seed=0, count=check.count)
    assert check.result(run)["goal"] == {"goal_per_year": TRUE}


def test_the_looks_and_the_periods_share_the_error():
    x = _inputs(
        [_rare(20.0, 6.0, 24.0)],
        hours=336,
        periods=((2030, 0, 168), (2035, 168, 336)),
    )
    check = _check(x, TRUE, critical=_critical(10.0, 0.0, hours=336))
    mc.mc_adequacy(x, draws=500, max_draws=500, count=check.count)
    check(500, 10)
    for year in (2030, 2035):
        yearly = check.count.draws(year, "events")[of.CUT_LAST]
        one = check.tally.most[year][of.CUT_LAST]
        want = rng.weighted_range(yearly, one, (0.025 / 10 / 2, 0.025 / 10))
        got = check.result({"by_period": _hours(check, x), "n_samples": 500})
        assert got["goal"]["ranges"][year][of.CUT_LAST] == pytest.approx(want)
        plain = rng.weighted_range(yearly, one)
        assert want[0] < plain[0] and want[1] > plain[1]


def _hours(check, x):
    return {
        label: {
            "lole_hours": float(check.count.draws(label, "hours")[of.ALL_LOAD].mean())
        }
        for label, _, _ in x.periods
    }


def test_the_first_clear_answer_stands():
    check = _check(OFTEN, 0.4 * TRUE)
    mc.mc_adequacy(OFTEN, draws=2000, max_draws=2000, count=check.count)
    assert check(2000, 10)
    check.goal = 100.0 * TRUE
    assert check(2000, 10)
    got = check.result({"by_period": _hours(check, OFTEN), "n_samples": 2000})
    assert got["goal"]["state"] == of.MISSED


def test_the_draws_needed_settle_it_if_the_count_stays():
    r = np.random.default_rng(1)
    x = (r.random(2000) < 0.1).astype(float)
    goal = 1.05 * float(x.mean())

    def needed(one, goal):
        mean, spread, heaviest = rng._seen(x, one)
        return rng.draws_needed((mean, spread / 2000, heaviest / 2000), 2000, goal)

    n = needed(1.0, goal)
    assert n % 2000 == 0 and n > 2000
    again = np.tile(x, n // 2000)
    assert rng.weighted_range(again, 1.0)[1] <= goal
    assert rng.weighted_range(again[: n // 2], 1.0)[1] > goal
    assert needed(1.0, float(x.mean())) is None
    assert needed(1.0, 1.0) == needed(1.0, 0.001) == 2000


@pytest.mark.parametrize(
    "chances, sizes",
    [
        ([0.02], [52]),
        ([0.05, 1e-4], [1, 52]),
        ([0.2, 1e-5], [1, 1000]),
        ([0.1, 1e-3, 3e-5], [1, 13, 52]),
    ],
)
def test_a_plan_exactly_at_the_goal_is_seldom_called(chances, sizes):
    """Ten looks at outages of one to three kinds, frequent and light, rare and heavy:
    a wrong answer at any of them in 5 % of the runs at most."""
    r, trials, wrong = np.random.default_rng(1), 150, 0
    goal = float(np.dot(chances, sizes))
    looks = [500 * 2**k for k in range(10)]
    tails = (0.0025, 0.0025)
    for _ in range(trials):
        seen, n = np.zeros(len(sizes)), 0
        for k in looks:
            seen, n = seen + r.binomial(k - n, chances), k
            mean, square = seen @ sizes / n, seen @ np.square(sizes) / n
            spread = square - (mean**2 if seen.sum() >= 10 else 0.0)
            low, high = rng._ends(mean, spread, max(sizes), n, tails)
            if high <= goal or low > goal:
                wrong += 1
                break
    assert wrong <= 0.05 * trials + 3
