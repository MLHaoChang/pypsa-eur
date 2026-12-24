"""E1-39: every solve with whole-number decisions is solved a second time without presolve and compared."""

import types

import highspy
import numpy as np
import pytest
from linopy import solvers

from gridspine import second_solve as two

INF = float("inf")
PLAN = two.Answer


def _model(sense=1, need=3.0, whole=True) -> highspy.Highs:
    """Sets of 2 at a cost of 10 each and purchases at 7 a unit cover ``need``."""
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.addVars(2, [0.0, 0.0], [5.0, 100.0])
    h.changeColCost(0, 10.0 * sense)
    h.changeColCost(1, 7.0 * sense)
    if whole:
        h.changeColIntegrality(0, highspy.HighsVarType.kInteger)
    h.addRow(need, INF, 2, np.array([0, 1]), np.array([2.0, 1.0]))
    if sense < 0:
        h.changeObjectiveSense(highspy.ObjSense.kMaximize)
    return h


@pytest.mark.parametrize(
    "first, second, found",
    [
        # Two costs within the allowed gap are none: neither plan is below the other's bound.
        (PLAN(970.0, 960.0), PLAN(965.0, 950.0), None),
        (PLAN(970.0, 970.0), PLAN(970.0, 970.0), None),
        (PLAN(970.0, 970.0), PLAN(969.9999999, 969.0), None),
        (PLAN(970.0, 970.0), PLAN(650.0, 650.0), "second_cheaper"),
        (PLAN(970.0, 900.0), PLAN(980.0, 975.0), "first_cheaper"),
        # The bound counts also where the second solve found no plan in its time.
        (PLAN(970.0, 900.0), PLAN(None, 975.0), "first_cheaper"),
        (PLAN(970.0, 970.0), PLAN(None, -INF), None),
        (PLAN(none=True), PLAN(970.0, 970.0), "first_none"),
        (PLAN(970.0, 970.0), PLAN(none=True), "second_none"),
        (PLAN(none=True), PLAN(none=True), None),
        (PLAN(none=True), PLAN(None, -INF), None),
    ],
)
def test_what_contradicts_and_what_does_not(first, second, found):
    assert two.contradiction(first, second, two.tolerance(first, second)) == found
    turned = {"second_cheaper": "first_cheaper", "first_cheaper": "second_cheaper"}
    turned |= {"first_none": "second_none", "second_none": "first_none"}
    back = two.contradiction(second, first, two.tolerance(first, second))
    assert back == turned.get(found)


@pytest.mark.parametrize("sense", [1, -1])
def test_two_solves_that_agree(sense):
    h = _model(sense)
    h.run()
    check = two.check(h)
    assert check.finished and check.first.cost == pytest.approx(17.0)
    assert check.second.cost == pytest.approx(17.0)
    # The first solve is left as it was: linopy reads its answer afterwards.
    assert h.getOptionValue("presolve")[1] == "choose"
    assert h.getSolution().col_value == pytest.approx([1.0, 1.0])


def test_a_false_no_plan_exists_is_found():
    h = _model()
    h.run()
    with pytest.raises(two.SolvesContradict, match="says that no plan exists") as e:
        two.check(h, first=two.Answer(none=True))
    assert "17" in str(e.value)


def test_no_plan_exists_twice_is_no_contradiction():
    h = _model(need=1000.0)
    h.run()
    check = two.check(h)
    assert check.first.none and check.second.none and check.finished


@pytest.mark.parametrize("sense", [1, -1])
def test_a_plan_that_costs_more_than_it_has_to_is_found(sense):
    h = _model(sense)
    h.run()
    with pytest.raises(two.SolvesContradict) as e:
        two.check(h, first=two.Answer(21.0, 21.0))
    said = str(e.value)
    # All three figures, and what to do next.
    assert "21" in said and said.count("17") == 4
    assert "Third solve" in said and "What you can do" in said
    assert "proven" not in said and "HiGHS project" not in said


def test_a_plan_that_breaks_a_row_is_found():
    h = _model()
    h.run()
    assert two.broken_row(h, [1.0, 1.0]) is None
    assert two.broken_row(h, [1.0, 0.5]) == 0.5
    assert two.broken_row(h, [0.5, 2.0]) == 0.5  # not a whole number
    assert two.broken_row(h, [6.0, 0.0]) == 1.0  # above its largest size
    with pytest.raises(two.SolvesContradict, match="breaks a limit of the model"):
        two.check(h, plan=[1.0, 0.5])


def test_the_second_solve_gets_the_time_the_first_left(monkeypatch):
    h = _model()
    h.setOptionValue("time_limit", 10.0)
    h.run()
    seen = []

    def run(other):
        seen.append(other.getOptionValue("time_limit")[1])
        other.run()

    monkeypatch.setattr(two, "_run", run)
    monkeypatch.setattr(two, "_time_of", lambda _h: 4.0)
    two.check(h)
    assert seen == [6.0]
    monkeypatch.setattr(two, "_time_of", lambda _h: 10.0)
    check = two.check(h)
    assert not check.finished and len(seen) == 1
    # Without a limit of the user's: a day in all.
    h.setOptionValue("time_limit", INF)
    monkeypatch.setattr(two, "_time_of", lambda _h: 400.0)
    two.check(h)
    assert seen[-1] == 86_000.0


def test_a_second_solve_out_of_time_still_gives_its_bound(monkeypatch):
    h = _model()
    h.run()
    monkeypatch.setattr(two, "_run", lambda _other: None)
    monkeypatch.setattr(
        two, "_answer", lambda _h: two.Answer(None, 20.0, finished=False)
    )
    with pytest.raises(two.SolvesContradict):
        two.check(h, first=two.Answer(17.0, 10.0))
    monkeypatch.setattr(
        two, "_answer", lambda _h: two.Answer(None, 12.0, finished=False)
    )
    assert not two.check(h, first=two.Answer(17.0, 10.0)).finished


def test_the_check_belongs_to_every_solve_with_whole_numbers(monkeypatch):
    two.install()
    wrapped = solvers.Highs._solve
    two.install()
    assert solvers.Highs._solve is wrapped

    ran = []
    plain = two._run
    monkeypatch.setattr(two, "_run", lambda h: (ran.append(h), plain(h)))
    bare = types.SimpleNamespace(
        model=None, _vlabels=np.arange(2), _clabels=np.arange(1), _n_vars=2, _n_cons=1,
        safe_get_solution=lambda status, func: func(),
        _make_result=lambda status, solution, **_k: solution.objective,
    )  # fmt: skip
    with two.collected() as checks:
        assert wrapped(bare, _model(), io_api="direct", sense="min") == pytest.approx(
            17.0
        )
        assert len(ran) == 1 and [c.finished for c in checks] == [True]
        wrapped(bare, _model(whole=False), io_api="direct", sense="min")
        assert len(ran) == 1 and len(checks) == 1
    assert two.said(checks) == (
        "A second solve without presolve found no contradiction to this plan."
    )
    assert "did not finish" in two.said([two.Check(checks[0].first, None, False)])
    assert two.said([]) is None
