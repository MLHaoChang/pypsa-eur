"""The exact cover of a module's loss starts from a plan of a simpler, stricter rule (issue 37)."""

import gc
import logging
import time
import weakref
from types import SimpleNamespace

import highspy
import numpy as np
import pandas as pd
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
    now = [0.0]
    recorded = solvers._run_highs_with_keyboard_interrupt

    def run(h):
        recorded(h)
        now[0] += 2.0  # each ends early, whatever this machine needs

    def times(**kw):
        runs.clear()
        _cost(_site(178, "ramp", split=False), "cover", **kw)
        return [r[0] for r in runs[:3]]

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    monkeypatch.setattr(cover_start, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(run_deadline, "_now", lambda: now[0])
    # A solve that ends early leaves its time to the next ones.
    assert times(time_limit=60.0) == pytest.approx([30.0, 29.0, 56.0])
    with run_deadline.one_run(100.0):
        assert times() == pytest.approx([50.0, 49.0, 96.0])
    assert times() == [np.inf] * 3


@pytest.mark.parametrize("over_run", [np.inf, 40.0])
def test_the_solves_together_stay_within_the_time(monkeypatch, over_run):
    now, given = [0.0], []
    plain = solvers._run_highs_with_keyboard_interrupt

    def run(h):
        given.append(h.getOptionValue("time_limit")[1])
        now[0] += given[-1]  # each takes all the time it may
        plain(h)

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    monkeypatch.setattr(cover_start, "time", SimpleNamespace(monotonic=lambda: now[0]))
    left = SimpleNamespace(left=lambda: over_run - now[0])
    monkeypatch.setattr(cover_start, "run_deadline", left)
    _cost(_site(52, "link", split=False), "cover", time_limit=60.0)
    most = min(60.0, over_run)
    assert given == pytest.approx([most / 2, most / 4, most / 4])


def _two_weeks() -> pypsa.Network:
    """Six modules beside two small units and a battery: more than HiGHS can prove within seconds."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=336, freq="h"))
    n.add("Bus", ["site", "fuel"], carrier=["AC", "gas"])
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=1e4)
    r = np.random.default_rng(1)
    day = np.sin(np.arange(336) * 2 * np.pi / 24)
    load = 33.0 + 6.0 * day + 1.8 * r.standard_normal(336)
    n.add("Load", "dc", bus="site", p_set=load)
    battery = {"p_nom": 6.0, "max_hours": 2.0, "cyclic_state_of_charge": True}
    n.add("StorageUnit", "b", bus="site", carrier="battery", **battery)
    unit = {"committable": True, "p_min_pu": 0.4, "start_up_cost": 100.0}
    small = {"p_nom": 15.0, "stand_by_cost": 90.0, **unit}
    names = ["g0", "g1"]
    n.add("Generator", names, bus="site", marginal_cost=[50.0, 51.0], **small)
    n.generators.loc[names, "carrier"] = "gas"
    plant = {"p_nom": 60.0, "p_nom_mod": 10.0, "marginal_cost": 30.0, **unit}
    n.add("Link", "m", bus0="fuel", bus1="site", stand_by_cost=60.0, **plant)
    return n


def test_the_exact_solve_really_takes_the_time_that_the_others_leave(monkeypatch):
    """HiGHS keeps to its own clock here. The clock that shares the time is the test's, so that a busy machine changes
    neither how many solves there are nor what each may take."""
    now, given, took, ended = [0.0], [], [], []
    plain = solvers._run_highs_with_keyboard_interrupt
    over = [1.0, 0.5, 0.0]  # HiGHS looks at its clock now and then only

    def run(h):
        given.append(h.getOptionValue("time_limit")[1])
        if len(given) == 1:  # up to its first plan, however long that takes here
            h.setOptionValue("time_limit", np.inf)
            h.setOptionValue("mip_max_improving_sols", 1)
        began = time.monotonic()
        plain(h)
        took.append(time.monotonic() - began)
        ended.append(h.getModelStatus())
        now[0] += given[-1] + over[len(given) - 1]

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    monkeypatch.setattr(cover_start, "time", SimpleNamespace(monotonic=lambda: now[0]))
    n = _two_weeks()
    fn = _rows(n, "cover")
    n.optimize(
        solver_name="highs", extra_functionality=fn, mip_rel_gap=0.0, time_limit=12.0
    )
    # What a solve takes too much is not a second helping: the next ones get less.
    assert given == pytest.approx([6.0, 2.5, 2.0])
    # The limit ends the next two, and not before their time is over.
    assert ended[1:] == [highspy.HighsModelStatus.kTimeLimit] * 2
    assert took[1] >= 2.5 and took[2] >= 2.0


def _kept_runs(monkeypatch, before=lambda number, h: None) -> list:
    kept = []
    plain = solvers._run_highs_with_keyboard_interrupt

    def run(h):
        kept.append(h)
        before(len(kept), h)
        plain(h)

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    return kept


def test_bound_and_gap_are_those_of_the_exact_solve(monkeypatch):
    def hurry(number, h):
        if number == 3:
            h.setOptionValue("time_limit", 1e-3)

    kept = _kept_runs(monkeypatch, hurry)
    n = _site(52, "link", split=False)
    n.optimize(solver_name="highs", extra_functionality=_rows(n, "cover"))
    first, same_modules, exact = (h.getInfo() for h in kept)
    report = n.model.solver.report
    assert report.dual_bound == exact.mip_dual_bound
    assert exact.mip_dual_bound not in (
        first.mip_dual_bound,
        same_modules.mip_dual_bound,
    )
    assert same_modules.mip_gap <= 1e-3 < report.mip_gap == exact.mip_gap
    assert n.objective == pytest.approx(exact.objective_function_value)


def _exact_model(monkeypatch):
    """What the exact solve of one site is given."""
    with monkeypatch.context() as here:
        kept = _kept_runs(here)
        _cost(_site(52, "link", split=False), "cover")
    lp = kept[-1].getLp()
    a = lp.a_matrix_
    parts = (lp.col_lower_, lp.col_upper_, lp.row_lower_, lp.row_upper_, lp.col_cost_)
    return len(kept), [np.asarray(x) for x in (*parts, a.start_, a.index_, a.value_)]


def test_the_exact_solve_is_the_same_without_the_solve_before_it(monkeypatch):
    runs, model = _exact_model(monkeypatch)
    plan, calls = cover_start._plan, []

    def only_the_first(h, seconds):
        calls.append(h)
        return plan(h, seconds) if len(calls) == 1 else None

    monkeypatch.setattr(cover_start, "_plan", only_the_first)
    fewer, same = _exact_model(monkeypatch)
    assert (runs, fewer) == (3, 2)
    for x, y in zip(model, same, strict=True):
        np.testing.assert_array_equal(x, y)


def _fill(monkeypatch, change):
    fill = cover_start._Columns.fill

    def changed(self, x):
        fill(self, x)
        change(self, x)

    monkeypatch.setattr(cover_start._Columns, "fill", changed)


def test_a_plan_with_the_same_modules_is_the_start_where_the_first_does_not_hold(
    monkeypatch, said
):
    want = _cost(_site(178, "ramp", split=False), "cover")
    start = said()[-1]
    _fill(monkeypatch, lambda c, x: x.__setitem__(c.part, 0.0))
    assert _cost(_site(178, "ramp", split=False), "cover") == pytest.approx(want)
    costs = [float(x[len(STARTS) :]) for x in (start, said()[-1])]
    assert costs[0] == pytest.approx(costs[1])


def test_numbers_of_modules_that_cannot_be_held_are_no_answer(monkeypatch, said):
    want = _cost(_site(178, "ramp", split=False), "cover")
    # A second module without a first one, which no plan has.
    _fill(
        monkeypatch, lambda c, x: x.__setitem__(c.step, np.arange(c.step.shape[1]) == 1)
    )
    kept = _kept_runs(monkeypatch)
    assert _cost(_site(178, "ramp", split=False), "cover") == pytest.approx(want)
    assert kept[1].getModelStatus() == highspy.HighsModelStatus.kInfeasible
    assert "does not hold for the exact rule" in said()[-1]


def test_the_exact_solve_starts_from_the_cheaper_plan(monkeypatch, said):
    want = _cost(_site(178, "ramp", split=False), "cover")
    cheap = float(said()[-1][len(STARTS) :])
    plan, calls = cover_start._plan, []

    def none_with_the_same_modules(h, seconds):
        calls.append(h)
        return None if len(calls) == 2 else plan(h, seconds)

    monkeypatch.setattr(cover_start, "_plan", none_with_the_same_modules)
    assert _cost(_site(178, "ramp", split=False), "cover") == pytest.approx(want)
    assert float(said()[-1][len(STARTS) :]) > cheap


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
