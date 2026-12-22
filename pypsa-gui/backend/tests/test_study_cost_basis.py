"""The study's cost and energies on a staged, discounted plan (.scratch/study-cost-lcoe).

The LP charges each period its present value × years; the solve stamps those
weights and restores the network's own. Every literal here is worked by hand:
two periods of one 8,760 h snapshot, 3 and 5 years, weights 3.0 and 4.0.
"""
from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.adequacy import eh_report as R
from services.adequacy import front as F
from services.adequacy.report import cost_before_shortfall
from services.adequacy.solve_basis import MAKES_PRODUCT, served_electricity_mwh
from services.solver.assumptions import SOLVE_DISCOUNT_META


def _staged() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product(
        [[2027, 2030], pd.date_range("2027-01-01", periods=1, freq="h")],
        names=["period", "timestep"]))
    n.investment_periods = [2027, 2030]
    n.investment_period_weightings["years"] = [3.0, 5.0]
    # As after a solve: the network's own weights are back.
    n.investment_period_weightings["objective"] = [3.0, 5.0]
    n.snapshot_weightings.loc[:, :] = 8760.0
    n.meta[SOLVE_DISCOUNT_META] = {
        "ref_year": 2027, "real_rate": 0.07, "factors": {"2027": 3.0, "2030": 4.0}}
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "el", bus="b", carrier="AC", p_set=10.0)
    return n


def _capture(n) -> dict:
    # 1 MW shed all year in each period at 5,000 EUR/MWh.
    shed = pd.DataFrame({"el": 1.0}, index=n.snapshots)
    return {"lost_load_t": shed, "voll_eur_per_mwh": 5000.0,
            "lost_load_total_mwh": 70_080.0,          # 8,760 × (3 + 5)
            "lost_load_cost_eur": 350_400_000.0}      # undiscounted


def test_shed_cost_comes_off_at_the_weights_the_solve_charged():
    """h2 09: the LP charged 8,760 × (3 + 4) × 5,000 = 306.6 m EUR of shed."""
    n = _staged()
    n._objective = 316_600_000.0
    assert cost_before_shortfall(n, _capture(n)) == pytest.approx(10_000_000.0)


def test_product_slack_energy_counts_every_year_of_each_period():
    """h2 11: 2 MW bought all year is 8,760 × 2 × (3 + 5) MWh."""
    n = _staged()
    n.add("Generator", "buy", bus="b", p_nom=5.0)
    n.generators_t.p = pd.DataFrame({"buy": 2.0}, index=n.snapshots)
    n._objective = 1.0
    assert R._weighted_energy(n, "buy") == pytest.approx(140_160.0)


def test_front_annual_cost_divides_by_the_years_the_objective_counted():
    assert F._objective_years(_staged()) == pytest.approx(7.0)


def test_served_electricity_is_on_the_same_weights_as_the_cost():
    """10 MW less 1 MW shed, all year, on 3 + 4: 9 × 8,760 × 7 MWh."""
    n = _staged()
    assert served_electricity_mwh(n, _capture(n)) == (pytest.approx(551_880.0), None)


def test_a_site_that_also_delivers_a_product_has_no_cost_per_mwh():
    """STUDY-LCOE-2: the cost covers the hydrogen too."""
    n = _staged()
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", bus="h2", carrier="H2", p_set=5.0)
    assert served_electricity_mwh(n, None) == (None, MAKES_PRODUCT)
