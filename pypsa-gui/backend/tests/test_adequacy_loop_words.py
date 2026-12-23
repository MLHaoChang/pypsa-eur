"""Every sentence the two reliability loops end with, on hand-made rows."""

from __future__ import annotations

import pytest

from services.adequacy import loop_words as W
from services.adequacy.coupling import unfinished, unsolved_end

YEAR = "hours_per_year"


def row(lever, value, lole=None, verdict="miss", low=None, **extra):
    mc = None
    if lole is not None:
        low = lole * 0.9 if low is None else low
        mc = {
            "lole_hours": lole,
            "lole_ci": [low, lole * 1.1],
            "goal": {"verdict": verdict},
        }
    return {
        lever.key: value,
        "solve_status": "ok" if mc else "warning",
        "condition": "optimal" if mc else "time_limit",
        "mc": mc,
        **extra,
    }


def test_a_margin_is_shown_with_the_digits_it_needs():
    assert [W.MARGIN.value(m) for m in (0.0, 0.0001, 0.0005, 0.15)] == [
        "0.0%",
        "0.01%",
        "0.1%",
        "15.0%",
    ]


def test_the_answer_is_called_the_loosest_only_when_nothing_looser_met():
    final = row(W.CAP, 50.0, 1.0, "pass")
    assert (
        W.answer_copy(W.CAP, final, [final, row(W.CAP, 100.0, 9.0)])
        == ", the loosest cap tried that meets the goal"
    )
    assert W.answer_copy(W.CAP, final, [final, row(W.CAP, 100.0, 1.0, "pass")]) == ""


@pytest.mark.parametrize(
    "bracket, rows, text",
    [
        (None, [], ""),
        ({"tight": None, "loose": None}, [], ""),
        ({"tight": 50.0, "loose": None}, [], " Caps looser than 50‱ were not tried."),
        (
            {"tight": 50.0, "loose": 51.0, "loose_outcome": "miss"},
            [row(W.CAP, 51.0, 9.0)],
            " The next looser cap tried, 51‱, misses the goal (9 h/yr).",
        ),
        (
            {"tight": 50.0, "loose": 100.0, "loose_outcome": "miss"},
            [row(W.CAP, 100.0, 9.0)],
            " The next looser cap tried, 100‱, misses the goal (9 h/yr). Caps between 50‱ and 100‱ were not all tried.",
        ),
        # Exactly the search's own tolerance apart: nothing is left to try.
        (
            {"tight": 1.0, "loose": 1.025, "loose_outcome": "miss"},
            [row(W.CAP, 1.025, 9.0)],
            " The next looser cap tried, 1.02‱, misses the goal (9 h/yr).",
        ),
        # The interval reaches the goal of 2, also when it only touches it.
        (
            {"tight": 50.0, "loose": 51.0, "loose_outcome": "miss"},
            [row(W.CAP, 51.0, 9.0, low=2.0)],
            " The next looser cap tried, 51‱, is not decided (2 to 9.9 h/yr).",
        ),
        (
            {"tight": 50.0, "loose": 51.0, "loose_outcome": "failed"},
            [],
            " The next looser cap, 51‱, gave no result, so a looser cap may also meet the goal.",
        ),
    ],
)
def test_what_lies_beyond_the_answer(bracket, rows, text):
    assert W.next_looser_copy(W.CAP, bracket, rows, 2.0, YEAR) == text


def test_the_next_looser_miss_is_neither_a_pass_nor_a_stricter_miss():
    """LOLE is not monotone: a stricter value may miss and a looser one pass."""
    rows = [
        row(W.CAP, 25.0, 7.0),
        row(W.CAP, 50.0, 1.0, "pass"),
        row(W.CAP, 50.0, 8.0),
        row(W.CAP, 60.0, 1.5, "pass"),
        row(W.CAP, 100.0, 9.0),
        row(W.CAP, 400.0, 11.0),
    ]
    text = W.next_looser_copy(
        W.CAP, {"tight": 50.0, "loose": 100.0, "loose_outcome": "miss"}, rows, 2.0, YEAR
    )
    assert text.startswith(
        " The next looser cap tried, 100‱, misses the goal (9 h/yr)."
    )


@pytest.mark.parametrize(
    "lever, bracket, text",
    [
        (W.CAP, None, ""),
        (W.CAP, {"tight": None, "loose": None}, ""),
        (
            W.CAP,
            {"tight": 25.0, "loose": 50.0},
            " Caps between 25‱ and 50‱ were not all tried.",
        ),
        (
            W.CAP,
            {"tight": None, "loose": 50.0},
            " Caps tighter than 50‱ were not all tried.",
        ),
        (
            W.CAP,
            {"tight": 25.0, "loose": None},
            " Caps looser than 25‱ were not all tried.",
        ),
        (
            W.MARGIN,
            {"tight": 0.4, "loose": 0.2},
            " Margins between 20.0% and 40.0% were not all tried.",
        ),
        (
            W.MARGIN,
            {"tight": None, "loose": 0.2},
            " Margins higher than 20.0% were not all tried.",
        ),
        (
            W.MARGIN,
            {"tight": 0.4, "loose": None},
            " Margins lower than 40.0% were not all tried.",
        ),
    ],
)
def test_what_a_spent_budget_left_open(lever, bracket, text):
    assert W.untried_copy(lever, bracket) == text


def test_what_an_unreachable_goal_rests_on():
    def proof(name, rows=(), own=None, lever=W.CAP, bracket=None):
        return W.proof_copy(lever, name, bracket, list(rows), YEAR, own=own)

    assert proof("none_feasible").startswith(
        "No feasible plan exists even without an energy cap."
    )
    assert "at your own energy cap, 25‱." in proof("none_feasible", own=25.0)
    assert "at a reserve margin of 0.01%, the smallest this search tries." in proof(
        "none_feasible", [row(W.MARGIN, 0.0001)], lever=W.MARGIN
    )
    assert proof("bracket_closed", bracket={"tight": 25.0, "loose": 25.5}) == (
        "At a cap of 25.5‱ the plan misses the goal, and at 25‱ no feasible plan exists. "
        "No cap between them is left to try. "
    )
    assert proof(None) == proof("undecided") == ""

    solved = [row(W.CAP, 100.0, 9.0), row(W.CAP, 0.01, 5.0)]
    text = proof("tightest_missed", solved)
    assert text == (
        "The tightest cap this search allows, 0.01‱, was solved and misses the goal: "
        "its plan has an expected shortfall of 5 h/yr. "
    )
    assert (
        proof("tightest_missed", [*solved, row(W.CAP, 50.0)])
        == text + "The solve at 50‱ did not finish. "
    )
    assert (
        proof("tightest_missed", [*solved, row(W.CAP, 50.0), row(W.CAP, 20.0)])
        == text + "The solves at 50‱, 20‱ did not finish. "
    )


@pytest.mark.parametrize(
    "kwargs, text",
    [
        (
            {"restore": "base"},
            " The study ran on a copy, so your network is unchanged.",
        ),
        (
            {"restore": "final"},
            " No setting was changed. Your network was re-solved and holds that plan.",
        ),
        (
            {"restore": "final", "word": W.FINAL_WITHHELD, "base_restored": False},
            " No setting was changed. Your network was edited during the run, so it was not re-solved.",
        ),
        (
            {"restore": "final", "base_restored": False},
            " No setting was changed. The final re-solve failed, so your network does not hold that plan yet. "
            "Re-solve to hold it.",
        ),
    ],
)
def test_how_the_network_was_left_when_the_users_own_setting_is_the_answer(
    kwargs, text
):
    final = row(W.CAP, 25.0, 1.0, "pass")
    given = {"word": None, "base_restored": True, **kwargs}
    assert W.own_setting_copy(W.CAP, final, 2.0, YEAR, own=25.0, **given) == (
        "Your own energy cap, 25‱, already meets the goal of 2 h/yr (expected shortfall 1 h/yr). "
        "Your cap of 25‱ stays in the settings. The plan was not checked for a cheaper one."
        + text
    )
    assert W.own_setting_copy(W.CAP, final, 2.0, YEAR, own=None, **given) == (
        "No energy cap is needed: the plan without one already meets the goal of 2 h/yr "
        "(expected shortfall 1 h/yr). Your settings are unchanged."
        + text.replace(" No setting was changed.", "")
    )
    assert (
        "Your settings are unchanged. The plan was not checked for a cheaper one."
        in W.own_setting_copy(
            W.CAP, final, 2.0, YEAR, own=None, other_standard=True, **given
        )
    )


def test_the_undecided_plan_that_is_named_is_the_one_whose_range_reaches_the_goal():
    clear = row(W.CAP, 0.01, 4.0, low=3.6)
    said = W.undecided_copy(W.CAP, [row(W.CAP, 100.0, 3.2, low=2.7), clear], 3.0, YEAR)
    assert said.startswith(
        "No plan was found that meets the goal, but the plan at a cap of 100‱ is not decided: "
        "its expected shortfall is 3.2 h/yr, over the goal of 3 h/yr, but its range (2.7 to "
    )
    said = W.undecided_copy(W.CAP, [row(W.CAP, 1e4, 3.2, low=2.7), clear], 3.0, YEAR)
    assert "but the plan without a cap is not decided" in said
    rows = [row(W.MARGIN, 0.1, 3.2, low=2.7), row(W.MARGIN, 2.0, 4.0, low=3.6)]
    said = W.undecided_copy(W.MARGIN, rows, 3.0, YEAR)
    assert "but the plan at a margin of 10.0% is not decided" in said
    rows[0]["lever_value"] = 0.0
    said = W.undecided_copy(W.MARGIN, rows, 3.0, YEAR)
    assert "but the plan without a margin is not decided" in said


@pytest.mark.parametrize(
    "cap, text",
    [
        (59.4603557501, "59.46"),
        (80.0, "80"),
        (1.125, "1.13"),
        (0.99, "0.99"),
        (0.999, "1"),
        (0.034728149, "0.035"),
        (0.01, "0.01"),
    ],
)
def test_a_sentence_shows_a_cap_with_the_tables_digits(cap, text):
    assert W.CAP.value(cap) == f"{text}‱"


def test_two_caps_the_tables_digits_make_one_are_told_apart():
    bracket = {"tight": 0.0101, "loose": 0.0104, "loose_outcome": "miss"}
    rows = [row(W.CAP, 0.0104, 9.0)]
    assert W.next_looser_copy(W.CAP, bracket, rows, 2.0, YEAR) == (
        " The next looser cap tried, 0.0104‱, misses the goal (9 h/yr)."
        " Caps between 0.0101‱ and 0.0104‱ were not all tried."
    )
    assert W.proof_copy(
        W.CAP, "bracket_closed", bracket, rows, YEAR, own=None
    ).startswith("At a cap of 0.0104‱ the plan misses the goal, and at 0.0101‱ no ")


def test_of_several_undecided_plans_the_closest_to_the_goal_is_named():
    rows = [
        row(W.CAP, 100.0, 3.6, low=2.9),
        row(W.CAP, 50.0, 3.2, low=2.7),
        row(W.CAP, 25.0, 3.4, low=2.8),
        row(W.CAP, 10.0, 3.1, low=3.05),
    ]
    said = W.undecided_copy(W.CAP, rows, 3.0, YEAR)
    assert "but the plan at a cap of 50‱ is not decided" in said


def test_the_plan_without_a_cap_is_not_called_a_cap():
    bracket = {"tight": 50.0, "loose": 1e4, "loose_outcome": "miss"}
    rows = [row(W.CAP, 1e4, 9.0)]
    assert W.next_looser_copy(W.CAP, bracket, rows, 2.0, YEAR) == (
        " The plan without a cap misses the goal (9 h/yr). Caps looser than 50‱ were not all tried."
    )
    assert (
        W.untried_copy(W.CAP, {"tight": None, "loose": 1e4})
        == " Not all caps were tried."
    )
    said = W.proof_copy(W.CAP, "bracket_closed", bracket, rows, YEAR, own=None)
    assert said.startswith("Without a cap the plan misses the goal, and at 50‱ no ")


def _solve(status, condition, **extra):
    return {"solve_status": status, "condition": condition, **extra}


def test_which_solves_did_not_finish():
    """An infeasible value finished, an optimal one too; a value solved again
    without presolve counts by its second row, and a later value does not
    answer for an earlier one."""
    optimal, stopped = _solve("ok", "optimal"), _solve("warning", "time_limit")
    infeasible = _solve("warning", "infeasible")
    unclear = _solve("warning", "infeasible_or_unbounded")
    again = {**optimal, "presolve_off": True}
    assert unfinished([optimal, stopped, infeasible]) == [stopped]
    assert unfinished([unclear, again]) == []
    assert unfinished([stopped, optimal]) == [stopped]


@pytest.mark.parametrize(
    "rows, proof, end",
    [
        ([_solve("ok", "optimal")], None, None),
        ([_solve("ok", "optimal")], "undecided", "not_decided"),
        ([_solve("warning", "time_limit")], None, "no_result"),
        (
            [_solve("ok", "optimal"), _solve("warning", "time_limit")],
            None,
            "not_decided",
        ),
        ([_solve("ok", "optimal"), *[_solve("warning", "time_limit")] * 2], None, None),
    ],
)
def test_why_a_search_ended_without_an_answer(rows, proof, end):
    assert unsolved_end(rows, 3, proof) == end
