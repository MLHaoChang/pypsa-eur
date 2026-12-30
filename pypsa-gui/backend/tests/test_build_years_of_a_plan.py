"""Which assets a staged plan has in which period (E1-47).

One without a build year is in service from the first period, for its lifetime. One with a build year keeps it: when
that reaches no period, the plan does without it. The solve and everything that reads its results use one rule."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from gridspine.producers import campus
from gridspine.producers.pypsa_nodal import to_dispatch_table
from services import period_utils
from services.adequacy import engine_revision
from services.adequacy.activity import active_mask
from services.compare.economics import _compute_economics_summary
from services.results import finance_case
from services.results.carrier_kpis import compute_carrier_kpis
from services.results.cost_breakdown import compute_cost_breakdown
from services.results.finance_case import _active_periods, network_rules
from services.results_workbook.views_network import _capacity_by_period
from services.solver import solve_rules
from services.solver.diagnostics import _diagnose_infeasibility
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import validate_for_run

FIRST, LAST = 2030, 2040
INF = float("inf")
FIXED = 100.0
MW = 10.0
#: build year, lifetime -> in service in (2030, 2040)
CASES = {
    "no year, 25 years": (0, 25.0, (True, True)),
    "no year, 5 years": (0, 5.0, (True, False)),
    "no year, no life": (0, INF, (True, True)),
    "negative year, 5 years": (-1, 5.0, (True, False)),
    "planned 2050": (2050, 30.0, (False, False)),
    "retired 2025": (2000, 25.0, (False, False)),
    "retired 2020": (1990, 30.0, (False, False)),
    "between the periods": (2032, 5.0, (False, False)),
    "built 2040": (2040, 30.0, (False, True)),
    "built 2030, 5 years": (2030, 5.0, (True, False)),
    "built 2030, 0 years": (2030, 0.0, (True, True)),
    "built 2040, 0 years": (2040, 0.0, (False, True)),
    "no year, 0 years": (0, 0.0, (True, True)),
    "built 2040, empty": (2040, float("nan"), (False, True)),
}
#: Where the solve before E1-47 had the asset in other periods.
SOLVED_OTHERWISE = {
    "no year, 5 years",
    "negative year, 5 years",
    "planned 2050",
    "retired 2025",
    "retired 2020",
    "between the periods",
    "built 2040, 0 years",
    "built 2040, empty",
}


def _plan(build_year, lifetime, **x) -> pypsa.Network:
    """10 MW of load, a dear generator that can serve it, and the 10 MW asset ``x`` that is cheaper."""
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    n.set_snapshots(
        pd.MultiIndex.from_product([[FIRST, LAST], hours], names=["period", "timestep"])
    )
    n.investment_periods = [FIRST, LAST]
    n.investment_period_weightings["years"] = [10.0, 10.0]
    n.snapshot_weightings.loc[:, :] = 4380.0  # two hours stand for a year
    n.add("Carrier", ["AC", "old", "new"])
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=MW)
    n.add(
        "Generator",
        "dear",
        bus="b",
        carrier="old",
        p_nom=100.0,
        marginal_cost=50.0,
        build_year=FIRST,
        lifetime=99.0,
    )
    asset = {"p_nom": MW, "capital_cost": FIXED, **x}
    n.add(
        "Generator",
        "x",
        bus="b",
        carrier="new",
        marginal_cost=1.0,
        lifetime=lifetime,
        **asset,
    )
    n.generators["build_year"] = n.generators["build_year"].astype(float)
    n.generators.loc["x", "build_year"] = build_year
    n.generators.loc["x", "lifetime"] = lifetime  # `add` would drop an empty one
    return n


def _solved(n, strategy="full", **settings) -> list[str]:
    cfg = SolverConfig(
        multi_investment_periods=True, solve_strategy=strategy, **settings
    )
    log: queue.SimpleQueue = queue.SimpleQueue()
    status, condition = run_simulation(
        cfg, n, threading.Lock(), threading.Event(), log, state_update=lambda **_: None
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert (status, condition) == ("ok", "optimal"), lines[-5:]
    return lines


def _power(n) -> tuple[float, float]:
    p = n.generators_t.p["x"].groupby(level=0).mean()
    return round(float(p[FIRST]), 6), round(float(p[LAST]), 6)


def _dispatched(n) -> list[tuple[float, int]]:
    """``x`` in the grid study's hourly table: MW and status."""
    table = to_dispatch_table(n)
    rows = table[table["unit_id"] == "x"].sort_values("hour")
    return [(round(p, 6), s) for p, s in zip(rows["p_mw"], rows["status"])]


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("case", CASES)
def test_the_solve_and_its_readers_agree(case, strategy):
    build_year, lifetime, on = CASES[case]
    n = _plan(build_year, lifetime)
    before = n.generators[["build_year", "lifetime"]].copy()
    _solved(n, strategy)

    assert _power(n) == tuple(MW * s for s in on)
    pd.testing.assert_frame_equal(n.generators[["build_year", "lifetime"]], before)

    # reliability, and the yearly fixed cost
    assert (
        tuple(bool(active_mask(n, "generators", p)["x"]) for p in (FIRST, LAST)) == on
    )
    assert tuple(period_utils.active_period_years(n, "Generator").loc["x"]) == tuple(
        10.0 * s for s in on
    )
    # the cost table: the only fixed cost of the plan is the asset's
    cfg = SolverConfig(multi_investment_periods=True)
    assert compute_cost_breakdown(n, cfg)["capex"] == pytest.approx(
        FIXED * MW * 10.0 * sum(on)
    )
    # the workbook's capacity by period
    table = _capacity_by_period(n)
    built = (
        table["new"] if "new" in table.columns else pd.Series(0.0, index=[FIRST, LAST])
    )
    assert tuple(built.reindex([FIRST, LAST]).fillna(0.0)) == tuple(MW * s for s in on)
    # the carrier table shows a size where the plan has the asset at all
    kpis = {r["carrier"]: r for r in compute_carrier_kpis(n, result_df=None)["rows"]}
    assert (kpis.get("new", {}).get("capacity_mw") or 0.0) == (MW if any(on) else 0.0)
    # the comparison of scenarios charges it for the years it is there
    economics = _compute_economics_summary(n, [FIRST, LAST], True, True)
    row = economics.by_carrier.get("new")
    assert (row.capex_meur.total if row else 0.0) == pytest.approx(
        1e-6 * FIXED * MW * 10.0 * sum(on)
    )
    # the business case, and the campus study's unit list
    assert tuple(_active_periods(n, "Generator", "x", [FIRST, LAST])) == on
    assert (
        tuple(campus._active(n, "generators", "x", p, True) for p in (FIRST, LAST))
        == on
    )
    assert _dispatched(n) == [(MW * s, int(s)) for s in on for _hour in range(2)]
    pd.testing.assert_frame_equal(n.generators[["build_year", "lifetime"]], before)


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize(("build_year", "lifetime"), [(2050, 30.0), (2000, 25.0)])
def test_an_asset_that_stays_out_gets_no_size_and_no_cost(
    build_year, lifetime, strategy
):
    n = _plan(build_year, lifetime, p_nom=3.0, p_nom_extendable=True, p_nom_max=50.0)
    n.generators.loc["x", "p_nom_opt"] = 40.0  # left by a run from before
    _solved(n, strategy)
    assert _power(n) == (0.0, 0.0)
    assert n.generators.at["x", "p_nom_opt"] == pytest.approx(0.0)
    cb = compute_cost_breakdown(n, SolverConfig(multi_investment_periods=True))
    assert cb["capex"] == pytest.approx(0.0)
    assert cb["capex_expansion"] == pytest.approx(0.0)


def test_the_solve_log_says_what_it_took():
    assert "x (from 2030 until 2035)" in "\n".join(_solved(_plan(0, 5.0)))
    assert "No build year entered" not in "\n".join(_solved(_plan(2050, 5.0)))


def _issues(n) -> dict[str, str]:
    cfg = SolverConfig(multi_investment_periods=True)
    return {
        i.code: i.message
        for i in validate_for_run(n, cfg)
        if i.code.startswith("asset_")
    }


def test_the_run_check_says_what_stays_out_and_what_to_do():
    assert _issues(_plan(2050, 30.0)) == {
        "asset_unbuildable_period": "Built in 2050, after the last investment period (2040), so it takes no part in "
        "the plan. Enter an earlier build year, or add an investment period."
    }
    assert _issues(_plan(2000, 25.0)) == {
        "asset_retired_before_periods": "Built in 2000 and retired in 2025, before the first investment period "
        "(2030), so it takes no part in the plan. If it still runs, enter a longer lifetime."
    }
    assert "from 2032 until 2037" in _issues(_plan(2032, 5.0))["asset_between_periods"]
    assert "“x” until 2055." in _issues(_plan(0, 25.0))["asset_build_year_assumed"]
    assert _issues(_plan(0, INF)) == {}
    assert _issues(_plan(2030, 5.0)) == {}


@pytest.mark.parametrize(("build_year", "named"), [(2050, True), (2030, False)])
def test_a_plan_that_cannot_do_without_the_asset_names_it(build_year, named):
    log: queue.SimpleQueue = queue.SimpleQueue()
    _diagnose_infeasibility(
        _plan(build_year, 30.0), SolverConfig(multi_investment_periods=True), log
    )
    lines = []
    while not log.empty():
        lines.append(log.get())
    assert (
        any(
            "Not in service in any investment period" in x and ": x. " in x
            for x in lines
        )
        == named
    )


@pytest.mark.parametrize("case", CASES)
def test_a_plan_from_before_is_out_of_date_where_the_solve_was_wrong(case):
    build_year, lifetime, _on = CASES[case]
    n = _plan(build_year, lifetime)
    cfg = SolverConfig(multi_investment_periods=True)
    assert ("build_years" in solve_rules.touching(n, cfg)) == (case in SOLVED_OTHERWISE)
    n.generators["active"] = False
    assert "build_years" not in solve_rules.touching(n, cfg)
    assert "build_years" not in solve_rules.touching(n, SolverConfig())


def test_an_empty_build_year_reads_as_none_entered():
    df = _plan(float("nan"), 5.0).generators
    assert [
        bool(period_utils.in_service(df, p, FIRST, 25.0)["x"]) for p in (FIRST, LAST)
    ] == [True, False]


def test_the_network_is_untouched_after_an_error_and_not_copied_without_need():
    n = _plan(0, 25.0)
    with pytest.raises(RuntimeError), period_utils.assumed_years_view(n) as view:
        assert view is not n and view.generators.at["x", "build_year"] == FIRST
        raise RuntimeError
    assert n.generators.at["x", "build_year"] == 0
    settled = _plan(0, INF)
    with period_utils.assumed_years_view(settled) as view:
        assert view is settled


#: Where the readers of the results had the asset in other periods than the solve: PyPSA's own rule.
READ_OTHERWISE = {
    "no year, 25 years",
    "no year, 5 years",
    "negative year, 5 years",
    "built 2030, 0 years",
    "built 2040, 0 years",
    "no year, 0 years",
    "built 2040, empty",
}


#: The revision before the reliability engine had its units in the solve's periods.
BEFORE = engine_revision.ENGINE_REVISION - 1


def _study(made_with, basis="npv_multi_period") -> dict:
    report = {"mc_lole_h": 1.0, "period_basis": basis}
    return {
        "study": "eh_study",
        "report": report,
        engine_revision.ENGINE_KEY: made_with,
    }


@pytest.mark.parametrize("case", CASES)
def test_a_reliability_study_and_a_saved_case_from_before_are_out_of_date(case):
    build_year, lifetime, _on = CASES[case]
    n = _plan(build_year, lifetime)
    moved = case in READ_OTHERWISE
    assert engine_revision.outdated(_study(BEFORE), n) == moved
    assert not engine_revision.outdated(_study(engine_revision.ENGINE_REVISION), n)
    assert ("years_in_service" in network_rules(n)) == moved
    n.generators["active"] = False  # a unit that is switched off moves nothing
    assert not engine_revision.outdated(_study(BEFORE), n)
    assert "years_in_service" not in network_rules(n)


def test_without_its_network_only_a_study_of_one_period_is_spared():
    assert engine_revision.outdated(_study(BEFORE))
    assert engine_revision.outdated(_study(BEFORE, None))
    assert not engine_revision.outdated(_study(BEFORE, "single_period"))
    assert not engine_revision.outdated(_study(engine_revision.ENGINE_REVISION))


def test_a_network_that_cannot_be_read_is_in_doubt(monkeypatch):
    def broken(n):
        raise ValueError

    monkeypatch.setattr(period_utils, "reads_otherwise", broken)
    monkeypatch.setattr(finance_case, "reads_otherwise", broken)
    assert engine_revision.outdated(_study(BEFORE), _plan(2030, 25.0))
    assert network_rules(None)["years_in_service"] == 0
