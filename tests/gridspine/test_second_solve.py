"""E1-39: every solve with whole-number decisions is solved a second time without presolve and compared."""

import types

import highspy
import linopy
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
        # A model that costs next to nothing: a hundredth is no finding, more is.
        (PLAN(0.004, 0.004), PLAN(0.0, 0.0), None),
        (PLAN(0.5, 0.5), PLAN(0.0, 0.0), "second_cheaper"),
        (PLAN(2e6, 2e6), PLAN(2e6 - 1.0, 2e6 - 1.0), None),
        (PLAN(2e6, 2e6), PLAN(2e6 - 3.0, 2e6 - 3.0), "second_cheaper"),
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


def test_the_second_solve_leaves_out_the_step_that_ignores_the_time_limit():
    """
    The search for symmetries without presolve: more than 9 minutes at a limit of 1 second, for a year with 4 slow
    modules.
    """
    h = _switch()
    h.run()
    assert two._solved(h, 1.0, None).getOptionValue("mip_detect_symmetry")[1] is False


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
    late = two.Answer(None, 12.0, finished=False)
    assert "did not finish" in two.said([two.Check(checks[0].first, late, False)])
    assert two.said([]) is None


def _switch(size=1e6) -> highspy.Highs:
    """A set that costs 100 to switch on gives 1 of a need of 1, else bought at 200: a switch at 0.000001 lets it all through."""
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.addVars(3, [0.0] * 3, [1.0, size, INF])
    h.changeColIntegrality(0, highspy.HighsVarType.kInteger)
    h.changeColCost(0, 100.0)
    h.changeColCost(2, 200.0)
    h.addRow(1.0, INF, 2, np.array([1, 2]), np.array([1.0, 1.0]))
    h.addRow(0.0, INF, 2, np.array([0, 1]), np.array([size, -1.0]))
    return h


def test_a_plan_is_cleaned_before_it_speaks_against_the_other():
    h = _switch()
    h.run()
    # As the solver may give it: "on" at 0.000001, so it costs next to nothing. With the switch at 0 it buys.
    leaking = [1e-6, 1.0, 0.0]
    assert two.broken_row(h, leaking) is None
    assert two.cleaned(h, leaking, 1e-4, 10.0) == pytest.approx(200.0)
    assert two.cleaned(h, [1.0, 1.0, 0.0], 100.0, 10.0) == pytest.approx(100.0)
    # Without the purchase nothing is left of it.
    h.changeColBounds(2, 0.0, 0.0)
    assert two.cleaned(h, leaking, 1e-4, 10.0) is None


def _second(monkeypatch, answer, plan):
    """The second solve gives ``answer`` with ``plan``."""
    other = types.SimpleNamespace(
        getSolution=lambda: types.SimpleNamespace(col_value=plan),
        getRunTime=lambda: 0.0,
    )
    monkeypatch.setattr(two, "_solved", lambda *_a, **_k: other)
    monkeypatch.setattr(two, "_answer", lambda _h: answer)


def test_a_leaking_plan_of_the_second_solve_is_no_contradiction(monkeypatch):
    h = _switch()
    h.run()
    _second(monkeypatch, two.Answer(1e-4, 1e-4), [1e-6, 1.0, 0.0])
    check = two.check(h, first=two.Answer(100.0, 100.0), plan=[1.0, 1.0, 0.0])
    assert check.second.cost == pytest.approx(200.0)
    # It was no plan at all: the first is kept, and nothing says that it was compared to the end.
    h.changeColBounds(2, 0.0, 0.0)
    check = two.check(h, first=two.Answer(100.0, 100.0), plan=[1.0, 1.0, 0.0])
    assert check.second.cost is None and not check.finished


def test_the_plan_to_be_kept_is_cleaned_too(monkeypatch):
    h = _switch()
    h.run()
    leaking, second = [1e-6, 1.0, 0.0], two.Answer(100.0, 100.0)
    _second(monkeypatch, second, [1.0, 1.0, 0.0])
    check = two.check(h, first=two.Answer(1e-4, 1e-4), plan=leaking)
    assert check.first.cost == pytest.approx(200.0)
    h.changeColBounds(2, 0.0, 0.0)
    with pytest.raises(two.SolvesContradict, match="With exact whole numbers"):
        two.check(h, first=two.Answer(1e-4, 1e-4), plan=leaking)


@pytest.mark.parametrize("cost", [17.0, None])
def test_a_second_solve_that_says_nothing_is_no_check(monkeypatch, cost):
    """It ended with an error, with "infeasible or unbounded", or without plan and bound."""
    h = _model()
    h.run()
    nothing = two.Answer(finished=False)
    monkeypatch.setattr(two, "_answer", lambda _h: nothing)
    first = two.Answer(cost, 17.0) if cost else two.Answer(none=True)
    check = two.check(h, first=first)
    assert not check.compared
    text = two.said([check])
    assert text.startswith("Not checked") and "no contradiction" not in text
    good = two.Check(first, two.Answer(17.0, 17.0), True)
    assert two.said([good, check]).startswith("Not checked (1 of 2 solves)")


def test_a_first_solve_out_of_time_still_gives_its_bound(monkeypatch):
    h = _model()
    h.run()
    with pytest.raises(two.SolvesContradict):
        two.check(h, first=two.Answer(None, 19.0, finished=False))


@pytest.mark.parametrize("sense", [1, -1])
def test_the_cheaper_of_two_plans_that_hold_is_kept(monkeypatch, sense):
    """At a gap of 30 % the first solve may stop at 21: within what is allowed, but the second one's 17 is better."""
    two.install()
    n = linopy.Model()
    sets = n.add_variables(0, 5, name="sets", integer=True)
    bought = n.add_variables(0, 100, name="bought")
    n.add_constraints(2 * sets + bought >= 3)
    n.add_objective(
        sense * (10 * sets + 7 * bought), sense="min" if sense > 0 else "max"
    )
    plain = two._answer
    answers = iter([lambda _h: two.Answer(21.0, 15.0), plain, plain])
    monkeypatch.setattr(two, "_answer", lambda h: next(answers)(h))
    taken = []
    keep = two._Kept.getSolution
    monkeypatch.setattr(
        two._Kept, "getSolution", lambda self: (taken.append(1), keep(self))[1]
    )
    with two.collected() as checks:
        assert n.solve(solver_name="highs", io_api="direct") == ("ok", "optimal")
    assert taken and checks[0].second_kept and checks[0].better is None
    assert n.objective.value == pytest.approx(17.0 * sense)
    assert float(sets.solution) == 1.0 and float(bought.solution) == 1.0
    assert n.solver_model.getInfo().mip_gap == pytest.approx(0.0)
    assert two.said(checks).endswith(
        "It found a cheaper plan within the allowed gap, which is the one kept here."
    )


def test_a_cheaper_plan_that_only_leaks_is_not_kept(monkeypatch):
    h = _switch()
    h.run()
    _second(monkeypatch, two.Answer(1e-4, 0.0), [1e-6, 1.0, 0.0])
    first = two.Answer(100.0, 0.0)
    check = two.check(h, first=first, plan=[1.0, 1.0, 0.0])
    assert check.better is None and not check.second_kept


@pytest.mark.parametrize(
    "first, second, finished, why",
    [
        ((100.0, 100.0), (100.0, 100.0), True, None),
        # Dearer than a plan the first pair had, which holds.
        ((120.0, 120.0), (120.0, 120.0), True, "contradicts the plan found before"),
        ((100.0, 100.0), (100.0, 90.0), False, "could not be compared to the end"),
        ((100.0, 100.0), None, False, "could not be compared to the end"),
    ],
)
def test_a_step_solved_again_counts_only_once_it_is_settled(
    first, second, finished, why
):
    """GK A: the new pair has to agree with itself and with the plan of the first pair, and has to finish."""

    def solve(**options):
        if not options:
            raise two.SolvesContradict("x", "A at 100, B at 90.", 100.0)
        assert options == {"presolve": "off"}
        two._collected.get().append(
            two.Check(
                two.Answer(*first),
                None if second is None else two.Answer(*second),
                finished,
            )
        )
        return "done"

    with two.collected() as checks:
        if why is None:
            assert two.settled(solve, "Step 3") == ("done", True)
        else:
            with pytest.raises(two.SolvesContradict) as stop:
                two.settled(solve, "Step 3")
            assert "Step 3" in str(stop.value) and why in str(stop.value)
            assert "A at 100, B at 90." in str(stop.value)
    assert len(checks) == 1


def test_a_step_without_a_contradiction_is_solved_once():
    assert two.settled(lambda: "done", "Step 3") == ("done", False)
