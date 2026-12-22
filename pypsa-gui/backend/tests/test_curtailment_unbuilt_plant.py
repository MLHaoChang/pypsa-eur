"""Curtailment counts a plant only in the periods it stands in (microgrid walkthrough issue 11).

Each network is solved, so the dispatch and the activity rule are PyPSA's own.
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.compare.curtailment import _compute_curtailment_summary
from services.results.curtailment import curtailment_frame

HOURS = 2


def _solved(scale: float = 1.0) -> pypsa.Network:
    """5 x scale MW of load on 10 x scale MW of PV per plant: `old` stands in 2027 only,
    `new` from 2030."""
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2027, 2030], range(HOURS)], names=["period", "timestep"]
        )
    )
    n.set_investment_periods([2027, 2030])
    n.add("Carrier", "solar")
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=5.0 * scale)
    for name, year, life in (("old", 2027, 3), ("new", 2030, 25)):
        n.add(
            "Generator",
            name,
            bus="b",
            carrier="solar",
            p_nom=10.0 * scale,
            build_year=year,
            lifetime=life,
            marginal_cost=1.0,
            p_max_pu=pd.Series(1.0, index=n.snapshots),
        )
    status, condition = n.optimize(multi_investment_periods=True, solver_name="highs")
    assert (status, condition) == ("ok", "optimal")
    return n


@pytest.mark.parametrize("scale", [1.0, 0.01])  # 10 MW and 100 kW plants
def test_the_results_frame_counts_only_the_standing_plant(scale):
    by_period = curtailment_frame(_solved(scale)).groupby(level=0).sum()
    expected = 5.0 * scale * HOURS
    assert by_period.at[2027, "old"] == pytest.approx(expected)
    assert by_period.at[2027, "new"] == 0.0
    assert by_period.at[2030, "old"] == 0.0
    assert by_period.at[2030, "new"] == pytest.approx(expected)


@pytest.mark.parametrize("scale", [1.0, 0.01])
def test_the_comparison_counts_only_the_standing_plant(scale):
    n = _solved(scale)
    out = _compute_curtailment_summary(n, [2027, 2030], True, True)
    assert out.available
    total = out.model_dump()["by_carrier_gwh"]["solar"]
    assert total["total"] == pytest.approx(2 * 5.0 * scale * HOURS / 1000.0)
