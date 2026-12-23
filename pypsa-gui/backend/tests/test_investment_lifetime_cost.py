"""An asset that runs on while its equipment is bought again: the plan's yearly cost is spread over the years
between two purchases (`investment_lifetime`), and `lifetime` keeps saying how long the asset runs (E1-14)."""

import pathlib
import sys

import pandas as pd
import pypsa
import pytest

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parents[1] / "project_templates")
)
import eh_templates as T  # noqa: E402

from services.asset_results.compute import capex_unresolved_reason
from services.results.cost_breakdown import compute_cost_breakdown
from services.solver.objective import budget_coefficient
from services.solver.periodized_costs import (
    periodized_capital_costs,
    periodized_cost_view,
    with_periodized_cost_defaults,
)
from services.solver_service import SolverConfig

RATE = 0.07
EVERY_10 = RATE / (1 - 1.07**-10)  # 0.142378 a year per EUR
CFG = SolverConfig(discount_rate=RATE)


def _hub(planning=None):
    n = T.BUILDERS["eh_h2_hub_staged"](planning=planning)
    n.links.at["fuel_cell", "p_nom_opt"] = n.links.at["fuel_cell", "p_nom"]
    return n


def _fuel_cell_in_every_view(n):
    fact = periodized_capital_costs(n, CFG)["links"]["fuel_cell"]
    with periodized_cost_view(n, CFG) as view:
        shown = view.statistics.capex(groupby=False, round=0).loc[("Link", "fuel_cell")]
    return fact, shown


def test_the_long_hub_pays_for_a_fuel_cell_every_ten_years():
    plan = T.planning_spec(
        "eh_h2_hub_staged",
        {"start_year": 2026, "end_year": 2050, "dates": [2029, 2040]},
    )
    n = _hub(plan)
    before = n.links.copy()
    fact, shown = _fuel_cell_in_every_view(n)
    assert fact["capital_cost"] * 10.0 == pytest.approx(1_046_036, abs=1)
    assert list(shown) == pytest.approx([1_046_036] * 3, abs=1)
    assert fact["overnight_cost"] * 10.0 == pytest.approx(7_346_917, abs=1)
    pd.testing.assert_frame_equal(n.links, before)


def test_the_shipped_hub_keeps_its_fuel_cell_cost():
    fact, shown = _fuel_cell_in_every_view(_hub())
    assert fact["capital_cost"] * 10.0 == pytest.approx(
        1_046_036, abs=1
    )  # its lifetime is the 10 years
    assert list(shown) == pytest.approx([1_046_036] * 3, abs=1)


def _hub_until(last):
    """The staged hub from 2026 with `last` as its last period."""
    return _hub(
        T.planning_spec(
            "eh_h2_hub_staged",
            {"start_year": 2026, "end_year": 2050, "dates": [2029, last]},
        )
    )


def test_entered_and_shipped_years_give_the_same_fuel_cell_cost_a_year():
    long, _ = _fuel_cell_in_every_view(_hub_until(2040))
    shipped, _ = _fuel_cell_in_every_view(_hub())
    assert (
        long["fixed_cost"]
        == pytest.approx(shipped["fixed_cost"])
        == pytest.approx(141_338, abs=1)
    )


@pytest.mark.parametrize("last, bought_again", [(2035, False), (2036, True)])
def test_a_last_period_ten_years_after_the_first_needs_the_second_fuel_cell(
    last, bought_again
):
    """The first fuel cell serves 2026 to 2035: a period that starts in 2036 has none without a new purchase."""
    n = _hub_until(last)
    assert ("investment_lifetime" in n.links) is bought_again
    assert n.components["Link"].get_active_assets(last)["fuel_cell"]


def _plant(periods=(2030, 2045), hours=8760.0, **gen):
    """One plant of 1,000 EUR/MW serves 1 MW in every period."""
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [periods, pd.date_range("2030", periods=2, freq="h")]
        )
        if periods
        else pd.date_range("2030", periods=2, freq="h")
    )
    if periods:
        n.investment_periods = list(periods)
    n.snapshot_weightings.loc[:, :] = hours / 2
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add(
        "Generator",
        "g",
        bus="b",
        **{
            "p_nom_extendable": True,
            "overnight_cost": 1000.0,
            "build_year": 2030,
            "lifetime": float("inf"),
            **gen,
        },
    )
    n.generators["investment_lifetime"] = 10.0
    return n


@pytest.mark.parametrize("hours", [8760.0, 876.0])
def test_the_solve_pays_for_the_repeated_purchase_and_the_plant_runs_on(hours):
    n = _plant(hours=hours, discount_rate=RATE)
    with with_periodized_cost_defaults(n, CFG):
        status, _ = n.optimize(solver_name="highs", multi_investment_periods=True)
    assert status == "ok"
    yearly = 1000.0 * EVERY_10 * hours / 8760.0
    assert n.objective == pytest.approx(2 * yearly)  # both periods weigh 1
    assert (
        n.generators.at["g", "overnight_cost"] == 1000.0
        and n.generators.at["g", "capital_cost"] == 0.0
    )
    total = compute_cost_breakdown(n, CFG)
    assert total["total"] == pytest.approx(2 * yearly)


@pytest.mark.parametrize("hours", [8760.0, 876.0])
def test_the_price_itself_stays_readable_during_the_solve(hours):
    n = _plant(hours=hours)  # no rate of its own: the project's counts
    with with_periodized_cost_defaults(n, CFG):
        assert budget_coefficient(n, "Generator", "g", RATE)[0] == pytest.approx(1000.0)
    fact = periodized_capital_costs(n, CFG)["generators"]["g"]
    assert fact["overnight_cost"] == pytest.approx(1000.0)
    assert fact["capital_cost"] == pytest.approx(1000.0 * EVERY_10 * hours / 8760.0)
    assert (
        capex_unresolved_reason(
            n, "Generator", "g", SolverConfig(default_lifetime=float("inf"))
        )
        is None
    )


def test_a_blank_investment_lifetime_changes_nothing():
    n = _plant(lifetime=20.0)
    n.generators["investment_lifetime"] = float("nan")
    same = _plant(lifetime=20.0)
    del same.generators["investment_lifetime"]
    assert periodized_capital_costs(n, CFG) == periodized_capital_costs(same, CFG)


def test_a_solved_plan_reads_out_of_date_when_the_years_between_purchases_change():
    from types import SimpleNamespace

    from services.workflow_tools import _network_input_fingerprint

    n = _plant()
    ctx = SimpleNamespace(
        network=n, solver_state={"solver_config": CFG}, user_ts={}, name="t"
    )
    was = _network_input_fingerprint(ctx)
    n.generators.at["g", "investment_lifetime"] = 12.0
    assert _network_input_fingerprint(ctx) != was
