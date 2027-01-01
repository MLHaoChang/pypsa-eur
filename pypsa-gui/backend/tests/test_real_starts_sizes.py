"""The steps between the first plan with real starts and the relaxed one: whose sizes, and which of two is kept."""

import pypsa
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


def _ramping_window():
    """On the long window the relaxed plan has no commitment: the ramp limit binds from 0, where a real unit may
    start at its minimum load. Power is cheap two hours out of eight."""
    n = pypsa.Network(snapshots=range(24))
    n.meta["time_base"] = PU.WINDOW_TIME_BASE
    n.add("Bus", ["el", "nh3"])
    price = [100.0 if h % 8 > 1 else 1.0 for h in range(24)]
    n.add("Generator", "grid", bus="el", p_nom=1000.0, marginal_cost=price)
    n.add(
        "Link",
        "hb",
        bus0="el",
        bus1="nh3",
        p_nom_extendable=True,
        p_nom_max=100.0,
        capital_cost=10.0,
        p_min_pu=0.5,
        ramp_limit_up=0.1,
        ramp_limit_down=0.1,
        committable=True,
    )
    n.links["eh_process"] = True
    n.add("Store", "tank", bus="nh3", e_nom=100.0, e_cyclic=True)
    n.add("Load", "sale", bus="nh3", p_set=1.0)
    return n


@pytest.mark.live_solve
def test_on_the_long_window_the_relaxed_cost_is_no_lower_limit():
    best, relaxed = _ramping_window(), _ramping_window()
    best.optimize(solver_name="highs", mip_rel_gap=0, output_flag=False)
    relaxed.links[["committable", "p_min_pu"]] = [False, 0.0]
    relaxed.optimize(solver_name="highs", output_flag=False)
    assert relaxed.objective > best.objective * 1.2
    n = _ramping_window()
    plan, runs = _solve(n, fails=("binary",))
    assert [mode for mode, _ in runs] == ["binary", None]  # not committed in it
    assert plan.method == RS.RELAXED_SIZES and n.objective > best.objective * 1.2
    assert plan.gap is None and plan.priced


@pytest.mark.live_solve
def test_on_the_long_window_a_found_plan_keeps_the_solvers_own_bound(monkeypatch):
    monkeypatch.setattr(RS, "solved_gap", lambda n: RS.Gap(100.0, 60.0))
    n = _ramping_window()
    plan, runs = _solve(n)
    assert len(runs) == 2 and plan.method == RS.REAL
    assert plan.gap.bound == 60.0 and plan.gap.cost == pytest.approx(n.objective)


@pytest.mark.live_solve
def test_a_relaxed_solve_that_buys_in_modules_keeps_its_limit_and_gives_its_bound(
    monkeypatch,
):
    n = _site()
    n.add(
        "Generator",
        "block",
        bus=n.links.bus0.iloc[0],
        p_nom_extendable=True,
        p_nom_mod=3.0,
        capital_cost=1.0,
    )
    monkeypatch.setattr(RS, "solved_gap", lambda n: RS.Gap(100.0, 12.0))
    plan, runs = _solve(n, fails=("binary",))
    assert [(m, "time_limit" in o) for m, o in runs] == [
        ("binary", True),
        ("linearised", True),
    ]
    assert plan.method == RS.RELAXED_SIZES and plan.gap.bound == 12.0


def test_a_cost_of_zero_at_a_bound_of_zero_is_exact():
    assert RS.Gap(0.0, 0.0).relative == 0.0
    assert RS.Gap(0.0, -1.0).relative == float("inf")
