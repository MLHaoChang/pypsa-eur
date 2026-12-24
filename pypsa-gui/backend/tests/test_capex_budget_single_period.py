"""An investment budget is held, or the solve says why not (E1-10).

A project with a single period builds everything in it, so its one budget covers every asset whatever its
build year. Several budgets are clear only when each asset's year has one.
"""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.commercial.connection import OPERATIONAL_ATTR
from services.solver import capex_budget, solve_rules
from services.solver.objective import (
    _a_broken_budget_is_a_failure,
    _wrap_with_capex_budget,
)
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import _check_capex_budget

UNCLEAR, NOT_COVERED = "capex_budget_unclear", "capex_budget_asset_not_covered"


def _net(*years, staged=False, existing=0.0, load=10.0):
    """One candidate at 1 MEUR/MW per build year (None: no year), beside dear plant that is there already."""
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    if staged:
        n.set_snapshots(
            pd.MultiIndex.from_product(
                [(2030, 2035), hours], names=["period", "timestep"]
            )
        )
        n.investment_periods = [2030, 2035]
        n.investment_period_weightings[["years", "objective"]] = 5.0
    else:
        n.set_snapshots(hours)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760.0 / 4
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Generator", "there", bus="b", p_nom=500.0, marginal_cost=100.0)
    for i, year in enumerate(years):
        n.add(
            "Generator",
            f"new{i}",
            bus="b",
            p_nom=existing,
            p_nom_extendable=True,
            p_nom_max=100.0,
            overnight_cost=1e6,
            lifetime=20.0,
            **({} if year is None else {"build_year": year}),
        )
    return n


def _cfg(budget, n=None):
    staged = n is not None and len(n.investment_periods) > 0
    return SolverConfig(
        capex_budget_per_period=budget,
        discount_rate=0.07,
        multi_investment_periods=staged,
    )


def _solve(n, budget):
    log = queue.SimpleQueue()
    status, why = run_simulation(
        _cfg(budget, n), n, threading.RLock(), threading.Event(), log
    )
    return status, str(why)


def _built(n):
    g = n.generators[n.generators.p_nom_extendable]
    return float((g.p_nom_opt - g.p_nom).sum())


def _codes(n, budget):
    return {i.code: i for i in _check_capex_budget(n, _cfg(budget, n))}


@pytest.mark.parametrize("year", [None, 2028, 2030, 2040])
def test_one_budget_covers_everything_a_single_period_builds(year):
    n = _net(year)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert _built(n) == pytest.approx(4.0, abs=1e-4)


def test_assets_of_any_year_share_the_one_budget():
    n = _net(None, 2030, 2035)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert _built(n) == pytest.approx(4.0, abs=1e-4)


def test_a_size_that_is_there_already_spends_nothing():
    n = _net(None, existing=3.0)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert _built(n) == pytest.approx(4.0, abs=1e-4)


def test_a_candidate_that_is_switched_off_does_not_stop_the_solve():
    n = _net(None, None)
    n.generators.loc["new1", "active"] = False
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert float(n.generators.p_nom_opt["new0"]) == pytest.approx(4.0, abs=1e-4)


# ── several budgets ───────────────────────────────────────────────────────


def test_several_budgets_hold_when_every_year_has_one():
    n = _net(2030, 2035)
    budget = {"2030": 4e6, "2035": 2e6}
    assert _codes(n, budget) == {}
    assert _solve(n, budget)[0] == "ok"
    assert _built(n) == pytest.approx(6.0, abs=1e-4)


def test_several_budgets_that_leave_an_asset_out_are_refused_by_name():
    n, budget = _net(2030, 2040, None), {"2030": 4e6, "2035": 2e6}
    issue = _codes(n, budget)[UNCLEAR]
    assert issue.severity == "error"
    assert "generator “new1”" in issue.message and "generator “new2”" in issue.message
    assert "new0" not in issue.message and "2030, 2035" in issue.message
    assert _solve(n, budget) == ("error", "validation_failed")
    # A caller that skips the check gets the same sentence from the solve.
    n.generators["discount_rate"] = 0.07
    n.optimize.create_model()
    with pytest.raises(ValueError, match="new1.*new2"):
        _wrap_with_capex_budget(n, None, _cfg(budget))(n, n.snapshots)


def test_an_asset_without_a_cost_needs_no_budget():
    n = _net(2030, None)
    n.generators.loc["new1", "overnight_cost"] = 0.0
    assert _codes(n, {"2030": 4e6, "2035": 2e6}) == {}


def test_a_budget_that_limits_nothing_is_none():
    budget = {
        "2030": 4e6,
        "2035": 0.0,
        "2040": float("nan"),
        "later": 5.0,
        "2045": None,
    }
    assert capex_budget.budgets(_cfg(budget)) == {2030: 4e6}
    # “later” and NaN are named; an empty year and a 0 are not (`unreadable`).
    assert set(_codes(_net(None), budget)) == {"capex_budget_unreadable"}
    readable = {"2030": 4e6, "2035": 0.0, "2045": None}
    assert _codes(_net(None), readable) == {}


def test_a_budget_that_cannot_be_added_stops_the_solve(monkeypatch):
    import linopy

    real = linopy.Model.add_constraints

    def refuse(self, *a, name=None, **kw):
        if name and name.startswith("capex_budget_"):
            raise RuntimeError("no room")
        return real(self, *a, name=name, **kw)

    monkeypatch.setattr(linopy.Model, "add_constraints", refuse)
    status, why = _solve(_net(2030), {"2030": 4e6})
    assert status not in ("ok", "optimal") and "2030" in why and "no room" in why


# ── staged projects ───────────────────────────────────────────────────────


@pytest.mark.parametrize("year, built", [(None, 4.0), (2030, 4.0), (2035, 10.0)])
def test_a_staged_projects_budget_covers_its_year_only(year, built):
    n = _net(year, staged=True)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert _built(n) == pytest.approx(built, abs=1e-4)
    assert _codes(n, {"2030": 4e6}) == {}


def test_a_staged_asset_from_before_the_horizon_is_named_as_not_covered():
    n = _net(2028, 2030, 2032, staged=True)
    issue = _codes(n, {"2030": 4e6})[NOT_COVERED]
    assert issue.severity == "warning"
    assert "“new0” (2028)" in issue.message and "“new2” (2032)" in issue.message
    assert "new1" not in issue.message
    assert _codes(n, {}) == {}


def test_a_staged_asset_with_an_endless_life_and_no_year_is_named():
    """Priced per year, it keeps its endless life and runs from year 0; with an upfront cost the solve gives it
    a finite one and moves it to the first period."""
    n = _net(None, None, staged=True)
    n.generators.loc[["new0", "new1"], "lifetime"] = float("inf")
    n.generators.loc["new0", ["overnight_cost", "capital_cost"]] = [float("nan"), 5e4]
    issue = _codes(n, {"2030": 4e6})[NOT_COVERED]
    assert "“new0” (no build year)" in issue.message and "new1" not in issue.message


def test_a_staged_asset_with_limits_per_period_is_covered():
    n = _net(2028, staged=True)
    n.meta["vintage_bounds"] = {"Generator": {"new0": {"2030": {"p_nom_max": 5.0}}}}
    assert _codes(n, {"2030": 4e6}) == {}
    n.meta["vintage_bounds"] = {"Generator": {"new0": {"2050": {"p_nom_max": 5.0}}}}
    assert NOT_COVERED in _codes(n, {"2030": 4e6})


# ── stored plans ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "years, staged, budget, reached",
    [
        ((None,), False, {"2030": 4e6}, True),
        ((2028,), False, {"2030": 4e6}, True),
        ((2030, 2040), False, {"2030": 4e6, "2035": 2e6}, True),
        ((2030,), False, {"2030": 4e6}, False),
        ((2030, 2035), False, {"2030": 4e6, "2035": 2e6}, False),
        ((None,), False, {}, False),
        ((), False, {"2030": 4e6}, False),
        ((2028,), True, {"2030": 4e6}, False),
    ],
)
def test_the_rule_reaches_only_a_plan_made_without_its_budget(
    years, staged, budget, reached
):
    n = _net(*years, staged=staged)
    cfg = _cfg(budget, n)
    assert ("budget_single_period" in solve_rules.outdated(n, cfg)) is reached
    solve_rules.record(n, cfg)
    assert solve_rules.outdated(n, cfg) == ()


# ── what counts as spending ───────────────────────────────────────────────


@pytest.mark.parametrize("staged", [False, True])
def test_making_an_existing_plant_smaller_frees_no_budget(staged):
    """100 MW that stands idle may go. That pays for nothing: the new plant still gets 4 MW."""
    n = _net(2030, staged=staged)
    _idle(n)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert float(n.generators.p_nom_opt["new0"]) == pytest.approx(4.0, abs=1e-4)
    assert float(n.generators.p_nom_opt["idle"]) < 100.0
    cfg = _cfg({"2030": 4e6}, n)
    n.meta.pop(solve_rules.META_KEY, None)
    assert "budget_counts_additions" in solve_rules.outdated(n, cfg)
    n.generators.loc["idle", "p_nom_min"] = 100.0
    assert "budget_counts_additions" not in solve_rules.outdated(n, cfg)


@pytest.mark.parametrize(
    "staged, budget, year, covered",
    [
        (False, {"2030": 4e6}, 2028, True),  # the one budget covers every year
        (False, {"2030": 4e6, "2035": 4e6}, 2028, False),
        (False, {"2030": 4e6, "2035": 4e6}, 2035, True),
        (True, {"2030": 4e6}, 2030, True),
        (True, {"2030": 4e6}, 2035, False),
        (False, {}, 2030, False),
    ],
)
def test_the_rule_reaches_a_plant_that_may_shrink_and_that_a_budget_covers(
    staged, budget, year, covered
):
    n = _net(year, staged=staged, existing=5.0)
    cfg = _cfg(budget, n)
    for solved in (0.0, 5.0, 9.0):  # what the plan made of it does not matter
        n.generators["p_nom_opt"] = solved
        assert bool(capex_budget.shrinkable(n, cfg)) is covered
    n.generators.loc["new0", "p_nom_min"] = 5.0
    assert capex_budget.shrinkable(n, cfg) == []
    n.generators.loc["new0", "p_nom_min"] = 4.0
    assert bool(capex_budget.shrinkable(n, cfg)) is covered
    n.generators.loc["new0", "overnight_cost"] = 0.0
    assert capex_budget.shrinkable(n, cfg) == []


def _idle(n, **limits):
    n.add(
        "Generator",
        "idle",
        bus="b",
        p_nom=100.0,
        p_nom_max=200.0,
        p_nom_extendable=True,
        overnight_cost=1e6,
        lifetime=20.0,
        build_year=2030,
        marginal_cost=200.0,
        **limits,
    )


@pytest.mark.parametrize("staged", [False, True])
def test_a_plant_that_may_not_shrink_leaves_the_budget_to_the_new_one(staged):
    n = _net(2030, staged=staged)
    _idle(n, p_nom_min=100.0)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert float(n.generators.p_nom_opt["idle"]) == pytest.approx(100.0)
    assert float(n.generators.p_nom_opt["new0"]) == pytest.approx(4.0, abs=1e-4)
    assert "budget_counts_additions" not in solve_rules.touching(
        n, _cfg({"2030": 4e6}, n)
    )


def test_only_an_active_asset_the_solve_can_size_counts():
    n = _net(None, 2030)
    n.generators.loc["new0", "active"] = False
    assert capex_budget.extendable(n) == [("Generator", "p_nom", "new1", 2030)]


def test_adding_to_a_plant_that_may_shrink_is_counted():
    n = _net(2030, 2030, existing=3.0, load=40.0)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert _built(n) == pytest.approx(4.0, abs=1e-4)


def test_a_cost_per_year_without_an_upfront_figure_is_named():
    """Endless life at 0 %: the budget cannot count it, and neither the check nor the log hides that."""
    n = _net(2030, 2030)
    n.generators.loc["new1", ["overnight_cost", "capital_cost", "lifetime"]] = [
        float("nan"),
        5e4,
        float("inf"),
    ]
    cfg = _cfg({"2030": 4e6})
    cfg.discount_rate = 0.0
    (issue,) = _check_capex_budget(n, cfg)
    assert issue.code == NOT_COVERED and issue.severity == "warning"
    assert "generator “new1”" in issue.message and "new0" not in issue.message
    cfg.capex_budget_per_period = {}
    assert capex_budget.without_an_upfront_cost(n, cfg) == []
    cfg.capex_budget_per_period = {"2030": 4e6}
    n.generators["discount_rate"] = 0.0
    n.optimize.create_model()
    log = queue.SimpleQueue()
    _wrap_with_capex_budget(n, None, cfg, log_queue=log)(n, n.snapshots)
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert any("'new1' is not covered" in line for line in lines)


@pytest.mark.parametrize("comp", ["Line", "Transformer"])
def test_a_staged_line_with_limits_per_period_is_built_in_its_own_year(comp):
    n = _net(2030, staged=True)
    n.add("Bus", "c", carrier="AC")
    n.add(
        comp,
        "wire",
        bus0="b",
        bus1="c",
        x=0.1,
        s_nom=5.0,
        overnight_cost=1e5,
        lifetime=40.0,
        build_year=2028,
    )
    assert _codes(n, {"2030": 4e6}) == {}
    n.meta["vintage_bounds"] = {comp: {"wire": {"2030": {"p_nom_max": 5.0}}}}
    assert "“wire” (2028)" in _codes(n, {"2030": 4e6})[NOT_COVERED].message
    n.meta["vintage_bounds"] = {comp: {"wire": {"2030": {"p_nom_max": None}}}}
    assert _codes(n, {"2030": 4e6}) == {}


def test_a_list_of_assets_shows_five_and_counts_the_rest():
    n = _net(*[2028] * 7, staged=True)
    n.add("StorageUnit", "bess", bus="b", p_nom_extendable=True, overnight_cost=1e5)
    n.storage_units[["build_year", "lifetime"]] = [0, 3000.0]
    names = capex_budget.outside_the_periods(n, _cfg({"2030": 4e6}, n))
    assert names[-1] == "storage unit “bess” (no build year)"
    message = capex_budget.outside_the_periods_message(names)
    assert "“new4” (2028) and 3 more. Their" in message and "new5" not in message
    message = capex_budget.outside_the_periods_message(names[:5])
    assert "“new4” (2028). Their" in message


# ── fixed sizes build nothing ─────────────────────────────────────────────


def _economics_notes(n, cfg):
    from services.results.asset_economics import compute_asset_economics

    def results(net, comp, attr, *_):
        return getattr(getattr(net, comp), attr)

    notes = compute_asset_economics(n, cfg, result_df=results)["reading_notes"]
    return [x for x in notes if "budget" in x]


def test_a_run_on_fixed_sizes_has_no_budget():
    n = _net(2030, None, existing=6.0)
    n.generators.loc[["new0", "new1"], "p_nom_min"] = 6.0
    cfg = _cfg({"2030": 4e6, "2035": 2e6}, n)
    cfg.fixed_sizes = "nameplate"
    (issue,) = _check_capex_budget(n, cfg)
    assert issue.code == "capex_budget_not_applied" and issue.severity == "warning"
    assert solve_rules.outdated(n, cfg) == ()
    log = queue.SimpleQueue()
    state = {}
    status, why = run_simulation(
        cfg,
        n,
        threading.RLock(),
        threading.Event(),
        log,
        state_update=lambda **kw: state.update(kw),
    )
    assert status == "ok", why
    assert "not applied: the sizes are fixed" in state["sizing"]["capex_budget"]
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert any("budget is not applied: the sizes are fixed" in line for line in lines)
    assert (
        "The investment budget is not applied: the sizes are fixed."
        in _economics_notes(n, cfg)
    )
    sized = _net(2030)
    sized.meta.update(n.meta)
    assert _solve(sized, {"2030": 4e6})[0] == "ok"
    assert (
        _economics_notes(sized, cfg) == []
    )  # the result's own solve, not today's settings
    cfg.capex_budget_per_period = {"2030": 0.0}
    assert _check_capex_budget(n, cfg) == []


def test_a_study_on_the_plans_sizes_is_not_stopped_by_the_budget():
    """An outage study re-solves the plan as it is, also one made before its budget was held."""
    from services.adequacy.sweep import freeze_capacities

    n = _net(None)
    n.generators.loc["new0", "p_nom_opt"] = 10.0
    undo = freeze_capacities(n)
    assert _solve(n, {"2030": 4e6})[0] == "ok"
    assert _built(n) == pytest.approx(10.0, abs=1e-4)
    undo()


# ── the built plan against the budget ─────────────────────────────────────


def _without_the_budget_row(monkeypatch):
    """Takes the row out of the optimisation: the check after it reads the built sizes, not the row."""
    import linopy

    real = linopy.Model.add_constraints

    def without(self, *a, name=None, **kw):
        if name == "capex_budget_2030":
            return None
        return real(self, *a, name=name, **kw)

    monkeypatch.setattr(linopy.Model, "add_constraints", without)


def _run(n, cfg):
    log, lines = queue.SimpleQueue(), []
    end = run_simulation(cfg, n, threading.RLock(), threading.Event(), log)
    while not log.empty():
        lines.append(str(log.get()))
    return end, lines


@pytest.mark.parametrize("beside", [None, _idle])
@pytest.mark.parametrize("way", ["full", "myopic", "n-1"])
def test_a_plan_that_costs_more_than_its_budget_is_no_result(monkeypatch, way, beside):
    n = _net(2030, staged=way == "myopic")
    if beside:
        beside(n)  # 100 MW that shrinks does not pay for the overrun
    cfg = _cfg({"2030": 4e6}, n)
    cfg.solve_strategy = "myopic" if way == "myopic" else "full"
    cfg.investment_periods = [int(p) for p in n.investment_periods]
    if way == "n-1":
        n.add("Bus", "c", carrier="AC")
        n.add("Line", ["w1", "w2"], bus0="b", bus1="c", x=0.1, r=0.01, s_nom=50.0)
        cfg.sclopf = cfg.sclopf_include_all_lines = True
    (status, why), lines = _run(n.copy(), cfg)
    assert status == "ok", why
    assert any("SCLOPF" in x for x in lines) is (way == "n-1")
    _without_the_budget_row(monkeypatch)
    (status, why), lines = _run(n, cfg)
    assert (status, why) == ("error", "capex_budget_exceeded")
    from services.failure_taxonomy import classify_failure

    assert classify_failure(status, why)["title"] == "Investment budget not held"
    assert any("€10,000,000" in x and "€4,000,000" in x for x in lines)


@pytest.mark.parametrize("load, over", [(4.02, True), (4.0, False)])
def test_a_plan_just_above_its_budget_is_no_result_either(monkeypatch, load, over):
    _without_the_budget_row(monkeypatch)
    n = _net(2030, load=load)
    (status, why), _ = _run(n, _cfg({"2030": 4e6}, n))
    assert (why == "capex_budget_exceeded") is over, (status, why)


@pytest.mark.parametrize(
    "years, staged, budget, over",
    [
        ((2040,), False, {"2030": 4e6}, True),  # one budget, one period: any year
        ((2035,), True, {"2030": 4e6}, False),  # its own period has no budget
        ((2030,), True, {"2030": 4e6}, True),
        ((2040,), True, {"2040": 4e6}, False),  # no period of this solve
        ((2035, 2030), False, {"2030": 11e6, "2035": 4e6}, True),
        ((2035, 2030), False, {"2030": 11e6, "2035": 11e6}, False),
    ],
)
def test_the_built_plan_is_counted_against_the_budget_that_covers_it(
    years, staged, budget, over
):
    n, said = _net(*years, staged=staged), []
    n.generators["p_nom_opt"] = n.generators.p_nom.where(
        ~n.generators.p_nom_extendable, 10.0
    )

    def after(status="ok"):
        cfg = _cfg(budget, n)
        return _a_broken_budget_is_a_failure(n, cfg, status, "optimal", said.append)

    failed = ("error", "capex_budget_exceeded")
    assert after() == (failed if over else ("ok", "optimal"))
    assert len(said) == over
    # A solve that failed keeps its own reason, and a study on the plan's sizes is not judged.
    assert after("warning") == ("warning", "optimal")
    setattr(n, OPERATIONAL_ATTR, True)
    assert after() == ("ok", "optimal")


def test_an_asset_that_ends_before_the_first_period_is_not_named():
    n = _net(2010, 2010, staged=True)
    n.generators.loc[["new0", "new1"], "lifetime"] = [20.0, 21.0]
    message = _codes(n, {"2030": 4e6})[NOT_COVERED].message
    assert "“new1” (2010)" in message and "new0" not in message
    assert (
        capex_budget.outside_the_periods(_net(2028), _cfg({"2030": 4e6, "2035": 4e6}))
        == []
    )


def test_an_asset_dated_after_the_last_period_is_not_named():
    """It stands in no period, so the solve moves it to the first one."""
    n = _net(2010, 2050, staged=True)
    n.generators.loc[["new0", "new1"], "lifetime"] = 30.0
    assert capex_budget.outside_the_periods(n, _cfg({"2030": 4e6})) == [
        "generator “new0” (2010)"
    ]


def _budget_log(n, cfg):
    log, lines = queue.SimpleQueue(), []
    fn = _wrap_with_capex_budget(n, None, cfg, log_queue=log)
    if fn is not None:
        n.generators["discount_rate"] = 0.07
        n.optimize.create_model()
        fn(n, n.snapshots)
    while not log.empty():
        lines.append(str(log.get()))
    return lines


def test_the_log_says_which_cost_was_converted_and_when_no_budget_applies():
    n = _net(2030, 2030)
    n.generators.loc["new1", ["overnight_cost", "capital_cost"]] = [float("nan"), 5e4]
    converted = [
        x
        for x in _budget_log(n, _cfg({"2030": 4e6}))
        if "was converted to upfront" in x
    ]
    assert len(converted) == 1 and "'new1'" in converted[0]
    assert _budget_log(n, _cfg({})) == []
    cfg = _cfg({"2030": 4e6})
    cfg.fixed_sizes = "nameplate"
    assert any(capex_budget.NOT_APPLIED in x for x in _budget_log(n, cfg))


HUGE = 10**400  # a whole number that no float can hold


@pytest.mark.parametrize(
    "stored, held",
    [
        ({"2030": HUGE}, {}),
        ({"2030": HUGE, "2035": 5e6}, {2035: 5e6}),
        ({"2030": "much"}, {}),
        ({"2030": [1.0]}, {}),
        ({"soon": 5e6}, {}),
        ({"2030": float("nan")}, {}),
        ([5e6], {}),
        ("5e6", {}),
        (5e6, {}),
    ],
)
def test_a_stored_budget_that_cannot_be_read_is_named_and_not_applied(stored, held):
    n, cfg = _net(2030), SolverConfig(capex_budget_per_period=stored)
    assert capex_budget.budgets(cfg) == held
    assert not capex_budget.not_applied(cfg)
    (issue,) = [
        i for i in _check_capex_budget(n, cfg) if i.code == "capex_budget_unreadable"
    ]
    assert issue.severity == "warning"
    assert "can't be read" in issue.message
    solve_rules.touching(n, cfg)


@pytest.mark.parametrize(
    "stored", [None, {}, {"2030": 0}, {"2030": None}, {"2030": 5e6}]
)
def test_a_budget_that_can_be_read_or_is_empty_gets_no_such_warning(stored):
    cfg = SolverConfig(capex_budget_per_period=stored)
    assert not capex_budget.unreadable(cfg)
    assert "capex_budget_unreadable" not in {
        i.code for i in _check_capex_budget(_net(2030), cfg)
    }
