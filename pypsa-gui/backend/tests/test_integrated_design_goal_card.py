# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The card on which the user approves an edit of the goal by the assistant shows every value that changes."""

import copy

import pytest
from harness import edit_card
from services.integrated_design import goal_card
from services.pypsa_service import PyPSAService

from tests.test_edit_card import grid  # noqa: F401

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
        ({"off": True}, "counts", True, False),
        ({"confirmed": True}, "confirmed", None, True),
        ({"make_up_days": 7.0}, "make_up_days", 30.0, 7.0),
        ({"make_up_confirmed": True}, "make_up_confirmed", None, True),
        ({"share_of": "no_failures"}, "share_of", "contract", "no_failures"),
        ({"source": {"kind": "library", "text": "x" * 199 + "y"}}, "source", "library: a contract", "library: " + "x" * 199 + "y"),
        ({"make_up_source": LIBRARY}, "make_up_source", None, "library: a contract"),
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
        "minimise": "capex", "targets": 2, "lole/all_load//any.counts": True,
        "lole/heat//any.counts": True, "lole/heat//any.limit": 3.0,
    }  # fmt: skip
    assert {r["old"] for r in rows.values()} == {None}
    assert rows["lole/heat//any.limit"]["unit"] == "h a year"
    store({"minimise": "capex", "targets": [HOURS, heat]})
    rows = rows_of(card({"minimise": "capex", "targets": [HOURS]}))
    assert {k: (r["old"], r["new"]) for k, r in rows.items()} == {
        "targets": (2, 1), "lole/heat//any.counts": (True, None), "lole/heat//any.limit": (3.0, None),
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
    assert rows[at]["new"] == "library: a contract"
    store(new)
    assert edit_card._solver_readback(args, rows) == [r["new"] for r in rows]
    other = copy.deepcopy(new)
    other["targets"][0]["source"]["text"] = "a contract"
    # Stored is not what was asked, though it looks the same: not verified.
    args = {"partial": {"design_goal": other}}
    assert edit_card._solver_readback(args, rows)[at] != rows[at]["new"]


def test_two_products_with_names_cut_to_the_same_one_are_told_apart():
    long = [share("p" * 150 + x) for x in "ab"]
    cells = goal_card.cells({"minimise": "capex", "targets": long})
    limits = [c.label for k, c in cells.items() if k.endswith(".limit")]
    assert len(set(limits)) == 2 and limits[1].replace(" (2)", "") == limits[0]


def test_a_missed_amount_has_the_unit_it_was_set_in():
    missing = {"index": "not_delivered", "subject": "product", "product": "h2", "limit": 5.0, "unit": "t/yr"}  # fmt: skip
    cells = goal_card.cells({"minimise": "capex", "targets": [missing, {**missing, "subject": "export", "product": None, "unit": "MWh/yr"}]})  # fmt: skip
    assert [c.unit for k, c in cells.items() if k.endswith(".limit")] == ["t a year", "MWh a year"]  # fmt: skip
