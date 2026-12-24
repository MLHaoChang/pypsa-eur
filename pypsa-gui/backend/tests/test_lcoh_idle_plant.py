"""An electrolyser that is built but never runs still costs money: its fixed cost is in the fleet's
cost per kg, and the reader is told its name (finance ruling, 23 December 2026)."""

from __future__ import annotations

import json
from pathlib import Path

import pypsa
import pytest

from services.adequacy import eh_report as R
from services.results import lcoh as L
from services.results.lcoh import (
    compute_lcoh,
    electrolyser_links,
    idle_electrolysers,
    unsure_electrolysers,
)
from services.solver_service import SolverConfig
from tests.test_levelised_cost_years_in_service import (
    MW,
    _links_in_breakdown,
    _read,
    _solved,
    _stored,
)

FRONTEND = Path(__file__).parents[2] / "frontend/src"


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


def test_the_app_and_the_study_say_it_in_the_same_words(hub):
    note = R.compute_tea(cost_eur=1.0, served_energy_mwh=1.0, network=hub).lcoh_note
    page = (FRONTEND / "utils/idleElectrolysers.ts").read_text(encoding="utf-8")
    assert page.split("IDLE_ELECTROLYSERS = '")[1].split("'")[0] + "spare" in note


FIXTURE = Path(__file__).parent / "fixtures/electrolyser_links.json"


@pytest.mark.parametrize(
    "carrier, feed, out, makes", json.loads(FIXTURE.read_text(encoding="utf-8"))
)
def test_an_electrolyser_is_what_makes_hydrogen_from_electricity(
    carrier, feed, out, makes
):
    """The cases the frontend's busCarriers.test.ts runs too."""
    n = pypsa.Network()
    n.add("Bus", ["a", "b"], carrier=[feed, out])
    n.add("Link", "x", bus0="a", bus1="b", carrier=carrier, p_nom=1.0)
    assert electrolyser_links(n) == (["x"] if makes == "yes" else [])
    assert unsure_electrolysers(n) == (["x"] if makes == "unsure" else [])
    assert R.has_electrolyser_links(n) is (makes == "yes")


def test_a_link_with_undecided_buses_is_named(hub):
    """An electrolyser between buses left on the default carrier is left out, and said."""
    n = pypsa.Network()
    n.add("Bus", ["a", "b"])
    n.add("Link", "stack", bus0="a", bus1="b", carrier="H2", p_nom=1.0)
    tea = R.compute_tea(cost_eur=1.0, served_energy_mwh=1.0, network=n)
    assert tea.lcoh_status == "not_established"
    assert tea.lcoh_note == (
        "“stack” is not in the cost of hydrogen, because the carriers of its buses don't say whether it makes "
        "hydrogen from electricity. If it does, set them, for example AC and H2."
    )
    assert L.compute_lcoh(n, None, result_df=None)["unsure_note"] == tea.lcoh_note

    # Beside an electrolyser with a figure, the note stands behind it.
    hub.model.solver_model = None  # a solved network can only be copied without it
    n = hub.copy()
    n.add("Bus", "c")
    n.add("Link", "stack", bus0="el", bus1="c", carrier="H2", p_nom=1.0)
    tea = R.compute_tea(cost_eur=1.0, served_energy_mwh=1.0, network=n)
    assert tea.lcoh_status == "ok"
    assert tea.lcoh_note.endswith("never run: spare. " + L.unsure_note(["stack"]))
    assert L.unsure_note(list("abcdefg")).startswith(
        "“a”, “b”, “c”, “d”, “e” and 2 more are not in the cost of hydrogen"
    )


def test_a_solvers_rounding_is_no_run(hub):
    """A trace from the solver gives no cost per kg of its own, over the horizon or a period."""
    hub.model.solver_model = None  # a solved network can only be copied without it
    n = hub.copy()
    for t in (n.links_t.p0, n.links_t.p1):
        t["spare"] = 1e-7
    spare = next(
        r
        for r in compute_lcoh(n, SolverConfig(), result_df=_read)["rows"]
        if r["name"] == "spare"
    )
    assert spare["h2_produced_mwh"] > 1e-4 and spare["lcoh_eur_per_kg_h2"] is None
    assert [e["lcoh_eur_per_kg_h2"] for e in spare["by_period"]] == [None, None]
    assert idle_electrolysers(compute_lcoh(n, SolverConfig(), result_df=_read)) == [
        "spare"
    ]
    # The limit goes by the plant's size: 0.0005 % of a large one's full output is still a rounding.
    n.links_t.p0["spare"] = MW * 5e-6
    assert idle_electrolysers(compute_lcoh(n, SolverConfig(), result_df=_read)) == [
        "spare"
    ]
    # A period is judged by its own hours: a run too short for the horizon can be one in its period.
    p0 = n.links_t.p0["spare"]
    n.links_t.p0["spare"] = p0.where(p0.index.get_level_values(0) != 2040, MW * 1.2e-5) * (
        p0.index.get_level_values(0) == 2040
    )
    rows = compute_lcoh(n, SolverConfig(), result_df=_read)["rows"]
    spare = next(r for r in rows if r["name"] == "spare")
    assert spare["lcoh_eur_per_kg_h2"] is None
    assert [e["lcoh_eur_per_kg_h2"] is None for e in spare["by_period"]] == [True, False]
    # A plant that runs an hour a year at full output is no idle one.
    n.links_t.p0["spare"] = MW / 8760
    rows = compute_lcoh(n, SolverConfig(), result_df=_read)["rows"]
    assert next(r for r in rows if r["name"] == "spare")["lcoh_eur_per_kg_h2"] > 0
    n.links_t.p0["spare"] = 1e-7
    # Nor for a whole fleet, in one period or in all.
    p0 = n.links_t.p0["both"].copy()
    n.links_t.p0["both"] = p0.where(p0.index.get_level_values(0) == 2030, 1e-7)
    total = compute_lcoh(n, SolverConfig(), result_df=_read)["total"]
    first, second = (e["lcoh_eur_per_mwh_h2"] for e in total["by_period"])
    assert first > 0 and second is None
    n.links_t.p0["both"] = 1e-7
    assert compute_lcoh(n, SolverConfig(), result_df=_read)["total"] is None
    n.links_t.p0["both"] = p0
    n.links_t.p0["spare"] = 0.0
    n.links.loc["spare", "p_nom_opt"] = 1e-9
    assert idle_electrolysers(compute_lcoh(n, SolverConfig(), result_df=_read)) == []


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
