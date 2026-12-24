# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The card on which the user approves an edit of the goal by the assistant shows every value that changes."""

import copy
import json
from pathlib import Path

import pytest
from harness import edit_card
from services import chat_tools
from services.integrated_design import contracts as C
from services.integrated_design import goal_card
from services.pypsa_service import PyPSAService

from tests.test_edit_card import grid  # noqa: F401

EXAMPLE = Path(__file__).parents[2] / "frontend/src/pages/hubDesign/__fixtures__/integratedGoalCard.json"  # fmt: skip
LIBRARY = {"kind": "library", "text": "a contract"}


def share(product, **more):
    return {"index": "share_delivered", "subject": "product", "product": product, "share_of": "contract", "limit": 0.99, **more}  # fmt: skip


HOURS = {"index": "lole", "subject": "all_load"}
MANY = {"minimise": "capex", "targets": [HOURS, *(share(f"p{i}", source=LIBRARY, make_up_days=30.0) for i in range(20))]}  # fmt: skip


def card(goal):
    return edit_card.preview("update_solver_config", {"partial": {"design_goal": goal}})


def store(goal):
    PyPSAService.get_active_context().solver_state["solver_config"].design_goal = goal


def rows_of(shown):
    return {r["field"].removeprefix("design_goal."): r for r in shown["rows"]}


def test_a_change_late_in_the_list_is_on_the_card(grid):  # noqa: F811
    store(MANY)
    new = copy.deepcopy(MANY)
    new["targets"][-1]["limit"] = 0.5
    (row,) = card(new)["rows"]
    assert row["field"] == "design_goal.share_delivered/product/p19/any.limit"
    assert row["label"] == "Integrated design goal · p19 delivered · at least"
    assert row["display"] == {"old": 99.0, "new": 50.0, "unit": "% of the contract"}


@pytest.mark.parametrize(
    "change, field, old, new",
    [
        ({"off": True}, "counts", "yes", "no"),
        ({"confirmed": True}, "confirmed", None, "yes"),
        ({"make_up_days": 7.0}, "make_up_days", 30.0, 7.0),
        ({"make_up_confirmed": True}, "make_up_confirmed", None, "yes"),
        ({"share_of": "no_failures"}, "share_of", "of the contract", "of the failure-free amount"),
        ({"source": {"kind": "library", "text": "x" * 199 + "y"}}, "source", "from the library: a contract", "from the library: " + "x" * 199 + "y"),
        ({"make_up_source": LIBRARY}, "make_up_source", None, "from the library: a contract"),
    ],
)  # fmt: skip
def test_every_value_of_a_target_has_a_row(grid, change, field, old, new):  # noqa: F811
    store(MANY)
    goal = copy.deepcopy(MANY)
    goal["targets"][-1].update(change)
    (row,) = card(goal)["rows"]
    assert (row["field"].rsplit(".", 1)[1], row["old"], row["new"]) == (field, old, new)
    assert row["unit"] == ("days" if field == "make_up_days" else "")


def test_a_first_goal_a_removed_target_and_no_goal(grid):  # noqa: F811
    heat = {"index": "lole", "subject": "heat", "limit": 3.0}
    rows = rows_of(card({"minimise": "capex", "targets": [HOURS, heat]}))
    assert {k: r["new"] for k, r in rows.items()} == {
        "minimise": "Investment", "targets": 2, "lole/all_load//any.counts": "yes",
        "lole/heat//any.counts": "yes", "lole/heat//any.limit": 3.0,
    }  # fmt: skip
    assert {r["old"] for r in rows.values()} == {None}
    assert rows["lole/heat//any.limit"]["unit"] == "h a year"
    store({"minimise": "capex", "targets": [HOURS, heat]})
    rows = rows_of(card({"minimise": "capex", "targets": [HOURS]}))
    assert {k: (r["old"], r["new"]) for k, r in rows.items()} == {
        "targets": (2, 1), "lole/heat//any.counts": ("yes", None), "lole/heat//any.limit": (3.0, None),
    }  # fmt: skip
    # An empty list asks for nothing; without a list the limits of the project count.
    store({"minimise": "capex"})
    (row,) = card({"minimise": "capex", "targets": []})["rows"]
    assert (row["field"], row["old"], row["new"]) == ("design_goal.targets", None, 0)
    assert rows_of(card(None))["minimise"]["new"] is None


def test_what_is_stored_is_read_back_value_by_value(grid):  # noqa: F811
    store(MANY)
    new = copy.deepcopy(MANY)
    new["targets"][-1].update(limit=0.5, source={"kind": "library", "text": "x" * 200})
    before = card(new)["rows"]
    args = {"partial": {"design_goal": new}}
    assert edit_card._solver_readback(args, before) == [r["old"] for r in before]
    store(new)
    assert edit_card._solver_readback(args, before) == [r["new"] for r in before]


def test_a_text_is_shown_without_marks_and_compared_as_it_is_stored(grid):  # noqa: F811
    new = {"minimise": "capex", "targets": [share("h2", source={"kind": "library", "text": "a\n\u202econtract"})]}  # fmt: skip
    args, rows = {"partial": {"design_goal": new}}, card(new)["rows"]
    at = [r["field"].endswith(".source") for r in rows].index(True)
    assert rows[at]["new"] == "from the library: a contract"
    store(new)
    assert edit_card._solver_readback(args, rows) == [r["new"] for r in rows]
    other = copy.deepcopy(new)
    other["targets"][0]["source"]["text"] = "a contract"
    # Stored is not what was asked, though it looks the same: not verified.
    args = {"partial": {"design_goal": other}}
    assert edit_card._solver_readback(args, rows)[at] != rows[at]["new"]


NULLS = {**HOURS, "limit": None, "source": None, "duration": None}


@pytest.mark.parametrize("goal", [None, {}, {"targets": None}, {"targets": [HOURS]}, {"targets": [NULLS, share("h2")]}], ids=str)  # fmt: skip
def test_a_goal_that_leaves_something_out_is_read_back(grid, goal):  # noqa: F811
    store({"minimise": "lifetime_cost"})
    args, rows = {"partial": {"design_goal": goal}}, card(goal)["rows"]
    assert rows
    chat_tools.update_solver_config(**args)
    assert edit_card._solver_readback(args, rows) == [r["new"] for r in rows]


def test_two_products_with_names_cut_to_the_same_one_are_told_apart():
    long = [share("p" * 150 + x) for x in "ab"]
    cells = goal_card.cells({"minimise": "capex", "targets": long})
    limits = [c.label for k, c in cells.items() if k.endswith(".limit")]
    assert len(set(limits)) == 2 and limits[1].replace(" (2)", "") == limits[0]


def test_the_card_has_the_words_of_the_page(grid):  # noqa: F811
    """No stored key and no True: the user approves what stands here."""
    store({"minimise": "lifetime_cost"})
    missing = {"index": "not_delivered", "subject": "product", "product": "h2", "limit": 5.0, "unit": "t/yr"}  # fmt: skip
    for kind in C.PROVENANCES:
        source = {"kind": kind, "text": "a: b"}
        goal = {"minimise": "capex", "targets": [share("h2", source=source, make_up_source=source, make_up_days=3.0, confirmed=False), missing]}  # fmt: skip
        rows = rows_of(card(goal))
        said = [r[k] for r in rows.values() for k in ("old", "new")]
        assert not [x for x in said if isinstance(x, bool) or "_" in str(x)]
        assert rows["share_delivered/product/h2/any.source"]["new"].endswith(": a: b")
        assert rows["not_delivered/product/h2/any.unit"]["new"] == "t a year"
    assert (rows["minimise"]["old"], rows["minimise"]["new"]) == ("Lifetime cost", "Investment")  # fmt: skip


def example():
    """The card of a tightened target and a source of its own, for the picture of the frontend."""
    old = {"minimise": "capex", "targets": [HOURS, share("Hydrogen")]}
    new = copy.deepcopy(old)
    new["targets"][0]["confirmed"] = True
    new["targets"][1].update(limit=0.995, source=LIBRARY, make_up_days=14.0)
    store(old)
    shown = json.loads(json.dumps(card(new)))
    return {k: x for k, x in shown.items() if k not in ("project", "digest")}


def test_the_picture_of_the_card_is_what_the_backend_says(grid):  # noqa: F811
    assert json.loads(EXAMPLE.read_text(encoding="utf-8")) == example()


def test_a_missed_amount_has_the_unit_it_was_set_in():
    missing = {"index": "not_delivered", "subject": "product", "product": "h2", "limit": 5.0, "unit": "t/yr"}  # fmt: skip
    cells = goal_card.cells({"minimise": "capex", "targets": [missing, {**missing, "subject": "export", "product": None, "unit": "MWh/yr"}]})  # fmt: skip
    assert [c.unit for k, c in cells.items() if k.endswith(".limit")] == ["t a year", "MWh a year"]  # fmt: skip
