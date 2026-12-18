# ruff: noqa: F811  (the `site` fixture is imported on purpose; tests take it by name)
"""guided-results 10: `GET /results/lcoa` serves the cost per tonne of ammonia the Energy
Hub report quotes (`eh_report._fill_lcoa`), read from the served run, never recomputed."""

import dataclasses

import pandas as pd
import pypsa
import pytest

from routers import product_cost
from services.adequacy import eh_report as R
from services.results import lcoa as lcoa_service
from services.solver_service import SolverConfig
from tests.test_project_flow import _flow, _kinds, _wait_idle, site  # noqa: F401

URL = "/api/results/lcoa"


def _ammonia_site(*, overnight=False) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(3))
    n.add("Bus", "el", carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "nh3", carrier="NH3", unit="t")
    n.add(
        "Generator",
        "grid",
        bus="el",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=[20.0, 30.0, 40.0],
    )
    n.add(
        "Generator",
        "h2 supply",
        bus="h2",
        carrier="H2",
        p_nom=100.0,
        marginal_cost=80.0,
    )
    n.add("Load", "l", bus="el", p_set=5.0)
    # Haber-Bosch: electricity on bus0, NH3 out on bus1, the loop's H2 drawn on bus2.
    n.add(
        "Link",
        "hb",
        bus0="el",
        bus1="nh3",
        bus2="h2",
        carrier="Haber-Bosch",
        p_nom=10.0,
        efficiency=4.0,
        efficiency2=-5.0,
        marginal_cost=1.5,
        **(
            {"capital_cost": 0.0, "overnight_cost": 900_000.0, "lifetime": 20.0}
            if overnight
            else {"capital_cost": 1000.0}
        ),
    )
    n.add("Load", "nh3 demand", bus="nh3", p_set=8.0)
    return n


def _solve(client, site, name, *, overnight=False, rate=None):
    project = site(_ammonia_site(overnight=overnight), name=name)
    if rate is not None:  # a solve-time config other than the defaults
        r = client.put("/api/simulation/solver_config", json={"discount_rate": rate})
        assert r.status_code == 200, r.text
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


def test_an_out_of_date_run_serves_its_solve_time_cost_labelled(
    client, site, monkeypatch
):
    # An overnight cost and a non-default rate at solve time; the rate and the cost then move.
    # The served figure stays the solve's own, priced at the run's own rate (GK B 86).
    seen, real = [], lcoa_service.compute_lcoa

    def spy(n, cfg, **kw):
        out = real(n, cfg, **kw)
        seen.append((n, cfg, kw, out))
        return out

    monkeypatch.setattr(lcoa_service, "compute_lcoa", spy)
    project = _solve(client, site, "gr10_stale", overnight=True, rate=0.11)
    before = client.get(URL).json()
    assert before["total"]["lcoa_eur_per_t"] > 0
    r = client.put("/api/simulation/solver_config", json={"discount_rate": 0.03})
    assert r.status_code == 200, r.text
    row = next(r for r in client.get("/api/network/links").json() if r["name"] == "hb")
    r = client.put("/api/network/links/hb", json={**row, "overnight_cost": 2_000_000.0})
    assert r.status_code == 200, r.text
    assert _kinds(_flow(client, project))["optimisation"] == "stale"

    r = client.get(URL)
    assert r.status_code == 200 and r.headers.get("x-results-state") == "out_of_date"
    assert r.json() == before  # the last solve's figure, never today's edited cost

    # The route passed the run's own config (rate 0.11), not the live 0.03 nor the defaults,
    # and the rate moves the figure, so a read under another config would show.
    n, cfg, kw, out = seen[-1]
    assert cfg.discount_rate == pytest.approx(0.11)
    assert out["total"]["lcoa_eur_per_t"] == pytest.approx(
        before["total"]["lcoa_eur_per_t"]
    )
    for other in (SolverConfig(), dataclasses.replace(cfg, discount_rate=0.03)):
        moved = real(n, other, **kw)["total"]["lcoa_eur_per_t"]
        assert moved != pytest.approx(before["total"]["lcoa_eur_per_t"], rel=1e-6)


def test_a_network_without_ammonia_synthesis_answers_no_rows():
    n = _ammonia_site()
    n.remove("Link", "hb")
    assert lcoa_service.compute_lcoa(n, None, result_df=None) == {
        "rows": [],
        "total": None,
        "currency": "EUR",
    }
    assert product_cost.router.routes[0].path == "/lcoa"


def test_the_total_names_each_product_bus_once_in_order():
    from tests.test_energy_hub_lcoa import _hb_network, _lcoa

    n = _hb_network()
    n.add("Bus", "a nh3", carrier="NH3", unit="MWh")
    n.buses.at["a nh3", "mwh_per_t"] = 5.0
    n.add(
        "Link",
        "hb2",
        bus0="hub",
        bus1="a nh3",
        bus2="h2",
        carrier="Haber-Bosch",
        p_nom=10.0,
        efficiency=4.0,
        efficiency2=-5.0,
        marginal_cost=1.5,
        capital_cost=1000.0,
    )
    n.links["fom_cost"] = 7.0
    n.links.at["hb2", "p_nom_opt"] = 10.0
    n.links_t.p0["hb2"] = [1.0, 1.0]
    n.buses_t.marginal_price["a nh3"] = 0.0
    out = _lcoa(n)
    assert [r["bus"] for r in out["rows"]] == ["nh3", "a nh3"]
    assert out["total"]["buses"] == ["a nh3", "nh3"]
