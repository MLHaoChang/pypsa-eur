# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which value the reliability loops try next, and what they may conclude.

The loops look for the loosest standard whose plan meets the target. These
tests drive `run_coupling_loop` against `World`, a small model of a network:
below one cap no plan exists, the sampled LOLE falls in steps as the cap
tightens, and above another cap the standard no longer binds. So the right
answer is known and every value the search tries can be judged against it.
"""

import math

import pytest

from services.adequacy.coupling import EPS_FLOOR_PERMYRIAD, run_coupling_loop


class World:
    """`lole` maps a cap to hours: the first `(limit, hours)` with
    `cap <= limit` applies. `solve_at` fails on the caps in `broken`."""

    def __init__(self, lole, *, wall=0.0, slack=math.inf, scale=1.0, broken=()):
        self.lole, self.wall, self.slack = lole, wall, slack
        self.scale, self.broken = scale, broken
        self.asked: list[float] = []

    def hours(self, eps: float) -> float:
        return next(hours for limit, hours in self.lole if eps <= limit)

    def solve_at(self, eps: float) -> dict:
        self.asked.append(eps)
        n = len(self.asked)
        if n in self.broken:
            return {"status": "warning", "condition": "time_limit"}
        if eps < self.wall:
            return {"status": "warning", "condition": "infeasible"}
        held = min(eps, self.slack)
        self.at = held
        return {
            "status": "ok",
            "condition": "optimal",
            "cost_eur": self.scale * (2000.0 - held),
            "ens_mwh": self.scale * held * 0.24,
            "cap_mwh": self.scale * eps * 0.24,
            "binding": "voll" if eps > self.slack else "system_cap",
            "same_plan_to": held,
        }

    def evaluate(self):
        hours = self.hours(self.at)
        return f"plan-{hours}", {
            "lole_hours": hours,
            "lole_ci": (hours * 0.99, hours * 1.01),
            "eue_mwh": hours,
            "eue_ci": (hours, hours),
            "by_period": {},
            "n_samples": 2000,
            "event_h": 1.0,
        }


def search(world, *, target=2.0, eps0=100.0, max_solves=8, **kw) -> dict:
    return run_coupling_loop(
        world.solve_at,
        world.evaluate,
        target_lole_h=target,
        eps0=eps0,
        max_solves=max_solves,
        **kw,
    )


STEP = [(60.0, 1.33), (math.inf, 4.04)]  # meets 2 h at a cap of 60 or less


# ── both sides of the answer ────────────────────────────────────────────────


def test_an_infeasible_step_is_the_other_end_of_the_search_not_its_end():
    """E8-06: 100 misses, the step to 25 has no plan, and 60 meets the target."""
    res = search(World(STEP, wall=40.0))
    assert res["status"] == "met"
    assert 55.0 < res["eps_star"] <= 60.0
    assert res["iterations"][1]["condition"] == "infeasible"


def test_the_answer_is_named_with_the_next_looser_value_that_missed():
    res = search(World(STEP, wall=40.0))
    bracket = res["bracket"]
    assert (bracket["tight"], bracket["tight_outcome"]) == (res["eps_star"], "met")
    assert bracket["loose_outcome"] == "miss" and bracket["loose"] > 60.0


def test_the_search_goes_on_looser_when_a_looser_cap_gives_the_same_plan():
    """The same plan at two caps says nothing about the caps above them."""
    res = search(World([(80.0, 1.33), (math.inf, 4.04)]))
    assert res["eps_star"] > 75.0


@pytest.mark.parametrize("scale", [1e-3, 1.0, 100.0])
def test_the_size_of_the_network_does_not_change_the_search(scale):
    """E8-07: 100 kW, 100 MW and 10 GW are the same question."""
    reference, scaled = World(STEP), World(STEP, scale=scale)
    a, b = search(reference), search(scaled)
    assert b["status"] == "met"
    assert scaled.asked == reference.asked
    assert (b["eps_star"], b["bracket"]) == (a["eps_star"], a["bracket"])


def test_a_network_that_sheds_almost_nothing_is_still_searched():
    """E8-07: a cap far below 1 MWh is an ordinary cap on a small network."""
    res = search(World(STEP, scale=1e-6))
    assert res["status"] == "met" and res["solves_used"] > 1


def test_nothing_between_a_slack_plan_and_its_edge_is_solved_again():
    """At 100 the cap is slack: the plan sheds what a cap of 70 allows, so it is
    also the plan at every cap from 70 to 100."""
    world = World(STEP, slack=70.0)
    res = search(world)
    assert res["status"] == "met"
    assert not [e for e in world.asked[1:] if 70.0 <= e < 100.0], world.asked


# ── what "unreachable" needs ────────────────────────────────────────────────

NEVER = [(math.inf, 4.04)]


def test_unreachable_when_no_untried_value_is_left_above_the_infeasible_one():
    res = search(World(NEVER, wall=40.0))
    assert (res["status"], res["proof"]) == ("unreachable", "bracket_closed")
    assert res["bracket"]["tight_outcome"] == "infeasible"
    assert res["bracket"]["loose"] <= res["bracket"]["tight"] * 1.025


def test_a_spent_budget_with_untried_values_left_is_not_unreachable():
    res = search(World(NEVER, wall=40.0), max_solves=4)
    assert (res["status"], res["proof"], res["solves_used"]) == (
        "budget_exhausted",
        None,
        4,
    )


def test_unreachable_when_the_tightest_value_itself_misses():
    world = World(NEVER)
    res = search(world)
    assert (res["status"], res["proof"]) == ("unreachable", "tightest_missed")
    assert min(world.asked) == EPS_FLOOR_PERMYRIAD


def test_a_plan_that_sheds_nothing_goes_straight_to_the_tightest_value():
    world = World(NEVER, slack=0.0)
    res = search(world)
    assert (res["status"], world.asked) == ("unreachable", [100.0, EPS_FLOOR_PERMYRIAD])


def test_unreachable_when_the_loosest_value_has_no_plan():
    world = World(NEVER, wall=1e9)
    res = search(world, loosest=10_000.0)
    assert (res["status"], res["proof"]) == ("unreachable", "none_feasible")
    assert world.asked == [100.0, 10_000.0]


def test_an_infeasible_first_value_is_followed_by_a_looser_one():
    res = search(World([(300.0, 1.33), (math.inf, 4.04)], wall=200.0), loosest=10_000.0)
    assert res["status"] == "met"
    assert 200.0 <= res["eps_star"] <= 300.0


class Failing(World):
    """The caps between `low` and `high` never finish."""

    def __init__(self, *args, low, high, **kw):
        super().__init__(*args, **kw)
        self.low, self.high = low, high

    def solve_at(self, eps):
        if self.low < eps < self.high:
            self.asked.append(eps)
            return {"status": "warning", "condition": "time_limit"}
        return super().solve_at(eps)


@pytest.mark.parametrize("low, high", [(30.0, 60.0), (0.0, 1e9)])
def test_a_value_that_did_not_finish_between_the_ends_is_no_proof(low, high):
    """A solve that ran out of time says nothing about its cap (A12)."""
    res = search(Failing(NEVER, wall=40.0, low=low, high=high))
    assert res["status"] == "budget_exhausted" and res["proof"] is None


def test_a_failed_value_outside_the_ends_takes_nothing_from_the_proof():
    """100 did not finish, but 50 misses and 40 has no plan."""
    res = search(World(NEVER, wall=40.0, broken=(1,)))
    assert (res["status"], res["proof"]) == ("unreachable", "bracket_closed")


# ── the ends of the range ───────────────────────────────────────────────────


def test_a_pass_at_the_first_value_asks_whether_a_standard_is_needed_at_all():
    world = World([(math.inf, 1.0)])
    res = search(world, loosest=10_000.0)
    assert (res["status"], res["eps_star"], world.asked) == (
        "met",
        10_000.0,
        [100.0, 10_000.0],
    )


def test_a_pass_at_the_users_own_value_stops_there():
    """A1: without a stated `loosest` the first value is the user's own."""
    world = World([(math.inf, 1.0)])
    assert search(world)["eps_star"] == 100.0 and world.asked == [100.0]


def test_the_tightest_value_is_solved_at_most_once_and_nothing_beyond_it():
    """A11: a fleet's ceiling. The value reported is the value solved."""
    world = World([(30.0, 1.33), (math.inf, 4.04)])
    res = search(world, tightest=28.0)
    assert min(world.asked) == 28.0 and world.asked.count(28.0) == 1
    assert res["eps_star"] in world.asked and 28.0 <= res["eps_star"] <= 30.0


def test_a_looser_answer_than_the_tightest_value_is_found():
    """E8-08: the ceiling passes, and so do many cheaper values below it."""
    res = search(World(STEP), tightest=50.0)
    assert res["eps_star"] > 55.0


# ── the start ───────────────────────────────────────────────────────────────


def _started(world, **kw):
    seen, rows = [], []
    res = search(world, on_start=seen.append, on_iteration=rows.append, **kw)
    assert res["start"] is seen[0] and rows == res["iterations"]
    return res


def test_a_start_that_meets_the_target_is_the_answer_without_another_solve():
    """E8-09: the plan the user started with already met the target."""
    world = World([(math.inf, 1.0)])
    res = _started(world, start=100.0)
    assert (res["status"], res["final"], res["solves_used"]) == ("met", res["start"], 0)
    assert world.asked == [100.0] and res["iterations"] == []


def test_the_step_after_the_start_is_the_callers():
    world = World(STEP)
    res = _started(world, start=100.0, after_start=lambda: 70.0)
    assert world.asked[:2] == [100.0, 70.0]
    assert res["status"] == "met" and res["solves_used"] == len(world.asked) - 1


def test_the_start_does_not_spend_the_budget():
    world = World(NEVER, wall=40.0)
    res = _started(world, start=100.0, max_solves=2)
    assert res["solves_used"] == 2 and len(world.asked) == 3


def test_an_abort_before_the_start_solves_nothing():
    class Stopped:
        def is_set(self):
            return True

    world = World(STEP)
    res = search(world, start=100.0, stop_event=Stopped())
    assert (res["status"], res["start"], world.asked) == ("aborted", None, [])


# ── the choice among passes ─────────────────────────────────────────────────


def test_one_plan_is_reported_at_its_loosest_value_whatever_the_rounding():
    """A2: the same plan at two caps, the looser one dearer by a rounding."""
    world = World([(60.0, 1.33), (math.inf, 4.04)])
    solve = world.solve_at
    world_cost = {}

    def rounded(eps):
        out = solve(eps)
        if out["cost_eur"] is not None:
            out["cost_eur"] = 1500.0 + 1e-7 * eps
            world_cost[eps] = out["cost_eur"]
        return out

    res = run_coupling_loop(
        rounded, world.evaluate, target_lole_h=2.0, eps0=100.0, max_solves=8
    )
    passed = [e for e in world.asked if e <= 60.0]
    assert len(passed) > 1 and res["eps_star"] == max(passed)


# ── solves that did not finish, and solves that did not say (A12, A13) ──────


class Unclear(World):
    """Without a plan the solver says "infeasible or unbounded"; `second`
    maps such a cap to what the solve without presolve then says."""

    def __init__(self, *args, unclear=(), second=None, **kw):
        super().__init__(*args, **kw)
        self.unclear, self.second, self.again = unclear, second or {}, []

    def solve_at(self, eps):
        res = super().solve_at(eps)
        if eps in self.unclear:
            return {"status": "warning", "condition": "infeasible_or_unbounded"}
        return res

    def without_presolve(self, eps):
        self.again.append(eps)
        word = self.second.get(eps, "infeasible")
        if word == "optimal":
            return super().solve_at(eps)
        return {"status": "warning", "condition": word}


def search_twice(world, **kw):
    def solve_at(eps):
        return world.solve_at(eps)

    solve_at.without_presolve = world.without_presolve
    return run_coupling_loop(
        solve_at,
        world.evaluate,
        target_lole_h=2.0,
        eps0=100.0,
        **{"max_solves": 8, **kw},
    )


def test_an_unclear_infeasible_is_solved_again_and_counts():
    world = Unclear(STEP, unclear=(100.0,))
    res = search_twice(world, max_solves=2)
    assert (res["status"], res["proof"], res["solves_used"]) == (
        "unreachable",
        "none_feasible",
        2,
    )
    assert world.again == [100.0]
    first, again = res["iterations"]
    assert (
        first["condition"] == "infeasible_or_unbounded" and "presolve_off" not in first
    )
    assert (again["eps_permyriad"], again["condition"], again["presolve_off"]) == (
        100.0,
        "infeasible",
        True,
    )


def test_an_unclear_infeasible_that_then_solves_is_a_plan():
    world = Unclear(
        [(30.0, 1.0), (math.inf, 4.0)], unclear=(25.0,), second={25.0: "optimal"}
    )
    res = search_twice(world, max_solves=3)
    assert (res["status"], res["eps_star"]) == ("met", 25.0)


@pytest.mark.parametrize("second", ["infeasible_or_unbounded", "time_limit"])
def test_an_infeasible_that_stays_unclear_proves_nothing(second):
    from services.adequacy.coupling import nothing_solved_copy, unsolved_end

    res = search_twice(
        Unclear(STEP, unclear=(100.0,), second={100.0: second}), max_solves=2
    )
    assert (res["status"], res["proof"]) == ("budget_exhausted", None)
    assert unsolved_end(res["iterations"], 2) == "no_result"
    text = nothing_solved_copy(res["iterations"], 2)
    assert "could not be judged" in text or second == "time_limit", text


def test_an_unclear_infeasible_with_no_solve_left_did_not_finish():
    world = Unclear(STEP, unclear=(100.0,))
    res = search_twice(world, max_solves=1)
    assert (res["status"], res["solves_used"], world.again) == (
        "budget_exhausted",
        1,
        [],
    )


def test_an_unclear_infeasible_is_not_solved_again_when_the_caller_cannot():
    world = Unclear(STEP, unclear=(100.0,))
    res = search(world, max_solves=1)
    assert res["status"] == "budget_exhausted" and world.again == []


def test_an_unclear_start_is_solved_again_inside_the_budget():
    rows = []
    world = Unclear(STEP, unclear=(100.0,), second={100.0: "optimal"})
    res = search_twice(
        world, start=100.0, on_start=rows.append, after_start=lambda: 50.0
    )
    assert len(rows) == 1 and res["start"] is rows[0]
    assert [r["eps_permyriad"] for r in res["iterations"]][:2] == [100.0, 50.0]
    assert res["status"] == "met" and res["solves_used"] == len(res["iterations"])


def test_the_tightest_values_clear_miss_is_a_proof_whatever_failed_before_it():
    """A12: a looser value that did not finish takes nothing from it."""
    res = search(World([(math.inf, 4.0)], broken=(1,)), tightest=25.0)
    assert (res["status"], res["proof"]) == ("unreachable", "tightest_missed")
    assert [r["eps_permyriad"] for r in res["iterations"]] == [100.0, 25.0]


def test_a_tightest_value_that_did_not_finish_proves_nothing():
    res = search(World([(math.inf, 4.0)], broken=(2, 3, 4, 5, 6, 7, 8)), tightest=25.0)
    assert (res["status"], res["proof"]) == ("budget_exhausted", None)


class Wide(World):
    """The LOLE's range reaches the target."""

    def evaluate(self):
        plan, metrics = super().evaluate()
        return plan, {
            **metrics,
            "lole_ci": (metrics["lole_hours"] * 0.4, metrics["lole_hours"] * 1.6),
        }


@pytest.mark.parametrize("wall, tightest", [(0.0, 25.0), (99.0, None)])
def test_a_miss_the_draws_do_not_decide_is_no_proof(wall, tightest):
    res = search(Wide([(math.inf, 4.0)], wall=wall), tightest=tightest)
    assert (res["status"], res["proof"]) == ("budget_exhausted", "undecided")


@pytest.mark.parametrize("broken", [(2,), (2, 3)])
def test_a_solve_that_did_not_finish_does_not_end_the_steps_to_tighter_values(broken):
    """Only a cap of 1 or less meets the goal. The search goes on below the
    value that did not finish, not back between it and the miss."""
    res = search(World([(1.0, 1.0), (math.inf, 9.0)], broken=broken))
    assert res["status"] == "met" and 0.9 < res["eps_star"] <= 1.0


def test_a_cheaper_stricter_answer_states_no_bracket():
    """The loosest pass is dearer than a stricter one, so what lies next to
    the loosest pass is not next to the answer."""

    class Dearer(World):
        def solve_at(self, eps):
            row = super().solve_at(eps)
            return {**row, "cost_eur": 5000.0 if 40.0 < eps < 90.0 else 1000.0}

    from services.adequacy.loop_words import CAP, next_looser_copy

    res = search(
        Dearer([(40.0, 1.0), (60.0, 1.33), (math.inf, 4.04)]), eps0=30.0, loosest=100.0
    )
    passes = [r for r in res["iterations"] if r["mc"]["goal"]["verdict"] == "pass"]
    assert res["eps_star"] < max(r["eps_permyriad"] for r in passes)
    assert res["status"] == "met" and res["bracket"] is None
    assert next_looser_copy(CAP, res["bracket"], res["iterations"], 2.0, None) == ""


class LooserWide(World):
    """GK A2's case: hours rise while the cap tightens. A cap of 100 or more
    gives 3.2 h (2.7 to 3.7), a tighter one 4.0 h (3.6 to 4.4)."""

    def __init__(self, **kw):
        super().__init__([(99.9, 4.0), (math.inf, 3.2)], **kw)

    def evaluate(self):
        plan, metrics = super().evaluate()
        low, high = (2.7, 3.7) if metrics["lole_hours"] == 3.2 else (3.6, 4.4)
        return plan, {**metrics, "lole_ci": (low, high)}


@pytest.mark.parametrize(
    "world, kw",
    [
        (LooserWide(), {}),
        (
            LooserWide(wall=0.0125),
            {"loosest": 10_000.0, "eps0": 10_000.0, "then": 0.05},
        ),
    ],
    ids=["tightest_missed", "bracket_closed"],
)
def test_a_looser_plan_that_may_meet_the_goal_is_not_called_unreachable(world, kw):
    res = search(world, target=3.0, **kw)
    assert (res["status"], res["proof"]) == ("budget_exhausted", "undecided")
    # The same search with that plan clear of the goal is a proof.
    res = search(world, target=2.6, **kw)
    assert res["status"] == "unreachable"


# ── what a review of the search found ───────────────────────────────────────


def test_a_slack_plans_edge_never_hides_a_miss_above_a_pass():
    """The plan without a cap misses and states an edge below 100, but 100 has
    another plan and passes: the answer, 180, is between the two."""
    world = World([(180.0, 1.33), (math.inf, 4.04)])
    solve = world.solve_at

    def stated(eps):
        return {**solve(eps), **({"same_plan_to": 50.0} if eps > 180.0 else {})}

    res = run_coupling_loop(
        stated,
        world.evaluate,
        target_lole_h=2.0,
        eps0=100.0,
        max_solves=8,
        loosest=10_000.0,
    )
    assert len(set(world.asked)) == len(world.asked), world.asked
    assert res["status"] == "met" and 150.0 < res["eps_star"] <= 180.0


def test_an_edge_is_not_trusted_below_an_infeasible_value():
    """The plan at 100 claims to hold down to 10, but 25 has no plan."""
    world = World(STEP, wall=40.0)
    solve = world.solve_at

    def stated(eps):
        return {**solve(eps), **({"same_plan_to": 10.0} if eps == 100.0 else {})}

    res = run_coupling_loop(
        stated, world.evaluate, target_lole_h=2.0, eps0=100.0, max_solves=8
    )
    assert res["status"] == "met" and 55.0 < res["eps_star"] <= 60.0


def _priced(cost):
    """Every cap passes, each with a plan of its own."""
    world = World([(math.inf, 1.0)])

    def evaluate():
        return f"plan-{world.at!r}", world.evaluate()[1]

    return world, lambda eps: {**world.solve_at(eps), "cost_eur": cost(eps)}, evaluate


@pytest.mark.parametrize("extra", [1e-7, 50.0])
def test_a_pass_at_the_loosest_value_is_the_answer_whatever_the_solver_says_it_costs(
    extra,
):
    """A6: the plan without a standard passes, so none is needed."""
    _, solve, evaluate = _priced(lambda eps: 1000.0 + (extra if eps > 100.0 else 0.0))
    res = run_coupling_loop(
        solve, evaluate, target_lole_h=2.0, eps0=100.0, max_solves=8, loosest=10_000.0
    )
    assert res["eps_star"] == 10_000.0 and res["bracket"]["tight"] == 10_000.0


@pytest.mark.parametrize("extra, loosest_wins", [(5e-4, True), (50.0, False)])
def test_costs_that_differ_by_the_solvers_rounding_are_one_cost(extra, loosest_wins):
    world, _, evaluate = _priced(None)
    world.lole = [(300.0, 1.0), (math.inf, 4.04)]

    def solve(eps):
        return {
            **world.solve_at(eps),
            "cost_eur": 1000.0 + (extra if eps > 100.0 else 0.0),
        }

    res = run_coupling_loop(
        solve, evaluate, target_lole_h=2.0, eps0=100.0, max_solves=8, loosest=10_000.0
    )
    passed = [e for e in world.asked if e <= 300.0]
    assert res["eps_star"] == (max(passed) if loosest_wins else 100.0)


def test_a_start_at_the_tightest_value_is_solved_once():
    """A11: the user's own margin is the ceiling, and it misses."""
    world, asked = World(NEVER), []
    res = search(
        world, start=50.0, tightest=50.0, after_start=lambda: asked.append(1) or 50.0
    )
    assert (res["status"], res["proof"], world.asked) == (
        "unreachable",
        "tightest_missed",
        [50.0],
    )
    assert not asked, "there is no next step to announce"


def test_no_step_is_asked_for_after_an_infeasible_start():
    asked = []
    res = search(
        World(NEVER, wall=1e9), start=100.0, after_start=lambda: asked.append(1) or 70.0
    )
    assert (res["proof"], asked) == ("none_feasible", [])


def test_a_users_cap_below_the_searchs_own_floor_is_not_loosened():
    """A1."""
    world = World(NEVER)
    res = search(world, eps0=0.005, tightest=0.005, loosest=0.005)
    assert (res["status"], world.asked) == ("unreachable", [0.005])
    assert (
        search(World([(math.inf, 1.0)]), eps0=0.005, tightest=0.005, loosest=0.005)[
            "eps_star"
        ]
        == 0.005
    )


def test_a_first_value_that_did_not_finish_does_not_hide_the_loosest_one():
    """10 never finishes, nothing below it has a plan, everything above passes."""
    world = Failing([(math.inf, 1.0)], wall=9.9, low=9.0, high=10.5)
    res = search(world, eps0=10.0, loosest=10_000.0)
    assert (res["status"], res["eps_star"]) == ("met", 10_000.0)


# ── the ends of the range, and what is passed in ────────────────────────────


@pytest.mark.parametrize(
    "kwargs, first",
    [
        ({"eps0": 500.0, "loosest": 200.0}, 200.0),
        ({"eps0": 0.0}, 0.01),
        ({"eps0": None}, 0.01),
        ({"eps0": 0.0, "tightest": -5.0}, 0.01),
        ({"eps0": 3.0, "tightest": -5.0}, 3.0),
        ({"eps0": 3.0, "tightest": 7.0}, 7.0),
        ({"start": 500.0, "eps0": 1.0, "loosest": 200.0}, 200.0),
        ({"start": 1.0, "eps0": 1.0, "tightest": 7.0, "loosest": 200.0}, 7.0),
    ],
)
def test_the_first_value_lies_within_the_ends(kwargs, first):
    world = World(STEP)
    run_coupling_loop(
        world.solve_at, world.evaluate, target_lole_h=2.0, max_solves=1, **kwargs
    )
    assert world.asked[0] == first


def test_a_first_step_looser_than_the_start_is_not_taken():
    """After the start missed, only a stricter value can help."""
    world = World(STEP)
    search(world, start=100.0, loosest=400.0, after_start=lambda: 300.0)
    assert world.asked[1] < 100.0


def test_a_solve_that_returns_nothing_is_a_solve_that_did_not_finish():
    """Not a crash: the search goes on with the next value."""
    world = World(STEP)
    calls = []

    def solve(eps):
        calls.append(eps)
        return None if len(calls) == 1 else world.solve_at(eps)

    res = run_coupling_loop(
        solve, world.evaluate, target_lole_h=2.0, eps0=100.0, max_solves=8
    )
    assert len(calls) > 1 and res["iterations"][0]["mc"] is None


def test_values_the_searchs_own_tolerance_apart_end_it(monkeypatch):
    monkeypatch.setattr("services.adequacy.coupling.SEARCH_TOLERANCE", 1.0)
    world = World([(50.0, 1.0), (math.inf, 4.04)])
    res = search(world, eps0=50.0, loosest=100.0)
    assert world.asked == [50.0, 100.0] and res["eps_star"] == 50.0
    # The same with an infeasible tight end: closed, so nothing is left.
    monkeypatch.setattr("services.adequacy.coupling._tighten", lambda e, *_: e / 2)
    res = search(World(NEVER, wall=60.0), eps0=100.0)
    assert (res["status"], res["proof"], res["solves_used"]) == (
        "unreachable",
        "bracket_closed",
        2,
    )


def test_an_interval_that_touches_the_goal_is_not_decided():
    """The strictest value misses at 4.04 h; its lower bound equals the goal."""
    res = search(World(NEVER), target=4.04 * 0.99, eps0=0.01)
    assert (res["status"], res["proof"]) == ("budget_exhausted", "undecided")


def test_a_search_with_no_known_side_has_no_bracket():
    res = search(
        Failing([(math.inf, 1.0)], low=0.0, high=1e9), eps0=100.0, max_solves=1
    )
    assert res["bracket"] is None and res["status"] == "budget_exhausted"


def test_no_step_is_asked_for_after_a_start_that_met_the_goal_or_broke():
    asked = []
    met = search(
        World(STEP),
        start=50.0,
        loosest=50.0,
        after_start=lambda: asked.append(1) or 20.0,
    )
    assert met["status"] == "met" and not asked

    def broken():
        raise RuntimeError("the sampler broke")

    world = World(STEP)
    res = run_coupling_loop(
        world.solve_at,
        broken,
        target_lole_h=2.0,
        eps0=100.0,
        max_solves=8,
        start=100.0,
        after_start=lambda: asked.append(1) or 20.0,
    )
    assert res["status"] == "failed" and not asked


def test_a_first_step_equal_to_the_start_is_not_solved_again():
    world = World(STEP)
    search(world, start=100.0, after_start=lambda: 100.0)
    assert len(set(world.asked)) == len(world.asked), world.asked


def test_one_plan_is_one_cost_however_far_apart_the_solver_puts_it():
    """The plan that meets the goal is one plan, reported 1 % dearer above a
    cap of 60: the loosest cap tried at which it is the optimum names it."""
    world = World([(100.0, 1.0), (math.inf, 4.04)])
    res = run_coupling_loop(
        lambda eps: {
            **world.solve_at(eps),
            "cost_eur": 1000.0 + (10.0 if eps > 60.0 else 0.0),
        },
        world.evaluate,
        target_lole_h=2.0,
        eps0=30.0,
        max_solves=8,
        loosest=400.0,
    )
    met = [
        r["eps_permyriad"]
        for r in res["iterations"]
        if r["mc"]["goal"]["verdict"] == "pass"
    ]
    assert min(met) <= 60.0 < max(met) < 200.0
    assert res["eps_star"] == max(met)


@pytest.mark.parametrize(
    "offered, stopped, calls", [(False, False, 1), (True, True, 1), (True, False, 2)]
)
def test_an_unclear_solve_is_repeated_only_when_it_can_be(offered, stopped, calls):
    import threading

    stop, asked = threading.Event(), []

    def solve(eps):
        asked.append(eps)
        if stopped:
            stop.set()
        return {"status": "warning", "condition": "infeasible_or_unbounded"}

    if offered:
        solve.without_presolve = solve
    run_coupling_loop(
        solve,
        World(STEP).evaluate,
        target_lole_h=2.0,
        eps0=100.0,
        max_solves=8,
        tightest=100.0,
        stop_event=stop,
    )
    assert asked == [100.0] * calls


def test_a_loosest_value_not_solved_yet_is_no_proof_that_nothing_is_feasible():
    res = search(World(STEP, wall=20.0), eps0=10.0, loosest=100.0, max_solves=1)
    assert (res["status"], res["proof"]) == ("budget_exhausted", None)


def test_a_stricter_value_that_did_not_finish_does_not_weaken_that_proof():
    """10 never finishes; the loosest value has no plan, so none has."""
    res = search(Failing(STEP, wall=1e9, low=9.0, high=10.5), eps0=10.0, loosest=100.0)
    assert (res["status"], res["proof"], res["bracket"]["loose"]) == (
        "unreachable",
        "none_feasible",
        None,
    )


def test_a_plan_with_neither_a_cost_nor_a_hash_can_be_the_answer():
    world = World(STEP)
    res = run_coupling_loop(
        lambda eps: {**world.solve_at(eps), "cost_eur": None},
        lambda: (None, world.evaluate()[1]),
        target_lole_h=2.0,
        eps0=50.0,
        max_solves=4,
    )
    assert (res["status"], res["eps_star"]) == ("met", 50.0)
