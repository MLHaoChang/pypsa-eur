# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-27: a sizing loop draws outages until a plan is clearly below or above the
goal, and is rarely wrong about it although it looks several times."""

from __future__ import annotations

import dataclasses
import math
import threading
import types

import numpy as np
import pytest

from services.adequacy import enough_draws as E
from services.adequacy import lole_verdict as lv
from services.adequacy import mc
from services.adequacy import rare_outages as ro
from services.adequacy.copt import CoptUnit

COUNTS = lv.looks(500, E.MAX_LOOP_DRAWS)
WIDTH = lv.look_width(len(COUNTS))


# ── The rule ──────────────────────────────────────────────────────────────


def test_the_looks_are_fixed_beforehand():
    assert COUNTS == tuple(500 * 2**k for k in range(10))
    assert WIDTH == pytest.approx(2.807, abs=1e-3)
    assert lv.looks(20, 256_000) == COUNTS  # never judged by fewer than 500
    assert lv.looks(2_000, 256_000) == COUNTS[2:]
    assert lv.looks(600, 256_000)[-2:] == (153_600, 256_000)
    assert lv.looks(500, 500) == (500,)
    assert lv.look_width(1) == pytest.approx(1.96, abs=1e-3)
    assert E.PlanDraws(_plan(), 1.0).counts == COUNTS


@pytest.mark.parametrize(
    "mean, sem, event, rare, seen, want",
    [
        (5.0, 0.1, 0.0, 0.0, True, "pass"),
        (5.0, 0.1, 0.0, 0.0, False, None),  # an outage was hardly drawn
        (5.0, 0.1, 6.0, 0.0, True, None),  # one more heavy draw
        (5.0, 0.1, None, 0.0, True, None),
        (5.0, 0.1, 0.0, 5.0, True, None),  # what is too rare to draw
        (5.0, 1.5, 0.0, 0.0, True, None),  # 5 + 2.81 x 1.5 < 10 without the root
        (0.0, 0.0, 0.1, 0.0, True, "pass"),
        (0.0, 0.0, 0.1, 0.0, False, None),
        (13.0, 1.0, 0.1, 0.0, False, "miss"),  # needs no count
        (12.0, 1.0, 0.1, 0.0, True, None),
        (10.0, 0.0, 0.0, 0.0, True, "pass"),
    ],
)
def test_one_look(mean, sem, event, rare, seen, want):
    assert lv.decided(mean, sem, event, 10.0, WIDTH, rare, seen) == want


# ── One plan ──────────────────────────────────────────────────────────────

FEEDERS = (("a", 0.05, 24.0), ("b", 0.05, 24.0))


def _plan(units=((10.0, 0.05), (10.0, 0.05)), load=5.0, feeders=FEEDERS, hours=168, **kw):  # fmt: skip
    """``load`` MW in the hub and 5 MW behind two feeders, a week, without any
    store: its hours short are known exactly (``_exact``)."""
    pockets = (mc.PocketSpec("P", feeders, np.full(hours, 5.0)),) if feeders else ()
    return mc.MCInputs(
        units=tuple(CoptUnit(f"u{i}", c, q, mttr_hours=24.0) for i, (c, q) in enumerate(units)),
        residual=np.full(hours, load + (5.0 if feeders else 0.0)),
        weights=np.ones(hours), periods=(("ALL", 0, hours),), pockets=pockets,
        nyears=hours / 8760.0, **kw)  # fmt: skip


#: Both units out, or both feeders out.
EXACT = 168 * (1 - (1 - 0.05**2) ** 2)


def _simulate(hub, _areas, **kw):
    return mc.mc_adequacy(hub, **kw)


def _draw(plan, goal, **kw):
    return E.draw_plan(_simulate, plan, goal, **kw)


def test_a_plan_is_drawn_until_it_is_decided():
    near = _draw(_plan(), 1.15 * EXACT)
    assert near["goal"]["verdict"] == "pass" and near["n_samples"] in COUNTS[3:]
    low, high = near["goal"]["range_h"]
    assert low <= EXACT <= high and near["lole_hours"] == pytest.approx(EXACT, rel=0.2)
    # Far from the goal an early look is enough.
    for goal, verdict in ((20 * EXACT, "pass"), (0.2 * EXACT, "miss")):
        far = _draw(_plan(), goal)
        assert (far["goal"]["verdict"], far["n_samples"] <= 1000) == (verdict, True)
    assert _draw(_plan(), 1.15 * EXACT)["lole_hours"] == near["lole_hours"]


def test_two_plans_share_their_draws():
    short, long = _draw(_plan(), 0.2 * EXACT), _draw(_plan(), 1.15 * EXACT)
    n = short["n_samples"]
    assert n < long["n_samples"]
    again = mc.mc_adequacy(_plan(), draws=500, max_draws=n, seed=E.loop_seed(0), cov_target=0.0)  # fmt: skip
    assert again["lole_hours"] == short["lole_hours"]


def test_the_loops_numbers_are_not_those_of_a_study_with_the_same_seed():
    ours = mc.mc_adequacy(_plan(), draws=500, max_draws=500, seed=E.loop_seed(3))
    study = mc.mc_adequacy(_plan(), draws=500, max_draws=500, seed=3)
    assert ours["lole_hours"] != study["lole_hours"]


def test_the_limit_ends_undecided_and_says_what_it_would_take(monkeypatch):
    monkeypatch.setattr(E, "MAX_LOOP_DRAWS", 2000)
    plan = E.PlanDraws(_plan(), 1.02 * EXACT, limit=2000)
    res = mc.mc_adequacy(_plan(), draws=500, max_draws=2000, seed=E.loop_seed(0), until=plan)  # fmt: skip
    goal = plan.goal(res)
    assert (goal["verdict"], goal["confident"]) == ("not_confident", False)
    assert res["n_samples"] == goal["limit_draws"] == 2000
    assert goal["settle_draws"] > 2000 and goal["settle_reason"] is None
    text = lv.not_confident_copy({**res, "goal": goal}, 1.0, "a margin of 5%")
    assert "meets the goal of at most 1 h of shortfall. Its" in text
    long = lv.not_confident_copy({**res, "goal": goal}, 36.0, "x", years=18.0000001)
    assert "at most 36 h of shortfall over the 18 years. Its" in long
    week = lv.not_confident_copy({**res, "goal": goal}, 1.0, "x", years=168 / 8760)
    assert "at most 1 h of shortfall over the 168 hours modelled. Its" in week
    assert "h, almost surely between" in text and "95%" not in text
    assert "after 2,000 draws" in text and f"{goal['settle_draws']:,}" not in text
    assert "More draws than the app can make would be needed." in text


def test_a_batch_ends_at_the_next_look():
    """Batches of 400, the first look at 600: 400 draws, then 200."""
    plan = E.PlanDraws(_plan(), 0.2 * EXACT, first=600)
    res = mc.mc_adequacy(_plan(), draws=400, max_draws=plan.limit, seed=E.loop_seed(0), until=plan)  # fmt: skip
    assert (plan.verdict, res["n_samples"]) == ("miss", 600)


def test_a_large_batch_skips_no_look(monkeypatch):
    looked = []
    look = E.PlanDraws.__call__
    monkeypatch.setattr(
        E.PlanDraws,
        "__call__",
        lambda self, hours: looked.append(len(hours[0])) or look(self, hours),
    )
    assert E._batch(_plan()) > 8000
    _draw(_plan(), EXACT, limit=8000)  # exactly at the goal: undecided at every look
    assert looked == [500, 1000, 2000, 4000, 8000]


def test_a_batch_counts_the_steps_of_the_run_up(monkeypatch):
    """A week that stands for the year is drawn again and again before the counted hours: with a long repair that is
    most of what is held in memory."""
    week = _plan()
    hours = len(week.weights)
    unit, year = 2_500 * 8760, 8760
    ends = (("a", 0, hours - 24), ("b", hours - 24, hours))
    two = dataclasses.replace(
        week, periods=ends, weights=np.r_[np.full(hours - 24, 2.0), np.ones(24)]
    )

    def after(repeats, inputs=week):
        monkeypatch.setattr(
            E, "plan_of", lambda *a, **k: types.SimpleNamespace(repeats=repeats)
        )
        monkeypatch.setattr(
            E, "repeated", lambda x: tuple(lab != "b" for lab, _s, _e in x.periods)
        )
        return E._batch(inputs)

    assert after(0) == unit // hours
    assert after(9) == unit // (10 * hours)
    # Only the period that is repeated counts again.
    assert after(9, two) == unit // (hours + 9 * (hours - 24))
    # The memory stays the same however long the run-up is; at last the draws come one by one.
    assert after(20 * year // hours) == unit // ((1 + 20 * year // hours) * hours)
    assert after(10**8) == 1
    monkeypatch.setattr(E, "plan_of", lambda *a, **k: None)
    assert E._batch(week) == unit // hours


def test_every_run_of_a_plan_keeps_to_the_batch(monkeypatch):
    """The runs with a rare outage in every draw too."""
    seen = []

    def simulate(inputs, areas, *, batch, draws, **k):
        seen.append((draws, batch))
        return mc.mc_adequacy(inputs, batch=batch, draws=draws, **k)

    for size in (100, 9000):
        seen.clear()
        monkeypatch.setattr(E, "_batch", lambda *a, size=size, **k: size)
        monkeypatch.setattr(
            E.PlanDraws, "_sharpen", lambda self: self._run(self.inputs, self.areas, 40)
        )
        monkeypatch.setattr(
            E.PlanDraws, "_decide", lambda self, h: None if h else "pass"
        )
        monkeypatch.setattr(E.PlanDraws, "line_h", 1.0)
        monkeypatch.setattr(E.PlanDraws, "_with_joint", lambda self, hours, v: "pass")
        E.draw_plan(simulate, _plan(), EXACT, limit=500)
        assert seen == [(500, size), (40, size)]


@pytest.mark.parametrize(
    "at, line_h, need, want",
    [
        # Above the goal of 10 h: until the range no longer holds it.
        ((1000, 12.0, 2.0, 1.0), 0.0, 0, 1000 * (WIDTH * 2.0 / 2.0) ** 2),
        # Below: the error taken as at the goal, x √(10/8).
        ((1000, 8.0, 2.0, 0.1), 0.0, 0, 1000 * (WIDTH * 2.0 / 2.0) ** 2 * 10 / 8),
        ((1000, 8.0, 2.0, 0.1), 0.5, 0, 1000 * (WIDTH * 2.0 / 1.5) ** 2 * 10 / 8),
        # Rare outages wider than the gap: what the range alone would take.
        ((1000, 8.0, 2.0, 0.1), 2.0, 0, 1000 * (WIDTH * 2.0 / 2.0) ** 2 * 10 / 8),
        # One heavy draw decides: it must weigh no more than the gap.
        ((1000, 8.0, 0.01, 50.0), 0.0, 0, 1000 * 50.0 / 2.0),
        # Only the outages are missing.
        ((1000, 0.0, 0.0, 0.0), 0.0, 7777, 7777),
        ((1000, 10.0, 1.0, 0.1), 0.0, 0, None),
    ],
)
def test_the_draws_it_would_take(at, line_h, need, want):
    plan = E.PlanDraws(_plan(feeders=()), 10.0)
    plan._at, plan.need = at, need
    plan.rare = [ro.RareOutage("r", "unit", (1e-9,), (line_h,), (0.0,), 1)]
    assert plan.needed() == (None if want is None else math.ceil(want))


def test_exactly_enough_draws_are_enough():
    plan = E.PlanDraws(_plan(feeders=()), 10.0, short=0)
    plan._at = (plan.need, 0.0, 0.0, 0.0)
    assert plan._decide(0.0) == "pass"
    plan._at = (plan.need - 1, 0.0, 0.0, 0.0)
    assert plan._decide(0.0) is None


@pytest.mark.parametrize(
    "mean, sem, event, rare, want",
    [
        # Below the goal of 10: the upper error x √(10/2.5) = 2, plus the rare hours.
        (2.5, 0.5, 0.1, 0.3, (2.5 - WIDTH * 0.5, 2.5 + 0.3 + 2 * WIDTH * 0.5)),
        # One more heavy draw is more than the error.
        (2.5, 0.5, 6.0, 0.3, (2.5 - WIDTH * 0.5, 2.5 + 0.3 + 6.0)),
        # Above the goal, undecided: the error as drawn.
        (11.0, 0.5, 0.1, 0.0, (11.0 - WIDTH * 0.5, 11.0 + WIDTH * 0.5)),
        # Never below 0.
        (0.5, 0.5, 0.1, 0.0, (0.0, 0.5 + WIDTH * 0.5 * math.sqrt(10 / 0.5))),
        # Nothing drawn: up to one draw, never below 0.
        (0.0, 0.0, 0.5, 0.2, (0.0, 0.7)),
        # Never more than the 168 hours there are.
        (160.0, 9.0, 0.1, 0.0, (160.0 - WIDTH * 9.0, 168.0)),
    ],
)
def test_a_loop_shows_the_range_that_decides(mean, sem, event, rare, want):
    plan = E.PlanDraws(_plan(feeders=()), 10.0)
    plan._at = (1000, mean, sem, event)
    plan.rare = [ro.RareOutage("r", "unit", (1e-9,), (rare,), (0.0,), 1)]
    assert plan.goal({})["range_h"] == pytest.approx(want)


def test_the_range_shown_and_the_verdict_never_disagree():
    for goal in (0.2 * EXACT, 1.15 * EXACT, 20 * EXACT):
        res = _draw(_plan(), goal)
        low, high = res["lole_ci"]
        assert res["goal"]["range_h"] == [low, high]
        assert res["goal"]["verdict"] == ("miss" if low > goal else "pass")
        assert (high is None) is (res["goal"]["verdict"] == "miss")
        assert res["goal"]["confident"] is (high is not None and high <= goal)
        assert low < EXACT < (high or math.inf)


def test_a_miss_at_an_early_look_claims_no_upper_end():
    """GK A2's case: the units alone miss 1 h a year, long before the 5 MW cable,
    out once in 1,000 years for 1,500 h, is drawn often enough."""
    q = 1500.0 / (1000 * 8760.0)
    pocket = mc.PocketSpec("P", (("cable", q, 1500.0),), np.full(8760, 5.0))
    hub = mc.MCInputs(
        units=tuple(CoptUnit(f"u{i}", 10.0, 0.02, mttr_hours=24.0) for i in range(2)),
        residual=np.full(8760, 10.0), weights=np.ones(8760), periods=(("ALL", 0, 8760),),
        pockets=(pocket,), nyears=1.0)  # fmt: skip
    true = 8760 * (1 - (1 - 0.02**2) * (1 - q))
    plan = E.PlanDraws(hub, 1.0)
    res = _draw(hub, 1.0)
    assert res["goal"]["verdict"] == "miss" and res["n_samples"] < plan.need
    assert not plan.lines  # not too rare for 256,000 draws, so on no upper end
    low, high = res["lole_ci"]
    assert low < true and high is None and res["goal"]["range_h"] == [low, None]
    assert lv.range_text(res["goal"], 1.0) == f"almost surely above {low:.3g} h"


def test_the_verdict_and_the_gate_say_the_range():
    from services import run_gates

    goal = {"range_h": [1.234, 5.678], "settle_draws": 7, "limit_draws": 9}
    final = {"mc": {"lole_hours": 2.5, "goal": goal}}
    assert lv.met_range_text(final, 1.0) == " Its estimated shortfall is 2.5 h, almost surely between 1.23 and 5.68 h."  # fmt: skip
    assert lv.met_range_text(None, 1.0) == lv.met_range_text({"mc": {"goal": {}}}, 1.0) == ""  # fmt: skip
    assert lv.goal_fields(final, None)["range_h"] == [1.234, 5.678]
    loop = {**lv.goal_fields(final, None), "draws_limit": 9, "horizon_years": 18.0}
    assert "almost surely between 1.23 and 5.68 h over the 18 years" in run_gates._not_confident_words(loop)  # fmt: skip
    assert "range_h" in run_gates.LOOP_FIELDS


def test_no_one_need_listen_to_the_progress():
    plan = E.PlanDraws(_plan(), 1.0)
    plan._told -= 10.0
    plan.drew(500)


def test_a_stop_after_the_decision_keeps_the_plan():
    stop = threading.Event()

    def simulate(hub, _areas, **sampling):
        res = mc.mc_adequacy(hub, **sampling)
        stop.set()
        return res

    assert E.draw_plan(simulate, _plan(), 0.2 * EXACT, stop_event=stop)["goal"]["verdict"] == "miss"  # fmt: skip

    def undecided(hub, _areas, *, until, **sampling):
        return mc.mc_adequacy(hub, **{**sampling, "max_draws": 500})

    for unset in (None, threading.Event()):
        got = E.draw_plan(undecided, _plan(), 0.2 * EXACT, stop_event=unset)
        assert got["goal"]["verdict"] == "not_confident"


def test_a_stop_reaches_into_the_draws():
    stop = threading.Event()

    class After:
        calls = 0

        def is_set(self):
            self.calls += 1
            return stop.is_set() or self.calls > 700

    with pytest.raises(mc.BatchStopped):
        _draw(_plan(), 1.02 * EXACT, stop_event=After())


def test_the_progress_names_the_draws_and_the_time_left(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(E.time, "monotonic", lambda: now[0])
    seen = []
    plan = E.PlanDraws(_plan(), 1.15 * EXACT, progress=seen.append)
    now[0] = 2.0
    plan.drew(500)
    now[0] = 2.5
    plan.drew(750)  # at most once a second
    (at,) = seen
    assert (at["draws"], at["limit_draws"]) == (500, 256_000)
    assert at["seconds_left"] == pytest.approx((at["expected_draws"] - 500) / 250)
    assert at["seconds_left_at_most"] == pytest.approx((256_000 - 500) / 250)
    # No number of draws would decide an estimate on the goal itself.
    plan._at = (500, plan.target, 0.1, 0.0)
    now[0] = 9.0
    plan.drew(1000)
    assert (seen[-1]["expected_draws"], seen[-1]["seconds_left"]) == (None, None)
    assert seen[-1]["seconds_left_at_most"] > 0


def test_the_progress_without_a_goal_runs_to_the_end(monkeypatch):
    now = [0.0]

    def clock():
        now[0] += 2.0
        return now[0]

    monkeypatch.setattr(E.time, "monotonic", clock)
    seen = []

    def simulate(hub, _areas, **sampling):
        return mc.mc_adequacy(hub, **sampling)

    got = E.draw_plan(simulate, _plan(), None, cov_target=0.02, progress=seen.append)
    assert got["n_samples"] > 1000 and got["precise"]
    told = [
        x["expected_draws"] for x in seen if x["draws"] > 500 and x["expected_draws"]
    ]
    # After a look it names the look at which the mean becomes precise.
    assert told and told[-1] == got["n_samples"]


def test_the_draws_left_without_a_goal_follow_the_means_error():
    plan = E.PlanDraws(_plan(), None, cov_target=0.05)
    plan._fixed = 1.0
    plan._at = (
        500,
        3.0,
        0.4,
        0.0,
    )  # 0.4 h of error where 5 % of 4 h is allowed: four times the draws
    assert plan.needed() == 2000
    plan._at = (500, 0.0, 0.0, 0.0)
    assert plan.needed() is None


# ── What can fail ─────────────────────────────────────────────────────────


def test_everything_that_can_fail_must_be_drawn_often_enough():
    chance = ro.joint_chance(FEEDERS, np.full(168, 5.0))
    unit = ro.touch_probability(0.05, 24.0, 168)
    assert E.PlanDraws(_plan(), 1.0).need == math.ceil(30 / chance) > math.ceil(30 / unit)  # fmt: skip
    assert E.PlanDraws(_plan(feeders=()), 1.0).need == math.ceil(30 / unit)
    # Neither an outage that never happens nor a unit of no size.
    none = _plan(units=((10.0, 0.05), (10.0, 0.0), (0.0, 1e-4)), feeders=())
    assert E.PlanDraws(none, 1.0).need == math.ceil(30 / unit)


def test_a_plant_is_drawn_until_its_units_were_out_together_often_enough():
    """E4-56: every number of its units out at once is drawn 30 times, or has a line of its own."""
    from services.adequacy.plant_chain import reach_probability

    u = CoptUnit(name="plant", capacity_mw=40.0, q=0.002, mttr_hours=20.0, shares=(0.125,) * 8, joint="mean")  # fmt: skip
    inputs = mc.MCInputs(
        units=(u,), residual=np.full(168, 25.0), weights=np.ones(168), periods=(("ALL", 0, 168),))  # fmt: skip
    chances = [reach_probability(u, j, 0, 168)[0] for j in range(1, 9)]
    often = [p for p in chances if p * 1000 >= 30]
    plan = E.PlanDraws(inputs, 5.0, limit=1000)
    assert 0 < len(often) < 8
    assert plan.need == math.ceil(30 / often[-1])
    [line] = plan.rare
    assert line.name == f"plant, {len(often) + 1} or more units at once"
    assert line.chance == pytest.approx((chances[len(often)],))
    # Drawn on, each number of them is seen often enough, down to all eight.
    everything = E.PlanDraws(inputs, 5.0, limit=10**9)
    assert everything.rare == [] and everything.need == math.ceil(30 / chances[-1])


def test_an_outage_too_rare_to_draw_counts_on_the_upper_end():
    q = 1e-7
    rare = _plan(units=((10.0, q), (10.0, 0.05)), load=15.0, feeders=())
    plan = E.PlanDraws(rare, 100.0)
    assert [r.name for r in plan.rare] == ["u0"]
    assert plan.line_h == pytest.approx(q * 168)
    assert plan.need < 5000  # it does not keep the plan waiting
    lole = 168 * 0.05
    assert _draw(rare, 2 * lole)["goal"]["verdict"] == "pass"


def test_an_outage_drawn_too_seldom_to_wait_for_still_counts():
    """Between 10 and 30 outages in 256,000 draws: not waited for, so on the upper end."""
    q = 1e-5
    assert 10 < E.MAX_LOOP_DRAWS * ro.touch_probability(q, 24.0, 168) < 30
    units = ((10.0, q), (10.0, 0.05))
    hub = _plan(units=units, load=15.0, feeders=())
    plan = E.PlanDraws(hub, 100.0)
    assert [r.name for r in plan.rare] == ["u0"]
    assert plan.line_h == pytest.approx(q * 168)


def test_a_rare_outage_of_the_grids_own_units_counts_too():
    from services.adequacy import mc_zonal

    grid = _plan(units=((50.0, 1e-7),), feeders=())
    area = mc_zonal.GridArea(grid=grid, import_idx=(), firm_import_mw=np.zeros(168), delivery_ratio=np.ones(168))  # fmt: skip
    hub = _plan(feeders=())
    assert E.PlanDraws(hub, 1.0).line_h == 0.0
    assert E.PlanDraws(hub, 1.0, areas=(area,)).line_h > 0.0


def test_feeders_too_rare_to_draw_count_on_the_upper_end():
    feeders = (("a", 1e-4, 24.0), ("b", 1e-4, 24.0))
    plan = E.PlanDraws(_plan(feeders=feeders), 1.0)
    ((name, hours),) = [(p.name, sum(p.hours)) for p in plan.rare_pockets]
    assert (name, hours) == ("a and b", pytest.approx(1e-8 * 168))
    assert plan.need == math.ceil(30 / ro.touch_probability(0.05, 24.0, 168))


def _with_store(**kw):
    store = mc.StorageSpec("s", 10.0, 5000.0, 1.0, 1.0)
    return _plan(feeders=(), storage=(store,), units=((10.0, 1e-7), (10.0, 0.05)), load=8.0, **kw)  # fmt: skip


def test_a_crude_line_is_sharpened_before_it_holds_a_plan_back():
    """With a store the crude line is the chance x all hours; the store carries
    the load, so an outage of the rare unit adds nothing."""
    plan = E.PlanDraws(_with_store(), 1.0)
    crude = plan.line_h
    assert crude > 1e-7 * 168
    got = _draw(_with_store(), 0.9 * crude)
    assert got["lole_hours"] == 0.0
    assert got["goal"]["verdict"] == "pass"


@pytest.mark.parametrize("goal, runs", [(1e-9, 0), (100.0, 0), (None, 1)])
def test_an_extra_run_is_made_only_when_the_crude_lines_decide(goal, runs):
    """None for a plan already missed or reached; never the same run twice."""
    inputs, asked, told = _with_store(), [], []

    def run(hub, _areas, draws):
        asked.append(draws)
        res = mc.mc_adequacy(hub, draws=draws, max_draws=draws, seed=1)
        # As if the store were empty: the line stays, and the plan is undecided.
        ends = {k: {**v, "lole_ci": [0.0, 168.0]} for k, v in res["by_period"].items()}
        return {**res, "by_period": ends}

    crude = E.PlanDraws(inputs, 1.0).line_h
    plan = E.PlanDraws(inputs, goal or 0.9 * crude, run=run, progress=told.append)
    zeros = np.zeros(E.MAX_LOOP_DRAWS)
    lole = zeros + 5.0 if goal == 1e-9 else zeros
    for _ in range(2):
        plan([lole])
    assert asked == [E.RARE_RUN_DRAWS] * runs
    assert told == [{"rare_runs": True}] * runs


def test_no_extra_run_while_the_draws_alone_leave_the_plan_open():
    plan = E.PlanDraws(_with_store(), 1.0, run=lambda *_: pytest.fail("not needed"))
    assert plan([np.array([0.0, 1.9] * 250)]) is False


def test_feeders_too_rare_to_draw_bring_their_energy_too():
    feeders = (("a", 1e-4, 24.0), ("b", 1e-4, 24.0))
    (line,) = E.PlanDraws(_plan(feeders=feeders), 1.0).rare_pockets
    assert sum(line.mwh) == pytest.approx(1e-8 * 168 * 5.0)
    plan = _plan(feeders=feeders)
    twice = dataclasses.replace(plan, weights=2.0 * plan.weights)
    (line,) = E.PlanDraws(twice, 1.0).rare_pockets
    assert sum(line.mwh) == pytest.approx(2 * 1e-8 * 168 * 5.0)


def test_a_stop_during_the_extra_runs_ends_the_plan():
    """Its line stays; the plan is not judged, and no other extra run starts."""
    inputs = _with_store()
    crude, stop, extra = E.PlanDraws(inputs, 1.0).line_h, threading.Event(), []

    def simulate(hub, _areas, **sampling):
        if "until" not in sampling:
            extra.append(sampling["stop_event"])
            stop.set()
        return mc.mc_adequacy(hub, **sampling)

    with pytest.raises(mc.BatchStopped):
        E.draw_plan(simulate, inputs, 0.9 * crude, stop_event=stop)
    assert extra == [stop]


def test_an_outage_that_decides_and_cannot_be_drawn_is_named(monkeypatch):
    rare = _plan(units=((10.0, 1e-4), (10.0, 0.0)), load=15.0, feeders=())
    monkeypatch.setattr(lv, "MIN_LOOK", 250)
    plan = E.PlanDraws(rare, 0.5e-4 * 168, first=250, limit=500)
    res = mc.mc_adequacy(rare, draws=250, max_draws=500, seed=E.loop_seed(0), until=plan)  # fmt: skip
    goal = plan.goal(ro.raise_upper_end(res, plan.rare, rare))
    assert goal["verdict"] == "not_confident" and goal["settle_draws"] is None
    assert goal["held_by"] == ["u0"]
    assert goal["settle_reason"] == "what the draws hardly show decides"
    text = lv.not_confident_copy({**res, "goal": goal}, 1.0, "a margin of 5%")
    assert "Outages of “u0” are too rare to draw often enough" in text


# ── The controller ────────────────────────────────────────────────────────


def _loop(metrics, cap_mwh=100.0, **kw):
    from services.adequacy.coupling import run_coupling_loop

    def solve(eps):
        return {"status": "ok", "condition": "optimal", "cost_eur": 100.0 / eps,
                "ens_mwh": 40.0, "cap_mwh": cap_mwh, "binding": "system_cap"}  # fmt: skip

    def evaluate():
        got = metrics()
        if isinstance(got, Exception):
            raise got
        return object(), got

    return run_coupling_loop(solve, evaluate, target_lole_h=1.0, eps0=10.0, max_solves=3, **kw)  # fmt: skip


def _metrics(lole, verdict):
    return {"lole_hours": lole, "lole_ci": (0.0, 2.0), "n_samples": 10, "event_h": 0.1,
            "goal": {"verdict": verdict, "confident": verdict == "pass"}}  # fmt: skip


def test_the_controller_takes_the_plans_own_verdict():
    out = _loop(lambda: _metrics(0.5, "pass"))
    assert (out["status"], out["confident"]) == ("met", True)
    # Below the goal, but undecided: more solves are not what is missing.
    assert _loop(lambda: _metrics(0.5, "not_confident"))["status"] == "not_confident"
    # Undecided above the goal: another solve may well reach it.
    assert _loop(lambda: _metrics(1.5, "not_confident"))["status"] == "budget_exhausted"


def test_the_nearest_plan_is_one_below_the_goal():
    seq = iter([_metrics(1.5, "not_confident"), _metrics(0.9, "not_confident"), _metrics(0.8, "not_confident")])  # fmt: skip
    out = _loop(lambda: next(seq))
    assert out["nearest"]["mc"]["lole_hours"] == 0.9


def test_one_undecided_plan_leaves_unreachable_unproved():
    """The first cap allows no energy short, so no other can be tighter."""
    assert _loop(lambda: _metrics(1.5, "miss"), cap_mwh=0.0)["status"] == "unreachable"
    out = _loop(lambda: _metrics(1.5, "not_confident"), cap_mwh=0.0)
    assert out["status"] == "not_confident"
    assert out["nearest"]["mc"]["lole_hours"] == 1.5
    # On the goal itself counts as at the goal.
    assert _loop(lambda: _metrics(1.0, "not_confident"))["status"] == "not_confident"


def test_a_stop_while_drawing_ends_the_loop_as_stopped():
    seq = iter([_metrics(1.5, "miss"), mc.BatchStopped()])
    out = _loop(lambda: next(seq))
    assert out["status"] == "aborted" and out["final"] is None
    assert [r["mc"] is None for r in out["iterations"]] == [False, True]
    seq = iter([_metrics(1.5, "miss"), _metrics(0.5, "pass"), mc.BatchStopped()])
    assert _loop(lambda: next(seq))["status"] == "aborted"  # in the refinement too
    # An undecided plan before the stop is no reason to call it undecided.
    seq = iter([_metrics(0.5, "not_confident"), mc.BatchStopped()])
    assert _loop(lambda: next(seq))["status"] == "aborted"


def test_two_areas_count_the_grids_units_too():
    from services.adequacy import mc_zonal

    hub = _plan(feeders=())
    grid = dataclasses.replace(hub, units=(CoptUnit("g", 50.0, 0.002, mttr_hours=24.0),))  # fmt: skip
    area = mc_zonal.GridArea(grid=grid, import_idx=(), firm_import_mw=np.zeros(168), delivery_ratio=np.ones(168))  # fmt: skip
    chance = ro.touch_probability(0.002, 24.0, 168)
    assert E.PlanDraws(hub, 1.0, areas=(area,)).need == math.ceil(30 / chance)


def test_an_estimate_on_the_goal_itself_says_so():
    plan = E.PlanDraws(_plan(feeders=()), 5.0, limit=500)
    assert plan([np.array([4.0, 6.0] * 250)]) is False
    goal = plan.goal({"lole_ci": (4.9, 5.1), "event_h": 0.012})
    assert goal["settle_draws"] is None and goal["held_by"] == []
    mc_block = {"lole_hours": 5.0, "lole_ci": (4.9, 5.1), "n_samples": 500}
    text = lv.not_confident_copy({**mc_block, "goal": goal}, 5.0, "a margin of 5%")
    assert "The estimate lies on the goal itself" in text


def test_the_run_gate_repeats_what_the_loop_could_not_decide():
    from services import run_gates

    loop = {"status": "not_confident", "draws_limit": 256_000, "settle_draws": 900_000}
    words = run_gates._not_confident_words(loop)
    assert "after 256,000 draws, the most for one plan" in words
    assert "about 900,000 draws would settle it" in words
    assert "never counts as met" in words
    # A loop kept from before E4-27 keeps its own words.
    assert "after" not in run_gates._not_confident_words({"settle_draws": 900})


@pytest.mark.parametrize("needs, word", [(100_000, "can"), (900_000, "may")])
def test_a_search_says_that_a_study_makes_more_draws(needs, word):
    """A search on assumed failure data stops earlier than a study of the plan it found (GK A2)."""
    from services import run_gates
    from services.adequacy.range_certificate import CASE_DRAWS, LOOP_DRAWS

    more = (
        f"reliability study of the same plan simulates up to {CASE_DRAWS:,} draws in each case of the failure "
        f"data, so it {word} decide it"
    )
    goal = {"settle_draws": needs, "limit_draws": LOOP_DRAWS, "range_h": [4.0, 6.0]}
    mc_block = {"lole_hours": 4.5, "lole_ci": (4.0, 6.0), "n_samples": LOOP_DRAWS}
    text = lv.not_confident_copy({**mc_block, "goal": goal}, 5.0, "a margin of 5%")
    assert "after 64,000 draws, the most the loop makes for one plan" in text
    assert more in text and "than the app can make" not in text
    loop = {"status": "not_confident", "draws_limit": LOOP_DRAWS, "settle_draws": needs}
    assert more in run_gates._not_confident_words(loop)
    # Not where the search makes as many, nor where more draws would not decide it.
    assert lv.study_draws_more(goal, E.MAX_LOOP_DRAWS) == ""
    assert lv.study_draws_more({**goal, "settle_draws": None}, LOOP_DRAWS) == ""


def test_an_outage_is_counted_in_each_period():
    """It may matter in one period only, and then the others' outages say nothing."""
    one = _plan(feeders=())
    split = dataclasses.replace(one, periods=(("A", 0, 84), ("B", 84, 168)))
    assert E.PlanDraws(split, 1.0).need == math.ceil(30 / ro.touch_probability(0.05, 24.0, 84))  # fmt: skip
    pair = dataclasses.replace(_plan(units=()), periods=split.periods)
    chance = ro.joint_chance(FEEDERS, np.full(84, 5.0))
    assert E.PlanDraws(pair, 1.0).need == math.ceil(30 / chance)


def test_feeders_too_rare_to_draw_show_in_the_range():
    feeders = (("a", 1e-4, 24.0), ("b", 1e-4, 24.0))
    got = _draw(_plan(units=((10.0, 0.05), (10.0, 0.0)), feeders=feeders), 5.0)
    assert [r["name"] for r in got["rare_outages"]] == ["a and b"]
    assert got["rare_outages"][0]["upper_h"] == pytest.approx(1e-8 * 168)


def test_a_range_too_wide_is_not_blamed_on_a_rare_outage():
    crude = E.PlanDraws(_with_store(), 1.0).line_h
    plan = E.PlanDraws(_with_store(), 1.0 + 0.9 * crude)
    assert plan([np.array([0.0, 2.0] * 1000)]) is False
    goal = plan.goal({"lole_ci": (0.9, 1.1), "event_h": 0.001})
    assert goal["settle_draws"] > 256_000 and "held_by" not in goal


def test_only_the_outages_that_hold_a_plan_back_are_named():
    units = ((10.0, 1e-4), (10.0, 1e-6), (10.0, 0.0))
    plan = E.PlanDraws(
        _plan(units=units, load=25.0, feeders=()), 0.5e-4 * 168, limit=500
    )
    assert [r.name for r in plan.rare] == ["u0", "u1"]
    assert plan([np.zeros(500)]) is False
    assert plan._held_by() == (["u0"], [])


def _start_adds(monkeypatch, hours):
    """As if the level the stores start from could still add ``hours`` (E4-35)."""
    from services.adequacy import run_up

    plan = run_up.Plan(1, {}, True, 24.0, {"ALL": (hours, 5 * hours)})
    monkeypatch.setattr(E, "plan_of", lambda *_a, **_kw: plan)


def test_what_the_stores_level_at_the_start_can_add_counts_on_the_upper_end(
    monkeypatch,
):
    inputs = _plan(feeders=())
    lole = np.array([0.9, 1.1] * 250)
    assert E.PlanDraws(inputs, 1.5, limit=500)([lole])
    _start_adds(monkeypatch, 2.0)
    plan = E.PlanDraws(inputs, 1.5, limit=500, run=lambda *_: pytest.fail("no use"))
    assert plan([lole]) is False
    goal = plan.goal({"lole_ci": (0.9, 1.1), "event_h": 0.001})
    assert goal["range_h"][1] > 3.0  # 1 h drawn and 2 h of the start
    # More draws do not lower it, and it is no fault of an outage.
    assert goal["settle_draws"] is None and goal["held_by"] == []
    assert goal["held_by_also"] == ["start"]
    text = lv.not_confident_copy(
        {"lole_hours": 1.0, "lole_ci": (0.9, 1.1), "n_samples": 500, "goal": goal},
        1.5,
        "a margin of 5%",
    )
    assert "How full the storage is at the start of the modelled time" in text


def test_an_outage_is_named_only_for_what_it_adds_to_the_start(monkeypatch):
    _start_adds(monkeypatch, 0.004)
    units = ((10.0, 1e-4), (10.0, 1e-6), (10.0, 0.0))
    inputs = _plan(units=units, load=25.0, feeders=())
    # The larger line is 0.0168 h, the smaller 0.000168 h.
    plan = E.PlanDraws(inputs, 0.0041, limit=500)
    assert plan.line_h == pytest.approx(0.004 + 0.0168 + 0.000168, rel=1e-3)
    plan._at = (500, 0.0, 0.0, 0.0)
    assert plan._held_by() == (["u0"], ["start"])
    plan.target = plan._aim = 0.0045
    assert plan._held_by() == (["u0"], [])
    # The start alone is a reason too.
    alone = E.PlanDraws(_plan(units=((10.0, 0.0),), feeders=()), 0.003, limit=500)
    alone._at = (500, 0.0, 0.0, 0.0)
    goal = alone.goal({"event_h": 0.0})
    assert (goal["held_by"], goal["held_by_also"]) == ([], ["start"])
    assert goal["settle_reason"] == "what the draws hardly show decides"


# ── A plan in stages (E4-11) ───────────────────────────────────────────────


def _staged(early, late, years=(5.0, 10.0), **kw):
    """Two stages of a week, ``early`` and ``late`` MW of load, on two units of 10 MW, each out 5 % of the time."""
    one = _plan(feeders=(), hours=336)
    return dataclasses.replace(
        one, residual=np.r_[np.full(168, early), np.full(168, late)], nyears=sum(years),
        weights=np.repeat([y * 8760 / 168 for y in years], 168),
        periods=(("2030", 0, 168), ("2035", 168, 336)), **kw)  # fmt: skip


#: Hours a year with both units out, and with either one out.
BOTH, EITHER = 0.05**2 * 8760, (1 - 0.95**2) * 8760


def test_a_goal_holds_in_every_stage_not_on_the_average():
    """No load in 2030: 21.9 h a year in 2035 are 14.6 on the average."""
    plan, per_year = _staged(0.0, 5.0), 18.0
    assert _draw(plan, 15 * per_year)["goal"]["verdict"] == "pass"
    got = _draw(plan, 15 * per_year, every_stage=True)
    goal = got["goal"]
    assert (goal["verdict"], goal["worst_stage"]) == ("miss", goal["stages"][1])
    early, late = goal["stages"]
    assert (early["period"], early["years"], early["verdict"]) == ("2030", 5.0, "pass")
    assert late["lole_h_per_year"] == pytest.approx(BOTH, rel=0.15)
    low, high = late["lole_ci_h_per_year"]
    assert per_year < low < BOTH and high is None  # a missed goal has no upper end
    assert got["lole_ci"] == goal["range_h"]


def test_a_missed_stage_does_not_end_the_drawing_for_the_others():
    goal = 1.15 * BOTH
    got = _draw(_staged(5.0, 11.0), 15 * goal, every_stage=True)
    early, late = got["goal"]["stages"]
    assert (early["verdict"], late["verdict"]) == ("pass", "miss")
    assert got["goal"]["verdict"] == "miss" and got["n_samples"] > 2000
    assert early["lole_ci_h_per_year"][1] <= goal
    assert late["lole_h_per_year"] == pytest.approx(EITHER, rel=0.1)


def test_a_missed_plan_may_have_a_lower_limit():
    """The plan is missed then whatever the other stages do, and a stage left open says so."""
    goal = 1.15 * BOTH
    got = _draw(_staged(5.0, 11.0), 15 * goal, every_stage=True, miss_limit=2000)
    early, late = got["goal"]["stages"]
    assert (early["verdict"], late["verdict"]) == ("not_confident", "miss")
    assert got["goal"]["verdict"] == "miss" and got["goal"]["worst_stage"] == late
    assert got["n_samples"] == 2000 and "stopped" not in got["goal"]
    # Without a miss it still has to draw until every stage is decided.
    reached = [
        _draw(_staged(5.0, 5.0), 15 * 1.3 * BOTH, every_stage=True, miss_limit=x)
        for x in (None, 500)
    ]
    assert reached[0]["n_samples"] > 500 and reached[0]["goal"] == reached[1]["goal"]


def test_every_stage_reaches_the_goal():
    got = _draw(_staged(5.0, 5.0), 15 * 1.3 * BOTH, every_stage=True)
    assert [s["verdict"] for s in got["goal"]["stages"]] == ["pass", "pass"]
    assert got["goal"]["verdict"] == "pass" and got["goal"]["confident"] is True
    # The range over the plan stands beside those of its stages.
    low, high = got["goal"]["range_h"]
    assert low < 15 * BOTH < high


def test_a_plan_with_one_stage_has_no_list_of_stages():
    got = _draw(_plan(), 20 * EXACT, every_stage=True)
    assert got["goal"]["verdict"] == "pass" and "stages" not in got["goal"]


def test_what_fails_in_a_stage_without_demand_does_not_keep_the_drawing_going():
    units = (CoptUnit("a", 10.0, 1e-4, mttr_hours=24.0), CoptUnit("b", 10.0, 0.0, mttr_hours=24.0))  # fmt: skip
    got = _draw(_staged(0.0, 25.0, units=units), 15 * 5.0, every_stage=True)
    assert [s["verdict"] for s in got["goal"]["stages"]] == ["pass", "miss"]
    assert got["n_samples"] == 500
    # A bus behind feeders of its own has a demand too, and so has an import counted as firm.
    empty = dataclasses.replace(_plan(), residual=np.zeros(168))
    assert E._can_be_short(empty, ()) == [True]
    bare = dataclasses.replace(empty, pockets=())
    assert E._can_be_short(bare, ()) == [False]
    area = types.SimpleNamespace(firm_import_mw=np.full(168, 3.0))
    assert E._can_be_short(bare, (area,)) == [True]
    assert E._can_be_short(dataclasses.replace(bare, weights=np.zeros(168)), (area,)) == [False]  # fmt: skip


def test_a_stage_without_hours_leaves_no_pass():
    plan = _staged(0.0, 5.0)
    plan.weights[:168] = 0.0
    plan = dataclasses.replace(plan, nyears=10.0)
    got = _draw(plan, 10 * 3 * BOTH, every_stage=True)["goal"]
    assert got["verdict"] == "not_confident" and "stages" not in got
    assert got["settle_reason"] == lv.STAGE_MISSING
    assert _draw(plan, BOTH, every_stage=True)["goal"]["verdict"] == "miss"


def test_a_stage_stays_open_at_the_limit():
    got = _draw(_staged(0.0, 5.0), 15 * BOTH, every_stage=True, limit=2000)
    goal = got["goal"]
    assert [s["verdict"] for s in goal["stages"]] == ["pass", "not_confident"]
    assert goal["verdict"] == "not_confident" and got["n_samples"] == 2000
    # Why, and how many draws would do, are those of the open stage.
    assert goal["event_h"] == got["by_period"]["2035"]["event_h"]


def test_a_rare_outage_counts_in_the_stage_that_it_can_hurt():
    units = (CoptUnit("a", 10.0, 1e-4, mttr_hours=24.0), CoptUnit("b", 10.0, 0.0, mttr_hours=24.0))  # fmt: skip
    plan = _staged(5.0, 15.0, units=units)
    line = 1e-4 * 8760  # hours a year of 2035 alone
    got = _draw(plan, 15 * 0.5 * line, every_stage=True, limit=500)["goal"]
    assert [s["verdict"] for s in got["stages"]] == ["pass", "not_confident"]
    assert got["settle_draws"] > 500  # more draws would hold the outage often enough
    assert got["stages"][1]["lole_ci_h_per_year"][1] > line


def test_a_line_is_sharpened_for_the_stage_that_it_holds_back():
    store = mc.StorageSpec("s", 10.0, 5000.0, 1.0, 1.0)
    units = (CoptUnit("a", 10.0, 1e-5, mttr_hours=24.0), CoptUnit("b", 10.0, 0.0, mttr_hours=24.0))  # fmt: skip
    plan = _staged(5.0, 8.0, units=units, storage=(store,))
    crude = max(E.PlanDraws(plan, 1.0).lines[0].hours[k] / y for k, y in enumerate((5.0, 10.0)))  # fmt: skip
    got = _draw(plan, 15 * 0.5 * crude, every_stage=True, limit=2000)["goal"]
    assert [s["verdict"] for s in got["stages"]] == ["pass", "pass"]


# ── How often the rule is wrong ───────────────────────────────────────────


def _called(seeds: int, p: float, least: float, plain: bool = False) -> tuple:
    """The share of plans exactly at the goal called reached and missed. Half of
    the shortfall comes from an outage that a draw holds with the chance ``p``."""
    reached = missed = 0
    for seed in range(seeds):
        rng = np.random.default_rng(seed)
        n = COUNTS[-1]
        hours = np.where(rng.random(n) < 0.2, rng.exponential(2.5, n), 0.0)
        held = rng.random(n) < p
        hours[held] += rng.exponential(0.5 / p, held.sum())
        sums, squares = np.cumsum(hours), np.cumsum(hours**2)
        heaviest = np.maximum.accumulate(hours)
        for k in COUNTS:
            mean = sums[k - 1] / k
            sem = math.sqrt((squares[k - 1] / k - mean**2) / (k - 1))
            if plain and 0.0 < mean < 1.0:
                sem *= math.sqrt(mean)  # takes the rule's own factor out again
            got = lv.decided(mean, sem, heaviest[k - 1] / k, 1.0, WIDTH, 0.0, k * p >= least)  # fmt: skip
            if got:
                reached, missed = reached + (got == "pass"), missed + (got == "miss")
                break
    return reached / seeds, missed / seeds


def test_a_plan_exactly_at_the_goal_is_rarely_called_either_way():
    """Allowed: 2.5 % each side, 3.6 % with the scatter of 1,000 seeds."""
    reached, missed = _called(1000, 0.00285, ro.DECIDE_DRAWN)
    assert reached <= 0.036 and missed <= 0.036
    # Both parts of the rule are needed.
    assert _called(1000, 0.00285, ro.MIN_DRAWN)[0] > 0.036
    assert _called(1000, 0.00285, ro.MIN_DRAWN, plain=True)[0] > 0.07


def test_an_iterate_keeps_the_missing_upper_end_of_a_miss():
    from services.adequacy.coupling import _mc_block

    assert _mc_block({"lole_hours": 3.4, "lole_ci": [2.9, None]})["lole_ci"] == [2.9, None]  # fmt: skip


# ── Studies (E4-32) ───────────────────────────────────────────────────────


def _hub_only():
    return _plan(feeders=())


def _verdicts(goal, draws, runs=300, **kw):
    """How often a plan whose draws come from ``draws(rng, n)`` ends "pass" or "miss"."""
    out = {"pass": 0, "miss": 0, None: 0}
    for seed in range(runs):
        plan, rng = E.PlanDraws(_hub_only(), goal, **kw), np.random.default_rng(seed)
        assert plan.need <= plan.first
        hours = draws(rng, plan.limit)
        for n in plan.counts:
            if plan([hours[:n]]):
                break
        out[plan.verdict] += 1
    return {k: v / runs for k, v in out.items()}


def _seldom(chance, long=100.0):
    """A draw is short with ``chance``, then for about ``long`` hours."""

    def draws(rng, n):
        out = np.zeros(n)
        k = rng.binomial(n, chance)
        out[rng.choice(n, k, replace=False)] = rng.exponential(long, k)
        return out

    return draws


@pytest.mark.parametrize("chance", [0.01, 0.002, 0.0005])
def test_a_seldom_and_long_shortfall_exactly_at_the_goal(chance):
    kw = dict(first=2_000, limit=64_000)
    goal = chance * 100.0
    without = _verdicts(goal, _seldom(chance), short=0, **kw)
    assert _verdicts(goal, _seldom(chance), short=30, **kw)["pass"] <= 0.05
    if chance < 0.001:
        assert without["pass"] > 0.07  # why the 30 are needed


@pytest.mark.parametrize("cut_off", [2.0, 50.0])
def test_a_feeder_in_closed_form_exactly_at_the_goal(cut_off):
    """The feeder's hours are in every draw, and no draw's error comes from them."""
    horizon, chance = 168.0, 0.05
    goal = chance * 20.0 * (1.0 - cut_off / horizon) + cut_off
    seen = _verdicts(goal, _seldom(chance, 20.0), short=30, cut_off=[cut_off], limit=32_000)  # fmt: skip
    assert seen["pass"] <= 0.05 and seen["miss"] <= 0.05


def test_a_feeder_in_closed_form_is_added_to_every_draw():
    hub = dataclasses.replace(_hub_only(), periods=(("a", 0, 68), ("b", 68, 168)))
    plan = E.PlanDraws(hub, 70.0, cut_off=[6.8, 50.0])
    a, b = np.array([10.0, 0.0] * 250), np.array([0.0, 4.0] * 250)
    plan([a, b])
    # 10 h become 10 x 0.9 + 6.8 beside period b's 50 h; 4 h become 4 x 0.5.
    each = a * 0.9 + 6.8 + b * 0.5 + 50.0
    low, high = plan._range()
    n, mean, sem, event = plan._at
    assert mean + 56.8 == pytest.approx(each.mean())
    assert sem == pytest.approx(each.std(ddof=1) / math.sqrt(500))
    assert event == pytest.approx(9.0 / 500)  # the heaviest draw without the feeder
    assert plan._short_seen == 500
    assert low == pytest.approx(each.mean() - WIDTH * sem)
    assert high > each.mean()
    # The feeders alone are past the goal, whatever is drawn.
    over = E.PlanDraws(hub, 50.0, cut_off=[6.8, 50.0])
    assert over([a * 0.0, b * 0.0]) is True and over.verdict == "miss"


def test_too_few_draws_with_a_shortfall_decide_only_at_the_last_look():
    few = np.zeros(1000)
    few[::50] = 1.0
    plan = E.PlanDraws(_hub_only(), 5.0, limit=1000, short=30)
    plan.need = 0
    assert plan([few[:500]]) is False and plan._short_seen == 10
    assert plan([few]) is True and plan.verdict == "pass" and plan._short_seen == 20
    early = E.PlanDraws(_hub_only(), 5.0, limit=1000, short=10)
    early.need = 0
    assert early([few[:500]]) is True


def test_a_goal_far_below_one_draw_ends_undecided_with_a_number():
    plan = E.PlanDraws(_hub_only(), 1e-6, limit=1000)
    for n in plan.counts:
        assert plan([np.zeros(n)]) is False
    goal = plan.goal({})
    assert goal["verdict"] == "not_confident"
    assert goal["settle_draws"] == pytest.approx(1e6, rel=1e-6)


def test_without_a_goal_the_precision_stops_it_at_a_look():
    hub = _hub_only()
    plan = E.PlanDraws(hub, None, cov_target=0.05)
    rng = np.random.default_rng(1)
    hours = rng.exponential(2.0, 4000) * (rng.random(4000) < 0.4)
    looks = [n for n in plan.counts if n <= 4000 and not plan([hours[:n]])]
    n, mean, sem, _event = plan._at
    assert looks and plan.settled and sem <= 0.05 * mean
    # It is a share of the mean: hours a hundred times as long need no other number of draws.
    long = E.PlanDraws(hub, None, cov_target=0.05)
    assert [
        k for k in plan.counts if k <= 4000 and not long([100.0 * hours[:k]])
    ] == looks
    # The feeder's hours count as known; no shortfall drawn is not precise.
    assert E.PlanDraws(hub, None, cut_off=[100.0])([hours[:500]]) is True
    none = E.PlanDraws(hub, None, cut_off=[100.0])
    assert none([np.zeros(500)]) is False and none.settled is False


# ── what the draws of a period don't show (E4-39, E4-35, E4-06) ──


def _hours(n, short, hours):
    out = np.zeros(n)
    out[:short] = hours
    return out


def test_few_short_draws_count_what_rare_joint_outages_may_add(monkeypatch):
    """Period b has hardly any draw with a shortfall: its joint line goes on the upper end, at each look's part of
    the error, and holds the goal back."""
    hub = dataclasses.replace(_hub_only(), periods=(("a", 0, 84), ("b", 84, 168)))
    a, b, seen = _hours(500, 60, 1.0), _hours(500, 2, 1.0), []

    def line(res, inputs, areas, *, error, stop_event):
        seen.append((res, error))
        return {**res, "lole_ci": [0.0, res["lole_ci"][1] + 5.0]}

    monkeypatch.setattr(ro, "with_joint_line", line)
    plan = E.PlanDraws(hub, 4.0, limit=1000)
    plan.need = 0
    assert plan([a, b]) is False and plan._joint_h == pytest.approx(5.0)
    [(res, error)] = seen
    assert res["short_draws"]["per_period"] == [60, 2] and res["n_samples"] == 500
    assert error == pytest.approx(0.025 / len(plan.counts))
    assert res["lole_ci"][1] == pytest.approx(plan._range()[1] - 5.0)
    ends = [res["by_period"][x]["lole_ci"][1] for x in "ab"]
    assert ends == pytest.approx(
        [x.mean() + plan.width * x.std(ddof=1) / math.sqrt(500) for x in (a, b)]
    )
    high = E.PlanDraws(hub, 40.0, limit=1000)
    high.need = 0
    assert high([a, b]) is True and high.verdict == "pass"
    # A plan still open by its draws alone: counted at the last look, which ends the drawing, not before.
    for limit, added in ((500, 5.0), (1000, 0.0)):
        near = E.PlanDraws(hub, 0.13, limit=limit)
        near.need = 0
        near([a, b])
        assert near.verdict is None and near._joint_h == pytest.approx(added)
    # Enough short draws in both periods: nothing to add.
    seen.clear()
    done = E.PlanDraws(hub, 4.0, limit=1000)
    done.need = 0
    assert done([a, a]) is True and done.verdict == "pass" and not seen


def test_the_stores_level_at_the_start_is_on_the_upper_end(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        E, "plan_of", lambda *a, **k: SimpleNamespace(left={"_all": (3.0, 9.0)})
    )
    hub = _hub_only()
    hub = dataclasses.replace(hub, periods=(("_all", 0, 168),))
    x = _hours(500, 60, 1.0)
    plan = E.PlanDraws(hub, 3.0, limit=1000)
    plan.need = 0
    assert plan.line_h == 3.0 and plan([x]) is False
    monkeypatch.setattr(E, "plan_of", lambda *a, **k: None)
    free = E.PlanDraws(hub, 3.0, limit=1000)
    free.need = 0
    assert free([x]) is True and plan._range()[1] == pytest.approx(
        free._range()[1] + 3.0
    )


def test_each_combination_of_feeders_that_leaves_a_load_short_has_a_line():
    """Two feeders of 6 and 4 MW for a load of 5 MW: short without the first, or without both, never without the
    second alone."""
    hub = _plan(feeders=(("a", 0.1, 10.0), ("b", 0.2, 10.0)))
    [p] = hub.pockets
    load = np.full(168, 5.0)
    p = dataclasses.replace(
        p, load=load, feeder_mw=(np.full(168, 6.0), np.full(168, 4.0))
    )
    lines = {r.name: r for r in E._pocket_lines(dataclasses.replace(hub, pockets=(p,)))}
    assert set(lines) == {"a", "a and b"}
    assert sum(lines["a"].hours) == pytest.approx(0.1 * 0.8 * 168) and sum(
        lines["a"].mwh
    ) == pytest.approx(0.08 * 168 * 1.0)
    assert sum(lines["a and b"].hours) == pytest.approx(0.02 * 168) and sum(
        lines["a and b"].mwh
    ) == pytest.approx(0.02 * 168 * 5.0)
    whole = {r.name: r for r in E._pocket_lines(hub)}
    assert set(whole) == {"a and b"}


def _stopped_at(at, plan, goal, **kw):
    """The plan drawn until its look at ``at`` draws, when the user stops it."""
    stop = threading.Event()

    class Until:
        def __init__(self, plan):
            self.plan = plan

        def __getattr__(self, name):
            return getattr(self.plan, name)

        def __call__(self, hours):
            last = self.plan(hours)
            if self.plan.looked >= at:
                stop.set()
            return last

    def simulate(inputs, areas, *, until=None, **more):
        return _simulate(inputs, areas, until=until and Until(until), **more)

    return E.draw_plan(simulate, plan, goal, stop_event=stop, keep_stopped=True, **kw)


def test_a_stopped_runs_range_holds_what_units_out_together_may_add():
    """Two units that each carry the load alone: at 1,000 draws none may have shown them out together."""
    plan = _plan(units=((10.0, 0.004), (10.0, 0.004)), feeders=())
    exact = 168 * 0.004**2
    got = _stopped_at(1000, plan, 1.05 * exact)
    assert got["goal"]["verdict"] == "not_confident" and got["goal"]["stopped"] is True
    assert got["n_samples"] == 1000
    low, high = got["goal"]["range_h"]
    assert low <= exact <= high
    assert got["lole_ci"] == got["goal"]["range_h"]
    # Nothing more is worked out after the stop, so the end is above that of a run that ended there by itself.
    whole = _draw(plan, 1.05 * exact, limit=1000)
    assert whole["n_samples"] == 1000 and whole["goal"]["range_h"][1] < high


@pytest.mark.parametrize("stages", [False, True])
def test_the_stop_reaches_what_outages_together_may_add(monkeypatch, stages):
    """At each look, on closing and for the result: that step can take minutes."""
    heard, whole = [], ro.with_joint_line
    monkeypatch.setattr(
        ro,
        "with_joint_line",
        lambda *a, stop_event, **k: (
            heard.append(stop_event) or whole(*a, stop_event=stop_event, **k)
        ),
    )
    plan = _plan(units=((10.0, 0.004), (10.0, 0.004)), feeders=())
    if stages:
        plan = dataclasses.replace(plan, periods=(("a", 0, 84), ("b", 84, 168)))
    _stopped_at(1000, plan, 1.05 * 168 * 0.004**2, every_stage=stages)
    assert len(heard) > 1 and all(x is not None and x.is_set() for x in heard)


def test_a_stop_after_one_period_missed_is_marked():
    """The plan misses whatever the other period does; that one stays open, and the reader hears of the stop."""
    plan, goal = _staged(5.0, 11.0), 15 * 1.02 * BOTH
    got = _stopped_at(1000, plan, goal, every_stage=True)
    words = [s["verdict"] for s in got["goal"]["stages"]]
    assert (got["goal"]["verdict"], words) == ("miss", ["not_confident", "miss"])
    assert got["goal"]["stopped"] is True
    # A stop that comes with everything decided changes nothing.
    whole = _draw(plan, 15 * 0.1 * BOTH, every_stage=True)
    done = _stopped_at(whole["n_samples"], plan, 15 * 0.1 * BOTH, every_stage=True)
    assert done["goal"] == whole["goal"] and "stopped" not in done["goal"]
    assert [s["verdict"] for s in done["goal"]["stages"]] == ["miss", "miss"]


def test_a_feeder_line_counts_only_the_hours_with_a_load():
    """The load stands in half of the first period and not at all in the second."""
    load = np.r_[np.full(42, 5.0), np.zeros(126)]
    hub = dataclasses.replace(_plan(), periods=(("A", 0, 84), ("B", 84, 168)))
    pocket = dataclasses.replace(
        hub.pockets[0], load=load, feeder_mw=(np.full(168, 6.0), np.full(168, 6.0))
    )
    [line] = E._pocket_lines(dataclasses.replace(hub, pockets=(pocket,)))
    assert line.name == "a and b" and line.chance[1] == 0.0
    assert line.hours == pytest.approx((0.05**2 * 42, 0.0))
    assert line.mwh == pytest.approx((0.05**2 * 42 * 5.0, 0.0))
    # Short by a rounding error is not short.
    pocket = dataclasses.replace(
        hub.pockets[0], feeder_mw=(np.full(168, 5.0 - 1e-12), np.full(168, 9.0))
    )
    lines = E._pocket_lines(dataclasses.replace(hub, pockets=(pocket,)))
    assert [x.name for x in lines] == ["a and b"]


def test_the_last_look_counts_what_units_out_together_may_add():
    """As a stop does, also where the draws end undecided; in the range and in the period's own."""
    plan = _plan(units=((10.0, 0.004), (10.0, 0.004)), feeders=())
    exact = 168 * 0.004**2
    got = _draw(plan, 0.95 * exact, limit=4000)
    assert got["rare_outages"] == [] or "u0" not in str(got["rare_outages"])
    assert got["goal"]["verdict"] == "not_confident" and "stopped" not in got["goal"]
    assert got["goal"]["range_h"][1] >= exact
    assert got["by_period"]["ALL"]["lole_ci"][1] >= exact


def test_without_a_goal_the_range_holds_what_is_too_rare_to_draw():
    rare = _plan(units=((10.0, 1e-5), (10.0, 0.0)), load=15.0, feeders=())
    got = _draw(rare, None, limit=1000)
    assert [r["name"] for r in got["rare_outages"]] == ["u0"]
    assert got["lole_ci"][1] >= 1e-5 * 168 and "goal" not in got


def test_the_feeders_that_the_draws_missed_stand_in_the_periods_ranges():
    def bound(res):
        row = res["by_period"]["ALL"]
        low, high = row["lole_ci"]
        return {**res, "by_period": {"ALL": {**row, "lole_ci": (low, high + 5.0)}}}

    plain = _draw(_plan(), 20 * EXACT)["by_period"]["ALL"]["lole_ci"][1]
    got = _draw(_plan(), 20 * EXACT, bound=bound)
    assert got["by_period"]["ALL"]["lole_ci"][1] == pytest.approx(plain + 5.0)


def test_a_stop_that_comes_with_the_precision_is_no_stop():
    got = _stopped_at(500, _plan(), None, cov_target=0.9)
    assert (got["precise"], got["stopped"], got["n_samples"]) == (True, False, 500)
    got = _stopped_at(500, _plan(), None, cov_target=1e-6)
    assert (got["precise"], got["stopped"], got["n_samples"]) == (False, True, 500)


def test_the_progress_of_a_staged_plan_is_that_of_its_open_periods():
    plan = E.PlanDraws(_staged(5.0, 11.0), 1.0)
    stages = E.StageDraws(plan, 1.0, (5.0, 10.0))
    asked = []
    plan.drew = lambda n, wants: asked.append((n, wants))
    stages.stages[0].verdict = "miss"
    stages.stages[0].need, stages.stages[1].need = 600, 700
    stages.drew(500)
    assert asked == [(500, [700])]
