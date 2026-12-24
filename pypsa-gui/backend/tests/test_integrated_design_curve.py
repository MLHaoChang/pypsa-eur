# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Cost against reliability: every simulated set with its cost and its figure, and which sets no other beats."""

import dataclasses
import json
from types import SimpleNamespace

import pytest
from services.integrated_design import contracts as C
from services.integrated_design import curve as V

from tests import test_integrated_design_contracts as M
from tests import test_integrated_design_page_examples as P
from tests import test_integrated_design_words as X

R = dataclasses.replace


def curve(r):
    json.dumps(X.answer(r)["curve"], allow_nan=False)
    return X.answer(r)["curve"]


def points(c, key, goal=0):
    return [p[key] for p in c["goals"]["rows"][goal]["points"]]


def sets(c, key):
    return [s[key] for s in c["sets"]]


def test_every_set_stands_with_its_cost_and_the_figure_of_the_search():
    c = curve(M.result())
    assert (c["cost"], c["currency"], c["count"]) == ("Investment in upgrades", "EUR", "6 designs simulated")  # fmt: skip
    assert sets(c, "amount") == [0.0, 4.0, 10.0, 14.0, 20.0, 24.0]
    assert sets(c, "cost") == ["none", "€ 4", "€ 10", "€ 14", "€ 20", "€ 24"]
    assert sets(c, "name")[0] == "As first dimensioned"
    assert sets(c, "name")[2:5:2] == ["Generator", "2 × Generator"]
    assert points(c, "period") == [None] * 6
    assert sets(c, "tag") == ["As first dimensioned", "", "This design", "", "", ""]
    assert sets(c, "chosen") == [False, False, True, False, False, False]
    (goal,) = c["goals"]["rows"]
    assert goal["axis"] == "Expected shortfall of the critical load (h a year)"
    assert (goal["at"], goal["limit"], goal["lower"]) == (3.0, "at most 3 h a year", True)  # fmt: skip
    assert points(c, "value") == ["9.0", "9.0", "1.0", "1.0", "1.0", "1.0"]
    assert [points(c, k)[2] for k in ("at", "low", "high", "range", "word")] == [1.0, 0.5, 2.0, "0.5 to 2.0", "reached"]  # fmt: skip
    assert points(c, "word")[0] == "not reached"


def test_only_what_no_other_beats_stands_on_the_line():
    r = M.result()
    assert r.upgrade.curves == ((0, 2),)
    assert points(curve(r), "line") == [0, None, 0, None, None, None]


def test_the_figures_of_the_fresh_draws_are_not_mixed_in():
    fresh = M.row(M.G, M.index(2.4, 2.0, 2.9, draws=M.FRESH))
    up = M.upgrade(M.rows(*[X.MISS] * 2, *[X.HIT] * 4), C.PROVEN, 2, confirmed=fresh)
    c = curve(M.result(up=up))
    assert points(c, "value")[2] == "1.0"
    assert c["notes"] == [V.SEARCHED]
    assert curve(X.made(*[X.MISS] * 6, outcome=C.UNREACHABLE, chosen=0))["notes"] == []


def test_without_a_price_a_cost_is_only_a_part_and_the_line_its_own(monkeypatch):
    c = curve(P._no_price())
    assert sets(c, "partial") == [False, False, True, True, True, True]
    assert sets(c, "cost")[2:4] == ["not known", "at least € 4"]
    assert c["notes"][0] == "Without “Generator”: no price yet."
    lines = points(c, "line")
    assert lines[0] == 0
    # One and two units without a price cannot be compared either.
    assert lines[2] == lines[3] != lines[0]
    assert lines[4] not in (None, lines[0], lines[2])


def test_a_set_without_a_figure_is_listed_and_not_drawn():
    c = curve(P._not_judged())
    first = c["goals"]["rows"][0]["points"][0]
    assert (first["at"], first["low"], first["high"], first["line"]) == (None,) * 4
    assert c["goals"]["rows"][0]["left_out"].startswith("1 design has no figure")
    assert (first["value"], first["range"], first["word"]) == ("not judged", "", "not decided")  # fmt: skip


@pytest.mark.parametrize(
    ("dispatch", "value", "word"),
    [
        (C.NOT_SERVED, "cannot serve its load", "not reached"),
        (C.NOT_SOLVED, "not solved", "not decided"),
    ],
)
def test_a_set_that_does_not_work_shows_no_good_figure(dispatch, value, word):
    first = M.row(M.NOTHING, M.index(*X.HIT), dispatch=dispatch, dispatch_reason="x")
    rows = (first, *M.rows(*[X.HIT] * 5, sets=M.SETS[1:]))
    outcome = C.PROVEN if dispatch == C.NOT_SERVED else C.UNDECIDED
    c = curve(M.result(rows, outcome, 1))
    assert [points(c, k)[0] for k in ("at", "value", "word")] == [None, value, word]


def test_a_set_with_one_period_not_judged_is_not_drawn_at_the_other(monkeypatch):
    t = X.W._Told(X.example("eh_concentrator_staged", monkeypatch))
    g, row = t.goals[0], t.up.row
    assert V._point(t, g, row)["at"] is not None
    assert V._point(t, g, row)["period"] in [p.name for p in t.r.site.periods]
    a, *rest = row.indices
    left = R(a, state=C.NOT_JUDGED, reason="x", value=None, low=None, high=None, draws=None, counted=())  # fmt: skip
    indices, t.found = (left, *rest), lambda _row, g: [i for i in indices if i.answers(g.target)]  # fmt: skip
    assert V._judged(t, g, row) is None


def test_a_share_is_drawn_in_percent():
    sold = R(M.GOAL.targets[0], index="share_delivered", unit="share", rule=C.AT_LEAST, subject=C.EXPORT, share_of=C.OF_CONTRACT, limit=0.97)  # fmt: skip
    goal = C.Goal(C.CAPEX, (sold,))
    kw = dict(name="share_delivered", subject=C.EXPORT, unit="share", share_of=C.OF_CONTRACT)  # fmt: skip
    good, bad = M.index(0.98, 0.975, 0.99, **kw), M.index(0.9, 0.88, 0.92, **kw)
    rows = tuple(M.row(u, good if u.counts else bad, goal=goal) for u in M.SETS)
    c = curve(M.result(rows, C.PROVEN, 1, goal=goal))
    g = c["goals"]["rows"][0]
    assert (g["at"], g["lower"], g["unit"]) == (97.0, False, "%")
    p = g["points"][1]
    assert (p["at"], p["low"], p["high"]) == pytest.approx((98.0, 97.5, 99.0))
    assert p["value"] == "98.0"


def test_the_next_clearly_better_design_has_its_price(monkeypatch):
    r = P._curve(monkeypatch)
    c = curve(r)
    # Not the dearer ones whose range reaches into the figure of this design, nor the one that breaks a rule.
    assert c["goals"]["rows"][0]["better"] == "For € 6.2 m more, Generator + 2 × Generator would give 0.6 h a year instead of 1.4 h a year."  # fmt: skip
    assert [bool(s["breaks"]) for s in c["sets"]] == [k == 3 for k in range(9)]
    assert c["sets"][3]["rules"] == "breaks “Island limits”"


def test_a_design_that_missed_on_fresh_draws_is_neither_closest_nor_improved():
    better = (0.2, 0.1, 0.3)
    fresh = M.row(M.G, M.index(3.5, 3.1, 4.0, draws=M.FRESH))
    sets_ = M.rows(X.MISS, X.MISS, X.HIT, X.HIT, X.HIT, better)
    kept = curve(M.result(up=M.upgrade(sets_, C.PROVEN, 2)))
    assert kept["goals"]["rows"][0]["better"].startswith("For € 14 more, ")
    c = curve(M.result(up=M.upgrade(sets_, C.UNDECIDED, 2, confirmed=fresh)))
    assert c["goals"]["rows"][0]["better"] == ""
    assert sets(c, "tag")[2] == "This design"


def test_no_better_design_is_named_without_one_or_without_an_answer():
    assert curve(M.result())["goals"]["rows"][0]["better"] == ""
    missed = X.made(*[X.MISS] * 6, outcome=C.UNREACHABLE, chosen=0)
    assert curve(missed)["goals"]["rows"][0]["better"] == ""


BETTER = (0.2, 0.1, 0.3)


def best_last(last, **kw):
    """The sentence about more money when only the dearest design is better."""
    rows = M.rows(X.MISS, X.MISS, *[X.HIT] * 3, last, **kw)
    return curve(M.result(up=M.upgrade(rows, C.PROVEN, 2)))["goals"]["rows"][0]["better"]  # fmt: skip


def test_a_better_design_is_better_with_its_whole_range():
    assert best_last(BETTER) == "For € 14 more, Generator + 2 × Generator would give 0.2 h a year instead of 1.0 h a year."  # fmt: skip
    # Up to the figure of this design, and over it.
    assert best_last((0.5, 0.2, 1.0)) == ""
    assert best_last((0.5, 0.2, 1.2)) == ""


def test_a_better_design_that_breaks_a_rule_is_not_offered():
    ranges = (X.MISS, X.MISS, X.HIT, X.HIT, X.HIT, BETTER)
    held = [C.HELD] * 5
    kw = dict(outcome=C.PROVEN, chosen=2)
    good = X.under_a_rule(ranges, (*held, C.HELD), **kw)["curve"]
    bad = X.under_a_rule(ranges, (*held, C.BROKEN), **kw)["curve"]
    assert good["goals"]["rows"][0]["better"] and not bad["goals"]["rows"][0]["better"]


@pytest.mark.parametrize(
    ("low", "offered"), [(0.985, True), (0.98, False), (0.975, False)]
)
def test_more_delivered_is_better(low, offered):
    sold = R(M.GOAL.targets[0], index="share_delivered", unit="share", rule=C.AT_LEAST, subject=C.EXPORT, share_of=C.OF_CONTRACT, limit=0.97)  # fmt: skip
    goal = C.Goal(C.CAPEX, (sold,))
    kw = dict(name="share_delivered", subject=C.EXPORT, unit="share", share_of=C.OF_CONTRACT)  # fmt: skip
    figures = [(0.9, 0.88, 0.92), *[(0.98, 0.975, 0.99)] * 4, (0.995, low, 0.999)]
    rows = tuple(M.row(u, M.index(*f, **kw), goal=goal) for u, f in zip(M.SETS, figures))  # fmt: skip
    c = curve(M.result(rows, C.PROVEN, 1, goal=goal))
    assert bool(c["goals"]["rows"][0]["better"]) == offered


@pytest.mark.parametrize(
    ("now", "next_", "offered"),
    [
        ((1.04, 0.9, 1.3), (1.01, 0.9, 1.03), True),
        ((0.04, 0.02, 0.06), (0.01, 0.005, 0.02), False),
        ((1.0, 0.9, 1.1), (0.9998, 0.9, 0.9999), True),
    ],
)
def test_a_design_with_the_same_printed_figure_is_not_offered(now, next_, offered):
    """The next dearer one that a reader can tell apart is."""
    last = BETTER if offered else (0.005, 0.002, 0.01)
    rows = M.rows(X.MISS, X.MISS, now, next_, next_, last)
    better = curve(M.result(up=M.upgrade(rows, C.PROVEN, 2)))["goals"]["rows"][0]["better"]  # fmt: skip
    said = "For € 14 more, Generator + 2 × Generator would give 0.2 h a year instead of 1.0 h a year."  # fmt: skip
    assert better == (said if offered else "")


def test_a_better_design_at_the_same_cost_is_not_offered_for_nothing_more():
    offer = (M.candidate("b", capex_eur=10.0, max_units=1), M.candidate("g", capex_eur=10.0, max_units=1))  # fmt: skip
    rows = [M.row(M.NOTHING, M.index(*X.MISS), capex=0.0)]
    rows += [M.row(M.B, M.index(*X.HIT), capex=10.0), M.row(M.G, M.index(*BETTER), capex=10.0)]  # fmt: skip
    rows += [M.row(M.GB, M.index(*X.HIT), capex=20.0)]
    r = M.result(up=M.upgrade(rows, C.PROVEN, 1, of=4), candidates=offer)
    assert curve(r)["goals"]["rows"][0]["better"] == ""


def test_the_next_better_design_is_looked_for_among_all(monkeypatch):
    ranges = (X.MISS, (8.0, 7.0, 8.8), (1.0, 0.5, 2.0), (0.9, 0.5, 1.5), BETTER, (0.1, 0.05, 0.15))  # fmt: skip
    r = M.result(up=M.upgrade(M.rows(*ranges), C.PROVEN, 2))
    all_ = curve(r)["goals"]["rows"][0]["better"]
    monkeypatch.setattr(V, "MOST_SETS", 4)
    c = curve(r)
    assert "2 × Generator" not in sets(c, "name")
    assert c["goals"]["rows"][0]["better"] == all_ != ""


@pytest.mark.parametrize(
    ("states", "said"),
    [
        ([C.HELD] * 6, None),
        ([C.HELD] * 5 + [C.NOT_JUDGED], "for 1 of these designs"),
        ([C.HELD, C.BROKEN, C.HELD] + [C.NOT_JUDGED] * 3, "for 3 of these designs"),
        ([C.NOT_JUDGED] * 6, "for any of these designs"),
    ],
)
def test_a_rule_that_was_not_judged_is_named_under_the_chart(states, said):
    ranges = (X.MISS, X.MISS, X.HIT, X.HIT, X.HIT, X.HIT)
    c = X.under_a_rule(
        ranges, states, C.UNDECIDED if states[2] == C.NOT_JUDGED else C.PROVEN, 2
    )["curve"]
    found = [x for x in c["notes"] if "judged" in x]
    want = f"“{X.ISLAND.label}” was not judged {said}; the table names them."
    assert found == ([want] if said else [])


def test_a_good_design_beaten_by_one_that_breaks_a_rule_is_said_to_be():
    ranges = (X.MISS, X.HIT, X.HIT, X.HIT, X.HIT, BETTER)

    def said(chosen, *states):
        c = X.under_a_rule(ranges, states, C.PROVEN, chosen, free=1)["curve"]
        return c["goals"]["rows"][0]["beaten_by_broken"]

    held, broken = C.HELD, C.BROKEN
    assert said(2, held, broken, held, held, held, held)
    assert not said(1, held, held, held, held, held, held)
    # The one that breaks a rule beats nobody, or only such as break one too.
    assert not said(1, held, held, held, held, held, broken)
    assert not said(5, held, broken, broken, broken, broken, held)
    # A cheaper one that is worse beats nobody.
    c = X.under_a_rule(
        (X.MISS, X.MISS, *[X.HIT] * 4), (held, broken, *[held] * 4), C.PROVEN, 2
    )["curve"]
    assert not c["goals"]["rows"][0]["beaten_by_broken"]


def test_one_that_cannot_be_compared_does_not_beat_a_design():
    """The gas engine has no price, so its known cost of nothing beats no other design."""
    rows = tuple(
        M.row(
            u,
            M.index(*r),
            capex=4.0 * u.counts.get("b", 0),
            unpriced=("g",) if "g" in u.counts else (),
            limits=(C.LimitCheck("island", s, "too few" if s == C.BROKEN else ""),),
        )
        for u, r, s in zip(
            (M.NOTHING, M.B, M.G, M.GB, M.GG, M.GGB),
            (X.MISS, X.MISS, X.HIT, BETTER, BETTER, BETTER),
            (C.HELD, C.HELD, C.BROKEN, C.HELD, C.HELD, C.HELD),
        )
    )
    up = M.upgrade(rows, C.UNDECIDED, 3, without_limits=2)
    c = curve(M.result(up=up, candidates=M.FREE, limits=(X.ISLAND,)))
    row = c["goals"]["rows"][0]
    assert row["points"][1]["line"] is None and not c["sets"][1]["breaks"]
    assert not row["beaten_by_broken"]


def test_one_as_good_at_the_same_cost_does_not_beat_a_design():
    offer = (M.candidate("b", capex_eur=10.0, max_units=1), M.candidate("g", capex_eur=10.0, max_units=1))  # fmt: skip
    ok, broken = C.LimitCheck("island", C.HELD, ""), C.LimitCheck("island", C.BROKEN, "too few")  # fmt: skip
    rows = [
        M.row(M.NOTHING, M.index(*X.MISS), capex=0.0, limits=(ok,)),
        M.row(M.B, M.index(*X.HIT), capex=10.0, limits=(ok,)),
        M.row(M.G, M.index(*X.HIT), capex=10.0, limits=(broken,)),
        M.row(M.GB, M.index(*BETTER), capex=20.0, limits=(ok,)),
    ]
    up = M.upgrade(rows, C.PROVEN, 1, of=4, without_limits=1)
    goal = curve(M.result(up=up, candidates=offer, limits=(X.ISLAND,)))["goals"]["rows"][0]  # fmt: skip
    assert goal["points"][1]["line"] == goal["points"][2]["line"] is not None
    assert not goal["beaten_by_broken"]


def test_a_design_beaten_by_one_that_is_left_out_is_said_to_be(monkeypatch):
    ranges = (X.MISS, (8.0, 7.9, 8.1), (8.5, 8.4, 8.6), (8.8, 8.7, 8.9), (8.8, 8.7, 8.9), X.HIT)  # fmt: skip

    def goal(state):
        states = (C.HELD, C.HELD, state, C.HELD, C.HELD, C.HELD)
        c = X.under_a_rule(ranges, states, C.PROVEN, 5, free=5)["curve"]
        broken = any(x["breaks"] for x in c["sets"])
        return broken, c["goals"]["rows"][0]["beaten_by_broken"]

    assert goal(C.BROKEN) == (True, True)
    monkeypatch.setattr(V, "MOST_SETS", 4)
    assert goal(C.BROKEN) == (False, True)
    assert goal(C.HELD) == (False, False)


def test_two_designs_are_enough_for_a_curve():
    offer = (M.candidate("g", max_units=1),)
    rows = M.rows(X.MISS, X.HIT, sets=(M.NOTHING, M.G))
    r = M.result(up=M.upgrade(rows, C.PROVEN, 1, of=2), candidates=offer)
    assert len(curve(r)["sets"]) == 2


def test_the_site_without_upgrades_keeps_its_name_when_it_is_the_choice():
    c = curve(X.made(*[X.MISS] * 6, outcome=C.UNREACHABLE, chosen=0))
    assert (sets(c, "tag")[0], sets(c, "chosen")[0]) == ("As first dimensioned", True)


def test_the_closest_design_is_called_so():
    ranges = (X.MISS, (6.0, 5.0, 7.0), *[X.MISS] * 4)
    c = curve(X.made(*ranges, outcome=C.UNREACHABLE, chosen=1))
    assert sets(c, "tag")[1] == "Closest design"


def test_the_cost_is_what_the_search_makes_small():
    rows = M.living(M.APART, (X.MISS, X.MISS, *[X.HIT] * 3, BETTER))
    c = curve(M.lifetime(rows, C.PROVEN, 2))
    assert c["cost"] == "Lifetime cost"
    assert sets(c, "amount") == [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
    assert sets(c, "cost")[0] == "€ 10, range € 8 to € 12"
    # Two costs with ranges: a difference would be said too surely.
    assert c["goals"]["rows"][0]["better"] == ""


def test_an_income_over_the_life_is_below_zero():
    costs = tuple((v - 60.0, lo - 60.0, hi - 60.0) for v, lo, hi in M.APART)
    c = curve(M.lifetime(M.living(costs, (X.MISS, X.MISS, *[X.HIT] * 4)), C.PROVEN, 2))
    assert sets(c, "amount")[0] == -50.0
    assert sets(c, "cost")[0] == "−€ 50, range −€ 52 to −€ 48"


def test_a_lifetime_cost_that_is_not_known_is_not_drawn():
    t = X.W._Told(M.lifetime(M.living(M.APART, (X.MISS, X.MISS, *[X.HIT] * 4)), C.PROVEN, 2))  # fmt: skip
    row = R(t.up.simulated[4], unpriced=("g",), lifetime_cost_eur=None, lifetime_cost_low=None, lifetime_cost_high=None, outage_cost=None)  # fmt: skip
    said = V._set(t, row, False)
    assert (said["amount"], said["cost"], said["partial"]) == (None, "not known", True)
    up = SimpleNamespace(simulated=(*t.up.simulated[:4], row), row=t.up.row)
    g = V._goal(t, up, 0)
    assert g["points"][4]["line"] is None
    assert g["left_out"] == "1 design has no figure or no cost and stands only in the table."  # fmt: skip
    assert (
        V._set(
            t, R(row, lifetime_cost_eur=50.0, outage_cost=C.OUTAGES_LEFT_OUT), False
        )["cost"]
        == "at least € 50"
    )


def two(first, second):
    """Which of two designs of the same cost stand on the line, and the one with a unit more."""
    ranges = {"b": first, "g": second}
    price = {"b": 10.0, "g": 10.0}
    sets_ = [M.row(M.NOTHING, M.index(*X.MISS))]
    sets_ += [M.row(C.UnitSet({k: 1}), M.index(*ranges[k]), capex=10.0) for k in "bg"]
    sets_ += [M.row(M.GB, M.index(*X.HIT), capex=20.0)]
    offer = tuple(M.candidate(k, capex_eur=v, max_units=1) for k, v in price.items())
    r = M.result(up=M.upgrade(sets_, C.PROVEN, 3, of=4), candidates=offer)
    return points(curve(r), "line")


def test_of_designs_of_one_cost_the_best_stand_on_the_line_and_all_of_them():
    four, six = (4.0, 3.5, 4.5), (6.0, 5.5, 6.5)
    assert two(six, four) == [0, None, 0, 0]
    assert two(four, six) == [0, 0, None, 0]
    assert two(six, six) == [0, 0, 0, 0]


def test_more_units_without_a_price_are_not_free():
    # Two gas engines and a diesel cost more than the diesel's price beside one gas engine.
    better = (0.2, 0.1, 0.3)
    rows = tuple(
        M.row(u, M.index(*r), capex=4.0 * u.counts.get("b", 0), unpriced=("g",) if "g" in u.counts else ())
        for u, r in zip((M.NOTHING, M.B, M.G, M.GB, M.GG, M.GGB), (X.MISS, X.MISS, X.HIT, X.HIT, X.HIT, better))
    )  # fmt: skip
    r = M.result(up=M.upgrade(rows, C.PROVEN, 2), candidates=M.FREE)
    assert r.upgrade.answer.fits() is True
    assert curve(r)["goals"]["rows"][0]["better"] == ""


def test_the_point_and_the_line_speak_of_one_period(monkeypatch):
    t = X.W._Told(X.example("eh_concentrator_staged", monkeypatch))
    g, row = t.goals[0], t.up.row
    a, b, *_ = [i for i in row.indices if i.answers(g.target)]
    limit = g.target.limit
    wide = R(a, value=0.5 * limit, low=0.1 * limit, high=2 * limit)
    near = R(b, value=0.9 * limit, low=0.88 * limit, high=0.95 * limit)
    t.found = lambda _row, _g: [wide, near]
    p = V._point(t, g, row)
    assert (p["at"], p["period"]) == (near.value * g.scale, b.period)
    # What decides the goal is the other period.
    assert p["word"] == f"not decided in {a.period}"
    t.found = lambda _row, _g: [near]
    assert V._point(t, g, row)["word"] == "reached"
    t.found = lambda _row, _g: []
    p = V._point(t, g, row)
    assert (p["at"], p["period"], p["value"], p["word"]) == (None, None, "not calculated", "not decided")  # fmt: skip


def test_units_that_differ_only_in_their_purchase_have_its_period():
    t = X.W._Told(M.result())
    both = M.row(M.GB, M.index(*X.HIT))
    t.offered = {c: R(x, stage={"g": "2027", "b": "2030"}[c]) for c, x in t.offered.items()}  # fmt: skip
    assert sorted(t.units(both).split(" + ")) == ["Generator (2027)", "Generator (2030)"]  # fmt: skip
    assert t.units(M.row(M.GG, M.index(*X.HIT))) == "2 × Generator"


def test_a_rule_that_was_not_judged_is_not_taken_as_kept():
    states = (C.HELD, C.HELD, C.NOT_JUDGED, C.HELD, C.HELD, C.HELD)
    a = X.under_a_rule((X.MISS, X.MISS, *[X.HIT] * 4), states, C.UNDECIDED, 3)
    assert [x["rules"] for x in a["curve"]["sets"]][1:4] == ["", "“Island limits” not judged", ""]  # fmt: skip
    assert not a["curve"]["sets"][2]["breaks"]


def test_a_figure_of_the_good_case_only_is_marked():
    t = X.W._Told(M.result())
    row = M.row(M.G, X.W.C.Index(**{**vars(M.index(*X.HIT)), "held_back": (M.NO_DATA,)}))  # fmt: skip
    assert V._point(t, t.goals[0], row)["open"] is True
    assert V._point(t, t.goals[0], t.up.row)["open"] is False


def test_what_was_not_calculated_is_not_called_not_judged():
    t = X.W._Told(M.result())
    row = M.row(M.G, M.not_judged(state=C.NOT_RUN))
    assert V._point(t, t.goals[0], row)["value"] == "not calculated"


def test_there_is_no_curve_without_a_goal_or_with_one_set():
    goal = C.Goal(C.CAPEX)
    rows = tuple(M.row(u, M.index(*X.MISS), goal=goal) for u in M.SETS)
    assert curve(M.result(up=M.upgrade(rows, C.NO_GOAL, 0, goal), goal=goal)) is None
    one = M.rows(X.HIT, sets=(M.NOTHING,))
    up = M.upgrade(one, C.NOT_NEEDED, 0, limit=C.SearchLimit(1, "10 s a set"))
    assert curve(M.result(up=up)) is None


def test_what_is_not_shown_or_not_simulated_is_counted(monkeypatch):
    monkeypatch.setattr(V, "MOST_SETS", 4)
    c = curve(M.result())
    assert c["count"] == "6 designs simulated · 4 shown"
    assert len(c["sets"]) == len(points(c, "at")) == 4
    assert sum(sets(c, "chosen")) == 1
    few = M.rows(X.MISS, X.MISS, X.HIT, sets=M.SETS[:3])
    up = M.upgrade(few, C.PROVEN, 2, limit=C.SearchLimit(3, "10 s a set"))
    assert curve(M.result(up=up))["count"] == "3 of 6 possible designs simulated"


def test_the_curve_stays_small_when_every_list_is_full():
    """Its share of the answer, whose size the test of the tables bounds."""
    long = "𝄞" * 500
    offer = tuple(M.candidate(f"u{k}", label=f"{long}{k}", max_units=1, capex_eur=2.0**k) for k in range(6))  # fmt: skip
    every = [C.UnitSet({f"u{b}": 1 for b in range(6) if k >> b & 1}) for k in range(64)]  # fmt: skip
    prices = {c.id: c.capex_eur for c in offer}
    products = tuple(C.Product(f"p{i}", f"{i}{long}", "t", 10.0, "t/yr", True, M.ASSUMED) for i in range(9))  # fmt: skip
    goal = C.Goal(C.CAPEX, tuple(M._sold(p) for p in products), products)
    kw = dict(name="share_delivered", subject=C.PRODUCT, unit="share", share_of=C.OF_CONTRACT)  # fmt: skip
    figures = [M.index(0.995, 0.5, 1.0, product=p.id, **kw) for p in products]
    rows = tuple(M.row(u, *figures, goal=goal, capex=C._capex(u, prices)) for u in every)  # fmt: skip
    t = X.W._Told(M.result(up=M.upgrade(rows, C.UNDECIDED, 0, goal, of=64), goal=goal, candidates=offer))  # fmt: skip
    c = V.curve(t)
    assert (len(c["sets"]), len(c["goals"]["rows"]), c["goals"]["more"]) == (50, 5, 4)
    assert len(json.dumps(c, ensure_ascii=False).encode()) < 100_000
