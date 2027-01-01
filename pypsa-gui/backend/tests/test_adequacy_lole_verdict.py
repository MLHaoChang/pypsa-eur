# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Adequacy loops 04: the one LOLE-vs-goal rule (`lole_verdict`)."""

from __future__ import annotations

import math

import pytest

from services.adequacy.lole_verdict import event_hours, lole_verdict

CAP = 2000


@pytest.mark.parametrize(
    "lole,ci,target,event,verdict",
    [
        (2.5, (2.0, 3.0), 2.0, 0.73, "miss"),
        # confident arm: CI upper at the goal is a pass (<=), just above is not
        (1.46, (1.0, 2.0), 2.0, 0.73, "pass"),
        (1.46, (1.0, 2.0001), 2.0, 0.73, "not_confident"),
        # one-hour arm: lole + event exactly at the goal passes (<=)
        (1.27, (0.5, 2.5), 2.0, 0.73, "pass"),
        (1.28, (0.5, 2.5), 2.0, 0.73, "not_confident"),
        # the issue's eh_h2_hub case: 1.46 + 0.73 = 2.19 > 2
        (1.46, (0.4, 2.5), 2.0, 0.73, "not_confident"),
        # the estimate at the goal is not above it
        (2.0, (1.0, 3.0), 2.0, 0.0, "pass"),
        (2.0, (1.0, 3.0), 2.0, 0.73, "not_confident"),
        (0.0, (0.0, 0.0), 2.0, 0.73, "pass"),
        # no event size known: only the confident arm can pass
        (0.5, (0.0, 2.5), 2.0, None, "not_confident"),
    ],
)
def test_the_verdict_table(lole, ci, target, event, verdict):
    assert lole_verdict(lole, ci, target, event, 500, CAP)["verdict"] == verdict


def test_settle_draws_is_where_the_upper_bound_reaches_the_goal():
    v = lole_verdict(1.46, (0.4, 2.52), 2.0, 0.73, 500, CAP)
    # 500 * ((2.52 - 1.46) / (2.0 - 1.46))**2 = 1926.4 -> 1927
    assert v["settle_draws"] == 1927 and v["settle_reason"] is None
    assert v["confident"] is False and v["event_h"] == 0.73


@pytest.mark.parametrize(
    "lole,ci,why",
    [
        (1.46, (0.4, 3.0), "beyond the limit of 2000 draws"),
        (2.0, (1.0, 3.0), "the estimate equals the goal"),
        (1.0, (1.0, 1.0), None),  # confident: settled, no draws needed
        (1.5, (1.0, math.nan), "the confidence interval is degenerate"),
        (1.5, (1.0, 1.5), None),  # confident
    ],
)
def test_settle_draws_is_null_with_a_reason(lole, ci, why):
    v = lole_verdict(lole, ci, 2.0, 0.73, 500, CAP)
    assert v["settle_draws"] is None
    assert v["settle_reason"] == why


def test_a_pass_or_a_miss_carries_no_settle_count():
    for lole in (0.1, 3.0):
        v = lole_verdict(lole, (0.0, 3.5), 2.0, 0.73, 500, CAP)
        assert v["verdict"] in ("pass", "miss") and v["settle_draws"] is None


def test_event_hours_is_the_heaviest_weight_over_the_draws_that_ran():
    assert event_hours([1.0, 365.0, 0.0, 30.0], 500, []) == pytest.approx(0.73)
    assert event_hours([0.0, -1.0], 500, []) is None
    for n in (0, None, -1):
        assert event_hours([3.0], n, [9.0]) is None


def test_event_hours_is_the_heaviest_draw_when_it_outweighs_a_snapshot():
    """E2, the hub-like case: one sampled outage shorts several snapshots, so
    the heaviest draw (208.6 h) outweighs the heaviest snapshot (52.14 h).
    The goal is moved to 1.8 h so the case reads not_confident; the shipped
    hub at 2.0 h stays met (1.46 + 0.417 <= 2), as D7 measured.
    BROKEN VARIANT (bite): w_max alone gives 0.104 h and a pass."""
    draws = [0.0] * 496 + [208.6, 208.6, 208.6, 104.2]
    e = event_hours([52.14] * 168, 500, draws)
    assert e == pytest.approx(208.6 / 500)
    lole = sum(draws) / 500  # 1.46
    v = lole_verdict(lole, (0.08, 2.84), 1.8, e, 500, CAP)
    assert v["verdict"] == "not_confident"
    assert (
        lole_verdict(lole, (0.08, 2.84), 1.8, 52.14 / 500, 500, CAP)["verdict"]
        == "pass"
    )


def test_a_one_draw_estimate_is_not_a_pass_eh_datacenter_shape():
    """E2/E7, eh_datacenter as shipped: 1.147 h/yr over 500 draws rests on ONE
    draw (573.5 weighted h), CI [0, 3.40], heaviest snapshot 52.14 h. One more
    such draw gives 2.29 > 2.
    BROKEN VARIANT (bite): w_max alone gives 0.104 h and a false pass."""
    draws = [0.0] * 499 + [573.5]
    lole = sum(draws) / 500
    e = event_hours([52.14] * 168, 500, draws)
    assert e == pytest.approx(lole)
    v = lole_verdict(lole, (0.0, 3.3955), 2.0, e, 500, CAP)
    assert v["verdict"] == "not_confident"
    assert v["settle_draws"] is None
    assert v["settle_reason"] == "beyond the limit of 2000 draws"


def test_event_hours_keeps_the_snapshot_floor_when_nothing_was_sampled():
    """E2, nothing sampled: 0 h with an interval straddling a goal at or below
    one shortfall hour at the heaviest snapshot is not a pass.
    BROKEN VARIANT (bite): the heaviest draw alone gives no event size here,
    caught by the value assertion."""
    e = event_hours([52.14] * 168, 500, [0.0] * 500)
    assert e == pytest.approx(52.14 / 500)
    v = lole_verdict(0.0, (0.0, 0.2), 0.1, e, 500, CAP)
    assert v["verdict"] == "not_confident"


def test_an_infinite_upper_bound_is_degenerate_not_a_crash():
    v = lole_verdict(1.5, (1.0, math.inf), 2.0, 0.73, 500, CAP)
    assert v["verdict"] == "not_confident" and v["confident"] is False
    assert v["settle_draws"] is None
    assert v["settle_reason"] == "the confidence interval is degenerate"


def test_settle_draws_at_the_cap_is_still_a_count():
    # need = 500 * ((3.0 - 1.0) / (2.0 - 1.0))**2 = 2000 == CAP: not beyond it
    v = lole_verdict(1.0, (0.0, 3.0), 2.0, 1.5, 500, CAP)
    assert v["verdict"] == "not_confident"
    assert v["settle_draws"] == CAP and v["settle_reason"] is None


def _net(gen_w=365.0, obj_w=1.0):
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(range(6))
    n.snapshot_weightings["generators"] = gen_w
    n.snapshot_weightings["objective"] = obj_w
    n.snapshot_weightings.loc[n.snapshots[0], "generators"] = 2.0 * gen_w
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=50.0)
    for i in range(3):
        n.add("Generator", f"g{i}", bus="b", p_nom=30.0)
    n.generators["outage_rate_value"] = 0.2
    n.generators["mttr_hours"] = 12.0
    return n


def test_event_h_uses_the_generator_weights_and_the_draws_that_ran(monkeypatch):
    """D1/E1: an adaptive run that stops early, and generator weightings that
    differ from the objective's: event_h is max(heaviest GENERATOR weight,
    heaviest draw) over the draws that produced the estimate, and the draw
    array is exactly the one the mean is taken over."""
    import numpy as np

    from services.adequacy import lole_verdict as lv
    from services.adequacy.mc import mc_adequacy, snapshot_inputs

    seen = {}
    real = lv.event_hours

    def spy(weights, n_samples, draws):
        seen.update(
            weights=np.asarray(weights).copy(),
            n=n_samples,
            draws=np.asarray(draws).copy(),
        )
        return real(weights, n_samples, draws)

    monkeypatch.setattr(lv, "event_hours", spy)
    # GK A (26) F1: several batches, an early stop with n != draws, and the
    # heaviest draw in an EARLIER batch than the last, so passing the last
    # batch's array or the requested draw count would show. Seed 22 is chosen
    # for that shape.
    m = mc_adequacy(
        snapshot_inputs(_net()),
        draws=20,
        batch=20,
        seed=22,
        max_draws=2000,
        cov_target=0.2,
    )
    n = m["n_samples"]
    assert 20 < n < 2000  # several batches, stopped early
    assert seen["n"] == n and len(seen["draws"]) == n
    assert seen["draws"][-20:].max() < seen["draws"].max()  # not in the last batch
    assert seen["draws"].max() > 730.0  # the draw operand decides, not w_max
    assert float(np.mean(seen["draws"])) == pytest.approx(m["lole_hours"])
    assert seen["weights"].max() == pytest.approx(730.0)  # generator, not objective
    assert m["event_h"] == pytest.approx(max(730.0, seen["draws"].max()) / n)


# ── the words a not-confident loop ends on (D4/D5) ─────────────────────────


def _nc_mc(settle_draws=1200, reason=None, event_h=0.73):
    return {
        "lole_hours": 1.46,
        "lole_ci": [0.2, 3.5],
        "goal": {
            "verdict": "not_confident",
            "confident": False,
            "event_h": event_h,
            "settle_draws": settle_draws,
            "settle_reason": reason,
        },
    }


def test_the_not_confident_copy_names_the_settle_and_the_network_left():
    from services.adequacy.lole_verdict import not_confident_copy

    text = not_confident_copy(_nc_mc(), 2.0, "ε = 0.035‱")
    assert text.startswith("Reliability goal not decided")
    assert (
        "one more sampled draw as heavy as the heaviest seen would put it above" in text
    )
    assert "About 1,200 draws would settle it, if the estimate and its range" in text
    assert "not a pass" in text
    assert "so your network is unchanged and does not hold that plan" in text


def test_the_not_confident_copy_says_when_draws_alone_cannot_settle_it():
    from services.adequacy.lole_verdict import not_confident_copy

    text = not_confident_copy(
        _nc_mc(None, "beyond the limit of 2000 draws", None), 2.0, "x"
    )
    assert "beyond the limit of 2000 draws" in text
    assert "did not report" in text


def test_the_not_confident_copy_does_not_claim_a_failed_re_solve():
    from services.adequacy.lole_verdict import not_confident_copy

    text = not_confident_copy(_nc_mc(), 2.0, "x", base_restored=False)
    assert "re-solved" not in text
    assert "did not complete" in text
    assert "does not hold that plan" not in text


def test_goal_fields_prefer_the_nearest_iterate():
    from services.adequacy.lole_verdict import goal_fields

    near = {"mc": _nc_mc()}
    final = {
        "mc": {"goal": {"event_h": 0.1, "settle_draws": None, "settle_reason": None}}
    }
    assert goal_fields(near, final) == {
        "event_h": 0.73,
        "settle_draws": 1200,
        "settle_reason": None,
        "range_h": None,
        "feeder_text": None,
        "feeds_note": None,
    }
    assert goal_fields(None, final)["event_h"] == 0.1
    assert goal_fields(None, None) == {
        "event_h": None,
        "settle_draws": None,
        "settle_reason": None,
        "range_h": None,
        "feeder_text": None,
        "feeds_note": None,
    }


def test_a_rare_outage_and_a_second_result_both_hold_a_pass_back():
    """Two results, either of which may be the right one (E4-32): an outage too rare to draw in one keeps the plan
    undecided and stays named, whatever the other says; decided on both sides, their disagreement is the reason."""
    from services.adequacy.enough_draws import _of_both

    def one(hours, verdict, held=()):
        high = None if verdict == "miss" else hours + 4.5
        goal = {"verdict": verdict, "confident": verdict == "pass", "range_h": [hours, high],
                "settle_draws": None, "settle_reason": None, **({"held_by": list(held)} if held else {})}  # fmt: skip
        return {"lole_hours": hours, "n_samples": 500, "goal": goal}

    held = one(0.0, "not_confident", ["grid"])
    for other in (one(0.2, "pass"), one(2.0, "miss")):
        for got in (_of_both(held, other), _of_both(other, held)):
            assert got["verdict"] == "not_confident" and got["held_by"] == ["grid"]
    differ = _of_both(one(0.0, "pass"), one(2.0, "miss"))
    assert differ["verdict"] == "not_confident" and "held_by" not in differ
    assert "only one of the two results" in differ["settle_reason"]


# ── E4-32: what a study says of a plan it could not decide, word for word ──


def _undecided(*, draws=256000, hours=5.6, **goal):
    from services.adequacy.lole_verdict import undecided_text

    block = {"verdict": "not_confident", "range_h": [5.0, 6.4], "settle_draws": None, "settle_reason": None, "limit_draws": 256000}  # fmt: skip
    return undecided_text(
        {"n_samples": draws, "lole_hours": hours, "goal": block | goal}, 6.0, 2.0
    )


_AT_THE_END = (
    "Reliability goal not decided: after 256,000 simulated draws, the most there are, it is not clear whether the goal is met. The estimate is 2.8 h/yr without "
    "supply, almost surely between 2.5 and 3.2 h/yr, and the goal is 3 h/yr. "
)
_STOPPED = _AT_THE_END.replace(
    "after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.",
    "stopped after 4,000 simulated draws.",
)
_RARE = "Outages of “grid” are too rare to draw often enough. "
_JOINT = "Units that rarely fail at the same time may cost more than the draws show. "
_START = (
    "How full the storage is at the start of the modelled time can still change the result: model a longer time, or "
    "plan a little more supply. "
)
_CHECK = "Check their outage data, or plan supply for such an outage."


@pytest.mark.parametrize(
    "goal, said",
    [
        ({"settle_draws": 900000}, _AT_THE_END + "More draws than the app can make would be needed. Plan a little more supply, or allow more shortfall."),
        ({"settle_draws": 9000, "stopped": True, "draws": 4000}, _STOPPED + "About 9,000 draws would decide it. Run the study again to the end."),
        # No count that nobody can run (UX (68)).
        ({"settle_draws": 900000, "stopped": True, "draws": 4000}, _STOPPED + "Run the study again to the end."),
        ({"settle_draws": 256000, "draws": 128000, "stopped": True}, _STOPPED.replace("4,000", "128,000") + "About 256,000 draws would decide it. Run the study again to the end."),
        ({}, _AT_THE_END + "The estimate lies on the goal itself, so more draws would not decide it. Plan a little more supply, or allow more shortfall."),
        ({"held_by": ["grid"]}, _AT_THE_END + _RARE + _CHECK),
        ({"held_by_also": ["joint"]}, _AT_THE_END + _JOINT + _CHECK),
        ({"held_by_also": ["joint"], "stopped": True, "draws": 4000}, _STOPPED + _JOINT + _CHECK + " Or run the study again to the end: more draws can show it."),
        ({"held_by_also": ["start"], "stopped": True, "draws": 4000}, _STOPPED + _START.rstrip()),
        ({"held_by_also": ["start"]}, _AT_THE_END + _START.rstrip()),
        ({"held_by": ["grid"], "held_by_also": ["joint", "start"]}, _AT_THE_END + _RARE + _JOINT + _START + _CHECK),
    ],
)  # fmt: skip
def test_an_undecided_study_says_why_and_what_to_do(goal, said):
    goal = dict(goal)
    assert _undecided(draws=goal.pop("draws", 256000), **goal) == said


def test_feeders_that_are_only_bounded_are_the_reason_given():
    """E4-13: more draws settle nothing there, so neither a study nor a loop offers them."""
    from services.adequacy import lole_verdict as lv

    why = "feeder “a” has no outage data. Its data would settle it."
    assert _undecided(feeder_text=why) == f"Reliability goal not decided: {why}"
    goal = {
        "verdict": "not_confident",
        "range_h": [5.0, 6.4],
        "settle_draws": 9000,
        "limit_draws": 256000,
        "feeder_text": why,
    }
    text = lv.not_confident_copy(
        {"n_samples": 4000, "lole_hours": 5.6, "lole_ci": [5.0, 6.4], "goal": goal},
        6.0,
        "a margin of 5%",
    )
    assert (
        f"Reliability goal not decided for the plan at a margin of 5%: {why} " in text
    )
    assert "9,000" not in text


def test_an_undecided_study_names_what_else_kept_it_open():
    from services.adequacy import lole_verdict as lv

    where = "The shortfall is almost surely between 2.5 and 3.2 h/yr, and the goal is 3 h/yr."
    assert _undecided(settle_reason=lv.ONE_OF_TWO) == (
        f"Reliability goal not decided: {lv.ONE_OF_TWO}. {where} State which connection limits the site, or plan a little more supply."
    )
    assert _undecided(settle_reason=lv.OTHER_MISSING) == (
        f"Reliability goal not decided: {lv.OTHER_MISSING}. Run the study again to the end."
    )
    assert _undecided(settle_reason=lv.STAGE_MISSING) == (
        f"Reliability goal not decided: {lv.STAGE_MISSING}, so the goal could not be checked in each one. "
        "Run the study again. If this stays, tell the person who looks after the app."
    )


def test_an_undecided_staged_study_speaks_of_its_worst_period():
    """The period's hours are per year already; "Not decided" stays in front of it."""
    worst = {"period": "2035", "lole_h_per_year": 2.8, "lole_ci_h_per_year": [2.5, 3.2]}
    said = _undecided(hours=1.0, range_h=[0.5, 1.5], stages=[worst], worst_stage=worst)
    assert said.startswith(
        "Reliability goal not decided: in the 2035 period, after 256,000 simulated draws, the most there are, it is not clear whether the goal is met. "
        "The estimate is 2.8 h/yr without supply, almost surely between 2.5 and 3.2 h/yr, and the goal is 3 h/yr. "
    )


def test_only_a_missed_period_may_have_an_open_range():
    from services.adequacy.lole_verdict import read_stages

    def read(verdict, high):
        row = {"period": "2035", "years": 10.0, "verdict": verdict, "lole_h_per_year": 4.0,
               "lole_ci_h_per_year": [3.5, high]}  # fmt: skip
        return read_stages({"stages": [row], "worst_stage": row}) is not None

    assert read("fail", None) and read("pass", 4.5) and read("fail", 4.5)
    assert not read("pass", None) and not read(None, None)
    assert not read("fail", 3.0)  # the ends the wrong way round


def _two(*rows):
    """A result with the hours and the verdict of each period; its own verdict as the engine gives it."""
    words = [w for _h, w in rows]
    word = "miss" if "miss" in words else "pass" if set(words) == {"pass"} else "not_confident"  # fmt: skip
    stages = [{"period": str(2025 + 10 * k), "years": 10.0, "lole_h_per_year": h, "verdict": w,
               "lole_ci_h_per_year": [h - 0.5, None if w == "miss" else h + 0.5]}
              for k, (h, w) in enumerate(rows)]  # fmt: skip
    hours = 10.0 * sum(h for h, _w in rows)
    goal = {"verdict": word, "confident": word == "pass", "range_h": [hours - 1, None if word == "miss" else hours + 1],
            "settle_draws": None, "settle_reason": None, "stages": stages, "worst_stage": stages[0]}  # fmt: skip
    return {"lole_hours": hours, "n_samples": 500, "goal": goal}


def test_two_results_give_the_figures_of_the_one_with_more_hours():
    from services.adequacy.enough_draws import _of_both

    low, high = _two((1.0, "pass"), (0.5, "pass")), _two((2.0, "pass"), (0.25, "pass"))
    for got in (_of_both(low, high), _of_both(high, low)):
        assert got["verdict"] == "pass" and got["range_h"] == [14.0, 23.5]
        assert "stopped" not in got
        assert [s["lole_h_per_year"] for s in got["stages"]] == [2.0, 0.5]
        assert [s["lole_ci_h_per_year"] for s in got["stages"]] == [[0.5, 2.5], [-0.25, 1.0]]  # fmt: skip
        assert got["worst_stage"]["lole_h_per_year"] == 2.0


@pytest.mark.parametrize("which", [0, 1])
def test_a_stop_of_either_of_two_results_is_kept(which):
    from services.adequacy.enough_draws import _of_both

    pair = [_two((1.0, "not_confident"), (0.5, "pass")) for _ in range(2)]
    pair[which]["goal"]["stopped"] = True
    assert _of_both(*pair)["stopped"] is True
    # The figures can be those of the one that was not stopped.
    pair[which] = _two((9.0, "miss"), (0.5, "not_confident"))
    pair[which]["goal"]["stopped"] = True
    assert _of_both(*pair)["stopped"] is True


def test_two_results_that_miss_in_periods_of_their_own_miss():
    """Whichever is right, the plan misses; no period is a miss in both, so the periods are those of one result."""
    from services.adequacy.enough_draws import _of_both

    a = _two((9.0, "miss"), (0.5, "pass"))
    apart = _of_both(a, _two((0.5, "pass"), (8.0, "miss")))
    assert apart["verdict"] == "miss" and apart["stages"] == a["goal"]["stages"]
    same = _of_both(a, _two((8.0, "miss"), (0.6, "miss")))
    assert [s["verdict"] for s in same["stages"]] == ["miss", "not_confident"]
    assert same["stages"][0]["lole_ci_h_per_year"] == [7.5, None]
