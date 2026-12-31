"""The cost per kg of H2 and per tonne of NH3 charges a plant for the years it is in service
(E1-27). The oracle is the cost breakdown, which adds up to the solve's own objective."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.adequacy.eh_report import (
    OLD_UNIT_COST_NOTE,
    compute_tea,
    mark_legacy_report,
)
from services.results.cost_breakdown import compute_cost_breakdown
from services.results.lcoa import compute_lcoa
from services.results.lcoh import compute_lcoh
from services.solver_service import SolverConfig

PERIODS = [2030, 2040]
YEARS = {2030: 10.0, 2040: 5.0}
#: (capital cost, fixed O&M) in EUR/MW/a, build year, lifetime
PLANTS = {
    "old": (900.0, 30.0, 2030, 10.0),
    "new": (700.0, 20.0, 2040, 25.0),
    "both": (100.0, 0.0, 2030, 25.0),
}
MW = 5.0


def _read(n, accessor, attr, *_a, **_k):
    return getattr(getattr(n, accessor), attr)


def _solved(carrier: str, product: str) -> pypsa.Network:
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    n.set_snapshots(
        pd.MultiIndex.from_product([PERIODS, hours], names=["period", "timestep"])
    )
    n.investment_periods = PERIODS
    n.investment_period_weightings["years"] = list(YEARS.values())
    n.snapshot_weightings.loc[:, :] = 4380.0  # two hours stand for a year
    n.add("Carrier", ["AC", product, "grid", carrier])
    n.add("Bus", "el", carrier="AC")
    n.add("Bus", "product", carrier=product, unit="t" if product == "NH3" else "MWh")
    n.add("Generator", "grid", bus="el", carrier="grid", p_nom=50.0, marginal_cost=30.0)
    n.add("Load", "demand", bus="product", p_set=6.0)
    for name, (capital, fom, built, life) in PLANTS.items():
        n.add(
            "Link",
            name,
            bus0="el",
            bus1="product",
            carrier=carrier,
            p_nom=MW,
            capital_cost=capital,
            fom_cost=fom,
            build_year=built,
            lifetime=life,
        )
    n.optimize(solver_name="highs", multi_investment_periods=True)
    return n


def _fixed(name: str, period: int) -> float:
    capital, fom, built, life = PLANTS[name]
    in_service = built <= period < built + life
    return (capital + fom) * MW * YEARS[period] * in_service


def _links_in_breakdown(n) -> float:
    cb = compute_cost_breakdown(n, SolverConfig())
    return next(r["capex"] for r in cb["by_component"] if r["component"] == "Link")


def test_hydrogen_pays_for_the_years_its_plant_is_in_service():
    n = _solved("electrolysis", "H2")
    out = compute_lcoh(n, SolverConfig(), result_df=_read)
    for row in out["rows"]:
        want = {p: _fixed(row["name"], p) for p in PERIODS}
        got = {e["period"]: e["capex_eur"] for e in row["by_period"]}
        assert got == pytest.approx(want), row["name"]
        cost = sum(want.values()) + row["vom_cost_eur"] + row["electricity_cost_eur"]
        assert row["lcoh_eur_per_mwh_h2"] == pytest.approx(
            cost / row["h2_produced_mwh"]
        )
    total = out["total"]
    fixed = sum(e["capex_eur"] for e in total["by_period"])
    assert fixed == pytest.approx(_links_in_breakdown(n))
    # The horizon's tile and column add up to the cost they stand beside.
    assert total["capex_eur"] == pytest.approx(fixed)
    assert sum(r["capex_eur"] for r in out["rows"]) == pytest.approx(fixed)
    cost = fixed + total["vom_cost_eur"] + total["electricity_cost_eur"]
    assert total["lcoh_eur_per_mwh_h2"] == pytest.approx(
        cost / total["h2_produced_mwh"]
    )


def test_ammonia_pays_for_the_years_its_plant_is_in_service():
    n = _solved("Haber-Bosch", "NH3")
    out = compute_lcoa(n, SolverConfig(), result_df=_read)
    fixed = {r["name"]: r["cost_eur"] - r["electricity_eur"] for r in out["rows"]}
    want = {name: sum(_fixed(name, p) for p in PERIODS) for name in PLANTS}
    assert fixed == pytest.approx(want)
    assert sum(fixed.values()) == pytest.approx(_links_in_breakdown(n))


def _stored(basis: str, tea) -> dict:
    return {
        "period_basis": basis,
        "tea": tea,
        "sections": {"tea": {"status": "ok", "payload": dict(tea)}},
    }


def test_a_hub_report_from_before_reads_out_of_date():
    n = _solved("electrolysis", "H2")
    block = compute_tea(
        cost_eur=1.0, served_energy_mwh=1.0, network=n, cfg=SolverConfig()
    )
    today = block.model_dump(mode="json")
    assert today["lcoh_eur_per_kg"] is not None
    new = _stored("npv_multi_period", today)
    assert mark_legacy_report(new) == new

    before = {k: v for k, v in today.items() if k != "years_in_service"}
    before |= {"lcoa_eur_per_t": 400.0, "lcoa_status": "ok"}
    out = mark_legacy_report(_stored("npv_multi_period", before))
    for tea in (out["tea"], out["sections"]["tea"]["payload"]):
        assert tea["lcoh_eur_per_kg"] is None and tea["lcoa_eur_per_t"] is None
        assert tea["unit_costs_out_of_date"] is True  # the hub's result card asks this
        assert tea["lcoh_status"] == tea["lcoa_status"] == "not_established"
        assert (
            tea["lcoh_note"] == tea["lcoa_note"] == tea["notes"] == OLD_UNIT_COST_NOTE
        )
        assert tea["lcoe_eur_per_mwh"] == today["lcoe_eur_per_mwh"]
    assert before["lcoa_eur_per_t"] == 400.0  # the record itself is not rewritten

    # One period: nothing is built later, so the old figure is right.
    flat = _stored("single_period", before | {"idle_electrolysers": []})
    assert mark_legacy_report(flat) == flat
    # No such figure: nothing to withhold.
    none = _stored(
        "npv_multi_period", {"lcoe_eur_per_mwh": 1.0, "electricity_only": True}
    )
    assert mark_legacy_report(none) == none
