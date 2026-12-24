"""Curtailment counts a plant only in the periods it stands in (microgrid walkthrough issue 11).

Each network is solved, so the dispatch and the activity rule are PyPSA's own.
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.compare.curtailment import _compute_curtailment_summary
from services.results.curtailment import curtailment_frame, standing_capacity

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


@pytest.mark.parametrize("scale", [1.0, 0.01])
def test_one_assets_page_counts_only_its_standing_years(scale):
    from services.asset_results import compute

    n = _solved(scale)
    for name, year, other in (("old", 2027, 2030), ("new", 2030, 2027)):
        ctx = compute.build_ctx(n, "Generator", name, source="lopf", sns=n.snapshots)
        by_period = compute.gen_curtailment(ctx).groupby(level=0).sum()
        assert by_period[year] == pytest.approx(5.0 * scale * HOURS)
        assert by_period[other] == 0.0


def test_a_retired_vintage_curtails_nothing():
    """`old` is 4 MW from the start and 6 MW added in 2027, both gone by 2030."""
    n = _solved()
    n.meta["vintage_results"] = {
        "Generator": {
            "old": {
                "initial_capacity": 4.0,
                "periods": [{"build_year": 2027, "p_nom_opt": 6.0, "lifetime": 3}],
            }
        }
    }
    by_period = curtailment_frame(n).groupby(level=0).sum()
    assert by_period.at[2027, "old"] == pytest.approx(5.0 * HOURS)
    assert by_period.at[2030, "old"] == 0.0
    out = _compute_curtailment_summary(n, [2027, 2030], True, True)
    total = out.model_dump()["by_carrier_gwh"]["solar"]["total"]
    assert total == pytest.approx(2 * 5.0 * HOURS / 1000.0)


def test_a_flat_network_takes_the_built_size_and_drops_a_deleted_plant():
    """One period: the size the solve chose, times the profile; a plant deleted since the solve stands
    nowhere."""
    n = pypsa.Network()
    n.set_snapshots(range(HOURS))
    n.add("Bus", "b")
    n.add("Carrier", "solar")
    n.add(
        "Generator",
        "pv",
        bus="b",
        carrier="solar",
        p_nom=1.0,
        p_nom_extendable=True,
        p_max_pu=[0.5, 1.0],
    )
    n.generators["p_nom_opt"] = 10.0
    n.generators_t.p = pd.DataFrame({"pv": 2.0}, index=n.snapshots)
    assert curtailment_frame(n)["pv"].tolist() == pytest.approx([3.0, 8.0])
    size = standing_capacity(n, ["pv", "gone"], n.snapshots)
    assert size["pv"].tolist() == [10.0, 10.0] and size["gone"].tolist() == [0.0, 0.0]


@pytest.mark.parametrize("scale", [1.0, 0.01])
def test_the_carrier_table_counts_only_the_standing_plant(scale):
    """The table's curtailed energy is the Curtailment tab's, over the horizon."""
    from services.results.carrier_kpis import compute_carrier_kpis

    n = _solved(scale)
    n.carriers["nice_name"] = "Solar PV"
    out = compute_carrier_kpis(
        n, result_df=lambda net, table, attr: getattr(net, table)[attr]
    )
    (row,) = [r for r in out["rows"] if r["component"] == "Generator"]
    assert row["carrier"] == "Solar PV"
    assert row["curtailment_mwh"] == pytest.approx(2 * 5.0 * scale * HOURS)
    assert row["curtailment_pct"] == pytest.approx(50.0)


@pytest.mark.parametrize("availability, curtailed", [(0.8, 0.0), (1.0, 0.2)])
def test_a_constant_availability_beside_a_profile_is_read_as_typed(
    availability, curtailed
):
    """Engine check E1-04: 1 MW of geothermal at 0.8 MW, beside a plant with an hourly profile."""
    n = pypsa.Network()
    n.set_snapshots(range(HOURS))
    n.add("Carrier", ["solar", "geothermal"])
    n.add("Bus", "b")
    n.add("Generator", "pv", bus="b", carrier="solar", p_nom=1.0, p_max_pu=[0.5, 1.0])
    n.add(
        "Generator",
        "geo",
        bus="b",
        carrier="geothermal",
        p_nom=1.0,
        p_max_pu=availability,
    )
    n.generators["p_nom_opt"] = 1.0
    n.generators_t.p = pd.DataFrame({"pv": [0.5, 1.0], "geo": 0.8}, index=n.snapshots)
    frame = curtailment_frame(n)
    assert frame["geo"].tolist() == pytest.approx([curtailed] * HOURS)
    assert frame["pv"].tolist() == pytest.approx([0.0] * HOURS)


def test_the_carrier_table_names_a_plant_as_the_statistics_do():
    """One row per plant, with PyPSA's names: "-" without a carrier, the carrier itself without a display
    name. Each hour stands for three."""
    from services.results.carrier_kpis import compute_carrier_kpis

    n = pypsa.Network()
    n.set_snapshots(range(HOURS))
    n.snapshot_weightings.loc[:, :] = 3.0
    n.add("Carrier", ["solar", "wind"], nice_name=["Solar PV", ""])
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.5)
    for k, (name, carrier) in enumerate(
        (("pv", "solar"), ("wt", "wind"), ("plain", ""))
    ):
        n.add(
            "Generator", name, bus="b", carrier=carrier, p_nom=1.0, marginal_cost=k + 1
        )
    assert n.optimize(solver_name="highs") == ("ok", "optimal")
    out = compute_carrier_kpis(
        n, result_df=lambda net, table, attr: getattr(net, table)[attr]
    )
    rows = {
        r["carrier"]: r["curtailment_mwh"]
        for r in out["rows"]
        if r["component"] == "Generator"
    }
    assert set(rows) == {"Solar PV", "wind", "-"} and len(out["rows"]) == 3
    assert rows["wind"] == pytest.approx(0.5 * HOURS * 3)


def test_the_carrier_table_answers_for_a_plant_of_unlimited_size(monkeypatch):
    """An imported network may hold an infinite size: that carrier has no curtailment figure, and the
    route still answers (JSON has no infinity)."""
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from harness import solve_validity
    from routers import results as R

    n = pypsa.Network()
    n.set_snapshots(range(HOURS))
    n.add("Carrier", "solar")
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "pv", bus="b", carrier="solar", p_nom=float("inf"))
    n.generators["p_nom_opt"] = n.generators["p_nom"]
    n.generators_t.p = pd.DataFrame({"pv": 10.0}, index=n.snapshots)
    run = SimpleNamespace(
        network=n,
        state={},
        result_df=lambda net, table, attr: getattr(net, table)[attr],
    )
    monkeypatch.setattr(R, "_results_run", lambda: run)
    monkeypatch.setattr(solve_validity, "solved_price_limit", lambda *a: None)
    app = FastAPI()
    app.include_router(R.results_router)
    out = TestClient(app).get("/carrier_kpis")
    assert out.status_code == 200
    (row,) = [r for r in out.json()["rows"] if r["component"] == "Generator"]
    assert (
        row["curtailment_mwh"] is None
        and row["curtailment_pct"] is None
        and row["energy_mwh"] == pytest.approx(20.0)
    )
