# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Annual limits on two independent investment years, with no carry-over assets."""

from collections import defaultdict
from queue import SimpleQueue
from threading import Event, RLock

import pandas as pd
import pypsa
import pytest

from services.solver_service import SolverConfig, run_simulation

YEARS = (2030, 2031)
LOAD_MW = {2030: 10.0, 2031: 12.0}
ENERGY_WEIGHT = {2030: 1.0, 2031: 2.0}
OBJECTIVE_WEIGHT = {2030: 1.0, 2031: 0.8}
ANNUAL_CAP = 43_800.0  # t CO₂/yr; allows mean gas dispatch of 5 MW at 1 t/MWh.
ABS = 1e-8
REL = 1e-6


def network(*years):
    n = pypsa.Network()
    days = {
        year: pd.date_range(f"{year}-01-01", periods=24, freq="h") for year in years
    }
    if len(years) > 1:
        n.set_snapshots(
            pd.MultiIndex.from_tuples(
                [(year, hour) for year, day in days.items() for hour in day],
                names=["period", "timestep"],
            )
        )
        n.investment_periods = list(years)
        n.investment_period_weightings["years"] = 1.0
        n.investment_period_weightings["objective"] = [
            OBJECTIVE_WEIGHT[year] for year in years
        ]
    else:
        n.set_snapshots(days[years[0]])
    # Same objective hours for capital and variable costs. The cap/energy
    # weights intentionally differ so that swapping the two modeled cap
    # constants is observable even though the annual limit is one setting.
    n.snapshot_weightings["generators"] = [
        ENERGY_WEIGHT[stamp.year] for stamp in n.snapshots.get_level_values(-1)
    ]
    n.add("Carrier", "AC")
    n.add("Carrier", "gas", co2_emissions=1.0)
    n.add("Carrier", "solar", co2_emissions=0.0)
    n.add("Bus", "site", carrier="AC")
    n.add(
        "Load",
        "demand",
        bus="site",
        p_set=pd.Series(
            [LOAD_MW[stamp.year] for stamp in n.snapshots.get_level_values(-1)],
            index=n.snapshots,
        ),
    )
    for year in years:
        # One gas unit and one solar candidate in service in each year.
        vintage = {"build_year": year, "lifetime": 1.0}
        n.add(
            "Generator",
            f"gas-{year}",
            bus="site",
            carrier="gas",
            p_nom=20.0,
            efficiency=1.0,
            marginal_cost=10.0,
            **vintage,
        )
        n.add(
            "Generator",
            f"solar-{year}",
            bus="site",
            carrier="solar",
            p_nom_extendable=True,
            p_nom_max=20.0,
            capital_cost=20.0 * 8_760.0,
            **vintage,
        )
    return n


def solve(n, cap, strategy="full"):
    config = SolverConfig(
        solve_strategy=strategy,
        multi_investment_periods=isinstance(n.snapshots, pd.MultiIndex),
        co2_limit_t_per_yr=cap,
        solver_options={"threads": 1},
    )
    messages = SimpleQueue()
    result = run_simulation(config, n, RLock(), Event(), messages)
    if result != ("ok", "optimal"):
        pytest.fail(
            f"Solve returned {result!r}: "
            + "\n".join(str(messages.get()) for _ in range(messages.qsize()))
        )
    return n


def full_stage_costs(n):
    """Read priced, solved objective terms by the year of their variable."""
    model = n.model
    objective = model.objective.expression
    totals = defaultdict(float)
    for label, coefficient in zip(
        objective.vars.values.flat, objective.coeffs.values.flat
    ):
        if label < 0 or coefficient == 0:
            continue
        name, coordinates = model.variables.get_label_position(int(label))
        if name == "Generator-p":
            year = coordinates["snapshot"][0]
        else:
            assert name == "Generator-p_nom", (name, coordinates)
            year = int(coordinates["name"].rsplit("-", 1)[1])
        totals[year] += coefficient * float(model.solution[name].sel(coordinates))
    assert set(totals) == set(YEARS)
    assert sum(totals.values()) == pytest.approx(n.objective, rel=REL, abs=ABS)
    return {year: totals[year] / OBJECTIVE_WEIGHT[year] for year in YEARS}


def outcome(n, year, cost):
    hours = n.snapshots.get_level_values(-1).year == year
    gas = n.generators_t.p.loc[hours, f"gas-{year}"]
    # The physical CO₂ factor is 1 t/MWh and gas efficiency is 1.
    tonnes = gas.dot(n.snapshot_weightings.loc[hours, "generators"])
    return n.generators.at[f"solar-{year}", "p_nom_opt"], tonnes, cost


def assert_equal(left, right):
    assert left == pytest.approx(right, rel=REL, abs=ABS)


def test_full_caps_match_each_independent_year_and_the_hand_result():
    """Year 1: 10 MW × 24 h = 240 MWh. The cap permits 43,800 × 24/8,760
    = 120 t. At 1 t/MWh the gas supplies 120 MWh, so 120 MWh / 24 h forces
    5 MW solar. Cost is 5 × (20 × 8,760) × 24/8,760 + 120 × 10 = €3,600.

    Objective snapshots weigh 1 h each. The two years have objective factors
    1 and 0.8, so divide the priced stage costs by their factors. Emissions
    snapshots weigh 1 and 2 h, respectively, each for a one-year stage.
    """
    full = solve(network(*YEARS), ANNUAL_CAP)
    costs = full_stage_costs(full)
    for year in YEARS:
        alone = solve(network(year), ANNUAL_CAP)
        assert_equal(
            outcome(full, year, costs[year]), outcome(alone, year, alone.objective)
        )
    assert_equal(outcome(full, 2030, costs[2030]), (5.0, 120.0, 3_600.0))
    assert_equal(outcome(full, 2031, costs[2031]), (7.0, 240.0, 4_560.0))


@pytest.fixture(scope="module")
def uncapped_years():
    return {year: solve(network(year), None) for year in YEARS}


def test_uncapped_myopic_matches_each_independent_year(uncapped_years):
    myopic = solve(network(*YEARS), None, strategy="myopic")
    costs = {
        year: (objective + constant) / OBJECTIVE_WEIGHT[year]
        for year, objective, constant in myopic._myopic_period_objectives
    }
    assert set(costs) == set(YEARS)
    for year, alone in uncapped_years.items():
        assert_equal(
            outcome(myopic, year, costs[year]), outcome(alone, year, alone.objective)
        )


def test_zero_cap_sizes_solar_to_cover_all_load():
    n = solve(network(2030), 0.0)
    assert_equal(outcome(n, 2030, n.objective), (10.0, 0.0, 4_800.0))


def test_cap_above_all_gas_emissions_is_non_binding(uncapped_years):
    n = solve(network(2030), 100_000.0)  # Annual all-gas emissions = 87,600 t.
    alone = uncapped_years[2030]
    assert_equal(outcome(n, 2030, n.objective), (0.0, 240.0, 2_400.0))
    assert_equal(outcome(n, 2030, n.objective), outcome(alone, 2030, alone.objective))
