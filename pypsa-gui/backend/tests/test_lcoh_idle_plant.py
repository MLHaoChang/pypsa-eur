"""An electrolyser that is built but never runs still costs money: its fixed cost is in the fleet's
cost per kg, and the reader is told its name (finance ruling, 23 December 2026)."""

from __future__ import annotations

import pytest

from services.adequacy import eh_report as R
from services.results.lcoh import compute_lcoh
from services.solver_service import SolverConfig
from tests.test_levelised_cost_years_in_service import (
    MW,
    _links_in_breakdown,
    _read,
    _solved,
    _stored,
)


@pytest.fixture(scope="module")
def hub():
    """Two running plants, and "spare", which only a loss of the price of power would start."""
    n = _solved("electrolysis", "H2")
    n.remove("Link", ["old", "new"])
    n.links.loc["both", "p_nom"] = 2 * MW
    n.add(
        "Link",
        ["spare", "free"],
        bus0="el",
        bus1="product",
        carrier="electrolysis",
        p_nom=MW,
        capital_cost=[400.0, 0.0],
        fom_cost=[40.0, 0.0],
        marginal_cost=500.0,
        build_year=[2040, 2030],
        lifetime=25.0,
    )
    n.optimize(solver_name="highs", multi_investment_periods=True)
    return n


def test_the_fleet_pays_for_a_plant_that_never_runs(hub):
    out = compute_lcoh(hub, SolverConfig(), result_df=_read)
    spare = next(r for r in out["rows"] if r["name"] == "spare")
    assert spare["h2_produced_mwh"] == 0 and spare["lcoh_eur_per_kg_h2"] is None
    in_2040 = 440.0 * MW * 5.0
    assert [e["capex_eur"] for e in spare["by_period"]] == [0.0, in_2040]
    total = out["total"]
    assert total["capex_eur"] == pytest.approx(100.0 * 2 * MW * 15.0 + in_2040)
    assert total["capex_eur"] == pytest.approx(_links_in_breakdown(hub))
    cost = total["capex_eur"] + total["electricity_cost_eur"]
    assert total["lcoh_eur_per_mwh_h2"] == pytest.approx(
        cost / total["h2_produced_mwh"]
    )
    # Each period's figure holds the plant from the year it is built.
    assert [e["capex_eur"] for e in total["by_period"]] == pytest.approx(
        [100.0 * 2 * MW * 10.0, 100.0 * 2 * MW * 5.0 + in_2040]
    )


def test_the_study_names_the_plant_and_a_free_one_not(hub):
    tea = R.compute_tea(cost_eur=1.0, served_energy_mwh=1.0, network=hub)
    assert tea.idle_electrolysers == ["spare"]
    assert tea.lcoh_note.endswith("built but never run: spare")
    assert tea.lcoh_note in tea.notes


def test_a_study_from_before_the_rule_withholds_its_cost_of_hydrogen(hub):
    today = R.compute_tea(cost_eur=1.0, served_energy_mwh=1.0, network=hub)
    today = today.model_dump(mode="json")
    for basis in ("single_period", "npv_multi_period"):
        assert R.mark_legacy_report(_stored(basis, today)) == _stored(basis, today)
        before = {k: v for k, v in today.items() if k != "idle_electrolysers"}
        before |= {"lcoa_eur_per_t": 400.0, "lcoa_status": "ok"}
        tea = R.mark_legacy_report(_stored(basis, before))["tea"]
        assert tea["lcoh_eur_per_kg"] is None and tea["unit_costs_out_of_date"] is True
        assert tea["lcoh_note"] == tea["notes"] == R.OLD_IDLE_NOTE
        assert tea["lcoa_eur_per_t"] == 400.0  # ammonia always counted such a plant
