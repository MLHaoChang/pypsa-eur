"""The exact cover of a module's loss starts from a plan of a simpler, stricter rule (issue 37)."""

import gc
import logging
import weakref

import numpy as np
import pypsa
import pytest
from linopy import solvers

from services.solver import cover_start, module_shares, run_deadline
from tests.test_module_shares import _cost, _rows, _site

STARTS = "The exact solve starts from a plan that costs "


@pytest.fixture
def runs(monkeypatch):
    """Every run of HiGHS: the time it may take, what it cost and whether it had whole numbers."""
    seen = []
    plain = solvers._run_highs_with_keyboard_interrupt

    def run(h):
        limit = h.getOptionValue("time_limit")[1]
        presolve = h.getOptionValue("presolve")[1]
        plain(h)
        seen.append((limit, h.getObjectiveValue(), presolve))

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    return seen


@pytest.fixture
def said(caplog):
    caplog.set_level(logging.INFO, logger=cover_start.logger.name)
    return lambda: [
        r.getMessage() for r in caplog.records if r.name == cover_start.logger.name
    ]


@pytest.mark.parametrize(
    "case, io_api",
    [
        *((x, "lp") for x in ("ramp", "start", "stop", "both", "link")),
        ("start", "direct"),
        ("link", "direct"),
    ],
)
def test_the_exact_solve_takes_the_first_plan_and_costs_no_more(
    case, io_api, runs, said
):
    taken = 0
    for seed in range(4):
        runs.clear()
        n = _site(seed, case, split=False)
        fn = _rows(n, "cover")
        n.optimize(
            solver_name="highs", extra_functionality=fn, io_api=io_api, mip_rel_gap=1e-7
        )
        # A plant with a slow ramp has more solves after these three (`module_stages`).
        assert {r[2] for r in runs[:3]} == {"off"}
        if said()[-1].startswith(STARTS):
            taken += 1
            first, same_modules, exact = (r[1] for r in runs[:3])
            assert exact <= same_modules + 1e-4 and same_modules <= first + 1e-4
            assert float(said()[-1][len(STARTS) :]) == pytest.approx(same_modules)
    assert taken >= 2
    assert not [x for x in said() if "without it" in x]


@pytest.mark.parametrize("modules", [1, 5, 40, 200])
def test_a_first_plan_holds_for_any_number_of_modules(modules, runs, said):
    n = pypsa.Network()
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=1.2 * modules)
    plant = {"p_nom": 2.0 * modules, "p_nom_mod": 2.0, "marginal_cost": 1.0}
    n.add("Generator", "m", bus="site", committable=True, **plant)
    n.optimize.create_model()
    m = n.model
    m.add_constraints(m["Generator-status"].sel(name="m") == modules, name="all")
    held = m.add_variables(lower=0.0, coords=[n.snapshots], name="held")
    m.add_constraints(1 * held == 0.2 * modules, name="add")
    loss = m.add_variables(lower=0.0, coords=[n.snapshots], name="loss")
    x = module_shares.plant(n, "Generator", "m", modules, 2.0, n.snapshots)
    module_shares.lose_one(m, "one", x, loss, 1.0, held, cap=0.2)
    m.objective = loss.sum()
    m.solve(solver_name="highs", output_flag=False)
    assert said()[-1].startswith(STARTS)
    assert runs[0][1] == pytest.approx(2.0)  # the most a module can give
    assert float(loss.solution.item()) == pytest.approx(1.4, abs=1e-5)


def _two_modules(backup: float) -> pypsa.Network:
    """Two modules of 10 MW give 5 MW each; only ``backup`` MW stand ready."""
    n = pypsa.Network()
    n.add("Bus", ["site", "fuel"], carrier=["AC", "gas"])
    n.add("Load", "dc", bus="site", p_set=10.0)
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=1e3)
    n.add("Generator", "backup", bus="site", carrier="gas", p_nom=backup)
    n.generators.loc["backup", ["committable", "marginal_cost"]] = True, 500.0
    n.generators.loc["backup", "p_min_pu"] = 0.0
    plant = {"p_nom": 20.0, "p_nom_mod": 10.0, "p_min_pu": 0.2, "marginal_cost": 10.0}
    n.add("Link", "m", bus0="fuel", bus1="site", committable=True, **plant)
    return n


def test_only_the_exact_rule_says_that_there_is_no_plan(runs, said):
    assert _cost(_two_modules(6.0), "cover") == pytest.approx(100.0)
    assert len(runs) == 2
    assert said()[-1] == "No such plan in time: the exact solve starts without one"
    n = _two_modules(3.0)
    status = n.optimize(solver_name="highs", extra_functionality=_rows(n, "cover"))
    assert status[1] in ("infeasible", "infeasible_or_unbounded")


def test_the_solves_share_the_time_limit(runs, monkeypatch):
    _cost(_site(178, "ramp", split=False), "cover", time_limit=60.0)
    assert runs[0][0] == 30.0 and 15.0 < runs[1][0] < 30.0 < runs[2][0] < 60.0
    runs.clear()
    with run_deadline.one_run(100.0):
        _cost(_site(178, "ramp", split=False), "cover")
    assert 40.0 < runs[0][0] <= 50.0 and 25.0 < runs[1][0] < 50.0 < runs[2][0] < 100.0
    runs.clear()
    _cost(_site(178, "ramp", split=False), "cover")
    assert [r[0] for r in runs[:3]] == [np.inf] * 3


def test_bound_and_gap_are_those_of_the_exact_solve(monkeypatch):
    kept = []
    plain = solvers._run_highs_with_keyboard_interrupt

    def run(h):
        plain(h)
        kept.append(h)

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    n = _site(52, "link", split=False)
    _cost(n, "cover")
    first, _, exact = (h.getInfo() for h in kept)
    report = n.model.solver.report
    assert report.dual_bound == exact.mip_dual_bound != first.mip_dual_bound
    assert report.mip_gap == exact.mip_gap
    assert n.objective == pytest.approx(exact.objective_function_value)


def test_a_first_plan_that_does_not_hold_is_left_out_and_said(monkeypatch, said):
    fill = cover_start._Columns.fill

    def wrong(self, x):
        fill(self, x)
        x[self.part] = 0.0

    want = _cost(_site(178, "ramp", split=False), "cover")
    monkeypatch.setattr(cover_start._Columns, "fill", wrong)
    assert _cost(_site(178, "ramp", split=False), "cover") == pytest.approx(want)
    assert "does not hold for the exact rule" in said()[-1]


def test_a_plan_with_the_same_modules_that_is_no_better_is_left_out(monkeypatch, said):
    want = _cost(_site(178, "ramp", split=False), "cover")
    start = said()[-1]
    breaks = cover_start._breaks
    seen = []

    def second_does_not_hold(h, x):
        seen.append(x)
        return 1.0 if len(seen) == 2 else breaks(h, x)

    monkeypatch.setattr(cover_start, "_breaks", second_does_not_hold)
    assert _cost(_site(178, "ramp", split=False), "cover") == pytest.approx(want)
    assert len(seen) == 2 and said()[-1].startswith(STARTS)
    assert float(said()[-1][len(STARTS) :]) > float(start[len(STARTS) :])


@pytest.mark.parametrize("before", [0, 1])
def test_a_stop_in_a_solve_before_the_exact_one_ends_the_whole_solve(
    monkeypatch, before
):
    runs = []
    plain = solvers._run_highs_with_keyboard_interrupt

    def stopped(h):
        runs.append(h)
        if len(runs) <= before:
            return plain(h)
        raise KeyboardInterrupt

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", stopped)
    with pytest.raises(KeyboardInterrupt):
        _cost(_site(178, "ramp", split=False), "cover")
    assert len(runs) == before + 1


def test_other_models_are_solved_once(runs):
    _cost(_site(178, "ramp", split=True), "cover")
    assert len(runs) == 1


def test_a_model_that_is_never_solved_is_let_go():
    n = _site(52, "link", split=False)
    fn = _rows(n, "cover")
    n.optimize.create_model()
    fn(n, n.snapshots)
    noted = len(cover_start._losses)
    held = weakref.ref(n.model)
    assert noted
    del n, fn
    gc.collect()
    assert held() is None and len(cover_start._losses) == noted - 1


def _sized(n, most: float):
    """The plant of ``n`` may be built up to ``most`` MW."""
    n.generators.loc["m", ["p_nom_extendable", "capital_cost"]] = True, 9.0
    n.generators.loc["m", ["p_nom", "p_nom_max"]] = 0.0, most
    return n


@pytest.mark.parametrize("most", [None, 80.0, np.inf])
def test_the_solver_knows_how_many_modules_can_run(most, monkeypatch):
    n = _site(178, "ramp", split=False)
    size = n.generators.at["m", "p_nom_mod"]
    modules = n.generators.at["m", "p_nom"] / size
    if most is not None:
        _sized(n, most)
        modules = np.floor(most / size)
    told = {}
    plain = cover_start._hold

    def hold(h, lp, at, limit):
        plain(h, lp, at, limit)
        upper = np.asarray(h.getLp().col_upper_)[at]
        told[len(told)] = set(upper)

    monkeypatch.setattr(cover_start, "_hold", hold)
    _cost(n, "cover")
    assert list(told.values()) == [{1.0, modules}] * 3  # status, start_up, shut_down
    for what in ("status", "start_up", "shut_down"):
        assert np.isinf(n.model.variables[f"Generator-{what}"].upper).all()


@pytest.mark.parametrize("case", ["ramp", "start", "both", "link", "sized", "windows"])
def test_the_limits_change_no_cost(case, monkeypatch):
    def costs():
        found = []
        for seed in range(2):
            kind = case if case in ("start", "both", "link") else "ramp"
            n = _site(seed, kind, split=False)
            if case == "sized":
                _sized(n, 1.5 * n.generators.at["m", "p_nom"])
            windows = [n.snapshots] if case != "windows" else np.split(n.snapshots, [2])
            for sns in windows:
                status = n.optimize(
                    sns,
                    solver_name="highs",
                    extra_functionality=_rows(n, "cover"),
                    mip_rel_gap=1e-7,
                )
                found.append(n.objective if status[1] == "optimal" else None)
        return found

    limited = costs()
    monkeypatch.setattr(cover_start, "_hold", lambda *a: None)
    free = costs()
    assert any(limited)
    assert limited == [None if x is None else pytest.approx(x, rel=1e-6) for x in free]
