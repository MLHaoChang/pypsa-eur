# ruff: noqa: F811  (shared pytest fixtures are imported by name)
"""Results stay on their solve's financial and reserve inputs after an edit."""

import dataclasses

import pandas as pd
import pypsa
import pytest

from routers import results
from services.solver import reserve_products as reserves
from services.solver_service import SolverConfig
from tests.test_pg14_stale_outside_inputs import CFG_URL, _backup_spec
from tests.test_pg14_stale_run_snapshot import OUT_OF_DATE, _edit
from tests.test_project_flow import _wait_idle, site  # noqa: F401
from tests.test_reserve_products import STRING, _bind, _product, _site
from tests.test_results_billing import FIXED, _tariff


def _electrolyser():
    network = pypsa.Network()
    network.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    network.snapshot_weightings.loc[:, :] = 4380.0
    network.add("Carrier", ["AC", "H2"])
    network.add("Bus", "power", carrier="AC")
    network.add("Bus", "hydrogen", carrier="H2")
    network.add("Generator", "supply", bus="power", p_nom=50.0, marginal_cost=30.0)
    network.add(
        "Link",
        "electrolyser",
        bus0="power",
        bus1="hydrogen",
        carrier="electrolysis",
        p_nom=20.0,
        efficiency=0.5,
        marginal_cost=2.0,
        lifetime=20.0,
        overnight_cost=500_000.0,
        fom_cost=1_000.0,
    )
    network.add("Load", "offtake", bus="hydrogen", p_set=20_000.0 / 8760.0)
    return network


def _annual_investment(rate):
    return 10_000_000.0 * rate / (1 - (1 + rate) ** -20)


def test_stale_lcoh_uses_the_run_rate_and_both_alternatives_move_the_cost(
    client,
    site,
    monkeypatch,
):
    price = results.compute_lcoh
    calls = []

    def recording_price(network, cfg, **kwargs):
        calls.append((network, cfg, kwargs))
        return price(network, cfg, **kwargs)

    monkeypatch.setattr(results, "compute_lcoh", recording_price)
    site(_electrolyser(), name="Owed LCOH")
    assert client.put(CFG_URL, json={"discount_rate": 0.04}).status_code == 200
    assert client.post("/api/simulation/run").status_code == 200
    assert (status := _wait_idle(client))["status"] == "completed", status
    url = "/api/results/lcoh"
    fresh = client.get(url)
    assert fresh.status_code == 200, fresh.text
    assert fresh.headers.get("x-results-state") is None
    measured = fresh.json()["total"]
    # 20 MW at 500,000 EUR/MW, one weighted year, 0.5 MWh H2 per MWh of
    # input. FOM is 20,000 EUR and the 40,000 MWh input costs 32 EUR/MWh.
    assert measured["h2_produced_mwh"] == pytest.approx(20_000.0)
    assert measured["fom_eur_per_year"] == pytest.approx(20_000.0)
    assert measured["vom_cost_eur"] == pytest.approx(80_000.0)
    assert measured["electricity_cost_eur"] == pytest.approx(1_200_000.0)
    assert measured["capex_eur"] == pytest.approx(_annual_investment(0.04) + 20_000.0)
    expected = (_annual_investment(0.04) + 1_300_000.0) / 20_000.0
    metric = "lcoh_eur_per_mwh_h2"
    assert measured[metric] == pytest.approx(expected)
    assert measured["lcoh_eur_per_kg_h2"] == pytest.approx(expected * 0.03333)

    assert client.put(CFG_URL, json={"discount_rate": 0.10}).status_code == 200
    _edit(client, "links", "electrolyser", "overnight_cost", 600_000.0)
    stale = client.get(url)
    assert stale.status_code == 200, stale.text
    assert stale.headers.get("x-results-state") == OUT_OF_DATE
    assert stale.json() == fresh.json()

    network, config, kwargs = calls[-1]
    assert config.discount_rate == pytest.approx(0.04)
    for other in (SolverConfig(), dataclasses.replace(config, discount_rate=0.10)):
        alternative = price(network, other, **kwargs)["total"][metric]
        delta = (
            _annual_investment(other.discount_rate) - _annual_investment(0.04)
        ) / 20_000.0
        assert alternative - measured[metric] == pytest.approx(delta, abs=1e-6)
        assert alternative != pytest.approx(measured[metric])


def _reserve_figures(client, expected_state):
    bill = client.get("/api/results/billing")
    flows = client.get("/api/results/value_flows")
    for response in (bill, flows):
        assert response.status_code == 200, response.text
        assert response.headers.get("x-results-state") == expected_state
    lines = bill.json()["reserve"]["lines"]
    (charged,) = [line for line in lines if line["contract_id"] == "reserve:fcr"]
    value = flows.json()
    assert value["status"] == "ok", value
    (allocated,) = [
        line for line in value["periods"]["_"]["lines"] if line["source"] == "reserve"
    ]
    assert (charged["payer"], charged["payee"], charged["value_stream"]) == (
        "tso",
        "site",
        "reserve_capacity",
    )
    assert (allocated["payer"], allocated["payee"], allocated["value_stream"]) == (
        "tso",
        "site",
        "ancillary",
    )
    return charged, allocated


def test_stale_bill_and_value_flows_keep_the_reserve_payment_from_the_original_floor(
    client,
    site,
    bound_ctx,
    monkeypatch,
):
    spec = {"floors": {STRING: 20.0}, "headroom_h": 1.0}
    _backup_spec(monkeypatch, spec)
    derive_backup = reserves.derive_backup

    def backup(network, storage, attested=()):
        floors, _ = derive_backup(network, storage, attested)
        return floors, frozenset({STRING})

    monkeypatch.setattr(reserves, "derive_backup", backup)
    network = _site()
    network.add("Bus", "grid")
    network.generators.loc["supply", "bus"] = "grid"
    network.add("Link", "poc", bus0="grid", bus1="site", p_nom=20.0)
    network.add("Load", "demand", bus="site", p_set=5.0)
    product = _product(storages=[STRING], counterparty="tso")
    _bind(network, [product], {"fcr": 10.0})
    site(network, name="Owed reserve figures")
    with bound_ctx(client):
        results._state["solver_config"] = dataclasses.replace(
            results._state["solver_config"],
            commercial={
                "poc_link": "poc",
                "import_tariff": _tariff(FIXED),
                "reserve_products": [product.model_dump(mode="json")],
                "value_flows": {
                    "participants": [
                        {"id": "site", "name": "Site", "role": "site_owner"}
                    ],
                    "externals": ["tso"],
                },
            },
        )

    def solve():
        assert client.post("/api/simulation/run").status_code == 200
        assert (status := _wait_idle(client))["status"] == "completed", status

    solve()
    original = _reserve_figures(client, None)
    assert [row["amount"] for row in original] == pytest.approx(
        [200.0, 200.0], abs=1e-5
    )

    # Four hours at 10 EUR/MW/h. A half-hour symmetric product can sell
    # 5 MW at the 20 MWh floor, but just 1 MW at 24 MWh in the 25 MWh store.
    # The generator edit marks the old run stale without moving its dispatch.
    spec["floors"][STRING] = 24.0
    _edit(client, "generators", "supply", "marginal_cost", 2.0)
    stale = _reserve_figures(client, OUT_OF_DATE)
    solve()
    updated = _reserve_figures(client, None)
    assert [row["amount"] for row in updated] == pytest.approx([40.0, 40.0], abs=1e-5)
    assert stale == original
