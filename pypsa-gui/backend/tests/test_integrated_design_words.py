# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The sentences of an integrated design (P0): they say what the records hold, for every site type, and nothing else."""

import dataclasses
import json
import pathlib
import re
import time
from types import SimpleNamespace

import pytest

import project_templates.eh_templates as T
from routers import integrated_design as route
from services.integrated_design import contracts as C
from services.integrated_design import inputs as I
from services.integrated_design import store as S
from services.integrated_design import words as W
from tests import test_integrated_design_contracts as M

R = dataclasses.replace
LIBRARY = C.Source(C.ASSUMED, "library value")
SWITCHGEAR = C.Sized(C.SWITCHGEAR, "Switchgear faults", 2.7, LIBRARY)
BREAKER = C.Sized("breaker", "Breaker that fails to open", 0.015, LIBRARY)
MISS, HIT, UNSURE = M.MISS, M.HIT, M.UNSURE
UNDECIDED = (MISS, MISS, *[UNSURE] * 4)


def told(r, state=S.CURRENT, **kw):
    out = W.view(S.Design(state, r, "2026-12-23T00:00:00+00:00", **kw))
    json.dumps(out, allow_nan=False).encode()
    return out


def answer(r):
    return told(r)["answer"]


def texts(part):
    return [x["text"] for x in part["rows"]]


def made(*ranges, outcome=C.PROVEN, chosen=2, more=None, **kw):
    """A result whose sets have these ranges, each figure with ``more``."""
    sets = tuple(M.row(u, M.index(*r, **(more or {}))) for u, r in zip(M.SETS, ranges))
    return M.result(sets, outcome, chosen, **kw)


def example(template, monkeypatch):
    """The example of a shipped template that the records are tested on."""
    seen, real = [], M.through_json
    monkeypatch.setattr(M, "through_json", lambda r: seen.append(r) or real(r))
    M.test_the_records_hold_an_example_of_every_shipped_template(template)
    return seen[0]


def held_back(r):
    """The same result of a site with a unit without failure data."""
    none = C.LeftOut("roof solar", "Roof solar has no outage data.", C.WORSE)
    row = r.upgrade.row
    indices = tuple(R(i, held_back=(none,)) for i in row.indices)
    states = C.target_states(r.goal, indices, r.site.periods)
    row = R(row, indices=indices, target_states=states, goal_state=C.NOT_DECIDED)
    up = R(r.upgrade, simulated=(row,), confirmed=None, outcome=C.UNDECIDED)
    base = R(r.baseline, result=row, no_outage_data=("roof solar",))
    return R(r, baseline=base, upgrade=up)


# ── every site type ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("template", sorted(T.BUILDERS))
def test_every_shipped_template_reads_reached_or_not_decided(template, monkeypatch):
    r = example(template, monkeypatch)
    a = answer(r)
    assert a["marks"][0]["id"] == C.REACHED
    assert re.match("The site reaches (the reliability|every) goal", a["headline"])
    assert {x["word"] for x in a["goals"]["rows"]} == {"reached"}
    assert len(a["goals"]["rows"]) == len(r.goal.targets)

    b = answer(held_back(r))
    assert b["marks"][0]["id"] == C.NOT_DECIDED
    assert b["headline"].startswith("The simulation cannot decide yet whether the site")
    assert texts(b["why"]) == [
        "“roof solar” has no failure data. The goal counts as reached only when every unit has them."
    ]
    assert b["why"]["rows"][0]["places"] == [
        {"id": "assets", "name": "Assets & sizing"}
    ]
    assert any(x.startswith("No failure data for “roof solar”.") for x in texts(b["missing"]))  # fmt: skip
    # Said once, in one form: the engine's own line on that unit is not repeated.
    assert not any("outage data" in x for x in texts(b["missing"]))


def test_no_site_type_is_named_in_the_code():
    names = {*T.BUILDERS, "data cent", "datacent", "microgrid", "hydrogen", "ammonia"}
    names |= {"concentrator", "hybrid", "hospital", "electrolys"}
    for module in (W, route):
        text = pathlib.Path(module.__file__).read_text().lower()
        assert [x for x in names if x in text] == []


# ── the answer ───────────────────────────────────────────────────────────────


def test_a_reached_goal_stands_beside_not_validated():
    a = answer(M.result())
    assert [x["text"] for x in a["marks"]] == [
        "Reliability goal reached",
        "Not validated: no load flow of the outages",
    ]
    assert a["headline"] == "€ 10 of upgrades reach the goal"
    assert a["text"] == (
        "Expected shortfall of the critical load falls from 9.0, as first sized, to 1.0 h a year, "
        "range 0.5 to 2.0. The goal is at most 3."
    )
    assert a["goal"] == (
        "Lowest investment with expected shortfall of the critical load of at most 3 h a year."
    )
    assert (a["why"]["rows"], a["validated"]) == ([], "")


@pytest.mark.parametrize(
    ("template", "limit", "value", "said"),
    [
        # At most 3.02 hours a year, on both sides of it and on it.
        (None, 3.02, 3.04, "3.04"),
        (None, 3.02, 3.01, "3.0"),
        (None, 3.02, 3.02, "3.02"),
        # At least 99.97 % of the contract.
        ("eh_concentrator_staged", 0.9997, 0.9996, "99.96"),
        ("eh_concentrator_staged", 0.9997, 0.9998, "100.0"),
        ("eh_concentrator_staged", 0.9997, 0.9997, "99.97"),
    ],
)
def test_a_figure_is_never_rounded_to_the_other_side_of_its_goal(
    template, limit, value, said, monkeypatch
):
    r = example(template, monkeypatch) if template else M.result()
    goal = R(r.goal.targets[-1], limit=limit)
    assert (C.INDICES[goal.index].rule == C.AT_LEAST) == bool(template)
    assert W._Of(goal, r).show(value) == said


def test_a_share_exactly_on_its_limit_is_printed_like_the_limit():
    share = R(M.GOAL.targets[0], index="share_delivered", rule=C.AT_LEAST, unit="share", subject=C.PRODUCT, product="p", share_of=C.OF_CONTRACT, limit=0.9)  # fmt: skip
    r = SimpleNamespace(goal=SimpleNamespace(products=()), short_interruption=None)
    for k in range(9000, 10001):
        g = W._Of(R(share, limit=k / 10000), r)
        assert float(g.show(k / 10000)) == float(g.limit.removeprefix("at least "))


def test_a_figure_hardly_beside_its_limit_stays_on_its_side():
    g = W._Of(R(M.GOAL.targets[0], limit=3.02), M.result())
    assert g.show(3.0200004) == "3.0200004"
    assert g.show(3.0199996) == "3.0"


def test_the_smallest_shortfall_is_not_printed_as_none():
    g = W._Of(M.GOAL.targets[0], M.result())
    assert (g.show(1e-12), g.show(0.0)) == ("< 0.1", "0.0")


@pytest.mark.parametrize(
    ("amount", "text"),
    [(-2e6, "−€ 2 m"), (-350e3, "−€ 350 k"), (-4.13, "−€ 4.13"), (-0.004, "−€ 0.004"), (-0.0, "€ 0")],
)  # fmt: skip
def test_an_income_is_a_cost_below_zero(amount, text):
    assert W._money(amount, "EUR") == text


def test_it_is_not_known_whether_an_unsolved_site_reaches_its_goal():
    kw = dict(dispatch=C.NOT_SOLVED, dispatch_reason="the solver stopped")
    t = W._Told(M.result(M.rows(*[HIT] * 6, **kw), C.UNDECIDED, 0))
    assert [x["state"] for x in W._goal_rows(t)["rows"]] == [C.NOT_DECIDED]
    t = W._Told(M.result(M.rows(*[MISS] * 6, **kw), C.UNREACHABLE, 0))
    assert [x["state"] for x in W._goal_rows(t)["rows"]] == [C.NOT_REACHED]


def test_no_goal_of_several_is_reached_by_a_site_that_is_not_served(monkeypatch):
    t = W._Told(example("eh_concentrator_staged", monkeypatch))
    # Every figure lies within its goal: only the load that is not served speaks against it.
    hours = dict(value=1.0, low=0.5, high=2.0)
    share = dict(value=0.998, low=0.995, high=1.0)
    rows = tuple(R(i, held_back=(), **(share if i.answers(t.goals[1].target) else hours)) for i in t.answer.indices)  # fmt: skip
    t.answer = R(t.answer, indices=rows, target_states=(C.REACHED,) * 2, goal_state=C.REACHED)  # fmt: skip
    assert {x["word"] for x in W._goal_rows(t)["rows"]} == {"reached"}
    t.answer = R(t.answer, dispatch=C.NOT_SERVED, dispatch_reason="8 MW are short")
    assert {x["word"] for x in W._goal_rows(t)["rows"]} == {"not reached"}


def test_the_upgrades_are_named_with_every_answer_that_has_some():
    assert answer(M.result())["upgrades"] == "Upgrades: Generator."
    undecided = made(*UNDECIDED, outcome=C.UNDECIDED, chosen=2)
    assert answer(undecided)["upgrades"] == "Upgrades: Generator."
    # A missed goal names them once, as the closest design.
    missed = made(*[MISS] * 5, (8.0, 7.0, 9.0), outcome=C.UNREACHABLE, chosen=5)
    a = answer(missed)
    assert a["upgrades"] == "" and "Generator + 2 × Generator" in a["text"]
    none = made(*[HIT] * 6, outcome=C.NOT_NEEDED, chosen=0)
    assert answer(none)["upgrades"] == ""


def test_a_check_that_fails_is_the_first_thing_missing():
    bad = C.Check("v", "Voltage", C.FAIL, "why", "campus study", M.CALC, assumed=())
    a = answer(M.result(compliance=M.compliance(M.design(M.G), C.FAIL, checks=(bad,))))
    first, second, *_ = texts(a["missing"])
    assert first == "A grid check fails: Voltage." and "No load flow" in second


def test_a_validated_design_says_what_ran_and_misses_nothing():
    a = answer(M.valid())
    assert a["marks"][-1] == {"id": C.VALIDATED, "text": "Validated"}
    assert a["validated"] == W.ALL_RAN
    assert a["missing"]["rows"] == []
    assert a["not_covered"]["rows"] == [C.NOT_MODELLED[k] for k in M.ALWAYS]


@pytest.mark.parametrize(
    ("ranges", "outcome", "chosen", "headline"),
    [
        ([HIT] * 6, C.NOT_NEEDED, 0, "The site reaches the reliability goal without upgrades"),
        (UNDECIDED, C.UNDECIDED, 2, "The simulation cannot decide yet whether € 10 of upgrades reach the goal"),
        ([MISS] * 6, C.UNREACHABLE, None, "No set of the offered units reaches the goal of at most 3 h a year"),
    ],
    ids=["not-needed", "undecided", "unreachable"],
)  # fmt: skip
def test_the_headline_follows_the_search(ranges, outcome, chosen, headline):
    if chosen is None:
        ranges, chosen = [*ranges[:5], (8.0, 7.0, 9.0)], 5
    assert answer(made(*ranges, outcome=outcome, chosen=chosen))["headline"] == headline


def test_a_missed_goal_shows_the_closest_design_and_never_proposes_it():
    a = answer(made(*[MISS] * 5, (8.0, 7.0, 9.0), outcome=C.UNREACHABLE, chosen=5))
    assert a["text"].startswith("The closest design brings expected shortfall")
    assert "for € 24: Generator + 2 × Generator." in a["text"]
    assert a["text"].endswith("As first sized it is 9.0.")
    assert "The goal is not reached." in texts(a["missing"])


def test_without_a_goal_nothing_is_reached():
    goal = C.Goal(C.CAPEX)
    sets = (M.row(M.NOTHING, M.index(*MISS), goal=goal),)
    up = M.upgrade(sets, C.NO_GOAL, 0, goal, limit=C.SearchLimit(1, "10 s a set"))
    a = answer(M.result(up=up, goal=goal))
    assert a["marks"][0] == {"id": C.NO_GOAL, "text": "No reliability goal set"}
    assert a["headline"] == "No reliability goal is set, so no upgrade was looked for"
    assert a["goal"] == "Lowest investment, without a reliability goal."
    assert (a["text"], a["goals"]["rows"]) == ("", [])
    assert "No reliability goal is set." in texts(a["missing"])


def test_the_goal_is_one_sentence_whatever_it_counts():
    goal = C.Goal(C.LIFETIME_COST, (M.LOLE3, M._sold(M.H2)), (M.H2,))
    periods = (C.Period("2030", 5.0), C.Period("2035", 5.0))
    r = M.result()
    object.__setattr__(r, "goal", goal)
    object.__setattr__(r, "site", R(M.SITE, periods=periods))
    assert W.goal_sentence(r) == (
        "Lowest lifetime cost with expected shortfall of the critical load of at most 3 h a year and at least 99 % of "
        "the contract for “Hydrogen”. A missed delivery still counts when it is made up within 30 days. This holds in "
        "each of 2030 and 2035."
    )


def test_a_failed_grid_check_is_said_in_the_headline_and_in_a_mark():
    fault = C.Check(
        "f", "Fault level", C.FAIL, "too high", "campus study", M.CALC, assumed=()
    )
    where = M.design(M.G)
    a = answer(M.result(compliance=M.compliance(where, C.FAIL, checks=(fault,))))
    assert a["headline"].endswith("reach the goal, but one grid check fails")
    assert a["marks"][1] == {"id": W.CHECK_FAILS, "text": "1 grid check fails"}
    assert "A grid check fails: Fault level." in texts(a["missing"])


def test_a_set_that_cannot_serve_its_load_is_never_said_to_reach_the_goal():
    for dispatch, words in (
        (C.NOT_SERVED, "cannot serve its load, even when nothing fails"),
        (C.NOT_SOLVED, "not known whether the site serves its load"),
    ):
        kw = dict(dispatch=dispatch, dispatch_reason="why")
        sets = M.rows(*[HIT] * 6, **kw)
        outcome = C.UNREACHABLE if dispatch == C.NOT_SERVED else C.UNDECIDED
        r = M.result(sets, outcome, 0, up=M.upgrade(sets, outcome, 0, confirm=False))
        a = answer(r)
        assert words in a["headline"] and "reach the goal" not in a["headline"]
        mark = C.NOT_REACHED if dispatch == C.NOT_SERVED else C.NOT_DECIDED
        assert a["marks"][0] == {"id": mark, "text": W.MARKS[mark]}
        assert any(words.replace(",", "") in x for x in texts(a["missing"]))


def test_only_sets_that_break_a_rule_reach_the_goal():
    sets = M.limited(*[C.HELD] * 2, *[C.BROKEN] * 4)
    up = M.upgrade(sets, C.UNREACHABLE, 0, without_limits=2)
    limit = C.ProjectLimit("island", "Island limits", M.ASSUMED)
    a = answer(M.result(up=up, limits=(limit,)))
    assert (
        a["headline"] == "No set of units within the project’s rules reaches the goal"
    )
    assert (
        "Without the project’s rule “Island limits”, € 10 of upgrades would reach the goal: Generator."
        in texts(a["beside"])
    )


def test_a_unit_without_a_price_is_never_free():
    sets = M.unpriced(MISS, MISS, *[HIT] * 4)
    a = answer(M.result(sets, candidates=M.FREE))
    assert a["headline"] == "The upgrades reach the goal, but their price is not known"
    for x in a["tables"]["costs"]:
        assert "€ 0" not in x["after"]
    assert "€ 0" not in json.dumps({**a, "tables": a["tables"]["adds"]}, ensure_ascii=False)  # fmt: skip
    assert any("no price yet, so it is not shown" in x for x in texts(a["missing"]))


def test_a_cheaper_set_that_is_open_is_named():
    a = answer(made(MISS, UNSURE, *[HIT] * 4, outcome=C.UNDECIDED))
    assert any(x.startswith("Not settled: Generator for € 4 is cheaper") for x in texts(a["beside"]))  # fmt: skip
    assert any(x.endswith("whether it reaches the goal.") for x in texts(a["beside"]))
    assert any("not shown that this design is the cheapest" in x for x in texts(a["missing"]))  # fmt: skip


def test_first_dimensioning_is_a_sum_of_its_own():
    first = (C.Dimensioned("Cable", 5.0, "MW", 2e6, M.CALC),)
    sizes = C.sizes_id(first)
    sets = M.rows(MISS, MISS, *[HIT] * 4, sizes=sizes)
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], first)
    a = answer(M.result(sets, baseline=base))
    assert (
        "The equipment needed even when nothing fails costs € 2 m on top. Together € 2 m."
        in texts(a["beside"])
    )


# ── figures ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "shown"),
    [(0.04, "< 0.1"), (0.1, "0.1"), (0.0, "0.0"), (3.04, "3.04"), (2.9996, "2.9996"), (3.0, "3.0"), (12.34, "12.3")],
)  # fmt: skip
def test_a_figure_is_never_rounded_to_nothing_or_onto_the_limit(value, shown):
    r = M.result()
    assert W._Of(r.goal.targets[0], r).show(value) == shown


def test_a_share_is_in_percent_and_its_range_goes_down():
    export = M._delivered(C.EXPORT, 0.97, C.OF_NO_FAILURES)
    r = M.result()
    g = W._Of(export, r)
    assert (g.name, g.limit, g.long) == (
        "Export delivered",
        "at least 97",
        "% of the failure-free export",
    )
    i = M.index(0.98, 0.9696, 0.99, "share_delivered", C.EXPORT, "share", share_of=C.OF_NO_FAILURES, reference=M.REFERENCE)  # fmt: skip
    # 96.96 and not 97.0: that would read as reached.
    assert (g.show(i.value), g.range(i)) == ("98.0", "96.96 to 99.0")


def switchgear(high, held=False, extra=(BREAKER,)):
    sized = (SWITCHGEAR, *extra)
    first = M.row(M.NOTHING, M.index(36.6, 34.0, 40.0, sized=sized))
    rest = [M.row(u, M.index(0.04, 0.01, high, sized=sized)) for u in M.SETS[1:]]
    if held:
        none = C.LeftOut("roof", "Roof has no outage data.", C.WORSE)
        first, *rest = (
            M.row(x.units, R(x.indices[0], held_back=(none,))) for x in (first, *rest)
        )
    outcome = C.UNDECIDED if high > 3 or held else C.PROVEN
    up = M.upgrade((first, *rest), outcome, 1)
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", first, none=("roof",) if held else ())  # fmt: skip
    return answer(M.result(up=up, baseline=base))


def test_the_switchgear_line_says_when_it_alone_decides():
    alone = "Without them the goal would be reached. More units do not reduce them; a switchboard in two sections would."
    (x,) = switchgear(3.065)["switchgear"]["rows"]
    assert x["decides"] is True
    assert x["text"] == (
        "Of the 3.1 h a year at the upper end of the range, 2.7 come from switchgear faults. "
        f"Their failure rate is assumed, and so is repair around the clock. {alone}"
    )
    for high in (2.9, 6.0):
        (x,) = switchgear(high)["switchgear"]["rows"]
        assert x["decides"] is False and "More units" not in x["text"]
    # With a unit without failure data they are not the only reason.
    (x,) = switchgear(3.065, held=True)["switchgear"]["rows"]
    assert "goal would be reached" not in x["text"] and "Without them the range would be within" in x["text"]  # fmt: skip
    assert answer(M.result())["switchgear"]["rows"] == []


def test_the_added_effects_add_up_as_they_are_printed():
    (column,) = switchgear(3.065)["added"]["rows"]
    amount = lambda x: float(re.search(r"[\d.]+", x["value"]).group())  # noqa: E731
    assert column["title"] == "Added to the upper end of the range"
    assert texts(column) == [
        "Switchgear faults · Assumed, library value",
        "Breaker that fails to open · Assumed, library value",
    ]
    assert column["last"]["value"] == "3.065 h a year"
    total = amount(column["first"]) + sum(amount(x) for x in column["rows"])
    assert total == pytest.approx(amount(column["last"]), abs=1e-9)
    digits = {len(x["value"].split(".")[1]) for x in (column["first"], *column["rows"], column["last"])}  # fmt: skip
    assert len(digits) == 1


def test_a_range_at_its_worst_does_not_invent_the_end_of_the_simulation():
    full = M.index(8759.0, 8000.0, 8760.0, sized=(SWITCHGEAR,))
    sets = tuple(M.row(u, full) for u in M.SETS)
    up = M.upgrade(sets, C.UNREACHABLE, 0)
    (column,) = answer(M.result(up=up))["added"]["rows"]
    assert column["first"] is None


# ── the lists ────────────────────────────────────────────────────────────────


def test_everything_that_refuses_the_word_is_listed():
    open_ = C.Check("u", "Voltage unbalance", C.OPEN, "the load has no figure", "campus study", M.CALC, assumed=())  # fmt: skip
    where = M.design(M.G)
    lost = C.LeftOut("coupler", "Faults of the coupler are left out.", C.WORSE)
    a = answer(
        M.result(
            compliance=M.compliance(where, C.OPEN, checks=(open_,), reason="open"),
            left_out=(M.NO_LOAD_FLOW, M.UNCOVERED, lost),
            time=C.TimeBasis(168, True, ("wind",)),
        )
    )
    assert texts(a["missing"]) == [
        W.LOAD_FLOW.format(worse="the real shortfall can be higher"),
        "A grid check is not decided: voltage unbalance. The load has no figure.",
        "The model covers one week and repeats it for the whole year. Other weeks can have more load or less wind and "
        "sun, so the real figures can be better or worse.",
        "These inputs repeat a shorter run over the year: “wind”.",
        "Faults of the coupler are left out.",
    ]


def test_a_reason_of_the_engine_is_never_dropped_and_not_said_twice():
    own, known = "A reason of the engine.", M.NO_LOAD_FLOW.text
    r = M.valid(verdict=C.Verdict(C.NOT_VALIDATED, (own,)))
    assert texts(answer(r)["missing"]) == [own]
    lost = C.LeftOut("coupler", "Faults of the coupler are left out.", C.WORSE)
    r = M.result(
        left_out=(M.NO_LOAD_FLOW, M.UNCOVERED, lost),
        verdict=C.Verdict(C.NOT_VALIDATED, (known, lost.text, own)),
    )
    got = texts(answer(r)["missing"])
    assert got[-1] == own and got.count(lost.text) == 1 and known not in got


def test_every_kind_of_source_has_its_word():
    assert set(W.SOURCES) == set(C.SOURCES)
    said = [W._source(C.Source(k, "Defaults 2026")) for k in ("library", C.ASSUMED)]
    assert said == ["Library, Defaults 2026", "Assumed, Defaults 2026"]
    assert W._source(C.Source("measured", "measured")) == "Measured"


def test_the_lines_no_run_counts_are_the_ones_of_the_record():
    some = (*M.ALWAYS, C.MAINTENANCE_SEASON)
    a = answer(M.result(not_modelled=some))
    assert a["not_covered"]["rows"] == [C.NOT_MODELLED[k] for k in some]


def test_every_assumed_input_has_its_value_and_source():
    known = C.InputValue("a", "IT load", 55.0, "MW", source=LIBRARY)
    entered = R(known, id="b", label="Entered", source=C.Source("user", "typed"))
    a = answer(M.result(inputs=(known, entered)))["assumed"]
    names = {x["name"]: x for x in a["rows"]}
    assert names["IT load"]["value"] == "55 MW"
    assert names["IT load"]["source"] == "Assumed, library value"
    assert names["Generator: repair time"]["value"] == "24 h"
    assert names["Generator: share of the year out of service"]["value"] == "3 %"
    assert "Entered" not in names and a["note"] == ""
    assert sum(k["count"] for k in a["kinds"]) == len(a["rows"])
    unknown = R(known, id="c", source=None)
    a = answer(M.result(inputs=(known, unknown)))["assumed"]
    assert a["note"] == W.SOURCE_UNKNOWN


# ── names of the project, and the size of the answer ─────────────────────────


def test_a_name_is_cut_and_loses_what_no_file_can_hold():
    odd = "\ud800\x00\x1b" + "x" * 500
    offer = (M.OFFER[0], R(M.OFFER[1], label=odd))
    a = answer(made(MISS, HIT, *[HIT] * 4, chosen=1, candidates=offer))
    assert "\x00" not in json.dumps(a) and "ud800" not in json.dumps(a)
    names = [x["name"] for x in a["assumed"]["rows"]]
    assert max(map(len, names)) <= W.MOST_NAME and any("x…" in x for x in names)


def test_a_long_list_is_cut_and_says_by_how_much():
    many = tuple(C.LeftOut(f"x{i}", f"{i} " + "é" * 2000, C.WORSE) for i in range(2000))
    inputs = tuple(C.InputValue(f"i{i}", "ü" * 999 + str(i), "ß" * 999, source=LIBRARY) for i in range(2000))  # fmt: skip
    out = told(M.result(left_out=(M.NO_LOAD_FLOW, M.UNCOVERED, *many), inputs=inputs))
    a = out["answer"]
    assert len(a["missing"]["rows"]) == W.MOST_ROWS
    assert a["missing"]["more"] == 2000 + 2 - W.MOST_ROWS
    assert a["assumed"]["more"] > 1900
    assert a["assumed"]["kinds"][-1]["count"] > 1900
    assert len(json.dumps(out, ensure_ascii=False).encode()) < 200_000


# ── the store ────────────────────────────────────────────────────────────────


def test_each_state_has_its_sentence_and_only_a_readable_one_an_answer():
    for state in (S.CURRENT, S.OUT_OF_DATE, S.UNKNOWN):
        out = told(M.result(), state)
        assert (out["state"], out["text"]) == (state, W.STATE_WORDS[state])
        assert out["answer"]["headline"]
    for design, state in (
        (S.Design(S.NONE), S.NONE),
        (S.Design(S.UNREADABLE, problem="a path /home/x"), S.UNREADABLE),
        (S.Design(S.UNREADABLE, problem=S.STORED_BY_ANOTHER_VERSION), W.OTHER_VERSION),
        (S.Design("<b>new</b>", M.result()), S.UNREADABLE),
    ):
        out = W.view(design)
        assert out == {
            "state": state,
            "text": W.STATE_WORDS[state],
            "stored_at": None,
            "because": [],
            "taken_at": None,
            "changed": {"rows": [], "more": 0},
            "answer": None,
        }
    out = W.view(S.Design(S.OUT_OF_DATE, M.result()), taken_at="2026-12-24T10:00:00+00:00")  # fmt: skip
    assert (out["state"], out["text"]) == (S.OUT_OF_DATE, W.TAKEN)
    assert out["answer"]["headline"]


def test_what_changed_is_in_words_and_names_no_file():
    because = ("network", f"pin:{I.GRID_CODE}", "file:secret.json", "record:upgrade", "upstream:x:changed", "odd", "input:a")  # fmt: skip
    changed = (
        S.Changed("a", "IT load", "MW", 55.0, 60.0, True),
        S.Changed("b", "Not known", "MW", 1.0, None, False),
        S.Changed("c", "New", "", None, "x", True),
    )
    out = told(M.result(), S.OUT_OF_DATE, because=because, changed=changed)
    assert out["because"] == [
        "the network",
        "the grid code",
        "the site’s electrical data",
        "a run it uses",
        "other inputs",
    ]
    assert out["changed"]["rows"] == [
        {"name": "IT load", "before": "55 MW", "now": "60 MW"},
        {"name": "New", "before": "none", "now": "x"},
    ]


def test_every_pin_of_a_run_has_a_word():
    pins = {
        I.OUTAGE_INPUTS,
        I.SOLVED_SIZES,
        I.SETTINGS,
        I.GRID_CODE,
        I.RULES,
        I.SOLVE_RULES,
    }
    assert set(W.CHANGED_PINS) == pins


# ── the rare cases, each with its sentence ───────────────────────────────────


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (W._clean("x" * 100), "x" * 100),
        (W._sentence(""), ""),
        (W._and(["a"]), "a"),
        (W._and(list("abcdef")), "a, b, c, d, e and f"),
        (W._and(list("abcdefgh")), "a, b, c, d, e and 3 more"),
        (W._plain(1234.5), "1,234.5"),
        (W._plain(12345678.4), "12,345,678.4"),
        (W._plain(1e6), "1,000,000"),
        (W._money(999_000.0, "EUR"), "€ 999 k"),
        (W._money(1.25e6, "CHF"), "CHF 1.3 m"),
        (W._hours(168), "one week"),
        (W._hours(48), "2 days"),
        (W._hours(100), "100 hours"),
    ],
)
def test_numbers_and_lists_are_said_one_way(given, said):
    assert given == said


def test_a_length_of_interruption_is_in_the_name():
    r = R(M.result(), short_interruption=C.Boundary(3.0, LIBRARY))
    assert W._Of(M.LOLE3, r).name == "Expected shortfall of the critical load"
    for duration, words in ((C.LONG, " longer than 3 min"), (C.SHORT, " of up to 3 min")):  # fmt: skip
        t = R(M.LOLE3, index="outage_hours", duration=duration)
        assert W._Of(t, r).name == f"Hours without supply of the critical load{words}"
    assert any(x["name"] == "Longest interruption that counts as short" for x in answer(r)["assumed"]["rows"])  # fmt: skip


def test_a_range_that_starts_at_almost_nothing_gives_its_end_only():
    r = M.result()
    g, tight = W._Of(M.LOLE3, r), W._Of(R(M.LOLE3, limit=0.05), r)
    assert g.range(M.index(0.04, 0.01, 2.0)) == "up to 2.0"
    assert g.range(M.index(1.0, 0.1, 2.0)) == "0.1 to 2.0"
    # "< 0.1" would hide on which side of a limit of 0.05 it is.
    assert (tight.show(0.07), tight.show(0.04), tight.show(0.1)) == ("0.1", "< 0.1", "0.1")  # fmt: skip


def two_goals(critical, export, **kw):
    """A site with a goal on the load and one on its export, each figure the same in every set but the first."""
    share = M._delivered(C.EXPORT, 0.97, C.OF_CONTRACT)
    goal = C.Goal(C.CAPEX, (M.LOLE3, share))
    sold = M.index(*export, **M.SHARE_OF_CONTRACT)
    sets = tuple(M.row(u, M.index(*critical), sold, goal=goal) for u in M.SETS)
    first = M.row(M.NOTHING, M.index(*critical), sold, goal=goal)
    sets = (first, *sets[1:])
    return M.result(up=M.upgrade(sets, chosen=0, goal=goal, **kw), goal=goal)


def test_two_goals_have_a_row_each_and_one_headline():
    a = answer(two_goals(HIT, (0.98, 0.975, 0.99), outcome=C.NOT_NEEDED))
    assert a["headline"] == "The site reaches every goal without upgrades"
    assert [x["name"] for x in a["goals"]["rows"]] == [
        "Expected shortfall of the critical load",
        "Export delivered",
    ]
    assert a["text"] == ""
    assert "the real figures can be worse" in a["missing"]["rows"][0]["text"]
    a = answer(two_goals(HIT, (0.9, 0.89, 0.95), outcome=C.UNREACHABLE))
    assert a["headline"] == "No set of the offered units reaches every goal"
    assert [x["state"] for x in a["goals"]["rows"]] == [C.REACHED, C.NOT_REACHED]


def test_a_goal_on_a_share_says_that_the_delivery_can_be_lower():
    goal = C.Goal(C.CAPEX, (M._delivered(C.EXPORT, 0.97, C.OF_CONTRACT),))
    sold = M.index(0.98, 0.975, 0.99, **M.SHARE_OF_CONTRACT)
    sets = tuple(M.row(u, sold, goal=goal) for u in M.SETS)
    a = answer(M.result(up=M.upgrade(sets, C.NOT_NEEDED, 0, goal), goal=goal))
    assert "the real delivery can be lower" in a["missing"]["rows"][0]["text"]
    assert a["goals"]["rows"][0]["range"] == "97.5 to 99.0"


def test_with_a_load_flow_the_mark_is_only_not_validated():
    r = M.valid(verdict=C.Verdict(C.NOT_VALIDATED, ("why",)))
    assert answer(r)["marks"][-1]["text"] == "Not validated"


def test_a_search_that_ended_early_never_says_that_no_set_can():
    sets = M.rows(MISS)
    up = M.upgrade(sets, C.UNDECIDED, 0, limit=C.SearchLimit(1, "10 s a set"))
    a = answer(M.result(up=up))
    assert a["headline"] == "No set simulated so far reaches the goal"
    assert "Simulated: 1 of 6 sets of units, the cheapest first. More would take too long." in texts(a["beside"])  # fmt: skip
    assert not any("Simulated" in x for x in texts(answer(M.result())["beside"]))


def test_a_figure_that_was_not_judged_gives_its_reason():
    sets = tuple(M.row(u, M.not_judged()) for u in M.SETS)
    a = answer(M.result(up=M.upgrade(sets, C.UNDECIDED, 0)))
    said = "Expected shortfall of the critical load was not judged: the model has hourly steps."  # fmt: skip
    assert a["text"] == said and texts(a["why"]) == [said]
    (goal,) = a["goals"]["rows"]
    assert (goal["after"], goal["range"], goal["before"]) == (None, None, None)
    assert (goal["word"], goal["note"]) == ("not decided", "the model has hourly steps.")  # fmt: skip
    assert (a["added"]["rows"], a["switchgear"]["rows"]) == ([], [])


def test_without_a_figure_of_the_baseline_the_text_says_only_what_is_known():
    first = M.row(M.NOTHING, M.not_judged())
    sets = (first, *M.rows(*[HIT] * 5, sets=M.SETS[1:]))
    a = answer(M.result(up=M.upgrade(sets, C.UNDECIDED, 1)))
    assert a["text"].startswith("Expected shortfall of the critical load with these upgrades: 1.0 h a year, range")  # fmt: skip


def test_a_figure_that_does_not_move_is_said_to_stay():
    a = answer(made(UNSURE, (3.0, 1.5, 2.99 + 1.0), *[HIT] * 4, outcome=C.UNDECIDED))
    assert " falls from 3.0" in a["text"]
    up = M.rows((3.04, 2.0, 4.0), *[(3.04, 1.0, 3.5)] * 5)
    a = answer(M.result(up=M.upgrade(up, C.UNDECIDED, 1)))
    assert " stays at 3.04 h a year, range" in a["text"]


def test_a_missed_goal_has_no_line_on_what_would_decide_it():
    none = C.LeftOut("roof", "Roof has no outage data.", C.WORSE)
    missed = M.index(9.0, 8.0, 12.0, sized=(SWITCHGEAR,), held_back=(none,))
    sets = tuple(M.row(u, missed) for u in M.SETS)
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], none=("roof",))
    a = answer(M.result(up=M.upgrade(sets, C.UNREACHABLE, 0), baseline=base))
    assert (a["why"]["rows"], a["switchgear"]["rows"]) == ([], [])
    assert a["added"]["rows"]


def test_the_range_is_named_as_the_reason_only_where_it_crosses_the_limit():
    lines = texts(switchgear(2.9, held=True)["why"])
    assert len(lines) == 1 and W.WHOLE_RANGE not in lines
    assert W.WHOLE_RANGE in texts(switchgear(3.065, held=True)["why"])


def test_what_was_not_judged_is_said_with_its_size():
    rest = C.Unjudged("hours with the grid out", 0.5)
    sets = tuple(M.row(u, M.index(2.5, 2.0, 3.5, unjudged=(rest,))) for u in M.SETS)
    a = answer(M.result(up=M.upgrade(sets, C.UNDECIDED, 0)))
    line = "Hours with the grid out: this adds up to 0.5 h a year to the upper end of the range."  # fmt: skip
    assert [x.lower() for x in texts(a["why"])][0] == line.lower()
    (column,) = a["added"]["rows"]
    assert (column["rows"][0]["value"], column["first"]["value"]) == ("+ 0.50 h a year", "3.00 h a year")  # fmt: skip


def test_no_rule_is_named_when_the_same_set_is_the_answer():
    limit = C.ProjectLimit("island", "Island limits", M.ASSUMED)
    up = M.upgrade(M.limited(*[C.HELD] * 6), C.PROVEN, 2, without_limits=2)
    assert not any("rule" in x for x in texts(answer(M.result(up=up, limits=(limit,)))["beside"]))  # fmt: skip


def test_a_year_that_is_the_same_throughout_misses_nothing():
    same = C.TimeBasis(168, True, (), True, "no input changes")
    lines = texts(answer(M.result(time=same))["missing"])
    assert not any("The model covers" in x for x in lines)


def test_no_inputs_at_all_is_said_too():
    assert answer(M.result(inputs=()))["assumed"]["note"] == W.SOURCE_UNKNOWN


def test_only_an_unreadable_result_can_be_of_another_version():
    out = W.view(S.Design(S.NONE, problem=S.STORED_BY_ANOTHER_VERSION))
    assert out["state"] == S.NONE
    assert told(M.result(), S.OUT_OF_DATE, because=("input:a",))["because"] == []


def test_a_result_names_the_units_whose_failure_data_are_assumed():
    line = "This result rests on assumed failure data for “Generator”."
    assert line in texts(answer(M.result())["beside"])
    known = {k: C.Source("measured", "log") for k in ("unavailability", "repair_h")}
    offer = tuple(R(c, sources={**c.sources, **known}) for c in M.OFFER)
    assert line not in texts(answer(M.result(candidates=offer))["beside"])
    # Nothing was bought, so no unit on offer is behind the result.
    none = answer(made(*[HIT] * 6, outcome=C.NOT_NEEDED, chosen=0))
    assert line not in texts(none["beside"])


def test_the_switchgear_line_of_a_share_speaks_of_the_lower_end():
    goal = C.Goal(C.CAPEX, (M._delivered(C.EXPORT, 0.97, C.OF_CONTRACT),))
    fault = R(SWITCHGEAR, adds=0.01)

    def of(low):
        sold = M.index(0.99, low, 0.999, **M.SHARE_OF_CONTRACT, sized=(fault,))
        sets = tuple(M.row(u, sold, goal=goal) for u in M.SETS)
        outcome = C.NOT_NEEDED if low >= 0.97 else C.UNDECIDED
        return answer(M.result(up=M.upgrade(sets, outcome, 0, goal), goal=goal))

    a = of(0.965)
    (x,) = a["switchgear"]["rows"]
    assert x["decides"] is True
    assert x["text"].startswith(
        "At the lower end of the range, 96.5 % are delivered. Of the missing 3.5 points, 1.0 come from switchgear faults."
    )
    (column,) = a["added"]["rows"]
    assert column["title"] == "Taken off the lower end of the range"
    assert [column[k]["value"] for k in ("first", "last")] == ["97.50 %", "96.50 %"]
    assert column["rows"][0]["value"] == "− 1.00 %"
    assert of(0.971)["switchgear"]["rows"][0]["decides"] is False
    assert of(0.955)["switchgear"]["rows"][0]["decides"] is False


def test_two_missed_goals_name_the_closest_design_once():
    share = M._delivered(C.EXPORT, 0.97, C.OF_CONTRACT)
    goal = C.Goal(C.CAPEX, (M.LOLE3, share))
    sold = M.index(0.9, 0.89, 0.95, **M.SHARE_OF_CONTRACT)
    ranges = [MISS] * 5 + [(8.0, 7.0, 9.0)]
    sets = tuple(M.row(u, M.index(*r), sold, goal=goal) for u, r in zip(M.SETS, ranges))
    a = answer(M.result(up=M.upgrade(sets, C.UNREACHABLE, 5, goal), goal=goal))
    assert a["text"] == "The closest design costs € 24: Generator + 2 × Generator."


def test_grid_checks_that_were_not_made_say_so():
    none = C.Compliance(M.design(M.G), C.NOT_RUN, (), reason="the model is old", cause=C.MODEL_OUTDATED)  # fmt: skip
    lines = texts(
        answer(M.result(compliance=none, steps=M.steps(compliance=C.NOT_RUN)))[
            "missing"
        ]
    )
    assert "The grid checks were not made: the model is old." in lines


def test_a_staged_site_names_the_period_and_the_purchase_year(monkeypatch):
    a = answer(held_back(example("eh_datacenter_staged", monkeypatch)))
    period = a["goals"]["rows"][0]["period"]
    assert period and f" in {period}, the period furthest from the goal" in a["text"]
    assert any(f"({period})" in x["name"] for x in a["assumed"]["rows"])


def test_a_second_open_set_is_named_and_the_rest_are_counted():
    a = answer(made(MISS, *[UNSURE] * 4, HIT, outcome=C.UNDECIDED, chosen=5))
    (line,) = [x for x in texts(a["beside"]) if x.startswith("Not settled")]
    assert line.endswith("and 2 more are cheaper, and it is not decided whether they reach the goal.")  # fmt: skip
    a = answer(made(MISS, *[UNSURE] * 2, *[HIT] * 3, outcome=C.UNDECIDED, chosen=3))
    (line,) = [x for x in texts(a["beside"]) if x.startswith("Not settled")]
    assert " more" not in line


def test_an_incomplete_load_flow_says_which_share_it_judged():
    judged = [M.row(u, M.index(*r, covered=1)) for u, r in zip(M.SETS, (MISS, MISS, *[HIT] * 4))]  # fmt: skip
    rest = (C.Unjudged("no solution of the load flow", 0.5),)
    fresh = M.index(1.0, 0.4, 2.0, covered=0.9996, unjudged=rest, draws=M.FRESH)
    up = R(M.upgrade(judged, C.PROVEN, 2), confirmed=M.row(M.G, fresh))
    lines = texts(answer(M.valid(up=up, verdict=C.Verdict(C.NOT_VALIDATED, ("x",))))["missing"])  # fmt: skip
    # Never "100 %" for what is not all.
    assert "The load flow judged 99.9 % of the outage states." in lines  # fmt: skip


def test_the_period_stands_at_a_figure_of_a_staged_site_only():
    limit = (M.LOLE3, R(M.LOLE3, subject=C.ALL_LOAD))
    periods = (C.Period("2030", 5.0), C.Period("2035", 5.0))
    sized, unsure = (SWITCHGEAR,), (2.0, 1.0, 6.0)

    def of(targets, periods):
        site = R(M.SITE, periods=periods)
        goal = C.Goal(C.CAPEX, targets)
        figures = [M.index(*unsure, subject=t.subject, period=p.name, sized=sized) for t in targets for p in periods]  # fmt: skip
        sets = tuple(M.row(u, *figures, goal=goal, site=site) for u in M.SETS)
        up = M.upgrade(sets, C.UNDECIDED, 0, goal)
        checks = tuple(C.Check("v", "Voltage", C.PASS, "why", "study", M.CALC, assumed=(), period=p.name) for p in periods)  # fmt: skip
        passed = M.compliance(sets[0].design, checks=checks)
        return answer(M.result(up=up, goal=goal, site=site, compliance=passed))

    one = M.SITE.periods
    assert of(limit[:1], one)["added"]["rows"][0]["goal"] is None
    assert of(limit[:1], periods)["added"]["rows"][0]["goal"].endswith(" in 2030")
    assert [x["goal"] for x in of(limit, one)["added"]["rows"]] == [
        "Expected shortfall of the critical load",
        "Expected shortfall",
    ]
    assert of(limit, one)["switchgear"]["rows"][1]["text"].startswith("Expected shortfall: of the 6.0")  # fmt: skip


def test_an_automatic_control_is_among_the_assumed_inputs():
    control = C.Control("battery", "the cable", 0.5, 0.02, LIBRARY)
    t = W._Told(M.result())
    t.answer = R(t.answer, controls=())
    object.__setattr__(t.answer, "controls", (control,))
    rows = {x["name"]: x["value"] for x in W._assumed(t)["rows"]}
    assert rows["Control of battery: response time"] == "0.5 s"
    assert rows["Control of battery: chance that it fails"] == "2 %"
    assert rows["Generator: size"] == "10 MW"


def test_an_input_that_two_records_name_stands_once():
    rows = answer(M.result())["assumed"]
    seen = [tuple(x.values()) for x in rows["rows"]]
    assert len(seen) == len(set(seen)) == sum(k["count"] for k in rows["kinds"])


@pytest.mark.parametrize(
    "value, text",
    [(0.00001, "0.00001"), (999999.9, "999,999.9"), (123456.7, "123,456.7"), (0.07 * 100, "7"), (2e6, "2,000,000")],
)  # fmt: skip
def test_a_number_stands_as_it_was_typed(value, text):
    assert W._plain(value) == text


@pytest.mark.parametrize(
    "amount, currency, text",
    [(10, "EUR", "€ 10"), (350_000, "EUR", "€ 350 k"), (900, "USD", "$ 900"), (0.4, "EUR", "€ 0.4")],
)  # fmt: skip
def test_money_stands_in_the_notation_of_the_app(amount, currency, text):
    assert W._money(amount, currency) == text


def test_one_day_and_the_name_in_a_source_stay_right():
    assert [W._hours(x) for x in (1, 24, 48, 168, 30)] == ["one hour", "one day", "2 days", "one week", "30 hours"]  # fmt: skip
    assert W._source(C.Source("library", "Vestas data sheet")) == "Library, Vestas data sheet"  # fmt: skip


# ── a search whose sets do not agree with each other ─────────────────────────

ISLAND = C.ProjectLimit("island", "Island limits", M.ASSUMED)


def under_a_rule(ranges, states, outcome, chosen, confirmed=None, free=2, **kw):
    """The answer of a search under one rule of the project, with the state of the rule for each set."""
    why = {C.HELD: "", C.BROKEN: "too few", C.NOT_JUDGED: "not known"}
    sets = tuple(
        M.row(u, M.index(*r), limits=(C.LimitCheck("island", s, why[s]),), **kw)
        for u, r, s in zip(M.SETS, ranges, states)
    )
    up = M.upgrade(sets, outcome, chosen, without_limits=free, **(confirmed or {}))
    return answer(M.result(up=up, limits=(ISLAND,)))


def test_an_open_set_within_the_rules_is_not_said_to_miss():
    states = (C.HELD, C.HELD, *[C.BROKEN] * 4)
    a = under_a_rule((MISS, UNSURE, *[HIT] * 4), states, C.UNDECIDED, 1)
    assert a["headline"].startswith("The simulation cannot decide yet whether € 4")
    assert any(x.startswith("Without the project’s rule “Island limits”, € 10") for x in texts(a["beside"]))  # fmt: skip


def test_a_rule_that_was_not_judged_is_not_said_to_be_broken():
    states = (C.HELD, C.HELD, C.NOT_JUDGED, C.HELD, C.HELD, C.HELD)
    a = under_a_rule((MISS, MISS, *[HIT] * 4), states, C.UNDECIDED, 3)
    assert a["headline"] == "€ 14 of upgrades reach the goal"
    assert "Not settled: Generator for € 10 is cheaper, and it is not decided whether it reaches the goal within the project’s rules." in texts(a["beside"])  # fmt: skip
    assert not any(x.startswith("Without") for x in texts(a["beside"]))
    states = (C.HELD, C.HELD, *[C.NOT_JUDGED] * 4)
    a = under_a_rule((MISS, MISS, *[HIT] * 4), states, C.UNDECIDED, 2)
    assert a["headline"] == "The figures are within the goal, but it is not known whether the project’s rules hold"  # fmt: skip


def test_a_set_that_misses_on_fresh_draws_is_not_said_to_be_the_closest():
    drawn = [M.row(u, M.index(*r, draws=M.DRAWS)) for u, r in zip(M.SETS, (MISS, MISS, *[HIT] * 4))]  # fmt: skip
    fresh = M.row(M.G, M.index(*MISS, draws=M.FRESH))
    a = answer(M.result(up=R(M.upgrade(drawn, C.UNDECIDED, 2), confirmed=fresh)))
    assert a["headline"] == "€ 10 of upgrades reach the goal in the search, but not when simulated again"  # fmt: skip
    assert "Offer more or larger units, or change the goal." in texts(a["beside"])
    assert "closest" not in json.dumps(a) and "The goal is at most 3." in a["text"]
    assert a["marks"][0]["id"] == C.NOT_REACHED


@pytest.mark.parametrize("ranges", [[UNSURE] * 6, [MISS] * 6])
def test_a_load_that_is_not_served_is_said_first(ranges):
    kw = dict(dispatch=C.NOT_SERVED, dispatch_reason="8 MW are short")
    sets = M.rows(*ranges, **kw)
    a = answer(M.result(up=M.upgrade(sets, C.UNREACHABLE, 0)))
    assert a["headline"] == "The site cannot serve its load, even when nothing fails"
    assert a["marks"][0]["id"] == C.NOT_REACHED
    assert "The load is not served when nothing fails: 8 MW are short." in texts(a["beside"])  # fmt: skip


def test_a_set_with_a_missing_price_is_not_said_to_be_dearer():
    sets = M.unpriced(UNSURE, UNSURE, *[HIT] * 4)
    a = answer(M.result(sets, C.UNDECIDED, 2, candidates=M.FREE))
    (line,) = [x for x in texts(a["beside"]) if x.startswith("Not settled")]
    assert "Not settled: no upgrades and Generator for € 4 may cost less, and" in line


def test_a_lifetime_goal_does_not_compare_by_investment():
    sets = M.living(M.APART, (MISS, UNSURE, *[HIT] * 4), C.OUTAGES_LEFT_OUT)
    (line,) = [x for x in texts(answer(M.lifetime(sets, C.UNDECIDED, 2))["beside"]) if x.startswith("Not settled")]  # fmt: skip
    assert "has a lower lifetime cost, and" in line and "€" not in line


def test_switchgear_does_not_decide_alone_while_something_else_is_open():
    sized = (SWITCHGEAR,)
    tight = M.index(0.04, 0.01, 3.05, sized=sized)
    other = R(M.LOLE3, subject=C.ALL_LOAD)
    goal = C.Goal(C.CAPEX, (M.LOLE3, other))

    def of(second):
        sets = tuple(M.row(u, tight, second, goal=goal) for u in M.SETS)
        up = M.upgrade(sets, C.UNDECIDED, 0, goal)
        return answer(M.result(up=up, goal=goal))["switchgear"]["rows"]

    decides = lambda rows: [x["decides"] for x in rows]  # noqa: E731
    whole = M.index(0.05, 0.02, 3.06, subject=C.ALL_LOAD, sized=sized)
    both = of(whole)
    assert decides(both) == [True, True]
    # With the name of the goal in front the line is longer than any other, and still whole.
    assert all(x["text"].endswith("a switchboard in two sections would.") for x in both)
    assert decides(of(M.index(2.0, 1.0, 6.0, subject=C.ALL_LOAD))) == [False]


def of_a_product(label, low, sized=()):
    """A site with a goal on a product of this name beside one on its load."""
    made = R(M.H2, label=label)
    goal = C.Goal(C.CAPEX, (M.LOLE3, M._sold(made)), (made,))
    share = {**M.SHARE_OF_CONTRACT, "subject": C.PRODUCT, "product": made.id}
    sold = M.index(0.995, low, 0.999, **share, sized=sized)
    sets = tuple(M.row(u, M.index(*HIT), sold, goal=goal) for u in M.SETS)
    outcome = C.NOT_NEEDED if low >= 0.99 else C.UNDECIDED
    return M.result(up=M.upgrade(sets, outcome, 0, goal), goal=goal)


def test_a_goal_row_without_a_figure_gives_the_reason_beside_a_judged_one():
    goal = C.Goal(C.CAPEX, (M.LOLE3, M._delivered(C.EXPORT, 0.97, C.OF_CONTRACT)))
    sold = M.not_judged(**M.SHARE_OF_CONTRACT)
    sets = tuple(M.row(u, M.index(*HIT), sold, goal=goal) for u in M.SETS)
    a = answer(M.result(up=M.upgrade(sets, C.UNDECIDED, 0, goal), goal=goal))
    load, export = a["goals"]["rows"]
    assert (load["note"], export["note"]) == ("", "the model has hourly steps.")
    assert (export["after"], export["range"], export["before"]) == (None, None, None)
    # With several goals the line on the open one names it.
    assert "Export delivered was not judged: the model has hourly steps." in texts(a["why"])  # fmt: skip


@pytest.mark.parametrize(("days", "said"), [(1.0, "1 day"), (30.0, "30 days")])
def test_the_time_to_make_up_is_in_days(days, said):
    r = of_a_product("Hydrogen", 0.985)
    load, sold = r.goal.targets
    goal = R(r.goal, targets=(load, R(sold, make_up=C.MakeUp(days))))
    object.__setattr__(r, "goal", goal)
    values = {x["name"]: x["value"] for x in W._assumed(W._Told(r))["rows"]}
    assert values["Hydrogen delivered: time to make up"] == said


def test_the_contract_of_each_period_is_told():
    """The first period's amount alone would read as that of every year."""
    p = R(M.H2, contract_by_period={"2027": 9000.0, "2030": 157680.4, "2035": 0.25})
    r = of_a_product("Hydrogen", 0.985)
    goal = R(r.goal)
    object.__setattr__(goal, "products", (p,))
    object.__setattr__(r, "goal", goal)
    values = {x["name"]: x["value"] for x in W._assumed(W._Told(r))["rows"]}
    each = "9,000 t a year in 2027, 157,680 in 2030 and 0.25 in 2035"
    assert values["Hydrogen: contract"] == W.contract(p) == each
    many = R(p, contract_by_period={str(2025 + i): 1e6 + i for i in range(20)})
    assert W.contract(many).endswith(" in 2029 and 15 more")


def test_a_product_stands_in_a_sentence_as_the_project_spells_it():
    r = of_a_product("Green H₂", 0.985)
    (_, sold) = (W._Of(t, r) for t in r.goal.targets)
    assert (sold.name, sold.inside) == ("Green H₂ delivered", "“Green H₂” delivered")
    # The load has no name of the project in it.
    assert W._Of(M.LOLE3, r).inside == "expected shortfall of the critical load"


def test_a_switchgear_line_is_whole_with_the_longest_name():
    fault = R(SWITCHGEAR, adds=0.01)
    (x,) = answer(of_a_product("N" * 300, 0.982, (fault,)))["switchgear"]["rows"]
    assert x["decides"] is True and "N…" in x["text"]
    assert x["text"].endswith("a switchboard in two sections would.")
    # Two assumed inputs of the same product stay two.
    r = of_a_product("N" * 300, 0.985)
    names = [x["name"] for x in answer(r)["assumed"]["rows"] if x["kind"] == "goal"]
    assert len(set(names)) == len(names) == 4
    assert any(x.endswith("… delivered: time to make up") for x in names)


def test_first_dimensioning_is_added_only_to_a_price_that_is_there():
    first = (C.Dimensioned("Cable", 5.0, "MW", 2e6, M.CALC),)
    sets = M.rows(*[HIT] * 6, sizes=C.sizes_id(first))
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], first)
    lines = texts(answer(M.result(sets, C.NOT_NEEDED, 0, baseline=base))["beside"])
    alone = "The equipment needed even when nothing fails costs € 2 m on top."
    assert [x for x in lines if "even when nothing fails" in x] == [alone]


def test_a_goal_on_hours_below_the_contract_can_be_worse():
    count = C.Target(
        "hours_below_contract", C.EXPORT, C.AT_MOST, 2.0, "h/yr", M.ASSUMED
    )
    goal = C.Goal(C.CAPEX, (count,))
    seen = M.index(1.0, 0.5, 1.5, "hours_below_contract", C.EXPORT)
    sets = tuple(M.row(u, seen, goal=goal) for u in M.SETS)
    a = answer(M.result(up=M.upgrade(sets, C.NOT_NEEDED, 0, goal), goal=goal))
    assert "the real figures can be worse" in a["missing"]["rows"][0]["text"]


def test_units_without_failure_data_are_one_or_several(monkeypatch):
    r = held_back(example("eh_ipp_hybrid", monkeypatch))
    said = lambda x: next(t for t in texts(answer(x)["missing"]) if t.startswith("No failure data"))  # noqa: E731  # fmt: skip
    assert " it " in said(r) and " them " not in said(r)
    two = ("roof solar", "wind")
    base = R(r.baseline, no_outage_data=two)
    more = C.LeftOut("wind", "Wind has no outage data.", C.WORSE)
    row = r.upgrade.row
    row = R(row, indices=tuple(R(i, held_back=(*i.held_back, more)) for i in row.indices))  # fmt: skip
    r = R(r, baseline=R(base, result=row), upgrade=R(r.upgrade, simulated=(row,)))
    assert " them " in said(r) and " it " not in said(r)


def test_a_failed_check_is_in_every_headline():
    where = M.design(M.NOTHING)
    bad = C.Check("v", "Voltage", C.FAIL, "why", "campus study", M.CALC, assumed=())
    sets = M.rows(*[MISS] * 6)
    r = M.result(up=M.upgrade(sets, C.UNREACHABLE, 0), compliance=M.compliance(where, C.FAIL, checks=(bad,)))  # fmt: skip
    assert answer(r)["headline"].endswith("at most 3 h a year, and one grid check fails")  # fmt: skip


def test_grid_checks_that_are_open_as_a_whole_give_the_reason():
    r = M.result(compliance=M.compliance(M.design(M.G), C.OPEN, checks=(), reason="no fault level"))  # fmt: skip
    assert "The grid checks are not decided: no fault level." in texts(answer(r)["missing"])  # fmt: skip


@pytest.mark.parametrize(("status", "sums_up"), [(C.FAIL, C.CHECKS_FAIL), (C.OPEN, C.CHECKS_OPEN)])  # fmt: skip
def test_a_check_that_is_named_is_not_summed_up_as_well(status, sums_up):
    x = C.Check("v", "Voltage", status, "why", "campus study", M.CALC, assumed=())
    checks = M.compliance(M.design(M.G), status, checks=(x,), reason="open")  # fmt: skip
    r = M.result(compliance=checks)
    verdict = dataclasses.replace(r.verdict, reasons=(*r.verdict.reasons, sums_up, "Something else"))  # fmt: skip
    said = texts(answer(dataclasses.replace(r, verdict=verdict))["missing"])
    assert len([y for y in said if "grid check" in y.lower()]) == 1
    assert "Something else." in said


def test_a_site_whose_baseline_failed_says_why():
    sets = tuple(M.row(u, M.not_judged()) for u in M.SETS)
    base = M.baseline(C.FIRST_DIMENSIONED, "x", None, reason="the solve failed")
    a = answer(M.result(up=M.upgrade(sets, C.UNDECIDED, 0), baseline=base))
    assert "There are no figures for the site without upgrades: the solve failed." in texts(a["beside"])  # fmt: skip


def test_an_app_update_is_not_a_change_of_the_project():
    rules, grid = f"pin:{I.RULES}", f"pin:{I.GRID_CODE}"
    assert told(M.result(), S.OUT_OF_DATE, because=(rules,))["text"] == W.APP_CHANGED
    for because in ((rules, grid), (grid,), ()):
        out = told(M.result(), S.OUT_OF_DATE, because=because)
        assert out["text"] == W.STATE_WORDS[S.OUT_OF_DATE]


def test_a_missed_goal_says_what_to_do():
    said = "Offer more or larger units, or change the goal."
    r = M.result(M.rows(*[MISS] * 6), C.UNREACHABLE, 0)
    (line,) = [x for x in answer(r)["beside"]["rows"] if x["text"] == said]
    assert [x["id"] for x in line["places"]] == ["assets", "goal"]
    assert said not in texts(answer(M.result())["beside"])


def test_sets_left_out_raise_no_doubt_about_a_proven_answer():
    sets = M.rows(MISS, MISS, HIT)
    up = M.upgrade(sets, C.PROVEN, 2, limit=C.SearchLimit(3, "10 s a set"))
    assert "Simulated: 3 of 6 sets of units, the cheapest first. The others cost more." in texts(answer(M.result(up=up))["beside"])  # fmt: skip


def test_the_share_a_load_flow_left_out_is_not_known_without_a_size():
    judged = [M.row(u, M.index(*r, covered=1)) for u, r in zip(M.SETS, (MISS, MISS, *[HIT] * 4))]  # fmt: skip
    fresh = M.index(1.0, 0.5, 2.0, covered=0.97, draws=M.FRESH)
    up = R(M.upgrade(judged, C.UNDECIDED, 2), confirmed=M.row(M.G, fresh))
    lines = texts(answer(M.valid(up=up, verdict=C.Verdict(C.NOT_VALIDATED, ("x",))))["missing"])  # fmt: skip
    assert "The load flow judged 97.0 % of the outage states. What the rest adds is not known." in lines  # fmt: skip


def test_the_time_of_the_run_is_the_one_that_was_read():
    design = S.Design(S.CURRENT, M.result(), "2026-01-01\ud80010:00:00+00:00")
    assert W.view(design)["stored_at"] == "2026-01-01T10:00:00+00:00"


def test_a_later_set_whose_lifetime_cost_overlaps_may_be_the_cheaper_one():
    costs = tuple((10.0 * k, 10.0 * k - 15, 10.0 * k + 15) for k in range(1, 7))
    sets = M.living(costs, (MISS, MISS, HIT, UNSURE, HIT, HIT))
    (line,) = [x for x in texts(answer(M.lifetime(sets, C.UNDECIDED, 2))["beside"]) if x.startswith("Not settled")]  # fmt: skip
    assert " may have a lower lifetime cost, and" in line
    sets = M.living(M.APART, (MISS, MISS, HIT, UNSURE, HIT, HIT))
    assert not any(x.startswith("Not settled") for x in texts(answer(M.lifetime(sets, C.PROVEN, 2))["beside"]))  # fmt: skip


@pytest.mark.parametrize("ranges", [[UNSURE] * 6, [MISS] * 6])
@pytest.mark.parametrize(
    ("state", "beside", "missing"),
    [
        (C.BROKEN, "This design breaks the project’s rule “Island limits”.", "A rule of the project is broken."),
        (C.NOT_JUDGED, "It is not known whether this design holds the project’s rule “Island limits”.", "It is not known whether the project’s rules hold."),
    ],
)  # fmt: skip
def test_a_rule_is_said_whatever_the_goal_is(ranges, state, beside, missing):
    # A set that breaks the rule, or misses, is no answer: nothing is open then.
    done = state == C.BROKEN or ranges[0] == MISS
    a = under_a_rule(ranges, [state] * 6, C.UNREACHABLE if done else C.UNDECIDED, 0, free=None)  # fmt: skip
    assert beside in texts(a["beside"]) and missing in texts(a["missing"])
    if ranges[0] == UNSURE and state == C.BROKEN:
        assert a["headline"] == "No set of units within the project’s rules reaches the goal"  # fmt: skip


def test_an_unserved_load_is_missing_for_the_word_whatever_the_goal_is():
    for ranges in ([UNSURE] * 6, [MISS] * 6):
        sets = M.rows(*ranges, dispatch=C.NOT_SERVED, dispatch_reason="8 MW are short")
        a = answer(M.result(up=M.upgrade(sets, C.UNREACHABLE, 0)))
        assert "The site cannot serve its load even when nothing fails." in texts(a["missing"])  # fmt: skip


def test_a_search_under_a_rule_that_ended_early_says_so_far():
    sets = M.limited(C.HELD, C.HELD, C.BROKEN)
    up = M.upgrade(sets, C.UNDECIDED, 0, without_limits=2, limit=C.SearchLimit(3, "10 s a set"))  # fmt: skip
    a = answer(M.result(up=up, limits=(ISLAND,)))
    assert a["headline"] == "No set of units simulated so far within the project’s rules reaches the goal"  # fmt: skip


def test_switchgear_does_not_decide_alone_beside_states_without_a_size():
    def decides(**kw):
        kw = dict(sized=(SWITCHGEAR,), covered=1) | kw
        fresh = M.row(M.NOTHING, M.index(0.04, 0.01, 3.05, **kw))
        t = W._Told(M.result())
        t.answer, t.state, t.missed = fresh, fresh.goal_state, False
        t.worst = [g.worst(t.found(fresh, g)) for g in t.goals]
        (x,) = W._switchgear(t)
        return x["decides"], "goal would be reached" in x["text"]

    assert decides() == (True, True)
    assert decides(covered=0.9) == (False, False)
    rest = (C.Unjudged("rare states", 0.05),)
    assert decides(covered=0.9, unjudged=rest) == (True, True)


def test_switchgear_does_not_decide_alone_beside_an_open_rule_or_load():
    def decides(**kw):
        near = M.index(0.04, 0.01, 3.05, sized=(SWITCHGEAR,))
        t = W._Told(M.result())
        t.answer = M.row(M.NOTHING, near, **kw)
        t.state, t.missed = t.answer.goal_state, False
        t.worst = [g.worst(t.found(t.answer, g)) for g in t.goals]
        return W._switchgear(t)[0]["decides"]

    assert decides() is True
    assert decides(limits=(C.LimitCheck("island", C.HELD),)) is True
    assert decides(limits=(C.LimitCheck("island", C.NOT_JUDGED, "why"),)) is False
    assert decides(dispatch=C.NOT_SOLVED, dispatch_reason="why") is False
    # A period without a figure is open too.
    t = W._Told(M.result())
    assert W._reached_without_switchgear(t.goals[0], None) is False


def test_a_design_with_a_part_of_its_price_says_that_part():
    r = M.result()
    t = W._Told(r)
    t.answer = R(M.row(M.GB, M.index(*HIT), capex=4.0), unpriced=("g",))
    assert W._verdict(t) == "€ 4 of upgrades and units without a price reach the goal"


# ── assumed failure data with a good and a bad case ──────────────────────────


def ranged(figure, *args, **kw):
    """The answer of a search whose chosen set has these figures, with an assumed range of its machines."""
    of = M.ranged(*args, **kw)
    sets = tuple(M.row(u, M.index(*figure, assumed_range=of)) for u in M.SETS)
    state = sets[0].goal_state
    outcome = {C.REACHED: C.NOT_NEEDED, C.NOT_REACHED: C.UNREACHABLE}
    return answer(M.result(up=M.upgrade(sets, outcome.get(state, C.UNDECIDED), 0)))


@pytest.mark.parametrize(
    ("cause", "deciding", "said"),
    [
        (C.ONE_ALONE, ((M.GAS,),), "The failure data of “gas_1” are assumed. The figures are those of the bad case. This machine alone decides whether the figures meet the goal."),
        (C.ONE_ALONE, ((M.GAS, M.MORE_GAS), (M.OIL,)), "The failure data of “gas_1”, “gas_2” and “oil_1” are assumed. The figures are those of the bad case. Each of them alone decides whether the figures meet the goal."),
        (C.SEVERAL_TOGETHER, (), "The failure data of “gas_1”, “gas_2” and “oil_1” are assumed. The figures are those of the bad case. Together they decide whether the figures meet the goal, and none does alone."),
        (C.NO_BAD_CASE, ((M.GAS,),), "For “gas_1” no failures in operation are published, so only a good case was counted. The figures may be too good."),
        (C.CASE_NOT_DECIDED, (), "The failure data of “gas_1”, “gas_2” and “oil_1” are assumed. The figures are those of the bad case. In the good or the bad case the simulation cannot decide yet whether the figures meet the goal."),
        (C.NOT_ALL_TRIED, (), "Assumed failure data decide whether the figures meet the goal. Which machine does is not known: not every one was tried alone."),
    ],
)  # fmt: skip
def test_each_cause_of_an_assumed_range_has_its_sentence(cause, deciding, said):
    a = ranged(HIT, (M.GAS, M.MORE_GAS, M.OIL), cause, deciding)
    # The figures lie within the goal, so the range is not the reason.
    assert texts(a["why"]) == [said]
    assert a["why"]["rows"][0]["places"][0]["id"] == "assets"
    assert a["marks"][0]["id"] == C.NOT_DECIDED
    assert "This result rests on assumed failure data for “gas_1”, “gas_2” and “oil_1”." in texts(a["beside"])  # fmt: skip


def test_a_range_says_nothing_that_another_open_point_makes_untrue():
    # A unit without failure data, or a machine without a bad case, holds the goal open whatever these machines do.
    figure = M.index(
        *HIT,
        held_back=(M.UNCOVERED,),
        assumed_range=M.ranged(
            (M.GAS, M.OIL), C.ONE_ALONE, ((M.GAS,),), good_only=(M.OIL,)
        ),
    )
    sets = tuple(M.row(u, figure) for u in M.SETS)
    up = M.upgrade(sets, C.UNDECIDED, 0)
    lines = texts(answer(M.result(up=up))["why"])
    assert any("This machine alone decides whether the figures meet the goal." in x for x in lines)  # fmt: skip
    assert not any("decides whether the goal is reached" in x for x in lines)
    assert any("only a good case was counted" in x for x in lines)


def test_two_goals_open_for_two_causes_are_named(monkeypatch):
    t = W._Told(example("eh_concentrator_staged", monkeypatch))
    a, b = t.goals
    one = M.ranged((M.GAS,), C.ONE_ALONE, ((M.GAS,),))
    both = M.ranged((M.GAS, M.OIL), C.SEVERAL_TOGETHER)
    found = tuple(
        R(i, assumed_range=one if i.answers(a.target) else both, held_back=())
        for i in t.answer.indices
    )
    t.answer, t.state = SimpleNamespace(indices=found), C.NOT_DECIDED
    lines = [x["text"] for x in W._why(t)]
    (first,) = [x for x in lines if "This machine alone" in x]
    (second,) = [x for x in lines if "Together they" in x]
    for text, g in ((first, a), (second, b)):
        years = [f"{g.inside} in {p.name}" for p in t.r.site.periods]
        assert f"whether {W._and(years)} meet their goals" in text


def test_every_cause_of_the_contract_is_said():
    for cause in C.RANGE_CAUSES:
        named = ((M.GAS,),) if cause in (C.ONE_ALONE, C.NO_BAD_CASE) else ()
        assert texts(ranged(HIT, (M.GAS,), cause, named)["why"])


def test_a_machine_without_a_bad_case_is_not_said_to_stand_at_it():
    said = lambda *a, **kw: texts(ranged(HIT, *a, **kw)["why"])[0]  # noqa: E731
    bad = "The figures are those of the bad case."
    both, one = (M.GAS, M.OIL), ((M.OIL,),)
    assert bad not in said(both, C.ONE_ALONE, one, good_only=(M.OIL,))
    assert bad in said(both, C.ONE_ALONE, one, good_only=(M.GAS,))
    assert bad in said(both, C.SEVERAL_TOGETHER, good_only=(M.OIL,))
    assert bad not in said(both, C.SEVERAL_TOGETHER, good_only=both)


def test_thousands_of_machines_without_a_bad_case_are_put_into_words_at_once():
    many = tuple(C.Machine(f"m{i}", "Generator") for i in range(6000))
    figure = C.AssumedRange(many, C.SEVERAL_TOGETHER, good_only=many)
    t = W._Told(M.result())
    start = time.perf_counter()
    first, second = W._range_causes(t, figure)
    # Each machine looked up in the whole list took about five seconds.
    assert time.perf_counter() - start < 1
    assert "5995 more" in first["text"] and "5995 more" in second["text"]


def test_a_figure_that_may_be_too_good_says_so_whatever_the_goal_is():
    said = "The figures may be too good."
    missed = ranged(MISS, (M.GAS, M.OIL), good_only=(M.OIL,))
    assert missed["marks"][0]["id"] == C.NOT_REACHED
    (line,) = [x for x in texts(missed["beside"]) if x.endswith(said)]
    assert "“oil_1”" in line and "gas_1" not in line
    open_ = ranged(HIT, (M.GAS, M.OIL), good_only=(M.OIL,))
    assert len([x for x in texts(open_["why"]) if x.endswith(said)]) == 1
    assert not any(x.endswith(said) for x in texts(open_["beside"]))


def test_two_cases_that_agree_leave_the_answer_as_it_is():
    a = ranged(HIT, (M.GAS,))
    assert a["marks"][0]["id"] == C.REACHED and texts(a["why"]) == []
    assert "This result rests on assumed failure data for “gas_1”." in texts(a["beside"])  # fmt: skip


def test_a_unit_on_offer_stands_with_its_label():
    own = C.Machine(next(iter(M.G.counts)))
    of = M.ranged((own,), C.ONE_ALONE, ((own,),))
    sets = list(M.rows(MISS, MISS, *[HIT] * 4))
    sets[2] = M.row(M.G, M.index(*UNSURE, assumed_range=of))
    a = answer(M.result(sets, C.UNDECIDED, 3))
    t = W._Told(M.result())
    assert t.machine(own) == "Generator" and "“g”" not in json.dumps(
        a, ensure_ascii=False
    )


# --- a share of the demand -------------------------------------------------------------------------------------------


def test_every_index_has_a_name():
    assert set(W._INDICES) == set(C.INDICES)


def test_a_goal_on_the_share_of_the_demand_is_told_as_one(tmp_path):
    from tests import test_integrated_design_engine as E

    r = E.design(tmp_path, E.site(), E.share(0.01)).result
    critical = R(r.goal.targets[0], subject=C.CRITICAL_LOAD)
    assert "energy not supplied of at most 1 % of the demand" in W.goal_sentence(r)
    assert (
        "energy not supplied of the critical load of at most 1 % of the demand"
        in W.goal_sentence(
            SimpleNamespace(
                goal=R(r.goal, targets=(critical,)),
                site=r.site,
                short_interruption=None,
            )
        )
    )
    out = json.dumps(told(r), ensure_ascii=False)
    assert re.search(
        r"to 0\.\d{3} % of the demand, range 0\.\d{3} to 0\.\d{3}\. The goal is at most 1\.",
        out,
    )
    assert "failure-free" not in out and "Export" not in out


@pytest.mark.parametrize(
    "limit, says",
    [(1e-6, "0.00040"), (1.5e-6, "0.000400"), (1e-5, "0.0004"), (1e-2, "< 0.001")],
)
def test_a_small_share_of_the_demand_has_a_digit_more_than_its_limit(limit, says):
    from tests import test_integrated_design_engine as E

    site = SimpleNamespace(goal=C.Goal(C.CAPEX), short_interruption=None)
    assert W._Of(E.share(limit), site).show(4e-6) == says
