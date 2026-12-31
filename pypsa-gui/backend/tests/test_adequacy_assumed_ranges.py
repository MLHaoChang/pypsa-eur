# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""ASSUMED-RANGE-1: units without published failure data run at a good and a bad end (``assumed_ranges``)."""

from __future__ import annotations

import itertools
import math

import pypsa
import numpy as np
import pytest

from services.adequacy import assumed_ranges as A
from services.adequacy.mc import transition_probs
from services.adequacy.occurrence import resolve_outage_params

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


@pytest.mark.parametrize("bad", [A.End(0.5, 15.0), A.End(4.0, 5.0)])
def test_a_bad_end_better_than_the_good_end_is_refused_with_the_reason(bad):
    with pytest.raises(A.AssumedRangeError, match="at least as bad as the good"):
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
    # The two ends, only the pump bad (reached) and only the mill bad (missed): each is a turn of both of them.
    assert len(seen) == 4
    assert out.settles and out.matter_too == ()


def _hub(ends):
    """A feeder of 2 or 6 h; two diesels that are short only when both are at their bad end; a mill of 0 or 0.5 h."""
    diesels = 7.0 if ends["diesel 1"] == ends["diesel 2"] == HIGH else 0.0
    feeder = 6.0 if ends["feeder"] == HIGH else 2.0
    return feeder + diesels + (0.5 if ends["mill"] == HIGH else 0.0)


def test_a_unit_whose_own_data_cannot_settle_it_names_the_others_that_matter():
    units = {x: _rng() for x in ("feeder", "diesel 1", "diesel 2", "mill")}
    out, seen = _bracket(_hub, units, 3.0, alike=lambda name: name.split()[0])
    # The feeder alone misses 3 h in its bad case; with the feeder good and the rest bad it is 2 + 7 + 0.5.
    assert out.deciding == (("feeder",),)
    assert not out.settles
    # Feeder and diesels good: 2 + 0.5, reached. Feeder and mill good: 2 + 7, missed.
    assert out.matter_too == ("diesel 1", "diesel 2")


def test_where_no_single_other_unit_completes_it_all_others_are_named():
    units = {x: _rng() for x in ("feeder", "a", "b")}

    def model(ends):
        hours = {"feeder": (2.0, 6.0), "a": (0.0, 5.0), "b": (0.0, 5.0)}
        bad = [u for u in ends if ends[u] == HIGH]
        short = sum(hours[u][u in bad] for u in ends)
        # Either of the two alone at its bad end still fits.
        return short - 5.0 if bad in (["a"], ["b"]) else short

    out, _ = _bracket(model, units, 3.0)
    assert out.deciding == (("feeder",),) and not out.settles
    assert out.matter_too == ("a", "b")


MISSED, OPEN, REACHED = [12.0, 12.0], [0.0, 12.0], [2.0, 2.0]


@pytest.mark.parametrize(
    ("all_three", "pairs", "named"),
    [
        (MISSED, {}, ("a", "b", "c")),
        (OPEN, {}, ()),  # whether the feeder's own data settle it is open
        (MISSED, {"bc": OPEN, "ac": OPEN, "ab": OPEN}, ()),
        (MISSED, {"ac": OPEN}, ()),
        (MISSED, {"bc": REACHED, "ac": OPEN}, ("a",)),
    ],
)
def test_others_matter_too_only_where_their_cases_are_decided(all_three, pairs, named):
    """The feeder decides alone. With it at its good end: all of a, b and c bad, then each pair of them bad."""

    def run(ends):
        bad = "".join(u for u in ends if ends[u] == HIGH)
        if "feeder" in bad:
            ci = MISSED
        elif bad == "abc":
            ci = all_three
        else:
            ci = pairs.get(bad, MISSED) if len(bad) == 2 else REACHED
        return {"lole_ci": ci, "eue_ci": ci}

    units = {x: _rng() for x in ("feeder", "a", "b", "c")}
    harms = dict.fromkeys(units, False)
    out = A.bracket(run, units, judge=_judge(3.0), failing_helps=harms)
    assert out.deciding == (("feeder",),) and not out.settles and not out.crossed
    assert out.matter_too == named


@pytest.mark.parametrize(
    ("mixes", "cause", "deciding"),
    [(OPEN, "not_looked", ()), (MISSED, "units", (("a",), ("b",), ("c",)))],
)
def test_ends_the_other_way_round_say_nothing_of_the_mixes(mixes, cause, deciding):
    """Unlike stores: the bad ends reach the goal and the good ones miss it. Every unit is turned from both ends."""
    seen = []

    def run(ends):
        seen.append(ends)
        ci = {0: MISSED, 3: REACHED}.get(sum(e == HIGH for e in ends.values()), mixes)
        return {"lole_ci": ci, "eue_ci": ci}

    units = {x: _rng() for x in "abc"}
    harms = dict.fromkeys(units, False)
    out = A.bracket(run, units, judge=_judge(3.0), failing_helps=harms, turn_all=True)
    assert len(seen) == 2 + 2 * 3
    assert (out.verdict, out.cause, out.deciding) == ("inconclusive", cause, deciding)
    assert out.crossed is bool(deciding)
    assert (out.settles, out.matter_too) == (False, ())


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
    # The two ends; both mills bad with a good pump, which is also only the pump good; one mill good; one mill bad;
    # only the pump bad follows from "one mill good", which has a bad pump too. A mill is out 400 h a year, so one bad
    # mill reaches 500 h and two miss it.
    assert len(seen) == 5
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
    left = itertools.chain([True], itertools.repeat(False))
    out, seen = _bracket(_series, units, 100.0, time_left=lambda: next(left))
    assert len(seen) == 3
    assert (out.verdict, out.cause, out.deciding) == ("inconclusive", "not_looked", ())


def test_the_search_ends_where_most_cases_stay_undecided():
    """Ten equal machines of 400 h, all bad 3,271 h, all good 99 h, and a figure is known to 1,500 h: with nine (3,015 h)
    or one (485 h) of them bad a goal of 1,700 h stays open."""
    units = {f"u{i}": _rng() for i in range(10)}
    out, seen = _bracket(_series, units, 1700.0, spread=1500.0)
    assert (out.verdict, out.cause, out.deciding) == ("inconclusive", "not_looked", ())
    assert len(seen) == 2 + A.MAX_OPEN


def test_a_turn_that_follows_from_another_is_not_run():
    """Eight pumps and a mill that decides alone: its two turns settle those of every pump after it."""
    units = {"mill": _rng()} | {f"u{i}": _rng(bad=A.End(1.0, 11.0)) for i in range(8)}
    out, seen = _bracket(_series, units, 200.0)
    assert (out.cause, out.deciding, out.settles) == ("units", (("mill",),), True)
    assert len(seen) == 4


def test_what_decides_is_what_turning_every_unit_finds():
    """Made-up fleets, hours adding up: against the definition, each unit turned alone from both ends."""
    rng, found = np.random.default_rng(3), set()
    for _ in range(300):
        names = [f"u{i}" for i in range(int(rng.integers(1, 7)))]
        extra = dict(zip(names, rng.integers(1, 9, len(names)) * 40.0))
        units = {
            u: _rng(good=A.End(0.0, 0.0), bad=A.End(1.0, h)) for u, h in extra.items()
        }
        goal = float(rng.uniform(0.0, sum(extra.values()))) + 0.5

        def hours(bad):
            return sum(extra[u] for u in bad)

        out, seen = _bracket(
            lambda ends: sum(e.hours_to_repair for e in ends.values()), units, goal
        )
        total = hours(names)
        if total <= goal:
            assert out.verdict == "pass"
            continue
        want = {u for u in names if total - extra[u] <= goal or extra[u] > goal}
        assert {u for g in out.deciding for u in g} == want
        assert out.cause == ("units" if want else "several")
        if want:
            assert out.settles == (hours(set(names) - want) <= goal)
        assert len(seen) <= 2 + 2 * len(names) + 3 + len(names)
        found.add((out.cause, out.settles, len(want) > 1))
    assert len(found) >= 4  # one, several and none that decide were all among them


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
    # Two ends, and each unit bad alone, which is the other one good alone: both decide.
    assert len(seen) == 4
    assert out.result["lole_ci"] == [100.0, 300.0]
    assert (out.verdict, out.cause) == ("inconclusive", "units")
    assert out.crossed and not out.settles  # both ends reach it, a mix misses it
    out, _ = _bracket(model, units, 500.0, turn_all=True)
    assert out.verdict == "pass" and out.proven is False
    assert _bracket(model, units, 500.0)[0].proven is True
    # Without all the turns there is no answer at all.
    out, _ = _bracket(model, units, 500.0, turn_all=True, time_left=lambda: False)
    assert (out.verdict, out.cause) == ("inconclusive", "not_looked")


@pytest.mark.parametrize("high", [100.0, 300.0])
def test_no_other_case_runs_once_an_end_stays_undecided(high):
    """No mix of the ends can change that verdict (GK A2 on E4-40), and a staged site took an hour for them."""
    units = {"a": _rng(), "b": _rng(good=A.End(2.0, 20.0))}

    def judge(res):
        return "fail" if res["lole"] > 200.0 else "inconclusive"

    seen = []

    def run(ends):
        seen.append(ends)
        x = high if ends["a"] == HIGH else 100.0
        return {"lole": x, "lole_ci": [x, x], "eue_ci": [x, x]}

    out = A.bracket(run, units, judge=judge, failing_helps=dict.fromkeys(units, False), turn_all=True)  # fmt: skip
    assert len(seen) == 2
    assert (out.verdict, out.cause, out.crossed) == ("inconclusive", "draws", False)


# ── what a component row asks for ─────────────────────────────────────────


@pytest.fixture
def mill(monkeypatch):
    classes = {
        "ball_mill": A.MachineClass("Ball mill", _rng(), "p. 1", "p. 2"),
        "tank": A.MachineClass("Ammonia tank", _rng(bad=None), "p. 3"),
    }
    monkeypatch.setattr(A, "CLASSES", classes)


def _resolved(carrier="wind", **columns):
    n = pypsa.Network()
    n.add("Bus", "site")
    n.add("Generator", "u", bus="site", p_nom=10.0, carrier=carrier)
    for col, value in columns.items():
        n.generators[col] = [value]
    return resolve_outage_params(n, "generators").loc["u"]


OWN = {
    "outage_range": "own",
    "failures_per_year_good": 1.0,
    "repair_hours_good": 10.0,
    "failures_per_year_bad": 4.0,
    "repair_hours_bad": 100.0,
}


@pytest.mark.parametrize("columns", [{"outage_range": " ball_mill "}, OWN])
def test_a_unit_with_a_range_resolves_to_its_bad_end(mill, columns):
    row = _resolved(**columns)
    assert row["source"] == A.SOURCE and row["basis"] == "FOR"
    assert (row["rate"], row["mttr_hours"]) == (HIGH.out, 100.0)
    assert row["range"] == _rng()


def test_a_typed_rate_wins_and_the_range_wins_over_the_library(mill):
    row = _resolved(outage_range="ball_mill", outage_rate_value=0.02, mttr_hours=5.0)
    assert (row["source"], row["rate"], row["range"]) == ("asset", 0.02, None)
    assert _resolved("ocgt", outage_range="ball_mill")["source"] == A.SOURCE
    assert _resolved("ocgt", outage_range="")["source"] == "carrier_default"
    for blank in ("", None, float("nan"), "nan"):
        assert _resolved(outage_range=blank)["source"] == "missing"


def test_a_typed_rate_without_a_repair_time_takes_the_hours_of_the_bad_case(mill):
    """No unit is refused for the repair time that nobody gave: the library's where it has one, else the range's."""

    def repair(*carrier, **own):
        row = _resolved(*carrier, outage_rate_value=0.02, **own)
        assert (row["source"], row["rate"], row["range"]) == ("asset", 0.02, None)
        return row["mttr_hours"], row["mttr_source"]

    assert repair(outage_range="ball_mill") == (100.0, A.SOURCE)
    assert repair(outage_range="ball_mill", mttr_hours=5.0) == (5.0, "asset")
    assert repair("ocgt", outage_range="ball_mill")[1] == "carrier_default"
    assert repair(outage_range="tank") == (LOW.hours_to_repair, A.SOURCE)
    for none in ("", "no such class"):
        assert repair(outage_range=none)[1] == "missing"


def test_a_class_without_a_bad_end_resolves_to_its_good_end(mill):
    row = _resolved(outage_range="tank")
    assert row["rate"] == LOW.out and row["range"].bad is None


@pytest.mark.parametrize(
    "columns",
    [
        {"outage_range": "no such class"},
        {**OWN, "failures_per_year_good": float("nan")},
        {**OWN, "repair_hours_bad": float("nan")},
        {**OWN, "failures_per_year_bad": 0.05},
        {**OWN, "failures_per_year_bad": "many"},
        {**OWN, "repair_hours_bad": 1e9},
    ],
)
def test_a_range_that_cannot_be_read_is_never_taken_as_no_failures(mill, columns):
    row = _resolved(**columns)
    assert (
        row["source"] == A.SOURCE and math.isnan(row["rate"]) and row["range"] is None
    )
    with pytest.raises(A.AssumedRangeError):
        A.range_of(columns)


def test_own_numbers_may_leave_the_bad_case_open():
    own = {k: v for k, v in OWN.items() if not k.endswith("_bad")}
    assert A.range_of(own) == A.Range(LOW, None)


# ── the classes the app knows ─────────────────────────────────────────────

#: Hours out in a year at the good and the bad end, as chosen from the sources (GK A2, 23 December 2026).
HOURS_OUT = {
    "primary_crusher": (76.63, 2255.0),
    "grinding_mill": (33.6, 644.1),
    "flotation_line": (34.02, 290.55),
    "stockpile_with_feeders_and_belts": (13.2, 471.75),
    "fuel_cell": (8760 * 67 / 2763, 8760 * 1687 / 3104),
    "battery": (10.0, 1008.0),
    "ammonia_synthesis": (43.04, 143.915),
    "electrolyser": (350.4, 2920.0),
    "hydrogen_store": (103.6, 2116.8),
    "wind_farm": (26.6, 237.0),
    "solar_park": (2.97, 473.36),
    "diesel_engine": (0.5827 * 25.74, 1080.28),
    "gas_engine": (50.245, 1080.28),
    "gas_turbine": (47.402, 1339.6725),
    "combined_cycle": (72.93, 792.765),
    # 1/65 x 1,178.5 + 1/48 x 15, and 0.0283 x 3,311 + 1/24 x 95.
    "grid_connection": (1178.5 / 65 + 15 / 48, 93.7013 + 95 / 24),
    # The example its note names, 192 h.
    "grid_connection_with_spare_transformer": (192 / 65 + 15 / 48, 5.4336 + 95 / 24),
    "grid_connection_without_transformer": (15 / 48, 95 / 24),
}


def test_every_class_has_both_ends_and_says_what_they_rest_on():
    assert set(A.CLASSES) == set(HOURS_OUT)
    for key, c in A.CLASSES.items():
        assert c.label and c.good_source and c.bad_source, key
    # Two surveys of this very machine; the others lean on a comparable machine, one site or numbers worked out.
    assert [k for k, c in A.CLASSES.items() if c.published] == ["wind_farm"]


@pytest.mark.parametrize("key", HOURS_OUT)
@pytest.mark.parametrize("which", [0, 1])
def test_the_chain_an_engine_builds_is_out_for_the_share_of_the_table(key, which):
    """The survey of fuel cells counts running hours, the logs count the calendar: the share out is what holds."""
    end = (A.CLASSES[key].range.good, A.CLASSES[key].range.bad)[which]
    t = transition_probs(end.out, end.hours_to_repair)
    out = t.p_fail / (t.p_fail + t.p_repair)
    assert out == pytest.approx(HOURS_OUT[key][which] / 8760, rel=1e-9)


@pytest.mark.parametrize(
    ("key", "typical"),
    [
        ("diesel_engine", "6.5 %"),
        ("gas_engine", "6.5 %"),
        ("gas_turbine", "10.6 %"),
        ("combined_cycle", "5.0 %"),
    ],
)
def test_an_engine_says_where_typical_fleets_lie_and_which_records_to_enter(
    key, typical
):
    said = {r["key"]: r["note"] for r in A.class_rows()}[key]
    assert typical in said and "failures a year and the mean repair time" in said
    r = A.CLASSES[key].range
    assert r.good.out < float(typical.split()[0]) / 100 < r.bad.out


SPARE = "grid_connection_with_spare_transformer"


@pytest.mark.parametrize(
    ("hours", "good", "bad"),
    [
        (24.0, 24 / 65 + 15 / 48, 0.0283 * 24 + 95 / 24),
        # Twelve months until delivery: the good case keeps the survey's repair of 1,178.5 h.
        (8760.0, 1178.5 / 65 + 15 / 48, 0.0283 * 8760 + 95 / 24),
    ],
)
def test_the_users_replacement_time_sets_both_cases(hours, good, bad):
    r = A.range_of({A.CLASS_COL: SPARE, A.REPLACEMENT_COL: hours})
    assert r.good.out * 8760 == pytest.approx(good)
    assert r.bad.out * 8760 == pytest.approx(bad)


@pytest.mark.parametrize("hours", [None, "", float("nan"), 0.0, -5.0])
def test_a_connection_with_a_spare_needs_the_users_hours(hours):
    with pytest.raises(A.AssumedRangeError, match="hours until the transformer"):
        A.range_of({A.CLASS_COL: SPARE, A.REPLACEMENT_COL: hours})


def test_a_connection_without_a_stated_spare_says_what_a_new_one_takes():
    rows = {r["key"]: r for r in A.class_rows()}
    said = rows["grid_connection"]["note"]
    assert (
        "12 to 24 months" in said
        and "line or cable" in said
        and A.CLASSES[SPARE].label in said
    )
    # No hours of the app's own: the example is words, not a case.
    assert rows[SPARE]["good"] is None and rows[SPARE]["bad"] is None
    assert rows[SPARE]["asks_replacement_hours"] and "192 h" in rows[SPARE]["note"]
    # With the user's hours: 1/65 x 48 and 1/48 x 15; 0.0283 x 48 and 1/24 x 95 h a year.
    row = {r["key"]: r for r in A.class_rows(48.0)}[SPARE]
    good, bad = (
        row[k]["failures_per_year"] * row[k]["repair_hours"] for k in ("good", "bad")
    )
    assert good == pytest.approx(48 / 65 + 15 / 48, rel=1e-3)
    assert bad == pytest.approx(0.0283 * 48 + 95 / 24, rel=1e-3)
    assert "table 3, p. 7" in row["good"]["source"] and "FNN" in row["bad"]["source"]
    # Hours that make no case show none.
    assert {r["key"]: r for r in A.class_rows(-1.0)}[SPARE]["good"] is None


def test_long_repairs_do_not_make_a_bad_end_look_better():
    """2.8 failures a year against 3.2, but out for 54 % of the year against 2.4 %."""
    r = A.CLASSES["fuel_cell"].range
    assert r.bad.failures_per_year < r.good.failures_per_year
    assert r.bad.out > r.good.out


def test_fewer_failures_do_not_make_an_end_better():
    """An electrolyser seen in operation: 2 long stops a year against 7 short ones."""
    assert _rng(good=A.End(7.3, 48.0), bad=A.End(2.0, 1460.0)).bad.out > 0.3


def test_a_class_reads_as_its_key_does():
    """The closed asset card names the choice from its key (``rangeName`` in AssumedRangeNote.tsx)."""
    for key, c in A.CLASSES.items():
        assert c.label == key.replace("_", " ").capitalize()


def test_a_bad_case_better_than_the_good_one_is_a_fault_not_a_verdict():
    """GK A2 (14): both cases reach the goal, yet more outages gave fewer hours; the user is told."""

    def upside_down(ends):
        return 1.0 if ends["a"] == HIGH else 5.0

    out, _ = _bracket(upside_down, {"a": _rng()}, 10.0, spread=0.1)
    assert (out.verdict, out.cause) == ("inconclusive", "fault")
    # Within the draws' own error, or with unlike stores, it can be true.
    for more in ({"spread": 2.0}, {"spread": 0.1, "turn_all": True}):
        assert _bracket(upside_down, {"a": _rng()}, 10.0, **more)[0].cause != "fault"


def test_a_missed_goals_open_range_is_no_fault():
    def run(ends):
        bad = ends["a"] == HIGH
        return {"lole_ci": [9.0, None] if bad else [1.0, 2.0], "eue_ci": None}

    out = A.bracket(
        run, {"a": _rng()}, failing_helps={"a": False},
        judge=lambda r: "fail" if r["lole_ci"][1] is None else "pass")  # fmt: skip
    assert out.cause == "units" and list(out.result["lole_ci"]) == [1.0, None]


def test_a_repair_time_typed_beside_a_range_is_not_read(mill):
    row = _resolved("gas", outage_range="ball_mill", mttr_hours=500.0)
    assert row["mttr_source"] == A.SOURCE
    assert row["mttr_hours"] == 100.0
    assert _resolved("gas", mttr_hours=500.0)["mttr_source"] == "asset"


@pytest.mark.parametrize("turn_all", [False, True])
def test_a_case_with_few_draws_never_settles_the_goal(turn_all):
    """E4-40, GK A2: only the cases after a bad end that misses and a good end that reaches the goal are run with
    ``range_certificate.SIDE_DRAWS``. Whatever they find, the answer stays open."""
    from services.adequacy import range_certificate as R

    units = {"a": _rng(), "b": _rng(), "c": _rng()}
    sides = 0
    for found in itertools.product(("pass", "fail", "inconclusive"), repeat=6):
        said, few = ["fail", "pass", *found, *["inconclusive"] * 9], []

        def run(ends):
            limit = R.case_limits(500, said[: len(few)])["limit"]
            few.append(limit == R.SIDE_DRAWS)
            return {**_run(_series)(ends), "said": said[len(few) - 1]}

        out = A.bracket(
            run,
            units,
            judge=lambda r: r["said"],
            failing_helps=dict.fromkeys(units, False),
            turn_all=turn_all,
        )
        assert out.verdict == "inconclusive"
        assert few[:2] == [False, False] and all(few[2:])
        sides += len(few) - 2
    assert sides > 1000
    # Where both ends agree or one is open, every case is run in full.
    for two in itertools.product(("pass", "fail", "inconclusive"), repeat=2):
        full = R.case_limits(500, list(two))["limit"] == R.CASE_DRAWS
        assert full is (set(two) != {"pass", "fail"})


@pytest.mark.parametrize("period", ["period", "good_period", None])
def test_a_staged_plan_names_the_feeder_without_hours(period):
    from services.adequacy import range_text

    said = {
        "cause": "draws",
        "every_mix": True,
        "units": [],
        "plants": [],
        "good_case": {"lole_h_per_year": 9.0},
        "feeders": {"names": ["f"], "h_per_year": 1.95, "of_h_per_year": 1.97},
        **({period: "2027"} if period else {}),
    }
    first = range_text.notes("inconclusive", said, shared=True)[0]
    counts = (
        " Its failure data counts too, beside what the study can't show for certain."
    )
    assert first == counts.join(
        [
            "Over all periods together, most of the hours short in the good case come from outages of “f” alone."
            if period
            else "Of the 1.97 h a year in the good case, 1.95 h come from outages of “f” alone.",
            "",
        ]
    )
    said["feeders"]["h_per_year"] = 0.9
    assert "“f”" not in range_text.notes("inconclusive", said, shared=True)[0]
