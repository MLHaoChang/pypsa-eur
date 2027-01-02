# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Compare the app's two-plant capacity expansion with hand-worked screening curves."""

import queue
import random
import threading

import pandas as pd
import pypsa
import pytest

from services.solver_service import SolverConfig, run_simulation
from tests.outside_comparison import harness

CASE = harness.figures("published/two_plants.json")
INPUTS = CASE["inputs"]
CASES = CASE["cases"]
PLANTS = ["base", "peak"]
RELATIVE_TOLERANCE = 0.0001


def overnight_costs(case: dict) -> dict:
    return {
        "base": INPUTS["base_capex_usd_per_mw"],
        "peak": case["peak_capex_usd_per_mw"],
    }


@pytest.mark.parametrize("case_name", CASES)
def test_saved_paper_figures(case_name):
    case = CASES[case_name]
    blocks = sorted(
        (block["load_mw"], block["hours"]) for block in INPUTS["load_blocks"]
    )
    assert sum(hours for _, hours in blocks) == INPUTS["hours_per_year"] == 8760
    assert INPUTS["discount_rate"] == 0
    assert CASE["allowed"]["relative"] == RELATIVE_TOLERANCE

    annual = {
        plant: cost / INPUTS["lifetime_years"] + INPUTS["fixed_cost_usd_per_mw_year"]
        for plant, cost in overnight_costs(case).items()
    }
    fuel = INPUTS["marginal_cost_usd_per_mwh"]
    break_even = (annual["base"] - annual["peak"]) / (fuel["peak"] - fuel["base"])

    # Each extra MW of load runs in all blocks at or above its tranche.
    base_mw = 0
    previous_mw = 0
    for load_mw, _ in blocks:
        hours_used = sum(hours for mw, hours in blocks if mw >= load_mw)
        if hours_used > break_even:
            base_mw += load_mw - previous_mw
        previous_mw = load_mw
    sizes = {"base": base_mw, "peak": blocks[-1][0] - base_mw}
    energy = {
        "base": sum(min(mw, base_mw) * hours for mw, hours in blocks),
        "peak": sum(max(0, mw - base_mw) * hours for mw, hours in blocks),
    }
    assert case["paper"] == {
        "annual_cost_usd_per_mw": annual,
        "break_even_hours": break_even,
        "sizes_mw": sizes,
        "energy_mwh": energy,
        "yearly_cost_usd": sum(
            annual[plant] * sizes[plant] + fuel[plant] * energy[plant]
            for plant in PLANTS
        ),
    }


def year_network(case: dict, *, shuffled: bool) -> pypsa.Network:
    load = [
        block["load_mw"]
        for block in INPUTS["load_blocks"]
        for _ in range(block["hours"])
    ]
    if shuffled:
        ordered = load.copy()
        random.Random(0).shuffle(load)
        assert load != ordered

    n = pypsa.Network()
    n.set_snapshots(
        pd.date_range("2030-01-01", periods=INPUTS["hours_per_year"], freq="h")
    )
    n.add("Bus", "island")
    n.add("Load", "load", bus="island", p_set=pd.Series(load, index=n.snapshots))
    # The app requires finite build limits. No plant needs more than peak demand.
    peak_demand = max(load)
    for plant, cost in overnight_costs(case).items():
        n.add(
            "Generator",
            plant,
            bus="island",
            p_nom_extendable=True,
            p_nom_max=peak_demand,
            overnight_cost=cost,
            fom_cost=INPUTS["fixed_cost_usd_per_mw_year"],
            lifetime=INPUTS["lifetime_years"],
            marginal_cost=INPUTS["marginal_cost_usd_per_mwh"][plant],
        )
    return n


@pytest.mark.parametrize("case_name", CASES)
@pytest.mark.parametrize("shuffled", [False, True], ids=["ordered", "shuffled"])
def test_app_matches_screening_curves(case_name, shuffled):
    case = CASES[case_name]
    n = year_network(case, shuffled=shuffled)
    status, condition = run_simulation(
        SolverConfig(discount_rate=INPUTS["discount_rate"]),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
    )
    assert condition == "optimal", (status, condition)

    paper = case["paper"]
    harness.assert_within(
        f"sizes {PLANTS}, MW",
        n.generators.p_nom_opt[PLANTS],
        [paper["sizes_mw"][plant] for plant in PLANTS],
        rel=RELATIVE_TOLERANCE,
    )
    harness.assert_within(
        f"energy {PLANTS}, MWh",
        n.generators_t.p[PLANTS].sum(),
        [paper["energy_mwh"][plant] for plant in PLANTS],
        rel=RELATIVE_TOLERANCE,
    )
    harness.assert_within(
        "yearly cost, USD",
        [n.objective + (n.objective_constant or 0.0)],
        [paper["yearly_cost_usd"]],
        rel=RELATIVE_TOLERANCE,
    )
