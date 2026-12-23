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
    assert [(x["name"], x["period"], x["word"]) for x in with_goal] == [
        (x["name"], x["period"], x["word"]) for x in a["goals"]["rows"]
    ]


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
    assert (goal["goal"], goal["state"]) == ("at most 3", C.REACHED)
    assert (other["name"], other["unit"]) == (
        "Energy not supplied of the critical load",
        "MWh/yr",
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


def test_a_second_figure_stands_beside_the_one_that_counts():
    t = X.W._Told(M.result())
    g = t.goals[0]
    said = B._beside(g, C.Beside("b", "With the battery’s help", 0.7, 0.2, 1.1))
    assert said == "With the battery’s help: 0.7 h/yr, range 0.2 to 1.1."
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
    assert {(x["unit"], x["of"]) for x in rows} == {("h/yr", ""), ("%", "of the contract")}  # fmt: skip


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
    one = said["Investment, first dimensioning"]
    assert (one["before"], one["after"]) == ("€ 2 m", "€ 2 m")
    assert one["note"] == "Without “Switchboard”: no price yet."
    assert said["Investment in upgrades"]["before"] == "none"
    assert said["Investment in upgrades"]["after"] == "€ 10"
    assert said["Investment, together"]["note"] == one["note"]


def test_a_unit_without_a_price_makes_the_cost_not_known():
    sets = M.unpriced(X.MISS, X.MISS, *[X.HIT] * 4)
    r = M.result(sets, candidates=M.FREE)
    said = costs(r)
    assert said["Investment in upgrades"]["after"] == "not known"
    assert said["Investment in upgrades"]["note"].endswith(": no price yet.")
    assert said["Yearly cost of the site"]["after"] == "not known"
    assert {x["cost"] for x in tables(r)["adds"]["rows"]} == {"no price yet"}


def test_the_lifetime_cost_has_its_range_and_says_what_it_counts():
    t = X.W._Told(M.result())
    row = R(t.answer, lifetime_cost_eur=5e6, lifetime_cost_low=4e6, lifetime_cost_high=7e6, outage_cost=C.OUTAGES_LEFT_OUT)  # fmt: skip
    t.answer = row
    said = {x["name"]: x for x in B._costs(t)}["Lifetime cost"]
    assert said["after"] == "€ 5 m, range € 4 m to € 7 m"
    assert said["before"] == "not calculated"
    assert said["note"] == "The cost of outages is not in it."


# ── what the design adds ─────────────────────────────────────────────────────


def test_each_unit_says_what_happens_with_one_fewer():
    adds = tables(M.result())["adds"]
    (x,) = adds["rows"]
    assert (x["name"], x["size"], x["cost"]) == ("Generator", "10 MW", "€ 10")
    assert x["without"] == ["Without it: 9.0 h/yr instead of 1.0."]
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
        "Without it: 9.0 h/yr instead of 1.0.",
        "Without it, a rule of the project would be broken: “Island limits”.",
    ]


def test_without_upgrades_nothing_is_added():
    r = M.result(M.rows(*[X.HIT] * 6), C.NOT_NEEDED, 0)
    said = tables(r)
    assert said["after"] == "Without upgrades"
    assert (said["adds"]["rows"], said["adds"]["total"]) == ([], "")


def test_a_site_that_is_not_served_reaches_no_goal():
    # Its figures lie within the goal, for the simulation counts only what fails.
    kw = dict(dispatch=C.NOT_SERVED, dispatch_reason="8 MW are short")
    a = X.answer(M.result(M.rows(*[X.HIT] * 6, **kw), C.UNREACHABLE, 2))
    (row,) = a["tables"]["figures"]["rows"]
    assert (row["state"], row["word"]) == (C.NOT_REACHED, "not reached")
    (unit,) = a["tables"]["adds"]["rows"]
    assert unit["without"] == ["Without it the site cannot serve its load either, even when nothing fails."]  # fmt: skip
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
        ("Check d", "Pass, assumed values not known"),
    ]
    assert said["summary"] == (
        "1 fail, 1 on assumed values · 1 not decided · 1 not made · "
        "4 passes, 2 on assumed values, 1 with assumed values not known"
    )
    assert said["rows"][3]["assumed"]["rows"] == ["cable length", "transformer impedance"]  # fmt: skip
    # The reason stands where there is no pass.
    assert said["rows"][1]["detail"] == "No fault level."
    assert said["rows"][5]["detail"] == ""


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
