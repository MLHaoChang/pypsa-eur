# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The range of the interruptions a year, the critical load of a network and the count
against a goal (integrated design, issue 04, part 3).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.energy_hub import DtcConfig
from services.adequacy import feeder_interruptions as fi
from services.adequacy import outage_frequency as of
from services.adequacy import outage_range as rng
from services.adequacy.mc import mc_adequacy
from tests.test_adequacy_outage_frequency import (
    WEEK_W,
    _battery,
    _critical,
    _formula,
    _inputs,
    _outage,
    _rare,
    _unit,
)

# -- the range --


def _misses(draw, truth, seeds=2000):
    """How many of ``seeds`` ranges lie wholly below and wholly above ``truth``."""
    below = above = 0
    for seed in range(seeds):
        low, high = rng.weighted_range(draw(np.random.default_rng(seed)), 365.0)
        below += high < truth
        above += low > truth
    return below / seeds, above / seeds


@pytest.mark.parametrize("expected", [15, 60, 400])
def test_the_range_misses_the_truth_as_seldom_as_it_says(expected):
    """2.5 % at each end: weeks of weight 52, one or two interruptions each."""
    n, p = 2000, expected / 2000

    def draw(r):
        return WEEK_W * (r.random(n) < p) * r.integers(1, 3, n)

    below, above = _misses(draw, 1.5 * p * WEEK_W)
    assert below < 0.035 and above < 0.035
    assert below + above > 0.01  # and not far too wide


def test_often_in_every_year_the_range_is_that_of_the_mean():
    """Five a year in each of 2,000 full years: the spread between the years counts,
    not that each has some."""
    x = np.random.default_rng(1).poisson(5.0, 2000)
    low, high = rng.weighted_range(x, 1.0)
    half = 1.96 * x.std() / 2000**0.5
    assert (low, high) == pytest.approx((x.mean() - half, x.mean() + half), rel=2e-3)


def test_none_drawn_is_not_none():
    """-ln(0.025) unseen outages at most, here with an interruption a day each."""
    low, high = rng.weighted_range(np.zeros(2000), 365.0)
    assert low == 0.0
    assert high == pytest.approx(-np.log(0.025) * 365.0 / 2000)
    assert rng.weighted_range(np.zeros(4000), 365.0)[1] == pytest.approx(high / 2)


def test_an_unseen_one_counts_for_the_most_one_outage_gives_in_any_number_of_draws():
    def high(k):
        x = np.zeros(2000)
        x[:k] = WEEK_W
        return rng.weighted_range(x, 365.0)[1]

    # 365 for the unseen one, against 52 drawn: at least -ln(0.025) of them.
    assert all(high(k) > 3.68 * 365 / 2000 for k in (0, 1, 9, 10, 30))
    # No jump where ten draws have one.
    assert 0.0 < high(10) - high(9) < 0.05


def test_draws_that_are_alike_by_chance_are_not_certain():
    low, high = rng.weighted_range(np.full(3, 2.0), 365.0)
    assert low < 1.0 and high > 365.0


def test_the_range_stands_beside_the_simulated_count():
    week = _inputs([_rare(20.0, 6.0, 24.0)], [_battery(4)])
    row = of.interruptions(week, draws=4000, seed=1)["by_period"]["ALL"][of.ALL_LOAD]
    low, high = row["range"]
    assert low < _formula(6.0, 24.0, 4) < high
    assert low < row["per_year"] < high
    assert high - low < 0.4 * row["per_year"]
    assert "few_draws" not in row


def test_few_draws_are_no_estimate_on_their_own():
    """1 in 650 years, 300 draws."""
    week = _inputs([_rare(20.0, 1 / 650, 48.0)])
    row = of.interruptions(week, draws=300, seed=1)["by_period"]["ALL"][of.ALL_LOAD]
    assert row["few_draws"] == rng.FEW_DRAWS and row["draws_with_one"] < 10
    assert row["most_by_one_outage"] == pytest.approx(WEEK_W)
    assert row["unseen"] == (
        "An outage too rare for the simulated years could interrupt up to 53 times a "
        "year; this is in the upper end."
    )
    assert row["range"][0] <= 1 / 650 < row["range"][1]


def test_ten_draws_with_an_interruption_are_no_longer_few():
    x = _inputs([_outage((10, 12))])
    few = [
        "few_draws" in of.interruptions(x, draws=n)["by_period"]["ALL"][of.ALL_LOAD]
        for n in (9, 10)
    ]
    assert few == [True, False]


def test_the_range_is_per_year():
    """The period stands for ten years."""
    x = _inputs([_outage((10, 12))], weight=10 * WEEK_W)
    one = _inputs([_outage((10, 12))])
    ten, year = (
        of.interruptions(i, draws=20)["by_period"]["ALL"][of.ALL_LOAD]["range"]
        for i in (x, one)
    )
    assert ten == pytest.approx(year)


def test_interruptions_by_feeders_raise_both_ends():
    x = _inputs([_rare(20.0, 6.0, 24.0)])
    feeders = [fi.Feeders("it", (("f", 0.02, 50.0, None),), np.full(168, 5.0))]
    kw = dict(draws=2000, seed=1)
    bare = of.interruptions(x, **kw)["by_period"]["ALL"][of.ALL_LOAD]
    row = of.interruptions(x, feeders=feeders, **kw)["by_period"]["ALL"][of.ALL_LOAD]
    more = 8760 * 0.02 / 50.0
    assert row["range"][1] == pytest.approx(bare["range"][1] + more)
    short = bare["hours_per_year"] / 8760
    both = bare["range"][0] * 0.98 + more * (1 - short)
    assert row["range"][0] == pytest.approx(both)


@pytest.mark.parametrize(
    "kw",
    [
        {"periods": ((2030, 0, 4), (2035, 4, 8))},
        {"periods": (("ALL", 0, 8),), "stretches": (4,)},
    ],
)
def test_the_hour_before_modelled_hours_is_their_own_last_one(kw):
    """One feeder, out with the chance 0.02 and repaired in 1 hour of 50. Its load is
    off in the last of the first four hours alone, so only the first of those begins
    with a load that comes on: 0.02. Every other hour on begins one where the feeder
    was in: 0.02 / 50."""
    weights = np.repeat([1000.0, 2000.0], 4)
    x = replace(_inputs([], hours=8, **kw), weights=weights)
    load = np.array([5.0, 5.0, 5.0, 0.0, 5.0, 5.0, 5.0, 5.0])
    got = fi.per_period(x, [fi.Feeders("it", (("f", 0.02, 50.0, None),), load)])
    first, second = 1000 * (0.02 + 2 * 0.02 / 50), 2000 * 4 * 0.02 / 50
    counts = [p[of.ALL_LOAD][0] for p in got.values()]
    want = [first, second] if len(got) == 2 else [first + second]
    assert counts == pytest.approx(want)


# -- the batches of the study --


def test_the_study_s_own_batches_give_its_own_draws():
    x = _inputs([_unit("a", 8.0, 0.05, 30.0), _unit("b", 8.0, 0.1, 60.0)])
    study = mc_adequacy(x, draws=40, batch=250, max_draws=300, seed=3, cov_target=-1.0)
    got = of.interruptions(x, draws=300, first=40, seed=3)
    assert got["run"] == study
    assert got["n_samples"] == 300
    assert of.interruptions(x, draws=300, seed=3)["run"] != study
    assert of.interruptions(x, draws=30, first=40, seed=3)["n_samples"] == 30


# -- the critical load of a network --


def test_the_critical_loads_are_those_at_critical_buses_and_those_named():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", ["it", "hall"])
    n.add("Load", ["servers", "ups"], bus="it", p_set=1.0)
    n.add("Load", ["lights", "pumps"], bus="hall", p_set=1.0)
    assert of.critical_names(n) == set()
    n.buses["eh_critical"] = [True, False]
    assert of.critical_names(n) == {"servers", "ups"}
    named = DtcConfig(critical_load_ids=["pumps"], islanding_contingencies=["poc"])
    assert of.critical_names(n, named) == {"servers", "ups", "pumps"}


# -- against a goal --


def _period(last, first, lacks=()):
    return {
        of.CUT_LAST: {"range": list(last)},
        of.CUT_FIRST: {"range": list(first)},
        "critical": {"counts": [of.CUT_LAST, of.CUT_FIRST]},
        "upper_end_lacks": list(lacks),
    }


@pytest.mark.parametrize(
    "last, first, state, reasons",
    [
        ((0.1, 0.9), (0.2, 1.0), of.REACHED, None),
        ((1.1, 2.0), (1.2, 3.0), of.MISSED, None),
        ((0.1, 0.9), (1.2, 3.0), of.NOT_DECIDED, [of.ORDER_DECIDES]),
        ((0.1, 0.9), (0.9, 3.0), of.NOT_DECIDED, [rng.RANGE_HOLDS_GOAL]),
        ((1.0, 2.0), (1.1, 3.0), of.NOT_DECIDED, [rng.RANGE_HOLDS_GOAL]),
    ],
)
def test_a_goal_is_held_against_both_ends_of_both_counts(last, first, state, reasons):
    got = rng.against_goal(_period(last, first), 1.0)
    assert got == {"state": state, **({"reasons": reasons} if reasons else {})}


def test_an_upper_end_that_lacks_something_reaches_no_goal():
    lacks = [of.NOT_IN_IT]
    got = rng.against_goal(_period((0.0, 0.1), (0.0, 0.1), lacks), 1.0)
    assert got == {"state": of.NOT_DECIDED, "reasons": lacks}
    # What more simulated years would help with comes last.
    got = rng.against_goal(_period((0.1, 2.0), (0.1, 2.0), lacks), 1.0)
    assert got == {"state": of.NOT_DECIDED, "reasons": [*lacks, rng.RANGE_HOLDS_GOAL]}
    # More of them only make it worse.
    got = rng.against_goal(_period((2.0, 3.0), (2.0, 3.0), lacks), 1.0)
    assert got == {"state": of.MISSED}


def test_the_worst_period_decides():
    good, bad = _period((0.0, 0.5), (0.0, 0.5)), _period((2.0, 3.0), (2.0, 3.0))
    open_ = _period((0.5, 3.0), (0.5, 3.0))

    def state(*periods):
        return rng.plan_against_goal(dict(enumerate(periods)), 1.0)["state"]

    assert state(good, good) == of.REACHED
    assert state(good, open_) == of.NOT_DECIDED
    assert state(open_, bad, good) == of.MISSED
    got = rng.plan_against_goal({2027: good, 2030: bad}, 1.0)["periods"]
    assert (got[2027]["state"], got[2030]["state"]) == (of.REACHED, of.MISSED)


def test_a_simulated_site_against_a_goal():
    load = np.where(np.arange(168) % 24 < 12, 10.0, 6.0)
    site = _inputs([_unit("base", 4.0), _outage((24, 72))], load=load)
    got = of.interruptions(site, draws=2000, critical=_critical(load - 5.0, 5.0))
    periods = got["by_period"]
    assert rng.plan_against_goal(periods, 40.0)["state"] == of.MISSED
    # The nights beyond the other load are two interruptions, the shortfall is one.
    assert of.ORDER_DECIDES in rng.against_goal(periods["ALL"], 80.0)["reasons"]
    bare = of.interruptions(site, draws=30)["by_period"]
    none = {"does_not_apply": of.NO_CRITICAL}
    assert rng.plan_against_goal(bare, 40.0) == none == rng.against_goal(bare["ALL"], 1)


def test_less_than_a_year_decides_nothing():
    short = of.interruptions(_inputs([_outage((1, 2))], weight=1.0), draws=2)
    got = rng.plan_against_goal(short["by_period"], 1.0)
    assert got["state"] == of.NOT_DECIDED
    assert got["periods"]["ALL"]["reasons"] == [of.LESS_THAN_A_YEAR]


def test_the_spread_is_measured_from_ten_draws_with_one_on():
    ten, nine = (rng.weighted_range(np.ones(n), 1.0) for n in (10, 9))
    assert ten[0] == 1.0 > nine[0]


def test_where_loads_lie_apart_a_goal_is_neither_reached_nor_missed():
    """The farm's 70 MW and the diesel's 50 MW seem to serve 61 MW but for two hours a
    day, one interruption each day. In truth the cable is shut and the site is short all
    day, so nothing begins there (E4-38)."""
    from services.adequacy.link_supply import sampled_fleet
    from tests.test_mc_unconnected_supply import _two_islands

    n = _two_islands()
    n.links["outage_rate_value"] = 0.0
    n.generators_t.p_max_pu["wind"] = np.where(np.isin(range(24), (3, 4)), 0.0, 1.0)
    n.snapshot_weightings.loc[:, :] = 365.0
    fleet = sampled_fleet(n)
    got = of.interruptions(
        fleet, draws=20, critical=of.critical_load(n, ["load"]), feeders=()
    )
    period = got["by_period"]["ALL"]
    assert period[of.CUT_FIRST]["per_year"] == pytest.approx(365.0)
    (why,) = period["loads_apart"]
    assert why == f"{fleet.hidden.note} {of.EITHER_WAY}" and why in got["notes"]
    for goal in (3.0, 1000.0):
        assert rng.against_goal(period, goal) == {
            "state": of.NOT_DECIDED,
            "reasons": [why],
        }
    joined = {k: v for k, v in period.items() if k != "loads_apart"}
    assert rng.against_goal(joined, 3.0) == {"state": of.MISSED}


@pytest.mark.parametrize("where, said", [("windfarm", True), ("site", False)])
def test_the_upper_end_says_that_a_battery_is_cut_off_in_some_hours(where, said):
    from services.adequacy.link_supply import sampled_fleet
    from tests.test_mc_unconnected_supply import _with_battery

    n = _with_battery(range(3), where=where)
    n.snapshot_weightings.loc[:, :] = 365.0
    got = of.interruptions(sampled_fleet(n), draws=2)
    lacks = got["by_period"]["ALL"]["upper_end_lacks"]
    assert (of.BATTERY_CUT_OFF in lacks) is said
