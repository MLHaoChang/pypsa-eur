"""The steps between the first plan with real starts and the relaxed one: whose sizes, and which of two is kept."""

import pytest

from services.solver import process_uc as PU
from services.solver import real_starts as RS
from services.solver_service import SolverConfig
from tests.test_real_starts import sized


def _site():
    """The unit's minimum load is above the demand: relaxed it runs "half on" and needs a smaller tank."""
    n = sized()
    n.links["eh_process"] = True
    return n


def _size(n):
    return n.stores.at["tank", "e_nom_opt"]


def _alone(mode):
    n = _site()
    kw = {"linearized_unit_commitment": True} if mode == "linearised" else {}
    n.optimize(solver_name="highs", mip_rel_gap=0, output_flag=False, **kw)
    return n


def _solve(n, *, fails=(), first_cost=None, **kw):
    """`solve_plan_of` on ``n``. ``fails`` names the methods that find nothing; ``first_cost`` is written over the
    cost of the first plan. Returns the plan, and (method, options) of each solve."""
    cfg, runs = SolverConfig(**kw), []

    def solve(uc_kwargs, options):
        mode = PU.planning_uc_mode(n, cfg)
        runs.append((mode, options))
        status, condition = n.optimize(
            solver_name="highs",
            assign_all_duals=True,
            **{"output_flag": False, **options},
            **uc_kwargs,
        )
        if mode in fails:
            n.model.objective._value = float("nan")
            return "warning", "time_limit", uc_kwargs
        if mode == "binary" and first_cost is not None:
            n.model.objective._value = first_cost
        return status, condition, uc_kwargs

    options = {"mip_rel_gap": 0.0, "time_limit": 500.0}
    plan = RS.solve_plan_of(n, cfg, solve, options=options, phase=lambda line: None)
    return plan, runs


@pytest.fixture
def far(monkeypatch):
    """The first plan reports a limit far below its cost, so it is compared."""
    monkeypatch.setattr(RS, "solved_gap", lambda n: RS.Gap(4200.0, 3000.0))


@pytest.mark.live_solve
def test_the_relaxed_sizes_are_held_and_only_an_on_off_solve_has_a_time_limit(
    monkeypatch,
):
    relaxed, plain, held = _alone("linearised"), RS._with_sizes, []

    def with_sizes(n, sizes, **kw):
        found = plain(n, sizes, **kw)
        held.append(float(n.model.variables["Store-e_nom"].solution.sum()))
        return found

    monkeypatch.setattr(RS, "_with_sizes", with_sizes)
    assert _size(_alone("binary")) > _size(relaxed) + 1
    plan, runs = _solve(_site(), fails=("binary",))
    assert (plan.method, plan.why, plan.status) == (
        RS.RELAXED_SIZES,
        "time_limit",
        "ok",
    )
    assert held == [pytest.approx(_size(relaxed), abs=1e-4)]
    assert [mode for mode, _ in runs] == ["binary", "linearised"]
    assert ["time_limit" in options for _, options in runs] == [True, False]


@pytest.mark.live_solve
@pytest.mark.parametrize("fails", [(), ("linearised",)])
def test_the_first_plan_stays_when_the_other_sizes_cost_more_or_are_not_found(
    far, fails
):
    n, best = _site(), _alone("binary")
    plan, _ = _solve(n, fails=fails)
    assert (plan.method, plan.status) == (RS.REAL, "ok")
    assert n.objective == pytest.approx(best.objective, rel=1e-6)
    assert _size(n) == pytest.approx(_size(best), rel=1e-6)


@pytest.mark.live_solve
def test_the_cheaper_plan_with_the_other_sizes_is_taken(far):
    plan, _ = _solve(_site(), first_cost=1e6)
    assert plan.method == RS.RELAXED_SIZES and plan.gap.cost < 5000
