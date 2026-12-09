# ruff: noqa: F811  (the `site` fixture is imported on purpose; tests take it by name)
"""guided-results 10: `GET /results/lcoa` serves the cost per tonne of ammonia the Energy
Hub report quotes (`eh_report._fill_lcoa`), read from the served run, never recomputed."""

import pandas as pd
import pypsa
import pytest

from routers import product_cost
from services.adequacy import eh_report as R
from services.results import lcoa as lcoa_service
from tests.test_project_flow import _flow, _kinds, _wait_idle, site  # noqa: F401

URL = "/api/results/lcoa"


def _ammonia_site() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(3))
    n.add("Bus", "el", carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "nh3", carrier="NH3", unit="t")
    n.add("Generator", "grid", bus="el", carrier="gas", p_nom=100.0,
          marginal_cost=[20.0, 30.0, 40.0])
    n.add("Generator", "h2 supply", bus="h2", carrier="H2", p_nom=100.0, marginal_cost=80.0)
    n.add("Load", "l", bus="el", p_set=5.0)
    # Haber-Bosch: electricity on bus0, NH3 out on bus1, the loop's H2 drawn on bus2.
    n.add("Link", "hb", bus0="el", bus1="nh3", bus2="h2", carrier="Haber-Bosch",
          p_nom=10.0, efficiency=4.0, efficiency2=-5.0, marginal_cost=1.5,
          capital_cost=1000.0)
    n.add("Load", "nh3 demand", bus="nh3", p_set=8.0)
    return n


def _solve(client, site, name):
    project = site(_ammonia_site(), name=name)
    assert client.post("/api/simulation/run").status_code == 200
    st = _wait_idle(client)
    assert st["status"] == "completed", str(st)[:600]
    return project


def test_nothing_solved_answers_204(client, site):
    site(_ammonia_site(), name="gr10_unsolved")
    assert client.get(URL).status_code == 204


def test_the_route_serves_the_reports_cost_per_tonne_on_its_product_bus(
    client, site, monkeypatch
):
    seen, real = [], lcoa_service.compute_lcoa

    def spy(n, cfg, **kw):
        seen.append((n, cfg))
        return real(n, cfg, **kw)

    monkeypatch.setattr(lcoa_service, "compute_lcoa", spy)
    _solve(client, site, "gr10_nh3")
    r = client.get(URL)
    assert r.status_code == 200 and r.headers.get("x-results-state") is None, r.text
    body = r.json()
    total = body["total"]
    assert total, body
    assert body["currency"] == "EUR" and total["buses"] == ["nh3"]
    assert [row["bus"] for row in body["rows"]] == ["nh3"]
    assert total["lcoa_eur_per_t"] > 0

    # The report's block reads the same figure off the same solved network and config.
    n, cfg = seen[-1]
    tea = R.compute_tea(cost_eur=1.0, served_energy_mwh=1.0, network=n, cfg=cfg)
    assert tea.lcoa_status == "ok"
    assert tea.lcoa_eur_per_t == pytest.approx(total["lcoa_eur_per_t"], rel=1e-12)


def test_an_out_of_date_run_serves_its_solve_time_cost_labelled(client, site):
    project = _solve(client, site, "gr10_stale")
    before = client.get(URL).json()
    row = next(r for r in client.get("/api/network/links").json() if r["name"] == "hb")
    r = client.put("/api/network/links/hb", json={**row, "capital_cost": 5000.0})
    assert r.status_code == 200, r.text
    assert _kinds(_flow(client, project))["optimisation"] == "stale"

    r = client.get(URL)
    assert r.status_code == 200 and r.headers.get("x-results-state") == "out_of_date"
    assert r.json() == before  # the last solve's figure, never today's edited cost


def test_a_network_without_ammonia_synthesis_answers_no_rows():
    n = _ammonia_site()
    n.remove("Link", "hb")
    assert lcoa_service.compute_lcoa(n, None, result_df=None) == {
        "rows": [], "total": None, "currency": "EUR"}
    assert product_cost.router.routes[0].path == "/lcoa"
