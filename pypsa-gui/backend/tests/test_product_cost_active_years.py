"""
LCOH and LCOA charge a unit's fixed cost only for the years it is in service (e2e walk 2026-12-22, h2 01).

A staged plan has one candidate per period, built in its own period. Both engines
charged each unit's annual fixed cost for every horizon year, in every period, so
`eh_h2_hub_staged` showed 2.59 EUR/kg where the plan costs 2.34, and its first
period carried units that are built years later. The rule is
`period_utils.active_period_years`, the one the LP and Asset economics use.

The oracle is the hand sum: annual fixed cost x the years of the periods with
build_year <= period < build_year + lifetime.
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.results.lcoa import compute_lcoa
from services.results.lcoh import compute_lcoh
from services.solver_service import SolverConfig

PERIODS = [2030, 2040]
YEARS = {2030: 10.0, 2040: 5.0}
FIXED = 100.0  # EUR/MW/a, annuitised
P_NOM = 10.0


def _result_df(n, accessor, attr, *_a, **_k):
    return getattr(getattr(n, accessor), attr)


def _solved(product: str, build_year: int, lifetime: float, feed: str = "AC") -> pypsa.Network:
    """feed -> `old` (free, always in service) + `new` (the unit under test) -> `product` load."""
    n = pypsa.Network()
    idx = pd.MultiIndex.from_product(
        [PERIODS, pd.date_range("2030-01-01", periods=2, freq="h")], names=["period", "timestep"]
    )
    idx.name = "snapshot"
    n.set_snapshots(idx)
    n.investment_periods = PERIODS
    n.investment_period_weightings["years"] = pd.Series(YEARS)
    n.investment_period_weightings["objective"] = pd.Series(YEARS)
    n.add("Carrier", sorted({"AC", feed, product, "conversion"}))
    n.add("Bus", "feed", carrier=feed)
    n.add("Bus", "product", carrier=product)
    n.add("Generator", "supply", bus="feed", carrier=feed, p_nom=100.0, marginal_cost=30.0)
    n.add("Load", "offtake", bus="product", p_set=8.0)
    # `new` is cheaper to run, so it is dispatched in every period it is in service.
    n.add("Link", "old", bus0="feed", bus1="product", carrier="conversion", p_nom=20.0, marginal_cost=1.0)
    n.add("Link", "new", bus0="feed", bus1="product", carrier="conversion", p_nom=P_NOM,
          capital_cost=FIXED, build_year=build_year, lifetime=lifetime)
    status, _ = n.optimize(solver_name="highs", multi_investment_periods=True)
    assert status == "ok"
    return n


CASES = [
    pytest.param(2040, 25.0, {2030: 0.0, 2040: 5.0}, id="built-in-the-second-period"),
    pytest.param(2030, 10.0, {2030: 10.0, 2040: 0.0}, id="retired-after-the-first-period"),
    pytest.param(2030, 25.0, {2030: 10.0, 2040: 5.0}, id="in-service-throughout"),
]


@pytest.mark.parametrize(("build_year", "lifetime", "active"), CASES)
def test_lcoh_charges_the_years_in_service(build_year, lifetime, active):
    n = _solved("H2", build_year, lifetime)
    out = compute_lcoh(n, SolverConfig(), result_df=_result_df)
    row = next(r for r in out["rows"] if r["name"] == "new")

    want = {p: FIXED * P_NOM * y for p, y in active.items()}
    assert {b["period"]: b["capex_eur"] for b in row["by_period"]} == pytest.approx(want)
    assert {b["period"]: b["capex_eur"] for b in out["total"]["by_period"]} == pytest.approx(want)
    for r in (row, out["total"]):
        cost = sum(want.values()) + r["vom_cost_eur"] + r["electricity_cost_eur"]
        assert r["lcoh_eur_per_mwh_h2"] == pytest.approx(cost / r["h2_produced_mwh"])
    # The annual figure is a rate, not a sum: it does not depend on the years in service.
    assert row["capex_eur_per_year"] == pytest.approx(FIXED * P_NOM)


@pytest.mark.parametrize(("build_year", "lifetime", "active"), CASES)
def test_lcoa_charges_the_years_in_service(build_year, lifetime, active):
    n = _solved("NH3", build_year, lifetime, feed="H2")
    out = compute_lcoa(n, SolverConfig(), result_df=_result_df)
    row = next(r for r in out["rows"] if r["name"] == "new")
    assert row["fixed_eur"] == pytest.approx(FIXED * P_NOM * sum(active.values()))
