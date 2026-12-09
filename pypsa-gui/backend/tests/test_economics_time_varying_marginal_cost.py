"""
Opex priced off a time-varying marginal cost (reports walk 2026-12-09, issue 01).

A grid supply priced by the hour keeps its price in `generators_t.marginal_cost`
and 0 in the static `marginal_cost` column, as the hub templates' `grid_supply`
does. The per-carrier economics read only the static column, so the Overview's
opex left out every grid purchase (H2 hub 0.1 vs 1.3 M EUR, data centre 6.0 vs
42.2 M EUR) and the `grid` carrier showed LCOE 0.

The oracle is the hand sum p x price x weight, which is also the LP's own opex
(`cost_breakdown.opex`, from n.statistics).
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.results.cost_breakdown import compute_cost_breakdown
from services.results.economics_by_carrier import compute_economics_by_carrier
from services.results_workbook.overview import overview_figures
from services.solver_service import SolverConfig

PRICES = [10.0, 40.0, 25.0, 80.0]
LOAD = [5.0, 7.0, 6.0, 4.0]


def _result_df(n, accessor, attr, *_a, **_k):
    return getattr(getattr(n, accessor), attr)


def solved_network() -> pypsa.Network:
    """One bus, one load, a grid supply priced by the hour (static price 0), solved."""
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(PRICES)))
    n.add("Carrier", ["grid", "electricity"])
    n.add("Bus", "site", carrier="electricity")
    n.add("Load", "demand", bus="site", p_set=LOAD)
    n.add(
        "Generator",
        "grid_supply",
        bus="site",
        carrier="grid",
        p_nom=20.0,
        marginal_cost=0.0,
    )
    n.generators_t.marginal_cost["grid_supply"] = PRICES
    n.optimize(solver_name="highs")
    return n


@pytest.fixture(scope="module")
def solved():
    return solved_network()


def _hand_opex_eur() -> float:
    return sum(p * c for p, c in zip(LOAD, PRICES))  # weights are 1


def test_the_grid_carrier_opex_prices_each_hour_at_its_own_marginal_cost(solved):
    econ = compute_economics_by_carrier(
        solved, SolverConfig(), None, result_df=_result_df
    )
    grid = econ["by_carrier"]["grid"]
    assert grid["opex_meur"]["total"] == pytest.approx(_hand_opex_eur() / 1e6, rel=1e-9)
    assert grid["gen_cost_meur"]["total"] == pytest.approx(
        _hand_opex_eur() / 1e6, rel=1e-9
    )
    # LCOE = opex / energy = the load-weighted price, not 0.
    assert grid["lcoe_eur_per_mwh"]["total"] == pytest.approx(
        _hand_opex_eur() / sum(LOAD), rel=1e-9
    )


def test_the_overview_opex_equals_the_lp_opex_with_no_storage_curtailment_or_lost_load(
    solved,
):
    cfg = SolverConfig()
    figs = {
        line.key: line for line in overview_figures(solved, cfg, None, _result_df).lines
    }
    lp_opex = compute_cost_breakdown(solved, cfg)["opex"]
    assert lp_opex == pytest.approx(_hand_opex_eur(), rel=1e-9)
    assert figs["opex"].total == pytest.approx(lp_opex / 1e6, rel=1e-9)
    # The reconciliation residual (total − (annualised capex + opex)) is 0 here.
    assert figs["system_cost"].total == pytest.approx(
        figs["capex_annualised"].total + figs["opex"].total, rel=1e-9, abs=1e-12
    )


def test_the_opex_by_carrier_agrees_with_pypsa_statistics(solved):
    """GK B E1: the parity with the LP's own operational expenditure, carrier by carrier."""
    econ = compute_economics_by_carrier(
        solved, SolverConfig(), None, result_df=_result_df
    )
    stats = solved.statistics.opex(groupby="carrier").groupby(level="carrier").sum()
    for carrier, eur in stats.items():
        assert econ["by_carrier"][carrier.lower()]["opex_meur"][
            "total"
        ] == pytest.approx(eur / 1e6, rel=1e-9)


def test_a_static_price_is_booked_as_before():
    """A row with no time-varying price keeps the static path (GK B E4)."""
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(PRICES)))
    n.add("Carrier", ["gas", "electricity"])
    n.add("Bus", "site", carrier="electricity")
    n.add("Load", "demand", bus="site", p_set=LOAD)
    n.add("Generator", "gas", bus="site", carrier="gas", p_nom=20.0, marginal_cost=30.0)
    n.optimize(solver_name="highs")
    econ = compute_economics_by_carrier(n, SolverConfig(), None, result_df=_result_df)
    assert econ["by_carrier"]["gas"]["opex_meur"]["total"] == pytest.approx(
        30.0 * sum(LOAD) / 1e6, rel=1e-9
    )
