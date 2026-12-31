# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The tables under the answer of an integrated design: they print the records, and what is not known is never 0."""

import dataclasses
import json
import pathlib
from types import SimpleNamespace

import pytest

import project_templates.eh_templates as T
from services.integrated_design import contracts as C
from services.integrated_design import tables as B
from tests import test_integrated_design_contracts as M
from tests import test_integrated_design_words as X

R = dataclasses.replace


def tables(r):
    return X.answer(r)["tables"]


def checks(*found, status=None, r=None, **kw):
    status = status or (C.FAIL if any(x.status == C.FAIL for x in found) else C.OPEN)
    where = M.design(M.G)
    return tables(M.result(compliance=M.compliance(where, status, checks=found, **kw)))[
        "checks"
    ]


def check(cid, status=C.PASS, detail="why", assumed=(), **kw):
    label = kw.pop("label", f"Check {cid}")
    return C.Check(cid, label, status, detail, "campus study", M.CALC, assumed=assumed, **kw)  # fmt: skip


# ── before and after ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("template", sorted(T.BUILDERS))
def test_every_shipped_template_has_a_row_for_each_goal_and_period(
    template, monkeypatch
):
    r = X.example(template, monkeypatch)
    a = X.answer(r)
    rows = a["tables"]["figures"]["rows"]
    with_goal = [x for x in rows if x["goal"]]
    assert len(with_goal) == len(r.goal.targets) * len(r.site.periods)
    # The goals come first, and say what the answer above says.
    assert rows[: len(with_goal)] == with_goal
    said = [(x["name"], x["period"], x["word"]) for x in with_goal]
    above = a["goals"]["rows"]
    assert len(above) == len(r.goal.targets)
    assert {(x["name"], x["period"], x["word"]) for x in above} <= set(said)


def test_no_site_type_is_named_in_the_tables():
    text = pathlib.Path(B.__file__).read_text().lower()
    names = {*T.BUILDERS, "data cent", "microgrid", "hydrogen", "ammonia", "hybrid"}
    assert [x for x in names if x in text] == []


def test_a_figure_without_a_goal_stands_after_those_with_one():
    energy = dict(name="eens", unit="MWh/yr")
    sets = tuple(
        M.row(u, M.index(5.0, 0.04, 6.0, **energy), M.index(*r))
        for u, r in zip(M.SETS, (X.MISS, X.MISS, *[X.HIT] * 4))
    )
    goal, other = tables(M.result(sets))["figures"]["rows"]
    assert (goal["goal"], goal["state"]) == ("at most 3 h a year", C.REACHED)
    assert (other["name"], other["unit"]) == (
        "Energy not supplied of the critical load",
        "MWh a year",
    )
    assert (other["goal"], other["state"], other["word"]) == (None, None, "")
    assert other["after"]["range"] == "up to 6.0"


def test_what_was_not_calculated_says_why():
    said = tables(M.result(up=M.upgrade(tuple(M.row(u, M.not_judged()) for u in M.SETS), C.UNDECIDED, 0)))  # fmt: skip
    (x,) = said["figures"]["rows"]
    assert x["after"]["value"] is None
    assert x["after"]["note"] == "not judged: the model has hourly steps"
    # The site without upgrades could not be worked out.
    base = M.baseline(C.FIRST_DIMENSIONED, "x", None, reason="the solve failed")
    sets = tuple(M.row(u, M.not_judged()) for u in M.SETS)
    said = tables(M.result(up=M.upgrade(sets, C.UNDECIDED, 0), baseline=base))
    assert (
        said["baseline"]
        == "The site without upgrades has no figures: the solve failed."
    )
    assert said["figures"]["rows"][0]["before"]["note"] == "not calculated"


def test_a_figure_that_only_one_of_the_two_sites_has_is_shown():
    energy = M.index(5.0, 4.0, 6.0, name="eens", unit="MWh/yr")
    t = X.W._Told(M.result())
    base, answer = t.base, t.answer
    for one, other in (("before", "after"), ("after", "before")):
        t.base = R(base, indices=(*base.indices, *[energy][: one == "before"]))
        t.answer = R(answer, indices=(*answer.indices, *[energy][: one == "after"]))
        _, row = B._figures(t)
        assert row[one]["value"] == "5.0"
        assert (row[other]["value"], row[other]["note"]) == (None, "not calculated")


def test_a_second_figure_stands_beside_the_one_that_counts():
    t = X.W._Told(M.result())
    g = t.goals[0]
    said = B._beside(g, C.Beside("b", "With the battery’s help", 0.7, 0.2, 1.1))
    assert said == "With the battery’s help: 0.7 h a year, range 0.2 to 1.1."
    said = B._beside(g, C.Beside("b", "With the battery’s help", reason="not run"))
    assert said == "With the battery’s help: not run."


def test_a_share_of_what_the_site_delivers_names_that_amount(monkeypatch):
    (x,) = tables(X.example("eh_ipp_hybrid", monkeypatch))["figures"]["rows"]
    assert x["unit"] == "%"
    assert x["of"].startswith("of ") and x["of"].endswith(
        ", what the site delivers without failures"
    )


def test_a_share_of_a_contract_says_so(monkeypatch):
    rows = tables(X.example("eh_concentrator_staged", monkeypatch))["figures"]["rows"]
    assert {(x["unit"], x["of"]) for x in rows} == {("h a year", ""), ("%", "of the contract")}  # fmt: skip


def test_the_answer_and_the_table_use_the_same_word_for_a_check():
    found = (check("a", C.OPEN), check("b", C.NOT_RUN))
    where = M.compliance(M.design(M.G), C.OPEN, checks=found)
    a = X.answer(M.result(compliance=where))
    said = " ".join(x["text"] for x in a["missing"]["rows"])
    for x in a["tables"]["checks"]["rows"]:
        assert f"{x['word'].lower()}: {x['name'].lower()}" in said


# ── cost ─────────────────────────────────────────────────────────────────────


def costs(r):
    return {x["name"]: x for x in tables(r)["costs"]}


def test_first_dimensioning_and_upgrades_are_added_up():
    first = (
        C.Dimensioned("Cable", 5.0, "MW", 2e6, M.CALC),
        C.Dimensioned("Switchboard", 1.0, "pc", None, M.CALC),
    )
    sets = M.rows(X.MISS, X.MISS, *[X.HIT] * 4, sizes=C.sizes_id(first))
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], first)
    said = costs(M.result(sets, baseline=base))
    one = said["Investment, first sizing"]
    assert (one["before"], one["after"]) == ("€ 2 m", "€ 2 m")
    assert one["note"] == "Without “Switchboard”: no price yet."
    assert said["Investment in upgrades"]["before"] == "none"
    assert said["Investment in upgrades"]["after"] == "€ 10"
    assert said["Investment, together"]["note"] == one["note"]
    # The records do not say whether the yearly cost counts an asset without a price.
    yearly = said["Yearly cost of the site"]
    assert (yearly["before"], yearly["after"]) == ("not known", "not known")
    assert yearly["note"] == "It may leave out “Switchboard”, which has no price yet."
    sold = {**M.PARTS, C.SALES: 5e5}
    paid = tuple(R(x, annual_parts=sold, annual_cost_eur=5e5 + 4.0) for x in sets)
    said = costs(M.result(paid, baseline=R(base, result=paid[0])))
    assert said["Yearly cost of the site"]["after"] == "€ 500 k"
    assert "Switchboard" in said["Yearly cost of the site"]["note"]


def test_a_sum_without_any_price_is_not_known():
    first = (C.Dimensioned("Switchboard", 1.0, "pc", None, M.CALC),)
    sizes = C.sizes_id(first)
    sets = tuple(
        M.row(u, M.index(*r), capex=4.0 * u.counts.get("b", 0), unpriced=("g",) if "g" in u.counts else (), sizes=sizes)
        for u, r in zip((M.NOTHING, M.B, M.G, M.GB, M.GG, M.GGB), (X.MISS, X.MISS, *[X.HIT] * 4))
    )  # fmt: skip
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], first)
    r = M.result(sets, candidates=M.FREE, baseline=base)
    together = costs(r)["Investment, together"]
    assert (together["before"], together["after"]) == ("not known", "not known")
    assert together["note"] == "Without “Switchboard” and “Generator”: no price yet."
    # Nothing is added up without upgrades.
    sets = M.rows(*[X.HIT] * 6, sizes=sizes)
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], first)
    assert "Investment, together" not in costs(M.result(sets, C.NOT_NEEDED, 0, baseline=base))  # fmt: skip


def priced(first, upgrades, missing=()):
    """The cost rows of a design with these prices of the first dimensioning and of its upgrades."""
    t = X.W._Told(M.result())
    assets = [C.Dimensioned(f"Asset {i}", 1.0, "pc", x, M.CALC) for i, x in enumerate(first)]  # fmt: skip
    t.r = SimpleNamespace(baseline=SimpleNamespace(dimensioned=assets), currency="EUR")
    t.answer = R(t.answer, capex_eur=upgrades, unpriced=missing)
    said = {x["name"].removeprefix("Investment"): x for x in B._costs(t)}
    if assets:
        # Before the upgrades it is the first dimensioning alone.
        assert said[", together"]["before"] == said[", first sizing"]["after"]
    return {k: x["after"] for k, x in said.items()}


@pytest.mark.parametrize(
    ("first", "upgrades", "missing", "one", "two", "together"),
    [
        ((2.0,), 4.0, (), "€ 2", "€ 4", "€ 6"),
        # Known in part: the sum of what is known.
        ((2.0, None), 4.0, (), "€ 2", "€ 4", "€ 6"),
        ((None,), 4.0, (), "not known", "€ 4", "€ 4"),
        ((2.0,), 4.0, ("g",), "€ 2", "€ 4", "€ 6"),
        ((2.0,), 0.0, ("g",), "€ 2", "not known", "€ 2"),
        ((None,), 0.0, ("g",), "not known", "not known", "not known"),
        ((0.0,), 0.0, ("g",), "€ 0", "not known", "not known"),
        # A price of 0 is a price.
        ((0.0,), 0.0, (), "€ 0", "€ 0", "€ 0"),
        ((None,), 0.0, (), "not known", "€ 0", "not known"),
    ],
)
def test_a_sum_is_not_known_only_when_a_price_is_missing(
    first, upgrades, missing, one, two, together
):
    said = priced(first, upgrades, missing)
    assert said[", first sizing"] == one
    assert said[" in upgrades"] == two
    assert said[", together"] == together


def test_without_a_first_dimensioning_nothing_is_added_up():
    assert ", together" not in priced((), 4.0)


def test_the_site_without_upgrades_can_have_no_lifetime_cost():
    t = X.W._Told(M.result())
    t.answer = R(t.answer, lifetime_cost_eur=5e6, outage_cost=C.OUTAGES_LEFT_OUT)
    t.base = None
    (said,) = [x for x in B._costs(t) if x["name"] == "Lifetime cost"]
    assert (said["before"], said["after"]) == ("not calculated", "€ 5 m")


def test_an_income_keeps_its_minus():
    t = X.W._Told(M.result())
    earns = dict(annual_cost_eur=-2e6, annual_parts={C.SALES: -2e6})
    life = dict(lifetime_cost_eur=-3e7, lifetime_cost_low=-4e7, lifetime_cost_high=1e6)
    t.answer = R(t.answer, outage_cost=C.OUTAGES_COUNTED, **earns, **life)
    said = {x["name"]: x["after"] for x in B._costs(t)}
    assert said["Yearly cost of the site"] == "−€ 2 m"
    assert said["Lifetime cost"] == "−€ 30 m, range −€ 40 m to € 1 m"


@pytest.mark.parametrize(
    "wear, said",
    [
        (0.0, None),
        (0.4, None),
        (3e4, "€ 30 k of it"),
        (-3e4, "€ 30 k less wear of battery cells"),
    ],
)
def test_the_wear_of_battery_cells_is_named_beside_the_yearly_cost(wear, said):
    t = X.W._Told(M.result())
    parts = {C.OPERATION: 5e5, C.CELL_WEAR: wear}
    life = dict(lifetime_cost_eur=5e6, outage_cost=C.OUTAGES_LEFT_OUT)
    t.answer = R(t.answer, annual_cost_eur=5e5 + wear, annual_parts=parts, **life)
    rows = {x["name"]: x["note"] for x in B._costs(t)}
    note = rows["Yearly cost of the site"]
    assert said in note if said else "wear" not in note
    assert "wear" not in rows["Lifetime cost"]


def test_the_first_dimensioning_cancels_out_in_a_difference():
    first = (C.Dimensioned("Switchboard", 1.0, "pc", None, M.CALC),)
    kw = dict(sizes=C.sizes_id(first), annual_of=C.OF_DIFFERENCE)
    sets = M.rows(X.MISS, X.MISS, *[X.HIT] * 4, **kw)
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], first)
    said = costs(M.result(sets, baseline=base))
    row = said["Yearly cost, difference to the site without upgrades"]
    assert (row["before"], row["after"], row["note"]) == ("none", "€ 0", "")


def test_a_unit_without_a_price_makes_the_cost_not_known():
    sets = M.unpriced(X.MISS, X.MISS, *[X.HIT] * 4)
    r = M.result(sets, candidates=M.FREE)
    said = costs(r)
    assert said["Investment in upgrades"]["after"] == "not known"
    assert said["Investment in upgrades"]["note"].endswith(": no price yet.")
    assert said["Yearly cost of the site"]["after"] == "not known"
    adds = tables(r)["adds"]
    assert {x["cost"] for x in adds["rows"]} == {"no price yet"}
    assert adds["total"] == "not known"
    assert adds["note"] == said["Investment in upgrades"]["note"]


def test_the_lifetime_cost_has_its_range_and_says_what_it_counts():
    t = X.W._Told(M.result())
    row = R(t.answer, lifetime_cost_eur=5e6, lifetime_cost_low=4e6, lifetime_cost_high=7e6, outage_cost=C.OUTAGES_LEFT_OUT)  # fmt: skip
    t.answer = row
    said = {x["name"]: x for x in B._costs(t)}["Lifetime cost"]
    assert said["after"] == "€ 5 m, range € 4 m to € 7 m"
    assert said["before"] == "not calculated"
    assert said["note"] == "The cost of outages is not in it."
    t.answer = R(row, outage_cost=C.OUTAGES_COUNTED)
    said = {x["name"]: x for x in B._costs(t)}["Lifetime cost"]
    assert said["note"] == "The cost of outages is in it."


# ── what the design adds ─────────────────────────────────────────────────────


def test_each_unit_says_what_happens_with_one_fewer():
    adds = tables(M.result())["adds"]
    (x,) = adds["rows"]
    assert (x["name"], x["size"], x["cost"]) == ("Generator", "10 MW", "€ 10")
    assert x["without"]["rows"] == ["Without it: 9.0 h a year instead of 1.0."]
    assert (adds["total"], adds["note"]) == ("€ 10", "")


def test_an_effect_that_was_not_simulated_is_said_to_be_unknown():
    t = X.W._Told(M.result())
    assert B._fewer(t, {}, "g", 5) == ["With one fewer: not simulated."]
    t.goals = []
    assert B._fewer(t, {}, "g", 5) == []


def test_one_fewer_that_breaks_a_rule_or_serves_nothing_says_so():
    def without(**kw):
        t = X.W._Told(M.result())
        empty = t.up.simulated[0]
        t.limits = {"island": "Island limits"}
        ((unit, n),) = t.answer.units.counts.items()
        return B._fewer(t, {frozenset(): R(empty, **kw)}, unit, n)

    assert without(dispatch=C.NOT_SERVED, dispatch_reason="x") == [
        "Without it the site cannot serve its load, even when nothing fails."
    ]
    broken = C.LimitCheck("island", C.BROKEN, "too weak")
    assert without(limits=(broken,)) == [
        "Without it, a rule of the project would be broken: “Island limits”.",
        "Without it: 9.0 h a year instead of 1.0.",
    ]
    said = without(dispatch=C.NOT_SOLVED, dispatch_reason="x")
    assert said[0] == "Without it, it is not known whether the site can serve its load."


def test_only_a_rule_that_the_whole_set_keeps_is_said_to_break():
    broken = (C.LimitCheck("island", C.BROKEN, "too weak"),)
    t = X.W._Told(M.result())
    t.limits = {"island": "Island limits"}
    t.up = SimpleNamespace(row=R(t.up.row, limits=broken))
    ((unit, n),) = t.answer.units.counts.items()
    less = {frozenset(): R(M.result().upgrade.simulated[0], limits=broken)}
    assert B._fewer(t, less, unit, n) == ["Without it: 9.0 h a year instead of 1.0."]


def test_one_fewer_is_compared_within_one_simulation():
    # The whole set missed more hours on fresh draws than in the search, and even more than the site without it did.
    ranges = ((3.4, 3.1, 3.7), (3.4, 3.1, 3.7), *[(2.4, 2.2, 2.8)] * 4)
    sets = M.rows(*ranges)
    fresh = M.row(M.G, M.index(3.6, 3.3, 4.0, draws=M.FRESH))
    r = M.result(up=M.upgrade(sets, C.UNDECIDED, 2, confirmed=fresh))
    (x,) = tables(r)["adds"]["rows"]
    assert x["without"]["rows"] == ["Without it: 3.4 h a year instead of 2.4. Both figures are from the first simulation, the table shows the second."]  # fmt: skip


def test_several_goals_and_periods_are_named(monkeypatch):
    r = X.example("eh_concentrator_staged", monkeypatch)
    t = X.W._Told(r)
    said = B._fewer(t, {frozenset(): t.up.row}, "g", 1)
    a, b = t.goals
    assert said[0] == f"Without it: 2.1 h a year instead of 2.1 ({a.inside} in {t.worst[0].period})."  # fmt: skip
    assert f"({b.inside} in {t.worst[1].period})" in said[1]


@pytest.mark.parametrize(
    ("many", "staged", "named"),
    [(False, False, ""), (True, False, " (expected shortfall of the critical load)"),
     (False, True, " (expected shortfall of the critical load in single)"), (True, True, " (expected shortfall of the critical load in single)")],
)  # fmt: skip
def test_the_effect_names_its_goal_only_where_there_are_several(many, staged, named):
    t = X.W._Told(M.result())
    t.many, t.staged = many, staged
    (period,) = [p.name for p in t.r.site.periods]
    said = B._fewer(t, {frozenset(): t.up.simulated[0]}, "g", 1)
    assert said == [f"Without it: 9.0 h a year instead of 1.0{named.replace('single', period)}."]  # fmt: skip


def test_an_effect_that_the_table_cannot_show_says_where_it_is_from():
    # The search judged the design, the fresh draws did not.
    t = X.W._Told(M.result())
    t.worst = [R(t.worst[0], state=C.NOT_JUDGED, reason="x", value=None, low=None, high=None, draws=None, counted=())]  # fmt: skip
    said = B._fewer(t, {frozenset(): t.up.simulated[0]}, "g", 1)
    assert said == [
        "Without it: 9.0 h a year instead of 1.0. Both figures are from the first simulation, the table shows the second."
    ]
    # The search did not judge the design itself.
    row = R(t.up.row, indices=(M.not_judged(),), target_states=(C.NOT_DECIDED,), goal_state=C.NOT_DECIDED)  # fmt: skip
    t.up = SimpleNamespace(row=row, simulated=t.up.simulated)
    said = B._fewer(t, {frozenset(): t.up.simulated[0]}, "g", 1)
    assert said == ["Without it: not judged, because the model has hourly steps."]


def test_a_stage_is_named_only_where_there_are_several():
    t = X.W._Told(M.result())
    t.offered = {c: R(x, stage=t.r.site.periods[0].name) for c, x in t.offered.items()}
    assert [x["stage"] for x in B._adds(t)["rows"]] == [None]
    t.staged = True
    assert [x["stage"] for x in B._adds(t)["rows"]] == [t.r.site.periods[0].name]
    t.offered = {c: R(x, stage=None) for c, x in t.offered.items()}
    assert [x["stage"] for x in B._adds(t)["rows"]] == [None]


def test_units_stand_by_stage_with_the_price_of_all_of_them():
    sets = M.rows(*[X.MISS] * 5, X.HIT)
    r = M.result(sets, C.PROVEN, 5)
    adds = tables(r)["adds"]
    one, two = adds["rows"]
    assert (one["name"], one["size"], one["cost"]) == ("Generator", "10 MW", "€ 4")
    assert (two["name"], two["size"], two["cost"]) == ("2 × Generator", "10 MW each", "€ 20")  # fmt: skip
    assert two["without"]["rows"][0].startswith("With one fewer: ")
    assert adds["total"] == "€ 24"
    assert adds["note"] == "The effect of several units together is not the sum of their single effects."  # fmt: skip
    # Bought in the order of the periods, whatever the order in the set.
    t = X.W._Told(r)
    t.staged, t.up = True, SimpleNamespace(simulated=(), row=t.up.row)
    names = [SimpleNamespace(name=x) for x in ("2027", "2030")]
    t.r = SimpleNamespace(site=SimpleNamespace(periods=names), currency="EUR")
    first, *_ = t.answer.units.counts
    t.offered = {c: R(x, stage="2030" if c == first else "2027") for c, x in t.offered.items()}  # fmt: skip
    assert [x["stage"] for x in B._adds(t)["rows"]] == ["2027", "2030"]


@pytest.mark.parametrize(
    ("dispatch", "said"),
    [
        (C.NOT_SERVED, "Its assets. It cannot serve its load, even when nothing fails: 8 MW are short."),
        (C.NOT_SOLVED, "Its assets. It is not known whether it can serve its load: 8 MW are short."),
    ],
)  # fmt: skip
def test_a_site_that_did_not_work_before_says_so(dispatch, said):
    t = X.W._Told(M.result())
    assert B._baseline(t) == "Its assets."
    t.base = R(t.base, dispatch=dispatch, dispatch_reason="8 MW are short")
    assert B._baseline(t) == said


def test_without_upgrades_nothing_is_added():
    r = M.result(M.rows(*[X.HIT] * 6), C.NOT_NEEDED, 0)
    said = tables(r)
    # Both are the same site: one column, and no row for upgrades.
    assert (said["before"], said["after"]) == (None, "As first sized")
    assert "Investment in upgrades" not in costs(r)
    assert (said["adds"]["rows"], said["adds"]["total"]) == ([], "")


def test_a_site_that_is_not_served_reaches_no_goal():
    # Its figures lie within the goal, for the simulation counts only what fails.
    kw = dict(dispatch=C.NOT_SERVED, dispatch_reason="8 MW are short")
    a = X.answer(M.result(M.rows(*[X.HIT] * 6, **kw), C.UNREACHABLE, 2))
    (row,) = a["tables"]["figures"]["rows"]
    assert (row["state"], row["word"]) == (C.NOT_REACHED, "not reached")
    (unit,) = a["tables"]["adds"]["rows"]
    assert unit["without"]["rows"] == ["Without it the site cannot serve its load either, even when nothing fails."]  # fmt: skip
    t = X.W._Told(M.result(M.rows(*[X.HIT] * 6, **kw), C.UNREACHABLE, 2))
    assert {x["state"] for x in X.W._goal_rows(t)["rows"]} == {C.NOT_REACHED}


def test_an_exact_figure_shows_the_range_that_an_unjudged_part_gives_it():
    more = (C.Unjudged("Two faults at once", 2.4),)
    exact = M.index(1.0, 1.0, 3.4, draws=None, proof="No unit can fail.", unjudged=more)
    cell = B._cell(X.W._Told(M.result()).goals[0], exact)
    assert cell["range"] == "1.0 to 3.4"
    exact = M.index(1.0, 1.0, 1.0, draws=None, proof="No unit can fail.")
    assert B._cell(X.W._Told(M.result()).goals[0], exact)["range"] is None


def test_a_design_that_missed_only_on_fresh_draws_is_not_called_the_closest():
    t = X.W._Told(M.result())
    t.missed, t.lost = True, True
    assert B.tables(t)["after"] == "With upgrades"
    t.lost = False
    assert B.tables(t)["after"] == "Closest design"
    t.missed = False
    assert B.tables(t)["after"] == "With upgrades"


def test_an_effect_that_was_not_judged_says_why():
    sets = tuple(M.row(u, M.index(*X.HIT) if u.counts else M.not_judged()) for u in M.SETS)  # fmt: skip
    (x,) = tables(M.result(up=M.upgrade(sets, C.UNDECIDED, 1)))["adds"]["rows"]
    assert x["without"]["rows"] == ["Without it: not judged, because the model has hourly steps."]  # fmt: skip


# ── grid checks ──────────────────────────────────────────────────────────────


def test_a_check_says_on_how_many_assumed_values_it_rests():
    found = [
        check("a", assumed=("cable length", "transformer impedance")),
        check("b", assumed=("cable length",)),
        check("c"),
        check("d", assumed=None),
        check("e", C.FAIL, assumed=("cable length",)),
        check("f", C.OPEN, "no fault level", assumed=None),
        check("g", C.NOT_RUN, "no model"),
    ]
    said = checks(*found)
    assert [(x["name"], x["word"]) for x in said["rows"]] == [
        ("Check e", "Fail, on 1 assumed value"),
        ("Check f", "Not decided"),
        ("Check g", "Not made"),
        ("Check a", "Pass, on 2 assumed values"),
        ("Check b", "Pass, on 1 assumed value"),
        ("Check c", "Pass"),
        ("Check d", "Pass, not known if on assumed values"),
    ]
    assert said["summary"] == (
        "1 fail (on assumed values) · 1 not decided · 1 not made · "
        "4 passes (2 on assumed values, 1 not known if on assumed values)"
    )
    assert said["rows"][3]["assumed"]["rows"] == ["cable length", "transformer impedance"]  # fmt: skip
    # The reason stands where there is no pass.
    assert said["rows"][1]["detail"] == "No fault level."
    # A pass can hold only on an assumed value, which its detail then says.
    assert said["rows"][5]["detail"] == "Why."


@pytest.mark.parametrize(
    ("value", "low", "high", "shown", "limit"),
    [
        (0.951234, 0.95, 1.05, "0.951 pu", "0.95 pu to 1.05 pu"),
        # Three digits would put it on the limit that it passes.
        (0.950004, 0.95, None, "0.950004 pu", "at least 0.95 pu"),
        (12.3456, None, 25.0, "12.3 pu", "at most 25 pu"),
        (25.0, None, 25.0, "25 pu", "at most 25 pu"),
        # Nor onto its other side.
        (25.04, None, 25.02, "25.04 pu", "at most 25.02 pu"),
        (1242.0, None, 1241.0, "1,242 pu", "at most 1,241 pu"),
        (47.52, 47.51, None, "47.52 pu", "at least 47.51 pu"),
        (0.95000004, 0.95, None, "0.95000004 pu", "at least 0.95 pu"),
    ],
)
def test_a_value_is_never_rounded_onto_its_limit(value, low, high, shown, limit):
    beyond = high is not None and value > high
    status = C.FAIL if beyond else C.PASS
    x = check("v", status, value=value, low_limit=low, high_limit=high, unit="pu")
    said = B._check(x)
    assert (said["value"], said["limit"]) == (shown, limit)


def test_checks_without_meaning_stand_in_one_line_and_the_same_reason_once():
    na = [
        check("a", C.DOES_NOT_APPLY, "the site has no export"),
        check("b", C.DOES_NOT_APPLY, "the site has no export"),
    ]
    said = checks(check("c", C.OPEN), *na)
    assert said["skipped"]["rows"] == [
        "Does not apply: Check a and Check b. The site has no export."
    ]
    assert [x["name"] for x in said["rows"]] == ["Check c"]


def test_a_check_that_says_the_same_in_several_periods_is_one_row(monkeypatch):
    r = X.example("eh_datacenter_staged", monkeypatch)
    names = [p.name for p in r.site.periods]
    found = tuple(check("a", period=p) for p in names)
    object.__setattr__(r, "compliance", R(r.compliance, checks=(*found, check("a", C.OPEN, "x", period="z")), status=C.OPEN))  # fmt: skip
    first, second = B._checks(X.W._Told(r))["rows"]
    assert (first["word"], first["period"]) == ("Not decided", "z")
    assert second["period"] == X.W._and(names)


def test_a_check_without_a_unit_and_a_study_without_a_reason_say_nothing_odd():
    x = B._check(check("v", value=0.97, low_limit=0.95))
    assert (x["value"], x["limit"]) == ("0.97", "at least 0.95")
    assert (
        B._reason(SimpleNamespace(reason=None, checks=(check("a"),), status=C.PASS))
        == ""
    )


def test_two_checks_of_one_name_are_two_rows():
    said = checks(*(check(i, label="Voltage") for i in "ab"), check("c", C.OPEN))
    assert [x["name"] for x in said["rows"]] == ["Check c", "Voltage", "Voltage"]


def test_a_check_that_has_no_meaning_in_one_period_names_it(monkeypatch):
    r = X.example("eh_datacenter_staged", monkeypatch)
    first, *others = [p.name for p in r.site.periods]
    found = (
        check("a", C.DOES_NOT_APPLY, "no export yet", period=first),
        *(check("a", period=p) for p in others),
    )
    object.__setattr__(r, "compliance", M.compliance(M.design(M.G), C.PASS, checks=found))  # fmt: skip
    said = B._checks(X.W._Told(r))
    assert said["skipped"]["rows"] == [f"Does not apply: Check a in {first}. No export yet."]  # fmt: skip
    assert [x["period"] for x in said["rows"]] == [X.W._and(others)]


def test_a_general_reason_stands_only_where_no_row_gives_one():
    assert checks(check("a", C.OPEN), reason="the study stopped")["reason"] == ""
    left = SimpleNamespace(
        reason="a period is missing", checks=(check("a"),), status=C.OPEN
    )
    assert B._reason(left) == "The grid checks are not decided: a period is missing."


@pytest.mark.parametrize("status", [C.PASS, C.FAIL])
def test_a_reason_beside_an_answer_does_not_call_it_open(status):
    left = M.compliance(M.design(M.G), status, checks=(check("a", status, "x" if status == C.FAIL else ""),), reason="one period was left out")  # fmt: skip
    assert B._reason(left) == "One period was left out."


def test_checks_that_were_not_run_give_the_reason():
    none = C.Compliance(M.design(M.G), C.NOT_RUN, (), reason="no electrical model", cause=C.MODEL_ABSENT)  # fmt: skip
    t = X.W._Told(M.result())
    t.r = SimpleNamespace(compliance=none, site=t.r.site)
    said = B._checks(t)
    assert (said["rows"], said["summary"], said["note"]) == ([], "", "")
    assert said["reason"] == "No electrical model."


def test_long_names_and_lists_are_cut():
    long = "é" * 900
    many = [
        check(str(i), C.OPEN, long, label=f"{i} {long}", assumed=(long,) * 1)
        for i in range(400)
    ]
    out = checks(*many)
    assert len(out["rows"]) == 50 and out["more"] == 350
    assert len(json.dumps(out, ensure_ascii=False).encode()) < 200_000


def test_the_whole_answer_stays_small_when_every_list_is_full():
    long = "𝄞" * 2000
    n = 400
    beside = tuple(C.Beside(f"b{i}", long + str(i), reason=long) for i in range(n))
    products = tuple(
        C.Product(f"p{i}", long + str(i), "t", 10.0, "t/yr", True, M.ASSUMED)
        for i in range(C.MAX_TARGETS)
    )
    goal = C.Goal(
        C.CAPEX,
        tuple(C.Target("share_delivered", C.PRODUCT, C.AT_LEAST, 0.99, "share", M.ASSUMED, p.id, share_of=C.OF_CONTRACT) for p in products),
        products,
    )  # fmt: skip

    def figures(low):
        kw = dict(product=None, share_of=C.OF_CONTRACT, beside=beside)
        return [M.index(0.995, low, 1.0, "share_delivered", C.PRODUCT, "share", **{**kw, "product": p.id}) for p in products]  # fmt: skip

    offer = tuple(R(x, label=long + x.id) for x in M.OFFER)
    sets = tuple(M.row(u, *figures(0.98), goal=goal) for u in M.SETS)
    found = tuple(
        check(f"c{i}", C.OPEN, long + str(i), label=f"{i}{long}", remedy=long, unit=long, assumed=tuple(f"{k}{long}" for k in range(n)))
        for i in range(n)
    )  # fmt: skip
    where = M.compliance(sets[5].design, C.OPEN, checks=found, reason=long)
    left = tuple(C.LeftOut(f"x{i}", f"{i}{long}", C.WORSE) for i in range(n))
    inputs = tuple(C.InputValue(f"i{i}", f"{i}{long}", long, source=C.Source(C.ASSUMED, long)) for i in range(n))  # fmt: skip
    r = M.result(up=M.upgrade(sets, C.UNDECIDED, 5, goal), goal=goal, candidates=offer, compliance=where, left_out=(M.NO_LOAD_FLOW, M.UNCOVERED, *left), inputs=inputs)  # fmt: skip
    a = X.answer(r)
    row = a["tables"]["figures"]["rows"][0]["after"]["beside"]
    assert (len(row["rows"]), row["more"]) == (3, n - 3)
    row = a["tables"]["adds"]["rows"][0]["without"]
    assert (len(row["rows"]), row["more"]) == (5, C.MAX_TARGETS - 5)
    row = a["tables"]["checks"]["rows"][0]["assumed"]
    assert (len(row["rows"]), row["more"]) == (10, n - 10)
    size = len(json.dumps(a, ensure_ascii=False).encode())
    assert size < 1_000_000, size
