# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Cost against reliability: every simulated set with its cost and its figure, and which sets no other beats."""

import dataclasses
import json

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
    assert c["goals"]["rows"][0]["more"] == "For € 6.2 m more, Generator + 2 × Generator would give 0.6 h a year instead of 1.4 h a year."  # fmt: skip
    assert [bool(s["breaks"]) for s in c["sets"]] == [k == 3 for k in range(9)]
    assert c["sets"][3]["breaks"] == "“Island limits”"


def test_a_design_that_missed_on_fresh_draws_is_neither_closest_nor_improved():
    better = (0.2, 0.1, 0.3)
    fresh = M.row(M.G, M.index(3.5, 3.1, 4.0, draws=M.FRESH))
    sets_ = M.rows(X.MISS, X.MISS, X.HIT, X.HIT, X.HIT, better)
    kept = curve(M.result(up=M.upgrade(sets_, C.PROVEN, 2)))
    assert kept["goals"]["rows"][0]["more"].startswith("For € 14 more, ")
    c = curve(M.result(up=M.upgrade(sets_, C.UNDECIDED, 2, confirmed=fresh)))
    assert c["goals"]["rows"][0]["more"] == ""
    assert sets(c, "tag")[2] == "This design"


def test_no_better_design_is_named_without_one_or_without_an_answer():
    assert curve(M.result())["goals"]["rows"][0]["more"] == ""
    missed = X.made(*[X.MISS] * 6, outcome=C.UNREACHABLE, chosen=0)
    assert curve(missed)["goals"]["rows"][0]["more"] == ""


def test_the_closest_design_is_called_so():
    ranges = (X.MISS, (6.0, 5.0, 7.0), *[X.MISS] * 4)
    c = curve(X.made(*ranges, outcome=C.UNREACHABLE, chosen=1))
    assert sets(c, "tag")[1] == "Closest design"


def test_the_cost_is_what_the_search_makes_small():
    rows = M.living(M.APART, (X.MISS, X.MISS, *[X.HIT] * 4))
    c = curve(M.lifetime(rows, C.PROVEN, 2))
    assert c["cost"] == "Lifetime cost"
    assert sets(c, "amount") == [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]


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
    assert c["count"] == "6 designs simulated, 4 shown"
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
