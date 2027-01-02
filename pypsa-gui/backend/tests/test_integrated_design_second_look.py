# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Evidence behind a second look at a stored design."""

import json
from dataclasses import replace

import pytest
from services.integrated_design import contracts as C
from services.integrated_design import second_look as V
from services.integrated_design import words as W

from tests import test_integrated_design_contracts as M
from tests import test_integrated_design_page_examples as P
from tests import test_integrated_design_words as X

KINDS = (
    "assumed_decides",
    "range_touches",
    "near_limit",
    "close_second",
    "not_counted",
    "price_missing",
    "short_time",
    "check_open",
)


def read(result, **kw):
    before = result.to_dict()
    told = W._Told(result)
    out = V.doubts(told, **kw)
    assert not told._at
    json.dumps(out, allow_nan=False)
    assert result.to_dict() == before
    assert tuple(row["kind"] for row in out["looked_at"]) == KINDS
    order = [KINDS.index(row["kind"]) for row in out["doubts"]]
    assert order == sorted(order)
    for row in out["doubts"]:
        assert row["text"] and row["where"] and row["figures"] and row["to_settle"]
    return out


def rows(out, kind):
    return [x for x in out["doubts"] if x["kind"] == kind]


def count(out, kind):
    return next(x["count"] for x in out["looked_at"] if x["kind"] == kind)


def one(figure, goal=M.GOAL, **kw):
    row = M.row(M.NOTHING, figure, goal=goal)
    outcome = {C.REACHED: C.NOT_NEEDED, C.NO_GOAL: C.NO_GOAL}.get(
        row.goal_state, C.UNDECIDED
    )
    up = M.upgrade((row,), outcome, 0, goal, limit=C.SearchLimit(1, "10 s a set"))
    return M.result(up=up, goal=goal, **kw)


@pytest.mark.parametrize(
    ("value", "expected"), [(2.86, True), (2.85, False), (2.84, False), (3.01, False)]
)
def test_near_is_strict_and_on_the_holding_side(value, expected):
    out = read(one(M.index(value, value, value, draws=None, proof="exact")))
    assert bool(rows(out, "near_limit")) is expected
    if expected:
        value, limit = rows(out, "near_limit")[0]["figures"][:2]
        assert (value["value"], limit["value"], value["unit"]) == (2.86, 3.0, "h/yr")


@pytest.mark.parametrize(
    "low, high, touches", [(2.0, 3.0, True), (3.0, 4.0, True), (2.0, 2.99, False)]
)
def test_range_includes_either_endpoint(low, high, touches):
    out = read(one(M.index((low + high) / 2, low, high)))
    assert bool(rows(out, "range_touches")) is touches


@pytest.mark.parametrize("value, expected", [(0.0, True), (0.000001, False)])
def test_zero_limit_requires_zero_figure(value, expected):
    goal = C.Goal(C.CAPEX, (replace(M.GOAL.targets[0], limit=0.0),))
    assert (
        bool(
            rows(
                read(
                    one(M.index(value, value, value, draws=None, proof="exact"), goal)
                ),
                "near_limit",
            )
        )
        is expected
    )


@pytest.mark.parametrize(
    "value, expected", [(0.839, True), (0.841, False), (0.799, False)]
)
def test_minimum_target_has_the_opposite_direction(value, expected):
    target = C.Target(
        "share_delivered",
        C.EXPORT,
        C.AT_LEAST,
        0.8,
        "share",
        M.ASSUMED,
        share_of=C.OF_CONTRACT,
    )
    goal = C.Goal(C.CAPEX, (target,))
    figure = M.index(
        value, value, value, draws=None, proof="exact", **M.SHARE_OF_CONTRACT
    )
    assert bool(rows(read(one(figure, goal)), "near_limit")) is expected


@pytest.mark.parametrize(
    "cause, good_only, expected",
    [(C.ONE_ALONE, (), True), (None, (M.OIL,), True), (None, (), False)],
)
def test_assumptions_name_the_relevant_machines(cause, good_only, expected):
    name = "<b>gas</b>"
    gas = C.Machine(name, "Generator")
    assumed = M.ranged((gas, M.OIL), cause, ((gas,),) if cause else (), good_only)
    r = one(M.index(*M.HIT, assumed_range=assumed))
    found = rows(read(r), "assumed_decides")
    assert bool(found) is expected
    if expected:
        named, other = (name, M.OIL.name) if cause else (M.OIL.name, name)
        assert named in found[0]["to_settle"] and other not in found[0]["to_settle"]
        assert any(found[0]["text"] in line for line in X.texts(X.answer(r)["why"]))


@pytest.mark.parametrize("name", ["Gen. West", "<b>Gen. West</b>"])
@pytest.mark.parametrize("cause", [C.ONE_ALONE, C.NO_BAD_CASE])
def test_assumption_sentence_keeps_punctuation_and_markup_in_names(name, cause):
    machine = C.Machine(name, "Generator")
    assumed = M.ranged((machine, M.OIL), cause, ((machine,),))
    r = one(M.index(*M.HIT, assumed_range=assumed))
    (doubt,) = rows(read(r), "assumed_decides")
    assert name in doubt["text"] and name in doubt["to_settle"]
    assert any(doubt["text"] in text for text in X.texts(X.answer(r)["why"]))


def test_grid_nearest_limit_and_open_wording():
    found = read(P._grid_checks())
    grid = [x for x in rows(found, "near_limit") if "check" in x["where"]]
    assert [(x["where"]["check"], x["figures"][1]["value"]) for x in grid] == [
        ("Voltage in normal operation", 0.95),
        ("Reactive power at the grid connection", 0.95),
    ]
    missing = X.texts(X.answer(P._grid_checks())["missing"])
    assert len(rows(found, "check_open")) == 2
    assert all(
        any(row["text"] in text for text in missing)
        for row in rows(found, "check_open")
    )


@pytest.mark.parametrize(
    "price, fits, expected",
    [
        (105.0, True, True),
        (105.1, True, False),
        (105.0, False, False),
        (100.0, True, True),
    ],
)
def test_close_second_includes_five_percent_and_requires_goal(price, fits, expected):
    offer = (
        M.candidate("g", capex_eur=100.0),
        M.candidate("b", capex_eur=price, max_units=1),
    )
    prices = C._prices(offer)
    sets = tuple(
        M.row(
            u,
            M.index(*(M.MISS if not u.counts or (u == M.B and not fits) else M.HIT)),
            capex=C._capex(u, prices),
        )
        for u in M.SETS
    )
    sets = tuple(sorted(sets, key=lambda row: C.capex_key(row.units, prices)))
    chosen = next(j for j, row in enumerate(sets) if row.fits() is True)
    r = M.result(sets, chosen=chosen, candidates=offer)
    found = rows(read(r), "close_second")
    assert bool(found) is expected
    if expected:
        assert [x["value"] for x in found[0]["figures"]] == [100.0, price]


def test_omissions_prices_time_and_open_checks_come_from_statements():
    r = P._no_price()
    found = read(r)
    assert [x["text"] for x in rows(found, "not_counted")] == [M.NO_LOAD_FLOW.text]
    assert "no price yet" in rows(found, "price_missing")[0]["text"]
    assert rows(found, "short_time")[0]["figures"][0]["value"] == 168
    assert any(
        rows(found, "short_time")[0]["text"] in text
        for text in X.texts(X.answer(r)["missing"])
    )
    assert not rows(found, "check_open")
    ordinary = read(M.result(time=C.TimeBasis(168, True, (), True, "Fixed inputs")))
    assert not rows(ordinary, "price_missing") and not rows(ordinary, "short_time")


def test_missing_unknown_and_no_goal_are_distinct_from_a_negative_finding():
    result = one(M.not_judged())
    out = read(result)
    for kind in ("assumed_decides", "range_touches", "near_limit", "close_second"):
        assert count(out, kind) is None
    assert not rows(out, "close_second")
    no_goal = read(one(M.index(*M.MISS), C.Goal(C.CAPEX)))
    assert count(no_goal, "assumed_decides") == count(no_goal, "close_second") == 0
    missed = read(M.result(M.rows(*[M.MISS] * 6), C.UNREACHABLE, 0))
    assert count(missed, "close_second") == 0


def test_an_empty_second_look_is_just_a_record_of_what_was_read():
    out = read(M.valid())
    assert out["doubts"] == []
    assert "right" not in json.dumps(out)


@pytest.mark.parametrize("template", sorted(X.T.BUILDERS))
def test_every_shipped_template_reads_without_solving(template, monkeypatch):
    read(X.example(template, monkeypatch))


def test_every_saved_page_example_reads(monkeypatch):
    told = P._told

    def read_first(result, *args, **kwargs):
        read(result)
        return told(result, *args, **kwargs)

    monkeypatch.setattr(P, "_told", read_first)
    P.examples(monkeypatch)


@pytest.mark.parametrize("value, expected", [(0.0, True), (0.000001, False)])
def test_zero_grid_limit_requires_zero_figure(value, expected):
    r = M.result()
    check = replace(r.compliance.checks[0], value=value, low_limit=0.0, unit="MW")
    r = replace(r, compliance=replace(r.compliance, checks=(check,)))
    assert bool(rows(read(r), "near_limit")) is expected


def test_custom_threshold_changes_both_margin_and_cost_not_the_source():
    r = one(M.index(2.86, 2.86, 2.86, draws=None, proof="exact"))
    assert count(read(r, near=0.04), "near_limit") is None
    check = replace(r.compliance.checks[0], value=0.9, high_limit=1.05, unit="pu")
    r = replace(r, compliance=replace(r.compliance, checks=(check,)))
    assert count(read(r, near=0.04), "near_limit") == 0
    assert count(read(r, near=0.06), "near_limit") == 1
    assert count(read(M.result(), near=0.39), "close_second") == 0
    assert count(read(M.result(), near=0.4), "close_second") == 1


def test_a_run_with_no_grid_checks_keeps_its_reason():
    r = M.result()
    c = C.Compliance(
        r.upgrade.answer.design,
        C.NOT_RUN,
        (),
        reason="no model",
        cause=C.MODEL_OUTDATED,
    )
    out = read(replace(r, compliance=c, steps=M.steps(compliance=C.NOT_RUN)))
    (check,) = rows(out, "check_open")
    assert check["figures"] == [{"statement": "no model"}]
    assert count(out, "near_limit") is None


def test_fresh_draws_supply_the_answer_even_when_the_chart_has_a_different_figure():
    fresh = M.row(M.G, M.index(2.86, 2.8, 2.9, draws=M.FRESH))
    up = M.upgrade(M.rows(*[X.MISS] * 2, *[X.HIT] * 4), C.PROVEN, 2, confirmed=fresh)
    assert [
        row["figures"][0]["value"] for row in rows(read(M.result(up=up)), "near_limit")
    ] == [2.86]


def test_held_back_figure_can_contribute_its_own_stored_omission():
    omission = C.LeftOut("unseen", "The feeder trips are outside the model.", C.WORSE)
    out = read(one(M.index(*M.HIT, held_back=(omission,))))
    assert [x["text"] for x in rows(out, "not_counted")] == [
        M.NO_LOAD_FLOW.text,
        omission.text,
    ]
