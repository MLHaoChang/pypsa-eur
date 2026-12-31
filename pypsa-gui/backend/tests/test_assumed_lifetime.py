"""An asset with an upfront cost and no entered lifetime ends after the assumed one, in the solve and in everything
that reads its results (E1-49). The plan has the periods 2030 and 2060."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pytest

from gridspine.producers import campus, service_years
from routers.results import _result_df
from services import period_utils
from services.adequacy import site_peak
from services.adequacy.activity import active_mask
from services.asset_results.service import _life_note
from services.commercial.connection import active_periods
from services.results.asset_economics import compute_asset_economics
from services.results.carrier_kpis import compute_carrier_kpis
from services.results.finance_case import _active_periods, network_rules
from services.results.plausibility import _stands
from services.results_workbook.views_network import _capacity_by_period
from services.solver import solve_rules
from services.solver.capex_budget import outside_the_periods
from services.solver.periodized_costs import periodized_cost_view
from services.solver_service import SolverConfig, run_simulation
from tests import test_build_years_of_a_plan as years

FIRST, LAST = 2030, 2060
INF = float("inf")
MW = years.MW
PRICED = {"capital_cost": 0.0, "overnight_cost": 1000.0}
STAGED = SolverConfig(multi_investment_periods=True)
#: build year, lifetime, costs -> in service in (2030, 2060), named as ended by the assumption
CASES = {
    "nothing entered": (0, INF, PRICED, (True, False), True),
    "nothing entered, empty": (0, float("nan"), PRICED, (True, False), True),
    "built 2030": (2030, INF, PRICED, (True, False), True),
    "built 2040": (2040, INF, PRICED, (False, True), False),
    "built 1995": (1995, INF, PRICED, (False, False), True),
    "built 2031, ends between": (2031, INF, PRICED, (False, False), True),
    "a lifetime of 0": (2030, 0.0, PRICED, (True, False), True),
    "a lifetime entered": (2030, 40.0, PRICED, (True, True), False),
    "a short one entered": (2030, 10.0, PRICED, (True, False), False),
    "a yearly cost": (2030, INF, {}, (True, True), False),
    "no cost": (2030, INF, {"capital_cost": 0.0}, (True, True), False),
    "an upfront cost of 0": (
        2030,
        INF,
        {"capital_cost": 0.0, "overnight_cost": 0.0, "discount_rate": 0.05},
        (True, True),
        False,
    ),
}


@pytest.fixture(autouse=True)
def _to_2060(monkeypatch):
    monkeypatch.setattr(years, "LAST", LAST)


def _plan(case):
    build_year, lifetime, costs, on, named = CASES[case]
    return years._plan(build_year, lifetime, **costs), on, named


def _economics(n) -> dict:
    return compute_asset_economics(n, STAGED, result_df=_result_df)


def _each(rule) -> tuple[bool, bool]:
    return tuple(bool(rule(p)) for p in (FIRST, LAST))


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("case", CASES)
def test_the_solve_and_its_readers_agree(case, strategy):
    n, on, named = _plan(case)
    before = n.generators[["build_year", "lifetime"]].copy()
    years._solved(n, strategy)

    assert years._power(n) == tuple(MW * s for s in on)
    pd.testing.assert_frame_equal(n.generators[["build_year", "lifetime"]], before)

    assert _each(lambda p: active_mask(n, "generators", p)["x"]) == on
    assert _each(lambda p: _stands(n, n.generators)[str(p)]["x"]) == on
    assert (
        _each(lambda p: site_peak.in_service(n.generators, "x", p, FIRST, 25.0)) == on
    )
    assert tuple(_active_periods(n, "Generator", "x", [FIRST, LAST])) == on
    assert _each(lambda p: campus._active(n, "generators", "x", p, True)) == on
    assert years._dispatched(n) == [(MW * s, int(s)) for s in on for _hour in range(2)]
    table = _capacity_by_period(n)
    built = (
        table["new"] if "new" in table.columns else pd.Series(0.0, index=[FIRST, LAST])
    )
    assert tuple(built.reindex([FIRST, LAST]).fillna(0.0)) == tuple(MW * s for s in on)
    kpis = {r["carrier"]: r for r in compute_carrier_kpis(n, result_df=None)["rows"]}
    assert (kpis.get("new", {}).get("capacity_mw") or 0.0) == (MW if any(on) else 0.0)

    # what it costs, only in the periods it is there
    if CASES[case][2] is PRICED:
        with periodized_cost_view(n, STAGED) as view:
            capex = view.statistics.capex(groupby=False, components=["Generator"])
        charged = (
            capex.xs("x", level="name").sum()
            if any(on)
            else pd.Series(0.0, index=[FIRST, LAST])
        )
        assert _each(lambda p: charged.get(p, 0.0) > 0) == on

    # the results name it, on the Economics tab and on its own page
    notes = _economics(n)["reading_notes"]
    assert any("No lifetime is entered" in x and "“x”" in x for x in notes) == named
    assert bool(_life_note(n, "Generator", "x")) == named
    assert _life_note(n, "Generator", "dear") == []


#: What the solve before had in other periods: it moved these into the first one, to the end of the plan.
SOLVED_OTHERWISE = {
    "nothing entered",
    "nothing entered, empty",
    "built 1995",
    "built 2031, ends between",
    "a lifetime of 0",
}


@pytest.mark.parametrize("case", CASES)
def test_what_was_made_before_is_out_of_date_where_the_asset_ended_later(case):
    """A plan where the solve kept the asset, a study or a saved case where only the results did."""
    n, _on, named = _plan(case)
    assert ("build_years" in solve_rules.touching(n, STAGED)) == (
        case in SOLVED_OTHERWISE
    )
    assert "build_years" not in solve_rules.touching(n, SolverConfig())
    assert ("years_in_service" in network_rules(n)) == named
    n.generators["active"] = False
    assert "build_years" not in solve_rules.touching(n, STAGED)
    assert "years_in_service" not in network_rules(n)


def test_a_plan_that_ends_before_the_assumed_years_stays_as_it_is(monkeypatch):
    monkeypatch.setattr(years, "LAST", 2054)
    n = years._plan(0, INF, **PRICED)
    assert "build_years" not in solve_rules.touching(n, STAGED)
    assert years._issues(n) == {}
    log = "\n".join(years._solved(n))
    assert n.generators_t.p["x"].min() == MW
    assert "No lifetime is entered" not in log


def test_the_project_s_own_default_counts_and_the_results_keep_it():
    n = years._plan(0, INF, **PRICED)
    years._solved(n, default_lifetime=31.0)
    assert years._power(n) == (MW, MW)
    assert period_utils.assumed_life(n) == 31.0
    assert _each(lambda p: active_mask(n, "generators", p)["x"]) == (True, True)
    assert _economics(n)["reading_notes"] == []
    assert (
        solve_rules.touching(
            n, SolverConfig(multi_investment_periods=True, default_lifetime=31.0)
        ).get("build_years")
        is None
    )


def _run(n, stop=False, **settings) -> str:
    """The run's status; ``stop``: the user stops it as soon as the plan is built."""
    cfg = SolverConfig(multi_investment_periods=True, **settings)
    stopped = threading.Event()
    if stop:
        stopped.set()
    status, _ = run_simulation(
        cfg,
        n,
        threading.Lock(),
        stopped,
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    return status


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("ends", ["infeasible", "error", "stopped"])
def test_a_run_without_a_plan_leaves_the_years_of_the_earlier_results(
    ends, strategy, monkeypatch
):
    n = years._plan(0, INF, **PRICED)
    years._solved(n, default_lifetime=31.0)
    if ends == "infeasible":
        n.loads["p_set"] *= 1000
    if ends == "error":
        monkeypatch.setattr(
            type(n.optimize), "__call__", lambda *a, **k: 1 / 0, raising=True
        )
    status = _run(n, ends == "stopped", default_lifetime=12.0, solve_strategy=strategy)
    assert status not in ("ok", "optimal")
    assert n.meta["assumed_lifetime"] == 31.0
    assert years._power(n) == (MW, MW)
    assert _each(lambda p: active_mask(n, "generators", p)["x"]) == (True, True)


def test_a_first_run_without_a_plan_leaves_no_years():
    n = years._plan(0, INF, **PRICED)
    n.loads["p_set"] *= 1000
    assert _run(n) not in ("ok", "optimal")
    assert "assumed_lifetime" not in n.meta


@pytest.mark.parametrize("held", [None, "x", 0, -5.0, INF, float("nan"), 10**400])
def test_a_default_that_cannot_be_read_is_25_years(held):
    n = years._plan(0, INF)
    n.meta["assumed_lifetime"] = held
    assert period_utils.assumed_life(n) == 25.0
    assert service_years.assumed_life(n) == 25.0


@pytest.mark.parametrize("held", [31.0, 8, "12", True, 0.5, [], {}, ["8"], "", "nan"])
def test_gridspine_reads_the_kept_years_as_the_app_does(held):
    n = years._plan(2030, INF, **PRICED)
    n.meta["assumed_lifetime"] = held
    assert service_years.assumed_life(n) == period_utils.assumed_life(n)
    assert _each(lambda p: campus._active(n, "generators", "x", p, True)) == _each(
        lambda p: period_utils.active_assets(n, "Generator", p)["x"]
    )


def test_the_run_check_and_the_log_name_the_asset_its_years_and_what_to_do():
    ends = (
        "No lifetime is entered for “x”, so 25 years are assumed (the project's default lifetime), and it ends in "
        "2055, before the plan does. Enter the real lifetime if that is wrong."
    )
    for build_year in (0, 2030):
        n = years._plan(build_year, INF, **PRICED)
        assert years._issues(n) == {"asset_lifetime_assumed": ends}
        assert ends in "\n".join(years._solved(n))
    assert years._issues(years._plan(1995, INF, **PRICED)) == {
        "asset_retired_before_periods": "Built in 1995. No lifetime is entered, so 25 years are assumed (the "
        "project's default lifetime), and it ends in 2020, before the first investment period (2030): it takes no "
        "part in the plan. If it still runs, enter its real lifetime."
    }
    assert (
        "ends in 2056. No investment period lies in between, so it takes no part in the plan."
        in years._issues(years._plan(2031, INF, **PRICED))["asset_between_periods"]
    )
    assert (
        "it ends in 2020, before the first investment period (2030), so it is never in the plan."
        in (period_utils.assumed_life_notes(years._plan(1995, INF, **PRICED))[0])
    )


def test_many_assets_are_counted_not_listed():
    ended = [
        {
            "frame": "generators",
            "name": f"g{i}",
            "from": 2030,
            "until": 2055.0,
            "years": 25.0,
        }
        for i in range(7)
    ]
    (note,) = period_utils.assumed_life_notes(years._plan(0, INF), ended)
    assert note.startswith("No lifetime is entered for these assets, so 25 years")
    assert "“g0” in 2055 (in service from 2030);" in note
    assert "“g4”" in note and "“g5”" not in note and " and 2 more. " in note


def test_a_cable_without_a_lifetime_serves_the_same_periods():
    """The connection's own reader."""
    n = years._plan(2030, 99.0)
    n.add("Bus", "grid")
    n.add("Link", "poc", bus0="grid", bus1="b", p_nom=1.0, build_year=2030, **PRICED)
    assert active_periods(n, "poc") == [FIRST]
    n.links["lifetime"] = 40.0
    assert active_periods(n, "poc") == [FIRST, LAST]


def test_a_budget_names_an_asset_built_outside_its_periods_only_while_it_is_in_service():
    cfg = SolverConfig(
        multi_investment_periods=True, capex_budget_per_period={2030: 1e6}
    )
    for build_year, named in ((2010, True), (1995, False)):
        n = years._plan(build_year, INF, p_nom_extendable=True, **PRICED)
        assert bool(outside_the_periods(n, cfg)) == named


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("build_year", [2032, 0])
def test_a_short_default_ends_it_and_never_moves_a_typed_year(
    build_year, strategy, monkeypatch
):
    """Periods 2030 and 2040, default 5 years: 2032 to 2037 reaches neither, no year is 2030 to 2035."""
    monkeypatch.setattr(years, "LAST", 2040)
    n = years._plan(build_year, INF, **PRICED)
    cfg = SolverConfig(multi_investment_periods=True, default_lifetime=5.0)
    assert "build_years" in solve_rules.touching(n, cfg)
    years._solved(n, strategy, default_lifetime=5.0)
    on = (build_year == 0, False)
    assert years._power(n) == tuple(MW * s for s in on)
    active = tuple(bool(active_mask(n, "generators", p)["x"]) for p in (FIRST, 2040))
    assert active == on


#: build year, lifetime, costs -> in service in (2030, 2040), in a plan shorter than the assumed years
NONE_ENTERED = {
    "2040, 0": (2040, 0.0, {}, (False, True)),
    "2040, 0, priced": (2040, 0.0, PRICED, (False, True)),
    "2020, empty, priced": (2020, float("nan"), PRICED, (True, True)),
    "2030, empty, priced": (2030, float("nan"), PRICED, (True, True)),
    "2040, empty, priced": (2040, float("nan"), PRICED, (False, True)),
    "2020, empty": (2020, float("nan"), {}, (True, True)),
    "2040, empty": (2040, float("nan"), {}, (False, True)),
}


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("case", NONE_ENTERED)
def test_an_empty_lifetime_or_0_is_none_entered_from_the_typed_year_on(
    case, strategy, monkeypatch
):
    monkeypatch.setattr(years, "LAST", 2040)
    build_year, lifetime, costs, on = NONE_ENTERED[case]
    n = years._plan(build_year, lifetime, **costs)
    years._solved(n, strategy)
    assert years._power(n) == tuple(MW * s for s in on)
    assert (
        tuple(
            bool(period_utils.active_assets(n, "Generator", p)["x"])
            for p in (FIRST, 2040)
        )
        == on
    )
    assert period_utils.left_out(n) == []


@pytest.mark.parametrize("lifetime", [0.0, float("nan"), INF])
def test_a_connection_without_a_lifetime_is_there_from_its_year_on(lifetime):
    n = years._plan(0, INF)
    n.add("Bus", "far")
    n.add("Link", "poc", bus0="far", bus1="b", build_year=2030)
    n.links.loc["poc", "lifetime"] = lifetime
    assert active_periods(n, "poc") == [FIRST, LAST]
    n.links.loc["poc", "build_year"] = 2040
    assert active_periods(n, "poc") == [LAST]


def test_the_yearly_cost_is_spread_over_the_assumed_years_not_over_the_plan():
    """An asset with nothing entered costs what one of 25 years from the first period on costs."""
    found = []
    for build_year, lifetime in ((0, INF), (2030, 25.0)):
        n = years._plan(build_year, lifetime, **PRICED)
        years._solved(n)
        with periodized_cost_view(n, STAGED) as view:
            capex = view.statistics.capex(groupby=False, components=["Generator"])
        found.append((n.objective, capex.xs("x", level="name").sum()[FIRST]))
    assert found[0] == pytest.approx(found[1])
    assert found[0][1] > 0
