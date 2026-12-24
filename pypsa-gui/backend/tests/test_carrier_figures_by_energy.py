"""A staged network's horizon figures per carrier are the row's own sums divided (engine check E1-11),
and no table counts a plant before it stands.

The network is solved; the expected figures are worked out from its dispatch and prices alone.
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.results.carrier_kpis import compute_carrier_kpis
from services.results.statistics import compute_statistics

PERIODS, HOURS, YEARS, WEIGHT = [2027, 2030], 2, {2027: 3.0, 2030: 10.0}, 4.0


def _solved(scale: float, weights=(WEIGHT, WEIGHT)) -> pypsa.Network:
    """One wind plant of 10 MW x scale in 2027, two from 2030; a peaker prices the second hour of each
    period, dearer in 2030."""
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [PERIODS, range(HOURS)], names=["period", "timestep"]
        )
    )
    n.set_investment_periods(PERIODS)
    n.investment_period_weightings["years"] = pd.Series(YEARS)
    for period, weight in zip(PERIODS, weights):
        n.snapshot_weightings.loc[period, :] = weight
    n.add("Carrier", ["wind", "gas"])
    n.add("Bus", "b")
    n.add(
        "Load",
        "l",
        bus="b",
        p_set=pd.Series([5.0, 30.0, 5.0, 30.0], n.snapshots) * scale,
    )
    for name, year in (("w1", 2027), ("w2", 2030)):
        n.add(
            "Generator",
            name,
            bus="b",
            carrier="wind",
            p_nom=10.0 * scale,
            build_year=year,
            lifetime=40,
            marginal_cost=1.0,
            p_max_pu=pd.Series([1.0, 0.5, 1.0, 0.5], n.snapshots),
        )
    n.add(
        "Generator",
        "peak",
        bus="b",
        carrier="gas",
        p_nom=40.0 * scale,
        marginal_cost=pd.Series([50.0, 50.0, 90.0, 90.0], n.snapshots),
        lifetime=99,
        build_year=2027,
    )
    assert n.optimize(multi_investment_periods=True, solver_name="highs") == (
        "ok",
        "optimal",
    )
    return n


def _by_hand(n, plants) -> tuple[float, float, float]:
    """Energy (MWh), revenue and what the standing plant could give (MWh at full power) over the horizon."""
    energy = revenue = full = 0.0
    price = n.buses_t.marginal_price["b"]
    for period, hour in n.snapshots:
        w = YEARS[period] * n.snapshot_weightings.at[(period, hour), "generators"]
        for g in plants:
            if n.generators.at[g, "build_year"] <= period:
                p = n.generators_t.p.at[(period, hour), g]
                energy += w * p
                revenue += w * p * price[(period, hour)]
                full += w * n.generators.at[g, "p_nom"]
    return energy, revenue, full


@pytest.mark.parametrize(
    "scale, weights", [(1.0, (4.0, 4.0)), (0.01, (4.0, 4.0)), (1.0, (2.0, 7.0))]
)  # 10 MW and 100 kW plants; periods of the same and of different hours
def test_price_and_use_are_the_rows_own_sums_divided(scale, weights):
    n = _solved(scale, weights)
    out = compute_carrier_kpis(n, result_df=lambda net, t, a, *_: getattr(net, t)[a])
    rows = {r["carrier"]: r for r in out["rows"]}
    for carrier, plants in (("wind", ["w1", "w2"]), ("gas", ["peak"])):
        energy, revenue, full = _by_hand(n, plants)
        row = rows[carrier]
        assert row["energy_mwh"] == pytest.approx(energy)
        assert row["revenue_eur"] == pytest.approx(revenue)
        assert row["market_value_eur_per_mwh"] == pytest.approx(revenue / energy)
        assert row["capacity_factor_pct"] == pytest.approx(100.0 * energy / full)
    # The case tells the rule apart from an average over the years.
    each = n.statistics.market_value(groupby="carrier").loc[("Generator", "wind")]
    by_years = sum(each[p] * YEARS[p] for p in PERIODS) / sum(YEARS.values())
    assert rows["wind"]["market_value_eur_per_mwh"] != pytest.approx(by_years, rel=1e-3)
    assert (rows["gas"]["curtailment_mwh"], rows["gas"]["curtailment_pct"]) == (
        None,
        None,
    )
    assert rows["wind"]["curtailment_mwh"] > 0


def test_a_carrier_that_stands_idle_in_a_period_counts_that_period_in_its_use():
    n = _solved(1.0)
    n.generators_t.p.loc[2030, "peak"] = 0.0
    out = compute_carrier_kpis(n, result_df=lambda net, t, a, *_: getattr(net, t)[a])
    (gas,) = [r for r in out["rows"] if r["carrier"] == "gas"]
    energy, _, full = _by_hand(n, ["peak"])
    assert gas["capacity_factor_pct"] == pytest.approx(100.0 * energy / full)


def test_the_statistics_table_counts_no_curtailment_before_a_plant_stands():
    n = _solved(1.0)
    n.generators.loc["w2", "p_nom_opt"] = 10.0
    (row,) = [r for r in compute_statistics(n, None) if "wind" in r.values()]
    values = {k: v for k, v in row.items() if "Curtailment" in str(k)}
    # 2027: 10 available, 5 used in hour 0, all used in hour 1. 2030: 20 available, 5 used.
    assert sorted(values.values()) == [5.0 * WEIGHT, 15.0 * WEIGHT]


@pytest.mark.parametrize("plant, empty", [("w1", PERIODS), ("w2", [2030])])
def test_a_plant_of_unlimited_size_leaves_its_carrier_without_a_figure(plant, empty):
    """An imported network may hold an infinite size: no table makes a curtailment out of the other
    plants of that carrier alone, in the periods the plant stands."""
    n = _solved(1.0)
    n.generators.loc[plant, ["p_nom", "p_nom_opt"]] = float("inf")
    (row,) = [r for r in compute_statistics(n, None) if "wind" in r.values()]
    cells = {k: v for k, v in row.items() if "Curtailment" in str(k)}
    assert len(cells) == 2
    for key, value in cells.items():
        assert (value is None) == any(str(p) in str(key) for p in empty), (key, value)
    out = compute_carrier_kpis(n, result_df=lambda net, t, a, *_: getattr(net, t)[a])
    (wind,) = [r for r in out["rows"] if r["carrier"] == "wind"]
    assert (wind["curtailment_mwh"], wind["curtailment_pct"]) == (None, None)


def test_the_causes_route_answers_for_a_plant_of_unlimited_size(
    client, install_network
):
    n = _solved(1.0)
    n.generators.loc["w2", ["p_nom", "p_nom_opt"]] = float("inf")
    install_network(n)
    answer = client.get("/api/results/curtailment/by_cause")
    assert answer.status_code == 200, answer.text
    plants = answer.json()["plants"]
    assert plants["w2"] == {"total_mwh": None, "available_mwh": None}
    assert plants["w1"]["total_mwh"] is not None
